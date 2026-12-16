"""Shared headless test helpers for PlotGUI and CommonGUI unit tests."""

import threading

from tobes_ui.app_settings import AppSettings
from tobes_ui.common_gui import (
    AcquisitionCallbacks,
    AcquisitionRunner,
    SpectrumPipeline,
    configure_window,
)
from tobes_ui.graph_options import GraphOptionsStore
from tobes_ui.new_plot import PlotGUI
from tobes_ui.plot_state import PlotState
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

    def geometry(self, value):
        """Record window geometry."""
        self.geometry_value = value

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


def make_headless_plot_gui(  # pylint: disable=too-many-arguments,too-many-locals,protected-access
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
    """Create a headless ``PlotGUI`` backed by ``PlotView.headless`` without Tk widgets."""
    headless_root = HeadlessRoot() if root is None else root
    gui = object.__new__(PlotGUI)
    gui._root = headless_root
    gui._pipeline = SpectrumPipeline(raw_only=False)
    gui._acquisition = AcquisitionRunner(
        headless_root,
        spectrometer,
        AcquisitionCallbacks(
            on_spectrum=gui._process_spectrum,
            on_capture_stop=gui._on_capture_stop,
            on_status=gui._update_status,
            on_reset_pipeline=gui._pipeline.reset,
        ),
        refresh_type=refresh_type,
    )
    configure_window(headless_root, PlotGUI.APP_TITLE, gui.action_quit)
    if refresh_type is not None:
        gui._acquisition._state.refresh_type = refresh_type

    gui._settings_store = (
        _MemorySettingsStore() if settings_store is None else settings_store
    )
    app_settings_kwargs = {
        'history_size': history_size,
        'auto_capture': auto_capture,
        'confirm_unsaved': confirm_unsaved,
    }
    if file_template is not None:
        app_settings_kwargs['file_template'] = file_template
    gui._settings = AppSettings(**app_settings_kwargs)
    gui._state = PlotState(history_size=history_size, auto_capture=auto_capture)
    gui._graph_type = graph_type
    gui._graph = graph
    gui._graph_options = None
    gui._graph_options_store = GraphOptionsStore()
    gui._graph_lim_fetchers = {
        'xlim': gui._xlim,
        'ylim': gui._ylim,
    }
    if io is None:
        gui._io = SpectrumIO()
        gui._sync_io_from_settings()
    else:
        gui._io = io
    gui._pending_motion_event = None
    gui._motion_after_id = None
    gui._view = PlotView.headless(
        headless_root,
        toolbar=toolbar,
        history=history,
        capture=capture,
        plot_area=plot_area,
        status_bar=status_bar,
        initial_title=PlotGUI.APP_TITLE,
    )

    return gui
