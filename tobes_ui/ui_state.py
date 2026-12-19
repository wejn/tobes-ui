"""UI layout state (open panels and history sash position) JSON persistence."""

from collections.abc import Mapping
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from tobes_ui.app_settings import atomic_write_json
from tobes_ui.logger import LOGGER

UI_STATE_SCHEMA_VERSION = 1
_MAX_SASH_POS = 32768


def _valid_sash(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if 1 <= value <= _MAX_SASH_POS:
        return value
    return None


@dataclass(frozen=True)
class UiState:
    """Persisted visibility of collapsible panels and history panel sash position."""

    history_open: bool = False
    capture_options_open: bool = False
    graph_options_open: bool = False
    history_sash: int | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize UI state into a versioned JSON-compatible dictionary."""
        data: dict[str, Any] = {
            'version': UI_STATE_SCHEMA_VERSION,
            'history_open': self.history_open,
            'capture_options_open': self.capture_options_open,
            'graph_options_open': self.graph_options_open,
        }
        if self.history_sash is not None:
            data['history_sash'] = self.history_sash
        return data

    @classmethod
    def from_dict(cls, raw: Any) -> 'UiState':
        """Parse a raw mapping resiliently, falling back per missing or invalid field."""
        if not isinstance(raw, Mapping):
            return cls()
        history_open = raw.get('history_open', False)
        capture_open = raw.get('capture_options_open', False)
        graph_open = raw.get('graph_options_open', False)
        return cls(
            history_open=history_open if isinstance(history_open, bool) else False,
            capture_options_open=capture_open if isinstance(capture_open, bool) else False,
            graph_options_open=graph_open if isinstance(graph_open, bool) else False,
            history_sash=_valid_sash(raw.get('history_sash')),
        )


class UiStateStore:
    """JSON file persistence store for :class:`UiState`."""

    def __init__(self, path: Path | str | None = None) -> None:
        self._path = Path(path) if path is not None else None

    @property
    def path(self) -> Path | None:
        """Filesystem path where UI state JSON is persisted, if any."""
        return self._path

    def load(self) -> UiState:
        """Load persisted UI state, falling back cleanly to defaults on error."""
        if self._path is None or not self._path.exists():
            return UiState()
        try:
            raw_text = self._path.read_text(encoding='utf-8')
            data = json.loads(raw_text)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            LOGGER.warning("Failed to read UI state from %s: %s", self._path, exc)
            return UiState()
        if not isinstance(data, Mapping):
            LOGGER.warning(
                "Ignoring non-object UI state payload in %s (%s)",
                self._path,
                type(data).__name__,
            )
            return UiState()
        return UiState.from_dict(data)

    def save(self, state: UiState) -> None:
        """Atomically persist UI state to ``path`` when file-backed."""
        if self._path is None:
            return
        atomic_write_json(self._path, state.to_dict(), prefix='.ui_state-')

    def remove(self) -> bool:
        """Remove persisted UI state file from disk if present."""
        if self._path is None:
            return False
        try:
            self._path.unlink()
        except FileNotFoundError:
            return False
        return True
