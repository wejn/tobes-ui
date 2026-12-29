"""Application-level settings model and JSON persistence store."""

from collections.abc import Mapping
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any

from matplotlib.colors import is_color_like, to_hex

from tobes_ui.artist_pool import (
    DEFAULT_OVERLAY_PALETTE,
    OVERLAY_PALETTE_CHOICES,
    VALID_OVERLAY_PALETTES,
)
from tobes_ui.logger import LogLevel, LOGGER
from tobes_ui.rainbow_source import DEFAULT_RAINBOW_MODE, VALID_RAINBOW_MODES
from tobes_ui.types import GraphType

SCHEMA_VERSION = 1

DEFAULT_HISTORY_SIZE = 50
MIN_HISTORY_SIZE = 1
MAX_HISTORY_SIZE = 10000

DEFAULT_FILE_TEMPLATE = 'spectrum-{timestamp_full}{graph_type}'

DEFAULT_EXPORT_DPI = 300
MIN_EXPORT_DPI = 50
MAX_EXPORT_DPI = 1200

EXPORT_SIZE_MODES = ('current', 'fixed')
DEFAULT_EXPORT_SIZE_MODE = 'current'
DEFAULT_EXPORT_WIDTH = 1920
DEFAULT_EXPORT_HEIGHT = 1080
MIN_EXPORT_DIM = 200
MAX_EXPORT_DIM = 8192

LOG_LEVELS = tuple(level.name.lower() for level in LogLevel)
DEFAULT_LOG_LEVEL = LogLevel.WARN.name.lower()

OPEN_FILE_TYPE_MODES: tuple[tuple[str, str], ...] = (
    ('last', 'Remember last used'),
    ('json', 'JSON files (*.json)'),
    ('csv', 'CSV / Text files (*.csv, *.tsv, *.txt)'),
    ('ohs', 'OHS files (*.ohs)'),
    ('supported', 'Supported files (*.json, *.csv, *.tsv, *.txt, *.ohs)'),
    ('all', 'All files (*.*)'),
)
DEFAULT_OPEN_FILE_TYPE = 'last'
VALID_OPEN_FILE_TYPES = frozenset(mode for mode, _label in OPEN_FILE_TYPE_MODES)

ICON_SIZES: tuple[tuple[str, str], ...] = (
    ('small', 'Small'),
    ('normal', 'Normal'),
    ('huge', 'Huge'),
)
DEFAULT_ICON_SIZE = 'normal'
VALID_ICON_SIZES = frozenset(size for size, _label in ICON_SIZES)

WINDOW_GEOMETRY_MODES: tuple[tuple[str, str], ...] = (
    ('off', 'Default'),
    ('size', 'Remember size'),
    ('size_and_position', 'Remember size & position'),
)
DEFAULT_WINDOW_GEOMETRY_MODE = 'off'
VALID_WINDOW_GEOMETRY_MODES = frozenset(
    mode for mode, _label in WINDOW_GEOMETRY_MODES
)

INITIAL_GRAPH_TYPES: tuple[tuple[str, str], ...] = (
    (GraphType.LINE.name.lower(), 'Line graph'),
    (GraphType.SPECTRUM.name.lower(), 'Spectrum'),
    (GraphType.CIE1931.name.lower(), 'CIE1931'),
    (GraphType.CIE1960UCS.name.lower(), 'CIE1960UCS'),
    (GraphType.CIE1976UCS.name.lower(), 'CIE1976UCS'),
    (GraphType.TM30.name.lower(), 'TM30'),
    (GraphType.CES.name.lower(), 'CES'),
    (GraphType.CRI.name.lower(), 'CRI'),
    (GraphType.OVERLAY.name.lower(), 'Overlay'),
)
DEFAULT_INITIAL_GRAPH_TYPE = GraphType.SPECTRUM.name.lower()
VALID_INITIAL_GRAPH_TYPES = frozenset(
    mode for mode, _label in INITIAL_GRAPH_TYPES
)

DEFAULT_AUTO_CAPTURE = True
DEFAULT_CONFIRM_UNSAVED = True
DEFAULT_SKIP_SAVE_DIALOG = False
DEFAULT_SAVE_GRAPH_OPTIONS = False
DEFAULT_REMEMBER_UI_STATE = False

LINE_STYLES: tuple[tuple[str, str], ...] = (
    ('-', 'Solid'),
    ('--', 'Dashed'),
    ('-.', 'Dash-dot'),
    (':', 'Dotted'),
)
VALID_LINE_STYLES = frozenset(style for style, _label in LINE_STYLES)
DEFAULT_LINE_COLOR = '#0000ff'
DEFAULT_LINE_STYLE = '-'
DEFAULT_LINE_ALPHA = 1.0
DEFAULT_LINE_WIDTH = 1.0
DEFAULT_REF_LINE_COLOR = '#111111'
DEFAULT_REF_LINE_STYLE = '-'
DEFAULT_REF_LINE_ALPHA = 1.0
DEFAULT_REF_LINE_WIDTH = 1.0
DEFAULT_LINE_SHADOW_COLOR = '#808080'
DEFAULT_LINE_SHADOW_STYLE = '--'
DEFAULT_LINE_SHADOW_ALPHA = 0.4
DEFAULT_LINE_SHADOW_WIDTH = 1.0
DEFAULT_BLACKBODY_COLOR = '#cc4400'
DEFAULT_BLACKBODY_STYLE = '--'
DEFAULT_BLACKBODY_ALPHA = 0.45
DEFAULT_BLACKBODY_WIDTH = 1.25
DEFAULT_OVERLAY_INACTIVE_STYLE = '-'
DEFAULT_OVERLAY_INACTIVE_ALPHA = 0.5
DEFAULT_OVERLAY_INACTIVE_WIDTH = 1.0
DEFAULT_GUIDE_COLOR = '#808080'
DEFAULT_GUIDE_STYLE = ':'
DEFAULT_GUIDE_ALPHA = 0.6
DEFAULT_GUIDE_WIDTH = 1.0
DEFAULT_GRID_COLOR = '#b0b0b0'
DEFAULT_GRID_STYLE = '-'
DEFAULT_GRID_ALPHA = 0.3
DEFAULT_GRID_WIDTH = 0.8
MIN_LINE_ALPHA = 0.05
MAX_LINE_ALPHA = 1.0
MIN_LINE_WIDTH = 0.5
MAX_LINE_WIDTH = 4.0
MIN_GRID_ALPHA = 0.0
MAX_GRID_ALPHA = 1.0
_HEX_COLOR_RE = re.compile(r'^#[0-9a-fA-F]{6}$')

TEMPLATE_PLACEHOLDERS = (
    'name',
    'graph_type',
    'timestamp',
    'timestamp_full',
    'timestamp_human',
)

_SAMPLE_TEMPLATE_VALUES = {
    'name': 'spectrum',
    'graph_type': '-line',
    'timestamp': '0',
    'timestamp_full': '0.0',
    'timestamp_human': '2026-01-01_00-00-00',
}


def validate_file_template(template: str) -> str:
    """Validate an export filename template and return it unchanged."""
    if not isinstance(template, str) or not template.strip():
        raise ValueError('File template must not be empty')
    try:
        template.format(**_SAMPLE_TEMPLATE_VALUES)
    except (KeyError, ValueError, IndexError) as exc:
        raise ValueError(f'Invalid file template: {exc}') from exc
    return template


def _validate_int_range(name: str, value: Any, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f'{name} must be an integer between {lo} and {hi}, got {value!r}')
    if value < lo or value > hi:
        raise ValueError(f'{name} must be between {lo} and {hi}, got {value}')
    return value


def _coerce_field(raw: Mapping[str, Any], key: str, validator, default):
    if key not in raw:
        return default
    try:
        return validator(raw[key])
    except ValueError as exc:
        LOGGER.warning("Ignoring invalid setting %s=%r: %s", key, raw[key], exc)
        return default


def _validate_bool(name: str, value: Any) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f'{name} must be a boolean, got {value!r}')
    return value


def _validate_export_size_mode(value: Any) -> str:
    if not isinstance(value, str) or value not in EXPORT_SIZE_MODES:
        raise ValueError(
            f'Export size mode must be one of {EXPORT_SIZE_MODES}, got {value!r}'
        )
    return value


def _validate_rainbow_mode(value: Any) -> str:
    if not isinstance(value, str) or value not in VALID_RAINBOW_MODES:
        raise ValueError(
            f'Rainbow mode must be one of {tuple(sorted(VALID_RAINBOW_MODES))}, got {value!r}'
        )
    return value


def _validate_str(name: str, value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError(f'{name} must be a string, got {value!r}')
    return value


def _validate_log_level(value: Any) -> str:
    if not isinstance(value, str) or value not in LOG_LEVELS:
        raise ValueError(f'Log level must be one of {LOG_LEVELS}, got {value!r}')
    return value


def _coerce_log_level(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError(f'Log level must be a string, got {value!r}')
    normalized = value.strip().lower()
    aliases = {'warning': 'warn', 'critical': 'fatal'}
    normalized = aliases.get(normalized, normalized)
    return _validate_log_level(normalized)


def _validate_open_file_type(value: Any) -> str:
    if not isinstance(value, str) or value not in VALID_OPEN_FILE_TYPES:
        raise ValueError(
            f'Open file type must be one of {tuple(sorted(VALID_OPEN_FILE_TYPES))}, got {value!r}'
        )
    return value


def _validate_icon_size(value: Any) -> str:
    if not isinstance(value, str) or value not in VALID_ICON_SIZES:
        raise ValueError(
            f'Icon size must be one of {tuple(mode for mode, _label in ICON_SIZES)}, got {value!r}'
        )
    return value


def _validate_window_geometry_mode(value: Any) -> str:
    if not isinstance(value, str) or value not in VALID_WINDOW_GEOMETRY_MODES:
        valid = tuple(mode for mode, _label in WINDOW_GEOMETRY_MODES)
        raise ValueError(f'Window geometry mode must be one of {valid}, got {value!r}')
    return value


def log_level_enum(level: str | LogLevel) -> LogLevel:
    """Resolve ``level`` (string name or :class:`LogLevel`) to a :class:`LogLevel` enum."""
    if isinstance(level, LogLevel):
        return level
    return LogLevel[_coerce_log_level(level).upper()]


def _validate_initial_graph_type(value: Any) -> str:
    if not isinstance(value, str) or value not in VALID_INITIAL_GRAPH_TYPES:
        valid = tuple(mode for mode, _label in INITIAL_GRAPH_TYPES)
        raise ValueError(f'Initial graph type must be one of {valid}, got {value!r}')
    return value


def _coerce_initial_graph_type(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError(f'Initial graph type must be a string, got {value!r}')
    return _validate_initial_graph_type(value.strip().lower())


def initial_graph_type_enum(graph_type: str | GraphType) -> GraphType:
    """Resolve ``graph_type`` (string name or :class:`GraphType`) to a :class:`GraphType` enum."""
    if isinstance(graph_type, GraphType):
        return graph_type
    return GraphType[_coerce_initial_graph_type(graph_type).upper()]


def normalize_color(value: Any, name: str = 'Color') -> str:
    """Validate and normalize a color string (hex or Matplotlib name) to lowercase ``#rrggbb``."""
    if not isinstance(value, str):
        raise ValueError(f'{name} must be a color string, got {value!r}')
    stripped = value.strip()
    if not stripped:
        raise ValueError(f'{name} must not be empty')
    if stripped.startswith('#') and len(stripped) in (5, 9):
        raise ValueError(f'{name} must not include an alpha channel, got {value!r}')
    if not is_color_like(stripped):
        raise ValueError(f'{name} must be a valid color, got {value!r}')
    return to_hex(stripped, keep_alpha=False).lower()


def _validate_hex_color(name: str, value: Any) -> str:
    if not isinstance(value, str) or not _HEX_COLOR_RE.match(value):
        raise ValueError(f'{name} must be a #rrggbb hex color, got {value!r}')
    return value


def _validate_line_style(name: str, value: Any) -> str:
    if not isinstance(value, str) or value not in VALID_LINE_STYLES:
        valid = tuple(style for style, _label in LINE_STYLES)
        raise ValueError(f'{name} must be one of {valid}, got {value!r}')
    return value


def _validate_float_range(name: str, value: Any, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f'{name} must be a number between {lo} and {hi}, got {value!r}')
    fval = float(value)
    if not math.isfinite(fval) or fval < lo or fval > hi:
        raise ValueError(f'{name} must be between {lo} and {hi}, got {value}')
    return fval


def _validate_overlay_palette(value: Any) -> str:
    if not isinstance(value, str) or value not in VALID_OVERLAY_PALETTES:
        valid = tuple(key for key, _label in OVERLAY_PALETTE_CHOICES)
        raise ValueError(f'Overlay palette must be one of {valid}, got {value!r}')
    return value


@dataclass(frozen=True)
class LineStyleSpec:
    """Reusable stroke style specification for Matplotlib Line2D artists."""

    color: str
    linestyle: str
    alpha: float
    linewidth: float


def apply_line_style(artist, spec: LineStyleSpec, *, apply_color: bool = True) -> None:
    """Apply ``spec`` attributes to a Matplotlib ``Line2D`` artist."""
    if apply_color:
        artist.set_color(spec.color)
    artist.set_linestyle(spec.linestyle)
    artist.set_alpha(spec.alpha)
    artist.set_linewidth(spec.linewidth)


DEFAULT_LINE_SPEC = LineStyleSpec(
    DEFAULT_LINE_COLOR, DEFAULT_LINE_STYLE, DEFAULT_LINE_ALPHA, DEFAULT_LINE_WIDTH
)
DEFAULT_REF_LINE_SPEC = LineStyleSpec(
    DEFAULT_REF_LINE_COLOR,
    DEFAULT_REF_LINE_STYLE,
    DEFAULT_REF_LINE_ALPHA,
    DEFAULT_REF_LINE_WIDTH,
)
DEFAULT_SHADOW_SPEC = LineStyleSpec(
    DEFAULT_LINE_SHADOW_COLOR,
    DEFAULT_LINE_SHADOW_STYLE,
    DEFAULT_LINE_SHADOW_ALPHA,
    DEFAULT_LINE_SHADOW_WIDTH,
)
DEFAULT_INACTIVE_SPEC = LineStyleSpec(
    DEFAULT_LINE_COLOR,
    DEFAULT_OVERLAY_INACTIVE_STYLE,
    DEFAULT_OVERLAY_INACTIVE_ALPHA,
    DEFAULT_OVERLAY_INACTIVE_WIDTH,
)
DEFAULT_GUIDE_SPEC = LineStyleSpec(
    DEFAULT_GUIDE_COLOR,
    DEFAULT_GUIDE_STYLE,
    DEFAULT_GUIDE_ALPHA,
    DEFAULT_GUIDE_WIDTH,
)
DEFAULT_GRID_SPEC = LineStyleSpec(
    DEFAULT_GRID_COLOR,
    DEFAULT_GRID_STYLE,
    DEFAULT_GRID_ALPHA,
    DEFAULT_GRID_WIDTH,
)


def _coerce_appearance_fields(raw: Mapping[str, Any], defaults: 'AppSettings') -> dict[str, Any]:
    """Parse and validate all line/overlay/guide/grid appearance fields from raw dict."""
    def alpha(label: str, lo: float = MIN_LINE_ALPHA, hi: float = MAX_LINE_ALPHA):
        return lambda v: _validate_float_range(label, v, lo, hi)

    def width(label: str):
        return lambda v: _validate_float_range(label, v, MIN_LINE_WIDTH, MAX_LINE_WIDTH)
    return {
        'line_color': _coerce_field(
            raw, 'line_color', lambda v: normalize_color(v, 'Line color'), defaults.line_color
        ),
        'line_style': _coerce_field(
            raw, 'line_style', lambda v: _validate_line_style('Line style', v),
            defaults.line_style,
        ),
        'line_alpha': _coerce_field(raw, 'line_alpha', alpha('Line alpha'), defaults.line_alpha),
        'line_width': _coerce_field(raw, 'line_width', width('Line width'), defaults.line_width),
        'ref_line_color': _coerce_field(
            raw, 'ref_line_color', lambda v: normalize_color(v, 'Reference color'),
            defaults.ref_line_color,
        ),
        'ref_line_style': _coerce_field(
            raw, 'ref_line_style', lambda v: _validate_line_style('Reference style', v),
            defaults.ref_line_style,
        ),
        'ref_line_alpha': _coerce_field(
            raw, 'ref_line_alpha', alpha('Reference alpha'), defaults.ref_line_alpha
        ),
        'ref_line_width': _coerce_field(
            raw, 'ref_line_width', width('Reference width'), defaults.ref_line_width
        ),
        'line_shadow_color': _coerce_field(
            raw, 'line_shadow_color', lambda v: normalize_color(v, 'Shadow color'),
            defaults.line_shadow_color,
        ),
        'line_shadow_style': _coerce_field(
            raw, 'line_shadow_style', lambda v: _validate_line_style('Shadow style', v),
            defaults.line_shadow_style,
        ),
        'line_shadow_alpha': _coerce_field(
            raw, 'line_shadow_alpha', alpha('Shadow alpha'), defaults.line_shadow_alpha
        ),
        'line_shadow_width': _coerce_field(
            raw, 'line_shadow_width', width('Shadow width'), defaults.line_shadow_width
        ),
        'blackbody_color': _coerce_field(
            raw, 'blackbody_color', lambda v: normalize_color(v, 'Blackbody color'),
            defaults.blackbody_color,
        ),
        'blackbody_style': _coerce_field(
            raw, 'blackbody_style', lambda v: _validate_line_style('Blackbody style', v),
            defaults.blackbody_style,
        ),
        'blackbody_alpha': _coerce_field(
            raw, 'blackbody_alpha', alpha('Blackbody alpha'), defaults.blackbody_alpha
        ),
        'blackbody_width': _coerce_field(
            raw, 'blackbody_width', width('Blackbody width'), defaults.blackbody_width
        ),
        'overlay_palette': _coerce_field(
            raw, 'overlay_palette', _validate_overlay_palette, defaults.overlay_palette
        ),
        'overlay_inactive_style': _coerce_field(
            raw, 'overlay_inactive_style',
            lambda v: _validate_line_style('Inactive style', v),
            defaults.overlay_inactive_style,
        ),
        'overlay_inactive_alpha': _coerce_field(
            raw, 'overlay_inactive_alpha', alpha('Inactive alpha'),
            defaults.overlay_inactive_alpha,
        ),
        'overlay_inactive_width': _coerce_field(
            raw, 'overlay_inactive_width', width('Inactive width'),
            defaults.overlay_inactive_width,
        ),
        'guide_color': _coerce_field(
            raw, 'guide_color', lambda v: normalize_color(v, 'Guide color'),
            defaults.guide_color,
        ),
        'guide_style': _coerce_field(
            raw, 'guide_style', lambda v: _validate_line_style('Guide style', v),
            defaults.guide_style,
        ),
        'guide_alpha': _coerce_field(
            raw, 'guide_alpha', alpha('Guide alpha'), defaults.guide_alpha
        ),
        'guide_width': _coerce_field(
            raw, 'guide_width', width('Guide width'), defaults.guide_width
        ),
        'grid_color': _coerce_field(
            raw, 'grid_color', lambda v: normalize_color(v, 'Grid color'),
            defaults.grid_color,
        ),
        'grid_style': _coerce_field(
            raw, 'grid_style', lambda v: _validate_line_style('Grid style', v),
            defaults.grid_style,
        ),
        'grid_alpha': _coerce_field(
            raw, 'grid_alpha', alpha('Grid alpha', MIN_GRID_ALPHA, MAX_GRID_ALPHA),
            defaults.grid_alpha,
        ),
        'grid_width': _coerce_field(
            raw, 'grid_width', width('Grid width'), defaults.grid_width
        ),
    }


@dataclass(frozen=True)
class AppSettings:  # pylint: disable=too-many-instance-attributes
    """Validated application-level configuration settings."""

    history_size: int = DEFAULT_HISTORY_SIZE
    file_template: str = DEFAULT_FILE_TEMPLATE
    export_dpi: int = DEFAULT_EXPORT_DPI
    auto_capture: bool = DEFAULT_AUTO_CAPTURE
    confirm_unsaved: bool = DEFAULT_CONFIRM_UNSAVED
    skip_save_dialog: bool = DEFAULT_SKIP_SAVE_DIALOG
    export_size_mode: str = DEFAULT_EXPORT_SIZE_MODE
    export_width: int = DEFAULT_EXPORT_WIDTH
    export_height: int = DEFAULT_EXPORT_HEIGHT
    rainbow_mode: str = DEFAULT_RAINBOW_MODE
    rainbow_image_path: str = ''
    log_level: str = DEFAULT_LOG_LEVEL
    open_file_type: str = DEFAULT_OPEN_FILE_TYPE
    save_graph_options: bool = DEFAULT_SAVE_GRAPH_OPTIONS
    icon_size: str = DEFAULT_ICON_SIZE
    window_geometry_mode: str = DEFAULT_WINDOW_GEOMETRY_MODE
    remember_ui_state: bool = DEFAULT_REMEMBER_UI_STATE
    initial_graph_type: str = DEFAULT_INITIAL_GRAPH_TYPE
    line_color: str = DEFAULT_LINE_COLOR
    line_style: str = DEFAULT_LINE_STYLE
    line_alpha: float = DEFAULT_LINE_ALPHA
    line_width: float = DEFAULT_LINE_WIDTH
    ref_line_color: str = DEFAULT_REF_LINE_COLOR
    ref_line_style: str = DEFAULT_REF_LINE_STYLE
    ref_line_alpha: float = DEFAULT_REF_LINE_ALPHA
    ref_line_width: float = DEFAULT_REF_LINE_WIDTH
    line_shadow_color: str = DEFAULT_LINE_SHADOW_COLOR
    line_shadow_style: str = DEFAULT_LINE_SHADOW_STYLE
    line_shadow_alpha: float = DEFAULT_LINE_SHADOW_ALPHA
    line_shadow_width: float = DEFAULT_LINE_SHADOW_WIDTH
    blackbody_color: str = DEFAULT_BLACKBODY_COLOR
    blackbody_style: str = DEFAULT_BLACKBODY_STYLE
    blackbody_alpha: float = DEFAULT_BLACKBODY_ALPHA
    blackbody_width: float = DEFAULT_BLACKBODY_WIDTH
    overlay_palette: str = DEFAULT_OVERLAY_PALETTE
    overlay_inactive_style: str = DEFAULT_OVERLAY_INACTIVE_STYLE
    overlay_inactive_alpha: float = DEFAULT_OVERLAY_INACTIVE_ALPHA
    overlay_inactive_width: float = DEFAULT_OVERLAY_INACTIVE_WIDTH
    guide_color: str = DEFAULT_GUIDE_COLOR
    guide_style: str = DEFAULT_GUIDE_STYLE
    guide_alpha: float = DEFAULT_GUIDE_ALPHA
    guide_width: float = DEFAULT_GUIDE_WIDTH
    grid_color: str = DEFAULT_GRID_COLOR
    grid_style: str = DEFAULT_GRID_STYLE
    grid_alpha: float = DEFAULT_GRID_ALPHA
    grid_width: float = DEFAULT_GRID_WIDTH

    @property
    def line_spec(self) -> LineStyleSpec:
        """Primary line style specification."""
        return LineStyleSpec(self.line_color, self.line_style, self.line_alpha, self.line_width)

    @property
    def ref_line_spec(self) -> LineStyleSpec:
        """Reference line style specification."""
        return LineStyleSpec(
            self.ref_line_color, self.ref_line_style, self.ref_line_alpha, self.ref_line_width
        )

    @property
    def shadow_spec(self) -> LineStyleSpec:
        """Line graph shadow style specification."""
        return LineStyleSpec(
            self.line_shadow_color,
            self.line_shadow_style,
            self.line_shadow_alpha,
            self.line_shadow_width,
        )

    @property
    def blackbody_spec(self) -> LineStyleSpec:
        """Blackbody reference curve style specification."""
        return LineStyleSpec(
            self.blackbody_color,
            self.blackbody_style,
            self.blackbody_alpha,
            self.blackbody_width,
        )

    @property
    def overlay_inactive_spec(self) -> LineStyleSpec:
        """Inactive Overlay curve style specification (color comes from palette)."""
        return LineStyleSpec(
            self.line_shadow_color,
            self.overlay_inactive_style,
            self.overlay_inactive_alpha,
            self.overlay_inactive_width,
        )

    @property
    def guide_spec(self) -> LineStyleSpec:
        """Overlay guide line style specification."""
        return LineStyleSpec(
            self.guide_color, self.guide_style, self.guide_alpha, self.guide_width
        )

    @property
    def grid_spec(self) -> LineStyleSpec:
        """XY graph grid line style specification."""
        return LineStyleSpec(
            self.grid_color, self.grid_style, self.grid_alpha, self.grid_width
        )

    def _validate_appearance(self) -> None:
        for label, color in (
            ('Line color', self.line_color),
            ('Reference color', self.ref_line_color),
            ('Shadow color', self.line_shadow_color),
            ('Blackbody color', self.blackbody_color),
            ('Guide color', self.guide_color),
            ('Grid color', self.grid_color),
        ):
            _validate_hex_color(label, color)
        for label, style in (
            ('Line style', self.line_style),
            ('Reference style', self.ref_line_style),
            ('Shadow style', self.line_shadow_style),
            ('Blackbody style', self.blackbody_style),
            ('Inactive style', self.overlay_inactive_style),
            ('Guide style', self.guide_style),
            ('Grid style', self.grid_style),
        ):
            _validate_line_style(label, style)
        for label, val in (
            ('Line alpha', self.line_alpha),
            ('Reference alpha', self.ref_line_alpha),
            ('Shadow alpha', self.line_shadow_alpha),
            ('Blackbody alpha', self.blackbody_alpha),
            ('Inactive alpha', self.overlay_inactive_alpha),
            ('Guide alpha', self.guide_alpha),
        ):
            _validate_float_range(label, val, MIN_LINE_ALPHA, MAX_LINE_ALPHA)
        for label, val in (
            ('Line width', self.line_width),
            ('Reference width', self.ref_line_width),
            ('Shadow width', self.line_shadow_width),
            ('Blackbody width', self.blackbody_width),
            ('Inactive width', self.overlay_inactive_width),
            ('Guide width', self.guide_width),
            ('Grid width', self.grid_width),
        ):
            _validate_float_range(label, val, MIN_LINE_WIDTH, MAX_LINE_WIDTH)
        _validate_overlay_palette(self.overlay_palette)
        _validate_float_range('Grid alpha', self.grid_alpha, MIN_GRID_ALPHA, MAX_GRID_ALPHA)

    def __post_init__(self) -> None:
        _validate_int_range(
            'History size', self.history_size, MIN_HISTORY_SIZE, MAX_HISTORY_SIZE
        )
        validate_file_template(self.file_template)
        _validate_int_range(
            'Export DPI', self.export_dpi, MIN_EXPORT_DPI, MAX_EXPORT_DPI
        )
        _validate_bool('Auto capture', self.auto_capture)
        _validate_bool('Confirm unsaved', self.confirm_unsaved)
        _validate_bool('Skip save dialog', self.skip_save_dialog)
        _validate_export_size_mode(self.export_size_mode)
        _validate_int_range(
            'Export width', self.export_width, MIN_EXPORT_DIM, MAX_EXPORT_DIM
        )
        _validate_int_range(
            'Export height', self.export_height, MIN_EXPORT_DIM, MAX_EXPORT_DIM
        )
        _validate_rainbow_mode(self.rainbow_mode)
        _validate_str('Rainbow image path', self.rainbow_image_path)
        _validate_log_level(self.log_level)
        _validate_open_file_type(self.open_file_type)
        _validate_bool('Save graph options', self.save_graph_options)
        _validate_icon_size(self.icon_size)
        _validate_window_geometry_mode(self.window_geometry_mode)
        _validate_bool('Remember UI state', self.remember_ui_state)
        _validate_initial_graph_type(self.initial_graph_type)
        self._validate_appearance()

    def to_dict(self) -> dict[str, Any]:
        """Serialize settings into a versioned JSON-compatible dictionary."""
        return {
            'version': SCHEMA_VERSION,
            'history_size': self.history_size,
            'file_template': self.file_template,
            'export_dpi': self.export_dpi,
            'auto_capture': self.auto_capture,
            'confirm_unsaved': self.confirm_unsaved,
            'skip_save_dialog': self.skip_save_dialog,
            'export_size_mode': self.export_size_mode,
            'export_width': self.export_width,
            'export_height': self.export_height,
            'rainbow_mode': self.rainbow_mode,
            'rainbow_image_path': self.rainbow_image_path,
            'log_level': self.log_level,
            'open_file_type': self.open_file_type,
            'save_graph_options': self.save_graph_options,
            'icon_size': self.icon_size,
            'window_geometry_mode': self.window_geometry_mode,
            'remember_ui_state': self.remember_ui_state,
            'initial_graph_type': self.initial_graph_type,
            'line_color': self.line_color,
            'line_style': self.line_style,
            'line_alpha': self.line_alpha,
            'line_width': self.line_width,
            'ref_line_color': self.ref_line_color,
            'ref_line_style': self.ref_line_style,
            'ref_line_alpha': self.ref_line_alpha,
            'ref_line_width': self.ref_line_width,
            'line_shadow_color': self.line_shadow_color,
            'line_shadow_style': self.line_shadow_style,
            'line_shadow_alpha': self.line_shadow_alpha,
            'line_shadow_width': self.line_shadow_width,
            'blackbody_color': self.blackbody_color,
            'blackbody_style': self.blackbody_style,
            'blackbody_alpha': self.blackbody_alpha,
            'blackbody_width': self.blackbody_width,
            'overlay_palette': self.overlay_palette,
            'overlay_inactive_style': self.overlay_inactive_style,
            'overlay_inactive_alpha': self.overlay_inactive_alpha,
            'overlay_inactive_width': self.overlay_inactive_width,
            'guide_color': self.guide_color,
            'guide_style': self.guide_style,
            'guide_alpha': self.guide_alpha,
            'guide_width': self.guide_width,
            'grid_color': self.grid_color,
            'grid_style': self.grid_style,
            'grid_alpha': self.grid_alpha,
            'grid_width': self.grid_width,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> 'AppSettings':
        """Parse settings dict resiliently, falling back per invalid or missing field."""
        defaults = cls()
        return cls(
            history_size=_coerce_field(
                raw,
                'history_size',
                lambda v: _validate_int_range(
                    'History size', v, MIN_HISTORY_SIZE, MAX_HISTORY_SIZE
                ),
                defaults.history_size,
            ),
            file_template=_coerce_field(
                raw, 'file_template', validate_file_template, defaults.file_template
            ),
            export_dpi=_coerce_field(
                raw,
                'export_dpi',
                lambda v: _validate_int_range(
                    'Export DPI', v, MIN_EXPORT_DPI, MAX_EXPORT_DPI
                ),
                defaults.export_dpi,
            ),
            auto_capture=_coerce_field(
                raw,
                'auto_capture',
                lambda v: _validate_bool('Auto capture', v),
                defaults.auto_capture,
            ),
            confirm_unsaved=_coerce_field(
                raw,
                'confirm_unsaved',
                lambda v: _validate_bool('Confirm unsaved', v),
                defaults.confirm_unsaved,
            ),
            skip_save_dialog=_coerce_field(
                raw,
                'skip_save_dialog',
                lambda v: _validate_bool('Skip save dialog', v),
                defaults.skip_save_dialog,
            ),
            export_size_mode=_coerce_field(
                raw, 'export_size_mode', _validate_export_size_mode, defaults.export_size_mode
            ),
            export_width=_coerce_field(
                raw,
                'export_width',
                lambda v: _validate_int_range(
                    'Export width', v, MIN_EXPORT_DIM, MAX_EXPORT_DIM
                ),
                defaults.export_width,
            ),
            export_height=_coerce_field(
                raw,
                'export_height',
                lambda v: _validate_int_range(
                    'Export height', v, MIN_EXPORT_DIM, MAX_EXPORT_DIM
                ),
                defaults.export_height,
            ),
            rainbow_mode=_coerce_field(
                raw, 'rainbow_mode', _validate_rainbow_mode, defaults.rainbow_mode
            ),
            rainbow_image_path=_coerce_field(
                raw,
                'rainbow_image_path',
                lambda v: _validate_str('Rainbow image path', v),
                defaults.rainbow_image_path,
            ),
            log_level=_coerce_field(
                raw, 'log_level', _coerce_log_level, defaults.log_level
            ),
            open_file_type=_coerce_field(
                raw, 'open_file_type', _validate_open_file_type, defaults.open_file_type
            ),
            save_graph_options=_coerce_field(
                raw,
                'save_graph_options',
                lambda v: _validate_bool('Save graph options', v),
                defaults.save_graph_options,
            ),
            icon_size=_coerce_field(
                raw, 'icon_size', _validate_icon_size, defaults.icon_size
            ),
            window_geometry_mode=_coerce_field(
                raw,
                'window_geometry_mode',
                _validate_window_geometry_mode,
                defaults.window_geometry_mode,
            ),
            remember_ui_state=_coerce_field(
                raw,
                'remember_ui_state',
                lambda v: _validate_bool('Remember UI state', v),
                defaults.remember_ui_state,
            ),
            initial_graph_type=_coerce_field(
                raw,
                'initial_graph_type',
                _coerce_initial_graph_type,
                defaults.initial_graph_type,
            ),
            **_coerce_appearance_fields(raw, defaults),
        )


def default_config_dir() -> Path:
    """Return platform-appropriate directory for persisted user configuration."""
    if sys.platform == 'win32':
        base = Path(os.environ.get('APPDATA') or (Path.home() / 'AppData' / 'Roaming'))
    elif sys.platform == 'darwin':
        base = Path.home() / 'Library' / 'Application Support'
    else:
        base = Path(os.environ.get('XDG_CONFIG_HOME') or (Path.home() / '.config'))
    return base / 'tobes-ui'


def default_settings_path() -> Path:
    """Return platform-appropriate path for persisted user application settings."""
    return default_config_dir() / 'settings.json'


def default_graph_options_path() -> Path:
    """Return platform-appropriate path for persisted per-graph display/axis options."""
    return default_config_dir() / 'graph_options.json'


def default_window_state_path() -> Path:
    """Return platform-appropriate path for persisted window geometry state."""
    return default_config_dir() / 'window_state.json'


def default_ui_state_path() -> Path:
    """Return platform-appropriate path for persisted UI panel and sash state."""
    return default_config_dir() / 'ui_state.json'


def atomic_write_json(
    path: Path, payload: Mapping[str, Any], *, prefix: str = '.settings-'
) -> None:
    """Atomically write ``payload`` as formatted UTF-8 JSON to ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(payload, indent=2, sort_keys=True) + '\n'
    tmp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='w',
            encoding='utf-8',
            dir=path.parent,
            prefix=prefix,
            suffix='.tmp',
            delete=False,
        ) as tmp_file:
            tmp_name = tmp_file.name
            tmp_file.write(encoded)
        os.replace(tmp_name, path)
        tmp_name = None
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


class AppSettingsStore:
    """JSON file persistence store for :class:`AppSettings`."""

    def __init__(self, path: Path | str | None = None) -> None:
        self._path = Path(path) if path is not None else default_settings_path()

    @property
    def path(self) -> Path:
        """Filesystem path where settings JSON is persisted."""
        return self._path

    def load(self) -> AppSettings:
        """Load persisted settings, falling back cleanly to defaults if missing or invalid."""
        if not self._path.exists():
            return AppSettings()
        try:
            raw_text = self._path.read_text(encoding='utf-8')
            data = json.loads(raw_text)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            LOGGER.warning("Failed to read settings from %s: %s", self._path, exc)
            return AppSettings()
        if not isinstance(data, Mapping):
            LOGGER.warning(
                "Ignoring non-object settings payload in %s (%s)",
                self._path,
                type(data).__name__,
            )
            return AppSettings()
        return AppSettings.from_dict(data)

    def save(self, settings: AppSettings) -> None:
        """Atomically persist settings as formatted UTF-8 JSON."""
        atomic_write_json(self._path, settings.to_dict(), prefix='.settings-')
