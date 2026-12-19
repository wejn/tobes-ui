"""Unit tests for window geometry parsing, clamping, tracking, and persistence."""

import json
import sys
import tkinter as tk
from types import SimpleNamespace

import pytest

from tobes_ui.common_gui import configure_window, ui_dpi_scale
from tobes_ui.window_state import (
    WINDOW_STATE_SCHEMA_VERSION,
    WindowGeometry,
    WindowGeometryTracker,
    WindowStateStore,
    apply_window_maximized,
    format_geometry_spec,
    get_desktop_bounds,
    is_window_maximized,
    is_window_normal,
    parse_geometry_spec,
    resolve_restored_geometry,
    restore_window_geometry,
)

# pylint: disable=missing-function-docstring,missing-class-docstring,protected-access
# pylint: disable=too-few-public-methods,too-many-locals,too-many-statements


def test_geometry_spec_parsing_and_formatting():
    assert parse_geometry_spec('1024x680') == (1024, 680, None, None)
    assert parse_geometry_spec('1200x800+100+50') == (1200, 800, 100, 50)
    assert parse_geometry_spec('1200x800+-40+-10') == (1200, 800, -40, -10)
    assert parse_geometry_spec('1200x800+0+0') == (1200, 800, 0, 0)
    assert parse_geometry_spec('1x1+0+0') is None
    assert parse_geometry_spec('invalid') is None
    assert parse_geometry_spec('1024x680-10+20') is None
    assert parse_geometry_spec(123) is None  # type: ignore[arg-type]

    assert format_geometry_spec(1024, 680) == '1024x680'
    assert format_geometry_spec(1200, 800, 100, 50) == '1200x800+100+50'
    assert format_geometry_spec(1200, 800, -40, -10) == '1200x800+-40+-10'
    assert format_geometry_spec(1200, 800, 100, None) == '1200x800'


def test_window_geometry_serialization_and_validation():
    geom = WindowGeometry(width=1280, height=720, x=50, y=60, maximized=True)
    assert geom.to_dict() == {
        'width': 1280,
        'height': 720,
        'x': 50,
        'y': 60,
        'maximized': True,
    }
    assert WindowGeometry.from_dict(geom.to_dict()) == geom

    size_only = WindowGeometry(width=900, height=600)
    assert size_only.to_dict() == {'width': 900, 'height': 600, 'maximized': False}
    assert WindowGeometry.from_dict(size_only.to_dict()) == size_only

    # Partial/invalid coords drop position while keeping valid size
    partial = WindowGeometry.from_dict({'width': 1000, 'height': 700, 'x': 100, 'maximized': 'yes'})
    assert partial == WindowGeometry(width=1000, height=700, x=None, y=None, maximized=False)

    # Invalid size or non-mapping returns None
    for bad in (
        None,
        [],
        {'width': 1, 'height': 600},
        {'width': True, 'height': 600},
        {'width': 1000, 'height': 99999},
        {'width': '1000', 'height': 600},
    ):
        assert WindowGeometry.from_dict(bad) is None


def test_window_state_store_round_trip_corrupt_and_remove(tmp_path):
    unbacked = WindowStateStore()
    assert unbacked.path is None
    unbacked.save()
    assert unbacked.remove() is False

    path = tmp_path / 'cfg' / 'window_state.json'
    store = WindowStateStore(path)
    store.load()
    assert store.get('main') is None

    main_geom = WindowGeometry(width=1100, height=740, x=80, y=40, maximized=False)
    cal_geom = WindowGeometry(width=960, height=620, x=120, y=90, maximized=True)
    store.set('main', main_geom)
    store.set('calibration', cal_geom)
    store.save()
    assert path.exists()
    assert not list(path.parent.glob('*.tmp'))
    payload = json.loads(path.read_text(encoding='utf-8'))
    assert payload['version'] == WINDOW_STATE_SCHEMA_VERSION

    reloaded = WindowStateStore(path)
    reloaded.load()
    assert reloaded.get('main') == main_geom
    assert reloaded.get('calibration') == cal_geom

    # Corrupt/invalid entries fall back gracefully
    reloaded.load_dict({
        'windows': {
            'good': {'width': 800, 'height': 600},
            'bad': {'width': -10, 'height': 600},
            42: {'width': 800, 'height': 600},
        }
    })
    assert reloaded.get('good') == WindowGeometry(width=800, height=600)
    assert reloaded.get('bad') is None

    reloaded.load_dict({'windows': 'nope'})
    assert reloaded.get('good') is None

    path.write_text('{bad json', encoding='utf-8')
    reloaded.load()
    assert reloaded.get('main') is None

    path.write_text('[1, 2, 3]', encoding='utf-8')
    reloaded.load()
    assert reloaded.get('main') is None

    assert reloaded.remove() is True
    assert not path.exists()
    assert reloaded.remove() is False


def test_resolve_restored_geometry_modes_clamping_and_multimonitor():
    saved = WindowGeometry(width=1200, height=800, x=100, y=50, maximized=True)

    assert resolve_restored_geometry(
        saved, mode='off', minsize=(800, 520), desktop_bounds=(0, 0, 1920, 1080)
    ) is None

    # Size-only strips position
    assert resolve_restored_geometry(
        saved, mode='size', minsize=(800, 520), desktop_bounds=(0, 0, 1920, 1080)
    ) == ('1200x800', True)

    # Size & position keeps visible rect
    assert resolve_restored_geometry(
        saved, mode='size_and_position', minsize=(800, 520), desktop_bounds=(0, 0, 1920, 1080)
    ) == ('1200x800+100+50', True)

    # Negative coords on left secondary monitor remain valid when inside virtual desktop
    left_mon = WindowGeometry(width=1000, height=700, x=-1200, y=50)
    assert resolve_restored_geometry(
        left_mon,
        mode='size_and_position',
        minsize=(800, 520),
        desktop_bounds=(-1920, 0, 3840, 1080),
    ) == ('1000x700+-1200+50', False)

    # Unplugged external monitor drops position while keeping clamped size
    offscreen = WindowGeometry(width=1200, height=800, x=2200, y=100)
    assert resolve_restored_geometry(
        offscreen,
        mode='size_and_position',
        minsize=(800, 520),
        desktop_bounds=(0, 0, 1920, 1080),
    ) == ('1200x800', False)

    # 4K window restored onto 1080p screen clamps down to screen
    huge = WindowGeometry(width=3000, height=2000, x=10, y=10)
    assert resolve_restored_geometry(
        huge,
        mode='size_and_position',
        minsize=(800, 520),
        desktop_bounds=(0, 0, 1920, 1080),
    ) == ('1920x1080+10+10', False)

    # Tiny window clamps up to minsize
    tiny = WindowGeometry(width=300, height=200, x=40, y=40)
    assert resolve_restored_geometry(
        tiny,
        mode='size_and_position',
        minsize=(800, 520),
        desktop_bounds=(0, 0, 1920, 1080),
    ) == ('800x520+40+40', False)


def test_get_desktop_bounds_and_maximize_helpers(monkeypatch):
    # Win32 virtual screen metrics path
    metrics = {76: -1920, 77: 0, 78: 3840, 79: 1080}
    fake_ctypes = SimpleNamespace(
        windll=SimpleNamespace(
            user32=SimpleNamespace(GetSystemMetrics=lambda idx: metrics[idx])
        )
    )
    monkeypatch.setattr('tobes_ui.window_state.sys.platform', 'win32')
    monkeypatch.setattr('tobes_ui.window_state.ctypes', fake_ctypes)
    assert get_desktop_bounds(object()) == (-1920, 0, 3840, 1080)

    # vroot fallback on non-Windows
    monkeypatch.setattr('tobes_ui.window_state.sys.platform', 'linux')
    vroot = SimpleNamespace(
        winfo_vrootx=lambda: -100,
        winfo_vrooty=lambda: 0,
        winfo_vrootwidth=lambda: 2560,
        winfo_vrootheight=lambda: 1440,
    )
    assert get_desktop_bounds(vroot) == (-100, 0, 2560, 1440)

    # screen fallback
    screen_only = SimpleNamespace(
        winfo_screenwidth=lambda: 1920,
        winfo_screenheight=lambda: 1080,
    )
    assert get_desktop_bounds(screen_only) == (0, 0, 1920, 1080)
    assert get_desktop_bounds(object()) is None

    # Maximize detection and apply across platforms
    class _WinStub:
        def __init__(self, state_val='normal', zoomed_attr=False, reject_attr=False):
            self._state = state_val
            self._zoomed = zoomed_attr
            self._reject_attr = reject_attr
            self.calls = []

        def state(self, val=None):
            if val is None:
                return self._state
            self.calls.append(('state', val))
            if self._reject_attr and val == 'zoomed':
                raise tk.TclError('bad state')
            self._state = val
            return val

        def attributes(self, name, val=None):
            if name != '-zoomed' or self._reject_attr:
                raise tk.TclError('unsupported')
            if val is None:
                return self._zoomed
            self.calls.append(('attributes', name, val))
            self._zoomed = bool(val)
            return self._zoomed

    stub = _WinStub()
    assert is_window_normal(stub) is True
    assert is_window_maximized(stub) is False
    assert apply_window_maximized(stub, False) is False

    monkeypatch.setattr('tobes_ui.window_state.sys.platform', 'linux')
    assert apply_window_maximized(stub, True) is True
    assert ('attributes', '-zoomed', True) in stub.calls
    assert is_window_maximized(stub) is True
    assert is_window_normal(stub) is False

    win_stub = _WinStub()
    monkeypatch.setattr('tobes_ui.window_state.sys.platform', 'win32')
    assert apply_window_maximized(win_stub, True) is True
    assert ('state', 'zoomed') in win_stub.calls
    assert is_window_maximized(win_stub) is True

    broken_stub = _WinStub(reject_attr=True)
    assert apply_window_maximized(broken_stub, True) is False
    assert is_window_maximized(broken_stub) is False
    assert is_window_normal(object()) is False

    # Restore original platform reference check sanity
    assert sys.platform


def test_window_geometry_tracker_preserves_normal_bounds_when_maximized_or_iconic():
    class _TrackedRoot:
        def __init__(self):
            self._geom = '1100x700+50+60'
            self._state = 'normal'
            self._zoomed = False
            self.bindings = {}

        def bind(self, seq, fn, add=None):
            if add == '+':
                self.bindings.setdefault(seq, []).append(fn)
            else:
                self.bindings[seq] = [fn]

        def geometry(self, val=None):
            if val is None:
                return self._geom
            self._geom = val
            return val

        def state(self, val=None):
            if val is None:
                return self._state
            self._state = val
            return val

        def attributes(self, name, val=None):
            if name != '-zoomed':
                raise tk.TclError('unsupported')
            if val is None:
                return self._zoomed
            self._zoomed = bool(val)
            return self._zoomed

        def fire_configure(self, widget=None):
            event = SimpleNamespace(widget=self if widget is None else widget)
            for fn in self.bindings.get('<Configure>', ()):
                fn(event)

    root = _TrackedRoot()
    tracker = WindowGeometryTracker(root)
    root.fire_configure()

    # Child widget configure events must be ignored
    root._geom = '200x100+0+0'
    root.fire_configure(widget=object())
    assert tracker._last_normal == WindowGeometry(
        width=1100, height=700, x=50, y=60, maximized=False
    )

    # Set back to valid normal geometry and record it
    root._geom = '1280x760+120+80'
    root.fire_configure()

    # Maximize: normal bounds preserved, maximized=True
    root._zoomed = True
    root._geom = '1920x1080+0+0'
    root.fire_configure()
    assert tracker.capture(include_position=True) == WindowGeometry(
        width=1280, height=760, x=120, y=80, maximized=True
    )
    assert tracker.capture(include_position=False) == WindowGeometry(
        width=1280, height=760, x=None, y=None, maximized=True
    )

    # Minimize (iconic): normal bounds preserved
    root._zoomed = False
    root._state = 'iconic'
    root._geom = '1x1+-32000+-32000'
    root.fire_configure()
    assert tracker.capture(include_position=True) == WindowGeometry(
        width=1280, height=760, x=120, y=80, maximized=False
    )

    # Initial normal seed survives immediate maximize before first configure
    initial = WindowGeometry(width=1050, height=690, x=30, y=40, maximized=True)
    root2 = _TrackedRoot()
    root2._zoomed = True
    root2._geom = '1920x1080+0+0'
    tracker2 = WindowGeometryTracker(root2, initial_normal=initial)
    assert tracker2.capture(include_position=True) == initial


def test_configure_window_scale_geometry_false_skips_double_scaling(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.overrideredirect(True)
    try:
        scale = ui_dpi_scale(root)
        target_w = int(round(900 * scale))
        target_h = int(round(600 * scale))
        screen_w = int(root.winfo_screenwidth())
        screen_h = int(root.winfo_screenheight())
        expected_w = min(target_w, screen_w)
        expected_h = min(target_h, screen_h)

        store = WindowStateStore(tmp_path / 'window_state.json')
        store.set('main', WindowGeometry(width=expected_w, height=expected_h, x=10, y=10))
        store.save()

        # Verify configure_window directly does not multiply geometry when scale_geometry=False
        configure_window(
            root,
            'test',
            lambda: None,
            geometry=f'{expected_w}x{expected_h}',
            minsize=(800, 520),
            scale_geometry=False,
        )
        root.update()
        parsed = parse_geometry_spec(root.geometry())
        assert parsed is not None
        assert parsed[0] == expected_w
        assert parsed[1] == expected_h

        # Verify restore_window_geometry applies saved size without double scaling
        tracker, restore_max = restore_window_geometry(
            root,
            'test',
            lambda: None,
            window_key='main',
            mode='size',
            store=WindowStateStore(tmp_path / 'window_state.json'),
        )
        assert tracker is not None
        assert restore_max is False
        root.update()
        parsed_restored = parse_geometry_spec(root.geometry())
        assert parsed_restored is not None
        assert parsed_restored[0] == expected_w
        assert parsed_restored[1] == expected_h
    finally:
        root.destroy()


def _make_live_plot_gui(root, settings_store, window_state_store):
    from tobes_ui.graph_options import GraphOptionsStore  # pylint: disable=import-outside-toplevel
    from tobes_ui.new_plot import PlotGUI  # pylint: disable=import-outside-toplevel
    from tobes_ui.types import RefreshType  # pylint: disable=import-outside-toplevel

    return PlotGUI(
        root,
        None,
        refresh_type=RefreshType.DISABLED,
        settings_store=settings_store,
        graph_options_store=GraphOptionsStore(),
        window_state_store=window_state_store,
    )


def test_plot_gui_saves_and_restores_size_and_position_without_double_scaling(tmp_path):
    from tobes_ui.app_settings import (  # pylint: disable=import-outside-toplevel
        AppSettings,
        AppSettingsStore,
    )

    cfg_path = tmp_path / 'settings.json'
    state_path = tmp_path / 'window_state.json'
    s_store = AppSettingsStore(cfg_path)
    s_store.save(AppSettings(window_geometry_mode='size_and_position'))

    try:
        root1 = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root1.overrideredirect(True)
    gui1 = _make_live_plot_gui(root1, s_store, WindowStateStore(state_path))
    try:
        scale = ui_dpi_scale(root1)
        screen_w = int(root1.winfo_screenwidth())
        screen_h = int(root1.winfo_screenheight())
        target_w = min(int(round(920 * scale)), screen_w - 40)
        target_h = min(int(round(620 * scale)), screen_h - 40)
        target_x, target_y = 20, 25
        root1.geometry(f'{target_w}x{target_h}+{target_x}+{target_y}')
        root1.update()
        expected = parse_geometry_spec(root1.geometry())
        assert expected is not None
    finally:
        gui1.close()

    assert state_path.exists()
    saved_data = json.loads(state_path.read_text(encoding='utf-8'))['windows']['main']
    assert (saved_data['width'], saved_data['height']) == (expected[0], expected[1])
    assert (saved_data['x'], saved_data['y']) == (expected[2], expected[3])

    root2 = tk.Tk()
    root2.overrideredirect(True)
    gui2 = _make_live_plot_gui(root2, s_store, WindowStateStore(state_path))
    try:
        root2.update()
        restored = parse_geometry_spec(root2.geometry())
        assert restored == expected
    finally:
        gui2.close()


def test_plot_gui_size_mode_and_apply_vs_apply_save_semantics(tmp_path):
    from tobes_ui.app_settings import (  # pylint: disable=import-outside-toplevel
        AppSettings,
        AppSettingsStore,
    )

    cfg_path = tmp_path / 'settings.json'
    state_path = tmp_path / 'window_state.json'
    s_store = AppSettingsStore(cfg_path)
    s_store.save(AppSettings(window_geometry_mode='size'))

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.overrideredirect(True)
    gui = _make_live_plot_gui(root, s_store, WindowStateStore(state_path))
    try:
        scale = ui_dpi_scale(root)
        screen_w = int(root.winfo_screenwidth())
        screen_h = int(root.winfo_screenheight())
        width = min(int(round(900 * scale)), screen_w - 40)
        height = min(int(round(600 * scale)), screen_h - 40)
        root.geometry(f'{width}x{height}+30+30')
        root.update()

        # Apply (persist=False) switching to 'off' must NOT write or remove window_state.json
        assert not state_path.exists()
        gui.apply_app_settings(AppSettings(window_geometry_mode='off'), persist=False)
        assert not state_path.exists()

        # Restore 'size' and Apply & Save -> writes width/height WITHOUT x/y
        gui.apply_app_settings(AppSettings(window_geometry_mode='size'), persist=True)
        assert state_path.exists()
        saved_main = json.loads(state_path.read_text(encoding='utf-8'))['windows']['main']
        assert 'x' not in saved_main and 'y' not in saved_main

        # Apply (persist=False) to 'off' leaves existing window_state.json intact
        gui.apply_app_settings(AppSettings(window_geometry_mode='off'), persist=False)
        assert state_path.exists()

        # Apply & Save with 'off' removes window_state.json
        gui.apply_app_settings(AppSettings(window_geometry_mode='off'), persist=True)
        assert not state_path.exists()
    finally:
        gui.close()

    # Starting PlotGUI with 'off' removes stale window_state.json
    state_path.write_text(
        json.dumps({'version': 1, 'windows': {'main': {'width': 900, 'height': 600}}}),
        encoding='utf-8',
    )
    assert state_path.exists()
    root_stale = tk.Tk()
    root_stale.withdraw()
    gui_stale = _make_live_plot_gui(root_stale, s_store, WindowStateStore(state_path))
    try:
        assert not state_path.exists()
    finally:
        gui_stale.close()


def test_wavelength_calibration_gui_preserves_main_window_state(monkeypatch, tmp_path):
    from tobes_ui.common_gui import AcquisitionRunner  # pylint: disable=import-outside-toplevel
    from tobes_ui.wavelength_calibration import (  # pylint: disable=import-outside-toplevel
        WavelengthCalibrationGUI,
    )

    state_path = tmp_path / 'window_state.json'
    store = WindowStateStore(state_path)
    main_geom = WindowGeometry(width=1100, height=720, x=40, y=50, maximized=False)
    store.set('main', main_geom)
    store.save()

    class _WLCStub:
        def supports_wavelength_calibration(self):
            return True

        def read_wavelength_calibration(self):
            return [380.0, 1.0, 0.0, 0.0]

        def property_set(self, _key, _value):
            return None

    monkeypatch.setattr('tobes_ui.wavelength_calibration.configure_default_styles', lambda _r: None)
    monkeypatch.setattr(WavelengthCalibrationGUI, '_setup_ui', lambda _self: None)
    monkeypatch.setattr(AcquisitionRunner, 'start', lambda _self: None)

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.overrideredirect(True)
    gui = WavelengthCalibrationGUI(
        root,
        _WLCStub(),
        window_geometry_mode='size_and_position',
        window_state_store=WindowStateStore(state_path),
    )
    try:
        scale = ui_dpi_scale(root)
        screen_w = int(root.winfo_screenwidth())
        screen_h = int(root.winfo_screenheight())
        width = min(int(round(880 * scale)), screen_w - 40)
        height = min(int(round(580 * scale)), screen_h - 40)
        root.geometry(f'{width}x{height}+15+20')
        root.update()
        expected_cal = parse_geometry_spec(root.geometry())
        assert expected_cal is not None
    finally:
        gui.close()

    reloaded = WindowStateStore(state_path)
    reloaded.load()
    assert reloaded.get('main') == main_geom
    assert reloaded.get('calibration') == WindowGeometry(
        width=expected_cal[0],
        height=expected_cal[1],
        x=expected_cal[2],
        y=expected_cal[3],
        maximized=False,
    )
