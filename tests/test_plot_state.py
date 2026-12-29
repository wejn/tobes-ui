"""Headless unit tests for PlotState."""

import pytest

from tobes_ui.plot_state import PlotState
from tests.test_graph_options import make_spectrum

# pylint: disable=missing-function-docstring,too-many-lines


def _spec(name: str, peak: float = 100.0):
    return make_spectrum({450: peak * 0.5, 550: peak, 650: peak * 0.2}, name=name)


# ---- initial state & queries ------------------------------------------------


def test_empty_initial_state():
    state = PlotState(history_size=5)
    assert len(state.history) == 0
    assert state.current is None
    assert state.current_spectrum is None
    assert state.is_live_current is False
    assert state.has_live is False
    assert state.live_registered is False
    assert state.auto_capture is True
    assert state.history_label == 'none (-)/0'
    assert state.additional_visible_items() == []
    assert state.get_item(state.live_item.uid) is None
    assert state.get_item(999999) is None


def test_resolve_uids_variants():
    state = PlotState(history_size=5)
    assert state.resolve_uids('current') == []
    assert state.resolve_uids('all', allow_all=True) == []
    assert state.resolve_uids('unknown') == []

    state.add_loaded_many([('json:a.json', _spec('a')), ('json:b.json', _spec('b'))])
    a, b = state.history[0], state.history[1]

    assert state.resolve_uids('current') == [b.uid]
    assert state.resolve_uids('all') == []
    assert state.resolve_uids('all', allow_all=True) == [a.uid, b.uid]
    assert state.resolve_uids(a.uid) == [a.uid]
    assert state.resolve_uids((a.uid, b.uid)) == [a.uid, b.uid]

    # When current is live, allow_current_live controls inclusion
    state.auto_capture = False
    state.record_live(_spec('live'))
    assert state.is_live_current is True
    assert state.resolve_uids('current', allow_current_live=False) == []
    assert state.resolve_uids('current', allow_current_live=True) == [state.live_item.uid]
    assert state.resolve_uids('all', allow_all=True) == [a.uid, b.uid]


# ---- add_loaded / add_loaded_many -------------------------------------------


def test_add_loaded_many_empty_is_noop():
    state = PlotState(history_size=5)
    delta = state.add_loaded_many([])
    assert delta.ok is True
    assert not delta.added
    assert not delta.removed
    assert delta.current_changed is False
    assert delta.redraw is False


def test_add_loaded_many_selects_last_and_tracks_delta():
    state = PlotState(history_size=5)
    s1, s2 = _spec('s1'), _spec('s2')
    delta = state.add_loaded_many([('json:s1.json', s1), ('json:s2.json', s2)])

    assert len(state.history) == 2
    h1, h2 = state.history[0], state.history[1]
    assert delta.added == (h1, h2)
    assert not delta.removed
    assert delta.current_changed is True
    assert delta.redraw is True
    assert state.current is h2
    assert state.current_spectrum is s2
    assert h1.locked is True and h1.visible is True and h1.dirty is False
    assert state.history_label == 'hist 2/2'


def test_add_loaded_evicts_active_unlocked_entry_cleanly():
    state = PlotState(history_size=1)
    d1 = state.add_loaded(None, _spec('old'), dirty=True, locked=False)
    old = d1.added[0]
    assert state.current is old

    # Adding a new item with select=False still evicts old and updates current
    d2 = state.add_loaded('json:new.json', _spec('new'), select=False, locked=True)
    new = d2.added[0]
    assert d2.removed == (old,)
    assert d2.added == (new,)
    assert d2.current_changed is True
    assert d2.redraw is True
    assert state.current is new
    assert state.history.current_index == 0
    assert state.get_item(old.uid) is None
    assert state.get_item(new.uid) is new


def test_add_loaded_many_drops_items_evicted_within_same_batch():
    state = PlotState(history_size=2)
    items = [(f'json:s{i}.json', _spec(f's{i}')) for i in range(4)]
    delta = state.add_loaded_many(items, locked=False)

    assert len(state.history) == 2
    assert [e.spectrum.name for e in state.history] == ['s2', 's3']
    assert delta.added == (state.history[0], state.history[1])
    assert not delta.removed
    assert state.current is state.history[1]


# ---- live capture, set_live_spectrum, snapshot ------------------------------


def test_record_live_auto_capture_on_vs_off():
    state = PlotState(history_size=2, auto_capture=True)
    s1, s2, s3 = _spec('s1'), _spec('s2'), _spec('s3')

    # Frame 1 with auto_capture=True registers live row and adds unlocked dirty history entry
    d1 = state.record_live(s1)
    assert d1.live_added is True
    assert len(d1.added) == 1
    assert not d1.removed
    assert not d1.updated
    assert d1.current_changed is True
    assert d1.redraw is True
    assert state.live_registered is True
    assert state.has_live is True
    assert state.live_item.dirty is False
    assert state.live_item.visible is False
    assert state.current is d1.added[0]
    assert state.current.dirty is True
    assert state.current.locked is False
    assert state.history_label == 'hist 1/1+L'

    # Frame 2 with auto_capture=True does not re-add live row
    d2 = state.record_live(s2)
    assert d2.live_added is False
    assert len(d2.added) == 1
    assert not d2.updated
    assert state.current is d2.added[0]
    assert state.history_label == 'hist 2/2+L'

    # Frame 3 with auto_capture=True evicts frame 1
    first_item = d1.added[0]
    d3 = state.record_live(s3)
    assert d3.removed == (first_item,)
    assert len(state.history) == 2
    assert state.current is d3.added[0]

    # Turn auto_capture off -> next frame selects live, sets live dirty and visible
    state.auto_capture = False
    s4 = _spec('s4')
    d4 = state.record_live(s4)
    assert d4.live_added is False
    assert not d4.added
    assert not d4.removed
    assert d4.updated == (state.live_item,)
    assert d4.current_changed is True
    assert d4.redraw is True
    assert state.is_live_current is True
    assert state.live_item.dirty is True
    assert state.live_item.visible is True
    assert state.current_spectrum is s4
    assert state.history_label == 'live (-)/2'

    # Turning auto_capture back on clears live dirty and reports live_item in updated
    state.auto_capture = True
    d5 = state.record_live(_spec('s5'))
    assert state.live_item.dirty is False
    assert state.live_item in d5.updated
    assert state.current is d5.added[0]


def test_record_live_first_frame_with_auto_capture_off():
    state = PlotState(history_size=5, auto_capture=False)
    s1 = _spec('s1')
    d1 = state.record_live(s1)

    assert d1.live_added is True
    assert not d1.added
    assert not d1.updated  # add_item already reads dirty=True, visible=True
    assert d1.current_changed is True
    assert d1.redraw is True
    assert state.is_live_current is True
    assert state.live_item.dirty is True
    assert state.live_item.visible is True
    assert state.history_label == 'live (-)/0'


def test_set_live_spectrum_redraw_conditions():
    state = PlotState(history_size=5, auto_capture=True)
    state.record_live(_spec('s1'))
    # Currently viewing history item, live is hidden -> no redraw
    d_hidden = state.set_live_spectrum(_spec('s1_smooth'))
    assert d_hidden.redraw is False

    # Make live visible overlay while viewing history -> redraw
    state.set_visibility(state.live_item.uid, 'set')
    d_overlay = state.set_live_spectrum(_spec('s1_smooth2'))
    assert d_overlay.redraw is True

    # Switch to live -> redraw
    state.show_live()
    d_live = state.set_live_spectrum(_spec('s1_smooth3'))
    assert d_live.redraw is True

    # Clearing live spectrum to None
    d_none = state.set_live_spectrum(None)
    assert d_none.redraw is True
    assert state.has_live is False


def test_snapshot_live_semantics_and_active_eviction():
    state = PlotState(history_size=2, auto_capture=True)
    assert state.snapshot_live().reason == 'auto_capture_on'

    state.auto_capture = False
    assert state.snapshot_live().reason == 'no_live'

    # Record live spectrum (dirty=True)
    s_live = _spec('live')
    state.record_live(s_live)
    assert state.live_item.dirty is True

    # Snapshot adds to history, keeps live current, clears live dirty
    d_snap = state.snapshot_live()
    assert d_snap.ok is True
    assert len(d_snap.added) == 1
    snap1 = d_snap.added[0]
    assert snap1.spectrum is s_live
    assert snap1.dirty is True
    assert snap1.locked is False
    assert snap1.visible is True
    assert state.is_live_current is True
    assert state.live_item.dirty is False
    assert d_snap.updated == (state.live_item,)
    assert d_snap.current_changed is False
    assert d_snap.redraw is True

    # Add a second snapshot, select the oldest unlocked entry (snap1), then snapshot again ->
    # snap1 is evicted while active, and current moves cleanly to snap2
    d_snap2 = state.snapshot_live()
    snap2 = d_snap2.added[0]
    assert not d_snap2.updated  # live was already clean

    state.select_uid(snap1.uid)
    assert state.current is snap1

    d_snap3 = state.snapshot_live()
    snap3 = d_snap3.added[0]
    assert d_snap3.removed == (snap1,)
    assert d_snap3.added == (snap3,)
    assert d_snap3.current_changed is True
    assert d_snap3.redraw is True
    assert state.current is snap2


# ---- selection & navigation -------------------------------------------------


def test_show_live_and_select_uid():
    state = PlotState(history_size=5)
    assert state.show_live().reason == 'no_live'
    assert state.select_uid(state.live_item.uid).reason == 'no_live'
    assert state.select_uid(123456).reason == 'not_found'

    state.add_loaded_many([('json:a.json', _spec('a')), ('json:b.json', _spec('b'))])
    a, b = state.history[0], state.history[1]

    # Hide a, then select a -> auto-enables a.visible
    state.set_visibility(a.uid, 'unset')
    assert a.visible is False

    d_sel = state.select_uid(a.uid)
    assert d_sel.ok is True
    assert d_sel.current_changed is True
    assert d_sel.redraw is True
    assert d_sel.updated == (a,)
    assert a.visible is True
    assert state.current is a

    # Selecting already-current visible item is a clean no-op
    d_same = state.select_uid(a.uid)
    assert d_same.current_changed is False
    assert d_same.redraw is False

    # Record live with auto_capture=True (live starts hidden), then select live by UID
    state.record_live(_spec('live'))
    assert state.live_item.visible is False
    d_live = state.select_uid(state.live_item.uid)
    assert d_live.current_changed is True
    assert d_live.redraw is True
    assert d_live.updated == (state.live_item,)
    assert state.is_live_current is True
    assert state.live_item.visible is True
    assert b.uid in [e.uid for e in state.history]


def test_move_history_skips_hidden_and_handles_live_and_bounds():
    state = PlotState(history_size=10)
    assert state.move_history().reason == 'no_move'
    assert state.move_history(relative=1).redraw is False

    state.add_loaded_many([
        ('json:0.json', _spec('0')),
        ('json:1.json', _spec('1')),
        ('json:2.json', _spec('2')),
        ('json:3.json', _spec('3')),
    ])
    h0, h1, h2, h3 = state.history[0], state.history[1], state.history[2], state.history[3]
    assert state.current is h3

    # Hide h1 and h2
    state.set_visibility([h1.uid, h2.uid], 'unset')

    # Moving back from h3 skips h2, h1 -> lands on h0
    d_back = state.move_history(relative=-1)
    assert d_back.current_changed is True
    assert d_back.redraw is True
    assert state.current is h0

    # Moving back past start is OOB no-op
    d_oob = state.move_history(relative=-1)
    assert d_oob.current_changed is False
    assert d_oob.redraw is False
    assert state.current is h0

    # Moving forward from h0 skips h1, h2 -> lands on h3
    d_fwd = state.move_history(relative=1)
    assert d_fwd.current_changed is True
    assert state.current is h3

    # Absolute start (0) -> h0; absolute end (-1) -> h3
    state.move_history(absolute=0)
    assert state.current is h0
    state.move_history(absolute=-1)
    assert state.current is h3

    # Relative move while viewing live returns to history.current_index (h3)
    state.set_live_spectrum(_spec('live'))
    state.show_live()
    assert state.is_live_current is True
    d_from_live = state.move_history(relative=-1)
    assert d_from_live.current_changed is True
    assert state.current is h3


def test_move_history_all_hidden_falls_back_to_live_or_none():
    state = PlotState(history_size=5)
    state.add_loaded('json:a.json', _spec('a'))
    state.history[0].visible = False  # force all history hidden

    # No live -> falls back to None
    d1 = state.move_history(absolute=0)
    assert d1.current_changed is True
    assert state.current is None

    # With live -> falls back to live (auto-enabling visible)
    state.set_live_spectrum(_spec('live'))
    state.live_item.visible = False
    d2 = state.move_history(absolute=0)
    assert d2.current_changed is True
    assert state.is_live_current is True
    assert state.live_item.visible is True


# ---- visibility & locking ---------------------------------------------------


def test_set_visibility_never_hides_current_and_handles_live():
    state = PlotState(history_size=5)
    state.add_loaded_many([('json:a.json', _spec('a')), ('json:b.json', _spec('b'))])
    a, b = state.history[0], state.history[1]
    state.set_live_spectrum(_spec('live'))

    # Current is b: unsetting all hides a and leaves b untouched
    d1 = state.set_visibility([a.uid, b.uid, state.live_item.uid], mode='unset')
    assert a.visible is False
    assert b.visible is True
    assert state.live_item.visible is False
    assert d1.updated == (a,)
    assert d1.redraw is True

    # Toggling live while viewing b turns live visible
    d2 = state.set_visibility(state.live_item.uid, mode='toggle')
    assert state.live_item.visible is True
    assert d2.updated == (state.live_item,)
    assert d2.redraw is True

    # When current is live, live cannot be hidden by set_visibility
    state.show_live()
    d3 = state.set_visibility([state.live_item.uid, b.uid], mode='unset')
    assert state.live_item.visible is True
    assert b.visible is False
    assert d3.updated == (b,)
    assert d3.redraw is True

    with pytest.raises(ValueError):
        state.set_visibility([a.uid], mode='bogus')  # type: ignore[arg-type]


def test_set_locked_eviction_active_and_multi_unlock():
    state = PlotState(history_size=2)
    # 3 locked entries -> over max_size
    state.add_loaded_many([
        ('json:a.json', _spec('a')),
        ('json:b.json', _spec('b')),
        ('json:c.json', _spec('c')),
    ])
    a, b, c = state.history[0], state.history[1], state.history[2]
    state.select_uid(a.uid)
    assert state.current is a

    # Unlocking a triggers eviction of a (which was active!) -> current moves to b
    d1 = state.set_locked([a.uid, state.live_item.uid, 999999], mode='unset')
    assert d1.removed == (a,)
    assert not d1.updated  # evicted items are not in updated
    assert d1.current_changed is True
    assert d1.redraw is True
    assert state.current is b
    assert state.history.entries() == [b, c]
    assert state.live_item.locked is True

    # Add two more locked entries so len=4 > max_size=2, then unlock ALL in one call
    state.add_loaded_many([('json:d.json', _spec('d')), ('json:e.json', _spec('e'))])
    d, e = state.history[2], state.history[3]
    state.select_uid(e.uid)

    d_all = state.set_locked([b.uid, c.uid, d.uid, e.uid], mode='unset')
    assert d_all.removed == (b, c)
    assert d_all.updated == (d, e)
    assert d_all.current_changed is False
    assert d_all.redraw is True  # b and c were visible!
    assert state.history.entries() == [d, e]
    assert d.locked is False and e.locked is False

    with pytest.raises(ValueError):
        state.set_locked([d.uid], mode='bogus')  # type: ignore[arg-type]


def test_set_locked_evicting_hidden_non_current_does_not_redraw():
    state = PlotState(history_size=2)
    state.add_loaded_many([
        ('json:a.json', _spec('a')),
        ('json:b.json', _spec('b')),
        ('json:c.json', _spec('c')),
    ])
    a, b, c = state.history[0], state.history[1], state.history[2]
    state.set_visibility(a.uid, 'unset')
    assert state.current is c

    delta = state.set_locked(a.uid, mode='unset')
    assert delta.removed == (a,)
    assert delta.current_changed is False
    assert delta.redraw is False
    assert state.history.entries() == [b, c]


# ---- delete -----------------------------------------------------------------


def test_delete_current_all_and_fallbacks():
    state = PlotState(history_size=5)
    assert state.delete('current').reason == 'nothing_to_delete'
    assert state.delete('all').reason == 'nothing_to_delete'

    state.add_loaded_many([
        ('json:a.json', _spec('a')),
        ('json:b.json', _spec('b')),
        ('json:c.json', _spec('c')),
    ])
    a, b, c = state.history[0], state.history[1], state.history[2]
    state.select_uid(b.uid)

    # Delete current (b) in middle -> moves to next visible (c)
    d1 = state.delete('current')
    assert d1.ok is True
    assert d1.removed == (b,)
    assert d1.current_changed is True
    assert d1.redraw is True
    assert state.current is c

    # Delete non-current hidden item (a) -> no redraw
    state.set_visibility(a.uid, 'unset')
    d2 = state.delete(a.uid)
    assert d2.removed == (a,)
    assert d2.current_changed is False
    assert d2.redraw is False
    assert state.current is c

    # Delete last remaining item with no live -> current becomes None
    d3 = state.delete('current')
    assert d3.removed == (c,)
    assert d3.current_changed is True
    assert d3.redraw is True
    assert state.current is None
    assert state.history_label == 'none (-)/0'


def test_delete_all_falls_back_to_live_and_never_deletes_live():
    state = PlotState(history_size=5)
    state.add_loaded_many([('json:a.json', _spec('a')), ('json:b.json', _spec('b'))])
    state.set_live_spectrum(_spec('live'))
    assert state.live_item.visible is False

    # Delete all history -> falls back to live and enables live.visible
    d_all = state.delete('all')
    assert len(d_all.removed) == 2
    assert d_all.current_changed is True
    assert d_all.redraw is True
    assert state.is_live_current is True
    assert state.live_item.visible is True
    assert d_all.updated == (state.live_item,)

    # Cannot delete live via 'current' or explicit UID
    assert state.delete('current').reason == 'nothing_to_delete'
    assert state.delete([state.live_item.uid]).reason == 'nothing_to_delete'
    assert state.is_live_current is True


def test_delete_while_viewing_live_preserves_live_selection():
    state = PlotState(history_size=5, auto_capture=False)
    state.add_loaded_many([('json:a.json', _spec('a')), ('json:b.json', _spec('b'))])
    a, b = state.history[0], state.history[1]
    state.set_visibility(a.uid, 'unset')
    state.record_live(_spec('live'))
    assert state.is_live_current is True

    # Deleting hidden history item while viewing live: no redraw
    d1 = state.delete(a.uid)
    assert d1.removed == (a,)
    assert d1.current_changed is False
    assert d1.redraw is False
    assert state.is_live_current is True

    # Deleting visible history item while viewing live: redraws
    d2 = state.delete(b.uid)
    assert d2.removed == (b,)
    assert d2.current_changed is False
    assert d2.redraw is True
    assert state.is_live_current is True


# ---- rename & mark_saved ----------------------------------------------------


def test_rename_and_mark_saved():
    state = PlotState(history_size=5)
    state.add_loaded_many([('json:a.json', _spec('a')), ('json:b.json', _spec('b'))])
    a, b = state.history[0], state.history[1]
    state.set_visibility(a.uid, 'unset')

    # Rename hidden item -> dirty=True, updated=(a,), redraw=False
    d_hid = state.rename(a.uid, 'renamed_a')
    assert d_hid.ok is True
    assert a.spectrum.name == 'renamed_a'
    assert a.dirty is True
    assert d_hid.updated == (a,)
    assert d_hid.redraw is False

    # Rename visible item -> redraw=True
    d_vis = state.rename(b.uid, 'renamed_b')
    assert b.spectrum.name == 'renamed_b'
    assert b.dirty is True
    assert d_vis.updated == (b,)
    assert d_vis.redraw is True

    # Unknown UID
    assert state.rename(999999, 'x').reason == 'not_found'
    assert state.mark_saved(999999, 'json:x.json').reason == 'not_found'

    # Mark saved clears dirty and updates file_name without redraw
    d_save = state.mark_saved(b.uid, 'json:/tmp/b_new.json')
    assert d_save.ok is True
    assert b.file_name == 'json:/tmp/b_new.json'
    assert b.dirty is False
    assert d_save.updated == (b,)
    assert d_save.redraw is False


def test_rename_does_not_alias_between_live_and_history():
    state = PlotState(history_size=5, auto_capture=True)
    state.record_live(_spec('orig'))
    hist_entry = state.history[0]

    # Renaming auto-captured history item must not mutate live_spectrum
    d_hist = state.rename(hist_entry.uid, 'hist_only')
    assert d_hist.ok is True
    assert hist_entry.spectrum.name == 'hist_only'
    assert state.live_spectrum.name == 'orig'

    # Renaming live item must not mutate history item
    d_live = state.rename(state.live_item.uid, 'live_only')
    assert d_live.ok is True
    assert state.live_spectrum.name == 'live_only'
    assert state.live_item.dirty is True
    assert hist_entry.spectrum.name == 'hist_only'


# ---- additional_visible_items (commit e999064 semantics) --------------------


def test_additional_visible_items_includes_visible_live_and_excludes_current():
    state = PlotState(history_size=5)
    state.add_loaded_many([('json:h1.json', _spec('h1')), ('json:h2.json', _spec('h2'))])
    h1, h2 = state.history[0], state.history[1]
    state.select_uid(h1.uid)
    state.set_live_spectrum(_spec('live'))

    # 1. Hidden live is excluded
    assert state.live_item.visible is False
    assert state.additional_visible_items() == [h2]

    # 2. Visible live with spectrum is prepended at index 0
    state.set_visibility(state.live_item.uid, 'set')
    assert state.additional_visible_items() == [state.live_item, h2]

    # 3. Visible live with spectrum=None is excluded
    state.set_live_spectrum(None)
    assert state.additional_visible_items() == [h2]

    # 4. When live is current, it is NOT duplicated in additional_visible_items
    state.set_live_spectrum(_spec('live2'))
    state.show_live()
    assert state.additional_visible_items() == [h1, h2]


# ---- live file_name, rename preservation, visibility guard, history resize --


def test_record_live_clears_stale_file_name_for_both_auto_capture_modes():
    state = PlotState(history_size=5, auto_capture=False)
    state.record_live(_spec('cap1'))
    state.mark_saved(state.live_item.uid, 'json:/tmp/cap1.json')
    assert state.live_item.file_name == 'json:/tmp/cap1.json'
    assert state.live_item.dirty is False

    d2 = state.record_live(_spec('cap2'))
    assert state.live_item.file_name is None
    assert state.live_item.dirty is True
    assert state.live_item in d2.updated

    # Also cleared when auto_capture=True
    state.mark_saved(state.live_item.uid, 'json:/tmp/cap2.json')
    assert state.live_item.file_name == 'json:/tmp/cap2.json'
    state.auto_capture = True
    state.record_live(_spec('cap3'))
    assert state.live_item.file_name is None
    assert state.live_item.dirty is False


def test_set_live_spectrum_preserves_name_and_updates_dirty_and_file_name():
    state = PlotState(history_size=5, auto_capture=False)
    raw = make_spectrum({450: 50.0, 550: 100.0}, name=None)
    state.record_live(raw)
    state.rename(state.live_item.uid, 'My Lamp')
    state.mark_saved(state.live_item.uid, 'json:/tmp/lamp.json')
    assert state.live_item.file_name == 'json:/tmp/lamp.json'
    assert state.live_item.dirty is False

    # Reprocessing with unnamed spectrum preserves user name, clears file_name, marks dirty
    smoothed = make_spectrum({450: 55.0, 550: 95.0}, name=None)
    d_smooth = state.set_live_spectrum(smoothed)
    assert state.live_spectrum is not None
    assert state.live_spectrum.name == 'My Lamp'
    assert state.live_item.file_name is None
    assert state.live_item.dirty is True
    assert d_smooth.updated == (state.live_item,)
    assert d_smooth.redraw is True

    # Calling set_live_spectrum with the exact same Spectrum object does not re-dirty
    current_live = state.live_spectrum
    state.mark_saved(state.live_item.uid, 'json:/tmp/lamp_smooth.json')
    d_same = state.set_live_spectrum(current_live)
    assert state.live_item.file_name == 'json:/tmp/lamp_smooth.json'
    assert state.live_item.dirty is False
    assert not d_same.updated

    # Empty string name (non-None) is also preserved when incoming is unnamed
    state.rename(state.live_item.uid, '')
    state.set_live_spectrum(make_spectrum({450: 60.0, 550: 90.0}, name=None))
    assert state.live_spectrum is not None
    assert state.live_spectrum.name == ''

    # Explicit non-None incoming name takes precedence
    explicit = _spec('explicit_name')
    state.set_live_spectrum(explicit)
    assert state.live_spectrum is explicit

    # Clearing to None clears file_name and dirty
    state.mark_saved(state.live_item.uid, 'json:/tmp/explicit.json')
    state.rename(state.live_item.uid, 'explicit_dirty')
    d_clear = state.set_live_spectrum(None)
    assert state.has_live is False
    assert state.live_item.file_name is None
    assert state.live_item.dirty is False
    assert d_clear.updated == (state.live_item,)

    # A brand new capture via record_live does not inherit an old live name
    state.record_live(make_spectrum({450: 10.0, 550: 20.0}, name=None))
    state.rename(state.live_item.uid, 'Old Capture')
    state.record_live(make_spectrum({450: 30.0, 550: 40.0}, name=None))
    assert state.live_spectrum is not None
    assert state.live_spectrum.name is None


def test_set_visibility_ignores_unregistered_empty_live_uid():
    state = PlotState(history_size=5)
    for mode in ('set', 'toggle', 'unset'):
        delta = state.set_visibility(state.live_item.uid, mode=mode)
        assert not delta.updated
        assert delta.redraw is False
        assert state.live_item.visible is False

    # Mixing unregistered live_item.uid with a history item only affects history
    state.add_loaded_many([('json:a.json', _spec('a')), ('json:b.json', _spec('b'))])
    a = state.history[0]
    delta = state.set_visibility([state.live_item.uid, a.uid], mode='toggle')
    assert delta.updated == (a,)
    assert delta.redraw is True
    assert a.visible is False
    assert state.live_item.visible is False


def test_set_history_size_returns_evicted_and_updates_selection():
    state = PlotState(history_size=5)
    state.add_loaded_many(
        [(None, _spec(f's{i}')) for i in range(4)],
        locked=False,
    )
    h0, h1, h2, h3 = state.history[0], state.history[1], state.history[2], state.history[3]

    # Invalid size raises ValueError without changing max_size
    with pytest.raises(ValueError):
        state.set_history_size(0)
    assert state.history.max_size == 5

    # Growing is a clean no-op
    d_grow = state.set_history_size(10)
    assert not d_grow.removed
    assert d_grow.current_changed is False
    assert d_grow.redraw is False

    # Evicting only hidden non-current entry does not redraw
    state.set_visibility(h0.uid, 'unset')
    d_hidden = state.set_history_size(3)
    assert d_hidden.removed == (h0,)
    assert d_hidden.current_changed is False
    assert d_hidden.redraw is False
    assert state.current is h3

    # Evicting current entry falls back to next visible entry and redraws
    state.select_uid(h1.uid)
    assert state.current is h1
    d_evict_cur = state.set_history_size(2)
    assert d_evict_cur.removed == (h1,)
    assert d_evict_cur.current_changed is True
    assert d_evict_cur.redraw is True
    assert state.current is h2
    assert state.history.entries() == [h2, h3]

    # Evicting visible non-current entry while viewing live keeps live current and redraws
    state.auto_capture = False
    state.record_live(_spec('live'))
    assert state.is_live_current is True
    d_live = state.set_history_size(1)
    assert d_live.removed == (h2,)
    assert d_live.current_changed is False
    assert d_live.redraw is True
    assert state.is_live_current is True
    assert state.history.entries() == [h3]


# ---- independent reference spectrum state -----------------------------------


def test_set_reference_modes_and_hidden_reference():
    state = PlotState(history_size=5)
    assert state.reference_uid is None
    assert state.reference is None
    assert state.reference_spectrum is None
    assert state.is_reference(123456) is False

    with pytest.raises(ValueError):
        state.set_reference(None, mode='bogus')  # type: ignore[arg-type]

    # Unknown UID or empty live item returns not_found
    assert state.set_reference(999999).reason == 'not_found'
    assert state.set_reference(state.live_item.uid).reason == 'not_found'

    s1 = _spec('s1')
    state.add_loaded_many([('json:s1.json', s1), ('json:s2.json', _spec('s2'))])
    h1 = state.history[0]
    state.set_visibility(h1.uid, 'unset')
    assert h1.visible is False

    # Hidden item can be set as reference without toggling visibility
    d1 = state.set_reference(h1.uid, mode='set')
    assert d1.ok is True
    assert d1.reference_changed is True
    assert d1.redraw is True
    assert d1.updated == (h1,)
    assert state.is_reference(h1.uid) is True
    assert h1.visible is False
    assert state.reference is h1
    assert state.reference_uid == h1.uid
    assert state.reference_spectrum is s1

    # Redundant set on already-reference is a no-op
    d_dup = state.set_reference(h1.uid, mode='set')
    assert d_dup.reference_changed is False
    assert d_dup.redraw is False
    assert not d_dup.updated


def test_set_reference_single_invariant_and_none_clear():
    state = PlotState(history_size=5)
    state.add_loaded_many([('json:s1.json', _spec('s1')), ('json:s2.json', _spec('s2'))])
    h1, h2 = state.history[0], state.history[1]
    state.set_reference(h1.uid, mode='set')

    # Setting h2 clears h1 and updates both (single-reference invariant)
    d2 = state.set_reference(h2.uid, mode='set')
    assert d2.reference_changed is True
    assert d2.redraw is True
    assert d2.updated == (h1, h2)
    assert state.is_reference(h1.uid) is False
    assert state.is_reference(h2.uid) is True
    assert state.reference is h2

    # Unsetting non-reference UID is a no-op
    d_noop = state.set_reference(h1.uid, mode='unset')
    assert d_noop.reference_changed is False
    assert state.reference is h2

    # Toggle off h2
    d_off = state.set_reference(h2.uid, mode='toggle')
    assert d_off.reference_changed is True
    assert d_off.redraw is True
    assert d_off.updated == (h2,)
    assert state.is_reference(h2.uid) is False
    assert state.reference is None

    # None with 'set' is no-op; None with 'unset'/'toggle' clears active reference
    assert state.set_reference(None, mode='unset').reference_changed is False
    state.set_reference(h1.uid, mode='set')
    assert state.set_reference(None, mode='set').reference_changed is False
    assert state.reference is h1
    d_none_clear = state.set_reference(None, mode='unset')
    assert d_none_clear.reference_changed is True
    assert d_none_clear.updated == (h1,)
    assert state.is_reference(h1.uid) is False
    assert state.reference is None


def test_reference_cleanup_on_delete_eviction_resize_and_unlock():
    # 1. Deletion of hidden reference still triggers redraw when current exists
    state = PlotState(history_size=5)
    state.add_loaded_many([('json:a.json', _spec('a')), ('json:b.json', _spec('b'))])
    a, b = state.history[0], state.history[1]
    state.set_visibility(a.uid, 'unset')
    state.set_reference(a.uid, mode='set')
    assert state.current is b

    d_del = state.delete(a.uid)
    assert d_del.removed == (a,)
    assert d_del.reference_changed is True
    assert d_del.redraw is True
    assert state.is_reference(a.uid) is False
    assert state.reference is None

    # 2. Eviction via _add_entries (and record_live with auto_capture=True) clears reference
    state2 = PlotState(history_size=1, auto_capture=True)
    d_add1 = state2.add_loaded(None, _spec('old'), locked=False)
    old = d_add1.added[0]
    state2.set_visibility(old.uid, 'unset')
    state2.set_reference(old.uid, mode='set')
    d_live = state2.record_live(_spec('new_live'))
    assert d_live.removed == (old,)
    assert d_live.reference_changed is True
    assert state2.is_reference(old.uid) is False
    assert state2.reference is None

    # 3. Eviction via set_history_size clears hidden reference and sets redraw=True
    state3 = PlotState(history_size=3)
    state3.add_loaded_many([(None, _spec(f's{i}')) for i in range(3)], locked=False)
    h0 = state3.history[0]
    state3.set_visibility(h0.uid, 'unset')
    state3.set_reference(h0.uid, mode='set')
    d_resize = state3.set_history_size(2)
    assert d_resize.removed == (h0,)
    assert d_resize.reference_changed is True
    assert d_resize.redraw is True
    assert state3.is_reference(h0.uid) is False
    assert state3.reference is None

    # 4. Eviction via set_locked unlock clears hidden reference and sets redraw=True
    state4 = PlotState(history_size=1)
    state4.add_loaded_many([('json:x.json', _spec('x')), ('json:y.json', _spec('y'))])
    x = state4.history[0]
    state4.set_visibility(x.uid, 'unset')
    state4.set_reference(x.uid, mode='set')
    d_unlock = state4.set_locked(x.uid, mode='unset')
    assert d_unlock.removed == (x,)
    assert d_unlock.reference_changed is True
    assert d_unlock.redraw is True
    assert state4.is_reference(x.uid) is False
    assert state4.reference is None


def test_live_reference_and_rename_redraw_when_hidden():
    state = PlotState(history_size=5, auto_capture=False)
    state.add_loaded('json:h.json', _spec('h'))
    h = state.history[0]

    # Set hidden live spectrum as reference while viewing h
    live1 = _spec('live1')
    state.record_live(live1)
    state.select_uid(h.uid)
    state.set_visibility(state.live_item.uid, 'unset')
    assert state.live_item.visible is False
    d_ref = state.set_reference(state.live_item.uid, mode='set')
    assert d_ref.ok is True
    assert state.reference is state.live_item

    # Updating hidden live reference triggers redraw
    d_upd = state.set_live_spectrum(_spec('live2'))
    assert d_upd.redraw is True
    assert d_upd.reference_changed is False

    # Renaming hidden reference triggers redraw
    d_ren = state.rename(state.live_item.uid, 'Live Ref')
    assert d_ren.redraw is True

    # Clearing live spectrum to None clears reference_uid and marks reference_changed
    d_clr = state.set_live_spectrum(None)
    assert d_clr.reference_changed is True
    assert d_clr.redraw is True
    assert state.is_reference(state.live_item.uid) is False
    assert state.live_item in d_clr.updated
    assert state.reference is None


def test_plot_state_dirty_count_tracks_history_entries():
    state = PlotState(history_size=5, auto_capture=False)
    assert state.dirty_count == 0

    # Live item alone (not snapshotted) does not inflate history dirty_count
    state.record_live(_spec('live'))
    assert state.dirty_count == 0

    d1 = state.add_loaded('json:a.json', _spec('a'), dirty=False)
    d2 = state.add_loaded(None, _spec('b'), dirty=True)
    assert state.dirty_count == 1

    # Renaming a clean history item marks it dirty
    a_uid = d1.added[0].uid
    b_uid = d2.added[0].uid
    state.rename(a_uid, 'a-renamed')
    assert state.dirty_count == 2

    state.mark_saved(b_uid, 'json:b.json')
    assert state.dirty_count == 1

    state.delete(a_uid)
    assert state.dirty_count == 0


def test_dark_role_lifecycle_and_mutual_exclusion():
    state = PlotState(history_size=2, auto_capture=False)
    assert state.dark_uid is None
    assert state.dark is None
    assert state.dark_spectrum is None

    # Unknown UID and None when empty
    assert state.set_dark(None, mode='unset').dark_changed is False
    assert state.set_dark(None, mode='set').dark_changed is False
    assert state.set_dark(999999, mode='set').reason == 'not_found'
    with pytest.raises(ValueError, match='invalid mode'):
        state.set_dark(1, mode='bad')  # type: ignore[arg-type]

    state.add_loaded_many([('json:a.json', _spec('a')), ('json:b.json', _spec('b'))])
    a, b = state.history[0], state.history[1]

    # Set a as dark
    d_set = state.set_dark(a.uid, mode='set')
    assert d_set.ok is True
    assert d_set.dark_changed is True
    assert d_set.reference_changed is False
    assert d_set.redraw is True
    assert state.dark_uid == a.uid
    assert state.dark is a
    assert state.dark_spectrum is a.spectrum
    assert state.is_dark(a.uid) is True
    assert state.is_dark(b.uid) is False

    # Idempotent re-set
    assert state.set_dark(a.uid, mode='set').dark_changed is False

    # Switching dark to b updates both entries
    d_swap = state.set_dark(b.uid, mode='set')
    assert d_swap.dark_changed is True
    assert {e.uid for e in d_swap.updated} == {a.uid, b.uid}
    assert state.dark is b
    assert state.is_dark(a.uid) is False

    # Mutual exclusion: setting dark item b as reference clears dark
    d_ref = state.set_reference(b.uid, mode='set')
    assert d_ref.reference_changed is True
    assert d_ref.dark_changed is True
    assert state.reference is b
    assert state.dark is None
    assert state.is_dark(b.uid) is False

    # Mutual exclusion: setting reference item b as dark clears reference
    d_dark = state.set_dark(b.uid, mode='set')
    assert d_dark.dark_changed is True
    assert d_dark.reference_changed is True
    assert state.dark is b
    assert state.reference is None
    assert state.is_reference(b.uid) is False

    # Toggle off clears dark
    d_off = state.set_dark(b.uid, mode='toggle')
    assert d_off.dark_changed is True
    assert state.dark is None

    # Set a dark, then delete clears dark
    state.set_dark(a.uid, mode='set')
    d_del = state.delete(a.uid)
    assert d_del.dark_changed is True
    assert d_del.redraw is True
    assert state.dark is None


def test_dark_role_eviction():
    state = PlotState(history_size=2, auto_capture=False)
    state.add_loaded('json:x.json', _spec('x'), locked=False)
    state.add_loaded('json:y.json', _spec('y'), locked=False)
    x, _y = state.history[0], state.history[1]
    state.set_dark(x.uid, mode='set')

    # Shrinking history evicts dark entry x and reports dark_changed
    d_resize = state.set_history_size(1)
    assert d_resize.removed == (x,)
    assert d_resize.dark_changed is True
    assert d_resize.redraw is True
    assert state.dark is None

    # Unlock-triggered eviction clears dark
    state2 = PlotState(history_size=1, auto_capture=False)
    d1 = state2.add_loaded('json:d1.json', _spec('d1'), locked=True)
    d2 = state2.add_loaded('json:d2.json', _spec('d2'), locked=True)
    old_dark = d1.added[0]
    state2.set_dark(old_dark.uid, mode='set')
    d_unlock = state2.set_locked(old_dark.uid, mode='unset')
    assert d_unlock.removed == (old_dark,)
    assert d_unlock.dark_changed is True
    assert state2.dark is None
    assert d2.added[0] in state2.history

    # Eviction via auto-capture record_live clears dark
    state3 = PlotState(history_size=1, auto_capture=True)
    d_init = state3.add_loaded('json:dark.json', _spec('dark'), locked=False)
    state3.set_dark(d_init.added[0].uid, mode='set')
    d_rec = state3.record_live(_spec('live'))
    assert d_rec.dark_changed is True
    assert state3.dark is None


def test_dark_role_live_and_rename():
    # Hidden live dark triggers redraw on update/rename and clears when live becomes None
    state4 = PlotState(history_size=5, auto_capture=False)
    state4.add_loaded('json:h.json', _spec('h'))
    h = state4.history[0]
    state4.record_live(_spec('live1'))
    state4.select_uid(h.uid)
    state4.set_visibility(state4.live_item.uid, 'unset')
    state4.set_dark(state4.live_item.uid, mode='set')
    assert state4.dark is state4.live_item

    d_upd = state4.set_live_spectrum(_spec('live2'))
    assert d_upd.redraw is True
    assert d_upd.dark_changed is False

    d_ren = state4.rename(state4.live_item.uid, 'Live Dark')
    assert d_ren.redraw is True

    d_clr = state4.set_live_spectrum(None)
    assert d_clr.dark_changed is True
    assert d_clr.redraw is True
    assert state4.dark is None
    assert state4.live_item in d_clr.updated
