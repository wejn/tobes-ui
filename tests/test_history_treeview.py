"""Unit and live-Tk tests for HistoryTreeview column sizing and dynamic tooltips."""

import tkinter as tk
from tkinter import font as tkfont
from types import SimpleNamespace

import pytest

from tobes_ui.history_treeview import HistoryTreeview
from tobes_ui.types import RefreshType

from tests.gui_helpers import make_headless_plot_gui
from tests.test_graph_options import make_spectrum

# pylint: disable=missing-function-docstring,protected-access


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
    tv = HistoryTreeview(tk_root, plot_window=gui)

    default_font = tkfont.nametofont('TkDefaultFont')
    bold_font = default_font.copy()
    bold_font.configure(weight='bold')
    fonts = (default_font, bold_font, tkfont.nametofont('TkHeadingFont'))

    for col_key in ('visible', 'locked', 'dirty', 'reference'):
        cfg = HistoryTreeview.HISTORY_COLUMNS[col_key]
        col_info = tv.column(col_key)
        expected_glyph_max = max(
            f.measure(s) for f in fonts for s in (cfg.text, *cfg.sample_values)
        )
        assert int(col_info['stretch']) == 0
        assert int(col_info['width']) == int(col_info['minwidth'])
        assert int(col_info['width']) >= expected_glyph_max
        assert int(col_info['width']) <= expected_glyph_max + 12

    name_info = tv.column('name')
    assert int(name_info['stretch']) == 1
    assert int(name_info['minwidth']) >= 60

    # Populate a spectrum entry and exercise _tooltip_for_event / DynamicToolTip
    spec = make_spectrum({500: 100.0}, name='Warm Bulb')
    item = gui._state.add_loaded(None, spec, dirty=True).added[0]
    gui._state.set_reference(item.uid, mode='set')
    tv.add_item(item, select=True)

    # Simulate pointer motion on row cell and verify DynamicToolTip schedules/shows/hides
    iid = tv._uid_to_iid[item.uid]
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
    tv._plot_window = gui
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
    assert 'live, current, visible, locked, unsaved' in live_tip
    assert 'Double-click V' in live_tip

    hist_spec = make_spectrum({500: 100.0}, name='Ref Sample')
    added = gui._state.add_loaded(
        'json:ref.json', hist_spec, select=False, dirty=False, locked=False
    ).added[0]
    gui._state.set_reference(added.uid, mode='set')
    gui._state.set_visibility(added.uid, mode='unset')
    tv._uid_to_iid[added.uid] = 'I_REF'
    tv._iid_to_uid['I_REF'] = added.uid

    ref_tip = tv.tooltip_text_for('cell', 'reference', 'I_REF')
    assert 'Ref Sample' in ref_tip
    assert 'hidden, unlocked, saved, reference' in ref_tip
    assert 'Double-click R' in ref_tip


def test_history_treeview_natural_width_tracks_longest_name(tk_root):
    gui = make_headless_plot_gui(refresh_type=RefreshType.DISABLED)
    tv = HistoryTreeview(tk_root, plot_window=gui)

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
