"""Unit tests for AppSettings, AppSettingsStore, PlotState.history_size, and SpectrumIO.dpi."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tobes_ui.app_settings import (
    AppSettings,
    AppSettingsStore,
    DEFAULT_AUTO_CAPTURE,
    DEFAULT_CONFIRM_UNSAVED,
    DEFAULT_EXPORT_DPI,
    DEFAULT_EXPORT_HEIGHT,
    DEFAULT_EXPORT_SIZE_MODE,
    DEFAULT_EXPORT_WIDTH,
    DEFAULT_FILE_TEMPLATE,
    DEFAULT_HISTORY_SIZE,
    DEFAULT_ICON_SIZE,
    DEFAULT_INITIAL_GRAPH_TYPE,
    DEFAULT_LINE_ALPHA,
    DEFAULT_LINE_COLOR,
    DEFAULT_LINE_SHADOW_ALPHA,
    DEFAULT_LINE_SHADOW_COLOR,
    DEFAULT_LINE_SHADOW_STYLE,
    DEFAULT_LINE_STYLE,
    DEFAULT_LOG_LEVEL,
    DEFAULT_OPEN_FILE_TYPE,
    DEFAULT_REMEMBER_UI_STATE,
    DEFAULT_SAVE_GRAPH_OPTIONS,
    DEFAULT_SKIP_SAVE_DIALOG,
    DEFAULT_WINDOW_GEOMETRY_MODE,
    ICON_SIZES,
    INITIAL_GRAPH_TYPES,
    LINE_STYLES,
    LOG_LEVELS,
    MAX_EXPORT_DIM,
    MAX_EXPORT_DPI,
    MAX_HISTORY_SIZE,
    MAX_LINE_ALPHA,
    MIN_EXPORT_DIM,
    MIN_EXPORT_DPI,
    MIN_HISTORY_SIZE,
    MIN_LINE_ALPHA,
    OPEN_FILE_TYPE_MODES,
    SCHEMA_VERSION,
    WINDOW_GEOMETRY_MODES,
    default_settings_path,
    initial_graph_type_enum,
    log_level_enum,
    normalize_color,
    validate_file_template,
)
from tobes_ui.captured_spectrum import CapturedSpectrum
from tobes_ui.logger import LogLevel
from tobes_ui.plot_state import PlotState
from tobes_ui.spectrum_io import SpectrumIO
from tobes_ui.types import GraphType

from tobes_ui.rainbow_source import DEFAULT_RAINBOW_MODE

from tests.test_graph_options import make_spectrum

# pylint: disable=missing-function-docstring,too-few-public-methods,too-many-statements


def test_app_settings_defaults_validation_and_template_checks():
    defaults = AppSettings()
    assert defaults.history_size == DEFAULT_HISTORY_SIZE
    assert defaults.file_template == DEFAULT_FILE_TEMPLATE
    assert defaults.export_dpi == DEFAULT_EXPORT_DPI
    assert defaults.auto_capture is DEFAULT_AUTO_CAPTURE
    assert defaults.confirm_unsaved is DEFAULT_CONFIRM_UNSAVED
    assert defaults.skip_save_dialog is DEFAULT_SKIP_SAVE_DIALOG
    assert defaults.export_size_mode == DEFAULT_EXPORT_SIZE_MODE
    assert defaults.export_width == DEFAULT_EXPORT_WIDTH
    assert defaults.export_height == DEFAULT_EXPORT_HEIGHT
    assert defaults.rainbow_mode == DEFAULT_RAINBOW_MODE
    assert defaults.rainbow_image_path == ''
    assert defaults.log_level == DEFAULT_LOG_LEVEL
    assert defaults.open_file_type == DEFAULT_OPEN_FILE_TYPE
    assert defaults.save_graph_options is DEFAULT_SAVE_GRAPH_OPTIONS is False
    assert defaults.icon_size == DEFAULT_ICON_SIZE == 'normal'
    assert defaults.window_geometry_mode == DEFAULT_WINDOW_GEOMETRY_MODE == 'off'
    assert defaults.remember_ui_state is DEFAULT_REMEMBER_UI_STATE is False
    assert defaults.initial_graph_type == DEFAULT_INITIAL_GRAPH_TYPE == 'spectrum'
    assert LOG_LEVELS == ('debug', 'info', 'warn', 'error', 'fatal')
    assert [m for m, _l in OPEN_FILE_TYPE_MODES] == [
        'last', 'json', 'csv', 'ohs', 'supported', 'all'
    ]
    assert [m for m, _l in ICON_SIZES] == ['small', 'normal', 'huge']
    assert [m for m, _l in WINDOW_GEOMETRY_MODES] == ['off', 'size', 'size_and_position']
    assert {m for m, _l in INITIAL_GRAPH_TYPES} == {g.name.lower() for g in GraphType}

    custom = AppSettings(
        history_size=120,
        file_template='{name}-{timestamp}',
        export_dpi=150,
        auto_capture=False,
        confirm_unsaved=False,
        skip_save_dialog=True,
        export_size_mode='fixed',
        export_width=1600,
        export_height=900,
        rainbow_mode='cie_1931_2',
        rainbow_image_path='/tmp/custom.png',
        log_level='debug',
        open_file_type='csv',
        save_graph_options=True,
        icon_size='huge',
        window_geometry_mode='size_and_position',
        remember_ui_state=True,
        initial_graph_type='cie1931',
    )
    assert AppSettings.from_dict(custom.to_dict()) == custom
    assert custom.to_dict()['version'] == SCHEMA_VERSION

    for bad_size in (0, -5, MAX_HISTORY_SIZE + 1, True, '10'):
        with pytest.raises(ValueError, match='History size'):
            AppSettings(history_size=bad_size)

    for bad_dpi in (MIN_EXPORT_DPI - 1, MAX_EXPORT_DPI + 1, False, 150.5):
        with pytest.raises(ValueError, match='Export DPI'):
            AppSettings(export_dpi=bad_dpi)

    for bad_tpl in ('', '   ', '{unknown}', '{unclosed', '{0}'):
        with pytest.raises(ValueError, match='template'):
            validate_file_template(bad_tpl)
        with pytest.raises(ValueError, match='template'):
            AppSettings(file_template=bad_tpl)

    with pytest.raises(ValueError, match='Auto capture'):
        AppSettings(auto_capture='yes')  # type: ignore[arg-type]

    with pytest.raises(ValueError, match='Confirm unsaved'):
        AppSettings(confirm_unsaved='no')  # type: ignore[arg-type]

    with pytest.raises(ValueError, match='Skip save dialog'):
        AppSettings(skip_save_dialog='yes')  # type: ignore[arg-type]

    with pytest.raises(ValueError, match='Save graph options'):
        AppSettings(save_graph_options='yes')  # type: ignore[arg-type]

    for bad_icon_size in ('tiny', 'large', 'NORMAL', 24):
        with pytest.raises(ValueError, match='Icon size'):
            AppSettings(icon_size=bad_icon_size)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match='Export size mode'):
        AppSettings(export_size_mode='stretch')

    for bad_dim in (MIN_EXPORT_DIM - 1, MAX_EXPORT_DIM + 1, False, '1920'):
        with pytest.raises(ValueError, match='Export width'):
            AppSettings(export_width=bad_dim)
        with pytest.raises(ValueError, match='Export height'):
            AppSettings(export_height=bad_dim)

    with pytest.raises(ValueError, match='Rainbow mode'):
        AppSettings(rainbow_mode='ultraviolet')
    with pytest.raises(ValueError, match='Rainbow image path'):
        AppSettings(rainbow_image_path=123)  # type: ignore[arg-type]

    for bad_level in ('verbose', 'WARNING', 123):
        with pytest.raises(ValueError, match='Log level'):
            AppSettings(log_level=bad_level)  # type: ignore[arg-type]

    for bad_open_type in ('xml', 'JSON', 123):
        with pytest.raises(ValueError, match='Open file type'):
            AppSettings(open_file_type=bad_open_type)  # type: ignore[arg-type]

    for bad_geom_mode in ('always', 'SIZE', 123):
        with pytest.raises(ValueError, match='Window geometry mode'):
            AppSettings(window_geometry_mode=bad_geom_mode)  # type: ignore[arg-type]

    for bad_ui_state in ('yes', 1, None):
        with pytest.raises(ValueError, match='Remember UI state'):
            AppSettings(remember_ui_state=bad_ui_state)  # type: ignore[arg-type]

    for bad_graph_type in ('bogus', 'SPECTRUM', 123):
        with pytest.raises(ValueError, match='Initial graph type'):
            AppSettings(initial_graph_type=bad_graph_type)  # type: ignore[arg-type]

    assert log_level_enum('debug') is LogLevel.DEBUG
    assert log_level_enum('WARNING') is LogLevel.WARN
    assert log_level_enum('critical') is LogLevel.FATAL
    assert log_level_enum(LogLevel.INFO) is LogLevel.INFO
    assert initial_graph_type_enum('cie1931') is GraphType.CIE1931
    assert initial_graph_type_enum(' TM30 ') is GraphType.TM30
    assert initial_graph_type_enum(GraphType.CRI) is GraphType.CRI


def test_app_settings_from_dict_ignores_unknown_and_falls_back_per_field():
    parsed = AppSettings.from_dict({
        'version': 999,
        'extra_future_key': 'keep-calm',
        'history_size': 0,  # invalid -> fallback
        'file_template': '{name}-{graph_type}',  # valid -> keep
        'export_dpi': 600,  # valid -> keep
        'auto_capture': 'nope',  # invalid -> fallback
        'confirm_unsaved': 'maybe',  # invalid -> fallback
        'skip_save_dialog': 'invalid',  # invalid -> fallback
        'export_size_mode': 'bogus',  # invalid -> fallback
        'export_width': 50,  # invalid -> fallback
        'export_height': 2560,  # valid -> keep
        'rainbow_mode': 'bogus_mode',  # invalid -> fallback
        'rainbow_image_path': 99,  # invalid -> fallback
        'log_level': 'nope',  # invalid -> fallback
        'open_file_type': 'bmp',  # invalid -> fallback
        'save_graph_options': 'yes',  # invalid -> fallback
        'icon_size': 'gigantic',  # invalid -> fallback
        'window_geometry_mode': 'invalid',  # invalid -> fallback
        'remember_ui_state': 'true',  # invalid -> fallback
        'initial_graph_type': 'unknown',  # invalid -> fallback
    })
    assert parsed == AppSettings(
        history_size=DEFAULT_HISTORY_SIZE,
        file_template='{name}-{graph_type}',
        export_dpi=600,
        auto_capture=DEFAULT_AUTO_CAPTURE,
        confirm_unsaved=DEFAULT_CONFIRM_UNSAVED,
        skip_save_dialog=DEFAULT_SKIP_SAVE_DIALOG,
        export_size_mode=DEFAULT_EXPORT_SIZE_MODE,
        export_width=DEFAULT_EXPORT_WIDTH,
        export_height=2560,
        rainbow_mode=DEFAULT_RAINBOW_MODE,
        rainbow_image_path='',
        log_level=DEFAULT_LOG_LEVEL,
        open_file_type=DEFAULT_OPEN_FILE_TYPE,
        save_graph_options=DEFAULT_SAVE_GRAPH_OPTIONS,
        icon_size=DEFAULT_ICON_SIZE,
        window_geometry_mode=DEFAULT_WINDOW_GEOMETRY_MODE,
        remember_ui_state=DEFAULT_REMEMBER_UI_STATE,
        initial_graph_type=DEFAULT_INITIAL_GRAPH_TYPE,
    )

    assert AppSettings.from_dict({'log_level': ' WARNING '}).log_level == 'warn'
    assert AppSettings.from_dict({'log_level': 'CRITICAL'}).log_level == 'fatal'
    assert AppSettings.from_dict({'log_level': 'DeBuG'}).log_level == 'debug'
    assert AppSettings.from_dict({'initial_graph_type': ' CIE1976UCS '}).initial_graph_type == (
        'cie1976ucs'
    )


def test_app_settings_line_graph_options_validation_and_normalization():
    defaults = AppSettings()
    assert defaults.line_color == DEFAULT_LINE_COLOR == '#0000ff'
    assert defaults.line_style == DEFAULT_LINE_STYLE == '-'
    assert defaults.line_alpha == pytest.approx(DEFAULT_LINE_ALPHA)
    assert defaults.line_shadow_color == DEFAULT_LINE_SHADOW_COLOR == '#808080'
    assert defaults.line_shadow_style == DEFAULT_LINE_SHADOW_STYLE == '--'
    assert defaults.line_shadow_alpha == pytest.approx(DEFAULT_LINE_SHADOW_ALPHA)
    assert [s for s, _l in LINE_STYLES] == ['-', '--', '-.', ':']

    custom = AppSettings(
        line_color='#d95f02',
        line_style='-.',
        line_alpha=0.85,
        line_shadow_color='#1b9e77',
        line_shadow_style=':',
        line_shadow_alpha=0.55,
    )
    assert AppSettings.from_dict(custom.to_dict()) == custom

    # from_dict normalizes named/uppercase/short hex colors and falls back per invalid field
    parsed = AppSettings.from_dict({
        'line_color': 'Red',
        'line_style': 'invalid',
        'line_alpha': 1.5,
        'line_shadow_color': '#ABC',
        'line_shadow_style': ':',
        'line_shadow_alpha': 0.75,
    })
    assert parsed.line_color == '#ff0000'
    assert parsed.line_style == DEFAULT_LINE_STYLE
    assert parsed.line_alpha == pytest.approx(DEFAULT_LINE_ALPHA)
    assert parsed.line_shadow_color == '#aabbcc'
    assert parsed.line_shadow_style == ':'
    assert parsed.line_shadow_alpha == pytest.approx(0.75)

    for bad_color in ('', 'not-a-color', '#1234', '#12345678', 123):
        with pytest.raises(ValueError, match='Color'):
            normalize_color(bad_color)
        with pytest.raises(ValueError, match='Line color'):
            AppSettings(line_color=bad_color)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match='Shadow color'):
            AppSettings(line_shadow_color=bad_color)  # type: ignore[arg-type]

    for bad_style in ('solid', '==', 1):
        with pytest.raises(ValueError, match='Line style'):
            AppSettings(line_style=bad_style)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match='Shadow style'):
            AppSettings(line_shadow_style=bad_style)  # type: ignore[arg-type]

    for bad_alpha in (
        MIN_LINE_ALPHA - 0.01,
        MAX_LINE_ALPHA + 0.01,
        float('nan'),
        float('inf'),
        True,
        '0.5',
    ):
        with pytest.raises(ValueError, match='Line alpha'):
            AppSettings(line_alpha=bad_alpha)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match='Shadow alpha'):
            AppSettings(line_shadow_alpha=bad_alpha)  # type: ignore[arg-type]


def test_app_settings_extended_appearance_options():
    from tobes_ui import app_settings as app_cfg  # pylint: disable=import-outside-toplevel
    from tobes_ui.artist_pool import DEFAULT_OVERLAY_PALETTE  # pylint: disable=import-outside-toplevel

    defaults = AppSettings()
    assert defaults.line_width == pytest.approx(app_cfg.DEFAULT_LINE_WIDTH)
    assert defaults.ref_line_color == app_cfg.DEFAULT_REF_LINE_COLOR == '#111111'
    assert defaults.ref_line_style == app_cfg.DEFAULT_REF_LINE_STYLE == '-'
    assert defaults.ref_line_alpha == pytest.approx(app_cfg.DEFAULT_REF_LINE_ALPHA)
    assert defaults.ref_line_width == pytest.approx(app_cfg.DEFAULT_REF_LINE_WIDTH)
    assert defaults.line_shadow_width == pytest.approx(app_cfg.DEFAULT_LINE_SHADOW_WIDTH)
    assert defaults.blackbody_color == app_cfg.DEFAULT_BLACKBODY_COLOR == '#cc4400'
    assert defaults.blackbody_style == app_cfg.DEFAULT_BLACKBODY_STYLE == '--'
    assert defaults.blackbody_alpha == pytest.approx(app_cfg.DEFAULT_BLACKBODY_ALPHA)
    assert defaults.blackbody_width == pytest.approx(app_cfg.DEFAULT_BLACKBODY_WIDTH)
    assert defaults.overlay_palette == DEFAULT_OVERLAY_PALETTE == 'tab10'
    assert defaults.overlay_inactive_style == app_cfg.DEFAULT_OVERLAY_INACTIVE_STYLE == '-'
    assert defaults.overlay_inactive_alpha == pytest.approx(app_cfg.DEFAULT_OVERLAY_INACTIVE_ALPHA)
    assert defaults.overlay_inactive_width == pytest.approx(app_cfg.DEFAULT_OVERLAY_INACTIVE_WIDTH)
    assert defaults.guide_color == app_cfg.DEFAULT_GUIDE_COLOR == '#808080'
    assert defaults.guide_style == app_cfg.DEFAULT_GUIDE_STYLE == ':'
    assert defaults.guide_alpha == pytest.approx(app_cfg.DEFAULT_GUIDE_ALPHA)
    assert defaults.guide_width == pytest.approx(app_cfg.DEFAULT_GUIDE_WIDTH) == pytest.approx(1.0)
    assert defaults.grid_color == app_cfg.DEFAULT_GRID_COLOR == '#b0b0b0'
    assert defaults.grid_style == app_cfg.DEFAULT_GRID_STYLE == '-'
    assert defaults.grid_alpha == pytest.approx(app_cfg.DEFAULT_GRID_ALPHA)
    assert defaults.grid_width == pytest.approx(app_cfg.DEFAULT_GRID_WIDTH) == pytest.approx(0.8)

    custom = AppSettings(
        line_width=2.0,
        ref_line_color='#222222',
        ref_line_style='--',
        ref_line_alpha=0.9,
        ref_line_width=1.75,
        line_shadow_width=0.75,
        blackbody_color='#aa3300',
        blackbody_style=':',
        blackbody_alpha=0.6,
        blackbody_width=1.5,
        overlay_palette='okabe_ito',
        overlay_inactive_style='-.',
        overlay_inactive_alpha=0.35,
        overlay_inactive_width=0.8,
        guide_color='#444444',
        guide_style='--',
        guide_alpha=0.4,
        guide_width=1.5,
        grid_color='#667788',
        grid_style=':',
        grid_alpha=0.0,
        grid_width=0.5,
    )
    assert AppSettings.from_dict(custom.to_dict()) == custom
    assert custom.line_spec.linewidth == pytest.approx(2.0)
    assert custom.ref_line_spec.color == '#222222'
    assert custom.shadow_spec.linewidth == pytest.approx(0.75)
    assert custom.blackbody_spec.linestyle == ':'
    assert custom.overlay_inactive_spec.alpha == pytest.approx(0.35)
    assert custom.guide_spec.linewidth == pytest.approx(1.5)
    assert custom.grid_spec.linewidth == pytest.approx(0.5)

    for bad_w in (app_cfg.MIN_LINE_WIDTH - 0.1, app_cfg.MAX_LINE_WIDTH + 0.1, True, '1.0'):
        with pytest.raises(ValueError, match='Line width'):
            AppSettings(line_width=bad_w)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match='Guide width'):
            AppSettings(guide_width=bad_w)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match='Grid width'):
            AppSettings(grid_width=bad_w)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match='Overlay palette'):
        AppSettings(overlay_palette='rainbow_unicorn')
    with pytest.raises(ValueError, match='Grid color'):
        AppSettings(grid_color='not-a-color')
    with pytest.raises(ValueError, match='Grid style'):
        AppSettings(grid_style='solid')
    with pytest.raises(ValueError, match='Grid alpha'):
        AppSettings(grid_alpha=app_cfg.MAX_GRID_ALPHA + 0.1)

    parsed = AppSettings.from_dict({
        'overlay_palette': 'bogus',
        'grid_color': 'bogus',
        'grid_style': 'bogus',
        'grid_alpha': -0.1,
        'grid_width': 99.0,
        'guide_width': 0.1,
        'ref_line_color': 'Navy',
        'blackbody_width': 99.0,
    })
    assert parsed.overlay_palette == DEFAULT_OVERLAY_PALETTE
    assert parsed.grid_color == app_cfg.DEFAULT_GRID_COLOR
    assert parsed.grid_style == app_cfg.DEFAULT_GRID_STYLE
    assert parsed.grid_alpha == pytest.approx(app_cfg.DEFAULT_GRID_ALPHA)
    assert parsed.grid_width == pytest.approx(app_cfg.DEFAULT_GRID_WIDTH)
    assert parsed.guide_width == pytest.approx(app_cfg.DEFAULT_GUIDE_WIDTH)
    assert parsed.ref_line_color == '#000080'
    assert parsed.blackbody_width == pytest.approx(app_cfg.DEFAULT_BLACKBODY_WIDTH)

    named_grid = AppSettings.from_dict({'grid_color': 'LightGray'})
    assert named_grid.grid_color == '#d3d3d3'

    legacy = AppSettings.from_dict({'grid_alpha': 0.5})
    assert legacy.grid_color == app_cfg.DEFAULT_GRID_COLOR
    assert legacy.grid_style == app_cfg.DEFAULT_GRID_STYLE
    assert legacy.grid_alpha == pytest.approx(0.5)
    assert legacy.grid_width == pytest.approx(app_cfg.DEFAULT_GRID_WIDTH)
    assert legacy.guide_width == pytest.approx(app_cfg.DEFAULT_GUIDE_WIDTH)


def test_app_settings_store_round_trip_corrupt_recovery_and_paths(tmp_path, monkeypatch):
    cfg_path = tmp_path / 'nested' / 'dir' / 'settings.json'
    store = AppSettingsStore(cfg_path)
    assert store.path == cfg_path
    assert store.load() == AppSettings()

    saved = AppSettings(
        history_size=25,
        file_template='{name}-{timestamp_full}{graph_type}',
        export_dpi=600,
        auto_capture=False,
    )
    store.save(saved)
    assert cfg_path.exists()
    assert not list(cfg_path.parent.glob('*.tmp'))
    assert json.loads(cfg_path.read_text(encoding='utf-8'))['version'] == SCHEMA_VERSION
    assert store.load() == saved

    # Corrupt JSON recovers cleanly to defaults
    cfg_path.write_text('{bad json', encoding='utf-8')
    assert store.load() == AppSettings()

    # Non-dict JSON recovers cleanly to defaults
    cfg_path.write_text('[1, 2, 3]', encoding='utf-8')
    assert store.load() == AppSettings()

    # Platform path checks
    from tobes_ui.app_settings import (  # pylint: disable=import-outside-toplevel
        default_graph_options_path,
        default_ui_state_path,
        default_window_state_path,
    )

    monkeypatch.setattr('tobes_ui.app_settings.sys.platform', 'linux')
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path / 'xdg'))
    assert default_settings_path() == tmp_path / 'xdg' / 'tobes-ui' / 'settings.json'
    assert (
        default_graph_options_path()
        == tmp_path / 'xdg' / 'tobes-ui' / 'graph_options.json'
    )
    assert (
        default_window_state_path()
        == tmp_path / 'xdg' / 'tobes-ui' / 'window_state.json'
    )
    assert (
        default_ui_state_path()
        == tmp_path / 'xdg' / 'tobes-ui' / 'ui_state.json'
    )

    monkeypatch.setattr('tobes_ui.app_settings.sys.platform', 'win32')
    monkeypatch.setenv('APPDATA', str(tmp_path / 'appdata'))
    assert default_settings_path() == tmp_path / 'appdata' / 'tobes-ui' / 'settings.json'
    assert (
        default_graph_options_path()
        == tmp_path / 'appdata' / 'tobes-ui' / 'graph_options.json'
    )

    monkeypatch.setattr('tobes_ui.app_settings.sys.platform', 'darwin')
    monkeypatch.setattr(Path, 'home', classmethod(lambda _cls: tmp_path / 'mac_home'))
    assert (
        default_settings_path()
        == tmp_path / 'mac_home' / 'Library' / 'Application Support' / 'tobes-ui' / 'settings.json'
    )
    assert (
        default_graph_options_path()
        == tmp_path
        / 'mac_home'
        / 'Library'
        / 'Application Support'
        / 'tobes-ui'
        / 'graph_options.json'
    )


def test_plot_state_history_size_and_spectrum_io_dpi(tmp_path):
    state = PlotState(history_size=5)
    assert state.history_size == 5
    state.set_history_size(MIN_HISTORY_SIZE + 2)
    assert state.history_size == 3

    io = SpectrumIO(
        file_template=str(tmp_path / '{name}'),
        ask_save_path=lambda **_kw: str(tmp_path / 'out.png'),
    )
    assert io.dpi == 300
    for bad in (0, -10, True, 120.5):
        with pytest.raises(ValueError, match='dpi'):
            io.dpi = bad  # type: ignore[assignment]

    io.dpi = 600
    assert io.dpi == 600

    calls = []
    fake_fig = SimpleNamespace(
        savefig=lambda filename, **kw: calls.append((filename, kw.get('dpi')))
    )
    item = CapturedSpectrum(spectrum=make_spectrum({500: 10.0}, name='s'), visible=True)
    status = io.save_plot(fake_fig, item)
    assert status == f'Saved as {tmp_path / "out.png"}'
    assert calls == [(str(tmp_path / 'out.png'), 600)]


def test_conftest_isolates_config_dir_and_icon_size_first(tmp_path):
    from tobes_ui.app_settings import default_config_dir  # pylint: disable=import-outside-toplevel
    from tobes_ui.ui_elements import get_icon_size, set_icon_size  # pylint: disable=import-outside-toplevel

    assert default_config_dir().is_relative_to(tmp_path)
    assert get_icon_size() == DEFAULT_ICON_SIZE
    set_icon_size('small')
    assert get_icon_size() == 'small'


def test_conftest_isolates_config_dir_and_icon_size_second(tmp_path):
    from tobes_ui.app_settings import default_config_dir  # pylint: disable=import-outside-toplevel
    from tobes_ui.ui_elements import get_icon_size  # pylint: disable=import-outside-toplevel

    assert default_config_dir().is_relative_to(tmp_path)
    assert get_icon_size() == DEFAULT_ICON_SIZE
