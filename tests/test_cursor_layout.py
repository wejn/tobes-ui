"""Unit tests for bounded, obstacle-aware cursor overlay layout."""

import warnings

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
import pytest

from tobes_ui.captured_spectrum import CapturedSpectrum
from tobes_ui.cursor_layout import (
    compute_annotation_box,
    place_annotation_in_axes,
)
from tobes_ui.graphs import (
    GraphCIE1931,
    GraphLine,
    GraphOverlay,
    GraphSpectrum,
)

from tests.test_graph_cursor import _motion
from tests.test_graph_options import make_spectrum

# pylint: disable=missing-function-docstring,protected-access,too-many-locals


def test_compute_annotation_box_clamping_keepout_guides_obstacles_and_hysteresis():
    ax_rect = (50.0, 40.0, 550.0, 340.0)
    box_w, box_h = 180.0, 80.0

    # 1. Near all four walls: box always remains strictly inside ax_rect margins
    for anchor in (
        (55.0, 45.0),
        (545.0, 45.0),
        (545.0, 335.0),
        (55.0, 335.0),
        (540.0, 200.0),
    ):
        x0, y0, _side = compute_annotation_box(ax_rect, anchor, (box_w, box_h))
        assert ax_rect[0] + 6.0 <= x0 and x0 + box_w <= ax_rect[2] - 6.0
        assert ax_rect[1] + 6.0 <= y0 and y0 + box_h <= ax_rect[3] - 6.0

    # 2. Extreme tiny axes smaller than tooltip box clamps flush without negative overflow
    tiny_rect = (20.0, 30.0, 120.0, 80.0)
    x0, y0, _ = compute_annotation_box(tiny_rect, (70.0, 55.0), (200.0, 110.0))
    assert x0 == pytest.approx(20.0) and y0 == pytest.approx(30.0)

    # 3. Tall Overlay table near mid-height on short plot picks Right/Left-Middle beside line
    short_rect = (50.0, 40.0, 650.0, 260.0)  # height 220; 190px table cannot fit above or below
    x0, y0, side = compute_annotation_box(
        short_rect, (350.0, 150.0), (220.0, 190.0), avoid_vline=True
    )
    assert side in ((1, 0), (-1, 0))
    assert x0 >= 350.0 + 12.0 or x0 + 220.0 <= 350.0 - 12.0
    assert short_rect[1] + 6.0 <= y0 and y0 + 190.0 <= short_rect[3] - 6.0

    # 4. Crosshair avoid_hline dodges both vertical and horizontal lines
    x0, y0, side = compute_annotation_box(
        ax_rect, (530.0, 320.0), (140.0, 60.0), avoid_vline=True, avoid_hline=True
    )
    assert side == (-1, -1)
    assert x0 + 140.0 < 530.0 and y0 + 60.0 < 320.0

    # 5. Obstacle legend in upper-right flips tooltip left rather than overlapping legend
    legend = (370.0, 160.0, 544.0, 334.0)
    x0, y0, side = compute_annotation_box(
        ax_rect, (320.0, 250.0), (160.0, 90.0), avoid_vline=True, obstacle_rects=(legend,)
    )
    assert side[0] == -1 and x0 + 160.0 <= 320.0

    # 6. Hysteresis holds Left-Above near right boundary until clear by > hysteresis_px
    edge_x = ax_rect[2] - 6.0 - 12.0 - box_w + 4.0  # 4 px too close to right wall
    _x0, _y0, stay_side = compute_annotation_box(
        ax_rect,
        (edge_x, 120.0),
        (box_w, box_h),
        hysteresis_px=12.0,
        preferred_side=(-1, 1),
    )
    assert stay_side == (-1, 1)
    clear_x = ax_rect[2] - 6.0 - 12.0 - box_w - 20.0
    _x0, _y0, flip_side = compute_annotation_box(
        ax_rect,
        (clear_x, 120.0),
        (box_w, box_h),
        hysteresis_px=12.0,
        preferred_side=(-1, 1),
    )
    assert flip_side == (1, 1)


@pytest.mark.parametrize(('fig_w', 'fig_h'), [(6.5, 3.4), (4.5, 2.8)])
def test_narrow_overlay_with_legend_keeps_cursor_inside_axes_and_dodges_legend(fig_w, fig_h):
    fig = Figure(figsize=(fig_w, fig_h), dpi=100)
    ax = fig.add_subplot(111)
    fig.set_layout_engine('compressed')
    canvas = FigureCanvasAgg(fig)
    wls = range(350, 1021, 10)
    items = [
        CapturedSpectrum(
            spectrum=make_spectrum(
                {wl: (100.0 if i == 0 else (2.0 if wl < 700 else 5.0)) for wl in wls},
                name=f'spectrum-long-name-{i:02d}',
            ),
            visible=True,
            reference=(i == 0),
        )
        for i in range(17)
    ]
    graph = GraphOverlay(
        canvas,
        options={'reference_scale': {'mode': 'ratio', 'wavelength': 550}},
    )
    graph.update(items[0].spectrum, items[1:], current_item=items[0], reference=items[0])
    canvas.draw()

    renderer = canvas.get_renderer()
    ax_bb = ax.get_window_extent(renderer)
    leg_bb = ax.get_legend().get_window_extent(renderer)

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        for wl in (350.0, 480.0, 680.0, 820.0, 1020.0):
            assert graph.on_motion(_motion(ax, wl)) is True
            graph.redraw_cursor()
            annot = graph._cursor._annot
            patch_bb = annot.get_bbox_patch().get_window_extent(renderer)
            assert annot.get_clip_on() is True
            assert annot.get_clip_box() is ax.bbox
            assert annot._get_multialignment() == 'left'
            assert patch_bb.x0 >= ax_bb.x0 - 0.5 and patch_bb.x1 <= ax_bb.x1 + 0.5
            assert patch_bb.y0 >= ax_bb.y0 - 0.5
            if patch_bb.height <= ax_bb.height + 0.5:
                assert patch_bb.y1 <= ax_bb.y1 + 0.5
            # Regression case from screenshot (680 nm, right near ref=1.0 & legend): zero overlap
            if wl == 680.0 and fig_w >= 6.0:
                iw = min(patch_bb.x1, leg_bb.x1) - max(patch_bb.x0, leg_bb.x0)
                ih = min(patch_bb.y1, leg_bb.y1) - max(patch_bb.y0, leg_bb.y0)
                assert iw <= 0.0 or ih <= 0.0


def test_cursor_bounds_resize_reclamp_and_wlc_arrow_placement():
    # 1. Line, Spectrum, CIE1931 stay inside narrow figure axes and re-clamp on shrink resize
    for graph_cls, x_probe, y_probe in (
        (GraphLine, 700.0, 300.0),
        (GraphSpectrum, 700.0, 300.0),
        (GraphCIE1931, 0.75, 0.75),
    ):
        fig = Figure(figsize=(6.0, 4.0), dpi=100)
        ax = fig.add_subplot(111)
        fig.set_layout_engine('compressed')
        canvas = FigureCanvasAgg(fig)
        spec = make_spectrum(
            {wl: (300.0 if wl == 700 else 100.0) for wl in range(380, 781, 10)},
            name='sample',
        )
        graph = graph_cls(canvas, spectrum=spec)
        canvas.draw()
        assert graph.on_motion(_motion(ax, x_probe, y_probe)) is True

        # Shrink figure while cursor remains active -> _on_draw re-clamps inside new axes
        fig.set_size_inches(3.4, 2.3)
        canvas.draw()
        renderer = canvas.get_renderer()
        ax_bb = ax.get_window_extent(renderer)
        patch_bb = graph._cursor._annot.get_bbox_patch().get_window_extent(renderer)
        assert patch_bb.x0 >= ax_bb.x0 - 0.5 and patch_bb.x1 <= ax_bb.x1 + 0.5
        assert patch_bb.y0 >= ax_bb.y0 - 0.5 and patch_bb.y1 <= ax_bb.y1 + 0.5
        graph.destroy()

    # 2. WLC-style annotation with arrowprops stays bounded & updates _arrow_relpos
    fig = Figure(figsize=(4.5, 3.0), dpi=100)
    ax = fig.add_subplot(111)
    fig.set_layout_engine('compressed')
    canvas = FigureCanvasAgg(fig)
    ax.plot([380, 780], [100, 1000])
    canvas.draw()
    annot = ax.annotate(
        'Pixel: 512\nCur WL: 760.000000\n1 Refs:\n  (+0.20) K 760.2',
        xy=(0, 0),
        xytext=(0, 0),
        textcoords='offset points',
        clip_on=True,
        bbox={'boxstyle': 'round,pad=0.4', 'fc': 'lightyellow', 'alpha': 0.9},
        arrowprops={'arrowstyle': '->', 'connectionstyle': 'arc3,rad=0'},
    )
    annot.set_clip_box(ax.bbox)

    side = place_annotation_in_axes(
        ax,
        annot,
        (760.0, 950.0),
        canvas=canvas,
        gap_pt=15.0,
        update_arrow_relpos=True,
    )
    assert side == (-1, -1)
    renderer = canvas.get_renderer()
    ax_bb = ax.get_window_extent(renderer)
    patch_bb = annot.get_bbox_patch().get_window_extent(renderer)
    assert patch_bb.x0 >= ax_bb.x0 - 0.5 and patch_bb.x1 <= ax_bb.x1 + 0.5
    assert patch_bb.y0 >= ax_bb.y0 - 0.5 and patch_bb.y1 <= ax_bb.y1 + 0.5
    assert 0.0 <= annot._arrow_relpos[0] <= 1.0
    assert 0.0 <= annot._arrow_relpos[1] <= 1.0
