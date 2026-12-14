"""Headless unit tests for XYGraph negative baselines and GraphOverlay."""

from matplotlib.backends.backend_agg import FigureCanvasAgg
import pytest

from tobes_ui.captured_spectrum import CapturedSpectrum
from tobes_ui.graphs import GraphLine, GraphSpectrum, XYGraph

from tests.test_graph_options import make_canvas, make_spectrum

# pylint: disable=missing-function-docstring,protected-access


def test_xy_graph_ylim_preserves_zero_floor_for_non_negative_spectra():
    canvas = make_canvas()
    spec = make_spectrum({400: 25.0, 550: 400.0, 700: 80.0})
    graph = GraphLine(canvas, spectrum=spec)
    assert graph.ylim == pytest.approx((0.0, 400.0 * XYGraph.Y_MARGIN))
    assert canvas.axis.get_ylim() == pytest.approx((0.0, 400.0 * XYGraph.Y_MARGIN))

    # All-zero spectrum falls back to safe non-singular (0.0, 1.0)
    graph.update(make_spectrum({400: 0.0, 550: 0.0, 700: 0.0}))
    assert graph.ylim == (0.0, 1.0)
    assert canvas.axis.get_ylim() == pytest.approx((0.0, 1.0))


def test_xy_graph_ylim_respects_negative_baselines_and_all_negative_spectra():
    canvas = make_canvas()

    # Negative dark-corrected baseline with positive peak
    dark_corr = make_spectrum({400: -40.0, 550: 300.0, 700: -10.0})
    graph = GraphLine(canvas, spectrum=dark_corr)
    expected_mixed = (-40.0 * XYGraph.Y_MARGIN, 300.0 * XYGraph.Y_MARGIN)
    assert graph.ylim == pytest.approx(expected_mixed)
    assert canvas.axis.get_ylim() == pytest.approx(expected_mixed)

    # All-negative spectrum anchors 0.0 at top with margin below y_min
    all_neg = make_spectrum({400: -100.0, 550: -20.0, 700: -50.0})
    graph.update(all_neg)
    expected_neg = (-100.0 * XYGraph.Y_MARGIN, 0.0)
    assert graph.ylim == pytest.approx(expected_neg)
    assert canvas.axis.get_ylim() == pytest.approx(expected_neg)

    # Constant negative spectrum (lo == hi < 0) stays non-singular
    const_neg = make_spectrum({400: -25.0, 550: -25.0, 700: -25.0})
    graph.update(const_neg)
    assert graph.ylim == pytest.approx((-25.0 * XYGraph.Y_MARGIN, 0.0))
    assert graph.ylim[0] < graph.ylim[1]

    # Negative touching zero (lo < 0, hi == 0)
    neg_to_zero = make_spectrum({400: -30.0, 550: 0.0, 700: -5.0})
    graph.update(neg_to_zero)
    assert graph.ylim == pytest.approx((-30.0 * XYGraph.Y_MARGIN, 0.0))


def test_xy_graph_global_mode_tracks_negative_y_min_across_items():
    canvas = make_canvas()
    pos = make_spectrum({400: 10.0, 550: 200.0, 700: 50.0}, name='pos')
    neg_extra = CapturedSpectrum(
        spectrum=make_spectrum({400: -80.0, 550: 100.0, 700: -20.0}, name='neg'),
        visible=True,
    )
    graph = GraphLine(
        canvas,
        spectrum=pos,
        additional_items=[neg_extra],
        options={'y_axis': {'mode': 'global'}},
    )
    assert graph.ylim == pytest.approx((-80.0 * XYGraph.Y_MARGIN, 200.0 * XYGraph.Y_MARGIN))


def test_graph_spectrum_renders_negative_baselines_and_syncs_rainbow_extent():
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    spec = make_spectrum(
        {400: -50.0, 550: 250.0, 700: -20.0},
        wl_range=range(380, 780),
    )
    graph = GraphSpectrum(canvas, spectrum=spec)
    expected_y = (-50.0 * XYGraph.Y_MARGIN, 250.0 * XYGraph.Y_MARGIN)
    assert graph.ylim == pytest.approx(expected_y)
    extent = graph._im.get_extent()
    assert (extent[2], extent[3]) == pytest.approx(expected_y)
    assert graph._im.get_visible() is True
    # Clip path starts/ends at y=0 baseline and traces negative/positive values
    verts = graph._patch.get_path().vertices
    assert verts[0, 1] == 0.0
    assert verts[-1, 1] == 0.0
    assert verts[1:-2, 1].min() == pytest.approx(-50.0)
    assert verts[1:-2, 1].max() == pytest.approx(250.0)
    agg.draw()

    # All-negative spectrum also renders cleanly without errors
    graph.update(make_spectrum({400: -80.0, 550: -10.0, 700: -40.0}, wl_range=range(380, 780)))
    assert graph.ylim == pytest.approx((-80.0 * XYGraph.Y_MARGIN, 0.0))
    extent = graph._im.get_extent()
    assert (extent[2], extent[3]) == pytest.approx((-80.0 * XYGraph.Y_MARGIN, 0.0))
    agg.draw()
