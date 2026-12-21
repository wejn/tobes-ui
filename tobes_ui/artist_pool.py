"""Reusable incremental Matplotlib artist tracking and color slot allocation."""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

import matplotlib as mpl
import matplotlib.colors as mcolors

_FALLBACK_TAB10: tuple[str, ...] = (
    '#1f77b4',
    '#ff7f0e',
    '#2ca02c',
    '#d62728',
    '#9467bd',
    '#8c564b',
    '#e377c2',
    '#7f7f7f',
    '#bcbd22',
    '#17becf',
)

_OKABE_ITO: tuple[str, ...] = (
    '#0072b2',
    '#e69f00',
    '#009e73',
    '#d55e00',
    '#cc79a7',
    '#56b4e9',
    '#f0e442',
    '#000000',
)

_DARK2: tuple[str, ...] = (
    '#1b9e77',
    '#d95f02',
    '#7570b3',
    '#e7298a',
    '#66a61e',
    '#e6ab02',
    '#a6761d',
    '#666666',
)

_TAB20: tuple[str, ...] = (
    '#1f77b4', '#aec7e8',
    '#ff7f0e', '#ffbb78',
    '#2ca02c', '#98df8a',
    '#d62728', '#ff9896',
    '#9467bd', '#c5b0d5',
    '#8c564b', '#c49c94',
    '#e377c2', '#f7b6d2',
    '#7f7f7f', '#c7c7c7',
    '#bcbd22', '#dbdb8d',
    '#17becf', '#9edae5',
)

OVERLAY_PALETTES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ('tab10', 'Matplotlib (tab10)', _FALLBACK_TAB10),
    ('okabe_ito', 'Colorblind-safe (Okabe-Ito)', _OKABE_ITO),
    ('dark2', 'High contrast (Dark2)', _DARK2),
    ('tab20', 'Extended (tab20)', _TAB20),
)
OVERLAY_PALETTE_CHOICES: tuple[tuple[str, str], ...] = tuple(
    (key, label) for key, label, _colors in OVERLAY_PALETTES
)
DEFAULT_OVERLAY_PALETTE = 'tab10'
VALID_OVERLAY_PALETTES = frozenset(key for key, _label, _colors in OVERLAY_PALETTES)
_PALETTE_MAP = {key: colors for key, _label, colors in OVERLAY_PALETTES}


def overlay_palette_colors(name: str) -> tuple[str, ...]:
    """Return hex color tuple for the named overlay palette."""
    if name not in _PALETTE_MAP:
        raise ValueError(
            f'Overlay palette must be one of {tuple(k for k, _l in OVERLAY_PALETTE_CHOICES)}, '
            f'got {name!r}'
        )
    return _PALETTE_MAP[name]


def _normalize_color(color: Any) -> str:
    return color if isinstance(color, str) else mcolors.to_hex(color)


def _default_palette() -> tuple[str, ...]:
    """Return colors from Matplotlib's axes.prop_cycle or a tab10 fallback."""
    prop_cycle = mpl.rcParams.get('axes.prop_cycle')
    if prop_cycle is not None:
        colors = prop_cycle.by_key().get('color', ())
        if colors:
            return tuple(mcolors.to_hex(c) for c in colors)
    return _FALLBACK_TAB10


@dataclass
class TrackedArtist:
    """Tracks a single Matplotlib artist along with incremental update tokens."""

    key: Any
    artist: Any
    data_token: Any = None
    style_token: Any = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PoolSyncResult:
    """Summary of keys created, updated, or removed during an ArtistPool sync."""

    created: tuple[Any, ...] = ()
    data_updated: tuple[Any, ...] = ()
    style_updated: tuple[Any, ...] = ()
    removed: tuple[Any, ...] = ()


class ColorAllocator:
    """Stable, least-used color slot allocator over a fixed palette."""

    def __init__(self, palette: Sequence[Any] | None = None) -> None:
        if palette is None:
            resolved = _default_palette()
        else:
            resolved = tuple(_normalize_color(c) for c in palette) or _FALLBACK_TAB10
        self._palette: tuple[str, ...] = resolved
        self._counts: list[int] = [0] * len(self._palette)

    @property
    def palette(self) -> tuple[str, ...]:
        """Configured color palette tuple."""
        return self._palette

    def set_palette(self, palette: Sequence[Any]) -> None:
        """Replace the active color palette and reset all usage counts."""
        resolved = tuple(_normalize_color(c) for c in palette) or _FALLBACK_TAB10
        self._palette = resolved
        self._counts = [0] * len(self._palette)

    def acquire(self) -> tuple[int, str]:
        """Acquire the lowest-index palette slot with minimum active count."""
        min_count = min(self._counts)
        slot = self._counts.index(min_count)
        self._counts[slot] += 1
        return slot, self._palette[slot]

    def release(self, slot: int) -> None:
        """Release a previously acquired slot, clamping count at zero."""
        if 0 <= slot < len(self._counts):
            self._counts[slot] = max(0, self._counts[slot] - 1)

    def reset(self) -> None:
        """Reset all active slot usage counts to zero."""
        self._counts = [0] * len(self._palette)


class ArtistPool:
    """Keyed pool of Matplotlib artists updated incrementally by data/style tokens."""

    def __init__(self) -> None:
        self._entries: dict[Any, TrackedArtist] = {}

    @staticmethod
    def _unpack_created(created_val: Any) -> tuple[Any, dict[str, Any]]:
        if isinstance(created_val, tuple) and len(created_val) == 2:
            artist, raw_meta = created_val
            meta = (
                raw_meta
                if isinstance(raw_meta, dict)
                else ({} if raw_meta is None else dict(raw_meta))
            )
            return artist, meta
        return created_val, {}

    @staticmethod
    def _remove_entry(
        entry: TrackedArtist,
        remove_fn: Callable[[TrackedArtist], None] | None,
    ) -> None:
        if remove_fn is not None:
            remove_fn(entry)
        else:
            entry.artist.remove()

    def sync(  # pylint: disable=too-many-arguments,too-many-locals
        self,
        entries: Iterable[tuple[Any, Any, Any, Any]],
        *,
        create_fn: Callable[[Any, Any], Any],
        update_data_fn: Callable[[TrackedArtist, Any], None],
        update_style_fn: Callable[[TrackedArtist, Any], None],
        remove_fn: Callable[[TrackedArtist], None] | None = None,
    ) -> PoolSyncResult:
        """Synchronize tracked artists with desired (key, data_token, style_token, payload)."""
        deduped: list[tuple[Any, Any, Any, Any]] = []
        desired_keys: set[Any] = set()
        for key, data_token, style_token, payload in entries:
            if key in desired_keys:
                continue
            desired_keys.add(key)
            deduped.append((key, data_token, style_token, payload))

        removed: list[Any] = []
        for key in list(self._entries):
            if key not in desired_keys:
                self._remove_entry(self._entries.pop(key), remove_fn)
                removed.append(key)

        created: list[Any] = []
        data_updated: list[Any] = []
        style_updated: list[Any] = []
        ordered: dict[Any, TrackedArtist] = {}

        for key, data_token, style_token, payload in deduped:
            entry = self._entries.get(key)
            if entry is None:
                artist, meta = self._unpack_created(create_fn(key, payload))
                entry = TrackedArtist(
                    key=key,
                    artist=artist,
                    data_token=data_token,
                    style_token=style_token,
                    meta=meta,
                )
                self._entries[key] = entry
                update_data_fn(entry, payload)
                update_style_fn(entry, payload)
                created.append(key)
            else:
                if entry.data_token != data_token:
                    update_data_fn(entry, payload)
                    entry.data_token = data_token
                    data_updated.append(key)
                if entry.style_token != style_token:
                    update_style_fn(entry, payload)
                    entry.style_token = style_token
                    style_updated.append(key)
            ordered[key] = entry

        self._entries = ordered
        return PoolSyncResult(
            created=tuple(created),
            data_updated=tuple(data_updated),
            style_updated=tuple(style_updated),
            removed=tuple(removed),
        )

    def clear(self, remove_fn: Callable[[TrackedArtist], None] | None = None) -> None:
        """Remove all tracked artists from their axes and clear the pool."""
        for entry in list(self._entries.values()):
            self._remove_entry(entry, remove_fn)
        self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, key: Any) -> bool:
        return key in self._entries

    def get(self, key: Any, default: Any = None) -> TrackedArtist | None:
        """Return tracked entry for key, or default if absent."""
        return self._entries.get(key, default)

    def keys(self):
        """Return view of tracked entry keys in pool order."""
        return self._entries.keys()

    def values(self):
        """Return view of TrackedArtist entries in pool order."""
        return self._entries.values()

    def items(self):
        """Return view of (key, TrackedArtist) pairs in pool order."""
        return self._entries.items()
