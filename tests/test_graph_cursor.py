"""Unit tests for Graph-owned interactive cursors and PlotGUI pointer delegation."""

# pylint: disable=too-many-lines

from datetime import datetime
import io
import tkinter as tk
from types import SimpleNamespace
import warnings

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
import numpy as np
import pytest

from tobes_ui.captured_spectrum import CapturedSpectrum
from tobes_ui.graph_base import Graph
from tobes_ui.graphs import (
    GraphCIE1931,
    GraphCIE1960UCS,
    GraphCIE1976UCS,
    GraphLine,
    GraphOverlay,
    GraphSpectrum,
    GraphTM3018,
    XYGraph,
)
from tobes_ui.plot_view import PlotAreaWidgets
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

        # Toggle raw_data -> active hover refreshes to raw wavelengths (:.2f nm)
        graph.apply_options('display', {'raw_data': True})
        assert annot.get_text() == 'λ: 395.50 nm\nValue: 5.0000'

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


def test_xy_graph_live_update_refreshes_hover_and_symlog_y_shows_nonpositive_dot():
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    spec1 = make_spectrum({400: -15.0, 500: 0.0, 550: 400.0, 700: 100.0})
    graph = GraphLine(canvas, spectrum=spec1)
    ax = canvas.axis

    # Hover zero value in linear mode: dot shown at 0.0
    assert graph.on_motion(_motion(ax, 500.0)) is True
    assert graph._cursor._dot.get_visible() is True
    assert graph._cursor._annot.get_text() == 'λ: 500.0 nm\nValue: 0.0000'

    # Switch to symlog-Y: dot stays visible at 0.0 and negative points
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph.apply_options('y_axis', {'mode': 'auto', 'scale': 'log'})
        assert ax.get_yscale() == 'symlog'
        assert graph._cursor.visible is True
        assert graph._cursor._dot.get_visible() is True
        assert list(graph._cursor._dot.get_ydata()) == pytest.approx([0.0])
        assert graph._cursor._annot.get_visible() is True
        assert graph._cursor._annot.get_text() == 'λ: 500.0 nm\nValue: 0.0000'
        agg.draw()

        assert graph.on_motion(_motion(ax, 400.0)) is True
        assert graph._cursor._dot.get_visible() is True
        assert list(graph._cursor._dot.get_ydata()) == pytest.approx([-15.0])
        assert graph._cursor._annot.get_text() == 'λ: 400.0 nm\nValue: -15.0000'
        agg.draw()

        # Hover positive point near right edge in symlog-Y: placed strictly left & inside axes
        assert graph.on_motion(_motion(ax, 700.0)) is True
        assert graph._cursor._dot.get_visible() is True
        renderer = agg.get_renderer()
        ax_bb = ax.get_window_extent(renderer)
        patch_bb = graph._cursor._annot.get_bbox_patch().get_window_extent(renderer)
        assert patch_bb.x1 < ax.transData.transform((700.0, 100.0))[0]
        assert patch_bb.x0 >= ax_bb.x0 and patch_bb.x1 <= ax_bb.x1
        assert patch_bb.y0 >= ax_bb.y0 and patch_bb.y1 <= ax_bb.y1

        # Live capture updates refresh the hovered point value automatically
        spec2 = make_spectrum({400: -15.0, 500: 5e-5, 550: 400.0, 700: 250.0})
        graph.update(spec2)
        assert graph._cursor._annot.get_text() == 'λ: 700.0 nm\nValue: 250.0000'
        assert graph.on_motion(_motion(ax, 500.0)) is True
        assert graph._cursor._annot.get_text() == 'λ: 500.0 nm\nValue: 5.000e-05'

        # Toggling linear <-> symlog with identical fixed ylim refreshes cursor state
        graph.apply_options('y_axis', {'mode': 'fixed', 'min': 1.0, 'max': 500.0, 'scale': 'log'})
        assert graph.on_motion(_motion(ax, 700.0)) is True
        tok_symlog = graph._cursor.state_token
        graph.apply_options(
            'y_axis', {'mode': 'fixed', 'min': 1.0, 'max': 500.0, 'scale': 'linear'}
        )
        tok_linear = graph._cursor.state_token
        assert tok_linear != tok_symlog


def test_graph_overlay_symlog_y_shows_nonpositive_dot():
    ovl_canvas = make_canvas()
    ovl_agg = FigureCanvasAgg(ovl_canvas.figure)
    ovl_cur = CapturedSpectrum(
        spectrum=make_spectrum({400: -12.0, 500: 0.0, 600: 200.0}, name='neg'),
        visible=True,
    )
    ovl = GraphOverlay(ovl_canvas, options={'y_axis': {'mode': 'auto', 'scale': 'log'}})
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        ovl.update(ovl_cur.spectrum, [], current_item=ovl_cur)
        assert ovl.on_motion(_motion(ovl_canvas.axis, 400.0)) is True
        assert ovl._cursor._dot.get_visible() is True
        assert list(ovl._cursor._dot.get_ydata()) == pytest.approx([-12.0])
        assert ovl.on_motion(_motion(ovl_canvas.axis, 500.0)) is True
        assert ovl._cursor._dot.get_visible() is True
        assert list(ovl._cursor._dot.get_ydata()) == pytest.approx([0.0])
        ovl_agg.draw()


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

    # 2. Multi-curve without reference: current is (baseline ), others show % diff
    graph.update(cur.spectrum, [c2, c3], current_item=cur)
    assert graph._cursor._rich_box is not None
    assert graph._cursor._rich_box.artist.get_visible() is True
    assert graph._cursor._annot.get_visible() is False
    text = graph._cursor.tooltip_text()
    lines = text.splitlines()
    assert lines[0] == 'λ: 550.0 nm'
    assert 'cur' in lines[1] and '(baseline )' in lines[1]
    assert 'double' in lines[2] and '(  +100.0%)' in lines[2]
    assert 'huge' in lines[3] and '+1.9e+03%' in lines[3]

    # 3. Visible reference switches baseline to reference and keeps table when legend hidden
    graph.apply_options('display', {'raw_data': False, 'show_legend': False})
    graph.update(cur.spectrum, [c2, c3], current_item=cur, reference=c2)
    ref_lines = graph._cursor.tooltip_text().splitlines()
    assert 'cur' in ref_lines[1] and '(   -50.0%)' in ref_lines[1]
    assert 'double [ref]' in ref_lines[2] and '(   ref   )' in ref_lines[2]

    # 4. Raw mode uses :.2f nm precision for overlay cursor header
    graph.apply_options('display', {'raw_data': True, 'show_legend': False})
    assert graph._cursor.tooltip_text().splitlines()[0] == 'λ: 550.00 nm'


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
    )

    graph = GraphOverlay(canvas)
    ax = canvas.axis

    # 1. Hidden reference with ratio scaling: zero in href creates NaN gap & (   n/a   )
    graph.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550})
    graph.update(cur.spectrum, [c2], current_item=cur, reference=hidden_ref)
    assert graph.on_motion(_motion(ax, 550.0)) is True
    ratio_lines = graph._cursor.tooltip_text().splitlines()
    assert 'cur' in ratio_lines[1] and '2.0000' in ratio_lines[1]
    assert '(  +100.0%)' in ratio_lines[1]
    assert 'double' in ratio_lines[2] and '4.0000' in ratio_lines[2]
    assert '(  +300.0%)' in ratio_lines[2]

    # At 400.0 nm href == 0.0 -> all scaled series have NaN -> compact (masked) readout
    assert graph.on_motion(_motion(ax, 400.0)) is True
    assert graph._cursor.visible is True
    assert graph._cursor._dot.get_visible() is False
    assert graph._cursor._vline.get_visible() is True
    assert graph._cursor.tooltip_text() == 'λ: 400.0 nm\n(masked)'

    # Outside all spectra's wavelength bounds -> cursor hides cleanly
    assert graph.on_motion(_motion(ax, 200.0)) is True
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
    assert graph.on_motion(_motion(ax, 400.0, ydata=10.0)) is True
    gap_lines = graph._cursor.tooltip_text().splitlines()
    assert 'n/a' in gap_lines[1] and '(baseline )' in gap_lines[1]
    assert '100.0000' in gap_lines[2] and '(   n/a   )' in gap_lines[2]
    assert graph._cursor._dot.get_visible() is False
    # Directly hovering c2 at 400.0 nm snaps dot to c2 with c2's color
    import matplotlib.colors as mcolors  # pylint: disable=import-outside-toplevel
    c2_hex = mcolors.to_hex(graph._line_pool.get(c2.uid).artist.get_color())
    assert graph.on_motion(_motion(ax, 400.0, ydata=100.0)) is True
    assert graph._cursor._dot.get_visible() is True
    assert list(graph._cursor._dot.get_ydata()) == pytest.approx([100.0])
    assert mcolors.to_hex(graph._cursor._dot.get_markerfacecolor()) == c2_hex

    # 2. Match scaling uses matched values cleanly
    graph.apply_options('reference_scale', {'mode': 'match', 'wavelength': 550})
    graph.update(cur.spectrum, [c2], current_item=cur, reference=hidden_ref)
    assert graph.on_motion(_motion(ax, 550.0)) is True
    match_lines = graph._cursor.tooltip_text().splitlines()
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
    capped_lines = graph._cursor.tooltip_text().splitlines()
    assert len(capped_lines) == 1 + GraphOverlay.MAX_LEGEND_ITEMS + 1
    assert capped_lines[-1] == '+ 2 more'


def test_graph_overlay_cursor_diff_table_adapts_to_short_height():
    dpi = 138
    fig = Figure(figsize=(8.0, 250 / dpi), dpi=dpi)
    fig.add_subplot(111)
    canvas = FigureCanvasAgg(fig)
    fig.set_layout_engine('compressed')

    items = [
        CapturedSpectrum(
            spectrum=make_spectrum({400: 10.0, 550: 100.0 + i, 700: 20.0}, name=f'spec{i}'),
            visible=True,
        )
        for i in range(17)
    ]
    graph = GraphOverlay(canvas)
    graph.update(items[0].spectrum, items[1:], current_item=items[0], reference=items[1])
    canvas.draw()

    readout = graph._cursor_readout(550.0)
    assert readout is not None
    lines = readout.text.splitlines()
    assert 3 <= len(lines) < 1 + GraphOverlay.MAX_LEGEND_ITEMS + 1
    assert 'spec0' in lines[1]
    assert 'spec1 [ref]' in lines[2]
    assert lines[-1].startswith('+ ') and lines[-1].endswith(' more')

    fig.set_size_inches(8.0, 150 / dpi, forward=False)
    canvas.draw()
    short_readout = graph._cursor_readout(550.0)
    assert short_readout is not None
    assert short_readout.text.splitlines()[-1] == '(17 spectra)'
    graph.destroy()


def test_non_xy_graphs_cursor_hooks_are_safe_noops():
    spec = make_spectrum({wl: 100.0 for wl in range(380, 781, 5)}, name='flat')
    for graph_cls in (GraphTM3018,):
        canvas = make_canvas()
        graph = graph_cls(canvas, spectrum=spec)
        ax = canvas.axis
        lines_before = len(ax.lines)
        texts_before = len(ax.texts)
        assert graph.on_motion(_motion(ax, 0.3, 0.3)) is False
        assert graph.on_leave() is False
        assert len(ax.lines) == lines_before
        assert len(ax.texts) == texts_before


def test_plot_gui_wires_motion_and_leave_callbacks(monkeypatch):  # pylint: disable=too-many-statements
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

    from tobes_ui.plot_view import PlotView  # pylint: disable=import-outside-toplevel

    monkeypatch.setattr('tobes_ui.plot_view.FigureCanvasTkAgg', _FakeFigCanvas)
    stub_gui = make_headless_plot_gui()
    PlotView(stub_gui._root).build_plot(object(), stub_gui._make_view_config().canvas_callbacks)
    assert 'motion_notify_event' in mpl_callbacks
    assert 'axes_leave_event' in mpl_callbacks

    class _SpyGraph(Graph):  # pylint: disable=too-many-instance-attributes
        def __init__(self, canvas):
            super().__init__(canvas)
            self._xlim = XYGraph.DEFAULT_XLIM
            self._ylim = XYGraph.DEFAULT_YLIM
            self.motion_calls = []
            self.leave_calls = []
            self.next_motion = True
            self.next_leave = False
            self.redraws = 0
            self.cursor_redraws = 0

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

        def redraw_cursor(self):
            self.cursor_redraws += 1

    spy = _SpyGraph(make_canvas())
    stub_gui._graph = spy
    ev1, ev2, ev3 = (
        SimpleNamespace(inaxes=spy._axis, xdata=wl) for wl in (420.0, 460.0, 500.0)
    )
    for ev in (ev1, ev2, ev3):
        mpl_callbacks['motion_notify_event'](ev)
    assert len(stub_gui._root.after_calls) == 1 and (
        stub_gui._root.after_calls[0][1] == stub_gui.CURSOR_COALESCE_MS
    )
    assert not spy.motion_calls
    assert stub_gui._root.flush_after() == 1 and spy.motion_calls == [ev3]
    assert spy.cursor_redraws == 1 and spy.redraws == 0

    spy.next_motion = False
    mpl_callbacks['motion_notify_event'](ev3)
    assert stub_gui._root.flush_after() == 1 and spy.cursor_redraws == 1

    # Pending motion followed by leave cancels deferred timer instead of resurrecting cursor
    mpl_callbacks['motion_notify_event'](ev1)
    pending_id = stub_gui._motion_after_id
    ev_leave = SimpleNamespace(inaxes=spy._axis)
    mpl_callbacks['axes_leave_event'](ev_leave)
    assert pending_id in stub_gui._root.cancelled_after_ids
    assert stub_gui._root.flush_after() == 0
    assert spy.leave_calls == [ev_leave] and spy.cursor_redraws == 1

    spy.next_leave = True
    mpl_callbacks['axes_leave_event'](ev_leave)
    assert spy.cursor_redraws == 2 and spy.redraws == 0

    # Closing window cancels any queued motion callback
    mpl_callbacks['motion_notify_event'](ev2)
    close_pending_id = stub_gui._motion_after_id
    stub_gui.close()
    assert close_pending_id in stub_gui._root.cancelled_after_ids


def test_plot_gui_graph_switch_cleans_cursor_and_reroutes_hover():
    canvas = make_canvas()
    gui = make_headless_plot_gui(
        graph=None,
        graph_type=None,
        plot_area=PlotAreaWidgets(plot_canvas=canvas),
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
    assert gui._root.flush_after() == 1
    assert first_graph._cursor.visible is True
    assert canvas.draw_idle_calls >= 2

    # Switching to Overlay destroys Line cursor cleanly and routes hover to Overlay
    gui.action_set_graph_type(GraphType.OVERLAY)
    assert first_graph._cursor._dot is None
    assert first_graph._cursor._annot is None
    overlay_graph = gui._graph
    assert isinstance(overlay_graph, GraphOverlay)
    gui._on_plot_motion(_motion(canvas.axis, 550.0))
    assert gui._root.flush_after() == 1
    assert overlay_graph._cursor.visible is True
    assert overlay_graph._cursor._vline.get_visible() is True

    # Unflushed motion before graph switch is cancelled and never fires on new graph
    gui._on_plot_motion(_motion(canvas.axis, 600.0))
    cancelled_id = gui._motion_after_id
    gui.action_set_graph_type(GraphType.CIE1931)
    assert cancelled_id in gui._root.cancelled_after_ids
    assert overlay_graph._cursor._dot is None
    assert overlay_graph._cursor._vline is None
    locus_graph = gui._graph
    assert isinstance(locus_graph, GraphCIE1931)
    assert gui._root.flush_after() == 0
    assert locus_graph._cursor.visible is False
    gui._on_plot_motion(_motion(canvas.axis, 0.3, 0.3))
    assert gui._root.flush_after() == 1
    assert locus_graph._cursor.visible is True
    assert locus_graph._cursor._dot is None
    assert locus_graph._cursor._vline.get_visible() is True
    assert locus_graph._cursor._hline.get_visible() is True
    assert locus_graph._cursor._annot.get_text() == 'x: 0.3000\ny: 0.3000'
    gui._on_plot_leave(SimpleNamespace(inaxes=canvas.axis))
    assert locus_graph._cursor.visible is False
    assert locus_graph._cursor._vline.get_visible() is False
    assert locus_graph._cursor._hline.get_visible() is False


@pytest.mark.parametrize(
    ('locus_cls', 'x_name', 'y_name'),
    [(GraphCIE1931, 'x', 'y'), (GraphCIE1960UCS, 'u', 'v'), (GraphCIE1976UCS, "u'", "v'")],
)
def test_locus_graph_crosshair_cursor_no_dot_and_quadrant_flip(locus_cls, x_name, y_name):
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    graph = locus_cls(canvas)
    ax = canvas.axis
    cur = graph._cursor
    assert (cur._dot, cur._vline, cur._hline, cur._annot) == (None, None, None, None)

    x_mid, y_mid = 0.5 * sum(graph.xlim), 0.5 * sum(graph.ylim)
    pt = (x_mid - 0.1, y_mid - 0.1)

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        assert graph.on_motion(_motion(ax, *pt)) is True
        assert cur._dot is None
        assert cur._vline.get_visible() and cur._hline.get_visible()
        assert cur._vline.get_label() == '_nolegend_'
        assert cur._hline.get_label() == '_nolegend_'
        assert list(cur._vline.get_xdata()) == pytest.approx([pt[0], pt[0]])
        assert list(cur._hline.get_ydata()) == pytest.approx([pt[1], pt[1]])
        assert cur._annot.get_text() == f'{x_name}: {pt[0]:.4f}\n{y_name}: {pt[1]:.4f}'
        renderer = agg.get_renderer()
        ax_bb = ax.get_window_extent(renderer)
        patch_bb = cur._annot.get_bbox_patch().get_window_extent(renderer)
        px, py = ax.transData.transform(pt)
        assert patch_bb.x0 > px and patch_bb.y0 > py
        assert patch_bb.x0 >= ax_bb.x0 and patch_bb.x1 <= ax_bb.x1
        assert patch_bb.y0 >= ax_bb.y0 and patch_bb.y1 <= ax_bb.y1
        assert ax.get_xlim() == pytest.approx(graph.xlim)
        assert ax.get_ylim() == pytest.approx(graph.ylim)
        assert graph.on_motion(_motion(ax, *pt)) is False
        agg.draw()

        graph.update(make_spectrum({wl: 100.0 for wl in range(380, 781, 10)}, name='flat'))
        pt = (graph.xlim[1] - 0.1, graph.ylim[1] - 0.1)
        assert graph.on_motion(_motion(ax, *pt)) is True
        assert cur._annot.get_text() == f'{x_name}: {pt[0]:.4f}\n{y_name}: {pt[1]:.4f}'
        patch_bb = cur._annot.get_bbox_patch().get_window_extent(renderer)
        px, py = ax.transData.transform(pt)
        assert patch_bb.x1 < px and patch_bb.y1 < py
        assert patch_bb.x0 >= ax_bb.x0 and patch_bb.x1 <= ax_bb.x1
        assert patch_bb.y0 >= ax_bb.y0 and patch_bb.y1 <= ax_bb.y1
        agg.draw()


def test_locus_graph_crosshair_hide_leave_and_destroy():
    canvas = make_canvas()
    graph = GraphCIE1931(canvas)
    ax = canvas.axis
    cur = graph._cursor
    base_lines, base_texts = len(ax.lines), len(ax.texts)
    graph.update(make_spectrum({wl: 100.0 for wl in range(380, 781, 10)}, name='flat'))

    for bad_ev in (
        _motion(None, 0.3, 0.3),
        _motion(ax, None, 0.3),
        _motion(ax, 0.3, None),
        _motion(ax, float('nan'), 0.3),
    ):
        assert graph.on_motion(_motion(ax, 0.3, 0.3)) is True
        assert graph.on_motion(bad_ev) is True
        assert cur.visible is False
        assert cur._hline.get_visible() is False
        assert graph.on_motion(bad_ev) is False

    assert graph.on_motion(_motion(ax, 0.3, 0.3)) is True
    assert len(ax.lines) == base_lines + 3
    assert len(ax.texts) == base_texts + 1
    assert graph.on_leave() is True
    assert cur.visible is False
    assert graph.on_leave() is False

    graph.destroy()
    assert (cur._dot, cur._vline, cur._hline, cur._annot) == (None, None, None, None)
    assert not ax.lines
    assert not ax.texts


@pytest.mark.parametrize(
    ('graph_cls', 'x_pos', 'y_pos'),
    [(GraphLine, 550.0, 100.0), (GraphOverlay, 550.0, 100.0), (GraphCIE1931, 0.3, 0.3)],
)
def test_cursor_blitting_agg_pixel_exact_invalidation_and_disconnect(
    monkeypatch, graph_cls, x_pos, y_pos
):
    fig = Figure(figsize=(5, 4), dpi=100)
    fig.add_subplot(111)
    canvas = FigureCanvasAgg(fig)
    spec = make_spectrum({wl: 100.0 for wl in range(380, 781, 10)}, name='flat')
    graph = graph_cls(canvas, spectrum=spec)
    cur = graph._cursor
    assert cur._blit_enabled is True

    counts = {'idle': 0, 'blit': 0}
    orig_idle, orig_blit = canvas.draw_idle, canvas.blit

    def _spy_idle(*args, **kwargs):
        counts['idle'] += 1
        return orig_idle(*args, **kwargs)

    def _spy_blit(*args, **kwargs):
        counts['blit'] += 1
        return orig_blit(*args, **kwargs)

    monkeypatch.setattr(canvas, 'draw_idle', _spy_idle)
    monkeypatch.setattr(canvas, 'blit', _spy_blit)

    graph.redraw_cursor()
    assert counts == {'idle': 1, 'blit': 0}
    canvas.draw()
    clean_rgba = np.asarray(canvas.renderer.buffer_rgba()).copy()

    assert graph.on_motion(_motion(canvas.figure.axes[0], x_pos, y_pos)) is True
    graph.redraw_cursor()
    assert counts == {'idle': 1, 'blit': 1}
    active = [a for a in (cur._dot, cur._vline, cur._hline, cur._annot) if a is not None]
    assert active and all(a.get_animated() for a in active)
    assert not np.array_equal(clean_rgba, np.asarray(canvas.renderer.buffer_rgba()))

    assert graph.on_leave() is True
    graph.redraw_cursor()
    assert counts == {'idle': 1, 'blit': 2}
    assert np.array_equal(clean_rgba, np.asarray(canvas.renderer.buffer_rgba()))

    assert graph.on_motion(_motion(canvas.figure.axes[0], x_pos, y_pos)) is True
    graph.update(make_spectrum({wl: 200.0 for wl in range(380, 781, 10)}, name='up'))
    assert cur._bg is None
    canvas.draw()
    assert cur._bg is not None
    assert not np.array_equal(clean_rgba, np.asarray(canvas.renderer.buffer_rgba()))

    x0, x1 = canvas.figure.axes[0].get_xlim()
    canvas.figure.axes[0].set_xlim(x0 + 0.01, x1)
    assert cur._bg is None
    graph.redraw_cursor()
    assert counts['idle'] == 2

    graph.destroy()
    assert not cur._canvas_cids and not cur._axis_cids and cur._bg is None


def test_cursor_blitting_tkagg_pending_idle_and_high_dpi_savefig():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    try:
        fig = Figure(figsize=(5, 4), dpi=100)
        ax = fig.add_subplot(111)
        canvas = FigureCanvasTkAgg(fig, root)
        canvas.get_tk_widget().pack()
        root.update_idletasks()

        spec = make_spectrum({wl: 100.0 for wl in range(380, 781, 10)}, name='flat')
        graph = GraphCIE1931(canvas, spectrum=spec)
        canvas.draw()
        assert graph.on_motion(_motion(ax, 0.3, 0.3)) is True
        assert graph._cursor.blit() is True
        screen_size = graph._cursor._bg_size

        canvas._idle_draw_id = 'pending'
        assert graph._cursor.blit() is False
        canvas._idle_draw_id = None

        fig.savefig(io.BytesIO(), format='png', dpi=200)
        assert graph._cursor._bg_size == screen_size

        idle_calls = []
        orig_idle = canvas.draw_idle
        canvas.draw_idle = lambda *a, **kw: idle_calls.append(a)
        graph.redraw_cursor()
        assert len(idle_calls) == 1
        canvas.draw_idle = orig_idle

        canvas.draw()
        assert graph._cursor.blit() is True
        graph.destroy()
    finally:
        root.destroy()


def test_cursor_blitting_succeeds_at_2x_hidpi_dpr():
    fig = Figure(figsize=(5, 4), dpi=100)
    ax = fig.add_subplot(111)
    canvas = FigureCanvasAgg(fig)
    assert canvas._set_device_pixel_ratio(2.0) is True
    assert canvas.get_width_height(physical=True) == (1000, 800)
    assert canvas.get_width_height(physical=False) == (500, 400)

    spec = make_spectrum({wl: 100.0 for wl in range(380, 781, 10)}, name='flat')
    graph = GraphLine(canvas, spectrum=spec)
    canvas.draw()
    assert graph._cursor._bg_size == (1000, 800)
    assert graph.on_motion(_motion(ax, 550.0, 100.0)) is True
    assert graph._cursor.blit() is True
    graph.destroy()


def test_cursor_blitting_tolerates_1px_tkphoto_truncation_and_ignores_savefig():
    from pathlib import Path  # pylint: disable=import-outside-toplevel
    from tobes_ui.graph_ces import GraphCES  # pylint: disable=import-outside-toplevel
    from tobes_ui.loader import Loader  # pylint: disable=import-outside-toplevel

    class _StubPhoto:
        def __init__(self, width: int, height: int):
            self._w = width
            self._h = height

        def width(self) -> int:
            return self._w

        def height(self) -> int:
            return self._h

    fig = Figure(figsize=(5, 4), dpi=100)
    ax = fig.add_subplot(111)
    canvas = FigureCanvasAgg(fig)
    canvas._tkphoto = _StubPhoto(500, 401)
    spec, _ = Loader.load(str(Path(__file__).resolve().parent.parent / 'examples' / 'halogen.json'))

    graph = GraphCES(canvas, spectrum=spec)
    assert graph._last_metrics is not None
    for mode, pt in (('swatches', (5.5, 4.5)), ('bars', (50.0, 50.0))):
        graph.apply_options('ces', {'mode': mode})
        canvas.draw()
        clean = np.asarray(canvas.renderer.buffer_rgba()).copy()
        assert graph._cursor._bg is not None
        assert graph._cursor._bg_size == (500, 400)

        assert graph.on_motion(_motion(ax, *pt)) is True
        graph.redraw_cursor()
        assert not np.array_equal(clean, np.asarray(canvas.renderer.buffer_rgba()))

        assert graph.on_leave() is True
        graph.redraw_cursor()
        assert np.array_equal(clean, np.asarray(canvas.renderer.buffer_rgba()))

    # Larger (>1px) offscreen savefig mismatch must still be ignored
    canvas._tkphoto = _StubPhoto(500, 400)
    fig.savefig(io.BytesIO(), format='png', dpi=200)
    assert graph._cursor._bg_size == (500, 400)
    graph.destroy()


@pytest.mark.parametrize(
    ('locus_cls', 'x_name', 'y_name'),
    [(GraphCIE1931, 'x', 'y'), (GraphCIE1960UCS, 'u', 'v'), (GraphCIE1976UCS, "u'", "v'")],
)
def test_locus_graph_cursor_identifies_hovered_points_shadows_and_illuminants(
    locus_cls, x_name, y_name
):
    from tobes_ui.gamut import D65_XY, DEFAULT_GAMUT_OPTIONS  # pylint: disable=import-outside-toplevel
    from tobes_ui.illuminants import (  # pylint: disable=import-outside-toplevel
        DEFAULT_ILLUMINANT_OPTIONS,
        reference_illuminant_point,
    )

    canvas = make_canvas()
    FigureCanvasAgg(canvas.figure).draw()
    graph = locus_cls(canvas)
    ax = canvas.axis
    cur = graph._cursor

    flat = CapturedSpectrum(
        spectrum=make_spectrum({wl: 100.0 for wl in range(380, 781, 10)}, name='flat'),
        visible=True,
    )
    cool = CapturedSpectrum(
        spectrum=make_spectrum(
            {wl: (200.0 if wl < 550 else 50.0) for wl in range(380, 781, 10)}, name='cool'
        ),
        visible=True,
    )
    warm = CapturedSpectrum(
        spectrum=make_spectrum(
            {wl: (50.0 if wl < 550 else 200.0) for wl in range(380, 781, 10)}, name='warm'
        ),
        visible=True,
    )

    graph.update(flat.spectrum, [cool, warm], current_item=flat, reference=warm)
    flat_pt = graph._compute_locus_point(flat.spectrum)
    cool_pt = graph._compute_locus_point(cool.spectrum)
    warm_pt = graph._compute_locus_point(warm.spectrum)
    assert flat_pt is not None and cool_pt is not None and warm_pt is not None

    # Empty space shows coordinates only
    assert graph.on_motion(_motion(ax, 0.05, 0.05)) is True
    assert cur._annot.get_text() == f'{x_name}: 0.0500\n{y_name}: 0.0500'

    # Hovering over active spectrum point includes its name
    assert graph.on_motion(_motion(ax, *flat_pt)) is True
    assert cur._annot.get_text().endswith('\nflat')

    # Shadows off: shadow position shows coordinates only
    assert graph.on_motion(_motion(ax, *cool_pt)) is True
    assert cur._annot.get_text() == f'{x_name}: {cool_pt[0]:.4f}\n{y_name}: {cool_pt[1]:.4f}'

    # Shadows on: hovering cool/warm shadows shows their names (and [Ref])
    graph.apply_options('display', {'show_shadows': True})
    assert graph.on_motion(_motion(ax, *cool_pt)) is True
    assert 'cool' in cur._annot.get_text()
    assert graph.on_motion(_motion(ax, *warm_pt)) is True
    assert 'warm [Ref]' in cur._annot.get_text()

    # Active spectrum marked as Reference includes [Ref]
    graph.update(flat.spectrum, [cool, warm], current_item=flat, reference=flat)
    assert graph.on_motion(_motion(ax, *flat_pt)) is True
    assert 'flat [Ref]' in cur._annot.get_text()

    # Reference illuminants and coinciding equal-energy flat spectrum both appear
    illum_opts = dict(DEFAULT_ILLUMINANT_OPTIONS) | {'d65': True, 'e': True}
    graph.apply_options('illuminants', illum_opts)
    d65_pt = reference_illuminant_point('d65', locus_cls.XY_TO_TGT)
    assert graph.on_motion(_motion(ax, *d65_pt)) is True
    assert 'Illuminant D65' in cur._annot.get_text()
    assert graph.on_motion(_motion(ax, *flat_pt)) is True
    hover_text = cur._annot.get_text()
    assert 'flat [Ref]' in hover_text
    assert 'Illuminant E' in hover_text

    # White-mix target marker shows Mix target label
    graph.update(flat.spectrum, [cool, warm], current_item=flat, reference=None)
    graph.apply_options('gamut', dict(DEFAULT_GAMUT_OPTIONS) | {'white_mix': True})
    mix_d65_pt = locus_cls.XY_TO_TGT(D65_XY)
    assert graph.on_motion(_motion(ax, float(mix_d65_pt[0]), float(mix_d65_pt[1]))) is True
    assert 'Mix target: D65' in cur._annot.get_text()
    graph.destroy()


def test_graph_overlay_cursor_absorbance_and_difference_readouts():
    canvas = make_canvas()
    ax = canvas.axis
    ref = CapturedSpectrum(
        spectrum=make_spectrum({400: 100.0, 500: 100.0, 600: 100.0}, name='ref'),
        visible=True,
    )
    cur = CapturedSpectrum(
        spectrum=make_spectrum({400: 100.0, 500: 10.0, 600: 200.0}, name='sample'),
        visible=True,
    )
    graph = GraphOverlay(canvas, cur.spectrum, [ref], current_item=cur, reference=ref)
    try:
        # Absorbance shows transmittance %T instead of dividing by OD(ref)=0
        graph.apply_options('reference_scale', {'mode': 'absorbance', 'wavelength': 550})
        assert graph.on_motion(_motion(ax, 500.0)) is True
        od_text = graph._cursor.tooltip_text()
        assert '10.0%T' in od_text
        assert '(   ref   )' in od_text

        # Extreme values guard overflow/underflow cleanly
        assert graph._format_diff_suffix(-20.0, 0.0, is_base=False, ref_mode='absorbance') == (
            '(>999.9%T)'
        )
        assert graph._format_diff_suffix(20.0, 0.0, is_base=False, ref_mode='absorbance') == (
            '(<  0.1%T)'
        )

        # Difference computes % diff from pre-transformed intensities (10 vs 100 -> -90.0%)
        graph.apply_options('reference_scale', {'mode': 'difference', 'wavelength': 550})
        diff_text = graph._cursor.tooltip_text()
        assert '-90.0000' in diff_text
        assert '(   -90.0%)' in diff_text
        assert '(   ref   )' in diff_text
    finally:
        graph.destroy()


def test_graph_overlay_cursor_inactive_absorbance_skips_transmittance_suffix():
    canvas = make_canvas()
    ax = canvas.axis
    dark = CapturedSpectrum(
        spectrum=make_spectrum({400: 50.0, 500: 50.0, 600: 50.0}, name='dark'),
        visible=False,
    )
    ref_eq_dark = CapturedSpectrum(
        spectrum=make_spectrum({400: 50.0, 500: 50.0, 600: 50.0}, name='ref'),
        visible=True,
    )
    cur = CapturedSpectrum(
        spectrum=make_spectrum({400: 650.0, 500: 650.0, 600: 650.0}, name='sample'),
        visible=True,
    )
    graph = GraphOverlay(
        canvas,
        cur.spectrum,
        [ref_eq_dark],
        options={
            'display': {'subtract_dark': True},
            'reference_scale': {'mode': 'absorbance', 'wavelength': 550},
        },
        current_item=cur,
        reference=ref_eq_dark,
        dark=dark,
    )
    try:
        assert graph._scaling_active is False
        assert graph.on_motion(_motion(ax, 500.0)) is True
        text = graph._cursor.tooltip_text()
        assert '600.0000' in text
        assert '%T' not in text
        assert '(   n/a   )' in text
        assert '(   ref   )' in text
    finally:
        graph.destroy()


def _assert_rich_vbox_children(rich, fig, renderer, graph, readout):
    children = rich._vbox.get_children()
    expected = 1 + len(readout.rows) + (1 if readout.footer is not None else 0)
    assert len(children) == expected
    assert all(child.figure is fig for child in children)
    hdr_h = rich._header_ta.get_window_extent(renderer).height
    box_bb = graph._cursor.tooltip_bbox(renderer)
    assert box_bb is not None and box_bb.height > 2.0 * hdr_h


def test_graph_overlay_rich_tooltip_swatches_palette_blit_resize_and_destroy():
    import matplotlib.colors as mcolors  # pylint: disable=import-outside-toplevel
    from tobes_ui.app_settings import AppSettings  # pylint: disable=import-outside-toplevel

    fig = Figure(figsize=(5.5, 3.8), dpi=100)
    ax = fig.add_subplot(111)
    fig.set_layout_engine('compressed')
    canvas = FigureCanvasAgg(fig)
    cur = CapturedSpectrum(
        spectrum=make_spectrum({400: 50.0, 550: 100.0, 700: 200.0}, name='cur'), visible=True
    )
    ref = CapturedSpectrum(
        spectrum=make_spectrum({400: 80.0, 550: 150.0, 700: 90.0}, name='ref'), visible=True
    )
    graph = GraphOverlay(canvas, cur.spectrum, [ref], current_item=cur, reference=ref)
    try:
        canvas.draw()
        clean_rgba = np.asarray(canvas.renderer.buffer_rgba()).copy()
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            assert graph.on_motion(_motion(ax, 550.0, 20.0)) is True
            rich = graph._cursor._rich_box
            assert rich is not None and rich.artist.get_visible() and rich.artist.get_animated()

            cur_hex = mcolors.to_hex(graph._line_pool.get(cur.uid).artist.get_color())
            ref_hex = mcolors.to_hex(graph._line_pool.get(ref.uid).artist.get_color())
            readout = graph._cursor._last_readout
            assert readout is not None and [r.color for r in readout.rows] == [cur_hex, ref_hex]
            assert mcolors.to_hex(rich._row_pool[0][3].get_facecolor()) == cur_hex
            assert mcolors.to_hex(rich._row_pool[1][3].get_facecolor()) == ref_hex
            for idx in (0, 1):
                circ = rich._row_pool[idx][3]
                assert circ.get_linewidth() == 0.0
                assert circ.get_edgecolor()[3] == 0.0
            _assert_rich_vbox_children(rich, fig, canvas.get_renderer(), graph, readout)

            assert graph._cursor.blit() is True
            assert not np.array_equal(clean_rgba, np.asarray(canvas.renderer.buffer_rgba()))
            assert graph.on_leave() is True and graph._cursor.blit() is True
            assert np.array_equal(clean_rgba, np.asarray(canvas.renderer.buffer_rgba()))

            graph.apply_app_settings(
                AppSettings(overlay_palette='dark2', ref_line_color='#00aa55')
            )
            canvas.draw()
            assert graph.on_motion(_motion(ax, 700.0, 20.0)) is True
            new_cur_hex = mcolors.to_hex(graph._line_pool.get(cur.uid).artist.get_color())
            assert [r.color for r in graph._cursor._last_readout.rows] == [new_cur_hex, '#00aa55']

            fig.set_size_inches(3.4, 2.3)
            canvas.draw()
            renderer = canvas.get_renderer()
            ax_bb = ax.get_window_extent(renderer)
            patch_bb = graph._cursor.tooltip_bbox(renderer)
            assert patch_bb is not None
            assert patch_bb.x0 >= ax_bb.x0 - 0.5 and patch_bb.x1 <= ax_bb.x1 + 0.5
            assert patch_bb.y0 >= ax_bb.y0 - 0.5 and patch_bb.y1 <= ax_bb.y1 + 0.5
    finally:
        rich_artist = graph._cursor._rich_box.artist if graph._cursor._rich_box else None
        graph.destroy()
        assert graph._cursor._rich_box is None
        if rich_artist is not None:
            assert rich_artist not in ax.artists


def test_graph_overlay_nearest_curve_highlight():
    import matplotlib.colors as mcolors  # pylint: disable=import-outside-toplevel

    fig = Figure(figsize=(6.0, 4.0), dpi=100)
    ax = fig.add_subplot(111)
    canvas = FigureCanvasAgg(fig)
    cur = CapturedSpectrum(
        spectrum=make_spectrum({400: 100.0, 550: 100.0, 700: 100.0}, name='cur'),
        visible=True,
    )
    high = CapturedSpectrum(
        spectrum=make_spectrum({400: 500.0, 550: 500.0, 700: 500.0}, name='high'),
        visible=True,
    )
    spike = CapturedSpectrum(
        spectrum=make_spectrum({400: 0.0, 599: 0.0, 600: 800.0, 601: 0.0, 700: 0.0}, name='spike'),
        visible=True,
    )
    graph = GraphOverlay(canvas, cur.spectrum, [high, spike], current_item=cur)
    try:
        canvas.draw()
        cur_hex = mcolors.to_hex(graph._line_pool.get(cur.uid).artist.get_color())
        high_hex = mcolors.to_hex(graph._line_pool.get(high.uid).artist.get_color())
        spike_hex = mcolors.to_hex(graph._line_pool.get(spike.uid).artist.get_color())

        # Vertical hover switch at same wavelength moves highlight (▸ + bold) and colored dot
        assert graph.on_motion(_motion(ax, 550.0, ydata=500.0)) is True
        rows = graph._cursor._last_readout.rows
        rich_check = graph._cursor._rich_box
        assert [r.highlighted for r in rows] == [False, True, False]
        assert rich_check._row_pool[1][2].get_visible() is True
        assert rich_check._row_pool[1][3].get_linewidth() == 0.0
        assert rich_check._row_pool[1][3].get_edgecolor()[3] == 0.0
        assert rich_check._row_pool[1][4]._text.get_fontweight() == 'bold'
        assert rich_check._row_pool[0][2].get_visible() is False
        assert list(graph._cursor._dot.get_ydata()) == pytest.approx([500.0])
        assert mcolors.to_hex(graph._cursor._dot.get_markerfacecolor()) == high_hex

        # Empty space far from curves clears highlight and returns dot to current
        assert graph.on_motion(_motion(ax, 550.0, ydata=300.0)) is True
        assert all(not r.highlighted for r in graph._cursor._last_readout.rows)
        assert list(graph._cursor._dot.get_ydata()) == pytest.approx([100.0])
        assert mcolors.to_hex(graph._cursor._dot.get_markerfacecolor()) == cur_hex

        # Steep narrow peak edge: 2D segment hit works even far vertically from vertex
        px_edge, py_edge = ax.transData.transform((600.0, 400.0))
        x_near, y_near = ax.transData.inverted().transform((px_edge + 3.0, py_edge))
        assert graph.on_motion(_motion(ax, x_near, ydata=y_near)) is True
        assert [r.highlighted for r in graph._cursor._last_readout.rows] == [False, False, True]
        assert mcolors.to_hex(graph._cursor._dot.get_markerfacecolor()) == spike_hex

        # Works in symlog Y scale without warnings
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            graph.apply_options('y_axis', {'mode': 'auto', 'scale': 'log'})
            canvas.draw()
            assert graph.on_motion(_motion(ax, 550.0, ydata=500.0)) is True
            assert [r.highlighted for r in graph._cursor._last_readout.rows] == [False, True, False]
    finally:
        graph.destroy()


def test_graph_overlay_nearest_curve_truncation_promotion():
    fig = Figure(figsize=(6.0, 4.0), dpi=100)
    ax = fig.add_subplot(111)
    canvas = FigureCanvasAgg(fig)
    cur = CapturedSpectrum(
        spectrum=make_spectrum({400: 0.0, 550: 0.0, 700: 0.0}, name='cur'),
        visible=True,
    )
    extras = [
        CapturedSpectrum(
            spectrum=make_spectrum({400: 10.0 * i, 550: 10.0 * i, 700: 10.0 * i}, name=f'x{i}'),
            visible=True,
        )
        for i in range(1, 14)
    ]
    target = extras[-1]
    graph = GraphOverlay(canvas, cur.spectrum, extras, current_item=cur)
    try:
        canvas.draw()
        assert graph.on_motion(_motion(ax, 550.0, ydata=130.0)) is True
        readout = graph._cursor._last_readout
        promoted_rows = readout.rows
        assert len(promoted_rows) == GraphOverlay.MAX_LEGEND_ITEMS
        assert promoted_rows[-1].highlighted is True
        assert target.spectrum.name in promoted_rows[-1].text
        assert readout.footer == '+ 4 more'
        rich = graph._cursor._rich_box
        children = rich._vbox.get_children()
        assert len(children) == 1 + len(promoted_rows) + 1
        assert children[-1] is rich._footer_ta
        assert all(child.figure is fig for child in children)
    finally:
        graph.destroy()


def test_graph_overlay_empty_state_motion_is_safe():
    canvas = make_canvas()
    graph = GraphOverlay(canvas)
    try:
        assert graph.item_colors() == {}
        assert graph.on_motion(_motion(canvas.axis, 550.0, ydata=10.0)) is False
        assert graph._cursor.visible is False
    finally:
        graph.destroy()


def test_graph_overlay_pick_item_uid():
    fig = Figure(figsize=(6.0, 4.0), dpi=100)
    ax = fig.add_subplot(111)
    canvas = FigureCanvasAgg(fig)
    cur = CapturedSpectrum(
        spectrum=make_spectrum({400: 100.0, 550: 100.0, 700: 100.0}, name='cur'),
        visible=True,
    )
    ref = CapturedSpectrum(
        spectrum=make_spectrum({400: 500.0, 550: 500.0, 700: 500.0}, name='ref'),
        visible=True,
    )
    spike = CapturedSpectrum(
        spectrum=make_spectrum({400: 0.0, 599: 0.0, 600: 800.0, 601: 0.0, 700: 0.0}, name='spike'),
        visible=True,
    )
    line_graph = GraphLine(canvas, spectrum=cur.spectrum)
    try:
        assert line_graph.pick_item_uid(_motion(ax, 550.0, ydata=100.0)) is None
    finally:
        line_graph.destroy()

    raw_graph = GraphOverlay(canvas, cur.spectrum)
    try:
        canvas.draw()
        assert raw_graph.pick_item_uid(_motion(ax, 550.0, ydata=100.0)) is None
    finally:
        raw_graph.destroy()

    empty_graph = GraphOverlay(canvas)
    try:
        assert empty_graph.pick_item_uid(_motion(ax, 550.0, ydata=100.0)) is None
    finally:
        empty_graph.destroy()

    graph = GraphOverlay(canvas, cur.spectrum, [ref, spike], current_item=cur, reference=ref)
    try:
        canvas.draw()
        assert graph.pick_item_uid(_motion(ax, 550.0, ydata=500.0)) == ref.uid
        assert graph.pick_item_uid(_motion(ax, 550.0, ydata=100.0)) == cur.uid

        # Steep narrow peak edge matches hover hit testing
        px_edge, py_edge = ax.transData.transform((600.0, 400.0))
        x_near, y_near = ax.transData.inverted().transform((px_edge + 3.0, py_edge))
        assert graph.pick_item_uid(_motion(ax, x_near, ydata=y_near)) == spike.uid

        # Invalid/empty targets return None
        assert graph.pick_item_uid(None) is None
        assert graph.pick_item_uid(_motion(None, 550.0, ydata=500.0)) is None
        assert graph.pick_item_uid(_motion(ax, None, ydata=500.0)) is None
        assert graph.pick_item_uid(_motion(ax, 550.0, ydata=None)) is None
        assert graph.pick_item_uid(_motion(ax, float('nan'), ydata=500.0)) is None
        assert graph.pick_item_uid(_motion(ax, 550.0, ydata=float('inf'))) is None
        assert graph.pick_item_uid(_motion(ax, 550.0, ydata=300.0)) is None

        # Symlog Y scale and transform mode (peak)
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            graph.apply_options('y_axis', {'mode': 'auto', 'scale': 'log'})
            canvas.draw()
            assert graph.pick_item_uid(_motion(ax, 550.0, ydata=500.0)) == ref.uid
            graph.apply_options('reference_scale', {'mode': 'peak'})
            canvas.draw()
            assert graph.pick_item_uid(_motion(ax, 550.0, ydata=1.0)) in (cur.uid, ref.uid)
            assert graph.pick_item_uid(_motion(ax, 550.0, ydata=0.05)) is None
    finally:
        graph.destroy()
