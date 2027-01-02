"""Headless unit tests for PlotGUI and HistoryTreeview behavior."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from tobes_ui.graph_options import GraphOptionsStore, OptionSpec
from tobes_ui.graphs import (
    Graph,
    GraphCIE1931,
    GraphLine,
    GraphOverlay,
    OptionApplyResult,
    XYGraph,
)
from tobes_ui.history_treeview import HistoryCallbacks, HistoryTreeview
from tobes_ui.plot_view import (
    HistoryWidgets,
    PlotAreaWidgets,
    StatusBarWidgets,
    ToolbarWidgets,
)
from tobes_ui.types import GraphType

from tests.gui_helpers import make_headless_plot_gui
from tests.test_graph_options import make_canvas, make_spectrum

# pylint: disable=missing-function-docstring,missing-class-docstring,too-few-public-methods,protected-access,too-many-lines


class _ZoomRecorder:
    def __init__(self, showing_all=False):
        self.showing_all = showing_all
        self.calls = []

    def update_limits(self, xlim=None, reset_zoom=False):
        self.calls.append((xlim, reset_zoom))


def _make_option_gui(graph, *, graph_type=GraphType.LINE, showing_all=False):
    xaz = _ZoomRecorder(showing_all=showing_all)
    gui = make_headless_plot_gui(
        graph=graph,
        graph_type=graph_type,
        plot_area=PlotAreaWidgets(xaxis_zoom=xaz),
    )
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
    gui = make_headless_plot_gui(
        graph=graph,
        graph_type=GraphType.LINE,
        history_size=10,
    )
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
        self.see_current_calls = 0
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

    def see_current(self):
        self.see_current_calls += 1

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
    ht = _HistoryTableStub()
    xaz = _ZoomRecorder(showing_all=showing_all)
    gui = make_headless_plot_gui(
        graph=graph,
        graph_type=GraphType.LINE,
        history_size=history_size,
        toolbar=ToolbarWidgets(snap_button=_ButtonStub(disabled=True)),
        history=HistoryWidgets(
            table=ht, last_spectrum_button=_ButtonStub(disabled=True)
        ),
        plot_area=PlotAreaWidgets(xaxis_zoom=xaz),
        status_bar=StatusBarWidgets(
            status_label=_LabelStub(),
            history_label=_LabelStub(),
            acquisition_label=_LabelStub(),
            integration_label=_LabelStub(),
        ),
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
    assert gui._view.status_bar.history_label.text == 'hist 1/1'
    assert gui._view.status_bar.status_label.text == 'File load: success=1, invalid=0'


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
    assert gui._view.status_bar.history_label.text == 'hist 3/3'
    assert gui._view.status_bar.status_label.text == 'File load: success=2, invalid=0'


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
    assert gui._view.status_bar.history_label.text == 'hist 1/1+L'


def test_add_more_saved_files_invalid_and_cancelled_do_not_redraw(monkeypatch):
    gui, canvas, graph, ht, xaz = _make_history_gui()
    existing = make_spectrum({450: 100.0, 650: 200.0}, name='existing')
    gui._apply_state_change(
        gui._state.add_loaded('json:existing.json', existing), 'seed'
    )
    canvas.draw_idle_calls = 0
    ht.select_calls.clear()
    xaz.calls.clear()
    gui._view.status_bar.status_label.text = 'Ready.'

    # 1. Cancelled dialog: complete no-op
    monkeypatch.setattr('tobes_ui.spectrum_io.filedialog.askopenfilenames', lambda **_kw: ())
    gui.action_add_more_saved_files()
    assert len(gui._state.history) == 1
    assert gui._state.current is gui._state.history[0]
    assert canvas.draw_idle_calls == 0
    assert not ht.select_calls
    assert not xaz.calls
    assert gui._view.status_bar.status_label.text == 'Ready.'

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
    assert gui._view.status_bar.status_label.text == 'File load: success=0, invalid=2'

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
    assert gui._view.status_bar.status_label.text == 'File load: success=2, invalid=1'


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
    assert gui._view.status_bar.history_label.text == 'hist 1/1'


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
    assert gui._view.status_bar.history_label.text == 'hist 1/1'


def test_actions_use_item_uid_and_handle_live_capture_and_snapshot(monkeypatch):
    gui, canvas, graph, ht, _xaz = _make_history_gui(history_size=5)
    s1 = make_spectrum({450: 100.0, 650: 200.0}, name='s1')
    s2 = make_spectrum({420: 50.0, 680: 300.0}, name='s2')

    # Live acquisition with auto_capture=True registers live row at index 0 + adds history entry
    gui._process_spectrum(s1, usable=True)
    assert gui._view.history.last_spectrum_button.disabled is False
    assert ht.items[0] is gui._state.live_item
    assert len(gui._state.history) == 1
    h1 = gui._state.history[0]
    assert gui._state.current is h1

    # Turn auto_capture off, acquire s2 -> live becomes current; snapshot adds h2
    gui.action_auto_capture_into_history(False)
    assert gui._view.toolbar.snap_button.disabled is False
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

    tv = HistoryTreeview.__new__(HistoryTreeview)
    tv._callbacks = HistoryCallbacks(
        on_visibility_change=lambda uids, mode='toggle': calls.append(('vis', uids, mode)),
        on_locked_change=lambda uids, mode='toggle': calls.append(('lock', uids, mode)),
        on_save=lambda uids: calls.append(('save', uids)),
        on_reference_change=lambda uids, mode='toggle': calls.append(('ref', uids, mode)),
        on_select=lambda uids: calls.append(('select', uids)),
    )
    tv._uid_to_iid = {101: 'I001', 102: 'I002'}
    tv._iid_to_uid = {'I001': 101, 'I002': 102}
    tv.identify_region = lambda _x, _y: 'heading'

    from tobes_ui.history_badges import compute_badge_metrics  # pylint: disable=import-outside-toplevel

    metrics = compute_badge_metrics(1.0)
    tv._badge_metrics = metrics

    # Column #1 is 'name': clicking header must NOT call action_select with all UIDs
    tv.identify_column = lambda _x: '#1'
    tv._on_click(SimpleNamespace(x=10, y=5, num=1))
    assert not calls

    # '#0' role slot: left-click is no-op, right-click unsets reference
    role_x = metrics.slot_center_x('role')
    tv.identify_column = lambda _x: '#0'
    tv._on_click(SimpleNamespace(x=role_x, y=5, num=1))
    assert not calls
    tv._on_click(SimpleNamespace(x=role_x, y=5, num=3))
    assert calls == [('ref', None, 'unset')]

    # '#0' visible slot: clicking header calls action_visibility_change with all UIDs
    calls.clear()
    vis_x = metrics.slot_center_x('visible')
    tv._on_click(SimpleNamespace(x=vis_x, y=5, num=1))
    assert calls == [('vis', [101, 102], 'set')]

    # Double-clicking a 'role' badge cell (region='tree') toggles reference for that row's UID
    calls.clear()
    tv.identify_region = lambda _x, _y: 'tree'
    tv.identify_row = lambda _y: 'I001'
    tv.identify_column = lambda _x: '#0'
    tv.bbox = lambda _iid, _col='#0': (0, 20, metrics.column_width, 20)
    tv._on_double_click(SimpleNamespace(x=role_x, y=25, num=1, state=0))
    assert calls == [('ref', [101], 'toggle')]

    # <r>/<R> binding toggles reference for selected rows
    calls.clear()
    tv.selection = lambda: ('I002',)
    tv._on_ref_toggle(SimpleNamespace())
    assert calls == [('ref', [102], 'toggle')]


def test_saving_subsequent_live_capture_prompts_instead_of_overwriting(tmp_path):
    first_path = tmp_path / 'first.json'
    second_path = tmp_path / 'second.json'
    third_path = tmp_path / 'third.json'
    choices = iter([str(first_path), str(second_path), str(third_path)])
    dialog_calls = []

    def _ask_save(**kwargs):
        dialog_calls.append(kwargs)
        return next(choices)

    from tobes_ui.spectrum_io import SpectrumIO  # pylint: disable=import-outside-toplevel

    canvas = make_canvas()
    graph = GraphLine(canvas)
    gui = make_headless_plot_gui(
        graph=graph,
        graph_type=GraphType.LINE,
        auto_capture=False,
        io=SpectrumIO(file_template=str(tmp_path / '{name}'), ask_save_path=_ask_save),
        history=HistoryWidgets(table=_HistoryTableStub()),
        status_bar=StatusBarWidgets(status_label=_LabelStub()),
    )

    cap1 = make_spectrum({450: 100.0, 550: 200.0}, name=None)
    gui._process_spectrum(cap1, usable=True)
    gui.action_save('current')
    assert len(dialog_calls) == 1
    assert first_path.read_text(encoding='utf-8') == cap1.to_json()
    assert gui._state.live_item.file_name == f'json:{first_path}'
    assert gui._state.live_item.dirty is False

    # Next live capture must clear stale file_name and prompt Save As
    cap2 = make_spectrum({450: 300.0, 550: 400.0}, name=None)
    gui._process_spectrum(cap2, usable=True)
    assert gui._state.live_item.file_name is None
    assert gui._state.live_item.dirty is True

    gui.action_save('current')
    assert len(dialog_calls) == 2
    assert first_path.read_text(encoding='utf-8') == cap1.to_json()
    assert second_path.read_text(encoding='utf-8') == cap2.to_json()

    # Modifying live spectrum via smoothing after save clears file_name and marks dirty
    gui._apply_smoothing_ctrl({'mode': 'boxcar', 'width': 1})
    assert gui._state.live_item.file_name is None
    assert gui._state.live_item.dirty is True

    gui.action_save('current')
    assert len(dialog_calls) == 3
    assert second_path.read_text(encoding='utf-8') == cap2.to_json()
    assert third_path.exists()


def test_live_rename_survives_sampling_and_smoothing_controls(monkeypatch):
    gui, _canvas, _graph, _ht, _xaz = _make_history_gui(history_size=5)
    gui.action_auto_capture_into_history(False)

    raw1 = make_spectrum({450: 100.0, 550: 200.0, 650: 300.0}, name=None)
    raw2 = make_spectrum({450: 140.0, 550: 240.0, 650: 340.0}, name=None)
    gui._process_spectrum(raw1, usable=True)
    gui._process_spectrum(raw2, usable=True)

    monkeypatch.setattr(
        'tobes_ui.new_plot.simpledialog.askstring',
        lambda *_a, **_kw: 'My LED',
    )
    gui.action_rename('current')
    assert gui._state.live_spectrum is not None
    assert gui._state.live_spectrum.name == 'My LED'
    assert not hasattr(gui, '_spectrum')

    # Sampling control reprocesses via aggregator but preserves user name
    gui._apply_sampling_ctrl({'mode': 'avg', 'samples': 2})
    assert gui._state.live_spectrum.name == 'My LED'
    assert 'agg:avg' in gui._state.live_spectrum.y_axis

    # Smoothing control reprocesses via smoother and still preserves user name
    gui._apply_smoothing_ctrl({'mode': 'boxcar', 'width': 1})
    assert gui._state.live_spectrum.name == 'My LED'
    assert 'sm:boxcar' in gui._state.live_spectrum.y_axis

    # Snapshotting captures the preserved name
    gui.action_snapshot_current_spectrum()
    assert gui._state.history[-1].spectrum.name == 'My LED'

    # Subsequent new capture resets live name to None
    raw3 = make_spectrum({450: 10.0, 550: 20.0, 650: 30.0}, name=None)
    gui._process_spectrum(raw3, usable=True)
    assert gui._state.live_spectrum.name is None


def test_plot_gui_action_reference_change_with_overlay():
    canvas = make_canvas()
    overlay = GraphOverlay(canvas)
    ht = _HistoryTableStub()
    gui = make_headless_plot_gui(
        graph=overlay,
        graph_type=GraphType.OVERLAY,
        history_size=5,
        history=HistoryWidgets(table=ht),
        status_bar=StatusBarWidgets(
            status_label=_LabelStub(),
            history_label=_LabelStub(),
            acquisition_label=_LabelStub(),
            integration_label=_LabelStub(),
        ),
    )

    s1 = make_spectrum({wl: 100.0 for wl in range(380, 781, 20)}, name='s1')
    s2 = make_spectrum({wl: 200.0 for wl in range(380, 781, 20)}, name='s2')
    gui._apply_state_change(
        gui._state.add_loaded_many([('json:s1.json', s1), ('json:s2.json', s2)]),
        'seed',
    )
    h1, h2 = gui._state.history[0], gui._state.history[1]
    assert gui._state.current is h2
    assert overlay._current_item is h2
    assert overlay._reference is None

    # Multi-UID, empty live, and invalid mode edge cases
    gui.action_reference_change([h1.uid, h2.uid], mode='toggle')
    assert gui._view.status_bar.status_label.text == 'Need exactly one item for reference, got 2'
    gui.action_reference_change([gui._state.live_item.uid], mode='set')
    assert gui._view.status_bar.status_label.text == 'No valid spectrum for reference.'
    gui.action_reference_change([h1.uid], mode='bogus')  # type: ignore[arg-type]
    assert gui._state.reference is None

    # Set hidden h1 as reference and enable ratio scaling
    gui.action_visibility_change([h1.uid], mode='unset')
    canvas.draw_idle_calls = 0
    gui.action_reference_change([h1.uid], mode='set')
    assert gui._state.reference is h1
    assert gui._state.is_reference(h1.uid) is True
    assert h1.visible is False
    assert h1 in ht.updated
    assert overlay._reference is h1
    assert canvas.draw_idle_calls == 1

    overlay.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550})
    assert overlay._line_pool.get(h2.uid).artist.get_ydata() == pytest.approx([2.0] * 21)

    # Clear via empty list + mode='unset'
    gui.action_reference_change([], mode='unset')
    assert gui._state.reference is None
    assert gui._state.is_reference(h1.uid) is False
    assert overlay._reference is None


def test_plot_gui_redraw_passes_live_and_history_reference_to_locus():
    locus_canvas = make_canvas()
    locus = GraphCIE1931(locus_canvas)
    gui = make_headless_plot_gui(
        graph=locus,
        graph_type=GraphType.CIE1931,
        history_size=5,
        auto_capture=False,
        history=HistoryWidgets(table=_HistoryTableStub()),
        status_bar=StatusBarWidgets(status_label=_LabelStub()),
    )
    gui._apply_state_change(
        gui._state.add_loaded_many([
            ('json:s1.json', make_spectrum({wl: 100.0 for wl in range(380, 781, 20)}, name='s1')),
            ('json:s2.json', make_spectrum({wl: 200.0 for wl in range(380, 781, 20)}, name='s2')),
        ]),
        'seed',
    )
    h1, h2 = gui._state.history[0], gui._state.history[1]
    gui.action_visibility_change([h1.uid], mode='unset')

    gui._process_spectrum(
        make_spectrum({wl: 50.0 for wl in range(380, 781, 20)}, name='live'),
        usable=True,
    )
    gui.action_reference_change('current', mode='set')
    assert locus._current_item is gui._state.live_item
    assert locus._reference is gui._state.live_item
    assert len(locus._shadow_pool) == 0  # shadows are off by default

    gui._on_graph_option_change('display', {'show_shadows': True})
    assert len(locus._shadow_pool) == 1  # only visible h2 (h1 is hidden)

    gui.action_reference_change([h2.uid], mode='set')
    assert locus._reference is h2
    assert locus._shadow_pool.get(h2.uid).artist.get_zorder() == 9

    tv_stub = HistoryTreeview.__new__(HistoryTreeview)
    tv_stub._callbacks = gui._make_history_callbacks()
    assert tv_stub._badge_state_for(h2).role == 'reference'
    assert tv_stub._badge_state_for(h1).role is None


def test_plot_gui_dark_role_and_exposure_warning():
    canvas = make_canvas()
    overlay = GraphOverlay(canvas)
    ht = _HistoryTableStub()
    gui = make_headless_plot_gui(
        graph=overlay,
        graph_type=GraphType.OVERLAY,
        history_size=5,
        history=HistoryWidgets(table=ht),
        status_bar=StatusBarWidgets(
            status_label=_LabelStub(),
            history_label=_LabelStub(),
            acquisition_label=_LabelStub(),
            integration_label=_LabelStub(),
        ),
    )

    s_dark_diff = replace(
        make_spectrum({wl: 10.0 for wl in range(380, 781, 20)}, name='dark_10ms'),
        time=10.0,
    )
    s_cur = replace(
        make_spectrum({wl: 100.0 for wl in range(380, 781, 20)}, name='cur_50ms'),
        time=50.0,
    )
    gui._apply_state_change(
        gui._state.add_loaded_many([('json:d.json', s_dark_diff), ('json:c.json', s_cur)]),
        'seed',
    )
    h_dark, h_cur = gui._state.history[0], gui._state.history[1]

    # Multi-UID, empty live, bogus mode edge cases
    gui.action_dark_change([h_dark.uid, h_cur.uid], mode='toggle')
    assert gui._view.status_bar.status_label.text == 'Need exactly one item for dark, got 2'
    gui.action_dark_change([gui._state.live_item.uid], mode='set')
    assert gui._view.status_bar.status_label.text == 'No valid spectrum for dark.'
    gui.action_dark_change([h_dark.uid], mode='bogus')  # type: ignore[arg-type]
    assert gui._state.dark is None

    # Set dark with mismatched exposure -> status warning note
    gui.action_dark_change([h_dark.uid], mode='set')
    assert gui._state.dark is h_dark
    assert gui._state.is_dark(h_dark.uid) is True
    assert 'exposure differs' in gui._view.status_bar.status_label.text

    # HistoryTreeview badge reflects dark role and enables dark support
    tv_stub = HistoryTreeview.__new__(HistoryTreeview)
    tv_stub._callbacks = gui._make_history_callbacks()
    assert tv_stub._has_dark_support() is True
    assert tv_stub._badge_state_for(h_dark).role == 'dark'
    assert tv_stub._badge_state_for(h_cur).role is None

    # Mutual exclusion with reference
    gui.action_reference_change([h_dark.uid], mode='set')
    assert gui._state.reference is h_dark
    assert gui._state.dark is None
    assert tv_stub._badge_state_for(h_dark).role == 'reference'

    # Set dark again, then clear via empty list + mode='unset'
    gui.action_dark_change([h_dark.uid], mode='set')
    assert gui._state.dark is h_dark
    assert gui._state.reference is None
    assert overlay._dark is h_dark
    gui.action_dark_change([], mode='unset')
    assert gui._state.dark is None
    assert overlay._dark is None


def test_history_treeview_dirty_heading_click_and_save_abort_on_cancel(tmp_path):
    from tobes_ui.spectrum_io import SpectrumIO  # pylint: disable=import-outside-toplevel

    dialog_calls = []
    responses = iter([])

    def _ask_save(**kwargs):
        dialog_calls.append(kwargs)
        return next(responses)

    status_label = _LabelStub()
    gui = make_headless_plot_gui(
        graph=GraphLine(make_canvas()),
        graph_type=GraphType.LINE,
        history_size=5,
        auto_capture=False,
        io=SpectrumIO(file_template=str(tmp_path / '{name}'), ask_save_path=_ask_save),
        history=HistoryWidgets(table=_HistoryTableStub()),
        status_bar=StatusBarWidgets(status_label=status_label),
    )
    for idx in range(1, 4):
        spec = make_spectrum({450: 100.0 * idx, 550: 200.0 * idx}, name=f's{idx}')
        gui._apply_state_change(gui._state.add_loaded(None, spec, dirty=True), f'seed-{idx}')

    entries = gui._state.history.entries()
    assert len(entries) == 3
    assert all(item.dirty for item in entries)

    from tobes_ui.history_badges import compute_badge_metrics  # pylint: disable=import-outside-toplevel

    tv = HistoryTreeview.__new__(HistoryTreeview)
    tv._callbacks = gui._make_history_callbacks()
    tv._badge_metrics = compute_badge_metrics(1.0)
    tv._uid_to_iid = {item.uid: f'I{i:03d}' for i, item in enumerate(entries, start=1)}
    tv._iid_to_uid = {iid: uid for uid, iid in tv._uid_to_iid.items()}
    tv.identify_region = lambda _x, _y: 'heading'
    tv.identify_column = lambda _x: '#0'  # badge strip

    # Case 1: clicking 'unsaved' heading slot and cancelling first modal dialog aborts immediately
    responses = iter([''])
    tv._on_click(SimpleNamespace(x=tv._badge_metrics.slot_center_x('unsaved'), y=5, num=1))
    assert len(dialog_calls) == 1
    assert all(item.dirty for item in entries)
    assert status_label.text == 'Multi-save 0/3 (aborted): no filename=1, skipped=2'

    # Case 2: <s> multi-save saves 1st item, cancels 2nd, never prompts for 3rd
    dialog_calls.clear()
    first_path = tmp_path / 'first.json'
    responses = iter([str(first_path), ''])
    tv.selection = lambda: tuple(tv._iid_to_uid.keys())
    tv._on_save(SimpleNamespace())

    assert len(dialog_calls) == 2
    assert entries[0].dirty is False
    assert entries[0].file_name == f'json:{first_path}'
    assert first_path.exists()
    assert entries[1].dirty is True
    assert entries[2].dirty is True
    assert status_label.text == 'Multi-save 1/3 (aborted): ok=1, no filename=1, skipped=1'


def test_update_bottom_labels_handles_none_and_zero_spectrum_time():
    history_label = _LabelStub()
    acquisition_label = _LabelStub()
    integration_label = _LabelStub()
    gui = make_headless_plot_gui(
        graph=None,
        graph_type=GraphType.LINE,
        history_size=5,
        status_bar=StatusBarWidgets(
            history_label=history_label,
            acquisition_label=acquisition_label,
            integration_label=integration_label,
        ),
    )

    gui._update_bottom_labels()
    assert acquisition_label.text == 'n/a'
    assert integration_label.text == 'n/a'

    base = make_spectrum({450: 100.0, 550: 200.0}, name='s1')

    gui._state.add_loaded(None, replace(base, time=None), dirty=True)
    gui._update_bottom_labels()
    assert acquisition_label.text == base.status
    assert integration_label.text == 'n/a'

    gui._state.add_loaded(None, replace(base, time=0.0), dirty=True)
    gui._update_bottom_labels()
    assert integration_label.text == '0.0 ms'

    gui._state.add_loaded(None, replace(base, time=12.5), dirty=True)
    gui._update_bottom_labels()
    assert integration_label.text == '12.5 ms'

    gui._state.add_loaded(None, replace(base, status=None, time=None), dirty=True)
    gui._update_bottom_labels()
    assert acquisition_label.text == 'n/a'
    assert integration_label.text == 'n/a'


def test_action_switch_graph_type_uses_explicit_ordered_enum_cycling(monkeypatch):  # pylint: disable=too-many-statements
    from tobes_ui.new_plot import PlotGUI  # pylint: disable=import-outside-toplevel

    assert PlotGUI.GRAPH_TYPE_ORDER == tuple(GraphType)

    button_states = {gt: None for gt in GraphType}
    button_calls = []
    set_calls = []

    class _ButtonStub:
        def __init__(self, gt):
            self._gt = gt

        def set_state(self, active):
            button_states[self._gt] = active
            if active:
                button_calls.append(self._gt)

    def _active_buttons():
        return [gt for gt, active in button_states.items() if active]

    gui = make_headless_plot_gui(
        graph=None,
        graph_type=GraphType.LINE,
        toolbar=ToolbarWidgets(
            graph_type_buttons={gt: _ButtonStub(gt) for gt in GraphType}
        ),
    )
    assert _active_buttons() == [GraphType.LINE]
    assert button_calls == [GraphType.LINE]
    button_calls.clear()

    def _fake_set_graph_type(gt):
        set_calls.append(gt)
        gui._graph_type = gt

    monkeypatch.setattr(gui, 'action_set_graph_type', _fake_set_graph_type)

    # At start of order: prev=True is a no-op
    gui.action_switch_graph_type(prev=True)
    assert not button_calls
    assert not set_calls
    assert _active_buttons() == [GraphType.LINE]

    # Step forward through all remaining GraphTypes in explicit order
    for _ in range(len(PlotGUI.GRAPH_TYPE_ORDER) - 1):
        gui.action_switch_graph_type(prev=False)
        assert _active_buttons() == [gui._graph_type]

    expected_forward = list(PlotGUI.GRAPH_TYPE_ORDER[1:])
    assert button_calls == expected_forward
    assert set_calls == expected_forward
    assert gui._graph_type == GraphType.OVERLAY

    # At end of order: prev=False is a no-op
    button_calls.clear()
    set_calls.clear()
    gui.action_switch_graph_type(prev=False)
    assert not button_calls
    assert not set_calls
    assert _active_buttons() == [GraphType.OVERLAY]

    # Step backward all the way to the start
    for _ in range(len(PlotGUI.GRAPH_TYPE_ORDER) - 1):
        gui.action_switch_graph_type(prev=True)
        assert _active_buttons() == [gui._graph_type]

    expected_backward = list(reversed(PlotGUI.GRAPH_TYPE_ORDER[:-1]))
    assert button_calls == expected_backward
    assert set_calls == expected_backward
    assert gui._graph_type == GraphType.LINE

    # None / unknown current graph type returns cleanly without raising
    button_calls.clear()
    set_calls.clear()
    gui._graph_type = None
    gui.action_switch_graph_type(prev=True)
    gui.action_switch_graph_type(prev=False)
    assert not button_calls
    assert not set_calls

    # Non-contiguous enum values cycle cleanly by order rather than GraphType(cur +/- 1)
    monkeypatch.setattr(
        gui,
        'GRAPH_TYPE_ORDER',
        (GraphType.LINE, GraphType.CIE1976UCS, GraphType.OVERLAY),
    )
    gui._graph_type = GraphType.LINE
    gui.action_switch_graph_type(prev=False)
    gui.action_switch_graph_type(prev=False)
    gui.action_switch_graph_type(prev=True)
    gui.action_switch_graph_type(prev=True)
    assert set_calls == [
        GraphType.CIE1976UCS,
        GraphType.OVERLAY,
        GraphType.CIE1976UCS,
        GraphType.LINE,
    ]
    assert _active_buttons() == [GraphType.LINE]


def test_plot_gui_dynamic_window_title_updates_across_spectrum_rename_and_graph_type(
    monkeypatch,
):
    from tobes_ui.new_plot import PlotGUI  # pylint: disable=import-outside-toplevel

    assert PlotGUI.APP_TITLE == 'tobes-ui'
    canvas = make_canvas()
    ht_stub = _HistoryTableStub()
    gui = make_headless_plot_gui(
        graph=GraphLine(canvas),
        graph_type=GraphType.LINE,
        history_size=5,
        auto_capture=False,
        history=HistoryWidgets(table=ht_stub),
        plot_area=PlotAreaWidgets(plot_canvas=canvas),
    )

    # Empty state: omits graph name, keeps <graph type> :: tobes-ui
    gui._redraw_graph('initial empty')
    assert gui._root.title_value == 'Line graph :: tobes-ui'

    # Adding unnamed spectrum includes timestamp via spectrum.graph_title()
    unnamed = replace(
        make_spectrum({wl: 100.0 for wl in range(380, 781, 5)}, name='tmp'),
        name=None,
    )
    delta_add = gui._state.add_loaded(None, unnamed, dirty=False)
    gui._apply_state_change(delta_add, 'add unnamed')
    assert gui._root.title_value == f'{unnamed.graph_title()} :: Line graph :: tobes-ui'

    # Selecting/adding named spectrum updates <graph name>
    lamp = make_spectrum(
        {wl: 120.0 + (wl - 380) * 0.5 for wl in range(380, 781, 5)},
        name='Desk LED',
    )
    delta_lamp = gui._state.add_loaded(None, lamp, dirty=True)
    gui._apply_state_change(delta_lamp, 'add lamp')
    assert gui._root.title_value == f'{lamp.graph_title()} :: Line graph :: tobes-ui'

    # Switching graph types updates <graph type>
    gui.action_set_graph_type(GraphType.SPECTRUM)
    assert gui._root.title_value == f'{lamp.graph_title()} :: Spectrum :: tobes-ui'
    gui.action_switch_graph_type(prev=False)
    assert gui._root.title_value == f'{lamp.graph_title()} :: CIE1931 :: tobes-ui'
    gui.action_set_graph_type(GraphType.OVERLAY)
    assert gui._root.title_value == f'{lamp.graph_title()} :: Overlay :: tobes-ui'

    # Renaming current spectrum updates window title immediately (including without graph)
    cur_uid = gui._state.current.uid
    gui._apply_state_change(gui._state.rename(cur_uid, 'Sunlit'), 'rename')
    renamed = gui._state.current_spectrum
    assert renamed.name == 'Sunlit'
    assert gui._root.title_value == f'{renamed.graph_title()} :: Overlay :: tobes-ui'

    monkeypatch.setattr(gui, '_graph', None)
    gui._apply_state_change(gui._state.rename(cur_uid, 'NoGraphName'), 'rename no graph')
    renamed_no_graph = gui._state.current_spectrum
    assert gui._root.title_value == (
        f'{renamed_no_graph.graph_title()} :: Overlay :: tobes-ui'
    )

    # Deleting all spectra drops <graph name> cleanly
    gui._apply_state_change(gui._state.delete('all'), 'clear all')
    assert gui._root.title_value == 'Overlay :: tobes-ui'


def test_wavelength_calibration_gui_sets_window_title_suffix(monkeypatch):
    from tobes_ui.wavelength_calibration import (  # pylint: disable=import-outside-toplevel
        WavelengthCalibrationGUI,
    )
    from tests.gui_helpers import HeadlessRoot  # pylint: disable=import-outside-toplevel

    assert WavelengthCalibrationGUI.WINDOW_TITLE == 'Wavelength Calibration :: tobes-ui'

    root = HeadlessRoot()
    prop_calls = []

    class _WLCStubSpectrometer:
        def supports_wavelength_calibration(self):
            return True

        def read_wavelength_calibration(self):
            return [380.0, 1.0, 0.0, 0.0]

        def property_set(self, key, value):
            prop_calls.append((key, value))

    from tobes_ui.common_gui import AcquisitionRunner  # pylint: disable=import-outside-toplevel

    monkeypatch.setattr('tobes_ui.wavelength_calibration.configure_default_styles', lambda _r: None)
    monkeypatch.setattr(WavelengthCalibrationGUI, '_setup_ui', lambda _self: None)
    monkeypatch.setattr(AcquisitionRunner, 'start', lambda _self: None)
    WavelengthCalibrationGUI(root, _WLCStubSpectrometer())
    assert root.title_value == 'Wavelength Calibration :: tobes-ui'
    assert prop_calls == [('max_fps', 0)]


def test_confirm_unsaved_guards_clear_all_and_quit_when_enabled(monkeypatch):
    from tobes_ui.app_settings import AppSettings  # pylint: disable=import-outside-toplevel

    prompts: list[tuple[str, str, dict]] = []
    answer = {'value': False}

    def _askyesno(title, msg, **kw):
        prompts.append((title, msg, kw))
        return answer['value']

    monkeypatch.setattr('tobes_ui.new_plot.messagebox.askyesno', _askyesno)

    status_label = _LabelStub()
    gui = make_headless_plot_gui(
        graph=None,
        graph_type=GraphType.LINE,
        confirm_unsaved=True,
        history=HistoryWidgets(table=_HistoryTableStub()),
        status_bar=StatusBarWidgets(status_label=status_label),
    )
    wm_close = gui._root.protocols['WM_DELETE_WINDOW']
    assert wm_close.__self__ is gui
    assert wm_close.__func__ is type(gui).action_quit

    # Empty or clean history never prompts
    gui.action_delete('all')
    assert not prompts
    assert status_label.text == 'Nothing to delete.'

    gui._state.add_loaded('json:clean.json', make_spectrum({500: 10.0}, name='clean'), dirty=False)
    gui._state.add_loaded(None, make_spectrum({500: 20.0}, name='dirty1'), dirty=True)
    assert gui._state.dirty_count == 1

    # Single-item delete never prompts even when dirty
    dirty_uid = gui._state.history[1].uid
    gui.action_delete([dirty_uid])
    assert not prompts
    assert gui._state.dirty_count == 0

    # Re-add 2 dirty spectra -> declining clear-all aborts safely
    gui._state.add_loaded(None, make_spectrum({500: 20.0}, name='d1'), dirty=True)
    gui._state.add_loaded(None, make_spectrum({500: 30.0}, name='d2'), dirty=True)
    answer['value'] = False
    gui.action_delete('all')
    assert len(prompts) == 1
    assert '2 unsaved spectra' in prompts[0][1]
    assert status_label.text == 'Clear cancelled.'
    assert len(gui._state.history) == 3

    # Declining quit / WM_DELETE_WINDOW aborts closing
    gui._root.protocols['WM_DELETE_WINDOW']()
    assert len(prompts) == 2
    assert status_label.text == 'Quit cancelled.'
    assert gui._root.destroy_calls == 0

    # Accepting clear-all wipes history and subsequent quit no longer prompts
    answer['value'] = True
    gui.action_delete('all')
    assert len(prompts) == 3
    assert len(gui._state.history) == 0

    gui.action_quit()
    assert len(prompts) == 3
    assert gui._root.destroy_calls == 1

    # Disabling confirm_unsaved bypasses prompts even with dirty spectra on quit
    gui2 = make_headless_plot_gui(
        graph=None,
        graph_type=GraphType.LINE,
        confirm_unsaved=True,
        history=HistoryWidgets(table=_HistoryTableStub()),
        status_bar=StatusBarWidgets(status_label=_LabelStub()),
    )
    gui2.apply_app_settings(AppSettings(confirm_unsaved=False))
    gui2._state.add_loaded(None, make_spectrum({500: 50.0}, name='d3'), dirty=True)
    prompts.clear()
    gui2.action_quit()
    assert not prompts
    assert gui2._root.destroy_calls == 1


def _make_probe_graph_map(update_calls, redraw_calls):
    from tobes_ui.graphs import GraphSpectrum  # pylint: disable=import-outside-toplevel

    class _ProbeLine(GraphLine):
        def update(
            self, spectrum, additional_items=None, *, current_item=None, reference=None, dark=None
        ):
            update_calls.append(('line', spectrum, current_item, reference))
            super().update(
                spectrum, additional_items,
                current_item=current_item, reference=reference, dark=dark,
            )

        def redraw(self):
            redraw_calls.append('line')
            super().redraw()

    class _ProbeSpectrum(GraphSpectrum):
        def update(
            self, spectrum, additional_items=None, *, current_item=None, reference=None, dark=None
        ):
            update_calls.append(('spectrum', spectrum, current_item, reference))
            super().update(
                spectrum, additional_items,
                current_item=current_item, reference=reference, dark=dark,
            )

        def redraw(self):
            redraw_calls.append('spectrum')
            super().redraw()

    return {GraphType.LINE: _ProbeLine, GraphType.SPECTRUM: _ProbeSpectrum}


def test_plot_gui_startup_and_switch_render_once_without_churn(monkeypatch):
    from tobes_ui.new_plot import PlotGUI  # pylint: disable=import-outside-toplevel
    from tobes_ui.types import RefreshType  # pylint: disable=import-outside-toplevel
    from tests.gui_helpers import (  # pylint: disable=import-outside-toplevel
        FakePlotView,
        HeadlessRoot,
    )

    spec = make_spectrum({400: 10.0, 550: 100.0, 700: 20.0}, name='Startup Sample')
    root = HeadlessRoot()
    view = FakePlotView(
        root,
        plot_area=PlotAreaWidgets(plot_canvas=make_canvas()),
        initial_title=PlotGUI.APP_TITLE,
    )

    label_calls = []
    title_calls = []
    update_calls = []
    redraw_calls = []
    monkeypatch.setattr(view, 'set_bottom_labels', lambda hist, s: label_calls.append((hist, s)))
    monkeypatch.setattr(view, 'set_window_title', title_calls.append)
    graph_map = _make_probe_graph_map(update_calls, redraw_calls)
    monkeypatch.setattr('tobes_ui.new_plot.graph_class_for_type', graph_map.__getitem__)

    gui = PlotGUI(
        root,
        spectrometer=None,
        initial_data={'sample.json': spec},
        graph_type=GraphType.LINE,
        refresh_type=RefreshType.DISABLED,
        graph_options_store=GraphOptionsStore(),
        view=view,
    )
    try:
        assert len(update_calls) == 1
        assert update_calls[0][0] == 'line'
        assert update_calls[0][1] is spec
        assert update_calls[0][2] is gui._state.current
        assert redraw_calls == ['line']
        assert len(label_calls) == 1
        assert title_calls == [f'{spec.graph_title()} :: Line graph :: tobes-ui']

        # Switching to Spectrum populates GraphSpectrum on construction with single render pass
        gui.action_set_graph_type(GraphType.SPECTRUM)
        assert len(update_calls) == 2
        assert update_calls[1][0] == 'spectrum'
        assert update_calls[1][1] is spec
        assert redraw_calls == ['line', 'spectrum']
        assert len(label_calls) == 2
        assert title_calls == [
            f'{spec.graph_title()} :: Line graph :: tobes-ui',
            f'{spec.graph_title()} :: Spectrum :: tobes-ui',
        ]
    finally:
        gui.close()


def test_plot_gui_middle_drag_pan_suppresses_cursor_and_respects_zoomable():
    from tobes_ui.types import RefreshType  # pylint: disable=import-outside-toplevel

    class _PanZoomStub:
        def __init__(self, axis):
            self._axis = axis
            self.disabled = False
            self.showing_all = False
            self.is_panning = False
            self.press_calls = []
            self.motion_calls = []
            self.release_calls = []

        def update_limits(self, **_kw):
            pass

        def scroll_handler(self, _event):
            pass

        def button_press_handler(self, event):
            self.press_calls.append(event)
            if self.disabled or getattr(event, 'button', None) != 2:
                return False
            self.is_panning = True
            return True

        def motion_handler(self, event):
            if not self.is_panning:
                return False
            self.motion_calls.append(event)
            self._axis.set_xlim(420.0, 620.0)
            return True

        def button_release_handler(self, event):
            self.release_calls.append(event)
            if not self.is_panning:
                return False
            self.is_panning = False
            return True

    canvas = make_canvas()
    spec = make_spectrum({380: 10.0, 550: 100.0, 780: 20.0}, name='pan-test')
    graph = GraphLine(canvas, spectrum=spec)
    canvas.axis.set_xlim(400.0, 600.0)
    zoom = _PanZoomStub(canvas.axis)
    gui = make_headless_plot_gui(
        graph=graph,
        graph_type=GraphType.LINE,
        refresh_type=RefreshType.DISABLED,
        plot_area=PlotAreaWidgets(plot_canvas=canvas, xaxis_zoom=zoom),
    )
    try:
        # Show hover cursor before starting middle drag
        hover = SimpleNamespace(inaxes=canvas.axis, xdata=500.0, ydata=50.0, x=100.0)
        assert graph.on_motion(hover) is True
        assert graph._cursor.visible is True

        # Middle press starts pan and hides active cursor
        press = SimpleNamespace(button=2, inaxes=canvas.axis, x=100.0, xdata=500.0)
        gui._on_plot_button_press(press)
        assert zoom.is_panning is True
        assert graph._cursor.visible is False
        assert gui._motion_after_id is None

        # Drag motion pans xlim and does NOT schedule cursor hover callback
        drag = SimpleNamespace(inaxes=canvas.axis, x=80.0, xdata=480.0, buttons=frozenset({2}))
        gui._on_plot_motion(drag)
        assert canvas.axis.get_xlim() == pytest.approx((420.0, 620.0))
        assert gui._motion_after_id is None
        assert len(zoom.motion_calls) == 1

        # Release ends pan and schedules hover cursor refresh at release point
        release = SimpleNamespace(button=2, inaxes=canvas.axis, x=80.0, xdata=480.0)
        gui._on_plot_button_release(release)
        assert zoom.is_panning is False
        assert gui._motion_after_id is not None

        # Non-zoomable state (disabled zoom) ignores middle-mouse drag
        zoom.disabled = True
        gui._on_plot_button_press(press)
        assert zoom.is_panning is False
    finally:
        gui._cancel_pending_motion()
        graph.destroy()


def test_history_navigation_calls_see_current():
    gui, _canvas, _graph, ht, _xaz = _make_history_gui(history_size=10)
    try:
        for idx in range(3):
            spec = make_spectrum({400: 10.0 + idx, 550: 100.0}, name=f'S{idx}')
            gui._apply_state_change(gui._state.add_loaded(None, spec, dirty=False), f'seed-{idx}')

        assert ht.see_current_calls == 0

        gui.action_history_move(absolute=0)
        assert ht.see_current_calls == 1

        # Already at start (boundary no-op) still reveals current row
        gui.action_history_move(relative=-1)
        assert ht.see_current_calls == 2
        gui.action_history_move(absolute=0)
        assert ht.see_current_calls == 3

        gui.action_history_move(relative=1)
        assert ht.see_current_calls == 4
        gui.action_history_move(absolute=-1)
        assert ht.see_current_calls == 5

        # No live spectrum yet: action_show_live_capture does not call see_current
        gui.action_show_live_capture()
        assert ht.see_current_calls == 5

        # With live spectrum: both first switch and repeat call see_current
        live_spec = make_spectrum({400: 5.0, 550: 80.0}, name='Live')
        gui._apply_state_change(gui._state.record_live(live_spec), 'live')
        assert ht.see_current_calls == 5
        gui.action_show_live_capture()
        assert ht.see_current_calls == 6
        gui.action_show_live_capture()
        assert ht.see_current_calls == 7
    finally:
        gui._graph.destroy()


def test_plot_gui_syncs_overlay_item_colors_to_history():
    from tobes_ui.app_settings import AppSettings  # pylint: disable=import-outside-toplevel
    from tobes_ui.new_plot import PlotGUI  # pylint: disable=import-outside-toplevel
    from tobes_ui.types import RefreshType  # pylint: disable=import-outside-toplevel
    from tests.gui_helpers import FakePlotView, HeadlessRoot  # pylint: disable=import-outside-toplevel

    root = HeadlessRoot()
    view = FakePlotView(
        root,
        plot_area=PlotAreaWidgets(plot_canvas=make_canvas()),
        initial_title=PlotGUI.APP_TITLE,
    )
    gui = PlotGUI(
        root,
        spectrometer=None,
        initial_data={},
        graph_type=GraphType.LINE,
        refresh_type=RefreshType.DISABLED,
        graph_options_store=GraphOptionsStore(),
        view=view,
    )
    try:
        # Empty history in Line mode -> None; switching to Overlay -> empty dict {}
        assert view.history_item_colors is None
        gui.action_set_graph_type(GraphType.OVERLAY)
        assert isinstance(view.history_item_colors, dict) and not view.history_item_colors

        for name, val in (('Cur', 100.0), ('Ref', 120.0), ('Dark', 2.0)):
            spec = make_spectrum({400: 10.0, 550: val, 700: 20.0}, name=name)
            gui._apply_state_change(gui._state.add_loaded(None, spec, dirty=False), name)
        u_cur, u_ref, u_dark = (e.uid for e in gui._state.history.entries())

        # Make all visible so Overlay plots them all
        gui.action_visibility_change([u_cur, u_ref, u_dark], mode='set')
        gui.action_select([u_cur])
        assert isinstance(view.history_item_colors, dict)
        assert set(view.history_item_colors.keys()) == {u_cur, u_ref, u_dark}

        # Setting ref uses ref_line_spec.color
        gui.apply_app_settings(AppSettings(ref_line_color='#00aa55'))
        gui.action_reference_change([u_ref], mode='set')
        assert isinstance(view.history_item_colors, dict)
        assert view.history_item_colors[u_ref] == '#00aa55'

        # Setting dark with subtract_dark=True omits dark's swatch; turning it off restores it
        gui.action_dark_change([u_dark], mode='set')
        assert isinstance(view.history_item_colors, dict)
        assert u_dark not in view.history_item_colors
        gui._on_graph_option_change('display', {'raw_data': False, 'subtract_dark': False})
        assert isinstance(view.history_item_colors, dict)
        assert u_dark in view.history_item_colors

        # Changing overlay palette updates swatches immediately
        old_cur_color = view.history_item_colors[u_cur]
        gui.apply_app_settings(AppSettings(ref_line_color='#00aa55', overlay_palette='dark2'))
        assert isinstance(view.history_item_colors, dict)
        assert view.history_item_colors[u_cur] != old_cur_color

        # Switching back to Line clears color slot (None)
        gui.action_set_graph_type(GraphType.LINE)
        assert view.history_item_colors is None
    finally:
        gui.close()


class _RecordingHistoryTable:
    def __init__(self):
        self.selected_uid = None
        self.see_current_calls = 0

    def add_item(self, *_a, **_kw):
        pass

    def delete_item(self, *_a, **_kw):
        pass

    def update_item(self, *_a, **_kw):
        pass

    def select_item(self, item):
        self.selected_uid = item.uid if item is not None else None

    def see_current(self):
        self.see_current_calls += 1


def _make_overlay_dblclick_gui():
    from matplotlib.backends.backend_agg import FigureCanvasAgg  # pylint: disable=import-outside-toplevel
    from matplotlib.figure import Figure  # pylint: disable=import-outside-toplevel
    from tobes_ui.new_plot import PlotGUI  # pylint: disable=import-outside-toplevel
    from tobes_ui.types import RefreshType  # pylint: disable=import-outside-toplevel
    from tests.gui_helpers import FakePlotView, HeadlessRoot  # pylint: disable=import-outside-toplevel

    fig = Figure(figsize=(6.0, 4.0), dpi=100)
    ax = fig.add_subplot(111)
    canvas = FigureCanvasAgg(fig)
    root = HeadlessRoot()
    table = _RecordingHistoryTable()
    view = FakePlotView(
        root,
        history=HistoryWidgets(table=table),
        plot_area=PlotAreaWidgets(plot_canvas=canvas),
        initial_title=PlotGUI.APP_TITLE,
    )
    gui = PlotGUI(
        root,
        spectrometer=None,
        initial_data={},
        graph_type=GraphType.OVERLAY,
        refresh_type=RefreshType.DISABLED,
        graph_options_store=GraphOptionsStore(),
        view=view,
    )
    return gui, root, table, canvas, ax


def test_plot_gui_overlay_double_click_activates_curve_in_history():
    gui, root, table, canvas, ax = _make_overlay_dblclick_gui()
    try:
        gui.action_auto_capture_into_history(False)
        for name, level in (('CurveA', 100.0), ('CurveRef', 300.0)):
            spec = make_spectrum({400: level, 550: level, 700: level}, name=name)
            gui._apply_state_change(gui._state.add_loaded(None, spec, dirty=False), name)
        spec_live = make_spectrum({400: 500.0, 550: 500.0, 700: 500.0}, name='Live')
        gui._apply_state_change(gui._state.record_live(spec_live), 'live')
        u_a, u_ref = (e.uid for e in gui._state.history.entries())
        u_live = gui._state.live_item.uid
        gui.action_visibility_change([u_a, u_ref, u_live], mode='set')
        gui.action_reference_change([u_ref], mode='set')
        gui._on_graph_option_change('y_axis', {'mode': 'global', 'scale': 'linear'})
        gui.action_select([u_a])
        canvas.draw()

        def _click(y_val, *, button=1, dblclick=True):
            return SimpleNamespace(
                inaxes=ax, button=button, dblclick=dblclick, xdata=550.0, ydata=y_val
            )

        for bad_ev in (
            _click(300.0, button=1, dblclick=False),
            _click(300.0, button=2, dblclick=True),
            _click(300.0, button=3, dblclick=True),
            _click(200.0, button=1, dblclick=True),
        ):
            gui._on_plot_button_press(bad_ev)
            assert gui._state.current.uid == u_a
            assert table.see_current_calls == 0

        gui._on_plot_motion(_click(300.0, dblclick=False))
        pending_id = gui._motion_after_id
        assert pending_id is not None
        gui._on_plot_button_press(_click(300.0))
        assert pending_id in root.cancelled_after_ids
        assert gui._state.current.uid == u_ref
        assert table.selected_uid == u_ref
        assert table.see_current_calls == 1
        assert 'CurveRef' in (root.title_value or '')

        canvas.draw()
        gui._on_plot_button_press(_click(300.0))
        assert gui._state.current.uid == u_ref
        assert table.see_current_calls == 2

        gui._on_plot_button_press(_click(500.0))
        assert gui._state.current.uid == u_live
        assert table.selected_uid == u_live
        assert table.see_current_calls == 3

        gui.action_set_graph_type(GraphType.LINE)
        canvas.draw()
        gui._on_plot_button_press(_click(100.0))
        assert gui._state.current.uid == u_live
        assert table.see_current_calls == 3

        gui.action_set_graph_type(GraphType.OVERLAY)
        gui.close()
        gui._on_plot_button_press(_click(100.0))
        assert gui._state.current.uid == u_live
        assert table.see_current_calls == 3
    finally:
        if not gui._acquisition.closed:
            gui.close()


def _populate_scrollable_overlay(gui, root):
    gui.action_show_history_panel(True)
    for idx in range(30):
        y_level = 200.0 if idx == 0 else 50.0
        spec = make_spectrum({400: y_level, 550: y_level, 700: y_level}, name=f'Hist{idx:02d}')
        gui._apply_state_change(gui._state.add_loaded(None, spec, dirty=False), f'h{idx}')
    entries = list(gui._state.history.entries())
    target, last = entries[0], entries[-1]
    gui.action_visibility_change([e.uid for e in entries], mode='unset')
    gui.action_visibility_change([target.uid, last.uid], mode='set')
    gui._on_graph_option_change('y_axis', {'mode': 'global', 'scale': 'linear'})
    gui.action_select([last.uid])
    root.update()
    return target


def test_live_tk_overlay_double_click_selects_and_scrolls_history():
    import tkinter as tk  # pylint: disable=import-outside-toplevel
    from matplotlib.backend_bases import MouseEvent  # pylint: disable=import-outside-toplevel
    from tobes_ui.new_plot import PlotGUI  # pylint: disable=import-outside-toplevel
    from tobes_ui.types import RefreshType  # pylint: disable=import-outside-toplevel
    from tests.test_wrap_frame import _scaled_geometry  # pylint: disable=import-outside-toplevel

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Cannot open Tk display: {exc}')
        return
    gui = None
    try:
        root.overrideredirect(True)
        root.geometry(_scaled_geometry(root, 960, 480))
        gui = PlotGUI(
            root,
            spectrometer=None,
            initial_data={},
            graph_type=GraphType.OVERLAY,
            refresh_type=RefreshType.DISABLED,
            graph_options_store=GraphOptionsStore(),
        )
        target = _populate_scrollable_overlay(gui, root)
        canvas = gui._view.plot_area.plot_canvas
        canvas.draw()
        table = gui._view.history.table
        table.yview_moveto(1.0)
        root.update()

        px, py = canvas.figure.axes[0].transData.transform((550.0, 200.0))
        ev = MouseEvent('button_press_event', canvas, px, py, button=1, dblclick=True)
        canvas.callbacks.process('button_press_event', ev)
        root.update()

        assert gui._state.current.uid == target.uid
        target_iid = table._uid_to_iid[target.uid]
        assert table._current_iid == target_iid
        assert table.CURRENT_TAG in table.item(target_iid, 'tags')
        assert table.bbox(target_iid)
    finally:
        if gui is not None:
            gui.close()
        else:
            root.destroy()
