"""Container for CapturedSpectrum entries, for the history panel."""

from collections.abc import Callable, Iterator

from .captured_spectrum import CapturedSpectrum


class SpectrumHistory:
    """Bounded, append-only history of CapturedSpectrum entries with a current-entry cursor.

    - New entries are appended at the end; order never changes.
    - When len exceeds max_size, the oldest *unlocked* entries are evicted.
      The newest entry is never evicted, and locked entries are never evicted;
      if nothing is evictable, len may temporarily exceed max_size.
    - Lock state should be changed via set_locked() so unlocking an entry
      immediately trims any excess unlocked entries and returns them.
    - current_index is -1 if and only if the history is empty.
    - Iterating the history directly is live: do not mutate it mid-iteration.
      Use entries()/filter()/indexed() for snapshots.
    """

    _REPR_LIMIT = 10

    __slots__ = ("_entries", "_by_uid", "_max_size", "_current")

    def __init__(self, max_size: int = 50) -> None:
        if max_size < 1:
            raise ValueError("max_size must be >= 1")
        self._entries: list[CapturedSpectrum] = []
        self._by_uid: dict[int, CapturedSpectrum] = {}
        self._max_size = max_size
        self._current = -1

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
        return (
            f"SpectrumHistory(len={n}, max_size={self._max_size}, "
            f"current={self._current}, entries=[{', '.join(parts)}])"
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
        if uid not in self._by_uid:
            return None
        return next(
            (i for i, item in enumerate(self._entries) if item.uid == uid),
            None,
        )

    # ---- configuration ------------------------------------------------------

    @property
    def max_size(self) -> int:
        """Max size of the container."""
        return self._max_size

    @max_size.setter
    def max_size(self, value: int) -> None:
        self.set_max_size(value)

    def set_max_size(self, value: int) -> list[CapturedSpectrum]:
        """Set max size, trim excess unlocked entries, and return evicted entries (oldest first)."""
        if value < 1:
            raise ValueError("max_size must be >= 1")
        self._max_size = value
        return self._trim()

    # ---- current entry ------------------------------------------------------

    @property
    def current_index(self) -> int:
        """Index of currently selected entry."""
        return self._current

    @current_index.setter
    def current_index(self, index: int) -> None:
        if not 0 <= index < len(self._entries):
            raise IndexError(f"index {index} out of range")
        self._current = index

    @property
    def current(self) -> CapturedSpectrum | None:
        """Currently selected entry."""
        return self._entries[self._current] if self._current >= 0 else None

    # ---- mutation -----------------------------------------------------------

    def add(
        self, entry: CapturedSpectrum, select: bool = True
    ) -> list[CapturedSpectrum]:
        """Append an entry, evict as needed, and return evicted entries (oldest first)."""
        self._entries.append(entry)
        self._by_uid[entry.uid] = entry
        if select or self._current < 0:
            self._current = len(self._entries) - 1
        return self._trim()

    def set_locked(self, index: int, locked: bool) -> list[CapturedSpectrum]:
        """Set locked state on an entry and return any evicted entries (oldest first)."""
        index = self._normalize(index)
        self._entries[index].locked = locked
        return self._trim() if not locked else []

    def remove(self, index: int, force: bool = False) -> CapturedSpectrum:
        """Explicitly remove an entry. Locked entries require force=True."""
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
        return removed

    def _trim(self) -> list[CapturedSpectrum]:
        evicted: list[CapturedSpectrum] = []
        while len(self._entries) > self._max_size:
            idx = next(
                (i for i, e in enumerate(self._entries[:-1]) if not e.locked),
                None,
            )
            if idx is None:
                break
            evicted.append(self._remove_at(idx))
        return evicted
