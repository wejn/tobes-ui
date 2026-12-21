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
    ('csv', 'CSV files (*.csv)'),
    ('ohs', 'OHS files (*.ohs)'),
    ('supported', 'Supported files (*.json, *.csv, *.ohs)'),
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
DEFAULT_LINE_SHADOW_COLOR = '#808080'
DEFAULT_LINE_SHADOW_STYLE = '--'
DEFAULT_LINE_SHADOW_ALPHA = 0.4
MIN_LINE_ALPHA = 0.05
MAX_LINE_ALPHA = 1.0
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
    line_shadow_color: str = DEFAULT_LINE_SHADOW_COLOR
    line_shadow_style: str = DEFAULT_LINE_SHADOW_STYLE
    line_shadow_alpha: float = DEFAULT_LINE_SHADOW_ALPHA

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
        _validate_hex_color('Line color', self.line_color)
        _validate_line_style('Line style', self.line_style)
        _validate_float_range('Line alpha', self.line_alpha, MIN_LINE_ALPHA, MAX_LINE_ALPHA)
        _validate_hex_color('Shadow color', self.line_shadow_color)
        _validate_line_style('Shadow style', self.line_shadow_style)
        _validate_float_range(
            'Shadow alpha', self.line_shadow_alpha, MIN_LINE_ALPHA, MAX_LINE_ALPHA
        )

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
            'line_shadow_color': self.line_shadow_color,
            'line_shadow_style': self.line_shadow_style,
            'line_shadow_alpha': self.line_shadow_alpha,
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
            line_color=_coerce_field(
                raw,
                'line_color',
                lambda v: normalize_color(v, 'Line color'),
                defaults.line_color,
            ),
            line_style=_coerce_field(
                raw,
                'line_style',
                lambda v: _validate_line_style('Line style', v),
                defaults.line_style,
            ),
            line_alpha=_coerce_field(
                raw,
                'line_alpha',
                lambda v: _validate_float_range(
                    'Line alpha', v, MIN_LINE_ALPHA, MAX_LINE_ALPHA
                ),
                defaults.line_alpha,
            ),
            line_shadow_color=_coerce_field(
                raw,
                'line_shadow_color',
                lambda v: normalize_color(v, 'Shadow color'),
                defaults.line_shadow_color,
            ),
            line_shadow_style=_coerce_field(
                raw,
                'line_shadow_style',
                lambda v: _validate_line_style('Shadow style', v),
                defaults.line_shadow_style,
            ),
            line_shadow_alpha=_coerce_field(
                raw,
                'line_shadow_alpha',
                lambda v: _validate_float_range(
                    'Shadow alpha', v, MIN_LINE_ALPHA, MAX_LINE_ALPHA
                ),
                defaults.line_shadow_alpha,
            ),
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
