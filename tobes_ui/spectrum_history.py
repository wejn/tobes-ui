"""Container for CapturedSpectrum entries, for the history panel."""

from collections.abc import Callable, Iterator
from typing import Literal

from .captured_spectrum import CapturedSpectrum


class HistoryFullError(Exception):
    """Raised by add() in overflow="reject" mode when nothing can be evicted."""


class SpectrumHistory:
    """Bounded, append-only history of CapturedSpectrum entries with a current-entry cursor.

    - New entries are appended at the end; order never changes.
    - When len exceeds max_size, the oldest *unlocked* entries are evicted.
      The newest entry is never evicted, and locked entries are never evicted.
    - overflow="grow" (default): if nothing is evictable, len may exceed max_size.
      overflow="reject": add() raises HistoryFullError instead, leaving state unchanged.
      (Shrinking max_size and locking can still leave len > max_size in either mode.)
    - Lock state MUST be changed via set_locked(); assigning `entry.locked`
      directly bypasses internal bookkeeping and may leave an entry unevictable.
    - Unlocking an entry may immediately trigger eviction of the oldest unlocked
      entry (not necessarily the one just unlocked) if len > max_size.
    - current_index is -1 if and only if the history is empty.
    - Iterating the history directly is live: do not mutate it mid-iteration.
      Use entries()/filter()/indexed() for snapshots.
    - Complexity: add O(1) amortized plus a C-level list shift on eviction,
      indexing O(1), navigation O(1), set_locked O(1) amortized.
    """

    _REPR_LIMIT = 10

    __slots__ = (
        "_entries",
        "_by_uid",
        "_max_size",
        "_current",
        "_hint",
        "_on_evict",
        "_reject",
    )

    def __init__(
        self,
        max_size: int = 50,
        on_evict: Callable[[CapturedSpectrum], None] | None = None,
        overflow: Literal["grow", "reject"] = "grow",
    ) -> None:
        if max_size < 1:
            raise ValueError("max_size must be >= 1")
        if overflow not in ("grow", "reject"):
            raise ValueError("overflow must be 'grow' or 'reject'")
        self._entries: list[CapturedSpectrum] = []
        self._by_uid: dict[int, CapturedSpectrum] = {}
        self._max_size = max_size
        self._current = -1
        # Invariant: every entry at index < _hint is locked.
        self._hint = 0
        self._on_evict = on_evict
        self._reject = overflow == "reject"

    # ---- container protocol -------------------------------------------------

    def __len__(self) -> int:
        return len(self._entries)

    def __iter__(self) -> Iterator[CapturedSpectrum]:
        return iter(self._entries)

    def __repr__(self) -> str:
        """Debug representation: '>' marks the current entry, [L] a locked one.

        Lists at most the _REPR_LIMIT newest entries. O(min(n, limit)).
        """
        n = len(self._entries)
        start = max(0, n - self._REPR_LIMIT)
        parts = [
            f"{'>' if i == self._current else ''}{e.file_name!r}{'[L]' if e.locked else ''}"
            for i, e in enumerate(self._entries[start:], start)
        ]
        if start:
            parts.insert(0, "...")
        mode = "reject" if self._reject else "grow"
        return (
            f"SpectrumHistory(len={n}, max_size={self._max_size}, "
            f"current={self._current}, overflow={mode!r}, entries=[{', '.join(parts)}])"
        )

    def __getitem__(self, index):
        """Random access. An int returns the entry; a slice returns a new list."""
        return self._entries[index]

    def entries(self) -> list[CapturedSpectrum]:
        """Snapshot of all entries, oldest first. O(n); safe to hold across mutations."""
        return list(self._entries)

    def filter(
        self, predicate: Callable[[CapturedSpectrum], bool]
    ) -> list[CapturedSpectrum]:
        """Snapshot of entries matching predicate, oldest first. O(n)."""
        return [e for e in self._entries if predicate(e)]

    def indexed(
        self, predicate: Callable[[CapturedSpectrum], bool] | None = None
    ) -> list[tuple[int, CapturedSpectrum]]:
        """Snapshot of (index, entry) pairs, optionally filtered. O(n).

        Indices are valid for set_locked()/remove()/current_index only until
        the next mutation.
        """
        if predicate is None:
            return list(enumerate(self._entries))
        return [(i, e) for i, e in enumerate(self._entries) if predicate(e)]

    def get_by_uid(self, uid: int) -> CapturedSpectrum | None:
        """Return entry with given uid, or None if not present. O(1)."""
        return self._by_uid.get(uid)

    def index_of_uid(self, uid: int) -> int | None:
        """Return current index of entry with given uid, or None if not present."""
        entry = self._by_uid.get(uid)
        if entry is None:
            return None
        for i, item in enumerate(self._entries):
            if item.uid == uid:
                return i
        return None  # pragma: no cover

    # ---- configuration ------------------------------------------------------

    @property
    def max_size(self) -> int:
        """Max size of the container."""
        return self._max_size

    @max_size.setter
    def max_size(self, value: int) -> None:
        if value < 1:
            raise ValueError("max_size must be >= 1")
        self._max_size = value
        self._trim()

    # ---- current entry ------------------------------------------------------

    @property
    def current_index(self) -> int:
        """Index of currently selected entry"""
        return self._current

    @current_index.setter
    def current_index(self, index: int) -> None:
        if not 0 <= index < len(self._entries):
            raise IndexError(f"index {index} out of range")
        self._current = index

    @property
    def current(self) -> CapturedSpectrum | None:
        """Currently selected entry"""
        return self._entries[self._current] if self._current >= 0 else None

    def select_next(self) -> bool:
        """Move to the next (newer) entry. Returns False if already at the end."""
        if self._current + 1 < len(self._entries):
            self._current += 1
            return True
        return False

    def select_prev(self) -> bool:
        """Move to the previous (older) entry. Returns False if already at the start."""
        if self._current > 0:
            self._current -= 1
            return True
        return False

    # ---- mutation -----------------------------------------------------------

    def add(self, entry: CapturedSpectrum, select: bool = True) -> int:
        """Append an entry, evict as needed, and return the entry's resulting index.

        Raises HistoryFullError (overflow="reject" only) if the history is at
        capacity and every existing entry is locked.
        """
        if (
            self._reject
            and len(self._entries) >= self._max_size
            and self._oldest_unlocked_index() is None
        ):
            raise HistoryFullError(
                f"history full ({self._max_size}) and all entries are locked"
            )
        self._entries.append(entry)
        self._by_uid[entry.uid] = entry
        if select or self._current < 0:
            self._current = len(self._entries) - 1
        self._trim()
        # The newest entry is never evicted, so it is always the last one.
        return len(self._entries) - 1

    def set_locked(self, index: int, locked: bool) -> None:
        """Set locked property on an entry (to keep bookkeping consistent)."""
        index = self._normalize(index)
        self._entries[index].locked = locked
        if not locked:
            self._hint = min(index, self._hint)
            self._trim()

    def remove(self, index: int, force: bool = False) -> CapturedSpectrum:
        """Explicitly remove an entry. Locked entries require force=True.

        Does not invoke on_evict.
        """
        index = self._normalize(index)
        if self._entries[index].locked and not force:
            raise ValueError("entry is locked")
        return self._remove_at(index)

    # ---- internals ----------------------------------------------------------

    def _normalize(self, index: int) -> int:
        n = len(self._entries)
        if index < 0:
            index += n
        if not 0 <= index < n:
            raise IndexError("index out of range")
        return index

    def _remove_at(self, index: int) -> CapturedSpectrum:
        removed = self._entries.pop(index)
        self._by_uid.pop(removed.uid, None)
        if index < self._current:
            self._current -= 1
        elif index == self._current:
            # Falls onto the next entry, or the new last one; -1 if now empty.
            self._current = min(self._current, len(self._entries) - 1)
        if index < self._hint:
            self._hint -= 1
        return removed

    def _oldest_unlocked_index(self) -> int | None:
        entries = self._entries
        n = len(entries)
        i = self._hint
        while i < n and entries[i].locked:
            i += 1
        self._hint = i
        return i if i < n else None

    def _trim(self) -> None:
        entries = self._entries
        while len(entries) > self._max_size:
            i = self._oldest_unlocked_index()
            if i is None or i == len(entries) - 1:
                break
            removed = self._remove_at(i)
            if self._on_evict is not None:
                self._on_evict(removed)
