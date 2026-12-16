#!/usr/bin/env python3
"""New plot window for tobes, learning from wavelength_calibration"""

# pylint: disable=fixme,too-many-lines

from datetime import datetime
import pprint # pylint: disable=unused-import
import sys
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from typing import Literal

import matplotlib
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from tobes_ui.app_options_dialog import show_app_options_dialog
from tobes_ui.app_settings import (
    AppSettings,
    AppSettingsStore,
    DEFAULT_FILE_TEMPLATE,
)
from tobes_ui.controls.capture import CaptureControl
from tobes_ui.controls.integration import IntegrationControl
from tobes_ui.controls.sampling import SamplingControl
from tobes_ui.controls.smoothing import SmoothingControl
from tobes_ui.controls.x_axis_zoom import XAxisZoomControl
from tobes_ui.common import Timer
from tobes_ui.common_gui import CommonGUI
from tobes_ui.graph_options import GraphOptionsPanel, GraphOptionsStore
from tobes_ui.graphs import graph_class_for_type
from tobes_ui.history_treeview import HistoryTreeview
from tobes_ui.logger import LogLevel, configure_logging, LOGGER, set_level
from tobes_ui.plot_state import PlotState, StateChange
from tobes_ui.spectrometer import Spectrometer
from tobes_ui.spectrum_io import SpectrumIO
from tobes_ui.tooltip import ToolTip
from tobes_ui.types import GraphType, RefreshType
from tobes_ui.ui_elements import (
        ActionSpec,
        CollapsibleFrame,
        CollapsiblePanedWindow,
        GraphTypeDropdown,
        Separator,
        create_action_widget,
)
from tobes_ui.wrap_frame import WrapFrame


class PlotGUI(CommonGUI):  # pylint: disable=too-many-instance-attributes,too-many-public-methods
    """New plot GUI."""

    CURSOR_COALESCE_MS = 16
    GRAPH_TYPE_ORDER: tuple[GraphType, ...] = tuple(
        item['graph_key'] for item in GraphTypeDropdown.GRAPHS
    )
    APP_TITLE = "tobes-ui"
    GRAPH_TYPE_NAMES: dict[GraphType, str] = {
        item['graph_key']: item['name'] for item in GraphTypeDropdown.GRAPHS
    }

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        root,
        spectrometer,
        initial_data=None,
        graph_type=GraphType.SPECTRUM,
        refresh_type=RefreshType.DISABLED,
        file_template=None,
        history_size=None,
        *,
        settings_store: AppSettingsStore | None = None,
    ):
        if not initial_data:
            initial_data = {}

        effective_refresh = refresh_type if spectrometer else RefreshType.DISABLED
        initial_refresh = (
            RefreshType.DISABLED
            if effective_refresh == RefreshType.DISABLED
            else RefreshType.NONE
        )

        super().__init__(root, spectrometer, self.APP_TITLE, refresh_type=initial_refresh)
        self._root.protocol("WM_DELETE_WINDOW", self.action_quit)
        self._last_window_title: str | None = self.APP_TITLE

        self._settings_store = (
            AppSettingsStore() if settings_store is None else settings_store
        )
        loaded = self._settings_store.load()
        self._settings = AppSettings(
            history_size=loaded.history_size if history_size is None else history_size,
            file_template=(
                loaded.file_template if file_template is None else file_template
            ),
            export_dpi=loaded.export_dpi,
            auto_capture=loaded.auto_capture,
            confirm_unsaved=loaded.confirm_unsaved,
            skip_save_dialog=loaded.skip_save_dialog,
            export_size_mode=loaded.export_size_mode,
            export_width=loaded.export_width,
            export_height=loaded.export_height,
            rainbow_mode=loaded.rainbow_mode,
            rainbow_image_path=loaded.rainbow_image_path,
        )
        self._state = PlotState(
            history_size=self._settings.history_size,
            auto_capture=self._settings.auto_capture,
        )
        self._graph_type: GraphType | None = None  # current GraphType in use
        self._graph = None  # current tobes_ui.graphs.Graph in use
        self._graph_options = None  # current tobes_ui.graph_options.GraphOptionsPanel in use
        self._graph_options_store = GraphOptionsStore()
        self._graph_lim_fetchers = {
                'xlim': self._xlim,
                'ylim': self._ylim,
        }
        self._file_template = self._settings.file_template
        self._io = SpectrumIO(
            file_template=self._file_template,
            dpi=self._settings.export_dpi,
            skip_save_dialog=self._settings.skip_save_dialog,
            export_size_mode=self._settings.export_size_mode,
            export_width=self._settings.export_width,
            export_height=self._settings.export_height,
        )
        self._capture_flags: dict[str, bool] = {}
        self._pending_motion_event = None
        self._motion_after_id = None

        self._build_ui()

        if 'auto_capture_button' in self._ui_elements:
            self._ui_elements.auto_capture_button.set_state(
                    self._state.auto_capture)
        if 'snap_button' in self._ui_elements:
            self._ui_elements.snap_button.disabled = self._state.auto_capture
        if 'last_spectrum_button' in self._ui_elements:
            self._ui_elements.last_spectrum_button.disabled = not self._state.has_live

        if initial_data:
            delta = self._state.add_loaded_many(initial_data.items())
            self._apply_state_change(delta, 'initial data')
            LOGGER.debug("Initial data: %s", self._state.history)

        if 'graph_type_dropdown' in self._ui_elements:
            self._ui_elements.graph_type_dropdown.set_active(graph_type)
        self.action_set_graph_type(graph_type)
        self._update_bottom_labels()
        self._update_window_title()

        if 'refresh_toggle_button' in self._ui_elements:
            self._ui_elements.refresh_toggle_button.set_state(
                    effective_refresh == RefreshType.CONTINUOUS)
        self._set_refresh_type(effective_refresh)

        self._start_loop()

    def _current_app_settings(self) -> AppSettings:
        return AppSettings(
            history_size=self._state.history_size,
            file_template=(
                self._file_template
                if self._file_template is not None
                else DEFAULT_FILE_TEMPLATE
            ),
            export_dpi=self._io.dpi,
            auto_capture=self._state.auto_capture,
            confirm_unsaved=self._settings.confirm_unsaved,
            skip_save_dialog=self._io.skip_save_dialog,
            export_size_mode=self._io.export_size_mode,
            export_width=self._io.export_width,
            export_height=self._io.export_height,
            rainbow_mode=self._settings.rainbow_mode,
            rainbow_image_path=self._settings.rainbow_image_path,
        )

    def apply_app_settings(
        self, settings: AppSettings, *, persist: bool = True
    ) -> None:
        """Apply updated AppSettings to live state/IO/toolbar and persist them."""
        if settings.history_size != self._state.history_size:
            delta = self._state.set_history_size(settings.history_size)
            self._apply_state_change(delta, 'history size')

        self._file_template = settings.file_template
        self._io.file_template = settings.file_template
        self._io.dpi = settings.export_dpi
        self._io.skip_save_dialog = settings.skip_save_dialog
        self._io.export_size_mode = settings.export_size_mode
        self._io.export_width = settings.export_width
        self._io.export_height = settings.export_height
        self.action_auto_capture_into_history(settings.auto_capture)
        if 'auto_capture_button' in self._ui_elements:
            self._ui_elements.auto_capture_button.set_state(settings.auto_capture)
        self._settings = settings

        if (
            self._graph is not None
            and hasattr(self._graph, 'set_rainbow_source')
            and self._graph.set_rainbow_source(
                settings.rainbow_mode, settings.rainbow_image_path
            )
        ):
            self._graph.redraw()

        if persist:
            try:
                self._settings_store.save(settings)
            except OSError as exc:
                LOGGER.warning("Failed to save application options: %s", exc)
                self._update_status(f'Failed to save application options: {exc}')
            else:
                self._update_status('Application options saved.')

    def _action_app_options(self):
        """Open the Application Options dialog and apply/persist confirmed changes."""
        updated = show_app_options_dialog(
            self._root,
            self._current_app_settings(),
            settings_path=self._settings_store.path,
        )
        if updated is not None:
            self.apply_app_settings(updated)

    def _pre_setup_ui(self):
        super()._pre_setup_ui()

        # FIXME: I hate you, ttk
        style = ttk.Style(self._root)
        style.configure('Flat.TButton', relief="flat", borderwidth=0)
        style.configure('Flat.TCheckbutton', relief="flat", padding=3)
        style.map("Flat.TCheckbutton", relief=[
            ("!selected", "flat"),
            ("selected", "sunken"),
        ])
        style.layout('Flat.TCheckbutton', style.layout('TButton'))

    def _apply_state_change(self, delta: StateChange, descriptor: str = 'state change'):
        """Apply a PlotState delta to HistoryTreeview, controls, labels, and graph."""
        ht = self._ui_elements.get('history_table')
        if ht is not None:
            if delta.live_added:
                ht.add_item(self._state.live_item, position=0, select=False)
            for item in delta.removed:
                ht.delete_item(item)
            for item in delta.added:
                ht.add_item(item, select=False)
            for item in delta.updated:
                ht.update_item(item)

        history_changed = any(
            (delta.live_added, delta.added, delta.removed, delta.updated)
        )
        if (
            history_changed
            and 'main_frame' in self._ui_elements
            and 'history_frame' in self._ui_elements
            and hasattr(self._ui_elements.main_frame, 'refresh_collapsible_bounds')
        ):
            self._ui_elements.main_frame.refresh_collapsible_bounds(
                self._ui_elements.history_frame
            )

        if 'last_spectrum_button' in self._ui_elements:
            self._ui_elements.last_spectrum_button.disabled = not self._state.has_live

        if delta.redraw and self._graph is not None:
            self._redraw_graph(descriptor)
        else:
            if delta.current_changed and ht is not None:
                ht.select_item(self._state.current)
            if delta.live_added or delta.added or delta.removed or delta.current_changed:
                self._update_bottom_labels()
            self._update_window_title()

    def _setup_ui(self):
        self._root.grid_rowconfigure(0, weight=0)
        self._root.grid_rowconfigure(1, weight=1)
        self._root.grid_rowconfigure(2, weight=0)

        self._root.grid_columnconfigure(0, weight=1)

        # Icon frame...
        icon_frame = self._setup_icon_frame(self._root)
        icon_frame.grid(row=0, column=0, sticky="ew")

        # Main frame ...
        main_frame = self._setup_main_frame(self._root)
        main_frame.grid(row=1, column=0, sticky="nsew")

        bottom_frame = self._setup_bottom_frame(self._root)
        bottom_frame.grid(row=2, column=0, sticky="ew")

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
                (
                    'graph_type_dropdown',
                    lambda parent: GraphTypeDropdown(parent, on_change=self.action_set_graph_type),
                ),
                ActionSpec(
                    'graph_options_toggle_button', 'graph_opts', 'Graph options',
                    self.action_show_graph_options_panel, ('<F4>',), toggle=True,
                ),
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
                    lambda: self.action_history_move(absolute=0), ('<Alt-Up>', '<Alt-Home>'),
                ),
                ActionSpec(
                    'history_back_button', 'hist_back', 'Go back in history',
                    lambda: self.action_history_move(relative=-1),
                    ('<Alt-Left>', '<Control-Prior>'),
                ),
                ActionSpec(
                    'history_forward_button', 'hist_forward', 'Go forward in history',
                    lambda: self.action_history_move(relative=1),
                    ('<Alt-Right>', '<Control-Next>'),
                ),
                ActionSpec(
                    'history_end_button', 'hist_end', 'Go to the end of history',
                    lambda: self.action_history_move(absolute=-1), ('<Alt-Down>', '<Alt-End>'),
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

    def _setup_icon_frame(self, parent):
        frame = tk.Frame(parent)

        self._create_button_groups(frame, self._toolbar_action_groups())

        # Extra key bindings (non-button graph-switching shortcuts).
        self._root.bind('<F7>', lambda _e: self.action_switch_graph_type(prev=True))
        self._root.bind('<F8>', lambda _e: self.action_switch_graph_type(prev=False))

        return frame

    def _create_button_groups(self, frame, tool_groups, stretch_sep_last=True):
        """Creates button groups within a given frame."""
        col = 0
        non_empty_groups = [group for group in tool_groups if group]

        for gi, group in enumerate(non_empty_groups):
            if gi != 0:
                if stretch_sep_last and gi == len(non_empty_groups) - 1:
                    stretch_sep = tk.Frame(frame)
                    stretch_sep.grid(row=0, column=col, sticky='nsew')
                    frame.grid_columnconfigure(col, weight=1)
                    col += 1
                else:
                    sep = Separator(frame)
                    sep.grid(row=0, column=col, sticky='ns', padx=3, pady=2)
                    col += 1

            for tool in group:
                if isinstance(tool, ActionSpec):
                    widget = create_action_widget(frame, tool, root=self._root)
                    self._ui_elements[tool.name] = widget
                else:
                    ui_element, factory = tool
                    widget = factory(frame)
                    if ui_element:
                        self._ui_elements[ui_element] = widget

                widget.grid(row=0, column=col, padx=1, pady=1)
                col += 1


    def _setup_main_frame(self, parent):
        main_frame = CollapsiblePanedWindow(
            parent, orient="horizontal", max_collapsible_fraction=0.5
        )
        main_frame.grid(row=0, column=0, sticky="nsew")

        uie = self._ui_elements

        uie.main_frame = main_frame

        uie.history_frame = self._setup_history_frame(main_frame)

        plot_and_opt_frame = CollapsibleFrame(main_frame, orient="vertical")
        uie.plot_and_opt_frame = plot_and_opt_frame

        uie.graph_options_frame = self._setup_graph_options_frame(plot_and_opt_frame)
        uie.capture_options_frame = self._setup_capture_options_frame(plot_and_opt_frame)
        uie.plot_frame = self._setup_plot_frame(plot_and_opt_frame)

        plot_and_opt_frame.set_main(uie.plot_frame)
        uie.plot_frame.update_idletasks() # rightsizing.
        main_frame.set_main(plot_and_opt_frame)

        return main_frame

    def _setup_history_frame(self, parent):
        outer_frame = tk.Frame(parent)
        # do NOT call grid(), this is managed by CollapsiblePanedWindow

        outer_frame.grid_columnconfigure(0, weight=1)  # everything
        outer_frame.grid_rowconfigure(1, weight=1)  # frame

        top_vsep = Separator(outer_frame, orient="horizontal")
        top_vsep.grid(row=0, column=0, sticky='ew')

        frame = tk.Frame(outer_frame)
        frame.grid(row=1, column=0, sticky='nsew')
        frame.grid_columnconfigure(0, weight=1)  # everything
        frame.grid_rowconfigure(2, weight=1)  # tree_frame

        label = ttk.Label(frame, text="History")
        label.grid(row=0, column=0, sticky="n", pady=5)

        buttons = tk.Frame(frame)
        buttons.grid(row=1, column=0, sticky="n")
        buttons.grid_columnconfigure(0, weight=1)  # everything

        self._create_button_groups(
            buttons, self._history_action_groups(), stretch_sep_last=False
        )

        tree_frame = tk.Frame(frame)
        tree_frame.grid(row=2, column=0, sticky='nsew')
        tree_frame.grid_rowconfigure(0, weight=1)  # tree
        tree_frame.grid_columnconfigure(0, weight=1)  # tree

        tree = HistoryTreeview(tree_frame, plot_window=self)

        scrollbar = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)

        self._ui_elements.history_table = tree
        self._ui_elements.history_scrollbar = scrollbar

        tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

        bot_vsep = Separator(outer_frame, orient="horizontal")
        bot_vsep.grid(row=3, column=0, sticky='ew')

        return outer_frame

    def _setup_plot_frame(self, parent):
        plot_frame = tk.Frame(parent)
        # do NOT call grid(), this is managed by CollapsiblePanedWindow

        uie = self._ui_elements

        uie.plot = self._setup_plot(plot_frame)
        uie.plot.grid(row=1, column=0, sticky='nsew')
        # Note: alt for rightsizing is to set padx=1,pady=1 on the plot, and then clear it after()

        # When mouse over, set focus...
        uie.plot.bind('<Enter>', lambda _event: self._ui_elements.plot.focus_set())

        canvas = self._ui_elements.plot_canvas
        axis = canvas.figure.axes[0]
        uie.xaxis_zoom = XAxisZoomControl(plot_frame, canvas, axis)
        uie.xaxis_zoom.grid(row=2, column=0, sticky='nsew', padx=0, pady=0)

        plot_frame.grid_columnconfigure(0, weight=1)
        plot_frame.grid_rowconfigure(1, weight=1)

        return plot_frame

    def _setup_plot(self, parent):
        fig = Figure()
        fig.add_subplot(111)  # ax

        canvas = FigureCanvasTkAgg(fig, parent)

        fig.set_layout_engine('compressed')

        canvas.mpl_connect('scroll_event', self._on_plot_scroll)
        canvas.mpl_connect('motion_notify_event', self._on_plot_motion)
        canvas.mpl_connect('axes_leave_event', self._on_plot_leave)
        # FIXME: enable when ready
        #canvas.mpl_connect('key_press_event', self._on_keypress)

        self._ui_elements.plot_canvas = canvas

        return canvas.get_tk_widget()

    def _on_plot_scroll(self, event):
        if 'xaxis_zoom' in self._ui_elements:
            self._ui_elements.xaxis_zoom.scroll_handler(event)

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
        if self._graph is None or self._closed:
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
        if event is None or self._graph is None or self._closed:
            return
        if self._graph.on_motion(event):
            self._graph.redraw_cursor()

    def _on_plot_leave(self, event):
        self._cancel_pending_motion()
        if self._graph is not None and not self._closed and self._graph.on_leave(event):
            self._graph.redraw_cursor()

    def _setup_graph_options_frame(self, parent):
        outer = tk.Frame(parent)
        # do NOT call grid(), this is managed by CollapsiblePanedWindow
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(1, weight=1)

        vsep = Separator(outer, orient="horizontal")
        vsep.grid(row=0, column=0, sticky='ew')

        inner = tk.Frame(outer)
        inner.grid_columnconfigure(0, weight=1)
        inner.grid_rowconfigure(0, weight=1)
        inner.grid(row=1, column=0, sticky='nsew')
        self._ui_elements.graph_options_inner_frame = inner

        return outer

    def _max_fps_limits(self, sm) -> tuple[float, float]:
        """Return (min_fps, max_fps) from spectrometer metadata or CaptureControl defaults."""
        default_min, default_max = CaptureControl.DEFAULT_MAX_FPS_LIMITS
        if not hasattr(sm, 'property_info'):
            return CaptureControl.DEFAULT_MAX_FPS_LIMITS
        info = sm.property_info('max_fps')
        if not info:
            return CaptureControl.DEFAULT_MAX_FPS_LIMITS
        raw_min = info.get('min')
        raw_max = info.get('max')
        min_fps = float(raw_min) if raw_min is not None else default_min
        max_fps = float(raw_max) if raw_max is not None else default_max
        if min_fps > max_fps:
            return CaptureControl.DEFAULT_MAX_FPS_LIMITS
        return (min_fps, max_fps)

    def _setup_capture_options_frame(self, parent):  # pylint: disable=too-many-locals
        cof_outer = tk.Frame(parent)
        # do NOT call grid(), this is managed by CollapsiblePanedWindow
        cof_outer.grid_columnconfigure(0, weight=1)
        cof_outer.grid_rowconfigure(1, weight=1)

        vsep = Separator(cof_outer, orient="horizontal")
        vsep.grid(row=0, column=0, sticky='ew')

        if self.refresh_type == RefreshType.DISABLED:
            cof = tk.Frame(cof_outer)
            cof.grid(row=1, column=0, sticky='nsew', padx=5, pady=5)
            cof.grid_columnconfigure(0, weight=1)
            cof.grid_rowconfigure(1, weight=1)

            msg = (
                "No spectrometer, no options."
                if self._spectrometer is None
                else "Capture disabled, no options."
            )
            l = ttk.Label(cof,
                          text=msg,
                          justify=tk.CENTER,
                          anchor='center')
            l.grid(row=0, column=0, sticky='nsew')
            return cof_outer

        def _on_height_change(_height: int) -> None:
            if hasattr(parent, 'update_collapsible_size'):
                parent.update_collapsible_size(cof_outer)

        cof = WrapFrame(cof_outer, padx=5, pady=5, on_height_change=_on_height_change)
        cof.grid(row=1, column=0, sticky='nsew', padx=5, pady=5)

        sm = self._spectrometer
        initial_ic, disabled_minmax = self._initial_integration_config()
        controls = {
            'integration_control': IntegrationControl(
                cof,
                data=initial_ic,
                disabled_minmax=disabled_minmax,
                exposure_limits=self._exposure_limits_ms(),
                on_change=self._apply_integration_ctrl,
            ),
            'sampling_control': SamplingControl(cof,
                                                on_change=self._apply_sampling_ctrl),
            'smoothing_control': SmoothingControl(cof,
                                                  on_change=self._apply_smoothing_ctrl),
        }

        props = sm.properties()
        capture_keys = ('correct_dark_counts', 'correct_nonlinearity', 'max_fps')
        if any(k in props for k in capture_keys):
            initial_cc = {
                k: props[k] for k in capture_keys if k in props and props[k] is not None
            }
            self._capture_flags = {
                k: bool(v) for k, v in initial_cc.items() if k != 'max_fps'
            }
            controls['capture_control'] = CaptureControl(
                cof,
                data=initial_cc,
                show_dark_corr='correct_dark_counts' in props,
                show_nl_corr='correct_nonlinearity' in props,
                show_max_fps='max_fps' in props,
                max_fps_limits=self._max_fps_limits(sm),
                on_change=self._apply_capture_ctrl,
            )

        self._ui_elements.update(controls)
        cof.add_many(controls.values())

        return cof_outer

    def _setup_bottom_frame(self, parent):
        frame = tk.Frame(parent)

        frame.grid_columnconfigure(0, weight=1)

        uie = self._ui_elements

        uie.status_label = ttk.Label(frame, text="", justify=tk.LEFT,
                                                   anchor='nw')
        uie.status_label.grid(row=0, column=0, sticky="nsew", padx=5)
        self._update_status('Initializing...')
        ToolTip(uie.status_label,
                text=lambda: 'Status: ' + uie.status_label.cget('text'), above=True)

        uie.acquisition_label = ttk.Label(frame, text="n/a", justify=tk.LEFT,
                                                          anchor='nw')
        uie.acquisition_label.grid(row=0, column=1, sticky="nsew", padx=5)
        ToolTip(uie.acquisition_label,
                text=lambda: 'Acquisition status: ' + uie.acquisition_label.cget('text'),
                above=True)

        uie.integration_label = ttk.Label(frame, text="n/a", justify=tk.LEFT,
                                                          anchor='nw')
        uie.integration_label.grid(row=0, column=2, sticky="nsew", padx=5)
        ToolTip(uie.integration_label,
                text=lambda: 'Integration time: ' + uie.integration_label.cget('text'),
                above=True)

        uie.history_label = ttk.Label(frame, text="0/0", justify=tk.LEFT,
                                                          anchor='nw')
        uie.history_label.grid(row=0, column=3, sticky="nsew", padx=5)
        ToolTip(uie.history_label,
                text=lambda: 'Acquisition history: ' + uie.history_label.cget('text'),
                above=True)

        return frame

    def _process_spectrum(self, spectrum, usable):
        """Processes captured spectrum"""
        super()._process_spectrum(spectrum, usable)

        # Note: Don't use `spectrum` directly for graphing.
        # Use this._spectrum (that was passed through agg).

        now_str = str(datetime.now()).split(' ')[1]
        if not usable:
            self._update_status(
                    f"[@{now_str}] Got unusable {spectrum.status} spectrum (exp: {spectrum.time}),"
                    " skip.")
            return
        self._update_status(f"[@{now_str}] A new {spectrum.status} spectra appears.")
        delta = self._state.record_live(self._spectrum)
        descriptor = '-> live' if self._state.is_live_current else '-> cached'
        self._apply_state_change(delta, descriptor)

    def _redraw_graph(self, descriptor='generic update'):
        """Redraws graph (and history label), citing given descriptor"""
        current_item = self._state.current

        # Ensure visibility + selection
        if current_item is not None and not current_item.visible:
            current_item.visible = True
            if 'history_table' in self._ui_elements:
                self._ui_elements.history_table.update_item(current_item)
        if 'history_table' in self._ui_elements:
            self._ui_elements.history_table.select_item(current_item)

        additional_items = self._state.additional_visible_items()

        # Graph it
        with Timer(f"Graph update ({descriptor})"):
            if current_item is None:
                self._graph.update(spectrum=None,
                                   additional_items=[],  # No current item, no vegan powers!
                                   current_item=None,
                                   reference=self._state.reference)
            else:
                self._graph.update(spectrum=current_item.spectrum,
                                   additional_items=additional_items,
                                   current_item=current_item,
                                   reference=self._state.reference)

        # Update label & window title
        self._update_bottom_labels()
        self._update_window_title()

        # Sync zoom controller with graph's X axis limits
        if 'xaxis_zoom' in self._ui_elements and self._graph.zoomable:
            xaz = self._ui_elements.xaxis_zoom
            xaz.update_limits(xlim=self._graph.xlim, reset_zoom=xaz.showing_all)

        # Redraw it
        with Timer(f"Graph redraw ({descriptor})"):
            self._graph.redraw()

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
        LOGGER.debug("graph option %s -> %s", key, effective)
        result = self._graph.apply_options(key, effective)
        if result.xlim_changed and self._graph.zoomable and 'xaxis_zoom' in self._ui_elements:
            xaz = self._ui_elements.xaxis_zoom
            xaz.update_limits(
                xlim=self._graph.xlim,
                reset_zoom=result.reset_zoom or xaz.showing_all,
            )
        if result.redraw:
            self._graph.redraw()

    def _update_bottom_labels(self):
        if 'history_label' not in self._ui_elements:
            return

        self._ui_elements.history_label.config(text=self._state.history_label)

        spectrum = self._state.current_spectrum
        if 'acquisition_label' in self._ui_elements:
            self._ui_elements.acquisition_label.config(
                text=spectrum.status if spectrum and spectrum.status is not None else 'n/a'
            )
        if 'integration_label' in self._ui_elements:
            self._ui_elements.integration_label.config(
                text=f'{spectrum.time} ms' if spectrum and spectrum.time is not None else 'n/a'
            )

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
        """Update root window title if the formatted title changed."""
        title = self._format_window_title()
        if title != getattr(self, '_last_window_title', None):
            self._root.title(title)
            self._last_window_title = title

    def _apply_capture_ctrl(self, data):
        """Applies capture control data to spectrometer"""
        LOGGER.debug(data)
        if self._spectrometer is None:
            return
        prop_names = self._get_property_names()
        updates = {k: v for k, v in data.items() if k in prop_names}
        flags = getattr(self, '_capture_flags', None)
        if flags is None:
            flags = {}
            self._capture_flags = flags
        trash_agg_sm = False
        for key, val in updates.items():
            if key != 'max_fps':
                new_val = bool(val)
                if flags.get(key, False) != new_val:
                    trash_agg_sm = True
                flags[key] = new_val
        self._set_spectrometer_properties(updates, reset_agg=trash_agg_sm)

    def _apply_sampling_ctrl(self, data):
        """Applies Sampling Control data"""
        LOGGER.debug(data)
        super()._apply_sampling_ctrl(data)
        delta = self._state.set_live_spectrum(self._spectrum)
        self._spectrum = self._state.live_spectrum
        self._apply_state_change(delta, 'sampling ctrl')

    def _apply_smoothing_ctrl(self, data):
        """Applies Smoothing Control data"""
        LOGGER.debug(data)
        super()._apply_smoothing_ctrl(data)
        delta = self._state.set_live_spectrum(self._spectrum)
        self._spectrum = self._state.live_spectrum
        self._apply_state_change(delta, 'smoothing ctrl')

    def _on_capture_stop(self):
        """Event that runs when capture ist stopped in refresh loop."""
        self.action_set_refresh(self.refresh_type)  # Make sure the UI is consistent.

    def _xlim(self):
        """X axis limits on current graph (min, max)"""
        if self._graph is not None:
            return self._graph.xlim
        return None

    def _ylim(self):
        """Y axis limits on current graph (min, max)"""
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
        """Show live capture"""
        delta = self._state.show_live()
        if not delta.ok:
            self._update_status('No live capture (yet)')
            return
        self._apply_state_change(delta, '-> live')

    def action_history_move(self, relative=None, absolute=None):
        """Move in history by relative amount or to absolute idx."""
        if relative is not None and absolute is not None:
            LOGGER.debug('bug: history move by both: %s,%s', relative, absolute)

        delta = self._state.move_history(relative=relative, absolute=absolute)
        if not delta.ok:
            LOGGER.debug('neither relative, nor absolute; nothing to do')
            return
        self._apply_state_change(delta, 'history move')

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

        self._state.auto_capture = capture
        if 'snap_button' in self._ui_elements:
            self._ui_elements.snap_button.disabled = capture

    def _history_natural_width(self) -> int:
        """Return panel width needed to show full history entry names without truncation."""
        hf = self._ui_elements.get('history_frame')
        ht = self._ui_elements.get('history_table')
        sb = self._ui_elements.get('history_scrollbar')
        base = hf.winfo_reqwidth() if hf is not None else 0
        if ht is None:
            return base
        sb_w = sb.winfo_reqwidth() if sb is not None else 0
        return max(base, ht.natural_width() + sb_w + 4)

    def action_show_history_panel(self, show):
        """Show/hide history panel."""
        if 'main_frame' not in self._ui_elements or 'history_frame' not in self._ui_elements:
            LOGGER.debug("no main frame / history frame")
            return

        if show:
            self._ui_elements.main_frame.set_collapsible(
                self._ui_elements.history_frame,
                max_size=self._history_natural_width,
            )
        else:
            self._ui_elements.main_frame.set_collapsible(None)

    def action_show_capture_options_panel(self, show):
        """Show/hide capture options panel."""
        if ('plot_and_opt_frame' not in self._ui_elements or
            'capture_options_frame' not in self._ui_elements):
            LOGGER.debug("no plot+opt frame / capture options frame")
            return

        if show:
            self._ui_elements.plot_and_opt_frame.set_collapsible(
                    self._ui_elements.capture_options_frame)
            # Poor man's radio button
            if 'graph_options_toggle_button' in self._ui_elements:
                self._ui_elements.graph_options_toggle_button.set_state(False)
        else:
            self._ui_elements.plot_and_opt_frame.set_collapsible(None)

    def action_show_graph_options_panel(self, show):
        """Show/hide graph options panel."""
        if ('plot_and_opt_frame' not in self._ui_elements or
            'graph_options_frame' not in self._ui_elements):
            LOGGER.debug("no plot+opt frame / graph options frame")
            return

        if show:
            self._ui_elements.plot_and_opt_frame.set_collapsible(
                    self._ui_elements.graph_options_frame)
            # Poor man's radio button
            if 'capture_options_toggle_button' in self._ui_elements:
                self._ui_elements.capture_options_toggle_button.set_state(False)
        else:
            self._ui_elements.plot_and_opt_frame.set_collapsible(None)

    def _on_close(self):
        self._cancel_pending_motion()
        super()._on_close()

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
        """Quit button action handler"""
        dirty = self._state.dirty_count
        if self._settings.confirm_unsaved and dirty > 0:
            if not self._confirm_discard_dirty('Quit', 'quit', dirty):
                self._update_status('Quit cancelled.')
                return
        LOGGER.debug("Quitting...")
        self._update_status('Quitting...')
        self._on_close()

    def action_set_refresh(self, value : RefreshType):
        """Set refresh to value."""
        if 'refresh_toggle_button' in self._ui_elements:
            self._ui_elements.refresh_toggle_button.set_state(
                    value == RefreshType.CONTINUOUS)
        self._set_refresh_type(value)

    def action_switch_graph_type(self, prev):
        """Switch graph to previous/next type"""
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
        if 'graph_type_dropdown' in self._ui_elements:
            self._ui_elements.graph_type_dropdown.set_active(graph_type)
        self.action_set_graph_type(graph_type)

    def _on_graph_options_height_change(self, _height: int = 0):
        """Update collapsible pane size when graph options height changes."""
        paned = self._ui_elements.get('plot_and_opt_frame')
        panel = self._ui_elements.get('graph_options_frame')
        if paned is not None and panel is not None and hasattr(paned, 'update_collapsible_size'):
            paned.update_collapsible_size(panel)

    def action_set_graph_type(self, value : GraphType):
        """Set graph type"""
        LOGGER.debug("%s", value)
        if value == self._graph_type:
            return

        self._cancel_pending_motion()

        xaz = None
        if 'xaxis_zoom' in self._ui_elements:
            xaz = self._ui_elements.xaxis_zoom

        # Clean up old
        if self._graph is not None:
            self._graph.destroy()
            self._graph = None
        if self._graph_options is not None:
            self._graph_options.destroy()
            self._graph_options = None

        # Set up new
        graph_cls = graph_class_for_type(value)
        initial_opts = self._graph_options_store.options_for(value, graph_cls.OPTION_PANELS)
        self._graph = graph_cls(
                canvas=self._ui_elements.plot_canvas,
                spectrum=None,
                additional_items=None,
                options=initial_opts)
        if hasattr(self._graph, 'set_rainbow_source'):
            self._graph.set_rainbow_source(
                self._settings.rainbow_mode, self._settings.rainbow_image_path
            )
        if 'graph_options_inner_frame' in self._ui_elements:
            self._graph_options = GraphOptionsPanel(
                    parent=self._ui_elements.graph_options_inner_frame,
                    specs=graph_cls.OPTION_PANELS,
                    initial_options=initial_opts,
                    on_change=self._on_graph_option_change,
                    lim_fetchers=self._graph_lim_fetchers,
                    on_height_change=self._on_graph_options_height_change)
            self._on_graph_options_height_change()
        self._graph_type = value
        if xaz is not None:
            xaz.disabled = not self._graph.zoomable

        self._redraw_graph('type switch')
        self._update_window_title()

    def action_visibility_change(self, uids : list[int],
                                 mode : Literal['set', 'toggle', 'unset'] = 'toggle'):
        """Change visible status for a list of uids, in given mode"""
        LOGGER.debug("%s, %s", mode, uids)
        try:
            delta = self._state.set_visibility(uids, mode=mode)
        except ValueError:
            LOGGER.debug('bug: unhandled mode %s', mode)
            return
        self._apply_state_change(delta, 'vis change')

    def action_locked_change(self, uids : list[int],
                             mode : Literal['set', 'toggle', 'unset'] = 'toggle'):
        """Change locked status for a list of uids, in given mode"""
        LOGGER.debug("%s, %s", mode, uids)
        try:
            delta = self._state.set_locked(uids, mode=mode)
        except ValueError:
            LOGGER.debug('bug: unhandled mode %s', mode)
            return
        self._apply_state_change(delta, 'lock change')

    def action_reference_change(self, uids: list[int] | Literal['current'] | None,
                                mode: Literal['set', 'toggle', 'unset'] = 'toggle'):
        """Designate or clear the reference spectrum."""
        LOGGER.debug("%s, %s", mode, uids)
        try:
            if uids is None or (isinstance(uids, list) and not uids and mode == 'unset'):
                delta = self._state.set_reference(None, mode=mode)
            else:
                resolved = self._state.resolve_uids(uids, allow_current_live=True)
                if len(resolved) != 1:
                    self._update_status(
                        f'Need exactly one item for reference, got {len(resolved)}'
                    )
                    return
                delta = self._state.set_reference(resolved[0], mode=mode)
                if not delta.ok:
                    self._update_status('No valid spectrum for reference.')
                    return
        except ValueError:
            LOGGER.debug('bug: unhandled mode %s', mode)
            return
        self._apply_state_change(delta, 'reference change')

    def action_save(self, uids : list[int] | Literal['current']):
        """Save given uids as raw tobes json"""
        uids = self._state.resolve_uids(uids, allow_current_live=True)
        LOGGER.debug("%s", uids)
        if not uids:
            self._update_status('Nothing to save.')
            return

        def _on_saved(uid: int, file_name: str) -> None:
            delta = self._state.mark_saved(uid, file_name=file_name)
            self._apply_state_change(delta, 'save')

        entries = [(uid, self._state.get_item(uid)) for uid in uids]
        self._update_status(self._io.save_items(entries, on_saved=_on_saved))

    def action_plot_save(self):
        """Save current plot as png"""
        current_item = self._state.current
        if current_item is None:
            self._update_status('Nothing to save (yet).')
            return
        if 'plot_canvas' not in self._ui_elements:
            LOGGER.debug('no canvas')
            return

        status = self._io.save_plot(
            self._ui_elements.plot_canvas.figure,
            current_item,
            graph_type=self._graph_type,
        )
        if status is not None:
            self._update_status(status)

    def action_rename(self, uids : list[int] | Literal['current']):
        """Rename given uids"""
        uids = self._state.resolve_uids(uids, allow_current_live=True)
        if len(uids) != 1:
            self._update_status(f'Need exactly one item to rename, got {len(uids)}')
            return

        uid = uids[0]
        item = self._state.get_item(uid)
        if item is None or item.spectrum is None:
            return

        result = simpledialog.askstring("Plot name", "Plot name:",
                                        parent=self._root,
                                        initialvalue=item.spectrum.name)
        if result is not None:
            delta = self._state.rename(uid, result)
            if uid == self._state.live_item.uid:
                self._spectrum = self._state.live_spectrum
            self._apply_state_change(delta, 'name change')

    def action_select(self, uids : list[int]):
        """Select given uids"""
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

    def action_delete(self, uids : list[int] | Literal['current', 'all']):
        """Delete given uids"""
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


if __name__ == "__main__":
    # pylint: disable=duplicate-code
    def main():
        """Zee main(), like in C"""
        matplotlib.use('TkAgg')

        configure_logging(LogLevel.DEBUG)
        set_level(LogLevel.INFO, 'oceanoptics')  # way less noisy, TY

        try:
            spectrometer = Spectrometer.create("oo:")
        except Exception as ex: # pylint: disable=broad-exception-caught
            print("No spectrometer available", ex)
            sys.exit(1)

        root = tk.Tk()
        PlotGUI(root,
                spectrometer=spectrometer,
                initial_data={},
                graph_type=GraphType.LINE,
                refresh_type=RefreshType.ONESHOT)
        root.mainloop()

    main()
