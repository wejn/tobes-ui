"""Tests for AppOptionsDialog and PlotGUI application-settings persistence."""

import tkinter as tk

import pytest

from tobes_ui.app_options_dialog import AppOptionsDialog, AppOptionsResult
from tobes_ui.app_settings import (
    AppSettings,
    AppSettingsStore,
    MAX_HISTORY_SIZE,
    MIN_EXPORT_DIM,
    MIN_EXPORT_DPI,
)
from tobes_ui.graph_options import GraphOptionsStore
from tobes_ui.new_plot import PlotGUI
from tobes_ui.plot_view import HistoryWidgets, PlotAreaWidgets, ToolbarWidgets
from tobes_ui.types import GraphType, RefreshType

from tests.gui_helpers import HeadlessRoot, make_headless_plot_gui
from tests.test_graph_options import make_canvas, make_spectrum

# pylint: disable=missing-function-docstring,missing-class-docstring,protected-access
# pylint: disable=too-few-public-methods,too-many-locals,too-many-statements


@pytest.fixture(name='tk_root')
def _tk_root_fixture():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    yield root
    root.destroy()


def _collect_button_texts(widget) -> list[str]:
    texts = []
    for child in widget.winfo_children():
        if child.winfo_class() == 'TButton':
            texts.append(str(child.cget('text')))
        texts.extend(_collect_button_texts(child))
    return texts


def test_app_options_dialog_validation_reset_cancel_and_apply_save(tk_root, tmp_path):
    initial = AppSettings(
        history_size=75,
        file_template='{name}-{graph_type}',
        export_dpi=200,
        auto_capture=False,
        confirm_unsaved=False,
        skip_save_dialog=True,
        export_size_mode='fixed',
        export_width=1366,
        export_height=768,
        rainbow_mode='cie_1931_2',
        rainbow_image_path='',
        log_level='info',
        open_file_type='ohs',
        save_graph_options=True,
        icon_size='huge',
        window_geometry_mode='size_and_position',
        remember_ui_state=True,
        initial_graph_type='cie1931',
    )
    dlg = AppOptionsDialog(tk_root, initial, settings_path=tmp_path / 'settings.json')
    try:
        assert dlg.title() == 'Application Options'
        btn_texts = _collect_button_texts(dlg)
        for label in ('Reset defaults', 'Cancel', 'Apply', 'Apply & Save'):
            assert label in btn_texts
        assert 'OK' not in btn_texts
        assert dlg._history_size_var.get() == '75'
        assert dlg._file_template_var.get() == '{name}-{graph_type}'
        assert dlg._export_dpi_var.get() == '200'
        assert dlg._auto_capture_var.get() is False
        assert dlg._confirm_unsaved_var.get() is False
        assert dlg._skip_save_dialog_var.get() is True
        assert dlg._export_size_mode_var.get() == 'fixed'
        assert dlg._export_width_var.get() == '1366'
        assert dlg._export_height_var.get() == '768'
        assert dlg._selected_rainbow_mode() == 'cie_1931_2'
        assert dlg._log_level_var.get() == 'INFO'
        assert dlg._selected_open_file_type() == 'ohs'
        assert dlg._save_graph_options_var.get() is True
        assert dlg._icon_size_var.get() == 'huge'
        assert dlg._window_geometry_mode_var.get() == 'size_and_position'
        assert dlg._remember_ui_state_var.get() is True
        assert dlg._selected_initial_graph_type() == 'cie1931'
        assert all(str(w.cget('state')) == 'normal' for w in dlg._export_dim_widgets)

        # Switching to 'current' disables dimension spinboxes
        dlg._export_size_mode_var.set('current')
        dlg._sync_export_dim_state()
        assert all(str(w.cget('state')) == 'disabled' for w in dlg._export_dim_widgets)

        # Invalid inputs populate inline error and block both Apply and Apply & Save
        for attr, bad_val in (
            ('_history_size_var', '0'),
            ('_history_size_var', 'abc'),
            ('_history_size_var', str(MAX_HISTORY_SIZE + 1)),
            ('_export_dpi_var', str(MIN_EXPORT_DPI - 1)),
            ('_export_dpi_var', 'xyz'),
            ('_export_width_var', str(MIN_EXPORT_DIM - 1)),
            ('_export_width_var', 'wide'),
            ('_export_height_var', '99999'),
            ('_file_template_var', ''),
            ('_file_template_var', '{missing}'),
        ):
            dlg._on_reset_defaults()
            getattr(dlg, attr).set(bad_val)
            assert dlg.validate() is False
            assert dlg._error_var.get() != ''
            dlg._on_apply()
            assert dlg.result is None
            dlg._on_apply_save()
            assert dlg.result is None

        # Reset defaults clears errors and restores default values
        dlg._on_reset_defaults()
        assert dlg._error_var.get() == ''
        assert dlg._log_level_var.get() == 'WARN'
        assert dlg._selected_open_file_type() == 'last'
        assert dlg._save_graph_options_var.get() is False
        assert dlg._icon_size_var.get() == 'normal'
        assert dlg._window_geometry_mode_var.get() == 'off'
        assert dlg._remember_ui_state_var.get() is False
        assert dlg._selected_initial_graph_type() == 'spectrum'
        assert dlg.build_settings() == AppSettings()
        assert all(str(w.cget('state')) == 'disabled' for w in dlg._export_dim_widgets)

        # Modify fields and confirm Apply & Save
        dlg._history_size_var.set('30')
        dlg._file_template_var.set('{name}-{timestamp}')
        dlg._export_dpi_var.set('600')
        dlg._auto_capture_var.set(False)
        dlg._confirm_unsaved_var.set(False)
        dlg._skip_save_dialog_var.set(True)
        dlg._export_size_mode_var.set('fixed')
        dlg._sync_export_dim_state()
        dlg._export_width_var.set('1280')
        dlg._export_height_var.set('720')
        dlg._log_level_var.set('DEBUG')
        dlg._open_file_type_label_var.set('CSV / Text files (*.csv, *.tsv, *.txt)')
        dlg._save_graph_options_var.set(True)
        dlg._icon_size_var.set('small')
        dlg._window_geometry_mode_var.set('size')
        dlg._remember_ui_state_var.set(True)
        dlg._on_apply_save()
        assert dlg.result == AppOptionsResult(
            settings=AppSettings(
                history_size=30,
                file_template='{name}-{timestamp}',
                export_dpi=600,
                auto_capture=False,
                confirm_unsaved=False,
                skip_save_dialog=True,
                export_size_mode='fixed',
                export_width=1280,
                export_height=720,
                log_level='debug',
                open_file_type='csv',
                save_graph_options=True,
                icon_size='small',
                window_geometry_mode='size',
                remember_ui_state=True,
            ),
            persist=True,
        )
    finally:
        if dlg.winfo_exists():
            dlg.destroy()


def test_app_options_dialog_apply_sets_persist_false(tk_root):
    dlg = AppOptionsDialog(tk_root, AppSettings(log_level='info'))
    try:
        dlg._history_size_var.set('12')
        dlg._on_apply()
        assert dlg.result == AppOptionsResult(
            settings=AppSettings(history_size=12, log_level='info'),
            persist=False,
        )
    finally:
        if dlg.winfo_exists():
            dlg.destroy()


def test_app_options_dialog_cancel_returns_none(tk_root):
    cancel_dlg = AppOptionsDialog(tk_root, AppSettings(log_level='info'))
    try:
        cancel_dlg._history_size_var.set('12')
        cancel_dlg._on_cancel()
        assert cancel_dlg.result is None
    finally:
        if cancel_dlg.winfo_exists():
            cancel_dlg.destroy()


def test_app_options_dialog_rainbow_section_validation_and_browse(
    tk_root, tmp_path, monkeypatch
):
    from PIL import Image  # pylint: disable=import-outside-toplevel

    bad_2d = tmp_path / 'not_nx1.png'
    Image.new('RGB', (10, 4)).save(bad_2d)
    good_nx1 = tmp_path / 'strip_8x1.png'
    Image.new('RGB', (8, 1)).save(good_nx1)

    dlg = AppOptionsDialog(tk_root, AppSettings(rainbow_mode='cie_1931_2'))
    try:
        assert dlg._selected_rainbow_mode() == 'cie_1931_2'
        assert all(str(w.cget('state')) == 'disabled' for w in dlg._rainbow_custom_widgets)

        # Switching to custom enables entry + Browse and validates custom Nx1 image
        dlg._rainbow_label_var.set('Custom image (N×1)')
        dlg._sync_rainbow_state()
        assert all(str(w.cget('state')) == 'normal' for w in dlg._rainbow_custom_widgets)
        assert dlg.validate() is False
        assert 'empty' in dlg._error_var.get()

        dlg._rainbow_image_var.set(str(bad_2d))
        assert dlg.validate() is False
        assert 'Nx1' in dlg._error_var.get()

        # Browse updates path variable and confirms valid custom image cleanly
        monkeypatch.setattr(
            'tobes_ui.app_options_dialog.filedialog.askopenfilename',
            lambda **_kw: str(good_nx1),
        )
        dlg._on_browse_rainbow_image()
        assert dlg._rainbow_image_var.get() == str(good_nx1)
        dlg._on_apply_save()
        assert dlg.result == AppOptionsResult(
            settings=AppSettings(
                rainbow_mode='custom',
                rainbow_image_path=str(good_nx1),
            ),
            persist=True,
        )
    finally:
        if dlg.winfo_exists():
            dlg.destroy()


def test_plot_gui_app_options_updates_history_size_io_and_persists(monkeypatch, tmp_path):
    store = AppSettingsStore(tmp_path / 'settings.json')
    canvas = make_canvas()

    class _TreeStub:
        def __init__(self):
            self.deleted = []
            self.selected = []

        def add_item(self, *_a, **_kw):
            pass

        def delete_item(self, item):
            self.deleted.append(item.uid)

        def update_item(self, *_a, **_kw):
            pass

        def select_item(self, item):
            self.selected.append(None if item is None else item.uid)

    class _BtnStub:
        def __init__(self):
            self.states = []
            self.disabled = False

        def set_state(self, state):
            self.states.append(state)

    ht = _TreeStub()
    auto_btn = _BtnStub()
    snap_btn = _BtnStub()
    gui = make_headless_plot_gui(
        graph_type=None,
        history_size=5,
        file_template='{name}',
        settings_store=store,
        toolbar=ToolbarWidgets(auto_capture_button=auto_btn, snap_button=snap_btn),
        history=HistoryWidgets(table=ht),
        plot_area=PlotAreaWidgets(plot_canvas=canvas),
    )
    gui.action_set_graph_type(GraphType.LINE)
    for idx in range(4):
        d = gui._state.add_loaded(f's{idx}.json', make_spectrum({500: 10.0 + idx}, name=f's{idx}'))
        gui._apply_state_change(d, 'load')
    oldest_uid = gui._state.history[0].uid
    second_uid = gui._state.history[1].uid
    gui._state.set_locked([oldest_uid, second_uid], mode='unset')

    # 1. Cancel dialog does not mutate state or touch disk
    seen_calls = []

    def _cancel_dialog(parent, current, *, settings_path=None):
        seen_calls.append((parent, current, settings_path))

    monkeypatch.setattr('tobes_ui.new_plot.show_app_options_dialog', _cancel_dialog)
    gui._action_app_options()
    assert seen_calls[0] == (
        gui._root,
        AppSettings(history_size=5, file_template='{name}', export_dpi=300, auto_capture=True),
        store.path,
    )
    assert gui._state.history_size == 5
    assert not store.path.exists()

    # 2. Apply (persist=False) updates in-memory state/IO/toolbar WITHOUT writing disk
    statuses = []
    monkeypatch.setattr(gui, '_update_status', statuses.append)
    applied_only = AppSettings(
        history_size=4,
        file_template='{name}-session',
        export_dpi=250,
        auto_capture=False,
    )
    monkeypatch.setattr(
        'tobes_ui.new_plot.show_app_options_dialog',
        lambda *_a, **_kw: AppOptionsResult(applied_only, persist=False),
    )
    gui._action_app_options()
    assert gui._state.history_size == 4
    assert gui._settings.file_template == '{name}-session'
    assert gui._io.file_template == '{name}-session'
    assert gui._io.dpi == 250
    assert gui._state.auto_capture is False
    assert not store.path.exists()
    assert 'applied (not saved)' in statuses[-1]

    # 3. Confirm Apply & Save (persist=True) updates state/IO and writes settings.json
    updated = AppSettings(
        history_size=2,
        file_template='{name}-{graph_type}',
        export_dpi=450,
        auto_capture=False,
        skip_save_dialog=True,
        export_size_mode='fixed',
        export_width=1440,
        export_height=900,
        open_file_type='csv',
        icon_size='huge',
    )
    assert gui._view.reload_icons_calls == 0
    monkeypatch.setattr(
        'tobes_ui.new_plot.show_app_options_dialog',
        lambda *_a, **_kw: AppOptionsResult(updated, persist=True),
    )
    gui._action_app_options()

    assert gui._state.history_size == 2
    assert len(gui._state.history) == 2
    assert ht.deleted == [oldest_uid, second_uid]
    assert not hasattr(gui, '_file_template')
    assert gui._settings.file_template == '{name}-{graph_type}'
    assert gui._io.file_template == '{name}-{graph_type}'
    assert gui._io.dpi == 450
    assert gui._io.skip_save_dialog is True
    assert gui._io.export_size_mode == 'fixed'
    assert gui._io.export_width == 1440
    assert gui._io.export_height == 900
    assert gui._io.open_file_type == 'csv'
    assert gui._view.reload_icons_calls == 1
    assert gui._state.auto_capture is False
    assert auto_btn.states[-1] is False and snap_btn.disabled is False
    assert store.load() == updated
    assert statuses[-1] == 'Application options saved.'

    # Unchanged icon_size must not trigger redundant icon reload
    gui.apply_app_settings(updated, persist=False)
    assert gui._view.reload_icons_calls == 1

    # Toggling auto-capture updates _current_app_settings() without field drift
    gui.action_auto_capture_into_history(True)
    assert gui._current_app_settings().auto_capture is True
    assert gui._current_app_settings().export_dpi == 450
    assert gui._current_app_settings().skip_save_dialog is True


def test_plot_gui_loads_persisted_settings_and_handles_save_error(monkeypatch, tmp_path):
    store = AppSettingsStore(tmp_path / 'settings.json')
    persisted = AppSettings(
        history_size=12,
        file_template='{name}-{timestamp}',
        export_dpi=150,
        auto_capture=False,
    )
    store.save(persisted)

    class _DummyGraph:
        OPTION_PANELS = ()
        ZOOMABLE = False
        zoomable = False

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

    from tests.gui_helpers import FakePlotView  # pylint: disable=import-outside-toplevel

    monkeypatch.setattr('tobes_ui.new_plot.graph_class_for_type', lambda _t: _DummyGraph)

    root = HeadlessRoot()
    # Without explicit CLI overrides, PlotGUI uses persisted AppSettings
    gui = PlotGUI(
        root,
        spectrometer=None,
        refresh_type=RefreshType.DISABLED,
        graph_type=GraphType.LINE,
        settings_store=store,
        graph_options_store=GraphOptionsStore(),
        view=FakePlotView(root),
    )
    try:
        assert gui._state.history_size == 12
        assert gui._state.auto_capture is False
        assert gui._settings.file_template == '{name}-{timestamp}'
        assert gui._io.file_template == '{name}-{timestamp}'
        assert gui._io.dpi == 150
        assert gui._current_app_settings() == persisted
    finally:
        gui._on_close()

    # Explicit CLI arguments override persisted history_size and file_template
    root_override = HeadlessRoot()
    gui_override = PlotGUI(
        root_override,
        spectrometer=None,
        refresh_type=RefreshType.DISABLED,
        graph_type=GraphType.LINE,
        file_template='cli-{name}',
        history_size=33,
        settings_store=store,
        graph_options_store=GraphOptionsStore(),
        view=FakePlotView(root_override),
    )
    try:
        assert gui_override._state.history_size == 33
        assert gui_override._settings.file_template == 'cli-{name}'
        assert gui_override._io.file_template == 'cli-{name}'
        assert gui_override._io.dpi == 150

        # Failing store.save() still applies in-memory settings cleanly
        statuses = []
        monkeypatch.setattr(gui_override, '_update_status', statuses.append)
        monkeypatch.setattr(
            store, 'save', lambda _s: (_ for _ in ()).throw(OSError('disk full'))
        )
        gui_override.apply_app_settings(AppSettings(history_size=20, export_dpi=200))
        assert gui_override._state.history_size == 20
        assert gui_override._io.dpi == 200
        assert any('Failed to save application options' in msg for msg in statuses)
    finally:
        gui_override._on_close()


def test_plot_gui_log_level_persists_overrides_and_applies_live(monkeypatch, tmp_path):
    from tobes_ui.logger import LOGGER, LogLevel  # pylint: disable=import-outside-toplevel
    from tests.gui_helpers import FakePlotView  # pylint: disable=import-outside-toplevel

    store = AppSettingsStore(tmp_path / 'settings.json')
    store.save(AppSettings(log_level='info'))
    orig_level = LOGGER.level

    try:
        # 1. Startup applies persisted log level immediately
        root = HeadlessRoot()
        gui = PlotGUI(
            root,
            spectrometer=None,
            refresh_type=RefreshType.DISABLED,
            graph_type=GraphType.LINE,
            settings_store=store,
            graph_options_store=GraphOptionsStore(),
            view=FakePlotView(root),
            initial_graph=None,
        )
        try:
            assert LOGGER.level == LogLevel.INFO.value

            # 2. Apply (persist=False) updates LOGGER live without altering disk
            monkeypatch.setattr(
                'tobes_ui.new_plot.show_app_options_dialog',
                lambda *_a, **_kw: AppOptionsResult(
                    AppSettings(log_level='debug'), persist=False
                ),
            )
            gui._action_app_options()
            assert LOGGER.level == LogLevel.DEBUG.value
            assert store.load().log_level == 'info'

            # 3. Apply & Save (persist=True) updates LOGGER live and persists
            monkeypatch.setattr(
                'tobes_ui.new_plot.show_app_options_dialog',
                lambda *_a, **_kw: AppOptionsResult(
                    AppSettings(log_level='error'), persist=True
                ),
            )
            gui._action_app_options()
            assert LOGGER.level == LogLevel.ERROR.value
            assert store.load().log_level == 'error'
        finally:
            gui._on_close()

        # 3. CLI log_level override takes precedence over persisted value without altering disk
        root_cli = HeadlessRoot()
        gui_cli = PlotGUI(
            root_cli,
            spectrometer=None,
            refresh_type=RefreshType.DISABLED,
            graph_type=GraphType.LINE,
            log_level=LogLevel.DEBUG,
            settings_store=store,
            graph_options_store=GraphOptionsStore(),
            view=FakePlotView(root_cli),
            initial_graph=None,
        )
        try:
            assert LOGGER.level == LogLevel.DEBUG.value
            assert gui_cli._settings.log_level == 'debug'
            assert store.load().log_level == 'error'
        finally:
            gui_cli._on_close()
    finally:
        LOGGER.setLevel(orig_level)


def test_plot_gui_initial_graph_type_setting_and_cli_override(tmp_path):
    from tests.gui_helpers import FakePlotView  # pylint: disable=import-outside-toplevel

    store = AppSettingsStore(tmp_path / 'settings.json')
    store.save(AppSettings(initial_graph_type='cie1931'))

    # 1. Default startup (graph_type=None) uses persisted initial_graph_type
    active_calls = []

    class _TrackingView(FakePlotView):
        def set_active_graph_type(self, graph_type: GraphType) -> None:
            active_calls.append(graph_type)
            super().set_active_graph_type(graph_type)

    root = HeadlessRoot()
    view = _TrackingView(root, plot_area=PlotAreaWidgets(plot_canvas=make_canvas()))
    gui = PlotGUI(
        root,
        spectrometer=None,
        refresh_type=RefreshType.DISABLED,
        settings_store=store,
        graph_options_store=GraphOptionsStore(),
        view=view,
    )
    try:
        assert gui._graph_type is GraphType.CIE1931
        assert active_calls[-1] is GraphType.CIE1931

        # 2. Updating initial_graph_type persists without switching active graph mid-session
        gui.apply_app_settings(AppSettings(initial_graph_type='tm30'), persist=True)
        assert gui._graph_type is GraphType.CIE1931
        assert store.load().initial_graph_type == 'tm30'
    finally:
        gui._on_close()

    # 3. Explicit CLI graph_type overrides persisted value without clobbering saved setting
    store.save(AppSettings(initial_graph_type='cie1931'))
    cli_active_calls = []

    class _TrackingCliView(FakePlotView):
        def set_active_graph_type(self, graph_type: GraphType) -> None:
            cli_active_calls.append(graph_type)
            super().set_active_graph_type(graph_type)

    root_cli = HeadlessRoot()
    view_cli = _TrackingCliView(root_cli, plot_area=PlotAreaWidgets(plot_canvas=make_canvas()))
    gui_cli = PlotGUI(
        root_cli,
        spectrometer=None,
        refresh_type=RefreshType.DISABLED,
        graph_type=GraphType.TM30,
        settings_store=store,
        graph_options_store=GraphOptionsStore(),
        view=view_cli,
    )
    try:
        assert gui_cli._graph_type is GraphType.TM30
        assert cli_active_calls[-1] is GraphType.TM30
        assert gui_cli._settings.initial_graph_type == 'cie1931'
        assert store.load().initial_graph_type == 'cie1931'
    finally:
        gui_cli._on_close()


def test_app_options_dialog_line_graph_section_picker_and_validation(tk_root, monkeypatch):
    # pylint: disable=no-member
    initial = AppSettings(
        line_color='#d95f02',
        line_style='-.',
        line_alpha=0.80,
        line_shadow_color='#1b9e77',
        line_shadow_style=':',
        line_shadow_alpha=0.60,
    )
    dlg = AppOptionsDialog(tk_root, initial)
    try:
        assert dlg._line_color_var.get() == '#d95f02'
        assert dlg._line_style_label_var.get() == 'Dash-dot'
        assert dlg._line_alpha_var.get() == '0.80'
        assert dlg._line_shadow_color_var.get() == '#1b9e77'
        assert dlg._line_shadow_style_label_var.get() == 'Dotted'
        assert dlg._line_shadow_alpha_var.get() == '0.60'

        # Color picker updates var when confirmed and is a no-op when cancelled
        monkeypatch.setattr(
            'tobes_ui.app_options_dialog.colorchooser.askcolor',
            lambda **_kw: ((18, 52, 86), '#123456'),
        )
        dlg._pick_color(dlg._line_color_var, 'Select line color')
        assert dlg._line_color_var.get() == '#123456'
        monkeypatch.setattr(
            'tobes_ui.app_options_dialog.colorchooser.askcolor',
            lambda **_kw: (None, None),
        )
        dlg._pick_color(dlg._line_color_var, 'Select line color')
        assert dlg._line_color_var.get() == '#123456'

        # Invalid color or alpha blocks Apply
        for attr, bad_val in (
            ('_line_color_var', 'not-a-color'),
            ('_line_shadow_color_var', '#12345678'),
            ('_line_alpha_var', 'abc'),
            ('_line_alpha_var', '0.01'),
            ('_line_shadow_alpha_var', '1.5'),
        ):
            dlg._on_reset_defaults()
            getattr(dlg, attr).set(bad_val)
            assert dlg.validate() is False
            assert dlg._error_var.get() != ''
            dlg._on_apply()
            assert dlg.result is None

        # Reset defaults restores default line graph settings
        dlg._on_reset_defaults()
        assert dlg.build_settings() == AppSettings()

        # Apply & Save returns normalized colors, styles, and alphas
        dlg._line_color_var.set('Crimson')
        dlg._line_style_label_var.set('Dashed')
        dlg._line_alpha_var.set('0.75')
        dlg._line_shadow_color_var.set('#224466')
        dlg._line_shadow_style_label_var.set('Solid')
        dlg._line_shadow_alpha_var.set('0.35')
        dlg._on_apply_save()
        assert dlg.result == AppOptionsResult(
            settings=AppSettings(
                line_color='#dc143c',
                line_style='--',
                line_alpha=0.75,
                line_shadow_color='#224466',
                line_shadow_style='-',
                line_shadow_alpha=0.35,
            ),
            persist=True,
        )
    finally:
        if dlg.winfo_exists():
            dlg.destroy()


def test_plot_gui_apply_app_settings_updates_active_graph_line(tmp_path):
    from tobes_ui.graphs import GraphLine  # pylint: disable=import-outside-toplevel

    store = AppSettingsStore(tmp_path / 'settings.json')
    canvas = make_canvas()
    graph = GraphLine(canvas)
    gui = make_headless_plot_gui(
        graph=graph,
        graph_type=GraphType.LINE,
        refresh_type=RefreshType.DISABLED,
        settings_store=store,
        plot_area=PlotAreaWidgets(plot_canvas=canvas),
    )
    try:
        spec = make_spectrum({400: 10.0, 550: 100.0, 700: 40.0}, name='primary')
        gui._graph.update(spec)
        canvas.draw_idle_calls = 0

        updated = AppSettings(
            line_color='#00aa55',
            line_style=':',
            line_alpha=0.65,
            line_shadow_color='#aa0055',
            line_shadow_style='-.',
            line_shadow_alpha=0.5,
        )
        gui.apply_app_settings(updated, persist=False)
        assert gui._graph._line.get_color() == '#00aa55'
        assert gui._graph._line.get_linestyle() == ':'
        assert gui._graph._line.get_alpha() == pytest.approx(0.65)
        assert canvas.draw_idle_calls == 1
    finally:
        graph.destroy()


def test_app_options_dialog_notebook_tabs_and_auto_switch_on_error(tk_root):
    # pylint: disable=no-member
    dlg = AppOptionsDialog(tk_root, AppSettings())
    try:
        nb = dlg._notebook
        assert nb is not None
        tabs = nb.tabs()
        assert [nb.tab(t, 'text') for t in tabs] == [
            'General',
            'Files & Export',
            'Appearance',
        ]

        # Invalid General field while on Appearance tab switches back to General
        nb.select(dlg._appearance_tab)
        dlg._history_size_var.set('0')
        assert dlg.validate() is False
        assert nb.select() == str(dlg._general_tab)
        assert dlg._error_var.get() != ''

        # Invalid Files field while on General tab switches to Files & Export
        dlg._on_reset_defaults()
        nb.select(dlg._general_tab)
        dlg._export_dpi_var.set('10')
        assert dlg.validate() is False
        assert nb.select() == str(dlg._files_tab)
        assert dlg._error_var.get() != ''

        # Invalid Appearance field while on General tab switches to Appearance
        dlg._on_reset_defaults()
        nb.select(dlg._general_tab)
        dlg._ref_line_color_var.set('not-a-color')
        assert dlg.validate() is False
        assert nb.select() == str(dlg._appearance_tab)
        assert dlg._error_var.get() != ''

        dlg._on_reset_defaults()
        nb.select(dlg._general_tab)
        dlg._grid_alpha_var.set('1.5')
        assert dlg.validate() is False
        assert nb.select() == str(dlg._appearance_tab)
        assert dlg._error_var.get() != ''

        dlg._on_reset_defaults()
        nb.select(dlg._general_tab)
        dlg._grid_color_var.set('not-a-color')
        assert dlg.validate() is False
        assert nb.select() == str(dlg._appearance_tab)
        assert dlg._error_var.get() != ''
    finally:
        if dlg.winfo_exists():
            dlg.destroy()


def test_app_options_dialog_unified_appearance_controls_and_palette_swatches(tk_root):
    # pylint: disable=no-member
    from tobes_ui.artist_pool import overlay_palette_colors  # pylint: disable=import-outside-toplevel

    initial = AppSettings(
        line_width=1.75,
        ref_line_color='#222222',
        ref_line_style='--',
        ref_line_alpha=0.90,
        ref_line_width=2.0,
        line_shadow_width=1.25,
        blackbody_color='#aa3300',
        blackbody_style=':',
        blackbody_alpha=0.55,
        blackbody_width=1.5,
        overlay_palette='okabe_ito',
        overlay_inactive_style='-.',
        overlay_inactive_alpha=0.40,
        overlay_inactive_width=0.75,
        guide_color='#444444',
        guide_style='--',
        guide_alpha=0.70,
        guide_width=1.25,
        grid_color='#556677',
        grid_style='--',
        grid_alpha=0.20,
        grid_width=0.5,
    )
    dlg = AppOptionsDialog(tk_root, initial)
    try:
        assert dlg._line_width_var.get() == '1.75'
        assert dlg._ref_line_color_var.get() == '#222222'
        assert dlg._ref_line_style_label_var.get() == 'Dashed'
        assert dlg._ref_line_alpha_var.get() == '0.90'
        assert dlg._ref_line_width_var.get() == '2.00'
        assert dlg._line_shadow_width_var.get() == '1.25'
        assert dlg._blackbody_color_var.get() == '#aa3300'
        assert dlg._blackbody_style_label_var.get() == 'Dotted'
        assert dlg._blackbody_alpha_var.get() == '0.55'
        assert dlg._blackbody_width_var.get() == '1.50'
        assert dlg._selected_overlay_palette() == 'okabe_ito'
        assert dlg._overlay_inactive_style_label_var.get() == 'Dash-dot'
        assert dlg._overlay_inactive_alpha_var.get() == '0.40'
        assert dlg._overlay_inactive_width_var.get() == '0.75'
        assert dlg._guide_color_var.get() == '#444444'
        assert dlg._guide_style_label_var.get() == 'Dashed'
        assert dlg._guide_alpha_var.get() == '0.70'
        assert dlg._guide_width_var.get() == '1.25'
        assert dlg._grid_color_var.get() == '#556677'
        assert dlg._grid_style_label_var.get() == 'Dashed'
        assert dlg._grid_alpha_var.get() == '0.20'
        assert dlg._grid_width_var.get() == '0.50'

        okabe = overlay_palette_colors('okabe_ito')
        assert [str(s.cget('background')).lower() for s in dlg._palette_swatches] == [
            c.lower() for c in okabe[:8]
        ]

        # Switching palette updates swatch strip live
        dlg._overlay_palette_label_var.set('High contrast (Dark2)')
        dark2 = overlay_palette_colors('dark2')
        assert [str(s.cget('background')).lower() for s in dlg._palette_swatches] == [
            c.lower() for c in dark2[:8]
        ]

        # Invalid width / color / grid alpha rejected
        for attr, bad_val in (
            ('_line_width_var', '0.1'),
            ('_ref_line_width_var', '9.0'),
            ('_blackbody_color_var', 'bogus'),
            ('_guide_color_var', '#12345'),
            ('_guide_width_var', '0.1'),
            ('_grid_color_var', '#12345'),
            ('_grid_width_var', '9.0'),
            ('_overlay_inactive_width_var', 'wide'),
            ('_grid_alpha_var', '-0.1'),
        ):
            dlg._on_reset_defaults()
            getattr(dlg, attr).set(bad_val)
            assert dlg.validate() is False
            assert dlg._error_var.get() != ''

        # Reset defaults restores defaults and tab10 swatches
        dlg._on_reset_defaults()
        assert dlg.build_settings() == AppSettings()
        assert dlg._guide_width_var.get() == '1.00'
        assert dlg._grid_width_var.get() == '0.80'
        tab10 = overlay_palette_colors('tab10')
        assert [str(s.cget('background')).lower() for s in dlg._palette_swatches] == [
            c.lower() for c in tab10[:8]
        ]

        # Apply & Save persists all new appearance fields
        dlg._line_width_var.set('2.25')
        dlg._ref_line_color_var.set('#0055aa')
        dlg._ref_line_style_label_var.set('Dotted')
        dlg._ref_line_alpha_var.set('0.85')
        dlg._ref_line_width_var.set('1.75')
        dlg._line_shadow_width_var.set('0.75')
        dlg._blackbody_color_var.set('#992200')
        dlg._blackbody_style_label_var.set('Solid')
        dlg._blackbody_alpha_var.set('0.60')
        dlg._blackbody_width_var.set('1.50')
        dlg._overlay_palette_label_var.set('Colorblind-safe (Okabe-Ito)')
        dlg._overlay_inactive_style_label_var.set('Dashed')
        dlg._overlay_inactive_alpha_var.set('0.35')
        dlg._overlay_inactive_width_var.set('0.75')
        dlg._guide_color_var.set('#333333')
        dlg._guide_style_label_var.set('Dash-dot')
        dlg._guide_alpha_var.set('0.80')
        dlg._guide_width_var.set('1.50')
        dlg._grid_color_var.set('#223344')
        dlg._grid_style_label_var.set('Dotted')
        dlg._grid_alpha_var.set('0.00')
        dlg._grid_width_var.set('0.50')
        dlg._on_apply_save()
        assert dlg.result == AppOptionsResult(
            settings=AppSettings(
                line_width=2.25,
                ref_line_color='#0055aa',
                ref_line_style=':',
                ref_line_alpha=0.85,
                ref_line_width=1.75,
                line_shadow_width=0.75,
                blackbody_color='#992200',
                blackbody_style='-',
                blackbody_alpha=0.60,
                blackbody_width=1.50,
                overlay_palette='okabe_ito',
                overlay_inactive_style='--',
                overlay_inactive_alpha=0.35,
                overlay_inactive_width=0.75,
                guide_color='#333333',
                guide_style='-.',
                guide_alpha=0.80,
                guide_width=1.50,
                grid_color='#223344',
                grid_style=':',
                grid_alpha=0.0,
                grid_width=0.50,
            ),
            persist=True,
        )
    finally:
        if dlg.winfo_exists():
            dlg.destroy()


def test_plot_gui_apply_app_settings_updates_active_graph_overlay(tmp_path):
    from tobes_ui.artist_pool import overlay_palette_colors  # pylint: disable=import-outside-toplevel
    from tobes_ui.graph_overlay import GraphOverlay  # pylint: disable=import-outside-toplevel
    from tobes_ui.captured_spectrum import CapturedSpectrum  # pylint: disable=import-outside-toplevel

    store = AppSettingsStore(tmp_path / 'settings.json')
    canvas = make_canvas()
    graph = GraphOverlay(canvas)
    gui = make_headless_plot_gui(
        graph=graph,
        graph_type=GraphType.OVERLAY,
        refresh_type=RefreshType.DISABLED,
        settings_store=store,
        plot_area=PlotAreaWidgets(plot_canvas=canvas),
    )
    try:
        c1 = CapturedSpectrum(
            spectrum=make_spectrum({400: 10.0, 550: 100.0, 700: 40.0}, name='c1'),
            visible=True,
        )
        c2 = CapturedSpectrum(
            spectrum=make_spectrum({400: 20.0, 550: 200.0, 700: 60.0}, name='c2'),
            visible=True,
        )
        c3 = CapturedSpectrum(
            spectrum=make_spectrum({400: 30.0, 550: 150.0, 700: 50.0}, name='c3'),
            visible=True,
        )
        gui._graph.update(c1.spectrum, [c2, c3], current_item=c1, reference=c3)
        canvas.draw_idle_calls = 0

        updated = AppSettings(
            line_width=2.0,
            ref_line_color='#008800',
            ref_line_style='--',
            ref_line_width=1.5,
            blackbody_color='#880000',
            overlay_palette='okabe_ito',
            overlay_inactive_style=':',
            overlay_inactive_alpha=0.35,
            guide_color='#222222',
            guide_style='--',
            guide_alpha=0.75,
            guide_width=1.75,
            grid_color='#223344',
            grid_style=':',
            grid_alpha=0.45,
            grid_width=0.5,
        )
        gui.apply_app_settings(updated, persist=False)
        okabe = overlay_palette_colors('okabe_ito')
        assert gui._graph._line_pool.get(c1.uid).artist.get_color() == okabe[0]
        assert gui._graph._line_pool.get(c1.uid).artist.get_linewidth() == pytest.approx(2.0)
        assert gui._graph._line_pool.get(c2.uid).artist.get_linestyle() == ':'
        assert gui._graph._line_pool.get(c2.uid).artist.get_alpha() == pytest.approx(0.35)
        assert gui._graph._line_pool.get(c3.uid).artist.get_color() == '#008800'
        assert gui._graph._line_pool.get(c3.uid).artist.get_linestyle() == '--'
        assert gui._graph._ratio_guide.get_color() == '#222222'
        assert gui._graph._ratio_guide.get_linestyle() == '--'
        assert gui._graph._ratio_guide.get_linewidth() == pytest.approx(1.75)
        assert gui._graph._match_guide.get_linewidth() == pytest.approx(1.75)
        assert gui._graph._blackbody_style[0] == '#880000'
        assert gui._graph._grid_style == ('#223344', ':', 0.45, 0.5)
        for gridline in (*canvas.axis.get_xgridlines()[:1], *canvas.axis.get_ygridlines()[:1]):
            assert gridline.get_visible() is True
            assert gridline.get_color() == '#223344'
            assert gridline.get_linestyle() == ':'
            assert gridline.get_linewidth() == pytest.approx(0.5)
            assert gridline.get_alpha() == pytest.approx(0.45)
        assert canvas.draw_idle_calls == 1

        hidden_grid = AppSettings.from_dict({**updated.to_dict(), 'grid_alpha': 0.0})
        gui.apply_app_settings(hidden_grid, persist=False)
        assert gui._graph._grid_style == ('#223344', ':', 0.0, 0.5)
        for gridline in (*canvas.axis.get_xgridlines()[:1], *canvas.axis.get_ygridlines()[:1]):
            assert gridline.get_visible() is False
        assert canvas.draw_idle_calls == 2
    finally:
        graph.destroy()
