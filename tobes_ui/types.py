"""UI-related types and target prefix helpers."""
from collections.abc import Collection
from enum import Enum
import os
import sys

TYPED_TARGET_SEPARATORS = (':', '=')


class GraphType(Enum):
    """Defines graph type to display"""
    LINE = 1
    SPECTRUM = 2
    CIE1931 = 3
    CIE1960UCS = 4
    CIE1976UCS = 5
    TM30 = 6
    CES = 7
    CRI = 8
    OVERLAY = 9

    def __str__(self):
        """Convert to readable string"""
        return str(self.name).lower()


class RefreshType(Enum):
    """Defines active refresh"""
    DISABLED = 1
    NONE = 2
    ONESHOT = 3  # one usable
    CONTINUOUS = 4

    def __str__(self):
        """Convert to readable string"""
        return str(self.name).lower()


def typed_prefix_sep(platform: str | None = None) -> str:
    """Return platform-preferred type separator (``'='`` on Windows, ``':'`` elsewhere)."""
    target_platform = sys.platform if platform is None else platform
    return '=' if target_platform == 'win32' else ':'


def format_typed_target(
    type_name: str,
    target: str,
    *,
    platform: str | None = None,
) -> str:
    """Format a ``<type><sep><target>`` identifier using the platform separator."""
    return f'{type_name}{typed_prefix_sep(platform)}{target}'


def _is_windows_drive_path(raw: str) -> bool:
    return (
        len(raw) >= 2
        and raw[0].isalpha()
        and raw[1] == ':'
        and (len(raw) == 2 or raw[2] in ('\\', '/'))
    )


def _find_type_separator(raw: str) -> int:
    """Return index of the first ``:`` or ``=`` before any path separator, or ``-1``."""
    head_end = len(raw)
    for slash in ('/', '\\'):
        pos = raw.find(slash)
        if pos != -1 and pos < head_end:
            head_end = pos

    head = raw[:head_end]
    sep_idx = -1
    for sep in TYPED_TARGET_SEPARATORS:
        pos = head.find(sep)
        if pos != -1 and (sep_idx == -1 or pos < sep_idx):
            sep_idx = pos
    return sep_idx


def parse_typed_target(
    raw: str,
    known_types: Collection[str],
    *,
    kind: str = 'target',
    check_path_exists: bool = False,
) -> tuple[str | None, str]:
    """Parse an explicit ``type:target`` or ``type=target`` specifier.

    Windows drive-letter paths (e.g. ``C:\\path\\file``) are left unprefixed so
    callers fall through to auto-detection rather than failing on drive ``C``.
    """
    sep_idx = _find_type_separator(raw)
    if sep_idx == -1:
        return (None, raw)

    prefix = raw[:sep_idx]
    sep_char = raw[sep_idx]
    target = raw[sep_idx + 1:]

    if sep_char == ':' and _is_windows_drive_path(raw) and prefix not in known_types:
        return (None, raw)

    if prefix in known_types:
        return (prefix, target)

    if check_path_exists and os.path.exists(raw):
        return (None, raw)

    raise ValueError(f'No such {kind} type: {prefix}')


def split_typed_name(file_name: str) -> tuple[str | None, str]:
    """Split a canonical ``<type>:<path>`` or ``<type>=<path>`` name safely."""
    sep_idx = _find_type_separator(file_name)
    if sep_idx == -1:
        return (None, file_name)

    if file_name[sep_idx] == ':' and _is_windows_drive_path(file_name):
        return (None, file_name)

    prefix = file_name[:sep_idx]
    if prefix and all(ch.isalnum() or ch in ('-', '_') for ch in prefix):
        return (prefix, file_name[sep_idx + 1:])
    return (None, file_name)
