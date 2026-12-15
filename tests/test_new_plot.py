"""Headless unit tests for PlotGUI and HistoryTreeview behavior."""

from types import SimpleNamespace

import pytest

from tobes_ui.common import (
    AttrDict,
    SpectrumAggregator,
    SpectrumAggregatorSmoother,
    SpectrumSmoother,
)
from tobes_ui.graph_options import GraphOptionsStore, OptionSpec
from tobes_ui.graphs import Graph, GraphLine, OptionApplyResult, XYGraph
from tobes_ui.history_treeview import HistoryTreeview
from tobes_ui.new_plot import PlotGUI
from tobes_ui.plot_state import PlotState
from tobes_ui.types import GraphType

from tests.test_graph_options import make_canvas, make_spectrum

# pylint: disable=missing-function-docstring,missing-class-docstring,too-few-public-methods,protected-access


class _ZoomRecorder:
    def __init__(self, showing_all=False):
        self.showing_all = showing_all
        self.calls = []

    def update_limits(self, xlim=None, reset_zoom=False):
        self.calls.append((xlim, reset_zoom))


def _make_option_gui(graph, *, graph_type=GraphType.LINE, showing_all=False):
    gui = PlotGUI.__new__(PlotGUI)
    gui._graph = graph
    gui._graph_type = graph_type
    gui._graph_options_store = GraphOptionsStore()
    xaz = _ZoomRecorder(showing_all=showing_all)
    gui._ui_elements = AttrDict(xaxis_zoom=xaz)
    return gui, xaz


def test_plot_gui_option_change_is_decoupled_from_option_key_names():
    class _CustomGraph(Graph):
        ZOOMABLE = True
        OPTION_PANELS = (
            OptionSpec(
                key='custom_domain',
                control_cls=object,
                title='Custom',
                default={'span': 'narrow'},
            ),
        )

        def __init__(self, canvas, **_kwargs):
            super().__init__(canvas)
            self._xlim = (400.0, 600.0)
            self._ylim = (0.0, 1.0)
            self.next_result = OptionApplyResult()

        def _clear(self):
            pass

        def _update(self, spectrum, additional_items):
            pass

        def apply_options(self, key: str, options: dict) -> OptionApplyResult:
            super().apply_options(key, options)
            if options.get('span') == 'wide':
                self._xlim = (300.0, 900.0)
            return self.next_result

    canvas = make_canvas()
    graph = _CustomGraph(canvas)
    gui, xaz = _make_option_gui(graph, showing_all=False)

    # Custom key requesting xlim_changed + reset_zoom drives zoom sync without key hardcoding
    graph.next_result = OptionApplyResult(redraw=True, xlim_changed=True, reset_zoom=True)
    gui._on_graph_option_change('custom_domain', {'span': 'wide'})
    assert xaz.calls == [((300.0, 900.0), True)]
    assert canvas.draw_idle_calls == 1

    # Custom key requesting xlim_changed without reset_zoom respects showing_all
    graph.next_result = OptionApplyResult(redraw=True, xlim_changed=True, reset_zoom=False)
    gui._on_graph_option_change('custom_domain', {'span': 'medium'})
    assert xaz.calls[-1] == ((300.0, 900.0), False)
    assert canvas.draw_idle_calls == 2

    # Custom key requesting redraw only does not touch zoom
    graph.next_result = OptionApplyResult(redraw=True)
    gui._on_graph_option_change('custom_domain', {'span': 'narrow'})
    assert len(xaz.calls) == 2
    assert canvas.draw_idle_calls == 3


def test_redraw_graph_includes_visible_live_spectrum_when_viewing_history():
    canvas = make_canvas()
    hist_spec_1 = make_spectrum({450: 100.0, 650: 200.0}, name='hist1')
    hist_spec_2 = make_spectrum({460: 50.0, 640: 150.0}, name='hist2')
    live_spec = make_spectrum({350: 20.0, 820: 900.0}, name='live')

    graph = GraphLine(
        canvas,
        options={'x_axis': {'mode': 'global'}, 'y_axis': {'mode': 'global'}},
    )
    gui = PlotGUI.__new__(PlotGUI)
    gui._graph = graph
    gui._graph_type = GraphType.LINE
    gui._ui_elements = AttrDict()
    gui._state = PlotState(history_size=10)
    gui._state.add_loaded_many([('json:h1.json', hist_spec_1), ('json:h2.json', hist_spec_2)])
    h1, h2 = gui._state.history[0], gui._state.history[1]
    gui._state.select_uid(h1.uid)
    gui._state.set_live_spectrum(live_spec)

    # 1. With live_item hidden (visible=False), global bounds only span history items
    gui._redraw_graph('hist with hidden live')
    assert graph._last_data[0] is hist_spec_1
    assert graph._last_data[1] == [h2]
    assert graph.xlim == (450, 650)
    assert graph.ylim == pytest.approx((0.0, 200.0 * XYGraph.Y_MARGIN))

    # 2. When live_item is visible, it is included in additional_items and global bounds
    gui._state.set_visibility(gui._state.live_item.uid, 'set')
    gui._redraw_graph('hist with visible live')
    assert graph._last_data[0] is hist_spec_1
    assert graph._last_data[1] == [gui._state.live_item, h2]
    assert graph.xlim == (350, 820)
    assert graph.ylim == pytest.approx((0.0, 900.0 * XYGraph.Y_MARGIN))

    # 3. When live_item has spectrum=None, it is excluded even if visible=True
    gui._state.set_live_spectrum(None)
    gui._redraw_graph('hist with empty live')
    assert graph._last_data[1] == [h2]
    assert graph.xlim == (450, 650)

    # 4. When viewing live_item as current, it is NOT duplicated in additional_items
    gui._state.set_live_spectrum(live_spec)
    gui._state.live_item.visible = False
    gui._state.show_live()
    gui._redraw_graph('viewing live')
    assert gui._state.live_item.visible is True
    assert graph._last_data[0] is live_spec
    assert graph._last_data[1] == [h1, h2]


class _LabelStub:
    def __init__(self, text=''):
        self.text = text

    def config(self, *, text=None):
        if text is not None:
            self.text = text


class _ButtonStub:
    def __init__(self, disabled=False):
        self.disabled = disabled


class _HistoryTableStub:
    def __init__(self):
        self.items = []
        self.selected = None
        self.select_calls = []
        self.updated = []

    def add_item(self, item, select=False, position='end'):
        if position == 0:
            self.items.insert(0, item)
        else:
            self.items.append(item)
        if select:
            self.select_item(item)

    def update_item(self, item):
        self.updated.append(item)

    def select_item(self, item):
        self.selected = item
        self.select_calls.append(item)

    def delete_item(self, item):
        if item in self.items:
            self.items.remove(item)
        if self.selected is item:
            self.selected = None
            return True
        return False


def _make_history_gui(*, graph_options=None, showing_all=True, history_size=10):
    canvas = make_canvas()
    graph = GraphLine(canvas, options=graph_options)
    gui = PlotGUI.__new__(PlotGUI)
    gui._root = None
    gui._graph = graph
    gui._graph_type = GraphType.LINE
    gui._spectrum = None
    gui._spectrum_agg_sm = SpectrumAggregatorSmoother(
        SpectrumAggregator(1), SpectrumSmoother(0, 'boxcar')
    )
    from tobes_ui.spectrum_io import SpectrumIO  # pylint: disable=import-outside-toplevel
    gui._state = PlotState(history_size=history_size)
    gui._io = SpectrumIO()
    ht = _HistoryTableStub()
    xaz = _ZoomRecorder(showing_all=showing_all)
    gui._ui_elements = AttrDict(
        history_table=ht,
        xaxis_zoom=xaz,
        status_label=_LabelStub(),
        history_label=_LabelStub(),
        acquisition_label=_LabelStub(),
        integration_label=_LabelStub(),
        last_spectrum_button=_ButtonStub(disabled=True),
        snap_button=_ButtonStub(disabled=True),
    )
    return gui, canvas, graph, ht, xaz


def test_add_more_saved_files_redraws_graph_from_empty_history(monkeypatch):
    gui, canvas, graph, ht, xaz = _make_history_gui(showing_all=True)
    spec = make_spectrum({400: 50.0, 550: 300.0, 700: 120.0}, name='lamp')

    monkeypatch.setattr(
        'tobes_ui.spectrum_io.filedialog.askopenfilenames',
        lambda **_kw: ('/tmp/lamp.json',),
    )
    monkeypatch.setattr(
        'tobes_ui.spectrum_io.Loader.load',
        lambda path: (spec, f'json:{path}'),
    )

    gui.action_add_more_saved_files()

    assert len(gui._state.history) == 1
    assert gui._state.history.current_index == 0
    assert gui._state.current is gui._state.history[0]
    assert ht.items == [gui._state.history[0]]
    assert ht.selected is gui._state.history[0]
    assert ht.select_calls == [gui._state.history[0]]
    assert graph._last_data == (spec, [])
    assert list(graph._line.get_xdata()) == [400, 550, 700]
    assert canvas.draw_idle_calls == 1
    assert xaz.calls == [((400, 700), True)]
    assert gui._ui_elements.history_label.text == 'hist 1/1'
    assert gui._ui_elements.status_label.text == 'File load: success=1, invalid=0'


def test_add_more_saved_files_multiple_redraws_once_and_updates_global_bounds(monkeypatch):
    gui, canvas, graph, ht, xaz = _make_history_gui(
        graph_options={'x_axis': {'mode': 'global'}, 'y_axis': {'mode': 'global'}},
        showing_all=False,
    )
    existing = make_spectrum({450: 100.0, 650: 200.0}, name='existing')
    gui._apply_state_change(
        gui._state.add_loaded('json:existing.json', existing), 'seed'
    )
    canvas.draw_idle_calls = 0
    ht.select_calls.clear()
    xaz.calls.clear()

    spec1 = make_spectrum({380: 50.0, 780: 500.0}, name='first')
    spec2 = make_spectrum({400: 80.0, 700: 300.0}, name='second')
    loaded = {
        '/tmp/first.json': (spec1, 'json:/tmp/first.json'),
        '/tmp/second.json': (spec2, 'json:/tmp/second.json'),
    }

    monkeypatch.setattr(
        'tobes_ui.spectrum_io.filedialog.askopenfilenames',
        lambda **_kw: tuple(loaded.keys()),
    )
    monkeypatch.setattr('tobes_ui.spectrum_io.Loader.load', lambda path: loaded[path])

    gui.action_add_more_saved_files()

    assert len(gui._state.history) == 3
    assert gui._state.history.current_index == 2
    assert gui._state.current is gui._state.history[2]
    assert ht.selected is gui._state.history[2]
    assert ht.select_calls == [gui._state.history[2]]
    assert graph._last_data == (spec2, [gui._state.history[0], gui._state.history[1]])
    assert graph.xlim == (380, 780)
    assert graph.ylim == pytest.approx((0.0, 500.0 * XYGraph.Y_MARGIN))
    assert canvas.draw_idle_calls == 1
    assert xaz.calls == [((380, 780), False)]
    assert gui._ui_elements.history_label.text == 'hist 3/3'
    assert gui._ui_elements.status_label.text == 'File load: success=2, invalid=0'


def test_add_more_saved_files_while_viewing_live_switches_and_keeps_live_visible(monkeypatch):
    gui, canvas, graph, ht, _xaz = _make_history_gui()
    live_spec = make_spectrum({360: 40.0, 800: 400.0}, name='live')
    gui._state.auto_capture = False
    gui._apply_state_change(gui._state.record_live(live_spec), 'live')
    assert gui._state.current is gui._state.live_item
    assert gui._state.live_item.visible is True
    canvas.draw_idle_calls = 0
    ht.select_calls.clear()

    saved_spec = make_spectrum({420: 90.0, 680: 180.0}, name='saved')
    monkeypatch.setattr(
        'tobes_ui.spectrum_io.filedialog.askopenfilenames',
        lambda **_kw: ('/tmp/saved.json',),
    )
    monkeypatch.setattr(
        'tobes_ui.spectrum_io.Loader.load',
        lambda path: (saved_spec, f'json:{path}'),
    )

    gui.action_add_more_saved_files()

    assert gui._state.history.current_index == 0
    assert gui._state.current is gui._state.history[0]
    assert ht.selected is gui._state.history[0]
    assert ht.select_calls == [gui._state.history[0]]
    assert graph._last_data == (saved_spec, [gui._state.live_item])
    assert canvas.draw_idle_calls == 1
    assert gui._ui_elements.history_label.text == 'hist 1/1+L'


def test_add_more_saved_files_invalid_and_cancelled_do_not_redraw(monkeypatch):
    gui, canvas, graph, ht, xaz = _make_history_gui()
    existing = make_spectrum({450: 100.0, 650: 200.0}, name='existing')
    gui._apply_state_change(
        gui._state.add_loaded('json:existing.json', existing), 'seed'
    )
    canvas.draw_idle_calls = 0
    ht.select_calls.clear()
    xaz.calls.clear()
    gui._ui_elements.status_label.text = 'Ready.'

    # 1. Cancelled dialog: complete no-op
    monkeypatch.setattr('tobes_ui.spectrum_io.filedialog.askopenfilenames', lambda **_kw: ())
    gui.action_add_more_saved_files()
    assert len(gui._state.history) == 1
    assert gui._state.current is gui._state.history[0]
    assert canvas.draw_idle_calls == 0
    assert not ht.select_calls
    assert not xaz.calls
    assert gui._ui_elements.status_label.text == 'Ready.'

    # 2. All selected files fail to parse: no redraw, current item preserved
    def _always_fail(_path):
        raise ValueError('bad file')

    monkeypatch.setattr(
        'tobes_ui.spectrum_io.filedialog.askopenfilenames',
        lambda **_kw: ('/tmp/bad1.json', '/tmp/bad2.json'),
    )
    monkeypatch.setattr('tobes_ui.spectrum_io.Loader.load', _always_fail)
    gui.action_add_more_saved_files()
    assert len(gui._state.history) == 1
    assert gui._state.current is gui._state.history[0]
    assert graph._last_data == (existing, [])
    assert canvas.draw_idle_calls == 0
    assert not ht.select_calls
    assert not xaz.calls
    assert gui._ui_elements.status_label.text == 'File load: success=0, invalid=2'

    # 3. Mixed valid and invalid files: skips invalid, selects last valid, redraws once
    good1 = make_spectrum({410: 50.0, 690: 150.0}, name='good1')
    good2 = make_spectrum({420: 60.0, 680: 250.0}, name='good2')

    def _mixed_load(path):
        if 'bad' in path:
            raise OSError('cannot read')
        if 'good1' in path:
            return (good1, f'json:{path}')
        return (good2, f'json:{path}')

    monkeypatch.setattr(
        'tobes_ui.spectrum_io.filedialog.askopenfilenames',
        lambda **_kw: ('/tmp/bad.json', '/tmp/good1.json', '/tmp/good2.json'),
    )
    monkeypatch.setattr('tobes_ui.spectrum_io.Loader.load', _mixed_load)
    gui.action_add_more_saved_files()
    assert len(gui._state.history) == 3
    assert gui._state.history.current_index == 2
    assert gui._state.current is gui._state.history[2]
    assert graph._last_data == (good2, [gui._state.history[0], gui._state.history[1]])
    assert canvas.draw_idle_calls == 1
    assert ht.select_calls == [gui._state.history[2]]
    assert gui._ui_elements.status_label.text == 'File load: success=2, invalid=1'


def test_add_more_saved_files_stays_consistent_when_evicting_active_entry(monkeypatch):
    gui, canvas, graph, ht, _xaz = _make_history_gui(history_size=1)
    old_spec = make_spectrum({450: 100.0, 650: 200.0}, name='old')
    gui._apply_state_change(
        gui._state.add_loaded(None, old_spec, dirty=True, locked=False), 'seed'
    )
    canvas.draw_idle_calls = 0

    new_spec = make_spectrum({400: 80.0, 700: 320.0}, name='new')
    monkeypatch.setattr(
        'tobes_ui.spectrum_io.filedialog.askopenfilenames',
        lambda **_kw: ('/tmp/new.json',),
    )
    monkeypatch.setattr(
        'tobes_ui.spectrum_io.Loader.load',
        lambda path: (new_spec, f'json:{path}'),
    )

    gui.action_add_more_saved_files()

    assert len(gui._state.history) == 1
    assert gui._state.history.current_index == 0
    assert gui._state.current is gui._state.history[0]
    assert gui._state.current.spectrum is new_spec
    assert ht.items == [gui._state.history[0]]
    assert ht.selected is gui._state.history[0]
    assert graph._last_data == (new_spec, [])
    assert canvas.draw_idle_calls == 1
    assert gui._ui_elements.history_label.text == 'hist 1/1'


def test_action_locked_change_evicting_active_entry_redraws_once():
    gui, canvas, graph, ht, _xaz = _make_history_gui(history_size=1)
    s1 = make_spectrum({450: 100.0, 650: 200.0}, name='s1')
    s2 = make_spectrum({420: 80.0, 680: 250.0}, name='s2')
    gui._apply_state_change(
        gui._state.add_loaded_many([('json:s1.json', s1), ('json:s2.json', s2)]), 'seed'
    )
    h1, h2 = gui._state.history[0], gui._state.history[1]
    gui.action_select([h1.uid])
    canvas.draw_idle_calls = 0
    ht.select_calls.clear()

    # Unlocking active h1 when len(history)=2 > max_size=1 evicts h1 cleanly
    gui.action_locked_change([h1.uid], mode='unset')

    assert gui._state.history.entries() == [h2]
    assert gui._state.current is h2
    assert ht.items == [h2]
    assert ht.selected is h2
    assert ht.select_calls == [h2]
    assert graph._last_data == (s2, [])
    assert canvas.draw_idle_calls == 1
    assert gui._ui_elements.history_label.text == 'hist 1/1'


def test_actions_use_item_uid_and_handle_live_capture_and_snapshot(monkeypatch):
    gui, canvas, graph, ht, _xaz = _make_history_gui(history_size=5)
    s1 = make_spectrum({450: 100.0, 650: 200.0}, name='s1')
    s2 = make_spectrum({420: 50.0, 680: 300.0}, name='s2')

    # Live acquisition with auto_capture=True registers live row at index 0 + adds history entry
    gui._process_spectrum(s1, usable=True)
    assert gui._ui_elements.last_spectrum_button.disabled is False
    assert ht.items[0] is gui._state.live_item
    assert len(gui._state.history) == 1
    h1 = gui._state.history[0]
    assert gui._state.current is h1

    # Turn auto_capture off, acquire s2 -> live becomes current; snapshot adds h2
    gui.action_auto_capture_into_history(False)
    assert gui._ui_elements.snap_button.disabled is False
    gui._process_spectrum(s2, usable=True)
    assert gui._state.is_live_current is True
    assert gui._state.live_item.dirty is True

    gui.action_snapshot_current_spectrum()
    assert len(gui._state.history) == 2
    h2 = gui._state.history[1]
    assert gui._state.is_live_current is True
    assert gui._state.live_item.dirty is False

    # Visibility change and selection by item.uid (not id(item))
    gui.action_visibility_change([h1.uid], mode='unset')
    assert h1.visible is False
    assert graph._last_data == (s2, [h2])

    gui.action_select([h1.uid])
    assert gui._state.current is h1
    assert h1.visible is True

    # Rename by item.uid
    monkeypatch.setattr(
        'tobes_ui.new_plot.simpledialog.askstring',
        lambda *_a, **_kw: 'custom_name',
    )
    canvas.draw_idle_calls = 0
    gui.action_rename([h1.uid])
    assert h1.spectrum.name == 'custom_name'
    assert h1.dirty is True
    assert canvas.draw_idle_calls == 1

    # Delete current history item by 'current'
    gui.action_delete('current')
    assert gui._state.history.entries() == [h2]
    assert gui._state.current is h2


def test_history_treeview_name_heading_click_does_not_call_action_select():
    calls = []

    class _PlotWindowStub:
        def action_visibility_change(self, uids, mode='toggle'):
            calls.append(('vis', uids, mode))

        def action_locked_change(self, uids, mode='toggle'):
            calls.append(('lock', uids, mode))

        def action_save(self, uids):
            calls.append(('save', uids))

        def action_select(self, uids):
            calls.append(('select', uids))

    tv = HistoryTreeview.__new__(HistoryTreeview)
    tv._plot_window = _PlotWindowStub()
    tv._uid_to_iid = {101: 'I001', 102: 'I002'}
    tv.identify_region = lambda _x, _y: 'heading'

    # Column #4 is 'name': clicking header must NOT call action_select with all UIDs
    tv.identify_column = lambda _x: '#4'
    tv._on_click(SimpleNamespace(x=10, y=5, num=1))
    assert not calls

    # Column #1 is 'visible': clicking header calls action_visibility_change with all UIDs
    tv.identify_column = lambda _x: '#1'
    tv._on_click(SimpleNamespace(x=10, y=5, num=1))
    assert calls == [('vis', [101, 102], 'set')]
