#!/usr/bin/env python3
"""Plot GUI presenter/controller coordinating acquisition, state, graphs, and PlotView."""

# pylint: disable=too-many-lines

from dataclasses import replace
from datetime import datetime
from functools import partial
import math
import sys
from tkinter import messagebox, simpledialog
from typing import Any, Literal

import matplotlib

from tobes_ui.app_options_dialog import show_app_options_dialog
from tobes_ui.app_settings import (
    AppSettings,
    AppSettingsStore,
    default_graph_options_path,
    default_ui_state_path,
    default_window_state_path,
    initial_graph_type_enum,
    log_level_enum,
)
from tobes_ui.common import Timer
from tobes_ui.common_gui import (
    AcquisitionCallbacks,
    AcquisitionRunner,
    SpectrumPipeline,
    close_window,
    create_hidpi_root,
)
from tobes_ui.graph_options import GraphOptionsStore
from tobes_ui.graphs import graph_class_for_type
from tobes_ui.history_treeview import HistoryCallbacks
from tobes_ui.logger import LogLevel, configure_logging, LOGGER, set_level
from tobes_ui.plot_state import PlotState, StateChange
from tobes_ui.plot_view import (
    CaptureControlCallbacks,
    CapturePanelConfig,
    PlotCanvasCallbacks,
    PlotView,
    PlotViewConfig,
)
from tobes_ui.spectrometer import Spectrometer
from tobes_ui.spectrum_io import SpectrumIO
from tobes_ui.types import GraphType, RefreshType
from tobes_ui.ui_elements import ActionSpec, GRAPH_TYPE_SPECS, set_icon_size
from tobes_ui.ui_state import UiState, UiStateStore
from tobes_ui.window_state import (
    WindowStateStore,
    apply_window_maximized,
    restore_window_geometry,
)

_UNSET = object()


class PlotGUI:  # pylint: disable=too-many-instance-attributes,too-many-public-methods
    """Main plot GUI presenter coordinating PlotState, graphs, acquisition, and PlotView."""

    CURSOR_COALESCE_MS = 16
    GRAPH_TYPE_ORDER: tuple[GraphType, ...] = tuple(
        spec.graph_key for spec in GRAPH_TYPE_SPECS
    )
    APP_TITLE = "tobes-ui"
    GRAPH_TYPE_NAMES: dict[GraphType, str] = {
        spec.graph_key: spec.name for spec in GRAPH_TYPE_SPECS
    }

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals,too-many-statements
        self,
        root,
        spectrometer,
        initial_data=None,
        graph_type: GraphType | None = None,
        refresh_type=RefreshType.DISABLED,
        file_template=None,
        history_size=None,
        *,
        log_level: LogLevel | str | None = None,
        settings_store: AppSettingsStore | None = None,
        graph_options_store: GraphOptionsStore | None = None,
        window_state_store: WindowStateStore | None = None,
        ui_state_store: UiStateStore | None = None,
        view: PlotView | None = None,
        acquisition: AcquisitionRunner | None = None,
        io: SpectrumIO | None = None,
        initial_graph: Any = _UNSET,
    ):
        self._root = root
        self._pipeline = SpectrumPipeline(raw_only=False)
        self._init_acquisition(root, spectrometer, refresh_type, acquisition)

        self._settings_store = (
            AppSettingsStore() if settings_store is None else settings_store
        )
        self._settings = self._apply_cli_overrides(
            self._settings_store.load(),
            history_size=history_size,
            file_template=file_template,
            log_level=log_level,
        )
        restore_maximized = self._init_window_state(settings_store, window_state_store)
        self._ui_state_store = self._resolve_ui_state_store(settings_store, ui_state_store)
        self._loaded_ui_state = UiState()
        set_level(log_level_enum(self._settings.log_level))
        self._state = PlotState(
            history_size=self._settings.history_size,
            auto_capture=self._settings.auto_capture,
        )
        self._graph_type: GraphType | None = None
        self._graph = None
        self._graph_options = None
        self._graph_options_store = (
            GraphOptionsStore(path=default_graph_options_path())
            if graph_options_store is None
            else graph_options_store
        )
        if self._settings.save_graph_options:
            self._graph_options_store.load()
        else:
            self._remove_persisted_graph_options()
        self._graph_lim_fetchers = {
            'xlim': self._xlim,
            'ylim': self._ylim,
        }
        if io is None:
            self._io = SpectrumIO()
            self._sync_io_from_settings()
        else:
            self._io = io
        self._pending_motion_event = None
        self._motion_after_id = None

        set_icon_size(self._settings.icon_size)
        self._view = PlotView(root, initial_title=self.APP_TITLE) if view is None else view
        if view is None:
            self._view.build(self._make_view_config())
        if restore_maximized:
            apply_window_maximized(self._root, True)

        self._view.set_auto_capture_state(self._state.auto_capture)
        self._view.set_has_live(self._state.has_live)

        if initial_data:
            self._view.sync_history_delta(
                self._state.add_loaded_many(initial_data.items()),
                self._state.live_item,
                self._state.has_live,
            )
            LOGGER.debug("Initial data: %s", self._state.history)

        if initial_graph is _UNSET:
            effective_graph_type = (
                initial_graph_type_enum(self._settings.initial_graph_type)
                if graph_type is None
                else graph_type
            )
            self.action_set_graph_type(effective_graph_type)
        else:
            if graph_type is not None:
                self._view.set_active_graph_type(graph_type)
            self._graph_type = graph_type
            self._graph = initial_graph
            if self._graph is not None:
                self._view.set_zoom_disabled(not self._graph.zoomable)
            self._update_bottom_labels()
            self._update_window_title()
            self._sync_history_item_colors()

        self.action_set_refresh(
            self._acquisition.refresh_type
            if acquisition is not None
            else (refresh_type if spectrometer else RefreshType.DISABLED)
        )
        self._init_ui_state()

    @staticmethod
    def _resolve_ui_state_store(
        settings_store: AppSettingsStore | None,
        ui_state_store: UiStateStore | None,
    ) -> UiStateStore:
        if ui_state_store is not None:
            return ui_state_store
        if settings_store is None:
            return UiStateStore(path=default_ui_state_path())
        if settings_store.path is None:
            return UiStateStore()
        return UiStateStore(path=settings_store.path.with_name('ui_state.json'))

    def _init_ui_state(self) -> None:
        if not self._settings.remember_ui_state:
            self._remove_persisted_ui_state()
            return
        loaded = self._ui_state_store.load()
        self._loaded_ui_state = loaded
        if loaded.history_sash is not None:
            self._view.set_history_sash(loaded.history_sash)
        if loaded.history_open:
            self.action_show_history_panel(True)
        if loaded.capture_options_open and self.refresh_type != RefreshType.DISABLED:
            self.action_show_capture_options_panel(True)
        if loaded.graph_options_open:
            self.action_show_graph_options_panel(True)

    def _init_window_state(
        self,
        settings_store: AppSettingsStore | None,
        window_state_store: WindowStateStore | None,
    ) -> bool:
        if window_state_store is not None:
            self._window_state_store = window_state_store
        elif settings_store is None:
            self._window_state_store = WindowStateStore(path=default_window_state_path())
        elif settings_store.path is None:
            self._window_state_store = WindowStateStore()
        else:
            self._window_state_store = WindowStateStore(
                path=settings_store.path.with_name('window_state.json')
            )
        self._window_tracker, restore_maximized = restore_window_geometry(
            self._root,
            self.APP_TITLE,
            self.action_quit,
            window_key='main',
            mode=self._settings.window_geometry_mode,
            store=self._window_state_store,
        )
        if self._settings.window_geometry_mode == 'off':
            self._remove_persisted_window_state()
        return restore_maximized

    def _init_acquisition(
        self,
        root,
        spectrometer,
        refresh_type: RefreshType,
        acquisition: AcquisitionRunner | None,
    ) -> None:
        if acquisition is not None:
            self._acquisition = acquisition
            return
        effective_refresh = refresh_type if spectrometer else RefreshType.DISABLED
        initial_refresh = (
            RefreshType.DISABLED
            if effective_refresh == RefreshType.DISABLED
            else RefreshType.NONE
        )
        self._acquisition = AcquisitionRunner(
            root,
            spectrometer,
            AcquisitionCallbacks(
                on_spectrum=self._process_spectrum,
                on_capture_stop=self._on_capture_stop,
                on_status=self._update_status,
                on_reset_pipeline=self._pipeline.reset,
            ),
            refresh_type=initial_refresh,
        )

    def start(self) -> None:
        """Start background acquisition and Tk event queue polling."""
        self._acquisition.start()

    @property
    def refresh_type(self) -> RefreshType:
        """Current capture refresh mode."""
        return self._acquisition.refresh_type

    def _make_history_callbacks(self) -> HistoryCallbacks:
        return HistoryCallbacks(
            on_select=self.action_select,
            on_visibility_change=self.action_visibility_change,
            on_locked_change=self.action_locked_change,
            on_reference_change=self.action_reference_change,
            on_dark_change=self.action_dark_change,
            on_save=self.action_save,
            on_rename=self.action_rename,
            on_delete=self.action_delete,
            on_add_files=self.action_add_more_saved_files,
            get_item=self._state.get_item,
            is_reference=self._state.is_reference,
            is_dark=self._state.is_dark,
        )

    def _navigation_action_specs(self) -> list[ActionSpec]:
        """Return declarative keyboard-only navigation ActionSpecs (F7/F8)."""
        return [
            ActionSpec(
                'prev_graph_type',
                '',
                'Previous graph type',
                lambda: self.action_switch_graph_type(prev=True),
                ('<F7>',),
            ),
            ActionSpec(
                'next_graph_type',
                '',
                'Next graph type',
                lambda: self.action_switch_graph_type(prev=False),
                ('<F8>',),
            ),
        ]

    def _build_capture_panel_config(self) -> CapturePanelConfig:
        """Snapshot spectrometer capabilities and initial control values for PlotView."""
        acq = self._acquisition
        if acq.refresh_type == RefreshType.DISABLED:
            return CapturePanelConfig(
                refresh_type=RefreshType.DISABLED,
                has_spectrometer=acq.spectrometer is not None,
            )
        initial_ic, disabled_minmax = acq.initial_integration_config()
        capture_cfg = acq.initial_capture_config()
        props = acq.property_names() if capture_cfg is not None else ()
        return CapturePanelConfig(
            refresh_type=acq.refresh_type,
            has_spectrometer=acq.spectrometer is not None,
            integration_data=initial_ic,
            disabled_minmax=disabled_minmax,
            exposure_limits_ms=acq.exposure_limits_ms(),
            capture_data=capture_cfg[0] if capture_cfg is not None else None,
            show_dark_corr='correct_dark_counts' in props,
            show_nl_corr='correct_nonlinearity' in props,
            show_max_fps='max_fps' in props,
            max_fps_limits=acq.max_fps_limits(),
        )

    def _make_view_config(self) -> PlotViewConfig:
        return PlotViewConfig(
            toolbar_action_groups=self._toolbar_action_groups(),
            history_action_groups=self._history_action_groups(),
            capture_config=self._build_capture_panel_config(),
            canvas_callbacks=PlotCanvasCallbacks(
                on_scroll=self._on_plot_scroll,
                on_motion=self._on_plot_motion,
                on_leave=self._on_plot_leave,
                on_button_press=self._on_plot_button_press,
                on_button_release=self._on_plot_button_release,
            ),
            capture_callbacks=CaptureControlCallbacks(
                on_integration=self._apply_integration_ctrl,
                on_sampling=self._apply_sampling_ctrl,
                on_smoothing=self._apply_smoothing_ctrl,
                on_capture=self._apply_capture_ctrl,
            ),
            navigation_action_specs=self._navigation_action_specs(),
            history_callbacks=self._make_history_callbacks(),
        )

    def _update_status(self, message: str):
        self._view.set_status(message)

    @staticmethod
    def _apply_cli_overrides(
        loaded: AppSettings,
        *,
        history_size: int | None,
        file_template: str | None,
        log_level: LogLevel | str | None = None,
    ) -> AppSettings:
        overrides: dict[str, object] = {}
        if history_size is not None:
            overrides['history_size'] = history_size
        if file_template is not None:
            overrides['file_template'] = file_template
        if log_level is not None:
            overrides['log_level'] = log_level_enum(log_level).name.lower()
        return replace(loaded, **overrides) if overrides else loaded

    def _sync_io_from_settings(self) -> None:
        self._io.file_template = self._settings.file_template
        self._io.dpi = self._settings.export_dpi
        self._io.skip_save_dialog = self._settings.skip_save_dialog
        self._io.export_size_mode = self._settings.export_size_mode
        self._io.export_width = self._settings.export_width
        self._io.export_height = self._settings.export_height
        self._io.open_file_type = self._settings.open_file_type

    def _current_app_settings(self) -> AppSettings:
        return self._settings

    def _save_persisted_graph_options(self) -> None:
        try:
            self._graph_options_store.save()
        except OSError as exc:
            LOGGER.warning("Failed to save graph options: %s", exc)

    def _remove_persisted_graph_options(self) -> None:
        try:
            self._graph_options_store.remove()
        except OSError as exc:
            LOGGER.warning("Failed to remove graph options file: %s", exc)

    def _save_persisted_window_state(self) -> None:
        geom = self._window_tracker.capture(
            include_position=self._settings.window_geometry_mode == 'size_and_position'
        )
        if geom is None:
            return
        self._window_state_store.set('main', geom)
        try:
            self._window_state_store.save()
        except OSError as exc:
            LOGGER.warning("Failed to save window state: %s", exc)

    def _remove_persisted_window_state(self) -> None:
        try:
            self._window_state_store.remove()
        except OSError as exc:
            LOGGER.warning("Failed to remove window state file: %s", exc)

    def _capture_ui_state(self) -> UiState:
        sash = self._view.get_history_sash()
        effective_sash = sash if sash is not None else self._loaded_ui_state.history_sash
        capture_open = (
            self._loaded_ui_state.capture_options_open
            if self.refresh_type == RefreshType.DISABLED
            else self._view.capture_options_panel_visible()
        )
        return UiState(
            history_open=self._view.history_panel_visible(),
            capture_options_open=capture_open,
            graph_options_open=self._view.graph_options_panel_visible(),
            history_sash=effective_sash,
        )

    def _save_persisted_ui_state(self) -> None:
        try:
            self._ui_state_store.save(self._capture_ui_state())
        except OSError as exc:
            LOGGER.warning("Failed to save UI state: %s", exc)

    def _remove_persisted_ui_state(self) -> None:
        try:
            self._ui_state_store.remove()
        except OSError as exc:
            LOGGER.warning("Failed to remove UI state file: %s", exc)

    def apply_app_settings(
        self, settings: AppSettings, *, persist: bool = True
    ) -> None:
        """Apply updated AppSettings to live state/IO/toolbar and persist them."""
        if settings.history_size != self._state.history_size:
            delta = self._state.set_history_size(settings.history_size)
            self._apply_state_change(delta, 'history size')

        icon_size_changed = settings.icon_size != self._settings.icon_size
        self._settings = settings
        set_level(log_level_enum(settings.log_level))
        set_icon_size(settings.icon_size)
        self._sync_io_from_settings()
        self.action_auto_capture_into_history(settings.auto_capture)
        if icon_size_changed:
            self._view.reload_icons()

        if self._graph is not None and self._graph.apply_app_settings(settings):
            self._sync_history_item_colors()
            self._graph.redraw()

        if persist:
            self._persist_app_settings(settings)
        else:
            self._update_status('Application options applied (not saved).')

    def _persist_app_settings(self, settings: AppSettings) -> None:
        """Persist application settings and reconcile dependent sidecar files."""
        try:
            self._settings_store.save(settings)
        except OSError as exc:
            LOGGER.warning("Failed to save application options: %s", exc)
            self._update_status(f'Failed to save application options: {exc}')
        else:
            self._update_status('Application options saved.')
        if settings.save_graph_options:
            self._save_persisted_graph_options()
        else:
            self._remove_persisted_graph_options()
        if settings.window_geometry_mode == 'off':
            self._remove_persisted_window_state()
        else:
            self._save_persisted_window_state()
        if settings.remember_ui_state:
            self._save_persisted_ui_state()
        else:
            self._loaded_ui_state = UiState()
            self._remove_persisted_ui_state()

    def _action_app_options(self):
        """Open the Application Options dialog and apply/persist confirmed changes."""
        outcome = show_app_options_dialog(
            self._root,
            self._current_app_settings(),
            settings_path=self._settings_store.path,
        )
        if outcome is not None:
            self.apply_app_settings(outcome.settings, persist=outcome.persist)

    def _sync_graph_options_availability(self) -> None:
        if self._graph_options is None:
            return
        self._graph_options.set_dark_available(self._state.dark is not None)
        self._graph_options.set_blackbody_available(
            bool(getattr(self._graph, 'blackbody_available', True))
        )

    def _apply_state_change(self, delta: StateChange, descriptor: str = 'state change'):
        """Apply a PlotState delta to HistoryTreeview, controls, labels, and graph."""
        self._view.sync_history_delta(delta, self._state.live_item, self._state.has_live)

        if delta.redraw and self._graph is not None:
            self._redraw_graph(descriptor)
            self._sync_graph_options_availability()
        else:
            self._sync_graph_options_availability()
            if delta.current_changed:
                self._view.select_history_item(self._state.current)
            if delta.live_added or delta.added or delta.removed or delta.current_changed:
                self._update_bottom_labels()
            self._update_window_title()

    def _on_graph_type_button(self, graph_type: GraphType, active: bool) -> None:
        if active:
            self.action_set_graph_type(graph_type)

    def _toolbar_action_groups(self):
        """Return declarative toolbar groups (ActionSpecs and widget factories)."""
        capture_group = []
        history_group = []
        if self.refresh_type != RefreshType.DISABLED:
            capture_group = [
                ActionSpec(
                    'capture_options_toggle_button', 'capture_opts', 'Capture options',
                    self.action_show_capture_options_panel, ('<Shift-F4>',), toggle=True,
                ),
                ActionSpec(
                    'refresh_toggle_button', 'refresh', 'Keep refreshing data',
                    lambda v: self.action_set_refresh(
                        RefreshType.CONTINUOUS if v else RefreshType.NONE
                    ),
                    ('<Control-r>', '<Control-R>'), toggle=True,
                ),
                ActionSpec(
                    'oneshot_button', 'oneshot', 'One good acquisition',
                    lambda: self.action_set_refresh(RefreshType.ONESHOT),
                    ('<F5>', '<Control-g>', '<Control-G>'),
                ),
            ]
            history_group = [
                ActionSpec(
                    'auto_capture_button', 'auto_capture',
                    'Capture each newly acquired spectra into history',
                    self.action_auto_capture_into_history, ('<F9>',), toggle=True,
                ),
                ActionSpec(
                    'snap_button', 'snapshot',
                    'Snapshot the current live spectrum into history.\n'
                    'Available when auto capture is off.',
                    self.action_snapshot_current_spectrum, ('<F3>',),
                ),
            ]

        return [
            [
                ActionSpec(
                    'name_button', 'name', 'Name the current spectrum data',
                    lambda: self.action_rename('current'), ('<Control-Return>',),
                ),
                ActionSpec(
                    'plot_save_button', 'plot_save', 'Save plot data as png',
                    self.action_plot_save, ('<Shift-F2>',),
                ),
                ActionSpec(
                    'raw_save_button', 'raw_save', 'Save raw data as json',
                    lambda: self.action_save('current'), ('<Control-s>', '<Control-S>', '<F2>'),
                ),
            ],
            [
                ActionSpec(
                    'history_toggle_button', 'history', 'Show history panel',
                    self.action_show_history_panel, ('<F6>',), toggle=True,
                ),
                *history_group,
            ],
            capture_group,
            [
                ActionSpec(
                    'graph_options_toggle_button', 'graph_opts', 'Graph options',
                    self.action_show_graph_options_panel, ('<F4>',), toggle=True,
                ),
            ],
            [
                ActionSpec(
                    spec.button_name,
                    spec.icon,
                    spec.tooltip,
                    partial(self._on_graph_type_button, spec.graph_key),
                    spec.shortcuts,
                    toggle=True,
                    allow_deselect=False,
                )
                for spec in GRAPH_TYPE_SPECS
            ],
            [
                ActionSpec(
                    'app_options_button', 'app_opts', 'Application options',
                    self._action_app_options, ('<F10>',),
                ),
                ActionSpec(
                    'power_button', 'power', 'Quit application',
                    self.action_quit, ('<Control-Escape>', '<Control-q>', '<Control-Q>'),
                ),
            ],
        ]

    def _history_action_groups(self):
        """Return declarative action groups for the history panel toolbar."""
        return [
            [
                ActionSpec(
                    'last_spectrum_button', 'hist_live', 'Go to the last acquired spectrum',
                    self.action_show_live_capture, ('<Control-l>', '<Control-L>'),
                ),
            ],
            [
                ActionSpec(
                    'history_start_button', 'hist_start', 'Go to the start of history',
                    lambda: self.action_history_move(absolute=0),
                    ('<Alt-Up>', '<Alt-Home>', '<Control-Home>'),
                ),
                ActionSpec(
                    'history_back_button', 'hist_back', 'Go back in history',
                    lambda: self.action_history_move(relative=-1),
                    ('<Alt-Left>', '<Control-Left>', '<Control-Prior>', '<Prior>'),
                ),
                ActionSpec(
                    'history_forward_button', 'hist_forward', 'Go forward in history',
                    lambda: self.action_history_move(relative=1),
                    ('<Alt-Right>', '<Control-Right>', '<Control-Next>', '<Next>'),
                ),
                ActionSpec(
                    'history_end_button', 'hist_end', 'Go to the end of history',
                    lambda: self.action_history_move(absolute=-1),
                    ('<Alt-Down>', '<Alt-End>', '<Control-End>'),
                ),
            ],
            [
                ActionSpec(
                    'add_spectra_button', 'hist_add', 'Load spectrum files into history',
                    self.action_add_more_saved_files, ('<Control-o>', '<Control-O>'),
                ),
                ActionSpec(
                    'remove_button', 'remove', 'Remove the current spectrum data',
                    lambda: self.action_delete('current'), ('<F12>',),
                ),
                ActionSpec(
                    'clear_button', 'clear', 'Clear all spectrum data',
                    lambda: self.action_delete('all'), ('<Control-F12>',),
                ),
            ],
        ]

    def _on_plot_scroll(self, event):
        self._view.handle_plot_scroll(event)

    def _on_plot_button_press(self, event):
        if self._view.handle_plot_button_press(event):
            self._cancel_pending_motion()
            if (
                self._graph is not None
                and not self._acquisition.closed
                and self._graph.on_leave(event)
            ):
                self._graph.redraw_cursor()
            return
        if (
            self._graph is None
            or self._acquisition.closed
            or getattr(event, 'button', None) != 1
            or not getattr(event, 'dblclick', False)
        ):
            return
        pick = getattr(self._graph, 'pick_item_uid', None)
        uid = pick(event) if callable(pick) else None
        if uid is None:
            return
        self._cancel_pending_motion()
        self.action_select([uid])
        if self._state.current is not None and self._state.current.uid == uid:
            self._view.see_current_history_item()

    def _on_plot_button_release(self, event):
        if (
            self._view.handle_plot_button_release(event)
            and getattr(event, 'inaxes', None) is not None
        ):
            self._on_plot_motion(event)

    def _cancel_pending_motion(self):
        """Cancel any coalesced pointer-motion callback and drop its queued event."""
        self._pending_motion_event = None
        after_id = self._motion_after_id
        self._motion_after_id = None
        if after_id is not None:
            try:
                self._root.after_cancel(after_id)
            except Exception:  # pylint: disable=broad-exception-caught
                LOGGER.debug("after_cancel(%s) failed", after_id, exc_info=True)

    def _on_plot_motion(self, event):
        if self._view.handle_plot_pan_motion(event):
            return
        if self._graph is None or self._acquisition.closed:
            return
        self._pending_motion_event = event
        if self._motion_after_id is None:
            self._motion_after_id = self._root.after(
                self.CURSOR_COALESCE_MS, self._flush_plot_motion
            )

    def _flush_plot_motion(self):
        self._motion_after_id = None
        event = self._pending_motion_event
        self._pending_motion_event = None
        if event is None or self._graph is None or self._acquisition.closed:
            return
        if self._graph.on_motion(event):
            self._graph.redraw_cursor()

    def _on_plot_leave(self, event):
        self._cancel_pending_motion()
        if self._graph is not None and not self._acquisition.closed and self._graph.on_leave(event):
            self._graph.redraw_cursor()

    def _process_spectrum(self, spectrum, usable):
        """Processes captured spectrum."""
        self._view.set_integration_time(spectrum.time)

        now_str = str(datetime.now()).split(' ')[1]
        if not usable:
            self._update_status(
                f"[@{now_str}] Got unusable {spectrum.status} spectrum (exp: {spectrum.time}),"
                " skip."
            )
            return

        processed = self._pipeline.push(spectrum)
        self._update_status(f"[@{now_str}] A new {spectrum.status} spectra appears.")
        delta = self._state.record_live(processed)
        descriptor = '-> live' if self._state.is_live_current else '-> cached'
        self._apply_state_change(delta, descriptor)

    def _prepare_graph_inputs(self):
        """Sync selection and return current spectrum inputs."""
        current_item = self._state.current
        self._view.select_history_item(current_item)
        additional_items = (
            self._state.additional_visible_items() if current_item is not None else []
        )
        spectrum = current_item.spectrum if current_item is not None else None
        return (
            current_item,
            spectrum,
            additional_items,
            self._state.reference,
            self._state.dark,
        )

    def _sync_history_item_colors(self) -> None:
        colors = (
            self._graph.item_colors()
            if self._graph is not None and hasattr(self._graph, 'item_colors')
            else None
        )
        self._view.set_history_item_colors(colors)

    def _finalize_graph_render(self, descriptor: str) -> None:
        """Sync labels, window title, zoom limits, and draw the populated graph."""
        self._update_bottom_labels()
        self._update_window_title()
        self._sync_history_item_colors()

        if self._graph.zoomable:
            self._view.sync_zoom_limits(
                self._graph.xlim, reset_zoom=self._view.zoom_showing_all()
            )

        with Timer(f"Graph redraw ({descriptor})"):
            self._graph.redraw()

    def _redraw_graph(self, descriptor='generic update'):
        """Redraws graph (and history label), citing given descriptor."""
        current_item, spectrum, additional_items, reference, dark = self._prepare_graph_inputs()

        with Timer(f"Graph update ({descriptor})"):
            self._graph.update(
                spectrum=spectrum,
                additional_items=additional_items,
                current_item=current_item,
                reference=reference,
                dark=dark,
            )

        self._finalize_graph_render(descriptor)

    def _on_graph_option_change(self, key: str, value: dict):
        """Handle an option change emitted by GraphOptionsPanel."""
        if self._graph is None or self._graph_type is None:
            return
        spec = next((s for s in self._graph.OPTION_PANELS if s.key == key), None)
        if spec is None:
            return
        changed, effective = self._graph_options_store.set(self._graph_type, spec, value)
        if not changed:
            return
        if self._settings.save_graph_options:
            self._save_persisted_graph_options()
        LOGGER.debug("graph option %s -> %s", key, effective)
        result = self._graph.apply_options(key, effective)
        self._sync_graph_options_availability()
        if result.xlim_changed and self._graph.zoomable:
            self._view.sync_zoom_limits(
                self._graph.xlim,
                reset_zoom=result.reset_zoom or self._view.zoom_showing_all(),
            )
        if result.redraw:
            self._sync_history_item_colors()
            self._graph.redraw()

    def _update_bottom_labels(self):
        self._view.set_bottom_labels(self._state.history_label, self._state.current_spectrum)

    def _format_window_title(self) -> str:
        """Build dynamic window title: '[<graph name> :: ]<graph type> :: tobes-ui'."""
        spectrum = self._state.current_spectrum
        graph_name = spectrum.graph_title() if spectrum is not None else None
        graph_type_name = (
            self.GRAPH_TYPE_NAMES.get(self._graph_type, str(self._graph_type))
            if self._graph_type is not None
            else None
        )
        parts = [p for p in (graph_name, graph_type_name, self.APP_TITLE) if p]
        return ' :: '.join(parts)

    def _update_window_title(self) -> None:
        self._view.set_window_title(self._format_window_title())

    def _apply_integration_ctrl(self, data):
        """Apply Integration Control updates via AcquisitionRunner."""
        self._acquisition.apply_integration_control(data)

    def _apply_sampling_ctrl(self, data):
        """Applies Sampling Control data."""
        LOGGER.debug(data)
        processed = self._pipeline.apply_sampling(data)
        delta = self._state.set_live_spectrum(processed)
        self._apply_state_change(delta, 'sampling ctrl')

    def _apply_smoothing_ctrl(self, data):
        """Applies Smoothing Control data."""
        LOGGER.debug(data)
        processed = self._pipeline.apply_smoothing(data)
        delta = self._state.set_live_spectrum(processed)
        self._apply_state_change(delta, 'smoothing ctrl')

    def _apply_capture_ctrl(self, data):
        """Apply Capture Control updates via AcquisitionRunner."""
        self._acquisition.apply_capture_control(data)

    def _on_capture_stop(self):
        """Event that runs when capture is stopped in refresh loop."""
        self.action_set_refresh(self.refresh_type)

    def _xlim(self):
        """X axis limits on current graph (min, max)."""
        if self._graph is not None:
            return self._graph.xlim
        return None

    def _ylim(self):
        """Y axis limits on current graph (min, max)."""
        if self._graph is not None:
            return self._graph.ylim
        return None

    def action_add_more_saved_files(self):
        """Add more saved files to the history."""
        result = self._io.prompt_and_load_files()
        if result is None:
            return
        loaded, status = result
        delta = self._state.add_loaded_many(loaded.items())
        self._apply_state_change(delta, 'add saved files')
        self._update_status(status)

    def action_show_live_capture(self):
        """Show live capture."""
        delta = self._state.show_live()
        if not delta.ok:
            self._update_status('No live capture (yet)')
            return
        self._apply_state_change(delta, '-> live')
        self._view.see_current_history_item()

    def action_history_move(self, relative=None, absolute=None):
        """Move in history by relative amount or to absolute idx."""
        if relative is not None and absolute is not None:
            LOGGER.debug('bug: history move by both: %s,%s', relative, absolute)

        delta = self._state.move_history(relative=relative, absolute=absolute)
        if not delta.ok:
            LOGGER.debug('neither relative, nor absolute; nothing to do')
            return
        self._apply_state_change(delta, 'history move')
        self._view.see_current_history_item()

    def action_snapshot_current_spectrum(self):
        """Snapshot current spectrum as an entry in history."""
        delta = self._state.snapshot_live()
        if not delta.ok:
            if delta.reason == 'auto_capture_on':
                self._update_status('Auto capture is on, ignoring snapshot')
            else:
                self._update_status('No spectrum to snapshot, ignoring')
            return
        self._apply_state_change(delta, 'snapshot')

    def action_auto_capture_into_history(self, capture):
        """Automatically capture newly acquired spectra into history."""
        enabled = bool(capture)
        self._state.auto_capture = enabled
        self._settings = replace(self._settings, auto_capture=enabled)
        self._view.set_auto_capture_state(enabled)

    def action_show_history_panel(self, show):
        """Show/hide history panel."""
        self._view.show_history_panel(show)

    def action_show_capture_options_panel(self, show):
        """Show/hide capture options panel."""
        self._view.show_capture_options_panel(show)

    def action_show_graph_options_panel(self, show):
        """Show/hide graph options panel."""
        self._view.show_graph_options_panel(show)

    def close(self):
        """Public idempotent shutdown entry point."""
        self._on_close()

    def _before_close(self) -> None:
        self._cancel_pending_motion()
        if self._settings.window_geometry_mode != 'off':
            self._save_persisted_window_state()
        if self._settings.remember_ui_state:
            self._save_persisted_ui_state()

    def _on_close(self):
        close_window(self._root, self._acquisition, before_close=self._before_close)

    def _confirm_discard_dirty(
        self, title: str, action_phrase: str, dirty_count: int
    ) -> bool:
        noun = 'spectrum' if dirty_count == 1 else 'spectra'
        msg = (
            f"You have {dirty_count} unsaved {noun} in history.\n"
            f"Discard unsaved changes and {action_phrase}?"
        )
        return bool(
            messagebox.askyesno(title, msg, parent=self._root, icon='warning')
        )

    def action_quit(self):
        """Quit button action handler."""
        dirty = self._state.dirty_count
        if self._settings.confirm_unsaved and dirty > 0:
            if not self._confirm_discard_dirty('Quit', 'quit', dirty):
                self._update_status('Quit cancelled.')
                return
        LOGGER.debug("Quitting...")
        self._update_status('Quitting...')
        self._on_close()

    def action_set_refresh(self, value: RefreshType):
        """Set refresh to value."""
        self._view.set_refresh_state(value == RefreshType.CONTINUOUS)
        self._acquisition.set_refresh_type(value)

    def action_switch_graph_type(self, prev):
        """Switch graph to previous/next type."""
        LOGGER.debug("%s", prev)

        order = self.GRAPH_TYPE_ORDER
        try:
            idx = order.index(self._graph_type)
        except ValueError:
            return

        next_idx = idx - 1 if prev else idx + 1
        if not 0 <= next_idx < len(order):
            return  # no-op: can't move either way

        graph_type = order[next_idx]
        self._view.set_active_graph_type(graph_type)
        self.action_set_graph_type(graph_type)

    def action_set_graph_type(self, value: GraphType):
        """Set graph type."""
        LOGGER.debug("%s", value)
        if value == self._graph_type:
            self._view.set_active_graph_type(value)
            return

        self._cancel_pending_motion()

        # Clean up old graph while keeping old options mounted for atomic swap
        graph_cls = graph_class_for_type(value)
        if self._graph is not None:
            self._graph.destroy()
            self._graph = None
        old_options = self._graph_options
        self._graph_options = None

        # Set up new populated graph in one pass
        initial_opts = self._graph_options_store.options_for(value, graph_cls.OPTION_PANELS)
        current_item, spectrum, additional_items, reference, dark = self._prepare_graph_inputs()
        with Timer("Graph init (type switch)"):
            self._graph = graph_cls(
                canvas=self._view.plot_area.plot_canvas,
                spectrum=spectrum,
                additional_items=additional_items,
                options=initial_opts,
                current_item=current_item,
                reference=reference,
                dark=dark,
                app_settings=self._settings,
            )
        self._graph_options = self._view.mount_graph_options(
            specs=graph_cls.OPTION_PANELS,
            initial_options=initial_opts,
            on_change=self._on_graph_option_change,
            lim_fetchers=self._graph_lim_fetchers,
            replace=old_options,
            dark_available=dark is not None,
            blackbody_available=bool(getattr(self._graph, 'blackbody_available', True)),
        )
        self._graph_type = value
        self._view.set_active_graph_type(value)
        self._view.set_zoom_disabled(not self._graph.zoomable)

        self._finalize_graph_render('type switch')

    def action_visibility_change(
        self, uids: list[int], mode: Literal['set', 'toggle', 'unset'] = 'toggle'
    ):
        """Change visible status for a list of uids, in given mode."""
        LOGGER.debug("%s, %s", mode, uids)
        try:
            delta = self._state.set_visibility(uids, mode=mode)
        except ValueError:
            LOGGER.debug('bug: unhandled mode %s', mode)
            return
        self._apply_state_change(delta, 'vis change')

    def action_locked_change(
        self, uids: list[int], mode: Literal['set', 'toggle', 'unset'] = 'toggle'
    ):
        """Change locked status for a list of uids, in given mode."""
        LOGGER.debug("%s, %s", mode, uids)
        try:
            delta = self._state.set_locked(uids, mode=mode)
        except ValueError:
            LOGGER.debug('bug: unhandled mode %s', mode)
            return
        self._apply_state_change(delta, 'lock change')

    def _apply_role_change(
        self,
        role: Literal['reference', 'dark'],
        uids: list[int] | Literal['current'] | None,
        mode: Literal['set', 'toggle', 'unset'] = 'toggle',
    ) -> StateChange | None:
        setter = self._state.set_reference if role == 'reference' else self._state.set_dark
        try:
            if uids is None or (isinstance(uids, list) and not uids and mode == 'unset'):
                delta = setter(None, mode=mode)
            else:
                resolved = self._state.resolve_uids(uids, allow_current_live=True)
                if len(resolved) != 1:
                    self._update_status(
                        f'Need exactly one item for {role}, got {len(resolved)}'
                    )
                    return None
                delta = setter(resolved[0], mode=mode)
                if not delta.ok:
                    self._update_status(f'No valid spectrum for {role}.')
                    return None
        except ValueError:
            LOGGER.debug('bug: unhandled mode %s', mode)
            return None
        self._apply_state_change(delta, f'{role} change')
        return delta

    def action_reference_change(
        self,
        uids: list[int] | Literal['current'] | None,
        mode: Literal['set', 'toggle', 'unset'] = 'toggle',
    ):
        """Designate or clear the reference spectrum."""
        LOGGER.debug("%s, %s", mode, uids)
        self._apply_role_change('reference', uids, mode)

    @staticmethod
    def _exposures_differ(spec_a, spec_b) -> bool:
        if spec_a is None or spec_b is None or spec_a.time is None or spec_b.time is None:
            return False
        t_a, t_b = float(spec_a.time), float(spec_b.time)
        return math.isfinite(t_a) and math.isfinite(t_b) and abs(t_a - t_b) > 1e-4

    def action_dark_change(
        self,
        uids: list[int] | Literal['current'] | None,
        mode: Literal['set', 'toggle', 'unset'] = 'toggle',
    ):
        """Designate or clear the dark spectrum."""
        LOGGER.debug("%s, %s", mode, uids)
        delta = self._apply_role_change('dark', uids, mode)
        if (
            delta is not None
            and delta.dark_changed
            and self._exposures_differ(self._state.dark_spectrum, self._state.current_spectrum)
        ):
            self._update_status('Dark set (note: exposure differs from current spectrum)')

    def action_save(self, uids: list[int] | Literal['current'], *, only_dirty: bool = False):
        """Save given uids as raw tobes json."""
        uids = self._state.resolve_uids(uids, allow_current_live=True)
        LOGGER.debug("%s", uids)
        if not uids:
            self._update_status('Nothing to save.')
            return

        def _on_saved(uid: int, file_name: str) -> None:
            delta = self._state.mark_saved(uid, file_name=file_name)
            self._apply_state_change(delta, 'save')

        entries = [(uid, self._state.get_item(uid)) for uid in uids]
        self._update_status(
            self._io.save_items(entries, on_saved=_on_saved, only_dirty=only_dirty)
        )

    def action_plot_save(self):
        """Save current plot as png."""
        current_item = self._state.current
        if current_item is None:
            self._update_status('Nothing to save (yet).')
            return
        canvas = self._view.plot_area.plot_canvas
        if canvas is None:
            LOGGER.debug('no canvas')
            return

        status = self._io.save_plot(
            canvas.figure,
            current_item,
            graph_type=self._graph_type,
        )
        if status is not None:
            self._update_status(status)

    def action_rename(self, uids: list[int] | Literal['current']):
        """Rename given uids."""
        uids = self._state.resolve_uids(uids, allow_current_live=True)
        if len(uids) != 1:
            self._update_status(f'Need exactly one item to rename, got {len(uids)}')
            return

        uid = uids[0]
        item = self._state.get_item(uid)
        if item is None or item.spectrum is None:
            return

        result = simpledialog.askstring(
            "Plot name",
            "Plot name:",
            parent=self._root,
            initialvalue=item.spectrum.name,
        )
        if result is not None:
            delta = self._state.rename(uid, result)
            self._apply_state_change(delta, 'name change')

    def action_select(self, uids: list[int]):
        """Select given uids."""
        uids = self._state.resolve_uids(uids, allow_current_live=True)
        if len(uids) != 1:
            self._update_status(f'Need exactly one item to select, got {len(uids)}')
            return

        delta = self._state.select_uid(uids[0])
        if not delta.ok:
            if delta.reason == 'no_live':
                self._update_status('No live capture (yet)')
            else:
                LOGGER.debug('no entry with uid %d', uids[0])
            return
        self._apply_state_change(delta, 'select')

    def action_delete(self, uids: list[int] | Literal['current', 'all']):
        """Delete given uids."""
        dirty = self._state.dirty_count
        if uids == 'all' and self._settings.confirm_unsaved and dirty > 0:
            if not self._confirm_discard_dirty('Clear history', 'clear all spectra', dirty):
                self._update_status('Clear cancelled.')
                return
        delta = self._state.delete(uids)
        if not delta.ok:
            self._update_status('Nothing to delete.')
            return
        self._apply_state_change(delta, 'deletes')


if __name__ == "__main__":  # pylint: disable=duplicate-code
    def main():
        """Zee main(), like in C."""
        matplotlib.use('TkAgg')

        configure_logging(LogLevel.DEBUG)
        set_level(LogLevel.INFO, 'oceanoptics')  # way less noisy, TY

        try:
            spectrometer = Spectrometer.create("oo:")
        except Exception as ex:  # pylint: disable=broad-exception-caught
            print("No spectrometer available", ex)
            sys.exit(1)

        root = create_hidpi_root()
        gui = PlotGUI(
            root,
            spectrometer=spectrometer,
            initial_data={},
            graph_type=GraphType.LINE,
            refresh_type=RefreshType.ONESHOT,
        )
        gui.start()
        root.mainloop()

    main()
