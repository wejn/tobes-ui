"""Unit and live-Tk tests for HistoryTreeview column sizing and dynamic tooltips."""

import tkinter as tk
from tkinter import font as tkfont
from types import SimpleNamespace

import pytest

from tobes_ui.common_gui import ui_dpi_scale
from tobes_ui.history_treeview import HistoryCallbacks, HistoryTreeview
from tobes_ui.types import RefreshType

from tests.gui_helpers import make_headless_plot_gui
from tests.test_graph_options import make_spectrum

# pylint: disable=missing-function-docstring,protected-access,too-many-locals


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


def test_history_treeview_flag_columns_minwidth_and_live_tooltip_lifecycle(tk_root):
    gui = make_headless_plot_gui(refresh_type=RefreshType.DISABLED)
    tv = HistoryTreeview(tk_root, callbacks=gui._make_history_callbacks())

    default_font = tkfont.nametofont('TkDefaultFont')
    bold_font = default_font.copy()
    bold_font.configure(weight='bold')
    fonts = (default_font, bold_font, tkfont.nametofont('TkHeadingFont'))
    scale = ui_dpi_scale(tk_root)
    pad = int(round(12 * scale))
    floor = int(round(16 * scale))

    for col_key in ('visible', 'locked', 'dirty', 'reference'):
        cfg = HistoryTreeview.HISTORY_COLUMNS[col_key]
        col_info = tv.column(col_key)
        expected_glyph_max = max(
            f.measure(s) for f in fonts for s in (cfg.text, *cfg.sample_values)
        )
        expected_w = max(floor, expected_glyph_max + pad)
        assert int(col_info['stretch']) == 0
        assert int(col_info['width']) == int(col_info['minwidth'])
        assert int(col_info['width']) == expected_w

    name_info = tv.column('name')
    assert int(name_info['stretch']) == 1
    assert int(name_info['minwidth']) >= int(round(60 * scale))

    # Populate a spectrum entry and exercise _tooltip_for_event / DynamicToolTip
    spec = make_spectrum({500: 100.0}, name='Warm Bulb')
    item = gui._state.add_loaded(None, spec, dirty=True).added[0]
    gui._state.set_reference(item.uid, mode='set')
    tv.add_item(item, select=True)

    # Simulate pointer motion on row cell and verify DynamicToolTip schedules/shows/hides
    iid = tv._uid_to_iid[item.uid]
    assert 'R' in tv.item(iid, 'values')
    tv.identify_region = lambda _x, _y: 'cell'
    tv.identify_column = lambda _x: '#3'
    tv.identify_row = lambda _y: iid
    tv._tooltip._on_motion(SimpleNamespace(x=20, y=20, x_root=50, y_root=50))
    assert tv._tooltip.after_id is not None
    assert 'Warm Bulb' in tv._tooltip._last_text
    assert 'Double-click D:' in tv._tooltip._last_text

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

    # Empty / nothing region explains columns, double-click/Ctrl+O loading, and keybindings
    empty_tip = tv.tooltip_text_for('nothing', None, None)
    for token in ('V=Visible', 'L=Locked', 'D=Dirty', 'R=Reference', 'Ctrl+O', 'Enter=Select'):
        assert token in empty_tip

    # All 5 headings return distinct helpful descriptions + keybindings
    for col_key, expected_word in (
        ('visible', 'Visible'),
        ('locked', 'Locked'),
        ('dirty', 'Dirty'),
        ('reference', 'Reference'),
        ('name', 'Name:'),
    ):
        tip = tv.tooltip_text_for('heading', col_key, None)
        assert expected_word in tip
        assert 'Ctrl+O=Load' in tip

    # Cell tooltip reflects live/current/flags + per-column double-click hint
    live_spec = make_spectrum({500: 50.0}, name=None)
    gui._state.record_live(live_spec)
    live_item = gui._state.live_item
    tv._uid_to_iid[live_item.uid] = 'I_LIVE'
    tv._iid_to_uid['I_LIVE'] = live_item.uid
    tv._current_iid = 'I_LIVE'

    live_tip = tv.tooltip_text_for('cell', 'visible', 'I_LIVE')
    assert 'Last acquisition (live)' in live_tip
    assert 'File:' not in live_tip
    assert 'live, current, visible, locked, unsaved' in live_tip
    assert 'Double-click V' in live_tip

    hist_spec = make_spectrum({500: 100.0}, name='Ref Sample')
    added = gui._state.add_loaded(
        'json:/path/to/ref.json', hist_spec, select=False, dirty=False, locked=False
    ).added[0]
    gui._state.set_reference(added.uid, mode='set')
    gui._state.set_visibility(added.uid, mode='unset')
    tv._uid_to_iid[added.uid] = 'I_REF'
    tv._iid_to_uid['I_REF'] = added.uid

    ref_tip = tv.tooltip_text_for('cell', 'reference', 'I_REF')
    assert 'Ref Sample' in ref_tip
    assert 'File: ref.json' in ref_tip
    assert '/path/to/' not in ref_tip
    assert 'json:' not in ref_tip
    assert 'hidden, unlocked, saved, reference' in ref_tip
    assert 'Double-click R' in ref_tip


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
    from tobes_ui.captured_spectrum import CapturedSpectrum  # pylint: disable=import-outside-toplevel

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
    tv._on_save(SimpleNamespace())
    tv._on_rename(SimpleNamespace())
    tv._on_delete(SimpleNamespace())

    tv.identify_region = lambda _x, _y: 'nothing'
    tv.identify_column = lambda _x: '#0'
    tv._on_double_click(SimpleNamespace(x=5, y=5, num=1))

    tv.identify_region = lambda _x, _y: 'cell'
    tv.identify_row = lambda _y: iid
    tv.identify_column = lambda _x: '#2'  # locked
    tv._on_double_click(SimpleNamespace(x=5, y=5, num=1))

    assert calls == [
        ('select', [uid]),
        ('vis', [uid], 'toggle'),
        ('lock', [uid], 'toggle'),
        ('ref', [uid], 'toggle'),
        ('save', [uid]),
        ('rename', [uid]),
        ('delete', [uid]),
        ('add_files',),
        ('lock', [uid], 'toggle'),
    ]


def test_history_treeview_shortcut_registry_and_legend(tk_root):
    from tobes_ui.history_treeview import _HISTORY_SHORTCUTS  # pylint: disable=import-outside-toplevel
    from tobes_ui.ui_elements import ShortcutRegistry  # pylint: disable=import-outside-toplevel

    assert all(
        f'={label}' in _HISTORY_SHORTCUTS
        for _name, label, _method, _seqs, show in HistoryTreeview.SHORTCUT_DEFS
        if show
    )
    assert 'Ctrl+O=Load' in _HISTORY_SHORTCUTS
    shortcut_lines = _HISTORY_SHORTCUTS.splitlines()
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
    assert len(expected_sequences) == 15

    specs_by_name = {spec.name: spec for spec in registry.entries(tv)}
    for action_name in (
        'history_select',
        'history_vis_toggle',
        'history_lock_toggle',
        'history_ref_toggle',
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
        ('save', [uid]),
        ('rename', [uid]),
        ('delete', [uid]),
    ]


def test_history_treeview_flag_columns_scale_at_200_percent_dpi_and_refresh(tk_root):
    from tobes_ui.plot_view import HistoryWidgets, PlotView  # pylint: disable=import-outside-toplevel

    orig_scaling = float(tk_root.tk.call('tk', 'scaling'))
    try:
        tk_root.tk.call('tk', 'scaling', 96.0 / 72.0)
        tv = HistoryTreeview(tk_root)
        base_widths = {
            col_key: int(tv.column(col_key)['width'])
            for col_key in ('visible', 'locked', 'dirty', 'reference')
        }

        tk_root.tk.call('tk', 'scaling', 192.0 / 72.0)
        tv.refresh_columns()
        fresh_tv = HistoryTreeview(tk_root)

        df = tkfont.nametofont('TkDefaultFont')
        hf = tkfont.nametofont('TkHeadingFont')
        bf = df.copy()
        bf.configure(weight='bold')
        fonts = (df, bf, hf)

        for col_key in ('visible', 'locked', 'dirty', 'reference'):
            cfg = HistoryTreeview.HISTORY_COLUMNS[col_key]
            col_info = tv.column(col_key)
            fresh_info = fresh_tv.column(col_key)
            glyph_max = max(
                f.measure(s) for f in fonts for s in (cfg.text, *cfg.sample_values)
            )
            expected_w = max(32, glyph_max + 24)
            assert int(col_info['width']) == int(col_info['minwidth'])
            assert int(col_info['width']) == expected_w
            assert int(col_info['width']) >= base_widths[col_key] + 12
            assert int(fresh_info['width']) == int(col_info['width'])

        assert int(tv.column('name')['minwidth']) >= 120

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
