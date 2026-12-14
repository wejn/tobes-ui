"""Tests for SpectrumHistory"""

import random

import pytest

from tobes_ui.captured_spectrum import CapturedSpectrum, LiveCapturedSpectrum
from tobes_ui.spectrum_history import HistoryFullError, SpectrumHistory

# pylint: disable=missing-function-docstring


def make(name: str, locked: bool = False) -> CapturedSpectrum:
    return CapturedSpectrum(
        spectrum=None,
        file_name=name,
        dirty=False,
        visible=True,
        locked=locked,
    )


def names(h: SpectrumHistory) -> list[str]:
    return [e.file_name for e in h]


def fill(h: SpectrumHistory, *specs: str) -> None:
    """'a' = unlocked entry named a, 'A' = locked entry named a."""
    for s in specs:
        h.add(make(s.lower(), locked=s.isupper()))


# ---- basics -----------------------------------------------------------------


def test_empty_state():
    h = SpectrumHistory(3)
    assert len(h) == 0
    assert h.current is None
    assert h.current_index == -1
    assert h.select_next() is False
    assert h.select_prev() is False


def test_invalid_max_size():
    with pytest.raises(ValueError):
        SpectrumHistory(0)
    h = SpectrumHistory(3)
    with pytest.raises(ValueError):
        h.max_size = 0
    with pytest.raises(ValueError):
        SpectrumHistory(3, overflow="nope")  # type: ignore[arg-type]


def test_add_selects_new_entry_and_returns_index():
    h = SpectrumHistory(5)
    assert h.add(make("a")) == 0
    assert h.add(make("b")) == 1
    assert h.current_index == 1
    assert h.current.file_name == "b"


def test_add_without_select_keeps_current():
    h = SpectrumHistory(5)
    fill(h, "a", "b")
    h.current_index = 0
    h.add(make("c"), select=False)
    assert h.current_index == 0


def test_add_without_select_on_empty_still_selects():
    h = SpectrumHistory(5)
    h.add(make("a"), select=False)
    assert h.current_index == 0


def test_navigation_bounds():
    h = SpectrumHistory(5)
    fill(h, "a", "b", "c")
    assert h.select_next() is False
    assert h.select_prev() and h.select_prev()
    assert h.current_index == 0
    assert h.select_prev() is False
    assert h.select_next() is True
    assert h.current_index == 1


def test_current_index_setter_bounds():
    h = SpectrumHistory(5)
    with pytest.raises(IndexError):
        h.current_index = 0
    fill(h, "a")
    with pytest.raises(IndexError):
        h.current_index = 1
    with pytest.raises(IndexError):
        h.current_index = -1


# ---- eviction ---------------------------------------------------------------


def test_evicts_oldest_when_full():
    h = SpectrumHistory(3)
    fill(h, "a", "b", "c", "d")
    assert names(h) == ["b", "c", "d"]
    assert h.current_index == 2


def test_eviction_skips_locked():
    h = SpectrumHistory(3)
    fill(h, "A", "b", "c", "d")
    assert names(h) == ["a", "c", "d"]


def test_eviction_order_preserved_with_interleaved_locks():
    h = SpectrumHistory(4)
    fill(h, "a", "B", "c", "D", "e", "f")
    assert names(h) == ["b", "d", "e", "f"]


def test_max_size_one():
    h = SpectrumHistory(1)
    fill(h, "a", "b")
    assert names(h) == ["b"]
    assert h.current_index == 0


def test_on_evict_called_oldest_first_and_not_on_remove():
    evicted: list[str] = []
    h = SpectrumHistory(2, on_evict=lambda e: evicted.append(e.file_name))
    fill(h, "a", "b", "c", "d")
    assert evicted == ["a", "b"]
    h.remove(0)
    assert evicted == ["a", "b"]


def test_on_evict_exception_leaves_consistent_state():
    def boom(_):
        raise RuntimeError

    h = SpectrumHistory(2, on_evict=boom)
    fill(h, "a", "b")
    with pytest.raises(RuntimeError):
        h.add(make("c"))
    assert names(h) == ["b", "c"]
    assert h.current_index == 1


# ---- full + all locked ------------------------------------------------------


def test_all_locked_grow_mode_evicts_only_previous_unlocked_newest():
    h = SpectrumHistory(3)
    fill(h, "A", "B", "C")
    h.add(make("d"))
    assert names(h) == ["a", "b", "c", "d"]
    h.add(make("e"))
    assert names(h) == ["a", "b", "c", "e"]
    assert h.current_index == 3


def test_all_locked_grow_mode_locked_additions_grow_unbounded():
    h = SpectrumHistory(2)
    fill(h, "A", "B", "C", "D")
    assert len(h) == 4


def test_all_locked_reject_mode_raises_and_preserves_state():
    h = SpectrumHistory(3, overflow="reject")
    fill(h, "A", "B", "C")
    h.current_index = 1
    with pytest.raises(HistoryFullError):
        h.add(make("d"))
    assert names(h) == ["a", "b", "c"]
    assert h.current_index == 1


def test_reject_mode_allows_add_when_something_evictable():
    h = SpectrumHistory(3, overflow="reject")
    fill(h, "A", "b", "C")
    h.add(make("d"))
    assert names(h) == ["a", "c", "d"]


def test_reject_mode_evicts_unlocked_newest_when_rest_locked():
    h = SpectrumHistory(3, overflow="reject")
    fill(h, "A", "B", "c")
    h.add(make("d"))
    assert names(h) == ["a", "b", "d"]


def test_reject_mode_below_capacity_never_raises():
    h = SpectrumHistory(3, overflow="reject")
    fill(h, "A", "B")
    h.add(make("c", locked=True))
    assert len(h) == 3


def test_reject_mode_recovers_after_unlock():
    h = SpectrumHistory(2, overflow="reject")
    fill(h, "A", "B")
    with pytest.raises(HistoryFullError):
        h.add(make("c"))
    h.set_locked(0, False)
    h.add(make("c"))
    assert names(h) == ["b", "c"]


# ---- current index tracking -------------------------------------------------


def test_current_shifts_down_when_older_entry_evicted():
    h = SpectrumHistory(3)
    fill(h, "a", "b", "c")
    h.current_index = 2
    h.add(make("d"), select=False)
    assert h.current.file_name == "c"


def test_current_evicted_falls_onto_next_entry():
    h = SpectrumHistory(3)
    fill(h, "a", "b", "c")
    h.current_index = 0
    h.add(make("d"), select=False)
    assert names(h) == ["b", "c", "d"]
    assert h.current_index == 0
    assert h.current.file_name == "b"


def test_remove_before_current_shifts_current():
    h = SpectrumHistory(5)
    fill(h, "a", "b", "c")
    h.remove(0)
    assert h.current.file_name == "c"


def test_remove_current_in_middle_selects_next():
    h = SpectrumHistory(5)
    fill(h, "a", "b", "c")
    h.current_index = 1
    h.remove(1)
    assert h.current.file_name == "c"


def test_remove_current_at_end_selects_new_last():
    h = SpectrumHistory(5)
    fill(h, "a", "b", "c")
    h.remove(2)
    assert h.current.file_name == "b"


def test_remove_after_current_leaves_current():
    h = SpectrumHistory(5)
    fill(h, "a", "b", "c")
    h.current_index = 0
    h.remove(2)
    assert h.current.file_name == "a"


def test_remove_last_remaining_resets_to_empty():
    h = SpectrumHistory(5)
    fill(h, "a")
    h.remove(0)
    assert h.current_index == -1
    assert h.current is None
    h.add(make("b"))
    assert h.current_index == 0


# ---- remove / set_locked ----------------------------------------------------


def test_remove_locked_requires_force():
    h = SpectrumHistory(5)
    fill(h, "A", "b")
    with pytest.raises(ValueError):
        h.remove(0)
    assert h.remove(0, force=True).file_name == "a"
    assert names(h) == ["b"]


def test_negative_indices():
    h = SpectrumHistory(5)
    fill(h, "a", "b", "c")
    h.set_locked(-1, True)
    assert h[2].locked
    assert h.remove(-2).file_name == "b"
    assert names(h) == ["a", "c"]


def test_index_out_of_range():
    h = SpectrumHistory(5)
    with pytest.raises(IndexError):
        h.set_locked(0, True)
    with pytest.raises(IndexError):
        h.remove(0)
    fill(h, "a")
    with pytest.raises(IndexError):
        h.remove(1)
    with pytest.raises(IndexError):
        h.remove(-2)


def test_lock_prevents_eviction():
    h = SpectrumHistory(2)
    fill(h, "a", "b")
    h.set_locked(0, True)
    h.add(make("c"))
    assert names(h) == ["a", "c"]


def test_unlock_below_scan_hint_makes_entry_evictable_again():
    # Regression guard for the internal "oldest unlocked" hint.
    h = SpectrumHistory(3)
    fill(h, "A", "B", "c")
    h.add(make("d"))  # scan advances hint past the locked prefix
    assert names(h) == ["a", "b", "d"]
    h.set_locked(0, False)  # len == max_size, so no trim yet
    assert names(h) == ["a", "b", "d"]
    h.add(make("e"))
    assert names(h) == ["b", "d", "e"]


def test_unlock_triggers_trim_when_over_limit():
    h = SpectrumHistory(2)
    fill(h, "A", "B", "c")
    assert len(h) == 3
    h.set_locked(0, False)
    assert names(h) == ["b", "c"]


def test_unlock_does_not_evict_newest():
    h = SpectrumHistory(1)
    fill(h, "A", "b")
    assert names(h) == ["a", "b"]
    h.set_locked(0, False)
    assert names(h) == ["b"]


def test_remove_locked_prefix_entry_keeps_hint_valid():
    h = SpectrumHistory(3)
    fill(h, "A", "B", "c", "d")  # hint now past the locked prefix
    h.remove(0, force=True)
    h.set_locked(0, False)  # old "b", now at index 0
    h.add(make("e"))
    h.add(make("f"))
    assert "b" not in names(h)
    assert len(h) <= 3


# ---- max_size changes -------------------------------------------------------


def test_shrinking_max_size_evicts_multiple():
    h = SpectrumHistory(5)
    fill(h, "a", "b", "c", "d", "e")
    h.max_size = 2
    assert names(h) == ["d", "e"]
    assert h.current_index == 1


def test_shrinking_max_size_respects_locks():
    h = SpectrumHistory(5)
    fill(h, "A", "b", "C", "d", "e")
    h.max_size = 2
    assert names(h) == ["a", "c", "e"]


def test_growing_max_size_is_noop():
    h = SpectrumHistory(2)
    fill(h, "a", "b")
    h.max_size = 10
    assert names(h) == ["a", "b"]


# ---- random access / snapshots / filtering ----------------------------------


def test_getitem_int_negative_and_slice():
    h = SpectrumHistory(5)
    fill(h, "a", "b", "c")
    assert h[0].file_name == "a"
    assert h[-1].file_name == "c"
    sl = h[1:]
    assert isinstance(sl, list)
    assert [e.file_name for e in sl] == ["b", "c"]
    with pytest.raises(IndexError):
        h[3]  # pylint: disable=pointless-statement


def test_entries_is_a_copy():
    h = SpectrumHistory(5)
    fill(h, "a", "b")
    snap = h.entries()
    assert [e.file_name for e in snap] == ["a", "b"]
    snap.clear()
    assert names(h) == ["a", "b"]
    assert not SpectrumHistory(3).entries()


def test_entries_snapshot_survives_mutation():
    h = SpectrumHistory(2)
    fill(h, "a", "b")
    snap = h.entries()
    h.add(make("c"))
    assert [e.file_name for e in snap] == ["a", "b"]
    assert names(h) == ["b", "c"]


def test_filter_preserves_order_and_applies_predicate():
    h = SpectrumHistory(10)
    fill(h, "A", "b", "C", "d", "E")
    assert [e.file_name for e in h.filter(lambda e: e.locked)] == ["a", "c", "e"]
    assert [e.file_name for e in h.filter(lambda e: not e.locked)] == ["b", "d"]
    assert h.filter(lambda e: False) == []
    assert SpectrumHistory(3).filter(lambda e: True) == []


def test_filter_tracks_visibility_changes():
    h = SpectrumHistory(5)
    fill(h, "a", "b", "c")
    h[1].visible = False
    assert [e.file_name for e in h.filter(lambda e: e.visible)] == ["a", "c"]


def test_indexed_pairs_are_usable_indices():
    h = SpectrumHistory(10)
    fill(h, "a", "b", "c", "d")
    pairs = h.indexed(lambda e: e.file_name in ("b", "d"))
    assert [(i, e.file_name) for i, e in pairs] == [(1, "b"), (3, "d")]
    for i, _ in pairs:
        h.set_locked(i, True)
    assert [e.file_name for e in h.filter(lambda e: e.locked)] == ["b", "d"]
    assert [i for i, _ in h.indexed()] == [0, 1, 2, 3]
    assert SpectrumHistory(3).indexed() == []


def test_indexed_reflects_post_eviction_indices():
    h = SpectrumHistory(2)
    fill(h, "a", "b", "c")
    assert [(i, e.file_name) for i, e in h.indexed()] == [(0, "b"), (1, "c")]


def test_repr_empty():
    assert repr(SpectrumHistory(3)) == (
        "SpectrumHistory(len=0, max_size=3, current=-1, overflow='grow', entries=[])"
    )


def test_repr_marks_current_and_locked():
    h = SpectrumHistory(5, overflow="reject")
    fill(h, "a", "B", "c")
    h.current_index = 1
    assert repr(h) == (
        "SpectrumHistory(len=3, max_size=5, current=1, overflow='reject', "
        "entries=['a', >'b'[L], 'c'])"
    )


def test_repr_truncates_to_newest_and_str_matches():
    h = SpectrumHistory(100)
    for i in range(25):
        h.add(make(f"e{i}"))
    r = repr(h)
    assert r.startswith("SpectrumHistory(len=25,")
    assert "entries=[..., 'e15'," in r
    assert "'e14'" not in r
    assert r.endswith(">'e24'])")
    assert str(h) == r


def test_repr_quotes_awkward_file_names():
    h = SpectrumHistory(3)
    h.add(make("a, b"))
    assert "'a, b'" in repr(h)


# ---- model-based randomized test --------------------------------------------


class _Ref:
    """Naive O(n) reference implementation (grow mode)."""

    def __init__(self, max_size: int) -> None:
        self.e: list[CapturedSpectrum] = []
        self.max = max_size
        self.cur = -1

    def rm(self, i: int) -> None:
        self.e.pop(i)
        if i < self.cur:
            self.cur -= 1
        elif i == self.cur:
            self.cur = min(self.cur, len(self.e) - 1)

    def trim(self) -> None:
        while len(self.e) > self.max:
            i = next((k for k, x in enumerate(self.e) if not x.locked), None)
            if i is None or i == len(self.e) - 1:
                break
            self.rm(i)


@pytest.mark.parametrize("seed", range(200))
def test_matches_reference_model(seed: int):
    rng = random.Random(seed)
    max_size = rng.randint(1, 6)
    h = SpectrumHistory(max_size)
    ref = _Ref(max_size)
    counter = 0

    for _ in range(200):
        op = rng.choice(["add", "add", "lock", "unlock", "remove", "force", "max", "nav"])
        if op == "add":
            counter += 1
            entry = make(f"e{counter}", locked=rng.random() < 0.4)
            select = rng.random() < 0.7
            h.add(entry, select=select)
            ref.e.append(entry)
            if select or ref.cur < 0:
                ref.cur = len(ref.e) - 1
            ref.trim()
        elif op in ("lock", "unlock") and ref.e:
            i = rng.randrange(len(ref.e))
            locked = op == "lock"
            h.set_locked(i, locked)
            if not locked:
                ref.trim()
        elif op in ("remove", "force") and ref.e:
            i = rng.randrange(len(ref.e))
            force = op == "force"
            if ref.e[i].locked and not force:
                with pytest.raises(ValueError):
                    h.remove(i)
            else:
                h.remove(i, force=force)
                ref.rm(i)
        elif op == "max":
            m = rng.randint(1, 6)
            h.max_size = m
            ref.max = m
            ref.trim()
        elif op == "nav" and ref.e:
            i = rng.randrange(len(ref.e))
            h.current_index = i
            ref.cur = i

        assert len(h) == len(ref.e)
        assert all(a is b for a, b in zip(h, ref.e))
        assert h.current_index == ref.cur
        assert (h.current_index == -1) == (len(h) == 0)
        for idx, entry in enumerate(ref.e):
            assert h.get_by_uid(entry.uid) is entry
            assert h.index_of_uid(entry.uid) == idx


# ---- uid & lookup -----------------------------------------------------------


def test_captured_spectrum_uid_is_monotonic_and_unique():
    c1 = CapturedSpectrum()
    c2 = CapturedSpectrum(file_name="x.json", visible=True)
    live = LiveCapturedSpectrum(locked=True, visible=False, spectrum_callable=lambda: None)
    c3 = CapturedSpectrum()

    assert isinstance(c1.uid, int)
    assert isinstance(live.uid, int)
    assert c1.uid < c2.uid < live.uid < c3.uid
    assert live.live is True
    assert c1.live is False


def test_history_uid_lookup_across_add_remove_and_evict():
    h = SpectrumHistory(2)
    a, b, c = make("a"), make("b"), make("c")
    assert h.get_by_uid(a.uid) is None
    assert h.index_of_uid(a.uid) is None

    h.add(a)
    h.add(b)
    assert h.get_by_uid(a.uid) is a
    assert h.get_by_uid(b.uid) is b
    assert h.index_of_uid(a.uid) == 0
    assert h.index_of_uid(b.uid) == 1

    # Adding c evicts a
    h.add(c)
    assert h.get_by_uid(a.uid) is None
    assert h.index_of_uid(a.uid) is None
    assert h.get_by_uid(b.uid) is b
    assert h.index_of_uid(b.uid) == 0
    assert h.index_of_uid(c.uid) == 1

    # Removing b updates c's index
    h.remove(0)
    assert h.get_by_uid(b.uid) is None
    assert h.index_of_uid(b.uid) is None
    assert h.get_by_uid(c.uid) is c
    assert h.index_of_uid(c.uid) == 0
