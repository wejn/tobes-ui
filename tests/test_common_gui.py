"""Headless unit tests for AcquisitionRunner, SpectrumPipeline, and GUI lifecycle."""

import logging
import threading
import time
import tkinter as tk
from types import SimpleNamespace

import pytest

from tobes_ui.common_gui import (
    AcquisitionCallbacks,
    AcquisitionRunner,
    DEFAULT_GEOMETRY,
    DEFAULT_MINSIZE,
    SpectrumPipeline,
    close_window,
    configure_window,
)
from tobes_ui.graph_options import GraphOptionsStore
from tobes_ui.logger import LOGGER
from tobes_ui.new_plot import PlotGUI
from tobes_ui.spectrometer import CaptureError, ExposureMode
from tobes_ui.types import GraphType, RefreshType
from tobes_ui.wavelength_calibration import WavelengthCalibrationGUI

from tests.gui_helpers import HeadlessRoot as _FakeRoot, make_headless_plot_gui
from tests.test_graph_options import make_spectrum

# pylint: disable=missing-function-docstring,missing-class-docstring,protected-access
# pylint: disable=too-few-public-methods,too-many-instance-attributes,too-many-arguments,too-many-lines


class _FakeSpectrometer:
    """Configurable fake spectrometer for headless acquisition threading tests."""

    def __init__(self, props=None, stream_fn=None):
        self._props = dict(props) if props is not None else {
            'exposure_mode': ExposureMode.AUTOMATIC,
            'exposure_time': 10000,
            'auto_min_exposure_time': 1000,
            'auto_max_exposure_time': 500000,
            'max_fps': 10.0,
            'correct_dark_counts': False,
            'correct_nonlinearity': False,
        }
        self._stream_fn = stream_fn
        self.properties_calls = 0
        self.set_many_calls = []  # list of (thread_ident, dict)
        self.cleanup_calls = 0
        self.stream_calls = 0
        self.stream_entered = threading.Event()
        self.set_many_error = None
        self.set_many_event = threading.Event()

    def properties(self):
        self.properties_calls += 1
        return dict(self._props)

    def property_get(self, name):
        return self._props[name]

    def property_getdef(self, name, default):
        return self._props.get(name, default)

    def property_set(self, name, value):
        self._props[name] = value

    def properties_set_many(self, updates):
        self.set_many_calls.append((threading.get_ident(), dict(updates)))
        if self.set_many_error is not None:
            self.set_many_event.set()
            raise self.set_many_error
        self._props.update(updates)
        self.set_many_event.set()

    def stream_data(self, where_to):
        self.stream_calls += 1
        self.stream_entered.set()
        if self._stream_fn is not None:
            return self._stream_fn(where_to)
        return self

    def cleanup(self):
        self.cleanup_calls += 1


class _TestGUI:
    """Concrete headless window harness composing AcquisitionRunner and SpectrumPipeline."""

    def __init__(
        self,
        root,
        spectrometer,
        title="Test GUI",
        *,
        refresh_type=None,
        shutdown_timeout=2.0,
        auto_start=False,
        on_process_spectrum=None,
        raw_only=False,
    ):
        self._root = root
        self.lifecycle_log = []
        self.processed_spectra = []
        self.stop_calls = 0
        self.status_messages = []
        self._spectrum = None
        self._on_process_spectrum = on_process_spectrum
        self._pipeline = SpectrumPipeline(raw_only=raw_only)
        self._acquisition = AcquisitionRunner(
            root,
            spectrometer,
            AcquisitionCallbacks(
                on_spectrum=self._dispatch_spectrum,
                on_capture_stop=self._dispatch_capture_stop,
                on_status=self._dispatch_status,
                on_reset_pipeline=self._pipeline.reset,
            ),
            refresh_type=refresh_type,
            shutdown_timeout=shutdown_timeout,
        )
        configure_window(root, title, self._on_close)
        self._sub_state = 'initialized'
        if auto_start:
            self._start()

    @property
    def refresh_type(self):
        return self._acquisition.refresh_type

    def _pre_setup_ui(self):
        self.lifecycle_log.append(
            ('pre_setup_ui', self._sub_state, self._acquisition.worker_thread)
        )

    def _setup_ui(self):
        self.lifecycle_log.append(
            ('setup_ui', self._sub_state, self._acquisition.worker_thread)
        )

    def _start(self):
        self._pre_setup_ui()
        self._setup_ui()
        self._update_status('Ready.')
        self._acquisition.start()

    def _dispatch_spectrum(self, spectrum, usable):
        self._process_spectrum(spectrum, usable)

    def _dispatch_capture_stop(self):
        self._on_capture_stop()

    def _dispatch_status(self, message):
        self._update_status(message)

    def _process_spectrum(self, spectrum, usable):
        if usable:
            self._spectrum = self._pipeline.push(spectrum)
        self.processed_spectra.append((spectrum, usable))
        if self._on_process_spectrum is not None:
            self._on_process_spectrum(spectrum, usable)

    def _on_capture_stop(self):
        self.stop_calls += 1

    def _update_status(self, message):
        self.status_messages.append(message)

    def close(self):
        self._on_close()

    def _on_close(self):
        close_window(self._root, self._acquisition)


def _wait_for(predicate, timeout=2.0, interval=0.005):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


# ---------------------------------------------------------------------------
# 1. Lifecycle ordering, PlotGUI disabled-with-spectrometer, and styles
# ---------------------------------------------------------------------------

def test_common_gui_init_does_not_build_ui_or_start_loops():
    root = _FakeRoot()
    sm = _FakeSpectrometer()
    gui = _TestGUI(root, sm, auto_start=False)

    assert not gui.lifecycle_log
    assert gui._acquisition.worker_thread is None
    assert not root.after_calls
    assert gui.refresh_type == RefreshType.NONE
    assert root.geometry_value == DEFAULT_GEOMETRY == "1024x680"
    assert root.minsize_value == DEFAULT_MINSIZE == (800, 520)
    wm_close = root.protocols["WM_DELETE_WINDOW"]
    assert wm_close.__self__ is gui
    assert wm_close.__func__ is _TestGUI._on_close

    gui._on_close()
    assert sm.cleanup_calls == 1
    assert root.destroy_calls == 1


def test_subclass_state_initialized_before_setup_ui_and_worker_start():
    root = _FakeRoot()
    sm = _FakeSpectrometer()
    gui = _TestGUI(root, sm, auto_start=True)
    try:
        assert gui.lifecycle_log == [
            ('pre_setup_ui', 'initialized', None),
            ('setup_ui', 'initialized', None),
        ]
        assert gui._acquisition.worker_thread is not None
        assert gui._acquisition.worker_thread.is_alive()
        assert len(root.after_calls) == 1
        assert root.after_calls[0][1] == 0
        assert 'Ready.' in gui.status_messages
    finally:
        gui._on_close()


def test_plot_gui_initializes_state_before_ui_and_handles_disabled_with_spectrometer(monkeypatch):
    from tobes_ui.plot_view import PlotView  # pylint: disable=import-outside-toplevel

    root = _FakeRoot()
    sm = _FakeSpectrometer()
    observed_in_build = {}

    class _DummyGraph:
        OPTION_PANELS = ()
        zoomable = False
        xlim = (400.0, 700.0)
        ylim = (0.0, 1.0)

        def __init__(self, **_kw):
            pass

        def update(self, **_kw):
            pass

        def redraw(self):
            pass

        def apply_app_settings(self, _settings):
            return False

        def destroy(self):
            pass

    from tests.gui_helpers import attach_fake_view_widgets  # pylint: disable=import-outside-toplevel

    def fake_build(self, _config):
        observed_in_build['has_state'] = hasattr(gui_holder['self'], '_state')
        observed_in_build['has_store'] = hasattr(gui_holder['self'], '_graph_options_store')
        observed_in_build['file_template'] = gui_holder['self']._settings.file_template
        observed_in_build['refresh_type'] = gui_holder['self'].refresh_type
        observed_in_build['worker'] = gui_holder['self']._acquisition.worker_thread
        attach_fake_view_widgets(self)

    gui_holder = {}
    orig_init = PlotGUI.__init__

    def wrapped_init(self, *args, **kwargs):
        gui_holder['self'] = self
        orig_init(self, *args, **kwargs)

    monkeypatch.setattr(PlotView, 'build', fake_build)
    monkeypatch.setattr(PlotView, 'mount_graph_options', lambda *_a, **_kw: None)
    monkeypatch.setattr(PlotGUI, '__init__', wrapped_init)
    monkeypatch.setattr('tobes_ui.new_plot.graph_class_for_type', lambda _t: _DummyGraph)

    gui = PlotGUI(
        root,
        spectrometer=sm,
        initial_data={},
        graph_type=GraphType.LINE,
        refresh_type=RefreshType.DISABLED,
        file_template='tpl-{name}',
        graph_options_store=GraphOptionsStore(),
    )
    try:
        assert observed_in_build == {
            'has_state': True,
            'has_store': True,
            'file_template': 'tpl-{name}',
            'refresh_type': RefreshType.DISABLED,
            'worker': None,
        }
        assert gui.refresh_type == RefreshType.DISABLED
        assert not hasattr(gui, '_spectrum')
        assert not hasattr(gui, '_ui_elements')
        # Construction must not spawn threads or schedule polling until start()
        assert gui._acquisition.worker_thread is None
        assert not root.after_calls

        gui.start()
        assert gui._acquisition.worker_thread is None
        assert len(root.after_calls) == 1
    finally:
        gui._on_close()


def test_plot_gui_disabled_with_spectrometer_creates_no_capture_ui(monkeypatch):
    from tobes_ui.plot_view import PlotView  # pylint: disable=import-outside-toplevel

    created_widgets = []

    class _WidgetStub:
        def __init__(self, parent, **kwargs):
            self.parent = parent
            self.kwargs = kwargs
            created_widgets.append((type(self).__name__, kwargs))

        def grid(self, **_kw):
            pass

        def grid_columnconfigure(self, *_a, **_kw):
            pass

        def grid_rowconfigure(self, *_a, **_kw):
            pass

    monkeypatch.setattr('tobes_ui.plot_view.tk.Frame', _WidgetStub)
    monkeypatch.setattr('tobes_ui.plot_view.ttk.Label', _WidgetStub)
    monkeypatch.setattr('tobes_ui.plot_view.Separator', _WidgetStub)

    gui = make_headless_plot_gui(
        spectrometer=_FakeSpectrometer(),
        refresh_type=RefreshType.DISABLED,
    )
    view = PlotView(gui._root)

    # build_capture_options_frame must not create capture/integration controls
    view.build_capture_options_frame(
        None,
        gui._build_capture_panel_config(),
        gui._make_view_config().capture_callbacks,
    )
    assert view.capture.integration_control is None
    assert view.capture.capture_control is None
    assert any(
        kwargs.get('text') == 'Capture disabled, no options.'
        for _cls, kwargs in created_widgets
    )

    # build_icon_frame must not include capture_group or history capture buttons
    recorded_groups = []
    monkeypatch.setattr(
        view,
        'create_button_groups',
        lambda _frame, groups, **_kw: (recorded_groups.extend(groups), {})[1],
    )
    view.build_icon_frame(
        None, gui._toolbar_action_groups(), gui._navigation_action_specs()
    )
    flat_names = [
        item[0] if isinstance(item, tuple) else item.name
        for group in recorded_groups
        for item in group
    ]
    assert 'capture_options_toggle_button' not in flat_names
    assert 'refresh_toggle_button' not in flat_names
    assert 'oneshot_button' not in flat_names
    assert 'auto_capture_button' not in flat_names
    assert 'snap_button' not in flat_names


def test_plot_gui_pre_setup_ui_configures_flat_ttk_styles(monkeypatch):
    from tobes_ui.plot_view import PlotView  # pylint: disable=import-outside-toplevel

    configured = []
    mapped = []
    layouts = []

    class _StyleStub:
        def __init__(self, root):
            self.root = root

        def configure(self, style_name, **kwargs):
            configured.append((style_name, kwargs))

        def map(self, style_name, **kwargs):
            mapped.append((style_name, kwargs))

        def layout(self, style_name, layoutspec=None):
            if layoutspec is None:
                return [('Button.border', {'children': []})]
            layouts.append((style_name, layoutspec))
            return None

    class _FontStub:
        def metrics(self):
            return {'linespace': 18}

    monkeypatch.setattr('tobes_ui.common_gui.tkfont.nametofont', lambda _n: _FontStub())
    monkeypatch.setattr('tobes_ui.common_gui.ttk.Style', _StyleStub)
    monkeypatch.setattr('tobes_ui.plot_view.ttk.Style', _StyleStub)

    gui = make_headless_plot_gui()
    PlotView(gui._root).configure_styles()

    style_names = [name for name, _kw in configured]
    assert 'Treeview' in style_names
    assert ('Flat.TButton', {'relief': 'flat', 'borderwidth': 0}) in configured
    assert ('Flat.TCheckbutton', {'relief': 'flat', 'padding': 3}) in configured
    assert mapped == [
        ('Flat.TCheckbutton', {'relief': [('!selected', 'flat'), ('selected', 'sunken')]})
    ]
    assert layouts == [('Flat.TCheckbutton', [('Button.border', {'children': []})])]


@pytest.mark.parametrize(
    ('theme_name', 'expected_padding'),
    [('aqua', 2), ('vista', 4), ('xpnative', 4)],
)
def test_configure_styles_native_themes_use_toolbutton_layout(
    monkeypatch, theme_name, expected_padding
):
    from tobes_ui.plot_view import PlotView  # pylint: disable=import-outside-toplevel

    configured = []
    mapped = []
    layouts = []
    toolbutton_layout = [('Toolbutton.border', {'sticky': 'nswe', 'children': []})]

    class _StyleStub:
        def __init__(self, root):
            self.root = root

        def theme_use(self, themename=None):
            assert themename is None
            return theme_name

        def configure(self, style_name, **kwargs):
            configured.append((style_name, kwargs))

        def map(self, style_name, **kwargs):
            mapped.append((style_name, kwargs))

        def layout(self, style_name, layoutspec=None):
            if layoutspec is None:
                assert style_name == 'Toolbutton'
                return toolbutton_layout
            layouts.append((style_name, layoutspec))
            return None

    class _FontStub:
        def metrics(self):
            return {'linespace': 18}

    monkeypatch.setattr('tobes_ui.common_gui.tkfont.nametofont', lambda _n: _FontStub())
    monkeypatch.setattr('tobes_ui.common_gui.ttk.Style', _StyleStub)
    monkeypatch.setattr('tobes_ui.plot_view.ttk.Style', _StyleStub)

    gui = make_headless_plot_gui()
    PlotView(gui._root).configure_styles()

    assert layouts == [
        ('Flat.TButton', toolbutton_layout),
        ('Flat.TCheckbutton', toolbutton_layout),
    ]
    expected_cfg = {'padding': expected_padding, 'width': 0, 'anchor': 'center'}
    assert ('Flat.TButton', expected_cfg) in configured
    assert ('Flat.TCheckbutton', expected_cfg) in configured
    assert not mapped


@pytest.mark.parametrize('theme_name', ['default', 'winnative'])
def test_configure_styles_non_native_themes_use_relief_fallback(monkeypatch, theme_name):
    from tobes_ui.plot_view import PlotView  # pylint: disable=import-outside-toplevel

    configured = []
    mapped = []
    layouts = []
    button_layout = [('Button.border', {'children': []})]

    class _StyleStub:
        def __init__(self, root):
            self.root = root

        def theme_use(self, themename=None):
            assert themename is None
            return theme_name

        def configure(self, style_name, **kwargs):
            configured.append((style_name, kwargs))

        def map(self, style_name, **kwargs):
            mapped.append((style_name, kwargs))

        def layout(self, style_name, layoutspec=None):
            if layoutspec is None:
                assert style_name == 'TButton'
                return button_layout
            layouts.append((style_name, layoutspec))
            return None

    class _FontStub:
        def metrics(self):
            return {'linespace': 18}

    monkeypatch.setattr('tobes_ui.common_gui.tkfont.nametofont', lambda _n: _FontStub())
    monkeypatch.setattr('tobes_ui.common_gui.ttk.Style', _StyleStub)
    monkeypatch.setattr('tobes_ui.plot_view.ttk.Style', _StyleStub)

    gui = make_headless_plot_gui()
    PlotView(gui._root).configure_styles()

    assert ('Flat.TButton', {'relief': 'flat', 'borderwidth': 0}) in configured
    assert ('Flat.TCheckbutton', {'relief': 'flat', 'padding': 3}) in configured
    assert mapped == [
        ('Flat.TCheckbutton', {'relief': [('!selected', 'flat'), ('selected', 'sunken')]})
    ]
    assert layouts == [('Flat.TCheckbutton', button_layout)]


def test_toggle_button_selected_state_and_toolbutton_style_live_tk():
    from tkinter import ttk  # pylint: disable=import-outside-toplevel
    from tobes_ui.ui_elements import ToggleButton  # pylint: disable=import-outside-toplevel

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    try:
        style = ttk.Style(root)
        toolbutton_layout = style.layout('Toolbutton')
        style.layout('Flat.TCheckbutton', toolbutton_layout)
        style.configure('Flat.TCheckbutton', padding=4, width=0, anchor='center')

        changes = []
        btn_on = ToggleButton(root, 'history', 'Hist', default_value=True)
        btn_off = ToggleButton(
            root, 'history', 'Hist', on_change=changes.append, default_value=False
        )

        assert btn_on.instate(['selected']) is True
        assert btn_off.instate(['selected']) is False

        btn_off.set_state(True)
        assert btn_off.instate(['selected']) is True
        assert not changes

        btn_off.toggle()
        assert btn_off.instate(['selected']) is False
        assert changes == [False]

        btn_off.invoke()
        assert btn_off.instate(['selected']) is True
        assert changes == [False, True]
    finally:
        root.destroy()


def test_wavelength_calibration_gui_initializes_before_start(monkeypatch):
    root = _FakeRoot()
    observed = {}

    class _CalSM(_FakeSpectrometer):
        def supports_wavelength_calibration(self):
            return True

        def read_wavelength_calibration(self):
            return [0.0, 0.0, 1.0, 380.0]

    def fake_styles(_root):
        observed['pre_worker'] = None

    def fake_setup_ui(self):
        observed['pre_polyfit'] = self._initial_polyfit.tolist()
        observed['setup_refresh'] = self.refresh_type
        observed['setup_worker'] = self._acquisition.worker_thread

    monkeypatch.setattr('tobes_ui.wavelength_calibration.configure_default_styles', fake_styles)
    monkeypatch.setattr(WavelengthCalibrationGUI, '_setup_ui', fake_setup_ui)

    sm = _CalSM()
    gui = WavelengthCalibrationGUI(root, sm)
    try:
        assert observed == {
            'pre_worker': None,
            'pre_polyfit': [0.0, 0.0, 1.0, 380.0],
            'setup_refresh': RefreshType.NONE,
            'setup_worker': None,
        }
        assert sm.property_get('max_fps') == 0
        assert gui._acquisition.worker_thread is not None
        assert gui._acquisition.worker_thread.is_alive()
    finally:
        gui._on_close()


# ---------------------------------------------------------------------------
# 2. Thread-safe refresh_type transitions and waking from NONE
# ---------------------------------------------------------------------------

def test_refresh_type_transitions_wake_worker_immediately_and_handle_capture_error():
    root = _FakeRoot()
    release_stream = threading.Event()
    stream_exited = threading.Event()
    raise_next = {'flag': False}

    def stream_fn(where_to):
        try:
            if raise_next['flag']:
                raise CaptureError('usb glitch')
            spec = make_spectrum({500: 100.0}, name='s')
            while where_to(spec, True):
                if release_stream.wait(timeout=0.05):
                    release_stream.clear()
        finally:
            stream_exited.set()

    sm = _FakeSpectrometer(stream_fn=stream_fn)
    gui = _TestGUI(root, sm, auto_start=True)
    runner = gui._acquisition
    try:
        assert gui.refresh_type == RefreshType.NONE
        # Transition NONE -> CONTINUOUS wakes worker via Condition without 100ms sleep
        t0 = time.monotonic()
        runner.set_refresh_type(RefreshType.CONTINUOUS)
        assert sm.stream_entered.wait(timeout=1.0)
        assert time.monotonic() - t0 < 0.5

        # Stop back to NONE
        runner.set_refresh_type(RefreshType.NONE)
        release_stream.set()
        assert stream_exited.wait(timeout=1.0)
        runner.process_event_queue()
        assert gui.stop_calls >= 1

        # CaptureError transitions back to NONE and worker remains alive
        sm.stream_entered.clear()
        stream_exited.clear()
        raise_next['flag'] = True
        runner.set_refresh_type(RefreshType.ONESHOT)
        assert stream_exited.wait(timeout=1.0)
        assert _wait_for(lambda: gui.refresh_type == RefreshType.NONE)
        runner.process_event_queue()
        assert any('Capture error: usb glitch' in msg for msg in gui.status_messages)
        assert runner.worker_thread.is_alive()

        # DISABLED is terminal
        runner.set_refresh_type(RefreshType.DISABLED)
        assert _wait_for(lambda: not runner.worker_thread.is_alive())
        runner.set_refresh_type(RefreshType.CONTINUOUS)
        assert gui.refresh_type == RefreshType.DISABLED
    finally:
        release_stream.set()
        gui._on_close()


# ---------------------------------------------------------------------------
# 3. Serialized spectrometer property writes and cached property reads
# ---------------------------------------------------------------------------

def test_property_updates_applied_directly_when_worker_idle():
    root = _FakeRoot()
    sm = _FakeSpectrometer()
    gui = _TestGUI(root, sm, auto_start=True)
    caller_ident = threading.get_ident()
    try:
        gui._acquisition.set_properties({'exposure_time': 25000})
        assert sm.set_many_event.is_set()
        assert sm.set_many_calls == [(caller_ident, {'exposure_time': 25000})]
        assert sm.property_get('exposure_time') == 25000
    finally:
        gui._on_close()


def test_property_updates_do_not_block_on_slow_stream_data():
    root = _FakeRoot()
    in_hw_read = threading.Event()
    allow_frame_done = threading.Event()
    caller_ident = threading.get_ident()

    def stream_fn(where_to):
        spec1 = make_spectrum({500: 100.0}, name='f1')
        in_hw_read.set()
        allow_frame_done.wait(timeout=2.0)
        where_to(spec1, True)

    sm = _FakeSpectrometer(stream_fn=stream_fn)
    gui = _TestGUI(root, sm, auto_start=True)
    try:
        gui._acquisition.set_refresh_type(RefreshType.CONTINUOUS)
        assert in_hw_read.wait(timeout=1.0)

        # Direct thread-safe update takes effect immediately even mid-frame without waiting
        gui._acquisition.set_properties({'exposure_time': 10000, 'max_fps': 5.0})
        gui._acquisition.set_properties({'exposure_time': 42000})

        assert sm.set_many_calls == [
            (caller_ident, {'exposure_time': 10000, 'max_fps': 5.0}),
            (caller_ident, {'exposure_time': 42000}),
        ]
        assert sm.property_get('exposure_time') == 42000
        assert sm.property_get('max_fps') == 5.0
    finally:
        allow_frame_done.set()
        gui._on_close()


def test_property_updates_applied_directly_before_worker_starts():
    root = _FakeRoot()
    sm = _FakeSpectrometer()
    gui = _TestGUI(root, sm, auto_start=False)
    try:
        gui._acquisition.apply_integration_control({'mode': 'manual', 'value': 15})
        assert sm.set_many_calls == [
            (
                threading.get_ident(),
                {'exposure_mode': ExposureMode.MANUAL, 'exposure_time': 15000},
            )
        ]
    finally:
        gui._on_close()


def test_apply_controls_use_cached_properties_without_querying_spectrometer():
    root = _FakeRoot()
    sm = _FakeSpectrometer()
    gui = _TestGUI(root, sm, auto_start=True)
    runner = gui._acquisition
    try:
        # start() snapshotted property names once before starting worker thread
        assert sm.properties_calls == 1
        prop_names = runner.property_names()
        assert isinstance(prop_names, frozenset)
        assert {'auto_min_exposure_time', 'auto_max_exposure_time', 'max_fps'}.issubset(
            prop_names
        )

        runner.apply_integration_control({'mode': 'auto', 'min': 2, 'max': 100})
        assert sm.properties_calls == 1  # No extra properties() calls during worker lifetime
        assert sm.property_get('auto_min_exposure_time') == 2000
        assert sm.property_get('auto_max_exposure_time') == 100000
        assert sm.property_get('exposure_mode') == ExposureMode.AUTOMATIC

        # Also test apply_capture_control cached diffing (dark counts clears pipeline)
        cleared = []
        gui._pipeline._chain = SimpleNamespace(clear=lambda: cleared.append(True))

        # Changing only max_fps does NOT reset pipeline
        runner.apply_capture_control(
            {
                'max_fps': 20.0,
                'correct_dark_counts': False,
                'correct_nonlinearity': False,
                'unknown_prop': 123,
            }
        )
        assert not cleared
        assert sm.properties_calls == 1
        assert 'unknown_prop' not in sm._props

        # Toggling correct_dark_counts False -> True resets pipeline right after apply succeeds
        runner.apply_capture_control({'correct_dark_counts': True})
        assert len(cleared) == 1

        # Re-applying correct_dark_counts=True sees updated cache -> does NOT clear again
        runner.apply_capture_control({'correct_dark_counts': True})
        assert len(cleared) == 1
        assert sm.properties_calls == 1
    finally:
        gui._on_close()


def test_property_update_error_keeps_worker_alive_and_reports_status():
    root = _FakeRoot()
    sm = _FakeSpectrometer()
    sm.set_many_error = ValueError('out of range')
    gui = _TestGUI(root, sm, auto_start=True)
    try:
        gui._acquisition.set_properties({'exposure_time': 99999999})
        assert any('Property update error: out of range' in msg for msg in gui.status_messages)
        assert gui._acquisition.worker_thread.is_alive()
    finally:
        gui._on_close()


# ---------------------------------------------------------------------------
# 4. Spectrum frame coalescing and backpressure
# ---------------------------------------------------------------------------

def test_spectrum_burst_coalesced_and_control_events_preserved():
    root = _FakeRoot()
    gui = _TestGUI(root, spectrometer=None, auto_start=False)
    runner = gui._acquisition
    order = []

    runner.push_event(lambda: order.append('start'))
    frames = [make_spectrum({500: float(i)}, name=f'f{i}') for i in range(10)]
    for frame in frames:
        runner.push_spectrum(frame, True)
    runner.push_event(lambda: order.append('end'))
    gui._on_process_spectrum = lambda spec, usable: order.append((spec.name, usable))

    runner.process_event_queue()

    assert order == ['start', ('f9', True), 'end']
    assert gui._spectrum is frames[-1]


def test_at_most_one_spectrum_frame_per_tick_and_reschedules_fast_on_backlog():
    root = _FakeRoot()
    gui = _TestGUI(root, spectrometer=_FakeSpectrometer(), auto_start=False)
    runner = gui._acquisition
    order = []
    gui._on_process_spectrum = lambda spec, usable: order.append((spec.name, usable))

    s1 = make_spectrum({500: 1.0}, name='s1')
    s2 = make_spectrum({500: 2.0}, name='s2')
    s3 = make_spectrum({500: 3.0}, name='s3')

    runner.push_event(lambda: order.append('c1'))
    runner.push_spectrum(s1, True)
    runner.push_event(lambda: order.append('c2'))
    runner.push_spectrum(s2, True)
    runner.push_spectrum(s3, True)  # squashes s2
    runner.push_event(lambda: order.append('c3'))

    # Tick 1: processes c1, s1, c2, stops before s3, reschedules with 20ms fast delay
    runner.process_event_queue()
    assert order == ['c1', ('s1', True), 'c2']
    assert root.after_calls[-1][1] == 20

    # Tick 2: processes s3 and c3, queue now empty -> reschedules with 100ms idle delay
    runner.process_event_queue()
    assert order == ['c1', ('s1', True), 'c2', ('s3', True), 'c3']
    assert root.after_calls[-1][1] == 100


def test_slow_process_spectrum_does_not_starve_tk_loop():
    root = _FakeRoot()
    gui = _TestGUI(root, spectrometer=None, auto_start=False)
    runner = gui._acquisition
    s1 = make_spectrum({500: 1.0}, name='s1')
    burst = [make_spectrum({500: float(i)}, name=f'b{i}') for i in range(5)]

    def slow_handler(spec, _usable):
        if spec is s1:
            for item in burst:
                runner.push_spectrum(item, True)

    gui._on_process_spectrum = slow_handler
    runner.push_spectrum(s1, True)

    # Tick 1 handles only s1 despite 5 new frames arriving mid-render
    runner.process_event_queue()
    assert [s.name for s, _u in gui.processed_spectra] == ['s1']
    assert root.after_calls[-1][1] == 20

    # Tick 2 receives only the latest coalesced burst frame b4
    runner.process_event_queue()
    assert [s.name for s, _u in gui.processed_spectra] == ['s1', 'b4']


def test_control_queued_oneshot_frame_not_erased_by_subsequent_unusable_frame():
    root = _FakeRoot()
    gui = _TestGUI(root, spectrometer=None, auto_start=False)
    runner = gui._acquisition

    u1 = make_spectrum({500: 1.0}, name='u1')
    u2 = make_spectrum({500: 2.0}, name='u2')
    good = make_spectrum({500: 500.0}, name='good')
    bad = make_spectrum({500: 999.0}, name='bad')

    runner.push_spectrum(u1, False)
    runner.push_spectrum(u2, False)
    runner.push_event(lambda v=good, u=True: gui._process_spectrum(v, u))
    runner.push_spectrum(bad, False)

    # Tick 1 delivers coalesced u2 and the control-queued usable ONESHOT frame, never overwritten
    runner.process_event_queue()
    assert gui.processed_spectra == [(u2, False), (good, True)]
    assert gui._spectrum is good

    # Tick 2 delivers bad (unusable), which does not overwrite gui._spectrum
    runner.process_event_queue()
    assert gui.processed_spectra == [(u2, False), (good, True), (bad, False)]
    assert gui._spectrum is good


def test_oneshot_end_to_end_delivers_usable_frame_before_on_capture_stop():
    root = _FakeRoot()
    u1 = make_spectrum({500: 1.0}, name='u1')
    u2 = make_spectrum({500: 2.0}, name='u2')
    good = make_spectrum({500: 300.0}, name='good')
    stray_bad = make_spectrum({500: 999.0}, name='stray_bad')
    stream_done = threading.Event()
    events = []

    def stream_fn(where_to):
        assert where_to(u1, False) is True
        assert where_to(u2, False) is True
        # Usable ONESHOT frame returns False to stop stream
        assert where_to(good, True) is False
        # Even if a buggy backend calls where_to once more with an unusable frame,
        # the usable ONESHOT frame must survive.
        assert where_to(stray_bad, False) is False
        stream_done.set()

    sm = _FakeSpectrometer(stream_fn=stream_fn)
    gui = _TestGUI(
        root,
        sm,
        auto_start=True,
        on_process_spectrum=lambda s, u: events.append(('spectrum', s.name, u)),
    )
    orig_stop = gui._on_capture_stop

    def record_stop():
        events.append(('stop', gui._spectrum.name if gui._spectrum else None))
        orig_stop()

    gui._on_capture_stop = record_stop
    try:
        gui._acquisition.set_refresh_type(RefreshType.ONESHOT)
        assert stream_done.wait(timeout=1.0)
        assert gui.refresh_type == RefreshType.NONE

        # Tick 1 must process 'good' BEFORE '_on_capture_stop' runs
        gui._acquisition.process_event_queue()
        assert ('spectrum', 'good', True) in events
        assert ('stop', 'good') in events
        assert events.index(('spectrum', 'good', True)) < events.index(('stop', 'good'))
        assert gui._spectrum is good
    finally:
        gui._on_close()


# ---------------------------------------------------------------------------
# 5. Idempotent _on_close(), after_cancel, bounded join, safe cleanup
# ---------------------------------------------------------------------------

def test_on_close_is_idempotent_cancels_after_and_cleans_up_once():
    root = _FakeRoot()
    sm = _FakeSpectrometer()
    gui = _TestGUI(root, sm, auto_start=True)
    runner = gui._acquisition

    assert len(root.after_calls) == 1
    first_after_id = root.after_calls[0][0]
    assert runner._queue.after_id == first_after_id

    worker = runner.worker_thread
    assert worker.is_alive()

    gui._on_close()
    gui._on_close()  # second call must be a complete no-op

    assert not worker.is_alive()
    assert root.cancelled_after_ids == [first_after_id]
    assert sm.cleanup_calls == 1
    assert root.destroy_calls == 1
    assert gui.refresh_type == RefreshType.DISABLED

    # Calling process_event_queue after close must not reschedule after()
    after_count = len(root.after_calls)
    runner.push_event(lambda: pytest.fail('event should not run after close'))
    runner.process_event_queue()
    assert len(root.after_calls) == after_count


def test_on_close_bounded_timeout_on_wedged_spectrometer(caplog):
    root = _FakeRoot()
    unwedge = threading.Event()

    def wedged_stream(_where_to):
        unwedge.wait(timeout=5.0)

    sm = _FakeSpectrometer(stream_fn=wedged_stream)
    gui = _TestGUI(root, sm, shutdown_timeout=0.05, auto_start=True)
    worker = gui._acquisition.worker_thread
    try:
        gui._acquisition.set_refresh_type(RefreshType.CONTINUOUS)
        assert sm.stream_entered.wait(timeout=1.0)

        t0 = time.monotonic()
        with caplog.at_level(logging.WARNING, logger=LOGGER.name):
            gui._on_close()
        elapsed = time.monotonic() - t0

        assert elapsed < 0.5
        assert worker.is_alive()
        # Cleanup must be skipped when worker is still stuck inside stream_data
        assert sm.cleanup_calls == 0
        assert root.destroy_calls == 1
        assert any('did not terminate within' in rec.message for rec in caplog.records)
    finally:
        unwedge.set()
        worker.join(timeout=1.0)


def test_on_close_inside_event_queue_aborts_remaining_events_and_reschedule():
    root = _FakeRoot()
    gui = _TestGUI(root, spectrometer=None, auto_start=False)
    ran = []

    gui._acquisition.push_event(lambda: (ran.append('closing'), gui._on_close()))
    gui._acquisition.push_event(lambda: ran.append('after_close'))

    gui._acquisition.process_event_queue()
    assert ran == ['closing']
    assert not root.after_calls
    assert root.destroy_calls == 1


def test_on_close_calls_stop_stream_before_join_so_cleanup_runs_promptly():
    root = _FakeRoot()
    stopped = threading.Event()
    stop_calls = []

    def blocking_stream(_where_to):
        stopped.wait(timeout=5.0)

    sm = _FakeSpectrometer(stream_fn=blocking_stream)
    setattr(sm, 'stop_stream', lambda: (stop_calls.append(1), stopped.set()))

    gui = _TestGUI(root, sm, shutdown_timeout=2.0, auto_start=True)
    worker = gui._acquisition.worker_thread
    gui._acquisition.set_refresh_type(RefreshType.CONTINUOUS)
    assert sm.stream_entered.wait(timeout=1.0)

    t0 = time.monotonic()
    gui.close()
    elapsed = time.monotonic() - t0

    assert elapsed < 0.5
    assert stop_calls == [1]
    assert not worker.is_alive()
    assert sm.cleanup_calls == 1
    assert root.destroy_calls == 1


def test_fake_spectrometer_stop_stream_interrupts_slow_sleep_on_close(tmp_path):
    from tobes_ui.spectrometers.fake import FakeSpectrometer  # pylint: disable=import-outside-toplevel
    import tobes_ui.loaders  # noqa: F401  # pylint: disable=import-outside-toplevel,unused-import

    spec_file = tmp_path / "sample.json"
    spec_file.write_text(
        make_spectrum({400: 0.5, 500: 1.0, 600: 0.5}).to_json(),
        encoding="utf-8",
    )

    root = _FakeRoot()
    sm = FakeSpectrometer(str(spec_file))
    sm.property_set('max_fps', 0.1)  # 10s between frames

    first_frame = threading.Event()
    orig_stream = sm.stream_data

    def tracking_stream(where_to):
        def wrapped(spectrum, usable):
            first_frame.set()
            return where_to(spectrum, usable)
        return orig_stream(wrapped)

    sm.stream_data = tracking_stream
    gui = _TestGUI(root, sm, shutdown_timeout=2.0, auto_start=True)
    worker = gui._acquisition.worker_thread
    gui._acquisition.set_refresh_type(RefreshType.CONTINUOUS)
    assert first_frame.wait(timeout=2.0)

    t0 = time.monotonic()
    gui.close()
    elapsed = time.monotonic() - t0

    assert elapsed < 0.5
    assert not worker.is_alive()
    assert root.destroy_calls == 1


def test_push_spectrum_unusable_never_overwrites_pending_usable_and_stays_bounded():
    root = _FakeRoot()
    gui = _TestGUI(root, spectrometer=None, auto_start=False)
    runner = gui._acquisition

    u1 = make_spectrum({500: 100.0}, name='u1')
    b1 = make_spectrum({500: 1.0}, name='b1')
    b2 = make_spectrum({500: 2.0}, name='b2')
    b3 = make_spectrum({500: 3.0}, name='b3')

    runner.push_spectrum(u1, True)
    runner.push_spectrum(b1, False)
    runner.push_spectrum(b2, False)
    runner.push_spectrum(b3, False)

    # Queue must stay bounded at 2: pending usable frame + latest coalesced unusable frame
    assert len(runner._queue.events) == 2
    assert runner._queue.events[0] == ('spectrum', u1, True)
    assert runner._queue.events[1] == ('spectrum', b3, False)

    # Tick 1 delivers u1 (usable), reschedules fast for remaining b3
    runner.process_event_queue()
    assert gui.processed_spectra == [(u1, True)]
    assert gui._spectrum is u1
    assert root.after_calls[-1][1] == 20

    # Tick 2 delivers latest unusable b3 without overwriting gui._spectrum
    runner.process_event_queue()
    assert gui.processed_spectra == [(u1, True), (b3, False)]
    assert gui._spectrum is u1


def test_push_spectrum_usable_collapses_trailing_frames_and_respects_control_barriers():
    root = _FakeRoot()
    gui = _TestGUI(root, spectrometer=None, auto_start=False)
    runner = gui._acquisition

    u1 = make_spectrum({500: 10.0}, name='u1')
    u2 = make_spectrum({500: 20.0}, name='u2')
    u3 = make_spectrum({500: 30.0}, name='u3')
    b1 = make_spectrum({500: 1.0}, name='b1')
    b2 = make_spectrum({500: 2.0}, name='b2')

    # Leading unusable frames collapsed by incoming usable frame
    runner.push_spectrum(b1, False)
    runner.push_spectrum(b2, False)
    runner.push_spectrum(u1, True)
    assert list(runner._queue.events) == [('spectrum', u1, True)]

    # Pending usable + trailing unusable frames collapsed by newer usable frame
    runner.push_spectrum(b1, False)
    runner.push_spectrum(b2, False)
    runner.push_spectrum(u2, True)
    assert list(runner._queue.events) == [('spectrum', u2, True)]

    # Control event acts as a barrier that later usable frames must not cross
    marker = lambda: None  # noqa: E731  # pylint: disable=unnecessary-lambda-assignment
    runner.push_spectrum(b1, False)
    runner.push_event(marker)
    runner.push_spectrum(b2, False)
    runner.push_spectrum(u3, True)
    assert list(runner._queue.events) == [
        ('spectrum', u2, True),
        ('spectrum', b1, False),
        ('control', marker),
        ('spectrum', u3, True),
    ]


def test_on_close_unregisters_atexit_cleanup_on_normal_and_wedged_shutdown(monkeypatch):
    # Track simulated atexit callbacks and verify bound-method unregistration
    atexit_cbs = []
    monkeypatch.setattr(
        'tobes_ui.common_gui.atexit.unregister',
        lambda fn: [atexit_cbs.remove(x) for x in list(atexit_cbs) if x == fn],
    )

    # 1. Normal shutdown: unregisters atexit so process exit won't double-call cleanup()
    root_ok = _FakeRoot()
    sm_ok = _FakeSpectrometer()
    atexit_cbs.append(sm_ok.cleanup)
    gui_ok = _TestGUI(root_ok, sm_ok, auto_start=True)
    gui_ok.close()
    assert not atexit_cbs
    assert sm_ok.cleanup_calls == 1
    for cb in list(atexit_cbs):
        cb()
    assert sm_ok.cleanup_calls == 1

    # 2. Wedged worker shutdown: unregisters atexit so process exit won't bypass worker_stopped
    root_wedged = _FakeRoot()
    unwedge = threading.Event()
    sm_wedged = _FakeSpectrometer(stream_fn=lambda _cb: unwedge.wait(timeout=5.0))
    atexit_cbs.append(sm_wedged.cleanup)
    gui_wedged = _TestGUI(root_wedged, sm_wedged, shutdown_timeout=0.05, auto_start=True)
    worker = gui_wedged._acquisition.worker_thread
    try:
        gui_wedged._acquisition.set_refresh_type(RefreshType.CONTINUOUS)
        assert sm_wedged.stream_entered.wait(timeout=1.0)
        gui_wedged.close()
        assert worker.is_alive()
        assert sm_wedged.cleanup_calls == 0
        assert not atexit_cbs
        for cb in list(atexit_cbs):
            cb()
        assert sm_wedged.cleanup_calls == 0
    finally:
        unwedge.set()
        worker.join(timeout=1.0)


def test_apply_integration_ctrl_converts_sub_ms_floats_to_int_us():
    from tobes_ui.properties import IntProperty  # pylint: disable=import-outside-toplevel
    from tobes_ui.spectrometer import SpectrometerProperties  # pylint: disable=import-outside-toplevel

    class _TypedProps(SpectrometerProperties):
        auto_min_exposure_time = IntProperty(min_value=1, max_value=5000000)
        auto_max_exposure_time = IntProperty(min_value=1, max_value=5000000)

    class _TypedSM:
        def __init__(self):
            self._props = _TypedProps(
                exposure_mode=ExposureMode.AUTOMATIC,
                exposure_time=10000,
                auto_min_exposure_time=1000,
                auto_max_exposure_time=500000,
            )
            self._props.configure('exposure_time', min_value=100, max_value=5000000)

        def properties(self):
            return {p['name']: self._props.get(p['name']) for p in self._props.properties()}

        def properties_set_many(self, updates):
            for name, value in updates.items():
                self._props.set(name, value)

    sm = _TypedSM()
    gui = _TestGUI(_FakeRoot(), sm, auto_start=False)
    try:
        gui._acquisition.apply_integration_control({'mode': 'manual', 'value': 0.1})
        assert sm._props.exposure_time == 100
        assert isinstance(sm._props.exposure_time, int)

        gui._acquisition.apply_integration_control({'mode': 'manual', 'value': 0.29})
        assert sm._props.exposure_time == 290
        assert isinstance(sm._props.exposure_time, int)

        gui._acquisition.apply_integration_control({'mode': 'auto', 'min': 0.5, 'max': 250.5})
        assert sm._props.auto_min_exposure_time == 500
        assert sm._props.auto_max_exposure_time == 250500
        assert isinstance(sm._props.auto_min_exposure_time, int)
        assert isinstance(sm._props.auto_max_exposure_time, int)
    finally:
        gui._on_close()


def test_agg_reset_on_direct_property_update_and_skipped_on_error():
    root = _FakeRoot()
    sm = _FakeSpectrometer()
    gui = _TestGUI(root, sm, auto_start=True)
    try:
        gui._pipeline.aggregator.func = 'avg'
        gui._pipeline.aggregator.window_size = 4

        gui._process_spectrum(make_spectrum({500: 100.0}, name='f1'), True)
        assert gui._pipeline.aggregator._items == 1

        # Dark-counts toggle resets pipeline immediately after properties_set_many succeeds
        gui._acquisition.apply_capture_control({'correct_dark_counts': True})
        assert sm.property_get('correct_dark_counts') is True
        assert gui._pipeline.aggregator._items == 0

        # New frame starts fresh average cleanly
        gui._process_spectrum(make_spectrum({500: 500.0}, name='f2'), True)
        assert gui._spectrum.spd[500] == pytest.approx(500.0)
        assert gui._pipeline.aggregator._items == 1
    finally:
        gui._on_close()


def test_failed_property_update_does_not_reset_aggregator():
    root = _FakeRoot()
    sm = _FakeSpectrometer()
    sm.set_many_error = ValueError('rejected')
    gui = _TestGUI(root, sm, auto_start=True)
    cleared = []
    try:
        gui._pipeline._chain = SimpleNamespace(clear=lambda: cleared.append(True))
        gui._acquisition.apply_integration_control({'mode': 'manual', 'value': 25})
        assert any('Property update error: rejected' in msg for msg in gui.status_messages)
        assert not cleared
    finally:
        gui._on_close()


def test_process_spectrum_resets_aggregator_when_exposure_time_changes():
    from dataclasses import replace  # pylint: disable=import-outside-toplevel

    gui = _TestGUI(_FakeRoot(), _FakeSpectrometer(), auto_start=False)
    try:
        gui._pipeline.aggregator.func = 'avg'
        gui._pipeline.aggregator.window_size = 4

        f1 = replace(make_spectrum({500: 100.0}, name='f1'), time=10.0)
        f2 = replace(make_spectrum({500: 200.0}, name='f2'), time=10.0)
        f3 = replace(make_spectrum({500: 500.0}, name='f3'), time=25.0)
        f4 = replace(make_spectrum({500: 700.0}, name='f4'), time=25.0)

        gui._process_spectrum(f1, True)
        gui._process_spectrum(f2, True)
        assert gui._spectrum.spd[500] == pytest.approx(150.0)

        # Exposure time jump (10 -> 25 ms) resets pipeline automatically
        gui._process_spectrum(f3, True)
        assert gui._spectrum.spd[500] == pytest.approx(500.0)

        # Subsequent frame at same exposure time (25 ms) averages normally with f3
        gui._process_spectrum(f4, True)
        assert gui._spectrum.spd[500] == pytest.approx(600.0)
    finally:
        gui._on_close()


def test_capture_error_transitions_refresh_type_before_pushing_stop_callback():
    root = _FakeRoot()
    observed_rt_at_push = []
    observed_rt_in_stop = []

    def failing_stream(_where_to):
        raise CaptureError('usb unplugged')

    sm = _FakeSpectrometer(stream_fn=failing_stream)
    gui = _TestGUI(root, sm, auto_start=True)
    runner = gui._acquisition
    orig_push = runner.push_event
    orig_stop = gui._on_capture_stop

    def spy_push(event):
        if event is runner._callbacks.on_capture_stop:
            observed_rt_at_push.append(runner.refresh_type)
        orig_push(event)

    def spy_stop():
        observed_rt_in_stop.append(runner.refresh_type)
        orig_stop()

    runner.push_event = spy_push
    gui._on_capture_stop = spy_stop
    try:
        runner.set_refresh_type(RefreshType.CONTINUOUS)
        assert _wait_for(
            lambda: runner.refresh_type == RefreshType.NONE and bool(observed_rt_at_push)
        )
        runner.process_event_queue()
        assert observed_rt_at_push == [RefreshType.NONE]
        assert observed_rt_in_stop == [RefreshType.NONE]
    finally:
        gui._on_close()


def test_oneshot_completion_preserves_spectrum_status_without_stop_clobber():
    root = _FakeRoot()
    good = make_spectrum({500: 250.0}, name='good')
    stream_done = threading.Event()

    def stream_fn(where_to):
        assert where_to(good, True) is False
        stream_done.set()

    sm = _FakeSpectrometer(stream_fn=stream_fn)
    gui = _TestGUI(
        root,
        sm,
        auto_start=True,
        on_process_spectrum=lambda s, u: gui._update_status(f'Got {s.name} ({u})'),
    )
    try:
        gui._acquisition.set_refresh_type(RefreshType.ONESHOT)
        assert stream_done.wait(timeout=1.0)
        gui._acquisition.process_event_queue()
        assert 'Got good (True)' in gui.status_messages
        assert 'Capture stopped.' not in gui.status_messages
        assert gui.stop_calls == 1
    finally:
        gui._on_close()


def test_idle_polling_skipped_when_no_spectrometer_and_disabled():
    root = _FakeRoot()
    gui = _TestGUI(root, spectrometer=None, auto_start=True)
    runner = gui._acquisition
    try:
        assert gui.refresh_type == RefreshType.DISABLED
        assert runner.worker_thread is None
        assert runner._queue.after_id is None
        assert not root.after_calls

        # Even if an event is pushed manually, draining it stops without rescheduling 100ms timer
        ran = []
        runner.push_event(lambda: ran.append('drained'))
        runner.process_event_queue()
        assert ran == ['drained']
        assert runner._queue.after_id is None
        assert not root.after_calls
    finally:
        gui._on_close()


def test_spectrum_pipeline_raw_only_preserves_spd_without_fake_hack():
    from dataclasses import replace  # pylint: disable=import-outside-toplevel

    pipeline = SpectrumPipeline(raw_only=True)
    pipeline.aggregator.func = 'avg'
    pipeline.aggregator.window_size = 2

    s1 = replace(make_spectrum({500: 111.0}, name='w1'), spd_raw=[10.0, 20.0], time=5.0)
    s2 = replace(make_spectrum({500: 222.0}, name='w2'), spd_raw=[30.0, 40.0], time=5.0)

    out1 = pipeline.push(s1)
    assert out1.spd is s1.spd
    out2 = pipeline.push(s2)
    assert out2.spd is s2.spd
    assert list(out2.spd_raw) == pytest.approx([20.0, 30.0])

    # WavelengthCalibrationGUI._process_spectrum must not overwrite spectrum.spd with {1: 1}
    class _CalStub:
        def __init__(self):
            self._ui_elements = {}
            self._pipeline = SpectrumPipeline(raw_only=True)
            self._spectrum = None
            self.plotted = []

        def _update_plot(self, spectrum=False):
            self.plotted.append(spectrum)

    stub = _CalStub()
    WavelengthCalibrationGUI._process_spectrum(stub, s1, True)
    assert stub._spectrum.spd is s1.spd
    assert stub._spectrum.spd != {1: 1}
    assert stub.plotted == [True]


def test_plot_gui_plot_state_single_ownership_across_pipeline_and_rename(monkeypatch):
    monkeypatch.setattr(
        'tobes_ui.new_plot.simpledialog.askstring', lambda *_a, **_kw: 'RenamedLive'
    )
    gui = make_headless_plot_gui(refresh_type=RefreshType.NONE, auto_capture=False)
    assert not hasattr(gui, '_spectrum')

    gui._apply_sampling_ctrl({'mode': 'avg', 'samples': 2})
    f1 = make_spectrum({500: 100.0}, name='live1')
    f2 = make_spectrum({500: 300.0}, name='live2')
    gui._process_spectrum(f1, True)
    assert not hasattr(gui, '_spectrum')
    assert gui._state.live_spectrum.spd[500] == pytest.approx(100.0)

    gui._process_spectrum(f2, True)
    assert gui._state.live_spectrum.spd[500] == pytest.approx(200.0)
    gui._apply_sampling_ctrl({'mode': 'max', 'samples': 2})
    assert gui._state.live_spectrum.spd[500] == pytest.approx(300.0)

    gui.action_rename('current')
    assert gui._state.live_spectrum.name == 'RenamedLive'
    assert not hasattr(gui, '_spectrum')


def test_spectrometer_properties_set_many_is_atomic_and_thread_safe():
    from tobes_ui.properties import IntProperty  # pylint: disable=import-outside-toplevel
    from tobes_ui.spectrometer import (  # pylint: disable=import-outside-toplevel
        BasicInfo,
        Spectrometer,
        SpectrometerProperties,
    )

    class _AtomProps(SpectrometerProperties):
        gain = IntProperty(min_value=1, max_value=10)

    class _AtomSM(Spectrometer):  # pylint: disable=abstract-method
        def __init__(self):
            self._props_lock = threading.RLock()
            self._props = _AtomProps(
                exposure_mode=ExposureMode.MANUAL,
                exposure_time=1000,
                gain=2,
            )

        @property
        def basic_info(self) -> BasicInfo:
            return BasicInfo(type(self), 'atom', range(400, 700), ExposureMode.MANUAL, 1000)

        def stream_data(self, where_to):
            return self

        def cleanup(self):
            pass

    sm = _AtomSM()
    with pytest.raises((ValueError, TypeError)):
        sm.properties_set_many({'exposure_time': 5000, 'gain': 999})
    assert sm.property_get('exposure_time') == 1000
    assert sm.property_get('gain') == 2

    errors = []

    def writer():
        try:
            for val in range(1000, 1200):
                sm.properties_set_many({'exposure_time': val, 'gain': (val % 10) + 1})
        except Exception as exc:  # pylint: disable=broad-exception-caught
            errors.append(exc)

    def reader():
        try:
            for _ in range(200):
                snap = sm.properties()
                assert 1000 <= snap['exposure_time'] <= 1199
                assert 1 <= snap['gain'] <= 10
        except Exception as exc:  # pylint: disable=broad-exception-caught
            errors.append(exc)

    threads = [threading.Thread(target=writer), threading.Thread(target=reader)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=2.0)
    assert not errors


def test_oceanoptics_props_lock_interrupts_auto_hunting_and_preserves_manual_time(monkeypatch):
    import sys  # pylint: disable=import-outside-toplevel
    import types  # pylint: disable=import-outside-toplevel
    import numpy as np  # pylint: disable=import-outside-toplevel
    from tobes_ui.common import AttrDict  # pylint: disable=import-outside-toplevel

    fake_sb = types.ModuleType('seabreeze')
    fake_sb_spec = types.ModuleType('seabreeze.spectrometers')
    fake_sb.spectrometers = fake_sb_spec
    monkeypatch.setitem(sys.modules, 'seabreeze', fake_sb)
    monkeypatch.setitem(sys.modules, 'seabreeze.spectrometers', fake_sb_spec)

    from tobes_ui.spectrometers.oceanoptics import (  # pylint: disable=import-outside-toplevel
        OceanOpticsProperties,
        OceanOpticsSpectrometer,
    )

    calls = []

    class _RawDevice:
        integration_time_micros_limits = (1000, 5000000)

        def __init__(self, owner):
            self._owner = owner
            self._cur_it = None

        def integration_time_micros(self, it):
            self._cur_it = it

        def spectrum(self):
            calls.append(self._cur_it)
            wls = np.array([380.0, 390.0, 500.0, 600.0])
            intensities = np.array([0.0, 65000.0, 65000.0, 65000.0])
            if len(calls) == 2:
                # Concurrent switch to manual exposure mid-hunt
                self._owner.properties_set_many(
                    {'exposure_mode': ExposureMode.MANUAL, 'exposure_time': 12345}
                )
            return wls, intensities

    oo = object.__new__(OceanOpticsSpectrometer)
    oo._props_lock = threading.RLock()
    oo._stop_event = threading.Event()
    oo._integration_time_set = None
    oo._consts = AttrDict({'first_pixel': 1, 'max_intensity': 65535.0})
    oo._props = OceanOpticsProperties(
        exposure_mode=ExposureMode.AUTOMATIC,
        exposure_time=50000,
        auto_min_exposure_time=1000,
        auto_max_exposure_time=100000,
        auto_max_iterations=4,
        correct_dark_counts=False,
        correct_nonlinearity=False,
        max_fps=10.0,
        auto_max_threshold=0.8,
    )
    oo._spectrometer = _RawDevice(oo)

    exp_time, _wls, _intens = oo._spd_with_auto(50000)
    assert exp_time == 50000
    assert calls == [50000, 50000]  # threw away + measured initial once, then aborted cleanly
    assert oo.property_get('exposure_mode') == ExposureMode.MANUAL
    assert oo.property_get('exposure_time') == 12345


def _make_canvas_sync_pair():
    class _Photo:
        def __init__(self, width, height):
            self._w = width
            self._h = height

        def width(self):
            return self._w

        def height(self):
            return self._h

    class _Widget:
        def __init__(self):
            self.exists = True
            self.width = 1
            self.height = 1
            self.raise_on_size = False
            self.bindings: dict[str, list] = {}
            self.idle_queue: list[tuple[str, object]] = []
            self.cancelled: list[str] = []
            self._next_id = 0

        def winfo_exists(self):
            return self.exists

        def winfo_width(self):
            if self.raise_on_size:
                raise tk.TclError('destroyed')
            return self.width

        def winfo_height(self):
            if self.raise_on_size:
                raise tk.TclError('destroyed')
            return self.height

        def bind(self, seq, fn, add=None):
            if add == '+':
                self.bindings.setdefault(seq, []).append(fn)
            else:
                self.bindings[seq] = [fn]

        def after_idle(self, fn):
            self._next_id += 1
            handle = f'idle-{self._next_id}'
            self.idle_queue.append((handle, fn))
            return handle

        def after_cancel(self, handle):
            self.cancelled.append(handle)
            self.idle_queue = [(hid, fn) for hid, fn in self.idle_queue if hid != handle]

        def fire(self, seq):
            for fn in list(self.bindings.get(seq, ())):
                fn(SimpleNamespace(widget=self))

    class _Canvas:
        def __init__(self):
            self.widget = _Widget()
            self.fig_size = (640, 480)
            self._tkphoto = _Photo(640, 480)
            self.resize_calls: list[tuple[int, int]] = []

        def get_tk_widget(self):
            return self.widget

        def get_width_height(self, *, physical=False):
            assert physical is True
            return self.fig_size

        def resize(self, event):
            self.resize_calls.append((event.width, event.height))
            self.fig_size = (event.width, event.height)
            self._tkphoto._w = event.width
            self._tkphoto._h = event.height

    canvas = _Canvas()
    return canvas, canvas.widget


def test_sync_tk_canvas_size_handles_unmapped_match_mismatch_and_tclerror():
    from tobes_ui.common_gui import sync_tk_canvas_size  # pylint: disable=import-outside-toplevel

    canvas, widget = _make_canvas_sync_pair()

    # Unmapped (<= 1px) is a no-op
    assert sync_tk_canvas_size(canvas) is False
    assert not canvas.resize_calls

    # Matching physical + photo sizes is a no-op
    widget.width, widget.height = 1276, 872
    canvas.fig_size = (1276, 872)
    canvas._tkphoto._w, canvas._tkphoto._h = 1276, 872
    assert sync_tk_canvas_size(canvas) is False
    assert not canvas.resize_calls

    # HiDPI figure physical mismatch triggers resize()
    canvas.fig_size = (1834, 1253)
    assert sync_tk_canvas_size(canvas) is True
    assert canvas.resize_calls == [(1276, 872)]
    assert canvas.fig_size == (1276, 872)

    # PhotoImage mismatch alone also triggers resize()
    canvas._tkphoto._w, canvas._tkphoto._h = 640, 480
    assert sync_tk_canvas_size(canvas) is True
    assert canvas.resize_calls == [(1276, 872), (1276, 872)]

    # Destroyed widget / TclError is safely ignored
    widget.exists = False
    assert sync_tk_canvas_size(canvas) is False
    widget.exists = True
    widget.raise_on_size = True
    assert sync_tk_canvas_size(canvas) is False


def test_attach_tk_canvas_size_sync_preserves_map_order_coalesces_and_cancels():
    from tobes_ui.common_gui import attach_tk_canvas_size_sync  # pylint: disable=import-outside-toplevel

    canvas, widget = _make_canvas_sync_pair()
    widget.width, widget.height = 1276, 872
    canvas.fig_size = (1276, 872)
    canvas._tkphoto._w, canvas._tkphoto._h = 1276, 872

    # Pre-existing <Map> handler simulates pre-3.11 Matplotlib DPR bump without resize()
    mpl_calls = []

    def _old_mpl_map(_event=None):
        mpl_calls.append(True)
        canvas.fig_size = (1834, 1253)

    widget.bind('<Map>', _old_mpl_map)
    sync_fn = attach_tk_canvas_size_sync(canvas)
    assert len(widget.bindings['<Map>']) == 2
    assert sync_fn() is False

    # Firing <Map> runs Matplotlib handler first, then our add='+' sync resizes immediately
    widget.fire('<Map>')
    assert mpl_calls == [True]
    assert canvas.resize_calls == [(1276, 872)]
    assert len(widget.idle_queue) == 1

    # Re-firing <Map> coalesces idle check and cancels cleanly on <Destroy>
    widget.fire('<Map>')
    assert len(widget.idle_queue) == 1
    idle_handle = widget.idle_queue[0][0]
    widget.fire('<Destroy>')
    assert widget.cancelled == [idle_handle]
    assert not widget.idle_queue

    headless_canvas = SimpleNamespace(get_tk_widget=SimpleNamespace)
    assert attach_tk_canvas_size_sync(headless_canvas)() is False


def test_ensure_figure_physical_size_compensates_matplotlib_float_truncation():
    from tobes_ui.common_gui import (  # pylint: disable=import-outside-toplevel
        _ensure_figure_physical_size,
        attach_tk_canvas_size_sync,
        sync_tk_canvas_size,
    )

    class _TruncatingFig:
        def __init__(self, dpi: float):
            self.dpi = dpi
            self.w_in = 6.4
            self.h_in = 4.8

        def set_size_inches(self, w_in: float, h_in: float, forward: bool = False):
            assert forward is False
            self.w_in = w_in
            self.h_in = h_in

    class _TruncatingCanvas:
        def __init__(self, base_canvas, base_widget, dpi: float):
            self._base = base_canvas
            self._widget = base_widget
            self._tkphoto = base_canvas._tkphoto
            self.figure = _TruncatingFig(dpi)
            self.mpl_callbacks: dict[str, dict[int, object]] = {}
            self._next_cid = 1
            self.disconnected: list[int] = []

        def get_tk_widget(self):
            return self._widget

        def get_width_height(self, *, physical=False):
            assert physical is True
            # Simulate Matplotlib < 3.11 truncation without + 1e-8
            return (
                int(self.figure.w_in * self.figure.dpi),
                int(self.figure.h_in * self.figure.dpi),
            )

        def mpl_connect(self, event_name: str, callback):
            cid = self._next_cid
            self._next_cid += 1
            self.mpl_callbacks.setdefault(event_name, {})[cid] = callback
            return cid

        def mpl_disconnect(self, cid: int):
            self.disconnected.append(cid)
            for handlers in self.mpl_callbacks.values():
                handlers.pop(cid, None)

        def resize(self, event):
            self._tkphoto._w = event.width
            self._tkphoto._h = event.height
            self.figure.set_size_inches(
                event.width / self.figure.dpi,
                event.height / self.figure.dpi,
                forward=False,
            )
            for callback in list(self.mpl_callbacks.get('resize_event', {}).values()):
                callback(SimpleNamespace(width=event.width, height=event.height))

    # At dpi=143.75, (630 / 143.75) * 143.75 == 629.9999999999999 -> int truncates to 629
    base_canvas, widget = _make_canvas_sync_pair()
    dpi = 143.75
    assert int((630 / dpi) * dpi) == 629
    canvas = _TruncatingCanvas(base_canvas, widget, dpi=dpi)

    # Larger than 1px delta is ignored
    canvas.figure.set_size_inches(975 / dpi, 620 / dpi, forward=False)
    assert _ensure_figure_physical_size(canvas, 975, 630) is False

    # 1px truncation is fixed immediately during resize_event hook
    attach_tk_canvas_size_sync(canvas)
    assert len(canvas.mpl_callbacks.get('resize_event', {})) == 1
    canvas.resize(SimpleNamespace(width=975, height=630))
    assert canvas.get_width_height(physical=True) == (975, 630)
    # Exact match is a no-op
    assert _ensure_figure_physical_size(canvas, 975, 630) is False

    # Disconnecting on <Destroy> removes resize_event callback
    cid = next(iter(canvas.mpl_callbacks['resize_event']))
    widget.fire('<Destroy>')
    assert canvas.disconnected == [cid]
    assert not canvas.mpl_callbacks.get('resize_event')

    # Direct sync_tk_canvas_size also fixes 1px truncation after resize()
    widget.width, widget.height = 975, 630
    canvas._tkphoto._w, canvas._tkphoto._h = 975, 600
    assert sync_tk_canvas_size(canvas) is True
    assert canvas.get_width_height(physical=True) == (975, 630)


def test_enable_hidpi_awareness_win32_fallback_and_non_win32(monkeypatch):
    import sys  # pylint: disable=import-outside-toplevel
    import tobes_ui.common_gui as cg  # pylint: disable=import-outside-toplevel

    monkeypatch.setattr(sys, 'platform', 'linux')
    assert cg.enable_hidpi_awareness() is False

    monkeypatch.setattr(sys, 'platform', 'win32')
    calls = []

    class _CtxFunc:
        argtypes = None
        restype = None

        def __call__(self, val):
            calls.append(('ctx', val.value))
            return True

    fake_ctypes = SimpleNamespace(
        c_void_p=lambda v: SimpleNamespace(value=v),
        c_bool=bool,
        windll=SimpleNamespace(
            user32=SimpleNamespace(
                SetProcessDpiAwarenessContext=_CtxFunc(),
                SetProcessDPIAware=lambda: (calls.append(('aware',)), True)[1],
            ),
            shcore=SimpleNamespace(
                SetProcessDpiAwareness=lambda lvl: (calls.append(('shcore', lvl)), 0)[1],
            ),
        ),
    )
    monkeypatch.setattr(cg, 'ctypes', fake_ctypes)
    assert cg.enable_hidpi_awareness() is True
    assert calls == [('ctx', -4)]

    # Fall back to shcore if context call fails
    calls.clear()
    fake_ctypes.windll.user32.SetProcessDpiAwarenessContext = (
        lambda _v: (_ for _ in ()).throw(AttributeError('missing'))
    )
    assert cg.enable_hidpi_awareness() is True
    assert calls == [('shcore', 2)]

    # Fall back to SetProcessDPIAware if shcore fails too
    calls.clear()
    fake_ctypes.windll.shcore.SetProcessDpiAwareness = (
        lambda _lvl: (_ for _ in ()).throw(OSError('denied'))
    )
    assert cg.enable_hidpi_awareness() is True
    assert calls == [('aware',)]


def test_query_xft_dpi_and_configure_hidpi_scaling(monkeypatch):
    import subprocess  # pylint: disable=import-outside-toplevel
    import sys  # pylint: disable=import-outside-toplevel
    import tobes_ui.common_gui as cg  # pylint: disable=import-outside-toplevel

    monkeypatch.setattr(
        subprocess,
        'run',
        lambda *_a, **_kw: SimpleNamespace(returncode=0, stdout='Xft.dpi:\t192\n'),
    )
    assert cg.query_xft_dpi() == 192.0

    monkeypatch.setattr(
        subprocess,
        'run',
        lambda *_a, **_kw: SimpleNamespace(returncode=0, stdout='Xft.dpi: 9999\n'),
    )
    assert cg.query_xft_dpi() is None

    monkeypatch.setattr(
        subprocess,
        'run',
        lambda *_a, **_kw: (_ for _ in ()).throw(OSError('no xrdb')),
    )
    assert cg.query_xft_dpi() is None

    # configure_hidpi_scaling applies Xft.dpi when different from current Tk DPI
    monkeypatch.setattr(sys, 'platform', 'linux')
    monkeypatch.setattr(cg, 'query_xft_dpi', lambda: 192.0)
    tk_calls = []

    class _Root:
        def __init__(self, ws, dpi):
            self._dpi = dpi
            self.tk = SimpleNamespace(
                call=lambda *args: (tk_calls.append(args), ws)[1]
            )

        def winfo_fpixels(self, _spec):
            return self._dpi

    assert cg.configure_hidpi_scaling(_Root('x11', 96.0)) == 192.0
    assert ('tk', 'scaling', 192.0 / 72.0) in tk_calls

    tk_calls.clear()
    assert cg.configure_hidpi_scaling(_Root('x11', 192.0)) is None
    assert not any(call[:2] == ('tk', 'scaling') for call in tk_calls)
    assert cg.configure_hidpi_scaling(_Root('aqua', 96.0)) is None
    assert cg.configure_hidpi_scaling(_FakeRoot()) is None
    assert cg.attach_window_dpi_awareness(_FakeRoot()) is False


def test_configure_window_scales_and_clamps_for_hidpi():
    class _HiDPIRoot(_FakeRoot):
        def __init__(self, dpi, screen_w, screen_h):
            super().__init__()
            self._dpi = dpi
            self._screen = (screen_w, screen_h)

        def winfo_fpixels(self, _spec):
            return self._dpi

        def winfo_screenwidth(self):
            return self._screen[0]

        def winfo_screenheight(self):
            return self._screen[1]

    # 96 DPI leaves geometry and minsize unchanged
    r96 = _HiDPIRoot(96.0, 1920, 1080)
    configure_window(r96, 'T', lambda: None)
    assert r96.geometry_value == '1024x680'
    assert r96.minsize_value == (800, 520)

    # 192 DPI (2x) on large screen doubles geometry and minsize
    r192 = _HiDPIRoot(192.0, 3840, 2160)
    configure_window(r192, 'T', lambda: None)
    assert r192.geometry_value == '2048x1360'
    assert r192.minsize_value == (1600, 1040)

    # Clamps to 90% width / 85% height on smaller screen and keeps minsize <= geom
    r_small = _HiDPIRoot(192.0, 1600, 900)
    configure_window(r_small, 'T', lambda: None)
    assert r_small.geometry_value == '1440x765'
    assert r_small.minsize_value == (1440, 765)


def _hidden_tk_root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    return root


def test_configure_windows_app_id_and_create_hidpi_root(monkeypatch):
    import sys  # pylint: disable=import-outside-toplevel
    import tobes_ui.common_gui as cg  # pylint: disable=import-outside-toplevel

    monkeypatch.setattr(sys, 'platform', 'linux')
    assert cg.configure_windows_app_id() is False

    seen: list[str] = []

    class _FakeShell32:
        def __init__(self, result):
            self._result = result

        def SetCurrentProcessExplicitAppUserModelID(self, app_id):  # pylint: disable=invalid-name
            seen.append(app_id)
            if isinstance(self._result, Exception):
                raise self._result
            return self._result

    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(
        cg.ctypes,
        'windll',
        SimpleNamespace(shell32=_FakeShell32(0)),
        raising=False,
    )
    assert cg.configure_windows_app_id() is True
    assert seen == [cg.WINDOWS_APP_USER_MODEL_ID]

    monkeypatch.setattr(
        cg.ctypes,
        'windll',
        SimpleNamespace(shell32=_FakeShell32(1)),
        raising=False,
    )
    assert cg.configure_windows_app_id() is False

    monkeypatch.setattr(
        cg.ctypes,
        'windll',
        SimpleNamespace(shell32=_FakeShell32(OSError('boom'))),
        raising=False,
    )
    assert cg.configure_windows_app_id() is False

    monkeypatch.setattr(cg.ctypes, 'windll', SimpleNamespace(), raising=False)
    assert cg.configure_windows_app_id() is False

    # create_hidpi_root invokes configure_windows_app_id before creating root
    order: list[str] = []
    monkeypatch.setattr(cg, 'enable_hidpi_awareness', lambda: order.append('dpi'))
    monkeypatch.setattr(cg, 'configure_windows_app_id', lambda: order.append('app_id'))
    monkeypatch.setattr(cg, 'configure_hidpi_scaling', lambda _root: order.append('scale'))
    fake_root = _FakeRoot()
    assert cg.create_hidpi_root(lambda: (order.append('root'), fake_root)[1]) is fake_root
    assert order == ['dpi', 'app_id', 'root', 'scale']


def test_configure_window_icon_sets_default_multi_size_icon_and_falls_back(monkeypatch):
    import tobes_ui.common_gui as cg  # pylint: disable=import-outside-toplevel
    from tobes_ui.ui_elements import APP_ICON_SIZES  # pylint: disable=import-outside-toplevel

    # Headless fake root lacking iconphoto/tk safely no-ops
    assert cg.configure_window_icon(_FakeRoot()) is False

    # Stub root records iconphoto(True, *photos) and retains references
    calls: list[tuple[bool, tuple[object, ...]]] = []

    class _StubIconRoot:
        def __init__(self, exc=None):
            self.tk = object()
            self._exc = exc

        def iconphoto(self, default, *photos):
            if self._exc is not None:
                raise self._exc
            calls.append((default, photos))

    fake_photos = tuple(SimpleNamespace(width=lambda s=s: s, height=lambda s=s: s)
                        for s in APP_ICON_SIZES)
    monkeypatch.setattr(
        cg,
        'load_app_icon_photos',
        lambda _master, name='app_icon': (
            (_ for _ in ()).throw(FileNotFoundError(name))
            if name == 'missing'
            else fake_photos
        ),
    )

    stub = _StubIconRoot()
    assert cg.configure_window_icon(stub) is True
    assert calls == [(True, fake_photos)]
    assert getattr(stub, '_app_icon_photos') == fake_photos

    assert cg.configure_window_icon(stub, icon_name='missing') is False
    assert cg.configure_window_icon(_StubIconRoot(exc=tk.TclError('bad'))) is False

    # Restore real loader for live-Tk verification
    monkeypatch.undo()
    root = _hidden_tk_root()
    try:
        configure_window(root, 'Icon Test', lambda: None)
        photos = getattr(root, '_app_icon_photos')
        assert [(p.width(), p.height()) for p in photos] == [(s, s) for s in APP_ICON_SIZES]
        child = tk.Toplevel(root)
        child.withdraw()
        child.destroy()
    finally:
        root.destroy()

    # Empty-state PlotGUI startup attaches the multi-resolution app icon
    root = _hidden_tk_root()
    gui = PlotGUI(root, spectrometer=None)
    try:
        photos = getattr(root, '_app_icon_photos')
        assert [(p.width(), p.height()) for p in photos] == [(s, s) for s in APP_ICON_SIZES]
    finally:
        gui.close()
