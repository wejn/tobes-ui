"""Application-level settings model and JSON persistence store."""

from collections.abc import Mapping
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Any

from tobes_ui.logger import LOGGER

SCHEMA_VERSION = 1

DEFAULT_HISTORY_SIZE = 50
MIN_HISTORY_SIZE = 1
MAX_HISTORY_SIZE = 10000

DEFAULT_FILE_TEMPLATE = 'spectrum-{timestamp_full}{graph_type}'

DEFAULT_EXPORT_DPI = 300
MIN_EXPORT_DPI = 50
MAX_EXPORT_DPI = 1200

DEFAULT_AUTO_CAPTURE = True
DEFAULT_CONFIRM_UNSAVED = True
DEFAULT_SKIP_SAVE_DIALOG = False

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


@dataclass(frozen=True)
class AppSettings:
    """Validated application-level configuration settings."""

    history_size: int = DEFAULT_HISTORY_SIZE
    file_template: str = DEFAULT_FILE_TEMPLATE
    export_dpi: int = DEFAULT_EXPORT_DPI
    auto_capture: bool = DEFAULT_AUTO_CAPTURE
    confirm_unsaved: bool = DEFAULT_CONFIRM_UNSAVED
    skip_save_dialog: bool = DEFAULT_SKIP_SAVE_DIALOG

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
        )


def default_settings_path() -> Path:
    """Return platform-appropriate path for persisted user application settings."""
    if sys.platform == 'win32':
        base = Path(os.environ.get('APPDATA') or (Path.home() / 'AppData' / 'Roaming'))
    elif sys.platform == 'darwin':
        base = Path.home() / 'Library' / 'Application Support'
    else:
        base = Path(os.environ.get('XDG_CONFIG_HOME') or (Path.home() / '.config'))
    return base / 'tobes-ui' / 'settings.json'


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
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(settings.to_dict(), indent=2, sort_keys=True) + '\n'
        tmp_name: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode='w',
                encoding='utf-8',
                dir=self._path.parent,
                prefix='.settings-',
                suffix='.tmp',
                delete=False,
            ) as tmp_file:
                tmp_name = tmp_file.name
                tmp_file.write(payload)
            os.replace(tmp_name, self._path)
            tmp_name = None
        finally:
            if tmp_name is not None:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
