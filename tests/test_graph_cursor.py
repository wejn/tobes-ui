"""Unit tests for Graph-owned interactive cursors and PlotGUI pointer delegation."""

from datetime import datetime
from types import SimpleNamespace

from matplotlib.backends.backend_agg import FigureCanvasAgg
import pytest

from tobes_ui.captured_spectrum import CapturedSpectrum
from tobes_ui.graph_base import Graph
from tobes_ui.graphs import (
    GraphCIE1931,
    GraphLine,
    GraphOverlay,
    GraphSpectrum,
    GraphTM3018,
    XYGraph,
)
from tobes_ui.spectrometer import ExposureMode, ExposureStatus, Spectrum
from tobes_ui.types import GraphType

from tests.gui_helpers import make_headless_plot_gui
from tests.test_graph_options import make_canvas, make_spectrum

# pylint: disable=missing-function-docstring,missing-class-docstring,protected-access
# pylint: disable=too-few-public-methods,too-many-locals


def _motion(axis, xdata, ydata=100.0):
    return SimpleNamespace(inaxes=axis, xdata=xdata, ydata=ydata)


def test_xy_graph_cursor_lazy_creation_snapping_dedup_leave_and_destroy():
    for graph_cls in (GraphLine, GraphSpectrum):
        canvas = make_canvas()
        spec = Spectrum(
            status=ExposureStatus.NORMAL,
            exposure=ExposureMode.MANUAL,
            time=10.0,
            spd={400: 10.0, 600: 300.0, 700: 120.0},
            wavelength_range=range(380, 780),
            wavelengths_raw=[395.5, 600.25, 705.75],
            spd_raw=[5.0, 250.0, 15.0],
            ts=datetime(2026, 1, 1, 12, 0, 0),
            name='cursor-test',
            y_axis='Counts',
            device='fake',
            meta={},
        )
        graph = graph_cls(canvas, spectrum=spec)
        ax = canvas.axis

        # Lazy creation: zero cursor artists exist before first hover
        assert graph._cursor._dot is None
        assert graph._cursor._annot is None
        assert len(ax.lines) == 1
        assert not ax.texts

        # Snap near 600.0 nm (right+top side of 400..700 -> ha='right', va='top')
        assert graph.on_motion(_motion(ax, 599.6)) is True
        assert graph._cursor.visible is True
        assert graph._cursor._dot.get_visible() is True
        assert list(graph._cursor._dot.get_xdata()) == pytest.approx([600.0])
        assert list(graph._cursor._dot.get_ydata()) == pytest.approx([300.0])
        annot = graph._cursor._annot
        assert annot.get_visible() is True
        assert annot.get_text() == 'λ: 600.0 nm\nValue: 300.0000'
        assert annot.get_ha() == 'right'
        assert annot.get_va() == 'top'

        # Duplicate hover on same snapped point does not trigger redraw
        assert graph.on_motion(_motion(ax, 599.7)) is False

        # Left+bottom point flips alignment to left/bottom
        assert graph.on_motion(_motion(ax, 400.2)) is True
        assert annot.get_text() == 'λ: 400.0 nm\nValue: 10.0000'
        assert annot.get_ha() == 'left'
        assert annot.get_va() == 'bottom'

        # Toggle raw_data -> active hover refreshes to raw wavelengths
        graph.apply_options('display', {'raw_data': True})
        assert annot.get_text() == 'λ: 395.5 nm\nValue: 5.0000'

        # Moving outside data domain hides cursor once, then stays clean
        assert graph.on_motion(_motion(ax, 350.0)) is True
        assert graph._cursor.visible is False
        assert graph._cursor._dot.get_visible() is False
        assert annot.get_visible() is False
        assert graph.on_motion(_motion(ax, 340.0)) is False

        # Hover again, then pointer leaves axes or xdata=None
        assert graph.on_motion(_motion(ax, 600.1)) is True
        assert graph._cursor.visible is True
        assert graph.on_leave() is True
        assert graph._cursor.visible is False
        assert graph.on_leave() is False

        assert graph.on_motion(_motion(ax, 600.1)) is True
        assert graph.on_motion(_motion(None, 600.1)) is True
        assert graph._cursor.visible is False

        # Clearing spectrum hides an active cursor
        assert graph.on_motion(_motion(ax, 600.1)) is True
        graph.update(None, [])
        assert graph._cursor.visible is False

        # destroy() cleanly removes lazy artists
        graph.update(spec)
        assert graph.on_motion(_motion(ax, 550.1)) is True
        graph.destroy()
        assert graph._cursor._dot is None
        assert graph._cursor._annot is None
        assert not ax.lines
        assert not ax.texts


def test_xy_graph_live_update_refreshes_hover_and_log_y_masks_nonpositive_dot():
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    spec1 = make_spectrum({400: 10.0, 500: 0.0, 550: 400.0, 700: 100.0})
    graph = GraphLine(canvas, spectrum=spec1)
    ax = canvas.axis

    # Hover zero value in linear mode: dot shown at 0.0
    assert graph.on_motion(_motion(ax, 500.0)) is True
    assert graph._cursor._dot.get_visible() is True
    assert graph._cursor._annot.get_text() == 'λ: 500.0 nm\nValue: 0.0000'

    # Switch to log-Y: dot hidden at non-positive point while readout text remains visible
    graph.apply_options('y_axis', {'mode': 'auto', 'scale': 'log'})
    assert graph._cursor.visible is True
    assert graph._cursor._dot.get_visible() is False
    assert graph._cursor._annot.get_visible() is True
    assert graph._cursor._annot.get_text() == 'λ: 500.0 nm\nValue: 0.0000'
    agg.draw()

    # Hover positive point in log-Y: test geometric midpoint quadrant flip
    # ylim = (10.0, 420.0) -> geometric mid = sqrt(4200) ~= 64.8 < 100.0 (arithmetic mid = 215)
    assert graph.on_motion(_motion(ax, 700.0)) is True
    assert graph._cursor._dot.get_visible() is True
    assert graph._cursor._annot.get_va() == 'top'

    # Live capture updates refresh the hovered point value automatically
    spec2 = make_spectrum({400: 10.0, 500: 5e-5, 550: 400.0, 700: 250.0})
    graph.update(spec2)
    assert graph._cursor._annot.get_text() == 'λ: 700.0 nm\nValue: 250.0000'
    assert graph.on_motion(_motion(ax, 500.0)) is True
    assert graph._cursor._annot.get_text() == 'λ: 500.0 nm\nValue: 5.000e-05'


def test_graph_overlay_cursor_diff_table_and_legend_toggle():
    canvas = make_canvas()
    cur = CapturedSpectrum(
        spectrum=make_spectrum({400: 50.0, 550: 100.0, 700: 200.0}, name='cur'),
        visible=True,
    )
    c2 = CapturedSpectrum(
        spectrum=make_spectrum({400: 100.0, 550: 200.0, 700: 50.0}, name='double'),
        visible=True,
    )
    c3 = CapturedSpectrum(
        spectrum=make_spectrum({400: 0.0, 550: 2000.0, 700: 100.0}, name='huge'),
        visible=True,
    )

    graph = GraphOverlay(canvas)
    ax = canvas.axis

    # 1. Single curve without reference uses simplified non-monospace readout + vline
    graph.update(cur.spectrum, [], current_item=cur)
    assert graph.on_motion(_motion(ax, 550.0)) is True
    assert graph._cursor._vline is not None and graph._cursor._vline.get_visible() is True
    assert graph._cursor._annot.get_fontfamily() != ['monospace']
    assert graph._cursor._annot.get_text() == 'λ: 550.0 nm\nValue: 100.0000'

    # 2. Multi-curve without reference: current is (   ref   ), others show % diff
    graph.update(cur.spectrum, [c2, c3], current_item=cur)
    text = graph._cursor._annot.get_text()
    assert graph._cursor._annot.get_fontfamily() == ['monospace']
    lines = text.splitlines()
    assert lines[0] == 'λ: 550.0 nm'
    assert 'cur' in lines[1] and '(   ref   )' in lines[1]
    assert 'double' in lines[2] and '(  +100.0%)' in lines[2]
    assert 'huge' in lines[3] and '+1.9e+03%' in lines[3]

    # 3. Visible reference switches baseline to reference and keeps table when legend hidden
    c2.reference = True
    graph.apply_options('display', {'raw_data': False, 'show_legend': False})
    graph.update(cur.spectrum, [c2, c3], current_item=cur, reference=c2)
    ref_lines = graph._cursor._annot.get_text().splitlines()
    assert 'cur' in ref_lines[1] and '(   -50.0%)' in ref_lines[1]
    assert 'double [ref]' in ref_lines[2] and '(   ref   )' in ref_lines[2]


def test_graph_overlay_cursor_scaling_gaps_and_row_cap():
    canvas = make_canvas()
    cur = CapturedSpectrum(
        spectrum=make_spectrum({400: 50.0, 550: 100.0, 700: 200.0}, name='cur'),
        visible=True,
    )
    c2 = CapturedSpectrum(
        spectrum=make_spectrum({400: 100.0, 550: 200.0, 700: 50.0}, name='double'),
        visible=True,
    )
    hidden_ref = CapturedSpectrum(
        spectrum=make_spectrum({400: 0.0, 550: 50.0, 700: 100.0}, name='href'),
        visible=False,
        reference=True,
    )

    graph = GraphOverlay(canvas)
    ax = canvas.axis

    # 1. Hidden reference with ratio scaling: zero in href creates NaN gap & (   n/a   )
    graph.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550})
    graph.update(cur.spectrum, [c2], current_item=cur, reference=hidden_ref)
    assert graph.on_motion(_motion(ax, 550.0)) is True
    ratio_lines = graph._cursor._annot.get_text().splitlines()
    assert 'cur' in ratio_lines[1] and '2.0000' in ratio_lines[1]
    assert '(  +100.0%)' in ratio_lines[1]
    assert 'double' in ratio_lines[2] and '4.0000' in ratio_lines[2]
    assert '(  +300.0%)' in ratio_lines[2]

    # At 400.0 nm href == 0.0 -> all scaled series have NaN -> cursor hides cleanly
    assert graph.on_motion(_motion(ax, 400.0)) is True
    assert graph._cursor.visible is False
    assert graph._cursor._dot.get_visible() is False

    # Partial wavelength coverage without ref hides dot and shows 'n/a' for missing curve
    cur_partial = CapturedSpectrum(
        spectrum=make_spectrum({500: 100.0, 700: 200.0}, name='cur'),
        visible=True,
    )
    graph.on_leave()
    graph.apply_options('reference_scale', {'mode': 'none', 'wavelength': 550})
    graph.update(cur_partial.spectrum, [c2], current_item=cur_partial)
    assert graph.on_motion(_motion(ax, 400.0)) is True
    gap_lines = graph._cursor._annot.get_text().splitlines()
    assert 'n/a' in gap_lines[1] and '(   ref   )' in gap_lines[1]
    assert '100.0000' in gap_lines[2] and '(   n/a   )' in gap_lines[2]
    assert graph._cursor._dot.get_visible() is False

    # 2. Match scaling uses matched values cleanly
    graph.apply_options('reference_scale', {'mode': 'match', 'wavelength': 550})
    graph.update(cur.spectrum, [c2], current_item=cur, reference=hidden_ref)
    assert graph.on_motion(_motion(ax, 550.0)) is True
    match_lines = graph._cursor._annot.get_text().splitlines()
    assert '50.0000' in match_lines[1] and '(    +0.0%)' in match_lines[1]

    # 3. > MAX_LEGEND_ITEMS curves caps table and appends '+ N more'
    extra = [
        CapturedSpectrum(
            spectrum=make_spectrum({400: 10.0, 550: 100.0 + i, 700: 20.0}, name=f's{i}'),
            visible=True,
        )
        for i in range(11)
    ]
    graph.apply_options('reference_scale', {'mode': 'none', 'wavelength': 550})
    graph.update(cur.spectrum, extra, current_item=cur)
    capped_lines = graph._cursor._annot.get_text().splitlines()
    assert len(capped_lines) == 1 + GraphOverlay.MAX_LEGEND_ITEMS + 1
    assert capped_lines[-1] == '+ 2 more'


def test_non_xy_graphs_cursor_hooks_are_safe_noops():
    spec = make_spectrum({wl: 100.0 for wl in range(380, 781, 5)}, name='flat')
    for graph_cls in (GraphCIE1931, GraphTM3018):
        canvas = make_canvas()
        graph = graph_cls(canvas, spectrum=spec)
        ax = canvas.axis
        lines_before = len(ax.lines)
        texts_before = len(ax.texts)
        assert graph.on_motion(_motion(ax, 0.3, 0.3)) is False
        assert graph.on_leave() is False
        assert len(ax.lines) == lines_before
        assert len(ax.texts) == texts_before


def test_plot_gui_wires_motion_and_leave_callbacks(monkeypatch):
    mpl_callbacks = {}

    class _FakeFigCanvas:
        def __init__(self, fig, _parent):
            self.figure = fig
            self._widget = SimpleNamespace()

        def mpl_connect(self, event_name, callback):
            mpl_callbacks[event_name] = callback
            return len(mpl_callbacks)

        def get_tk_widget(self):
            return self._widget

    monkeypatch.setattr('tobes_ui.new_plot.FigureCanvasTkAgg', _FakeFigCanvas)
    stub_gui = make_headless_plot_gui()
    stub_gui._setup_plot(object())
    assert 'motion_notify_event' in mpl_callbacks
    assert 'axes_leave_event' in mpl_callbacks

    class _SpyGraph(Graph):
        def __init__(self, canvas):
            super().__init__(canvas)
            self._xlim = XYGraph.DEFAULT_XLIM
            self._ylim = XYGraph.DEFAULT_YLIM
            self.motion_calls = []
            self.leave_calls = []
            self.next_motion = True
            self.next_leave = False
            self.redraws = 0

        def _clear(self):
            pass

        def _update(self, spectrum, additional_items):
            pass

        def on_motion(self, event) -> bool:
            self.motion_calls.append(event)
            return self.next_motion

        def on_leave(self, event=None) -> bool:
            self.leave_calls.append(event)
            return self.next_leave

        def redraw(self):
            self.redraws += 1

    spy = _SpyGraph(make_canvas())
    stub_gui._graph = spy
    ev_move = SimpleNamespace(inaxes=spy._axis, xdata=500.0)
    mpl_callbacks['motion_notify_event'](ev_move)
    assert spy.motion_calls == [ev_move]
    assert spy.redraws == 1

    spy.next_motion = False
    mpl_callbacks['motion_notify_event'](ev_move)
    assert spy.redraws == 1

    ev_leave = SimpleNamespace(inaxes=spy._axis)
    mpl_callbacks['axes_leave_event'](ev_leave)
    assert spy.leave_calls == [ev_leave]
    assert spy.redraws == 1

    spy.next_leave = True
    mpl_callbacks['axes_leave_event'](ev_leave)
    assert spy.redraws == 2


def test_plot_gui_graph_switch_cleans_cursor_and_reroutes_hover():
    canvas = make_canvas()
    gui = make_headless_plot_gui(
        graph=None,
        graph_type=None,
        ui_elements={'plot_canvas': canvas},
    )
    spec = make_spectrum(
        {wl: 200.0 if wl == 550 else 50.0 for wl in range(400, 701, 10)},
        name='live',
    )
    gui._state.add_loaded('json:s.json', spec)

    gui.action_set_graph_type(GraphType.LINE)
    first_graph = gui._graph
    assert isinstance(first_graph, GraphLine)
    assert gui._on_plot_motion(_motion(canvas.axis, 550.0)) is None
    assert first_graph._cursor.visible is True
    assert canvas.draw_idle_calls >= 2

    # Switching to Overlay destroys Line cursor cleanly and routes hover to Overlay
    gui.action_set_graph_type(GraphType.OVERLAY)
    assert first_graph._cursor._dot is None
    assert first_graph._cursor._annot is None
    overlay_graph = gui._graph
    assert isinstance(overlay_graph, GraphOverlay)
    gui._on_plot_motion(_motion(canvas.axis, 550.0))
    assert overlay_graph._cursor.visible is True
    assert overlay_graph._cursor._vline.get_visible() is True

    # Switching to CIE1931 destroys Overlay cursor and handles hover as safe no-op
    gui.action_set_graph_type(GraphType.CIE1931)
    assert overlay_graph._cursor._dot is None
    assert overlay_graph._cursor._vline is None
    gui._on_plot_motion(_motion(canvas.axis, 0.3, 0.3))
    gui._on_plot_leave(SimpleNamespace(inaxes=canvas.axis))
