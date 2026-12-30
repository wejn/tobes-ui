"""Tests for UiState, UiStateStore, and PlotGUI UI-state persistence."""

import json

from tobes_ui.ui_state import UI_STATE_SCHEMA_VERSION, UiState, UiStateStore

# pylint: disable=missing-function-docstring,protected-access,too-many-arguments,too-many-locals,too-many-statements


def test_ui_state_serialization_and_validation():
    defaults = UiState()
    assert defaults.to_dict() == {
        'version': UI_STATE_SCHEMA_VERSION,
        'history_open': False,
        'capture_options_open': False,
        'graph_options_open': False,
    }
    assert UiState.from_dict(defaults.to_dict()) == defaults

    custom = UiState(
        history_open=True,
        capture_options_open=True,
        graph_options_open=True,
        history_sash=320,
    )
    assert custom.to_dict() == {
        'version': UI_STATE_SCHEMA_VERSION,
        'history_open': True,
        'capture_options_open': True,
        'graph_options_open': True,
        'history_sash': 320,
    }
    assert UiState.from_dict(custom.to_dict()) == custom

    # Non-mapping or invalid field values fall back cleanly per field
    assert UiState.from_dict(None) == defaults
    assert UiState.from_dict([]) == defaults
    assert UiState.from_dict({
        'history_open': 'yes',
        'capture_options_open': True,
        'graph_options_open': 1,
        'history_sash': -10,
    }) == UiState(capture_options_open=True, history_sash=None)
    assert UiState.from_dict({'history_sash': True}).history_sash is None
    assert UiState.from_dict({'history_sash': 0}).history_sash is None
    assert UiState.from_dict({'history_sash': 99999}).history_sash is None


def test_ui_state_store_round_trip_corrupt_and_remove(tmp_path):
    unbacked = UiStateStore()
    assert unbacked.path is None
    assert unbacked.load() == UiState()
    unbacked.save(UiState(history_open=True, history_sash=250))
    assert unbacked.remove() is False

    path = tmp_path / 'cfg' / 'ui_state.json'
    store = UiStateStore(path)
    assert store.load() == UiState()

    state = UiState(history_open=True, graph_options_open=True, history_sash=310)
    store.save(state)
    assert path.exists()
    assert not list(path.parent.glob('*.tmp'))
    assert json.loads(path.read_text(encoding='utf-8'))['version'] == UI_STATE_SCHEMA_VERSION
    assert store.load() == state

    path.write_text('{bad json', encoding='utf-8')
    assert store.load() == UiState()

    path.write_text('[1, 2, 3]', encoding='utf-8')
    assert store.load() == UiState()

    assert store.remove() is True
    assert not path.exists()
    assert store.remove() is False


def _long_named_spectrum(name: str):
    from tests.test_graph_options import make_spectrum  # pylint: disable=import-outside-toplevel

    return make_spectrum({wl: 100.0 for wl in range(380, 781, 10)}, name=name)


def _make_live_gui(root, s_store, ui_store, *, initial_data=None, spectrometer=None, refresh=None):
    from tobes_ui.graph_options import GraphOptionsStore  # pylint: disable=import-outside-toplevel
    from tobes_ui.new_plot import PlotGUI  # pylint: disable=import-outside-toplevel
    from tobes_ui.types import RefreshType  # pylint: disable=import-outside-toplevel
    from tobes_ui.window_state import WindowStateStore  # pylint: disable=import-outside-toplevel

    eff_refresh = RefreshType.DISABLED if refresh is None else refresh
    return PlotGUI(
        root,
        spectrometer,
        initial_data=initial_data,
        refresh_type=eff_refresh,
        settings_store=s_store,
        graph_options_store=GraphOptionsStore(),
        window_state_store=WindowStateStore(),
        ui_state_store=ui_store,
    )


def _flush_tk(root) -> None:
    for _ in range(3):
        root.update()
        root.update_idletasks()
    root.update()


def _dpi_scale(root) -> float:
    from tkinter import font as tkfont  # pylint: disable=import-outside-toplevel

    dpi_scale = root.winfo_fpixels('1i') / 96.0
    font_scale = tkfont.nametofont('TkDefaultFont').metrics('linespace') / 17.0
    return max(1.0, dpi_scale, font_scale)


def test_plot_gui_remembers_open_panels_toggle_buttons_and_history_sash(tmp_path):
    import tkinter as tk  # pylint: disable=import-outside-toplevel
    import pytest  # pylint: disable=import-outside-toplevel
    from tobes_ui.app_settings import AppSettings, AppSettingsStore  # pylint: disable=import-outside-toplevel

    s_store = AppSettingsStore(tmp_path / 'settings.json')
    s_store.save(AppSettings(remember_ui_state=True))
    ui_path = tmp_path / 'ui_state.json'
    long_data = {
        'a': _long_named_spectrum('Very Long Spectrum Name For Sash Width Verification Alpha'),
        'b': _long_named_spectrum('Another Very Long Spectrum Name For Testing Sash Beta'),
    }

    try:
        root1 = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    scale = _dpi_scale(root1)
    wide_geo = f'{int(round(1200 * scale))}x{int(round(700 * scale))}+0+0'
    root1.overrideredirect(True)
    gui1 = _make_live_gui(root1, s_store, UiStateStore(ui_path), initial_data=long_data)
    try:
        # Apply after PlotGUI.__init__, which sets DEFAULT_GEOMETRY via configure_window.
        root1.geometry(wide_geo)
        gui1.action_show_history_panel(True)
        gui1.action_show_graph_options_panel(True)
        _flush_tk(root1)

        nat_w = gui1._view.history_natural_width()
        target_sash = min(
            max(int(round(330 * scale)), gui1._view.history.frame.winfo_reqwidth() + 20),
            nat_w,
            int(round(550 * scale)),
        )
        gui1._view.plot_area.main_frame.sash_place(0, target_sash, 0)
        _flush_tk(root1)
        expected_sash = gui1._view.get_history_sash()
        assert expected_sash is not None
    finally:
        gui1.close()

    saved = UiStateStore(ui_path).load()
    assert saved.history_open is True
    assert saved.graph_options_open is True
    assert saved.capture_options_open is False
    assert saved.history_sash == expected_sash

    # Reopening restores open panels, pressed toggle buttons, and history sash
    root2 = tk.Tk()
    root2.overrideredirect(True)
    gui2 = _make_live_gui(root2, s_store, UiStateStore(ui_path), initial_data=long_data)
    try:
        root2.geometry(wide_geo)
        _flush_tk(root2)
        assert gui2._view.history_panel_visible() is True
        assert gui2._view.graph_options_panel_visible() is True
        assert gui2._view.capture_options_panel_visible() is False
        assert gui2._view.toolbar.buttons['history_toggle_button']._var.get() is True
        assert gui2._view.toolbar.buttons['graph_options_toggle_button']._var.get() is True
        restored_sash = gui2._view.get_history_sash()
        assert restored_sash is not None
        assert abs(restored_sash - expected_sash) <= 4
        assert abs(gui2._view.history.frame.winfo_width() - (expected_sash - 1)) <= 6
    finally:
        gui2.close()


def test_plot_gui_closed_history_sash_capture_preservation_and_disable_removal(tmp_path):
    import tkinter as tk  # pylint: disable=import-outside-toplevel
    import pytest  # pylint: disable=import-outside-toplevel
    from tobes_ui.app_settings import AppSettings, AppSettingsStore  # pylint: disable=import-outside-toplevel

    s_store = AppSettingsStore(tmp_path / 'settings.json')
    s_store.save(AppSettings(remember_ui_state=True))
    ui_path = tmp_path / 'ui_state.json'
    long_data = {
        'a': _long_named_spectrum('Very Long Spectrum Name For Sash Width Verification Alpha'),
    }

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    scale = _dpi_scale(root)
    seeded_sash = int(round(340 * scale))
    wide_geo = f'{int(round(1200 * scale))}x{int(round(700 * scale))}+0+0'

    # Pre-seed history closed, capture open, specific sash
    UiStateStore(ui_path).save(
        UiState(
            history_open=False,
            capture_options_open=True,
            graph_options_open=False,
            history_sash=seeded_sash,
        )
    )

    root.overrideredirect(True)
    gui = _make_live_gui(root, s_store, UiStateStore(ui_path), initial_data=long_data)
    try:
        root.geometry(wide_geo)
        _flush_tk(root)
        # History starts closed; capture stays closed without spectrometer
        assert gui._view.history_panel_visible() is False
        assert gui._view.capture_options_panel_visible() is False
        assert gui._view.get_history_sash() == seeded_sash

        # Opening History now uses the pre-seeded sash
        gui.action_show_history_panel(True)
        _flush_tk(root)
        assert abs(gui._view.get_history_sash() - seeded_sash) <= 4
        assert abs(gui._view.history.frame.winfo_width() - (seeded_sash - 1)) <= 6

        # Apply (persist=False) disabling remember_ui_state keeps ui_state.json intact
        gui.apply_app_settings(AppSettings(remember_ui_state=False), persist=False)
        assert ui_path.exists()

        # Apply & Save disabling remember_ui_state deletes ui_state.json
        gui.apply_app_settings(AppSettings(remember_ui_state=False), persist=True)
        assert not ui_path.exists()
    finally:
        gui.close()

    # Preserves capture_options_open=True when closing in RefreshType.DISABLED
    s_store.save(AppSettings(remember_ui_state=True))
    UiStateStore(ui_path).save(UiState(capture_options_open=True, history_sash=310))
    root2 = tk.Tk()
    root2.overrideredirect(True)
    gui2 = _make_live_gui(root2, s_store, UiStateStore(ui_path))
    try:
        assert gui2._view.capture_options_panel_visible() is False
    finally:
        gui2.close()
    assert UiStateStore(ui_path).load().capture_options_open is True
    assert UiStateStore(ui_path).load().history_sash == 310

    # Starting with remember_ui_state=False removes stale ui_state.json
    s_store.save(AppSettings(remember_ui_state=False))
    root3 = tk.Tk()
    root3.withdraw()
    gui3 = _make_live_gui(root3, s_store, UiStateStore(ui_path))
    try:
        assert not ui_path.exists()
    finally:
        gui3.close()


def test_plot_gui_restores_and_preserves_history_sash_when_empty(tmp_path):
    import tkinter as tk  # pylint: disable=import-outside-toplevel
    import pytest  # pylint: disable=import-outside-toplevel
    from tobes_ui.app_settings import AppSettings, AppSettingsStore  # pylint: disable=import-outside-toplevel

    s_store = AppSettingsStore(tmp_path / 'settings.json')
    s_store.save(AppSettings(remember_ui_state=True))
    ui_path = tmp_path / 'ui_state.json'

    # 1. Empty history & no spectrometer restores saved sash and preserves it on close
    try:
        root1 = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    scale = _dpi_scale(root1)
    saved_sash = int(round(500 * scale))
    wide_geo = f'{int(round(1400 * scale))}x{int(round(700 * scale))}+0+0'
    narrow_w = int(round(860 * scale))
    narrow_geo = f'{narrow_w}x{int(round(560 * scale))}+0+0'
    UiStateStore(ui_path).save(UiState(history_open=True, history_sash=saved_sash))

    root1.overrideredirect(True)
    gui1 = _make_live_gui(root1, s_store, UiStateStore(ui_path), initial_data={})
    try:
        root1.geometry(wide_geo)
        _flush_tk(root1)
        assert gui1._view.history_panel_visible() is True
        assert abs(gui1._view.get_history_sash() - saved_sash) <= 4
        assert abs(gui1._view.history.frame.winfo_width() - (saved_sash - 1)) <= 6
    finally:
        gui1.close()
    assert abs(UiStateStore(ui_path).load().history_sash - saved_sash) <= 4

    # 2. Narrow window clamps visually while preserving saved sash until resized wider
    UiStateStore(ui_path).save(UiState(history_open=True, history_sash=saved_sash))
    root2 = tk.Tk()
    root2.overrideredirect(True)
    gui2 = _make_live_gui(root2, s_store, UiStateStore(ui_path), initial_data={})
    try:
        root2.geometry(narrow_geo)
        _flush_tk(root2)
        main_frame = gui2._view.plot_area.main_frame
        assert main_frame.winfo_width() // 2 < saved_sash - 10
        assert gui2._view.history.frame.winfo_width() <= main_frame.winfo_width() // 2
        assert gui2._view.history.frame.winfo_width() < saved_sash - 10
    finally:
        gui2.close()
    assert UiStateStore(ui_path).load().history_sash == saved_sash

    root3 = tk.Tk()
    root3.overrideredirect(True)
    gui3 = _make_live_gui(root3, s_store, UiStateStore(ui_path), initial_data={})
    try:
        root3.geometry(narrow_geo)
        _flush_tk(root3)
        main_frame = gui3._view.plot_area.main_frame
        assert main_frame.winfo_width() // 2 < saved_sash - 10
        assert gui3._view.history.frame.winfo_width() <= main_frame.winfo_width() // 2
        assert gui3._view.history.frame.winfo_width() < saved_sash - 10

        root3.geometry(wide_geo)
        _flush_tk(root3)
        assert abs(gui3._view.get_history_sash() - saved_sash) <= 4
        assert abs(gui3._view.history.frame.winfo_width() - (saved_sash - 1)) <= 6

        # 3. Manual drag narrower updates both live sash and persisted ui_state.json
        req_w = gui3._view.history.frame.winfo_reqwidth()
        drag_target = min(
            saved_sash - 40,
            max(req_w + 30, int(round(260 * scale))),
        )
        assert req_w + 10 < drag_target < saved_sash - 10
        sx, _sy = main_frame.sash_coord(0)
        main_frame.event_generate('<ButtonPress-1>', x=sx + 1, y=40)
        main_frame.event_generate('<B1-Motion>', x=drag_target, y=40)
        main_frame.event_generate('<ButtonRelease-1>', x=drag_target, y=40)
        _flush_tk(root3)
        assert abs(gui3._view.get_history_sash() - drag_target) <= 4
    finally:
        gui3.close()
    assert abs(UiStateStore(ui_path).load().history_sash - drag_target) <= 4
