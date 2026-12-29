"""Pure-Python (non-Tk) session state model for the plot window."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Literal

from .captured_spectrum import CapturedSpectrum, LiveCapturedSpectrum
from .spectrometer import Spectrum
from .spectrum_history import SpectrumHistory

ToggleMode = Literal['set', 'toggle', 'unset']
_VALID_MODES = ('set', 'toggle', 'unset')


@dataclass(frozen=True)
class StateChange:  # pylint: disable=too-many-instance-attributes
    """Structured delta describing how PlotState changed during an operation."""

    live_added: bool = False
    added: tuple[CapturedSpectrum, ...] = ()
    removed: tuple[CapturedSpectrum, ...] = ()
    updated: tuple[CapturedSpectrum, ...] = ()
    current_changed: bool = False
    reference_changed: bool = False
    dark_changed: bool = False
    redraw: bool = False
    reason: str | None = None

    @property
    def ok(self) -> bool:
        """True when the requested operation was accepted (no rejection reason)."""
        return self.reason is None


def _apply_toggle(current: bool, mode: ToggleMode) -> bool:
    if mode == 'set':
        return True
    if mode == 'unset':
        return False
    if mode == 'toggle':
        return not current
    raise ValueError(f"invalid mode: {mode!r}")


class PlotState:  # pylint: disable=too-many-public-methods,too-many-instance-attributes
    """Single source of truth for plot history, live capture, and selection.

    All mutations return a :class:`StateChange` delta so the UI can apply
    Treeview and graph updates cleanly after each state transition finishes.
    """

    def __init__(self, history_size: int = 50, auto_capture: bool = True) -> None:
        self._history = SpectrumHistory(history_size)
        self._live_data: Spectrum | None = None
        self._live_item = LiveCapturedSpectrum(
            locked=True,
            visible=False,
            spectrum_callable=self._get_live_data,
        )
        self._live_registered = False
        self._auto_capture = auto_capture
        self._current: CapturedSpectrum | None = None
        self._reference_uid: int | None = None
        self._dark_uid: int | None = None

    # ---- read-only queries --------------------------------------------------

    @property
    def history(self) -> SpectrumHistory:
        """Underlying bounded history container."""
        return self._history

    @property
    def history_size(self) -> int:
        """Configured maximum number of unlocked entries retained in history."""
        return self._history.max_size

    @property
    def dirty_count(self) -> int:
        """Number of unsaved (dirty) entries currently stored in history."""
        return sum(1 for entry in self._history.entries() if entry.dirty)

    @property
    def live_item(self) -> LiveCapturedSpectrum:
        """Live capture wrapper entry."""
        return self._live_item

    @property
    def live_spectrum(self) -> Spectrum | None:
        """Most recently acquired live spectrum, if any."""
        return self._live_data

    @property
    def has_live(self) -> bool:
        """Whether a live spectrum is currently available."""
        return self._live_data is not None

    @property
    def live_registered(self) -> bool:
        """Whether the live capture row has been registered in the history list."""
        return self._live_registered

    @property
    def current(self) -> CapturedSpectrum | None:
        """Currently active entry (live, history item, or None)."""
        return self._current

    @property
    def current_spectrum(self) -> Spectrum | None:
        """Spectrum of the currently active entry, or None."""
        return self._current.spectrum if self._current is not None else None

    @property
    def reference_uid(self) -> int | None:
        """UID of the designated reference entry, or None."""
        return self._reference_uid

    def _resolve_role_item(self, uid: int | None) -> CapturedSpectrum | None:
        if uid is None:
            return None
        item = self.get_item(uid)
        if item is None:
            return None
        if item.live and not self.has_live:
            return None
        return item

    @property
    def reference(self) -> CapturedSpectrum | None:
        """Designated reference entry if available and backed by live data when live."""
        return self._resolve_role_item(self._reference_uid)

    @property
    def reference_spectrum(self) -> Spectrum | None:
        """Spectrum of the designated reference entry, or None."""
        ref = self.reference
        return ref.spectrum if ref is not None else None

    def is_reference(self, uid: int) -> bool:
        """Return True if uid is currently designated as the reference spectrum."""
        return self._reference_uid is not None and self._reference_uid == uid

    @property
    def dark_uid(self) -> int | None:
        """UID of the designated dark entry, or None."""
        return self._dark_uid

    @property
    def dark(self) -> CapturedSpectrum | None:
        """Designated dark entry if available and backed by live data when live."""
        return self._resolve_role_item(self._dark_uid)

    @property
    def dark_spectrum(self) -> Spectrum | None:
        """Spectrum of the designated dark entry, or None."""
        dark = self.dark
        return dark.spectrum if dark is not None else None

    def is_dark(self, uid: int) -> bool:
        """Return True if uid is currently designated as the dark spectrum."""
        return self._dark_uid is not None and self._dark_uid == uid

    @property
    def is_live_current(self) -> bool:
        """Whether the live spectrum is currently active."""
        return self._current is not None and self._current.live

    @property
    def auto_capture(self) -> bool:
        """Whether newly acquired live spectra are automatically added to history."""
        return self._auto_capture

    @auto_capture.setter
    def auto_capture(self, value: bool) -> None:
        self._auto_capture = bool(value)

    @property
    def history_label(self) -> str:
        """Formatted status text for the bottom-bar history counter."""
        count = len(self._history)
        if self._current is None:
            return f'none (-)/{count}'
        if self._current.live:
            return f'live (-)/{count}'
        label = f'hist {self._history.current_index + 1}/{count}'
        if self.has_live:
            label += '+L'
        return label

    def get_item(self, uid: int) -> CapturedSpectrum | None:
        """Return item matching uid (live or history), or None. O(1)."""
        if uid == self._live_item.uid:
            if self._live_registered or self.has_live:
                return self._live_item
            return None
        return self._history.get_by_uid(uid)

    def resolve_uids(
        self,
        uids: int | Iterable[int] | Literal['current', 'all'],
        *,
        allow_all: bool = False,
        allow_current_live: bool = False,
    ) -> list[int]:
        """Resolve a UID specification ('current', 'all', int, or iterable) to UIDs."""
        if isinstance(uids, str):
            result: list[int] = []
            if uids == 'current' and self._current is not None:
                if allow_current_live or not self._current.live:
                    result = [self._current.uid]
            elif uids == 'all' and allow_all:
                result = [e.uid for e in self._history.entries()]
            return result
        if isinstance(uids, int):
            return [uids]
        return list(uids)

    def additional_visible_items(self) -> list[CapturedSpectrum]:
        """Return visible overlay items excluding the currently active item.

        Includes the live spectrum at index 0 when it is visible, has data,
        and is not the currently active item.
        """
        if self._current is None:
            return []

        current_uid = self._current.uid
        items = self._history.filter(
            predicate=lambda e: e.visible and e.uid != current_uid
        )
        if (
            self._live_item.visible
            and self._live_item.spectrum is not None
            and self._live_item.uid != current_uid
        ):
            items.insert(0, self._live_item)
        return items

    # ---- mutations ----------------------------------------------------------

    def add_loaded(
        self,
        file_name: str | None,
        spectrum: Spectrum,
        *,
        select: bool = True,
        dirty: bool = False,
        locked: bool = True,
    ) -> StateChange:
        """Add a single spectrum entry to history."""
        entry = CapturedSpectrum(
            spectrum=spectrum,
            file_name=file_name,
            dirty=dirty,
            visible=True,
            locked=locked,
        )
        return self._add_entries([entry], select_last=select)

    def add_loaded_many(
        self,
        items: Iterable[tuple[str | None, Spectrum]],
        *,
        select_last: bool = True,
        dirty: bool = False,
        locked: bool = True,
    ) -> StateChange:
        """Add multiple spectrum entries to history in a single state transition."""
        entries = [
            CapturedSpectrum(
                spectrum=spectrum,
                file_name=file_name,
                dirty=dirty,
                visible=True,
                locked=locked,
            )
            for file_name, spectrum in items
        ]
        if not entries:
            return StateChange()
        return self._add_entries(entries, select_last=select_last)

    def record_live(self, spectrum: Spectrum) -> StateChange:
        """Record a newly acquired usable live spectrum."""
        self._live_data = spectrum
        self._live_item.file_name = None
        live_added = not self._live_registered
        self._live_registered = True

        if self._auto_capture:
            live_changed = self._live_item.dirty
            self._live_item.dirty = False
            entry = CapturedSpectrum(
                spectrum=spectrum,
                file_name=None,
                dirty=True,
                visible=True,
                locked=False,
            )
            delta = self._add_entries([entry], select_last=True)
            updated = list(delta.updated)
            if not live_added and live_changed:
                updated.insert(0, self._live_item)
            return StateChange(
                live_added=live_added,
                added=delta.added,
                removed=delta.removed,
                updated=tuple(updated),
                current_changed=delta.current_changed,
                reference_changed=delta.reference_changed,
                dark_changed=delta.dark_changed,
                redraw=True,
            )

        live_changed = not self._live_item.dirty
        self._live_item.dirty = True
        updated_live: list[CapturedSpectrum] = []
        current_changed = self._select_resolved(None, updated_live)
        if live_added:
            updated_live.clear()
        elif live_changed and self._live_item not in updated_live:
            updated_live.insert(0, self._live_item)
        return StateChange(
            live_added=live_added,
            updated=tuple(updated_live),
            current_changed=current_changed,
            redraw=True,
        )

    def set_live_spectrum(self, spectrum: Spectrum | None) -> StateChange:
        """Update the live spectrum in place (e.g. after sampling/smoothing changes)."""
        prev = self._live_data
        if (
            spectrum is not None
            and spectrum.name is None
            and prev is not None
            and prev.name is not None
        ):
            spectrum = replace(spectrum, name=prev.name)

        self._live_data = spectrum

        updated: list[CapturedSpectrum] = []
        reference_changed = False
        dark_changed = False
        role_redraw = False
        if spectrum is None:
            self._live_item.file_name = None
            if self._live_item.dirty:
                self._live_item.dirty = False
                if self._live_registered:
                    updated.append(self._live_item)
            if self._reference_uid == self._live_item.uid:
                self._reference_uid = None
                reference_changed = True
            if self._dark_uid == self._live_item.uid:
                self._dark_uid = None
                dark_changed = True
            if reference_changed or dark_changed:
                if self._live_registered and self._live_item not in updated:
                    updated.append(self._live_item)
                role_redraw = self._current is not None
        elif prev is not None and spectrum is not prev:
            self._live_item.file_name = None
            if not self._live_item.dirty:
                self._live_item.dirty = True
                if self._live_registered:
                    updated.append(self._live_item)
            if self._live_item.uid in (self._reference_uid, self._dark_uid):
                role_redraw = self._current is not None

        redraw = self.is_live_current or self._live_item.visible or role_redraw
        return StateChange(
            updated=tuple(updated),
            reference_changed=reference_changed,
            dark_changed=dark_changed,
            redraw=redraw,
        )

    def snapshot_live(self) -> StateChange:
        """Snapshot the live spectrum into history without changing selection."""
        if self._auto_capture:
            return StateChange(reason='auto_capture_on')
        if not self.has_live:
            return StateChange(reason='no_live')

        entry = CapturedSpectrum(
            spectrum=self._live_data,
            file_name=None,
            dirty=True,
            visible=True,
            locked=False,
        )
        delta = self._add_entries([entry], select_last=False)
        updated = list(delta.updated)
        if self._live_registered and self._live_item.dirty:
            self._live_item.dirty = False
            if all(e.uid != self._live_item.uid for e in updated):
                updated.append(self._live_item)
        return StateChange(
            added=delta.added,
            removed=delta.removed,
            updated=tuple(updated),
            current_changed=delta.current_changed,
            reference_changed=delta.reference_changed,
            redraw=delta.redraw,
        )

    def show_live(self) -> StateChange:
        """Select the live spectrum as current."""
        if not self.has_live:
            return StateChange(reason='no_live')
        updated: list[CapturedSpectrum] = []
        current_changed = self._select_resolved(None, updated)
        return StateChange(
            updated=tuple(updated),
            current_changed=current_changed,
            redraw=current_changed or bool(updated),
        )

    def select_uid(self, uid: int) -> StateChange:
        """Select the entry with the given UID as current."""
        if uid == self._live_item.uid:
            return self.show_live()

        idx = self._history.index_of_uid(uid)
        if idx is None:
            return StateChange(reason='not_found')

        updated: list[CapturedSpectrum] = []
        current_changed = self._select_resolved(idx, updated)
        return StateChange(
            updated=tuple(updated),
            current_changed=current_changed,
            redraw=current_changed or bool(updated),
        )

    def move_history(
        self,
        relative: int | None = None,
        absolute: int | None = None,
    ) -> StateChange:
        """Move selection in history by relative offset or to an absolute index."""
        if relative is None and absolute is None:
            return StateChange(reason='no_move')

        if self.is_live_current and relative is not None:
            relative = 0

        count = len(self._history)
        if relative is not None:
            target = self._history.current_index + relative
            direction_up = relative >= 0
        else:
            assert absolute is not None
            target = absolute if absolute >= 0 else count + absolute
            direction_up = absolute >= 0

        if not 0 <= target < count:
            return StateChange()

        new_idx = self._resolve_visible_target(target, direction_up=direction_up)
        updated: list[CapturedSpectrum] = []
        current_changed = self._select_resolved(new_idx, updated)
        return StateChange(
            updated=tuple(updated),
            current_changed=current_changed,
            redraw=current_changed or bool(updated),
        )

    def set_visibility(
        self,
        uids: int | Iterable[int],
        mode: ToggleMode = 'toggle',
    ) -> StateChange:
        """Change visibility of the given UIDs, never hiding the current entry."""
        if mode not in _VALID_MODES:
            raise ValueError(f"invalid mode: {mode!r}")

        uid_list = [uids] if isinstance(uids, int) else list(dict.fromkeys(uids))
        current_uid = self._current.uid if self._current is not None else None

        updated: list[CapturedSpectrum] = []
        for uid in uid_list:
            if uid == current_uid:
                continue
            item = self.get_item(uid)
            if item is None:
                continue
            new_visible = _apply_toggle(item.visible, mode)
            if new_visible != item.visible:
                item.visible = new_visible
                updated.append(item)

        redraw = any(not item.live or self.has_live for item in updated)
        return StateChange(updated=tuple(updated), redraw=redraw)

    def _clear_role(self, role: Literal['reference', 'dark']) -> StateChange:
        attr = '_reference_uid' if role == 'reference' else '_dark_uid'
        uid = getattr(self, attr)
        if uid is None:
            return StateChange()
        prev = self.get_item(uid)
        setattr(self, attr, None)
        return StateChange(
            updated=(prev,) if prev is not None else (),
            reference_changed=(role == 'reference'),
            dark_changed=(role == 'dark'),
            redraw=self._current is not None,
        )

    def _clear_current_reference(self) -> StateChange:
        return self._clear_role('reference')

    def _clear_current_dark(self) -> StateChange:
        return self._clear_role('dark')

    def _set_role(
        self,
        role: Literal['reference', 'dark'],
        uid: int | None,
        mode: ToggleMode = 'toggle',
    ) -> StateChange:
        if mode not in _VALID_MODES:
            raise ValueError(f"invalid mode: {mode!r}")

        if uid is None:
            return (
                self._clear_role(role)
                if mode in ('unset', 'toggle')
                else StateChange()
            )

        item = self.get_item(uid)
        if item is None or item.spectrum is None:
            return StateChange(reason='not_found')

        attr = '_reference_uid' if role == 'reference' else '_dark_uid'
        other_attr = '_dark_uid' if role == 'reference' else '_reference_uid'
        cur_uid = getattr(self, attr)
        new_active = _apply_toggle(cur_uid == uid, mode)
        if not new_active:
            return self._clear_role(role) if cur_uid == uid else StateChange()

        if cur_uid == uid:
            return StateChange()

        updated: list[CapturedSpectrum] = []
        if cur_uid is not None:
            prev = self.get_item(cur_uid)
            if prev is not None:
                updated.append(prev)
        other_cleared = getattr(self, other_attr) == uid
        if other_cleared:
            setattr(self, other_attr, None)
        setattr(self, attr, uid)
        updated.append(item)
        return StateChange(
            updated=tuple(updated),
            reference_changed=(role == 'reference') or other_cleared,
            dark_changed=(role == 'dark') or other_cleared,
            redraw=self._current is not None,
        )

    def set_reference(
        self,
        uid: int | None,
        mode: ToggleMode = 'toggle',
    ) -> StateChange:
        """Designate or clear the reference spectrum entry."""
        return self._set_role('reference', uid, mode)

    def set_dark(
        self,
        uid: int | None,
        mode: ToggleMode = 'toggle',
    ) -> StateChange:
        """Designate or clear the dark spectrum entry."""
        return self._set_role('dark', uid, mode)

    def _removal_change(
        self,
        removed: tuple[CapturedSpectrum, ...],
        updated: list[CapturedSpectrum],
        current_changed: bool,
        prev_current: CapturedSpectrum | None,
    ) -> StateChange:
        ref_cleared, dark_cleared = self._clear_roles_if_removed(removed)
        has_display = self._current is not None or prev_current is not None
        redraw = (
            current_changed
            or any(e.visible for e in removed)
            or ((ref_cleared or dark_cleared) and has_display)
        )
        return StateChange(
            removed=removed,
            updated=tuple(updated),
            current_changed=current_changed,
            reference_changed=ref_cleared,
            dark_changed=dark_cleared,
            redraw=redraw,
        )

    def set_history_size(self, value: int) -> StateChange:
        """Resize history capacity, returning evicted entries and any selection updates."""
        prev_current = self._current
        evicted = self._history.set_max_size(value)
        if not evicted:
            return StateChange()

        evicted_uids = {e.uid for e in evicted}
        updated: list[CapturedSpectrum] = []
        current_changed = False
        if self._current is not None and self._current.uid in evicted_uids:
            current_changed = self._fallback_after_removal(updated)
        return self._removal_change(tuple(evicted), updated, current_changed, prev_current)

    def set_locked(
        self,
        uids: int | Iterable[int],
        mode: ToggleMode = 'toggle',
    ) -> StateChange:
        """Change lock state of history entries (ignoring live and unknown UIDs)."""
        if mode not in _VALID_MODES:
            raise ValueError(f"invalid mode: {mode!r}")

        prev_current = self._current
        touched: list[CapturedSpectrum] = []
        evicted_all: list[CapturedSpectrum] = []

        for uid in [uids] if isinstance(uids, int) else list(dict.fromkeys(uids)):
            if uid == self._live_item.uid:
                continue
            idx = self._history.index_of_uid(uid)
            if idx is None:
                continue
            entry = self._history[idx]
            new_locked = _apply_toggle(entry.locked, mode)
            if new_locked != entry.locked:
                touched.append(entry)
                evicted_all.extend(self._history.set_locked(idx, new_locked))

        evicted_uids = {e.uid for e in evicted_all}
        updated = [e for e in touched if e.uid not in evicted_uids]
        current_changed = (
            self._fallback_after_removal(updated)
            if (self._current is not None and self._current.uid in evicted_uids)
            else False
        )
        return self._removal_change(tuple(evicted_all), updated, current_changed, prev_current)

    def delete(
        self,
        uids: int | Iterable[int] | Literal['current', 'all'],
    ) -> StateChange:
        """Delete matching history entries (live capture is never deleted)."""
        target_uids = self.resolve_uids(uids, allow_all=True, allow_current_live=False)
        if not target_uids:
            return StateChange(reason='nothing_to_delete')

        uid_set = set(target_uids)
        matched = self._history.indexed(predicate=lambda e: e.uid in uid_set)
        if not matched:
            return StateChange(reason='nothing_to_delete')

        prev_current = self._current
        for idx, _entry in reversed(matched):
            self._history.remove(idx, force=True)

        removed = tuple(entry for _idx, entry in matched)
        updated: list[CapturedSpectrum] = []
        current_changed = False
        if not self.is_live_current and (
            self._current is None or self._current.uid in {e.uid for e in removed}
        ):
            current_changed = self._fallback_after_removal(updated)
        return self._removal_change(removed, updated, current_changed, prev_current)

    def rename(self, uid: int, new_name: str) -> StateChange:
        """Rename the spectrum for uid and mark it dirty."""
        item = self.get_item(uid)
        if item is None or item.spectrum is None:
            return StateChange(reason='not_found')

        renamed = replace(item.spectrum, name=new_name)
        if item.live:
            self._live_data = renamed
        else:
            item.spectrum = renamed
        item.dirty = True
        redraw = item.visible or (
            uid in (self._reference_uid, self._dark_uid) and self._current is not None
        )
        return StateChange(updated=(item,), redraw=redraw)

    def mark_saved(self, uid: int, file_name: str | None = None) -> StateChange:
        """Clear dirty flag (and optionally update file_name) after saving."""
        item = self.get_item(uid)
        if item is None:
            return StateChange(reason='not_found')

        if file_name is not None:
            item.file_name = file_name
        item.dirty = False
        return StateChange(updated=(item,), redraw=False)

    # ---- internals ----------------------------------------------------------

    def _get_live_data(self) -> Spectrum | None:
        return self._live_data

    def _clear_roles_if_removed(
        self, removed: Iterable[CapturedSpectrum]
    ) -> tuple[bool, bool]:
        if self._reference_uid is None and self._dark_uid is None:
            return False, False
        removed_uids = {entry.uid for entry in removed}
        ref_cleared = self._reference_uid in removed_uids
        dark_cleared = self._dark_uid in removed_uids
        if ref_cleared:
            self._reference_uid = None
        if dark_cleared:
            self._dark_uid = None
        return ref_cleared, dark_cleared

    def _add_entries(
        self,
        entries: list[CapturedSpectrum],
        *,
        select_last: bool,
    ) -> StateChange:
        prev_current = self._current
        added: list[CapturedSpectrum] = []
        evicted_all: list[CapturedSpectrum] = []

        for entry in entries:
            evicted_all.extend(self._history.add(entry, select=False))
            added.append(entry)

        evicted_uids = {e.uid for e in evicted_all}
        net_added = tuple(e for e in added if e.uid not in evicted_uids)
        net_removed = tuple(
            e for e in evicted_all if e.uid not in {a.uid for a in added}
        )

        updated: list[CapturedSpectrum] = []
        if select_last and len(self._history) > 0:
            current_changed = self._select_resolved(len(self._history) - 1, updated)
        elif prev_current is not None and prev_current.uid in evicted_uids:
            current_changed = self._fallback_after_removal(updated)
        else:
            current_changed = False

        ref_cleared, dark_cleared = self._clear_roles_if_removed(net_removed)
        redraw = current_changed or (
            (self._current is not None or prev_current is not None)
            and (
                any(e.visible for e in net_added)
                or any(e.visible for e in net_removed)
                or bool(updated)
                or ref_cleared
                or dark_cleared
            )
        )
        return StateChange(
            added=net_added,
            removed=net_removed,
            updated=tuple(updated),
            current_changed=current_changed,
            reference_changed=ref_cleared,
            dark_changed=dark_cleared,
            redraw=redraw,
        )

    def _resolve_visible_target(self, target: int, *, direction_up: bool) -> int | None:
        visible = self._history.indexed(predicate=lambda e: e.visible)
        if direction_up:
            new_idx = next((i for i, _e in visible if i >= target), None)
        else:
            new_idx = next((i for i, _e in reversed(visible) if i <= target), None)
        if new_idx is None and visible:
            new_idx = visible[-1][0]
        return new_idx

    def _select_resolved(
        self,
        history_index: int | None,
        updated: list[CapturedSpectrum],
    ) -> bool:
        prev_current = self._current
        if history_index is None:
            self._current = self._live_item if self.has_live else None
        else:
            self._history.current_index = history_index
            self._current = self._history.current

        if self._current is not None and not self._current.visible:
            self._current.visible = True
            if all(e.uid != self._current.uid for e in updated):
                updated.append(self._current)

        return self._current is not prev_current

    def _fallback_after_removal(self, updated: list[CapturedSpectrum]) -> bool:
        if len(self._history) == 0:
            return self._select_resolved(None, updated)
        new_idx = self._resolve_visible_target(
            self._history.current_index, direction_up=True
        )
        return self._select_resolved(new_idx, updated)
