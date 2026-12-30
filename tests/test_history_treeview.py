"""Unit and live-Tk tests for HistoryTreeview badge strip, sizing, and tooltips."""

import tkinter as tk
from tkinter import font as tkfont, ttk
from types import SimpleNamespace

import pytest

from tobes_ui.captured_spectrum import CapturedSpectrum
from tobes_ui.common_gui import ui_dpi_scale
from tobes_ui.history_badges import BadgeState, compute_badge_metrics
from tobes_ui.history_treeview import HistoryCallbacks, HistoryTreeview
from tobes_ui.types import RefreshType

from tests.gui_helpers import make_headless_plot_gui
from tests.test_graph_options import make_spectrum

# pylint: disable=missing-function-docstring,protected-access,too-many-locals,too-many-lines


@pytest.fixture(name='tk_root')
def _tk_root_fixture():
    try:
        root = tk.Tk()
        root.withdraw()
    except tk.TclError as exc:
        pytest.skip(f'Cannot open Tk display: {exc}')
        return
    yield root
    root.destroy()


def test_history_treeview_badge_column_and_live_tooltip_lifecycle(tk_root):
    gui = make_headless_plot_gui(refresh_type=RefreshType.DISABLED)
    tv = HistoryTreeview(tk_root, callbacks=gui._make_history_callbacks())

    scale = ui_dpi_scale(tk_root)
    metrics = compute_badge_metrics(scale)

    col0 = tv.column('#0')
    assert int(col0['stretch']) == 0
    assert int(col0['width']) == metrics.column_width
    assert int(col0['minwidth']) == metrics.column_width
    assert str(tv.heading('#0', 'image')) != ''

    assert list(tv.HISTORY_COLUMNS.keys()) == ['name']
    name_info = tv.column('name')
    assert int(name_info['stretch']) == 1
    assert int(name_info['minwidth']) >= int(round(60 * scale))

    # Populate a spectrum entry and exercise _tooltip_for_event / DynamicToolTip over #0 ('tree')
    spec = make_spectrum({500: 100.0}, name='Warm Bulb')
    item = gui._state.add_loaded(None, spec, dirty=True).added[0]
    gui._state.set_reference(item.uid, mode='set')
    tv.add_item(item, select=True)

    iid = tv._uid_to_iid[item.uid]
    assert tv._iid_to_badge_state[iid] == BadgeState(
        visible=True, locked=True, unsaved=True, role='reference'
    )
    assert str(tv.item(iid, 'image')) != ''
    assert tv.item(iid, 'values') == (spec.graph_title(),)

    unsaved_x = metrics.slot_center_x('unsaved')
    tv.identify_region = lambda _x, _y: 'tree'
    tv.identify_column = lambda _x: '#0'
    tv.identify_row = lambda _y: iid
    tv.bbox = lambda _iid, _col='#0': (0, 20, metrics.column_width, 20)
    tv._tooltip._on_motion(SimpleNamespace(x=unsaved_x, y=25, x_root=50, y_root=50))
    assert tv._tooltip.after_id is not None
    assert 'Warm Bulb' in tv._tooltip._last_text
    assert 'Double-click U dot:' in tv._tooltip._last_text

    tv._tooltip.show_tooltip()
    assert tv._tooltip.tooltip is not None

    tv._tooltip.hide_tooltip()
    assert tv._tooltip.tooltip is None
    assert tv._tooltip.after_id is None


def test_history_treeview_tooltip_text_for_all_regions_and_flags():
    gui = make_headless_plot_gui(refresh_type=RefreshType.NONE, auto_capture=False)
    tv = HistoryTreeview.__new__(HistoryTreeview)
    tv._callbacks = gui._make_history_callbacks()
    tv._uid_to_iid = {}
    tv._iid_to_uid = {}
    tv._current_iid = None

    # Empty / nothing region explains icons, double-click/Ctrl+O loading, and keybindings
    empty_tip = tv.tooltip_text_for('nothing', None, None)
    for token in (
        'Eye=Visible',
        'Lock=Locked',
        'Unsaved (U)',
        'Role (R/D)',
        'D=Dark',
        'Ctrl+O',
        'Enter=Select',
    ):
        assert token in empty_tip

    # All 4 badge slots + name heading return distinct descriptions + keybindings
    for col_key, expected_word in (
        ('visible', 'Visible'),
        ('locked', 'Locked'),
        ('unsaved', 'Unsaved (U)'),
        ('role', 'Role (R/D)'),
        ('name', 'Name:'),
    ):
        tip = tv.tooltip_text_for('heading', col_key, None)
        assert expected_word in tip
        assert 'Ctrl+O=Load' in tip

    # Row tooltip reflects live/current/flags + per-slot double-click hint (region='tree')
    live_spec = make_spectrum({500: 50.0}, name=None)
    gui._state.record_live(live_spec)
    live_item = gui._state.live_item
    tv._uid_to_iid[live_item.uid] = 'I_LIVE'
    tv._iid_to_uid['I_LIVE'] = live_item.uid
    tv._current_iid = 'I_LIVE'

    live_tip = tv.tooltip_text_for('tree', 'visible', 'I_LIVE')
    assert 'Last acquisition (live)' in live_tip
    assert 'File:' not in live_tip
    assert 'live, current, visible, locked, unsaved' in live_tip
    assert 'Double-click eye' in live_tip

    hist_spec = make_spectrum({500: 100.0}, name='Ref Sample')
    added = gui._state.add_loaded(
        'json:/path/to/ref.json', hist_spec, select=False, dirty=False, locked=False
    ).added[0]
    gui._state.set_reference(added.uid, mode='set')
    gui._state.set_visibility(added.uid, mode='unset')
    tv._uid_to_iid[added.uid] = 'I_REF'
    tv._iid_to_uid['I_REF'] = added.uid

    ref_tip = tv.tooltip_text_for('tree', 'role', 'I_REF')
    assert 'Ref Sample' in ref_tip
    assert 'File: ref.json' in ref_tip
    assert '/path/to/' not in ref_tip
    assert 'json:' not in ref_tip
    assert 'hidden, unlocked, saved, reference' in ref_tip
    assert 'Double-click R' in ref_tip


def test_history_treeview_dark_role_tooltip_and_interactions(tk_root):
    calls = []
    spec = make_spectrum({500: 10.0}, name='Dark Frame')
    item = CapturedSpectrum(spectrum=spec, visible=True, locked=False, dirty=False)
    dark_uids: set[int] = {item.uid}
    ref_uids: set[int] = set()

    callbacks = HistoryCallbacks(
        on_reference_change=lambda uids, mode='toggle': calls.append(('ref', uids, mode)),
        on_dark_change=lambda uids, mode='toggle': calls.append(('dark', uids, mode)),
        get_item=lambda requested: item if requested == item.uid else None,
        is_reference=lambda requested: requested in ref_uids,
        is_dark=lambda requested: requested in dark_uids,
    )
    tv = HistoryTreeview(tk_root, callbacks=callbacks)
    tv.add_item(item, select=True)
    iid = tv._uid_to_iid[item.uid]
    tv.selection_set((iid,))

    assert tv._iid_to_badge_state[iid].role == 'dark'

    heading_tip = tv.tooltip_text_for('heading', 'role', None)
    assert 'Role (R/D)' in heading_tip
    assert 'D=Dark' in heading_tip

    cell_tip = tv.tooltip_text_for('tree', 'role', iid)
    assert 'visible, unlocked, saved, dark' in cell_tip
    assert 'Shift/Middle-click: toggle dark' in cell_tip

    # Shift+double-click toggles dark; plain double-click toggles reference
    role_x = tv._metrics.slot_center_x('role')
    tv.identify_region = lambda _x, _y: 'tree'
    tv.identify_column = lambda _x: '#0'
    tv.identify_row = lambda _y: iid
    tv.bbox = lambda _iid, _col='#0': (0, 20, tv._metrics.column_width, 20)

    tv._on_double_click(SimpleNamespace(x=role_x, y=25, num=1, state=0))
    tv._on_double_click(SimpleNamespace(x=role_x, y=25, num=1, state=0x0001))
    # Middle-click toggles dark directly
    tv._on_click(SimpleNamespace(x=role_x, y=25, num=2, state=0))
    # Shortcut <d>/<D> toggles dark on selection
    tv._on_dark_toggle(SimpleNamespace())

    # Heading right-click clears reference and dark
    tv.identify_region = lambda _x, _y: 'heading'
    tv._on_click(SimpleNamespace(x=role_x, y=5, num=3, state=0))

    assert calls == [
        ('ref', [item.uid], 'toggle'),
        ('dark', [item.uid], 'toggle'),
        ('dark', [item.uid], 'toggle'),
        ('dark', [item.uid], 'toggle'),
        ('ref', None, 'unset'),
        ('dark', None, 'unset'),
    ]


@pytest.mark.parametrize(
    ('file_name', 'expected', 'forbidden'),
    [
        ('json:/path/to/ref.json', 'File: ref.json', ('/path/to/', 'json:')),
        (r'json=C:\Users\me\win_ref.json', 'File: win_ref.json', (r'C:\Users\me', 'json=')),
        ('/tmp/plain.csv', 'File: plain.csv', ('/tmp/',)),
        ('', None, ('File:',)),
        (None, None, ('File:',)),
    ],
)
def test_history_treeview_tooltip_filenames(file_name, expected, forbidden):
    gui = make_headless_plot_gui(refresh_type=RefreshType.NONE, auto_capture=False)
    tv = HistoryTreeview.__new__(HistoryTreeview)
    tv._callbacks = gui._make_history_callbacks()
    tv._uid_to_iid = {}
    tv._iid_to_uid = {}
    tv._current_iid = None

    spec = make_spectrum({500: 100.0}, name='Sample')
    item = gui._state.add_loaded(file_name, spec, select=False, dirty=False).added[0]
    tv._uid_to_iid[item.uid] = 'I_ITEM'
    tv._iid_to_uid['I_ITEM'] = item.uid

    tip = tv.tooltip_text_for('cell', 'name', 'I_ITEM')
    if expected is not None:
        assert expected in tip
    for token in forbidden:
        assert token not in tip


def test_history_treeview_natural_width_tracks_longest_name(tk_root):
    gui = make_headless_plot_gui(refresh_type=RefreshType.DISABLED)
    tv = HistoryTreeview(tk_root, callbacks=gui._make_history_callbacks())

    base_w = tv.natural_width()
    short_spec = make_spectrum({500: 100.0}, name='A')
    short_item = gui._state.add_loaded(None, short_spec, dirty=False).added[0]
    tv.add_item(short_item, select=True)
    short_w = tv.natural_width()
    assert short_w > base_w

    long_name = '2026-12-16_01-00-00_Very_Long_Spectrum_Measurement_Name_XYZ'
    long_spec = make_spectrum({500: 100.0}, name=long_name)
    long_item = gui._state.add_loaded(None, long_spec, dirty=False).added[0]
    tv.add_item(long_item, select=True)
    long_w = tv.natural_width()
    assert long_w > short_w + 150

    bold_font = tkfont.nametofont('TkDefaultFont').copy()
    bold_font.configure(weight='bold')
    assert long_w > bold_font.measure(long_item.spectrum.graph_title()) + 70

    # Removing the long entry shrinks natural_width back to short_w
    tv.delete_item(long_item)
    assert tv.natural_width() == short_w


def _make_recording_history_item_and_callbacks(name: str):
    calls = []
    item = CapturedSpectrum(
        spectrum=make_spectrum({500: 120.0}, name=name),
        visible=True,
        locked=False,
        dirty=True,
    )
    uid = item.uid
    callbacks = HistoryCallbacks(
        on_select=lambda uids: calls.append(('select', uids)),
        on_visibility_change=lambda uids, mode='toggle': calls.append(('vis', uids, mode)),
        on_locked_change=lambda uids, mode='toggle': calls.append(('lock', uids, mode)),
        on_reference_change=lambda uids, mode='toggle': calls.append(('ref', uids, mode)),
        on_dark_change=lambda uids, mode='toggle': calls.append(('dark', uids, mode)),
        on_save=lambda uids: calls.append(('save', uids)),
        on_rename=lambda uids: calls.append(('rename', uids)),
        on_delete=lambda uids: calls.append(('delete', uids)),
        on_add_files=lambda: calls.append(('add_files',)),
        get_item=lambda requested: item if requested == uid else None,
    )
    return item, callbacks, calls


def test_history_treeview_standalone_callback_dispatch_without_plot_gui(tk_root):
    item, callbacks, calls = _make_recording_history_item_and_callbacks('Standalone')
    uid = item.uid

    tv = HistoryTreeview(tk_root, callbacks=callbacks)
    tv.add_item(item, select=True)
    iid = tv._uid_to_iid[uid]
    tv.selection_set((iid,))

    assert 'Standalone' in tv.tooltip_text_for('cell', 'name', iid)

    tv._on_select(SimpleNamespace())
    tv._on_vis_toggle(SimpleNamespace())
    tv._on_lock_toggle(SimpleNamespace())
    tv._on_ref_toggle(SimpleNamespace())
    tv._on_dark_toggle(SimpleNamespace())
    tv._on_save(SimpleNamespace())
    tv._on_rename(SimpleNamespace())
    tv._on_delete(SimpleNamespace())

    tv.identify_region = lambda _x, _y: 'nothing'
    tv.identify_column = lambda _x: '#0'
    tv._on_double_click(SimpleNamespace(x=5, y=5, num=1))

    locked_x = tv._metrics.slot_center_x('locked')
    tv.identify_region = lambda _x, _y: 'tree'
    tv.identify_row = lambda _y: iid
    tv.identify_column = lambda _x: '#0'
    tv.bbox = lambda _iid, _col='#0': (0, 20, tv._metrics.column_width, 20)
    tv._on_double_click(SimpleNamespace(x=locked_x, y=25, num=1, state=0))

    assert calls == [
        ('select', [uid]),
        ('vis', [uid], 'toggle'),
        ('lock', [uid], 'toggle'),
        ('ref', [uid], 'toggle'),
        ('dark', [uid], 'toggle'),
        ('save', [uid]),
        ('rename', [uid]),
        ('delete', [uid]),
        ('add_files',),
        ('lock', [uid], 'toggle'),
    ]


def test_history_treeview_shortcut_registry_and_legend(tk_root):
    from tobes_ui.history_treeview import (  # pylint: disable=import-outside-toplevel
        _HISTORY_SHORTCUTS,
        _HISTORY_SHORTCUTS_WITH_DARK,
    )
    from tobes_ui.ui_elements import ShortcutRegistry  # pylint: disable=import-outside-toplevel

    assert all(
        f'={label}' in _HISTORY_SHORTCUTS
        for _name, label, _method, _seqs, show in HistoryTreeview.SHORTCUT_DEFS
        if show
    )
    assert 'Ctrl+O=Load' in _HISTORY_SHORTCUTS
    assert 'S=Save' in _HISTORY_SHORTCUTS
    assert 'D=Dark' not in _HISTORY_SHORTCUTS
    assert 'D=Dark' in _HISTORY_SHORTCUTS_WITH_DARK

    for text in (_HISTORY_SHORTCUTS, _HISTORY_SHORTCUTS_WITH_DARK):
        shortcut_lines = text.splitlines()
        assert len(shortcut_lines) >= 3
        assert max(len(line) for line in shortcut_lines) < 60

    item, callbacks, calls = _make_recording_history_item_and_callbacks('Shortcut Probe')
    uid = item.uid

    registry = ShortcutRegistry()
    tv = HistoryTreeview(tk_root, callbacks=callbacks, shortcut_registry=registry)
    tv.add_item(item, select=True)
    iid = tv._uid_to_iid[uid]
    tv.selection_set((iid,))

    expected_sequences = {
        seq for _n, _l, _m, seqs, _s in HistoryTreeview.SHORTCUT_DEFS for seq in seqs
    }
    assert registry.sequences_for(tv) == expected_sequences
    assert len(expected_sequences) == 17

    specs_by_name = {spec.name: spec for spec in registry.entries(tv)}
    for action_name in (
        'history_select',
        'history_vis_toggle',
        'history_lock_toggle',
        'history_ref_toggle',
        'history_dark_toggle',
        'history_save',
        'history_rename',
        'history_delete',
        'history_select_all',
    ):
        specs_by_name[action_name].callback()
    assert list(tv.selection()) == [iid]
    specs_by_name['history_clear_selection'].callback()
    assert not tv.selection()

    assert calls == [
        ('select', [uid]),
        ('vis', [uid], 'toggle'),
        ('lock', [uid], 'toggle'),
        ('ref', [uid], 'toggle'),
        ('dark', [uid], 'toggle'),
        ('save', [uid]),
        ('rename', [uid]),
        ('delete', [uid]),
    ]


def test_history_treeview_badge_column_scales_at_200_percent_dpi_and_refresh(tk_root):
    from tobes_ui.plot_view import HistoryWidgets, PlotView  # pylint: disable=import-outside-toplevel

    orig_scaling = float(tk_root.tk.call('tk', 'scaling'))
    try:
        tk_root.tk.call('tk', 'scaling', 96.0 / 72.0)
        tv = HistoryTreeview(tk_root)
        spec = make_spectrum({500: 100.0}, name='Scale Probe')
        item = CapturedSpectrum(spectrum=spec, visible=True, locked=True, dirty=True)
        tv.add_item(item, select=True)
        iid = tv._uid_to_iid[item.uid]

        base_metrics = compute_badge_metrics(1.0)
        base_col0_w = int(tv.column('#0')['width'])
        assert base_col0_w == base_metrics.column_width
        old_header_photo = tv._badge_cache.header_photo()
        old_row_photo = tv._badge_cache.row_photo(tv._iid_to_badge_state[iid])

        tk_root.tk.call('tk', 'scaling', 192.0 / 72.0)
        tv.refresh_columns()
        fresh_tv = HistoryTreeview(tk_root)

        hi_metrics = compute_badge_metrics(2.0)
        assert int(tv.column('#0')['width']) == hi_metrics.column_width
        assert int(tv.column('#0')['minwidth']) == hi_metrics.column_width
        assert int(tv.column('#0')['width']) > base_col0_w
        assert int(fresh_tv.column('#0')['width']) == hi_metrics.column_width
        assert int(tv.column('name')['minwidth']) >= 120

        # Row and heading images are regenerated at the new DPI
        new_header_photo = tv._badge_cache.header_photo()
        new_row_photo = tv._badge_cache.row_photo(tv._iid_to_badge_state[iid])
        assert new_header_photo is not old_header_photo
        assert new_row_photo is not old_row_photo
        assert new_header_photo.width() == hi_metrics.strip_width
        assert new_row_photo.height() == hi_metrics.strip_height

        # Explicit rowheight accommodates scaled strip height
        style = ttk.Style(tk_root)
        rowheight = int(style.lookup('History.Treeview', 'rowheight'))
        assert rowheight >= hi_metrics.strip_height + 8

        # PlotView.on_dpi_change invokes table.refresh_columns()
        refreshed = []
        view = PlotView(tk_root)
        view.history = HistoryWidgets(
            table=SimpleNamespace(refresh_columns=lambda: refreshed.append(True))
        )
        view.on_dpi_change()
        assert refreshed == [True]
    finally:
        tk_root.tk.call('tk', 'scaling', orig_scaling)


def _menu_labels_and_invoke(menu: tk.Menu) -> tuple[list[str], dict[str, int]]:
    end = menu.index('end')
    if end is None:
        return ([], {})
    labels = []
    index_by_label = {}
    for idx in range(end + 1):
        if menu.type(idx) == 'separator':
            continue
        label = str(menu.entrycget(idx, 'label'))
        labels.append(label)
        index_by_label[label] = idx
    return (labels, index_by_label)


def _make_context_menu_fixture(tk_root):
    calls = []
    item_a = CapturedSpectrum(
        spectrum=make_spectrum({500: 100.0}, name='Alpha'),
        visible=True,
        locked=False,
        dirty=True,
    )
    item_b = CapturedSpectrum(
        spectrum=make_spectrum({500: 200.0}, name='Beta'),
        visible=False,
        locked=True,
        dirty=False,
    )
    items = {item_a.uid: item_a, item_b.uid: item_b}
    ref_uids: set[int] = set()
    dark_uids: set[int] = set()

    callbacks = HistoryCallbacks(
        on_select=lambda uids: calls.append(('select', uids)),
        on_visibility_change=lambda uids, mode='toggle': calls.append(('vis', uids, mode)),
        on_locked_change=lambda uids, mode='toggle': calls.append(('lock', uids, mode)),
        on_reference_change=lambda uids, mode='toggle': calls.append(('ref', uids, mode)),
        on_dark_change=lambda uids, mode='toggle': calls.append(('dark', uids, mode)),
        on_save=lambda uids, only_dirty=False: calls.append(('save', uids, only_dirty)),
        on_rename=lambda uids: calls.append(('rename', uids)),
        on_delete=lambda uids: calls.append(('delete', uids)),
        on_add_files=lambda: calls.append(('add_files',)),
        get_item=items.get,
        is_reference=lambda uid: uid in ref_uids,
        is_dark=lambda uid: uid in dark_uids,
    )
    tv = HistoryTreeview(tk_root, callbacks=callbacks)
    tv.add_item(item_a)
    tv.add_item(item_b)
    return tv, item_a, item_b, ref_uids, dark_uids, calls


def test_history_treeview_single_and_multi_row_context_menu(tk_root):
    tv, item_a, item_b, ref_uids, dark_uids, calls = _make_context_menu_fixture(tk_root)
    iid_a = tv._uid_to_iid[item_a.uid]
    iid_b = tv._uid_to_iid[item_b.uid]
    ref_uids.add(item_a.uid)
    dark_uids.add(item_b.uid)

    # Right-clicking unselected row selects it and builds single-row menu for item_a
    tv.selection_set((iid_b,))
    menu_a = tv.build_context_menu('tree', 'visible', iid_a)
    assert menu_a is not None
    assert list(tv.selection()) == [iid_a]
    labels_a, idx_a = _menu_labels_and_invoke(menu_a)
    assert labels_a == [
        'Select as active',
        'Hide in overlays',
        'Lock',
        'Clear Reference',
        'Set as Dark (D)',
        'Save…',
        'Rename…',
        'Remove',
    ]
    for label in labels_a:
        menu_a.invoke(idx_a[label])
    assert calls == [
        ('select', [item_a.uid]),
        ('vis', [item_a.uid], 'toggle'),
        ('lock', [item_a.uid], 'toggle'),
        ('ref', [item_a.uid], 'toggle'),
        ('dark', [item_a.uid], 'toggle'),
        ('save', [item_a.uid], False),
        ('rename', [item_a.uid]),
        ('delete', [item_a.uid]),
    ]
    menu_a.destroy()

    # Hidden, locked, dark item shows inverted labels
    calls.clear()
    menu_b = tv.build_context_menu('cell', 'name', iid_b)
    assert menu_b is not None
    assert list(tv.selection()) == [iid_b]
    labels_b, _idx_b = _menu_labels_and_invoke(menu_b)
    assert 'Show in overlays' in labels_b
    assert 'Unlock' in labels_b
    assert 'Set as Reference (R)' in labels_b
    assert 'Clear Dark' in labels_b
    menu_b.destroy()

    # Multi-selection row menu preserves selection and invokes callbacks for all selected UIDs
    tv.selection_set((iid_a, iid_b))
    multi = tv.build_context_menu('tree', 'name', iid_a)
    assert multi is not None
    assert set(tv.selection()) == {iid_a, iid_b}
    multi_labels, multi_idx = _menu_labels_and_invoke(multi)
    assert multi_labels == [
        'Show selected (2)',
        'Hide selected (2)',
        'Lock selected (2)',
        'Unlock selected (2)',
        'Save selected (2)',
        'Remove selected (2)',
    ]
    for label in multi_labels:
        multi.invoke(multi_idx[label])
    both = [item_a.uid, item_b.uid]
    assert calls == [
        ('vis', both, 'set'),
        ('vis', both, 'unset'),
        ('lock', both, 'set'),
        ('lock', both, 'unset'),
        ('save', both, False),
        ('delete', both),
    ]
    multi.destroy()


def test_history_treeview_heading_and_empty_area_context_menus(tk_root):
    tv, item_a, item_b, ref_uids, dark_uids, calls = _make_context_menu_fixture(tk_root)
    popped = []
    tv._popup_menu = lambda menu, event: popped.append((menu, event))
    both = [item_a.uid, item_b.uid]

    # Direct right-clicks on visible/locked/unsaved headings dispatch without creating a menu
    tv.identify_region = lambda _x, _y: 'heading'
    tv.identify_column = lambda _x: '#0'
    for slot in ('visible', 'locked', 'unsaved'):
        assert tv.build_context_menu('heading', slot, None) is None
        tv._on_click(SimpleNamespace(x=tv._metrics.slot_center_x(slot), y=5, num=3,
                                     x_root=10, y_root=10))
    assert calls == [
        ('vis', both, 'unset'),
        ('lock', both, 'unset'),
        ('save', both, True),
    ]
    assert not popped

    # Role heading: direct clear when only Reference (or only Dark) is active
    role_x = tv._metrics.slot_center_x('role')
    calls.clear()
    ref_uids.add(item_a.uid)
    assert tv.build_context_menu('heading', 'role', None) is None
    tv._on_click(SimpleNamespace(x=role_x, y=5, num=3, x_root=10, y_root=10))
    assert calls == [('ref', None, 'unset'), ('dark', None, 'unset')]
    assert not popped

    calls.clear()
    ref_uids.clear()
    dark_uids.add(item_b.uid)
    assert tv.build_context_menu('heading', 'role', None) is None
    tv._on_click(SimpleNamespace(x=role_x, y=5, num=3, x_root=10, y_root=10))
    assert calls == [('ref', None, 'unset'), ('dark', None, 'unset')]
    assert not popped

    # Role heading: disambiguation menu when BOTH Reference and Dark are active
    calls.clear()
    ref_uids.add(item_a.uid)
    tv._on_click(SimpleNamespace(x=role_x, y=5, num=3, x_root=10, y_root=10))
    assert len(popped) == 1
    role_menu = popped.pop()[0]
    role_labels, role_idx = _menu_labels_and_invoke(role_menu)
    assert role_labels == ['Clear Reference', 'Clear Dark', 'Clear Both']
    for label in role_labels:
        role_menu.invoke(role_idx[label])
    assert calls == [
        ('ref', None, 'unset'),
        ('dark', None, 'unset'),
        ('ref', None, 'unset'),
        ('dark', None, 'unset'),
    ]

    # Bulk menu on Name heading and empty 'nothing' region
    for region, col_id, col_key in (('heading', '#1', 'name'), ('nothing', '#0', None)):
        calls.clear()
        tv.identify_region = lambda _x, _y, r=region: r
        tv.identify_column = lambda _x, c=col_id: c
        tv._on_click(SimpleNamespace(x=10, y=5, num=3, x_root=10, y_root=10))
        assert len(popped) == 1
        bulk_menu = popped.pop()[0]
        assert col_key in ('name', None)
        bulk_labels, bulk_idx = _menu_labels_and_invoke(bulk_menu)
        assert bulk_labels == [
            'Show all in overlays',
            'Hide all in overlays',
            'Lock all',
            'Unlock all',
            'Save all unsaved',
            'Clear Reference',
            'Clear Dark',
            'Load spectra…',
        ]
        for label in bulk_labels:
            bulk_menu.invoke(bulk_idx[label])
        assert calls == [
            ('vis', both, 'set'),
            ('vis', both, 'unset'),
            ('lock', both, 'set'),
            ('lock', both, 'unset'),
            ('save', both, True),
            ('ref', None, 'unset'),
            ('dark', None, 'unset'),
            ('add_files',),
        ]
    tv._destroy_context_menu()


def test_history_treeview_unsaved_heading_vs_row_double_click(tk_root):
    tv, item_a, item_b, _ref_uids, _dark_uids, calls = _make_context_menu_fixture(tk_root)
    both = [item_a.uid, item_b.uid]
    unsaved_x = tv._metrics.slot_center_x('unsaved')

    # Heading click is "Save all unsaved" -> only_dirty=True
    tv.identify_region = lambda _x, _y: 'heading'
    tv.identify_column = lambda _x: '#0'
    tv._on_click(SimpleNamespace(x=unsaved_x, y=5, num=1, x_root=10, y_root=10))
    assert calls == [('save', both, True)]

    # Row unsaved-badge double-click is explicit save -> only_dirty=False
    calls.clear()
    iid_a = tv._uid_to_iid[item_a.uid]
    tv.identify_region = lambda _x, _y: 'tree'
    tv.identify_row = lambda _y: iid_a
    tv.bbox = lambda _iid, _col='#0': (0, 20, tv._metrics.column_width, 20)
    tv._on_double_click(SimpleNamespace(x=unsaved_x, y=25, num=1, state=0))
    assert calls == [('save', [item_a.uid], False)]


def test_history_treeview_selection_swaps_and_preserves_selected_badges(tk_root):
    tv, item_a, item_b, _ref_uids, _dark_uids, _calls = _make_context_menu_fixture(tk_root)
    iid_a = tv._uid_to_iid[item_a.uid]
    iid_b = tv._uid_to_iid[item_b.uid]

    assert tv._iid_to_badge_state[iid_a].selected is False
    assert tv._iid_to_badge_state[iid_b].selected is False
    unselected_img_a = str(tv.item(iid_a, 'image'))

    tv.selection_set((iid_a,))
    tv.event_generate('<<TreeviewSelect>>')
    tk_root.update_idletasks()
    assert tv._iid_to_badge_state[iid_a].selected is True
    assert tv._iid_to_badge_state[iid_b].selected is False
    selected_img_a = str(tv.item(iid_a, 'image'))
    assert selected_img_a != unselected_img_a

    # update_item and refresh_columns preserve selected=True
    item_a.locked = True
    tv.update_item(item_a)
    assert tv._iid_to_badge_state[iid_a].selected is True
    assert tv._iid_to_badge_state[iid_a].locked is True

    tv.refresh_columns()
    assert tv._iid_to_badge_state[iid_a].selected is True
    assert tv._iid_to_badge_state[iid_b].selected is False

    # _on_focus_out clears selection and restores unselected badge state
    tv._on_focus_out(SimpleNamespace())
    assert not tv.selection()
    assert tv._iid_to_badge_state[iid_a].selected is False


def test_history_treeview_context_menu_disables_current_and_live_actions(tk_root):
    from tobes_ui.captured_spectrum import LiveCapturedSpectrum  # pylint: disable=import-outside-toplevel

    calls = []
    live_item = LiveCapturedSpectrum(
        spectrum_callable=lambda: make_spectrum({500: 50.0}, name=None),
        visible=True,
        locked=True,
        dirty=True,
    )
    hist_item = CapturedSpectrum(
        spectrum=make_spectrum({500: 100.0}, name='Hist'),
        visible=True,
        locked=False,
        dirty=False,
    )
    items = {live_item.uid: live_item, hist_item.uid: hist_item}
    callbacks = HistoryCallbacks(
        on_select=lambda uids: calls.append(('select', uids)),
        on_visibility_change=lambda uids, mode='toggle': calls.append(('vis', uids, mode)),
        on_locked_change=lambda uids, mode='toggle': calls.append(('lock', uids, mode)),
        on_reference_change=lambda uids, mode='toggle': calls.append(('ref', uids, mode)),
        on_dark_change=lambda uids, mode='toggle': calls.append(('dark', uids, mode)),
        on_save=lambda uids: calls.append(('save', uids)),
        on_rename=lambda uids: calls.append(('rename', uids)),
        on_delete=lambda uids: calls.append(('delete', uids)),
        get_item=items.get,
    )
    tv = HistoryTreeview(tk_root, callbacks=callbacks)
    tv.add_item(live_item)
    tv.add_item(hist_item)
    iid_live = tv._uid_to_iid[live_item.uid]
    iid_hist = tv._uid_to_iid[hist_item.uid]

    def _states(menu: tk.Menu) -> dict[str, str]:
        labels, idxs = _menu_labels_and_invoke(menu)
        return {label: str(menu.entrycget(idxs[label], 'state')) for label in labels}

    # Current non-live item: Select & Hide disabled; invoke does not fire callbacks
    tv.select_item(hist_item)
    menu = tv.build_context_menu('tree', 'name', iid_hist)
    assert menu is not None
    states = _states(menu)
    assert states['Select as active'] == 'disabled'
    assert states['Hide in overlays'] == 'disabled'
    for enabled in ('Lock', 'Set as Reference (R)', 'Set as Dark (D)', 'Save…', 'Rename…',
                    'Remove'):
        assert states[enabled] == 'normal'
    _labels, idxs = _menu_labels_and_invoke(menu)
    menu.invoke(idxs['Select as active'])
    menu.invoke(idxs['Hide in overlays'])
    assert not calls
    menu.destroy()

    # Non-current live item: Select & Hide enabled; Unlock & Remove disabled
    live_menu = tv.build_context_menu('tree', 'name', iid_live)
    assert live_menu is not None
    live_states = _states(live_menu)
    assert live_states['Select as active'] == 'normal'
    assert live_states['Hide in overlays'] == 'normal'
    assert live_states['Unlock'] == 'disabled'
    assert live_states['Remove'] == 'disabled'
    for enabled in ('Set as Reference (R)', 'Set as Dark (D)', 'Save…', 'Rename…'):
        assert live_states[enabled] == 'normal'
    live_menu.destroy()

    # Current live item: Select, Hide, Unlock, and Remove are all disabled
    tv.select_item(live_item)
    cur_live_menu = tv.build_context_menu('tree', 'name', iid_live)
    assert cur_live_menu is not None
    cur_live_states = _states(cur_live_menu)
    for disabled in ('Select as active', 'Hide in overlays', 'Unlock', 'Remove'):
        assert cur_live_states[disabled] == 'disabled'
    for enabled in ('Set as Reference (R)', 'Set as Dark (D)', 'Save…', 'Rename…'):
        assert cur_live_states[enabled] == 'normal'
    cur_live_menu.destroy()


def test_history_treeview_context_menu_dismisses_on_click_away(tk_root):
    win = tk.Toplevel(tk_root)
    win.overrideredirect(True)
    win.geometry('+40+40')
    try:
        btn_clicks: list[int] = []
        tv, item_a, _item_b, _refs, _darks, _calls = _make_context_menu_fixture(win)
        tv.pack(side='left', fill='both', expand=True)
        btn = ttk.Button(win, text='Other', command=lambda: btn_clicks.append(1))
        btn.pack(side='right', padx=10, pady=10)
        win.update()

        iid_a = tv._uid_to_iid[item_a.uid]
        box = tv.bbox(iid_a, 'name')
        assert box
        row_x = box[0] + max(4, box[2] // 4)
        row_y = box[1] + max(2, box[3] // 2)
        root_x = tv.winfo_rootx() + row_x
        root_y = tv.winfo_rooty() + row_y

        tv.focus_force()
        win.update()

        result = tv._on_click(
            SimpleNamespace(x=row_x, y=row_y, x_root=root_x, y_root=root_y, num=3)
        )
        win.update()
        assert result == 'break'
        menu = tv._context_menu
        assert menu is not None
        assert menu.winfo_ismapped() == 1
        assert list(tv.selection()) == [iid_a]
        if win.tk.call('tk', 'windowingsystem') == 'x11':
            assert win.grab_current() == menu

        # Click outside the menu over the sibling button coordinates
        out_rx = btn.winfo_rootx() + btn.winfo_width() // 2
        out_ry = btn.winfo_rooty() + btn.winfo_height() // 2
        out_x = out_rx - menu.winfo_rootx()
        out_y = out_ry - menu.winfo_rooty()
        menu.event_generate('<ButtonPress-1>', x=out_x, y=out_y, rootx=out_rx, rooty=out_ry)
        menu.event_generate('<ButtonRelease-1>', x=out_x, y=out_y, rootx=out_rx, rooty=out_ry)
        win.update()

        assert menu.winfo_ismapped() == 0
        assert win.grab_current() is None
        assert not btn_clicks
    finally:
        win.destroy()


def _assert_row_fully_visible(tv: HistoryTreeview, iid: str) -> tuple[int, int, int, int]:
    box = tv.bbox(iid)
    assert box, f'expected row {iid!r} to be visible inside viewport (yview={tv.yview()})'
    assert box[1] >= 0
    assert box[1] + box[3] <= tv.winfo_height(), (
        f'row {iid!r} clipped at bottom: box={box}, height={tv.winfo_height()}, '
        f'yview={tv.yview()}'
    )
    return box


def _make_scroll_items(count: int) -> list[CapturedSpectrum]:
    return [
        CapturedSpectrum(spectrum=make_spectrum({400: 10.0, 550: 100.0}, name=f'Item {idx:02d}'))
        for idx in range(count)
    ]


def _assert_step_through(win, tv: HistoryTreeview, items: list[CapturedSpectrum]) -> None:
    for idx in (*range(13), *range(12, -1, -1)):
        tv.select_item(items[idx])
        win.update_idletasks()
        _assert_row_fully_visible(tv, tv._uid_to_iid[items[idx].uid])


def test_history_treeview_scrolls_current_item_into_view(tk_root):
    win = tk.Toplevel(tk_root)
    win.overrideredirect(True)
    win.geometry('+40+40')
    try:
        tv = HistoryTreeview(win)
        tv.pack(fill='both', expand=True)
        items = _make_scroll_items(30)
        for item in items:
            tv.add_item(item, select=False)
        win.update()

        first_iid = tv._uid_to_iid[items[0].uid]
        box0 = tv.bbox(first_iid)
        assert box0
        heading_y, row_h = box0[1], box0[3]
        assert row_h > 0

        # Non-integer row capacity (5 full rows + ~1/3 row) triggers bottom clipping on raw see()
        partial_h = heading_y + 5 * row_h + max(2, row_h // 3)
        win_w = max(220, tv.winfo_reqwidth())
        win.geometry(f'{win_w}x{partial_h}+40+40')
        win.update()

        # Jump to last, back to first, then step down past the viewport and back up
        for target in (items[-1], items[0]):
            tv.select_item(target)
            win.update_idletasks()
            _assert_row_fully_visible(tv, tv._uid_to_iid[target.uid])
        _assert_step_through(win, tv, items)

        # Manual scroll preserved when select_item re-selects the already-current row
        tv.yview_moveto(1.0)
        win.update_idletasks()
        scrolled_yview = tv.yview()
        assert not tv.bbox(first_iid)
        tv.select_item(items[0])
        win.update_idletasks()
        assert tv.yview() == scrolled_yview

        # Explicit see_current() brings the already-current row back into view
        tv.see_current()
        win.update_idletasks()
        _assert_row_fully_visible(tv, first_iid)

        # Empty/None selection is a safe no-op
        tv.select_item(None)
        tv.see_current()
        win.update_idletasks()
        assert tv._current_iid is None

        # Tiny viewport shorter than heading + 1 row keeps active row visible (bbox non-empty)
        tiny_h = max(heading_y + 4, heading_y + max(1, row_h // 2))
        win.geometry(f'{win_w}x{tiny_h}+40+40')
        win.update()
        tv.select_item(items[-1])
        win.update_idletasks()
        assert tv.bbox(tv._uid_to_iid[items[-1].uid])
    finally:
        win.destroy()


def _make_live_scroll_gui(win, tmp_path):
    from tobes_ui.app_settings import (  # pylint: disable=import-outside-toplevel
        AppSettings,
        AppSettingsStore,
    )
    from tobes_ui.graph_options import GraphOptionsStore  # pylint: disable=import-outside-toplevel
    from tobes_ui.new_plot import PlotGUI  # pylint: disable=import-outside-toplevel

    store = AppSettingsStore(path=tmp_path / 'settings.json')
    store.save(AppSettings(remember_ui_state=False, window_geometry_mode='off', auto_capture=False))
    initial_data = {
        f'spec_{idx:02d}': make_spectrum({400: 10.0 + idx, 550: 100.0}, name=f'Spec {idx:02d}')
        for idx in range(28)
    }
    return PlotGUI(
        win,
        None,
        initial_data=initial_data,
        refresh_type=RefreshType.NONE,
        settings_store=store,
        graph_options_store=GraphOptionsStore(),
    )


def _assert_gui_current_visible(win, gui) -> None:
    win.update_idletasks()
    cur = gui._state.current
    assert cur is not None
    tv = gui._view.history.table
    _assert_row_fully_visible(tv, tv._uid_to_iid[cur.uid])


def _assert_repeat_start_reveals(win, gui, first_cur_iid: str, trigger) -> None:
    tv = gui._view.history.table
    tv.yview_moveto(1.0)
    win.update_idletasks()
    assert not tv.bbox(first_cur_iid)
    trigger()
    _assert_gui_current_visible(win, gui)


def test_plot_gui_history_navigation_buttons_and_hotkeys_scroll_treeview(tk_root, tmp_path):
    win = tk.Toplevel(tk_root)
    win.overrideredirect(True)
    gui = _make_live_scroll_gui(win, tmp_path)
    try:
        tv = gui._view.history.table
        gui.action_show_history_panel(True)
        gui._process_spectrum(make_spectrum({400: 5.0, 550: 90.0}, name='Live'), True)
        win.update()

        first_iid = tv.get_children()[0]
        box0 = tv.bbox(first_iid)
        assert box0
        overhead_h = max(0, win.winfo_height() - tv.winfo_height())
        target_h = overhead_h + box0[1] + 6 * box0[3] + max(2, box0[3] // 3)
        win.geometry(f'{max(900, win.winfo_reqwidth())}x{target_h}+40+40')
        win.update()

        buttons = gui._view.history.buttons
        for name in (
            'history_start_button',
            'history_forward_button',
            'history_end_button',
            'history_back_button',
            'last_spectrum_button',
        ):
            buttons[name].trigger()
            _assert_gui_current_visible(win, gui)

        win.focus_force()
        win.update()
        for seq in ('<Alt-Home>', '<Alt-Right>', '<Alt-End>', '<Alt-Left>', '<Control-l>'):
            win.event_generate(seq)
            win.update()
            _assert_gui_current_visible(win, gui)

        # Already at first item + manually scrolled away: Start button/hotkey scrolls back
        buttons['history_start_button'].trigger()
        win.update_idletasks()
        first_cur = gui._state.current
        assert first_cur is not None
        first_cur_iid = tv._uid_to_iid[first_cur.uid]
        _assert_repeat_start_reveals(
            win, gui, first_cur_iid, buttons['history_start_button'].trigger
        )
        _assert_repeat_start_reveals(
            win, gui, first_cur_iid, lambda: (win.event_generate('<Alt-Home>'), win.update())
        )

        # Toggling visibility on a scrolled-to non-current item preserves manual scroll
        tv.yview_moveto(1.0)
        win.update_idletasks()
        scrolled_yview = tv.yview()
        gui.action_visibility_change([gui._state.history.entries()[-1].uid], mode='toggle')
        win.update_idletasks()
        assert tv.yview() == scrolled_yview
        assert not tv.bbox(first_cur_iid)
    finally:
        gui.close()
        if win.winfo_exists():
            win.destroy()


def test_history_treeview_color_swatch_slot_lifecycle(tk_root):
    tv, item_a, item_b, _ref_uids, _dark_uids, calls = _make_context_menu_fixture(tk_root)
    iid_a = tv._uid_to_iid[item_a.uid]
    iid_b = tv._uid_to_iid[item_b.uid]

    base_metrics = compute_badge_metrics(float(tv._metrics.scale))
    color_metrics = compute_badge_metrics(float(tv._metrics.scale), include_color=True)
    assert int(tv.column('#0')['width']) == base_metrics.column_width

    # Enabling color slot widens #0 and populates per-row BadgeState.color
    assert tv.set_item_colors({item_a.uid: '#1f77b4'}) is True
    assert int(tv.column('#0')['width']) == color_metrics.column_width
    assert int(tv.column('#0')['minwidth']) == color_metrics.column_width
    assert tv._iid_to_badge_state[iid_a].color == '#1f77b4'
    assert tv._iid_to_badge_state[iid_b].color is None

    # refresh_columns preserves the active 5-slot layout
    tv.refresh_columns()
    assert int(tv.column('#0')['width']) == color_metrics.column_width
    assert tv._iid_to_badge_state[iid_a].color == '#1f77b4'

    # Updating colors without changing slot visibility returns False and updates target row
    img_a_before = str(tv.item(iid_a, 'image'))
    assert tv.set_item_colors({item_a.uid: '#1f77b4'}) is False
    assert tv.set_item_colors({item_a.uid: '#d62728', item_b.uid: '#2ca02c'}) is False
    assert tv._iid_to_badge_state[iid_a].color == '#d62728'
    assert tv._iid_to_badge_state[iid_b].color == '#2ca02c'
    assert str(tv.item(iid_a, 'image')) != img_a_before

    # Color slot tooltip and double-click selection
    assert 'Color:' in tv.tooltip_text_for('heading', 'color', None)
    assert 'Overlay curve color' in tv.tooltip_text_for('tree', 'color', iid_a)
    color_x = tv._metrics.slot_center_x('color')
    tv.identify_region = lambda _x, _y: 'tree'
    tv.identify_row = lambda _y: iid_b
    tv.identify_column = lambda _x: '#0'
    tv.bbox = lambda _iid, _col='#0': (0, 20, tv._metrics.column_width, 20)
    tv._on_double_click(SimpleNamespace(x=color_x, y=25, num=1, state=0))
    assert calls == [('select', [item_b.uid])]

    # Disabling color slot (non-Overlay graph) shrinks #0 back and clears colors
    assert tv.set_item_colors(None) is True
    assert int(tv.column('#0')['width']) == base_metrics.column_width
    assert tv._iid_to_badge_state[iid_a].color is None
    assert tv._iid_to_badge_state[iid_b].color is None
