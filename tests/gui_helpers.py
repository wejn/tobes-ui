"""Shared headless test helpers for PlotGUI and CommonGUI unit tests."""

import threading
from types import SimpleNamespace

from tobes_ui.app_settings import AppSettings
from tobes_ui.common_gui import AcquisitionCallbacks, AcquisitionRunner
from tobes_ui.graph_options import GraphOptionsStore
from tobes_ui.new_plot import PlotGUI
from tobes_ui.plot_state import StateChange
from tobes_ui.plot_view import (
    CaptureWidgets,
    HistoryWidgets,
    PlotAreaWidgets,
    PlotView,
    StatusBarWidgets,
    ToolbarWidgets,
)
from tobes_ui.spectrum_io import SpectrumIO
from tobes_ui.types import GraphType, RefreshType
from tobes_ui.ui_elements import ShortcutRegistry
from tobes_ui.ui_state import UiStateStore
from tobes_ui.window_state import WindowStateStore


class _MemorySettingsStore:
    """In-memory settings store preventing headless tests from touching user config files."""

    def __init__(self, initial: AppSettings | None = None):
        self.path = None
        self.saved: list[AppSettings] = []
        self._current = AppSettings() if initial is None else initial

    def load(self) -> AppSettings:
        """Return currently held in-memory settings."""
        return self._current

    def save(self, settings: AppSettings) -> None:
        """Store updated settings in memory."""
        self._current = settings
        self.saved.append(settings)


class HeadlessRoot:  # pylint: disable=too-many-instance-attributes
    """Minimal headless Tk root stub for GUI unit tests."""

    def __init__(self):
        self.title_value = None
        self.protocols: dict[str, object] = {}
        self.geometry_value = None
        self.minsize_value = None
        self.bindings: dict[str, list[tuple[str, object]]] = {}
        self.after_calls: list[tuple[str, int, object]] = []
        self.cancelled_after_ids: list[str] = []
        self._flushed_after_ids: set[str] = set()
        self.destroy_calls = 0
        self._next_bind_id = 0
        self._next_after_id = 0
        self._lock = threading.Lock()

    def title(self, value):
        """Record window title."""
        self.title_value = value

    def protocol(self, name, func):
        """Record WM protocol callback."""
        self.protocols[name] = func

    def geometry(self, value=None):
        """Record or return window geometry."""
        if value is None:
            return self.geometry_value or ''
        self.geometry_value = value
        return None

    def minsize(self, width, height):
        """Record minimum window size."""
        self.minsize_value = (width, height)

    def bind(self, sequence, func, add=None):
        """Record an event binding, honoring Tk's ``add='+'`` semantics."""
        self._next_bind_id += 1
        funcid = f'cb#{self._next_bind_id}'
        if add == '+':
            self.bindings.setdefault(sequence, []).append((funcid, func))
        else:
            self.bindings[sequence] = [(funcid, func)]
        return funcid

    def fire(self, sequence, event=None):
        """Simulate Tk dispatching ``sequence`` through registered handlers."""
        result = None
        for _fid, fn in list(self.bindings.get(sequence, ())):
            result = fn(event)
            if result == 'break':
                return 'break'
        return result

    def winfo_toplevel(self):
        """Return self as the toplevel window."""
        return self

    def after(self, delay_ms, callback):
        """Record a scheduled Tk ``after`` callback and return its synthetic ID."""
        with self._lock:
            self._next_after_id += 1
            after_id = f'after#{self._next_after_id}'
            self.after_calls.append((after_id, delay_ms, callback))
            return after_id

    def after_cancel(self, after_id):
        """Record cancellation of a scheduled ``after`` callback."""
        with self._lock:
            self.cancelled_after_ids.append(after_id)

    def flush_after(self) -> int:
        """Run queued non-cancelled ``after`` callbacks once and return count."""
        ran = 0
        for after_id, _delay_ms, callback in list(self.after_calls):
            if after_id in self.cancelled_after_ids or after_id in self._flushed_after_ids:
                continue
            self._flushed_after_ids.add(after_id)
            callback()
            ran += 1
        return ran

    def destroy(self):
        """Record window destruction."""
        self.destroy_calls += 1


class _FakeGraphOptionsPanel:  # pylint: disable=too-few-public-methods
    """Headless GraphOptionsPanel double recording mounted specs and handlers."""

    def __init__(
        self, specs, initial_options, on_change, lim_fetchers, *,
        dark_available: bool = False, blackbody_available: bool = True,
    ):  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self.specs = specs
        self.initial_options = initial_options
        self.on_change = on_change
        self.lim_fetchers = lim_fetchers
        self.dark_available = bool(dark_available)
        self.blackbody_available = bool(blackbody_available)
        self.destroyed = False

    def set_dark_available(self, available: bool) -> None:
        """Record dark availability updates in headless tests."""
        self.dark_available = bool(available)

    def set_blackbody_available(self, available: bool) -> None:
        """Record blackbody availability updates in headless tests."""
        self.blackbody_available = bool(available)

    def destroy(self) -> None:
        """Mark panel destroyed."""
        self.destroyed = True


class FakeAcquisitionRunner(AcquisitionRunner):
    """Non-threaded AcquisitionRunner test double supporting headless refresh modes."""

    def __init__(
        self,
        root,
        spectrometer=None,
        callbacks: AcquisitionCallbacks | None = None,
        *,
        refresh_type: RefreshType = RefreshType.DISABLED,
    ):
        if callbacks is None:
            callbacks = AcquisitionCallbacks(
                on_spectrum=lambda *_a: None,
                on_capture_stop=lambda: None,
                on_status=lambda _m: None,
            )
        super().__init__(root, spectrometer, callbacks, refresh_type=refresh_type)
        self._fake_refresh_type = refresh_type

    @property
    def refresh_type(self) -> RefreshType:
        """Configured headless refresh mode without requiring a hardware spectrometer."""
        return self._fake_refresh_type

    def set_refresh_type(self, rt: RefreshType) -> None:
        """Update headless refresh mode without spawning threads or event polling."""
        self._fake_refresh_type = rt

    def start(self) -> None:
        """No-op start in headless test double."""

    def close(self, timeout: float | None = None) -> None:
        """Mark runner closed without joining worker threads."""
        del timeout
        self._state.closed = True


class FakePlotView:  # pylint: disable=too-many-instance-attributes,too-many-public-methods
    """Headless PlotView test double mirroring the full PlotView surface."""

    def __init__(
        self,
        root,
        *,
        toolbar: ToolbarWidgets | None = None,
        history: HistoryWidgets | None = None,
        capture: CaptureWidgets | None = None,
        plot_area: PlotAreaWidgets | None = None,
        status_bar: StatusBarWidgets | None = None,
        initial_title: str | None = None,
    ):  # pylint: disable=too-many-arguments
        self.root = root
        self.shortcuts = ShortcutRegistry()
        self.toolbar = ToolbarWidgets() if toolbar is None else toolbar
        self.history = HistoryWidgets() if history is None else history
        self.capture = CaptureWidgets() if capture is None else capture
        self.plot_area = PlotAreaWidgets() if plot_area is None else plot_area
        self.status_bar = (
            StatusBarWidgets(last_window_title=initial_title)
            if status_bar is None
            else status_bar
        )
        if self.status_bar.last_window_title is None:
            self.status_bar.last_window_title = initial_title
        self.reload_icons_calls = 0
        self.history_visible = False
        self.capture_options_visible = False
        self.graph_options_visible = False
        self.history_sash: int | None = None
        self.history_item_colors: dict[int, str] | None = None

    def build(self, _config) -> None:
        """Accept config cleanly without creating Tk widgets."""

    def reload_icons(self) -> None:
        """Record an icon reload request in headless tests."""
        self.reload_icons_calls += 1

    def set_status(self, message: str) -> None:
        """Update status label stub when present."""
        if self.status_bar.status_label is not None:
            self.status_bar.status_label.config(text=message)

    def set_window_title(self, title: str) -> None:
        """Update root window title if it changed."""
        if title != self.status_bar.last_window_title:
            self.root.title(title)
            self.status_bar.last_window_title = title

    def set_bottom_labels(self, history_label: str, spectrum) -> None:
        """Synchronize bottom bar label stubs when provided."""
        sb = self.status_bar
        if sb.history_label is not None:
            sb.history_label.config(text=history_label)
        if sb.acquisition_label is not None:
            status_txt = (
                spectrum.status
                if spectrum is not None and spectrum.status is not None
                else 'n/a'
            )
            sb.acquisition_label.config(text=status_txt)
        if sb.integration_label is not None:
            int_txt = (
                f'{spectrum.time} ms'
                if spectrum is not None and spectrum.time is not None
                else 'n/a'
            )
            sb.integration_label.config(text=int_txt)

    def set_auto_capture_state(self, enabled: bool) -> None:
        """Sync auto-capture and snap button stubs when provided."""
        tb = self.toolbar
        if tb.auto_capture_button is not None:
            tb.auto_capture_button.set_state(enabled)
        if tb.snap_button is not None:
            tb.snap_button.disabled = enabled

    def set_refresh_state(self, active: bool) -> None:
        """Sync refresh toggle button stub when provided."""
        btn = self.toolbar.refresh_toggle_button
        if btn is not None:
            btn.set_state(active)

    def set_has_live(self, has_live: bool) -> None:
        """Sync go-to-live button stub when provided."""
        btn = self.history.last_spectrum_button
        if btn is not None:
            btn.disabled = not has_live

    def set_integration_time(self, integration_time) -> None:
        """Sync integration readout stub when provided."""
        ctrl = self.capture.integration_control
        if ctrl is not None:
            ctrl.integration_time = integration_time

    def set_active_graph_type(self, graph_type: GraphType) -> None:
        """Sync graph type radio button stubs when provided."""
        PlotView.set_active_graph_type(self, graph_type)  # type: ignore[arg-type]

    def sync_history_delta(
        self, delta: StateChange, live_item, has_live: bool
    ) -> None:
        """Apply a PlotState delta to optional HistoryTreeview stub and live button."""
        table = self.history.table
        if table is not None:
            if delta.live_added:
                table.add_item(live_item, position=0, select=False)
            for item in delta.removed:
                table.delete_item(item)
            for op_name, group in (('add_item', delta.added), ('update_item', delta.updated)):
                handler = getattr(table, op_name)
                for item in group:
                    if op_name == 'add_item':
                        handler(item, select=False)
                    else:
                        handler(item)
        if (
            self.plot_area.main_frame is not None
            and self.history.frame is not None
            and any((delta.live_added, delta.added, delta.removed, delta.updated))
        ):
            self.plot_area.main_frame.refresh_collapsible_bounds(self.history.frame)
        self.set_has_live(has_live)

    def select_history_item(self, item) -> None:
        """Forward selection to optional HistoryTreeview stub."""
        if self.history.table is not None:
            self.history.table.select_item(item)

    def see_current_history_item(self) -> None:
        """Forward current-row reveal to optional HistoryTreeview stub."""
        table = self.history.table
        see_current = getattr(table, 'see_current', None)
        if callable(see_current):
            see_current()

    def update_history_item(self, item) -> None:
        """Forward item update to optional HistoryTreeview stub."""
        if self.history.table is not None:
            self.history.table.update_item(item)

    def set_history_item_colors(self, colors: dict[int, str] | None) -> None:
        """Record overlay curve color swatches and forward to optional HistoryTreeview stub."""
        self.history_item_colors = None if colors is None else dict(colors)
        table = self.history.table
        setter = getattr(table, 'set_item_colors', None)
        if callable(setter):
            setter(colors)

    def history_natural_width(self) -> int:
        """Compute natural history panel width from optional stubs."""
        base = self.history.frame.winfo_reqwidth() if self.history.frame is not None else 0
        if self.history.table is None:
            return base
        sb_w = (
            self.history.scrollbar.winfo_reqwidth()
            if self.history.scrollbar is not None
            else 0
        )
        return max(base, self.history.table.natural_width() + sb_w + 4)

    def show_history_panel(self, show: bool) -> None:
        """Show/hide optional history container stub."""
        self.history_visible = bool(show)
        if self.plot_area.main_frame is not None and self.history.frame is not None:
            if show:
                self.plot_area.main_frame.set_collapsible(
                    self.history.frame, max_size=self.history_natural_width
                )
            else:
                self.plot_area.main_frame.set_collapsible(None)

    def show_capture_options_panel(self, show: bool) -> None:
        """Show/hide optional capture panel stub."""
        self.capture_options_visible = bool(show)
        if self.plot_area.plot_and_opt_frame is not None and self.capture.frame is not None:
            self.plot_area.plot_and_opt_frame.show_collapsible(
                self.capture.frame, bool(show)
            )

    def show_graph_options_panel(self, show: bool) -> None:
        """Show/hide optional graph options panel stub."""
        self.graph_options_visible = bool(show)
        if (
            self.plot_area.plot_and_opt_frame is not None
            and self.plot_area.graph_options_frame is not None
        ):
            self.plot_area.plot_and_opt_frame.show_collapsible(
                self.plot_area.graph_options_frame, bool(show)
            )

    def history_panel_visible(self) -> bool:
        """Return whether fake history panel is open."""
        return self.history_visible

    def capture_options_panel_visible(self) -> bool:
        """Return whether fake capture options panel is open."""
        return self.capture_options_visible

    def graph_options_panel_visible(self) -> bool:
        """Return whether fake graph options panel is open."""
        return self.graph_options_visible

    def get_history_sash(self) -> int | None:
        """Return fake history sash position."""
        return self.history_sash

    def set_history_sash(self, pos: int) -> None:
        """Store fake history sash position."""
        self.history_sash = int(pos)

    def update_graph_options_height(self, _height: int = 0) -> None:
        """Update optional collapsible pane size stub."""
        if (
            self.plot_area.plot_and_opt_frame is not None
            and self.plot_area.graph_options_frame is not None
        ):
            self.plot_area.plot_and_opt_frame.update_collapsible_size(
                self.plot_area.graph_options_frame
            )

    def mount_graph_options(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, specs, initial_options, on_change, lim_fetchers, *, replace=None,
        dark_available: bool = False, blackbody_available: bool = True,
    ) -> _FakeGraphOptionsPanel:
        """Return headless graph options panel stub without building Tk widgets."""
        if replace is not None:
            replace.destroy()
        return _FakeGraphOptionsPanel(
            specs, initial_options, on_change, lim_fetchers,
            dark_available=dark_available, blackbody_available=blackbody_available,
        )

    def set_zoom_disabled(self, disabled: bool) -> None:
        """Update optional X-axis zoom stub disabled flag."""
        if self.plot_area.xaxis_zoom is not None:
            self.plot_area.xaxis_zoom.disabled = disabled

    def sync_zoom_limits(self, xlim, *, reset_zoom: bool) -> None:
        """Forward zoom limits to optional X-axis zoom stub."""
        if self.plot_area.xaxis_zoom is not None:
            self.plot_area.xaxis_zoom.update_limits(xlim=xlim, reset_zoom=reset_zoom)

    def zoom_showing_all(self) -> bool:
        """Return showing_all from optional X-axis zoom stub."""
        if self.plot_area.xaxis_zoom is not None:
            return bool(self.plot_area.xaxis_zoom.showing_all)
        return False

    def handle_plot_scroll(self, event) -> None:
        """Forward scroll event to optional X-axis zoom stub."""
        if self.plot_area.xaxis_zoom is not None:
            self.plot_area.xaxis_zoom.scroll_handler(event)

    def handle_plot_button_press(self, event) -> bool:
        """Forward button press event to optional X-axis zoom stub."""
        zoom = self.plot_area.xaxis_zoom
        handler = getattr(zoom, 'button_press_handler', None)
        return bool(handler(event)) if callable(handler) else False

    def handle_plot_pan_motion(self, event) -> bool:
        """Forward pan motion event to optional X-axis zoom stub."""
        zoom = self.plot_area.xaxis_zoom
        handler = getattr(zoom, 'motion_handler', None)
        return bool(handler(event)) if callable(handler) else False

    def handle_plot_button_release(self, event) -> bool:
        """Forward button release event to optional X-axis zoom stub."""
        zoom = self.plot_area.xaxis_zoom
        handler = getattr(zoom, 'button_release_handler', None)
        return bool(handler(event)) if callable(handler) else False


def attach_fake_view_widgets(view) -> None:
    """Populate lightweight non-Tk stubs on a real PlotView when build() is monkeypatched."""
    view.toolbar.refresh_toggle_button = SimpleNamespace(set_state=lambda _v: None)
    view.toolbar.auto_capture_button = SimpleNamespace(set_state=lambda _v: None)
    view.toolbar.snap_button = SimpleNamespace(disabled=False)
    view.toolbar.graph_type_buttons = {
        gt: SimpleNamespace(set_state=lambda _v: None) for gt in GraphType
    }
    view.history.last_spectrum_button = SimpleNamespace(disabled=False)
    view.history.table = SimpleNamespace(
        add_item=lambda *_a, **_kw: None,
        delete_item=lambda *_a, **_kw: None,
        update_item=lambda *_a, **_kw: None,
        select_item=lambda *_a, **_kw: None,
        see_current=lambda *_a, **_kw: None,
        set_item_colors=lambda *_a, **_kw: False,
    )
    view.plot_area.plot_canvas = SimpleNamespace()
    view.plot_area.xaxis_zoom = SimpleNamespace(
        disabled=False,
        showing_all=False,
        is_panning=False,
        update_limits=lambda *_a, **_kw: None,
        scroll_handler=lambda *_a, **_kw: None,
        button_press_handler=lambda *_a, **_kw: False,
        motion_handler=lambda *_a, **_kw: False,
        button_release_handler=lambda *_a, **_kw: False,
    )
    view.status_bar.status_label = SimpleNamespace(config=lambda **_kw: None)
    view.status_bar.acquisition_label = SimpleNamespace(config=lambda **_kw: None)
    view.status_bar.integration_label = SimpleNamespace(config=lambda **_kw: None)
    view.status_bar.history_label = SimpleNamespace(config=lambda **_kw: None)


def make_headless_plot_gui(  # pylint: disable=too-many-arguments,too-many-locals
    *,
    root=None,
    spectrometer=None,
    refresh_type: RefreshType = RefreshType.DISABLED,
    graph=None,
    graph_type: GraphType | None = GraphType.LINE,
    history_size: int = 50,
    auto_capture: bool = True,
    confirm_unsaved: bool = True,
    file_template: str | None = None,
    io: SpectrumIO | None = None,  # pylint: disable=invalid-name
    settings_store=None,
    toolbar: ToolbarWidgets | None = None,
    history: HistoryWidgets | None = None,
    capture: CaptureWidgets | None = None,
    plot_area: PlotAreaWidgets | None = None,
    status_bar: StatusBarWidgets | None = None,
) -> PlotGUI:
    """Create a headless ``PlotGUI`` via real dependency injection without Tk widgets."""
    headless_root = HeadlessRoot() if root is None else root
    store = _MemorySettingsStore(
        AppSettings(
            history_size=history_size,
            auto_capture=auto_capture,
            confirm_unsaved=confirm_unsaved,
            **(
                {'file_template': file_template}
                if file_template is not None
                else {}
            ),
        )
    ) if settings_store is None else settings_store
    fake_view = FakePlotView(
        headless_root,
        toolbar=toolbar,
        history=history,
        capture=capture,
        plot_area=plot_area,
        status_bar=status_bar,
        initial_title=PlotGUI.APP_TITLE,
    )
    acquisition = (
        FakeAcquisitionRunner(headless_root, None, refresh_type=refresh_type)
        if spectrometer is None
        else None
    )
    return PlotGUI(
        headless_root,
        spectrometer,
        graph_type=graph_type,
        refresh_type=refresh_type,
        file_template=file_template,
        history_size=history_size,
        settings_store=store,
        graph_options_store=GraphOptionsStore(),
        window_state_store=WindowStateStore(),
        ui_state_store=UiStateStore(),
        view=fake_view,
        acquisition=acquisition,
        io=io,
        initial_graph=graph,
    )
