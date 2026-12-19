"""Window geometry tracking, clamping, and JSON persistence."""

from collections.abc import Callable, Mapping
import ctypes
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys
import tkinter as tk
from typing import Any

from tobes_ui.app_settings import atomic_write_json
from tobes_ui.common_gui import (
    DEFAULT_GEOMETRY,
    DEFAULT_MINSIZE,
    configure_window,
    ui_dpi_scale,
)
from tobes_ui.logger import LOGGER

WINDOW_STATE_SCHEMA_VERSION = 1

_MAX_WINDOW_DIM = 32768
_MAX_WINDOW_COORD = 32768
_MIN_VISIBLE_WIDTH = 100
_MIN_VISIBLE_HEIGHT = 60
_TOP_EDGE_SLACK = 20

_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79

_GEOMETRY_SPEC_RE = re.compile(r'^(\d+)x(\d+)(?:\+(-?\d+)\+(-?\d+))?$')


def _is_valid_int(value: Any, lo: int, hi: int) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and lo <= value <= hi


@dataclass(frozen=True)
class WindowGeometry:
    """Validated window size, optional position, and maximized flag."""

    width: int
    height: int
    x: int | None = None
    y: int | None = None
    maximized: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize geometry into a JSON-compatible dictionary."""
        data: dict[str, Any] = {
            'width': self.width,
            'height': self.height,
            'maximized': self.maximized,
        }
        if self.x is not None and self.y is not None:
            data['x'] = self.x
            data['y'] = self.y
        return data

    @classmethod
    def from_dict(cls, raw: Any) -> 'WindowGeometry | None':
        """Parse a raw mapping into :class:`WindowGeometry`, or ``None`` if invalid."""
        if not isinstance(raw, Mapping):
            return None
        width = raw.get('width')
        height = raw.get('height')
        if not _is_valid_int(width, 2, _MAX_WINDOW_DIM):
            return None
        if not _is_valid_int(height, 2, _MAX_WINDOW_DIM):
            return None
        raw_x = raw.get('x')
        raw_y = raw.get('y')
        if (
            _is_valid_int(raw_x, -_MAX_WINDOW_COORD, _MAX_WINDOW_COORD)
            and _is_valid_int(raw_y, -_MAX_WINDOW_COORD, _MAX_WINDOW_COORD)
        ):
            pos_x: int | None = raw_x
            pos_y: int | None = raw_y
        else:
            pos_x = None
            pos_y = None
        raw_max = raw.get('maximized', False)
        maximized = raw_max if isinstance(raw_max, bool) else False
        return cls(
            width=width,
            height=height,
            x=pos_x,
            y=pos_y,
            maximized=maximized,
        )


def parse_geometry_spec(spec: str) -> tuple[int, int, int | None, int | None] | None:
    """Parse a Tk geometry string ``WxH[+X+Y]`` into ``(w, h, x, y)`` or ``None``."""
    if not isinstance(spec, str):
        return None
    match = _GEOMETRY_SPEC_RE.match(spec.strip())
    if match is None:
        return None
    width = int(match.group(1))
    height = int(match.group(2))
    if width <= 1 or height <= 1:
        return None
    if match.group(3) is not None and match.group(4) is not None:
        return (width, height, int(match.group(3)), int(match.group(4)))
    return (width, height, None, None)


def format_geometry_spec(
    width: int,
    height: int,
    x: int | None = None,
    y: int | None = None,
) -> str:
    """Format window dimensions and optional position as a Tk geometry string."""
    if x is not None and y is not None:
        return f'{width}x{height}+{x}+{y}'
    return f'{width}x{height}'


def is_window_maximized(root) -> bool:
    """Return ``True`` when ``root`` is currently maximized/zoomed."""
    try:
        if root.state() == 'zoomed':
            return True
    except (tk.TclError, AttributeError):
        pass
    try:
        return bool(root.attributes('-zoomed'))
    except (tk.TclError, AttributeError, TypeError):
        return False


def is_window_normal(root) -> bool:
    """Return ``True`` when ``root`` is in normal (non-minimized, non-maximized) state."""
    try:
        state = root.state()
    except (tk.TclError, AttributeError):
        return False
    return state == 'normal' and not is_window_maximized(root)


def apply_window_maximized(root, maximized: bool) -> bool:
    """Apply maximized state across Windows, macOS, and X11; return success."""
    if not maximized:
        return False
    if sys.platform in ('win32', 'darwin'):
        try:
            root.state('zoomed')
            return True
        except (tk.TclError, AttributeError):
            return False
    try:
        root.attributes('-zoomed', True)
        return True
    except (tk.TclError, AttributeError):
        pass
    try:
        root.state('zoomed')
        return True
    except (tk.TclError, AttributeError):
        return False


def get_desktop_bounds(root) -> tuple[int, int, int, int] | None:
    """Return ``(left, top, width, height)`` of the desktop, or ``None`` if unavailable."""
    if sys.platform == 'win32':
        try:
            get_metric = ctypes.windll.user32.GetSystemMetrics  # type: ignore[attr-defined]
            left = int(get_metric(_SM_XVIRTUALSCREEN))
            top = int(get_metric(_SM_YVIRTUALSCREEN))
            width = int(get_metric(_SM_CXVIRTUALSCREEN))
            height = int(get_metric(_SM_CYVIRTUALSCREEN))
            if width > 0 and height > 0:
                return (left, top, width, height)
        except (AttributeError, OSError, ValueError, TypeError):
            pass

    if (
        hasattr(root, 'winfo_vrootx')
        and hasattr(root, 'winfo_vrooty')
        and hasattr(root, 'winfo_vrootwidth')
        and hasattr(root, 'winfo_vrootheight')
    ):
        try:
            v_x = int(root.winfo_vrootx())
            v_y = int(root.winfo_vrooty())
            v_w = int(root.winfo_vrootwidth())
            v_h = int(root.winfo_vrootheight())
            if v_w > 0 and v_h > 0:
                return (v_x, v_y, v_w, v_h)
        except (tk.TclError, ValueError, TypeError):
            pass

    if hasattr(root, 'winfo_screenwidth') and hasattr(root, 'winfo_screenheight'):
        try:
            s_w = int(root.winfo_screenwidth())
            s_h = int(root.winfo_screenheight())
            if s_w > 0 and s_h > 0:
                return (0, 0, s_w, s_h)
        except (tk.TclError, ValueError, TypeError):
            pass

    return None


def _position_is_visible(
    pos_x: int,
    pos_y: int,
    width: int,
    height: int,
    desktop_bounds: tuple[int, int, int, int],
) -> bool:
    desk_x, desk_y, desk_w, desk_h = desktop_bounds
    min_vis_w = min(_MIN_VISIBLE_WIDTH, width)
    min_vis_h = min(_MIN_VISIBLE_HEIGHT, height)
    vis_w = min(pos_x + width, desk_x + desk_w) - max(pos_x, desk_x)
    vis_h = min(pos_y + height, desk_y + desk_h) - max(pos_y, desk_y)
    top_ok = (desk_y - _TOP_EDGE_SLACK) <= pos_y <= (desk_y + desk_h - min_vis_h)
    return vis_w >= min_vis_w and vis_h >= min_vis_h and top_ok


def resolve_restored_geometry(
    saved: WindowGeometry,
    *,
    mode: str,
    minsize: tuple[int, int],
    desktop_bounds: tuple[int, int, int, int] | None,
) -> tuple[str, bool] | None:
    """Clamp ``saved`` against ``minsize`` and ``desktop_bounds`` for ``mode``."""
    if mode not in ('size', 'size_and_position'):
        return None

    if desktop_bounds is not None:
        desk_w, desk_h = desktop_bounds[2], desktop_bounds[3]
        width = max(min(minsize[0], desk_w), min(saved.width, desk_w))
        height = max(min(minsize[1], desk_h), min(saved.height, desk_h))
    else:
        width = max(minsize[0], saved.width)
        height = max(minsize[1], saved.height)

    pos_x: int | None = None
    pos_y: int | None = None
    if mode == 'size_and_position' and saved.x is not None and saved.y is not None:
        if desktop_bounds is None or _position_is_visible(
            saved.x, saved.y, width, height, desktop_bounds
        ):
            pos_x, pos_y = saved.x, saved.y

    return (format_geometry_spec(width, height, pos_x, pos_y), saved.maximized)


class WindowStateStore:
    """JSON file persistence store for per-window geometry state."""

    def __init__(self, path: Path | str | None = None) -> None:
        self._path = Path(path) if path is not None else None
        self._windows: dict[str, WindowGeometry] = {}

    @property
    def path(self) -> Path | None:
        """Filesystem path where window state JSON is persisted, if any."""
        return self._path

    def get(self, key: str) -> WindowGeometry | None:
        """Return stored :class:`WindowGeometry` for ``key``, or ``None``."""
        return self._windows.get(key)

    def set(self, key: str, geom: WindowGeometry) -> None:
        """Store ``geom`` under ``key`` in memory."""
        self._windows[key] = geom

    def to_dict(self) -> dict[str, Any]:
        """Serialize stored window geometries to a versioned JSON dictionary."""
        return {
            'version': WINDOW_STATE_SCHEMA_VERSION,
            'windows': {key: geom.to_dict() for key, geom in self._windows.items()},
        }

    def load_dict(self, raw: Any) -> None:
        """Replace store state from a parsed dictionary, ignoring invalid entries."""
        if not isinstance(raw, Mapping):
            LOGGER.warning(
                "Ignoring non-object window state payload (%s)", type(raw).__name__
            )
            self._windows = {}
            return
        raw_windows = raw.get('windows')
        if raw_windows is None:
            self._windows = {}
            return
        if not isinstance(raw_windows, Mapping):
            LOGGER.warning(
                "Ignoring non-object 'windows' section in window state (%s)",
                type(raw_windows).__name__,
            )
            self._windows = {}
            return
        loaded: dict[str, WindowGeometry] = {}
        for key, val in raw_windows.items():
            if not isinstance(key, str):
                LOGGER.warning("Ignoring non-string window state key %r", key)
                continue
            geom = WindowGeometry.from_dict(val)
            if geom is not None:
                loaded[key] = geom
            else:
                LOGGER.warning("Ignoring invalid window geometry for %r", key)
        self._windows = loaded

    def load(self) -> None:
        """Load persisted window state from ``path``, falling back cleanly on error."""
        if self._path is None or not self._path.exists():
            return
        try:
            raw_text = self._path.read_text(encoding='utf-8')
            data = json.loads(raw_text)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            LOGGER.warning("Failed to read window state from %s: %s", self._path, exc)
            self._windows = {}
            return
        if not isinstance(data, Mapping):
            LOGGER.warning(
                "Ignoring non-object window state payload in %s (%s)",
                self._path,
                type(data).__name__,
            )
            self._windows = {}
            return
        self.load_dict(data)

    def save(self) -> None:
        """Atomically persist window state to ``path`` when file-backed."""
        if self._path is None:
            return
        atomic_write_json(self._path, self.to_dict(), prefix='.window_state-')

    def remove(self) -> bool:
        """Remove persisted window state file from disk if present and clear memory."""
        self._windows = {}
        if self._path is None:
            return False
        try:
            self._path.unlink()
        except FileNotFoundError:
            return False
        return True


class WindowGeometryTracker:  # pylint: disable=too-few-public-methods
    """Tracks the last normal geometry of a Tk root window across ``<Configure>`` events."""

    def __init__(self, root, *, initial_normal: WindowGeometry | None = None) -> None:
        self._root = root
        self._last_normal = initial_normal
        if hasattr(root, 'bind'):
            root.bind('<Configure>', self._on_configure, add='+')

    def _read_current_geometry(self) -> WindowGeometry | None:
        try:
            raw = self._root.geometry()
        except (tk.TclError, AttributeError, TypeError):
            return None
        parsed = parse_geometry_spec(raw) if isinstance(raw, str) else None
        if parsed is None:
            return None
        width, height, pos_x, pos_y = parsed
        return WindowGeometry(width=width, height=height, x=pos_x, y=pos_y, maximized=False)

    def _on_configure(self, event=None) -> None:
        if event is not None and getattr(event, 'widget', self._root) is not self._root:
            return
        if is_window_normal(self._root):
            current = self._read_current_geometry()
            if current is not None:
                self._last_normal = current

    def capture(self, *, include_position: bool) -> WindowGeometry | None:
        """Capture current window geometry, preserving last normal bounds if maximized/iconic."""
        maximized = is_window_maximized(self._root)
        if is_window_normal(self._root):
            current = self._read_current_geometry()
            if current is not None:
                self._last_normal = current
        base = self._last_normal
        if base is None:
            try:
                state = self._root.state()
            except (tk.TclError, AttributeError):
                state = None
            if state not in ('iconic', 'withdrawn'):
                base = self._read_current_geometry()
        if base is None:
            return None
        return WindowGeometry(
            width=base.width,
            height=base.height,
            x=base.x if include_position else None,
            y=base.y if include_position else None,
            maximized=maximized,
        )


def restore_window_geometry(  # pylint: disable=too-many-arguments
    root,
    title: str,
    on_close: Callable[[], None],
    *,
    window_key: str,
    mode: str,
    store: WindowStateStore,
    geometry: str = DEFAULT_GEOMETRY,
    minsize: tuple[int, int] = DEFAULT_MINSIZE,
) -> tuple[WindowGeometryTracker, bool]:
    """Configure ``root`` using saved geometry when enabled; return ``(tracker, maximize)``."""
    if mode == 'off':
        configure_window(root, title, on_close, geometry=geometry, minsize=minsize)
        return (WindowGeometryTracker(root), False)

    store.load()
    saved = store.get(window_key)
    if saved is not None:
        scale = ui_dpi_scale(root)
        scaled_minsize = (
            int(round(minsize[0] * scale)),
            int(round(minsize[1] * scale)),
        )
        resolved = resolve_restored_geometry(
            saved,
            mode=mode,
            minsize=scaled_minsize,
            desktop_bounds=get_desktop_bounds(root),
        )
        if resolved is not None:
            geom_str, restore_maximized = resolved
            configure_window(
                root,
                title,
                on_close,
                geometry=geom_str,
                minsize=minsize,
                scale_geometry=False,
            )
            return (WindowGeometryTracker(root, initial_normal=saved), restore_maximized)

    configure_window(root, title, on_close, geometry=geometry, minsize=minsize)
    return (WindowGeometryTracker(root), False)
