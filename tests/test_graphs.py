"""Headless unit tests for XYGraph negative baselines and GraphOverlay."""

# pylint: disable=too-many-lines

from datetime import datetime
import math
import warnings

from matplotlib.backends.backend_agg import FigureCanvasAgg
import pytest

from tobes_ui.captured_spectrum import CapturedSpectrum, LiveCapturedSpectrum
from tobes_ui.graph_options import GraphOptionsStore
from tobes_ui.graphs import (
    GraphCIE1931,
    GraphCIE1960UCS,
    GraphCIE1976UCS,
    GraphCES,
    GraphCRI,
    GraphLine,
    GraphOverlay,
    GraphSpectrum,
    OptionApplyResult,
    XYGraph,
    graph_class_for_type,
)
from tobes_ui.spectrometer import ExposureMode, ExposureStatus, Spectrum
from tobes_ui.types import GraphType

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

    # Constant negative spectrum (lo == hi < 0) stays non-singular and symmetric
    const_neg = make_spectrum({400: -25.0, 550: -25.0, 700: -25.0})
    graph.update(const_neg)
    assert graph.ylim == pytest.approx((-50.0, 0.0))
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


def test_graph_class_for_type_returns_overlay_and_raises_on_unknown():
    assert graph_class_for_type(GraphType.CES) is GraphCES
    assert graph_class_for_type(GraphType.CRI) is GraphCRI
    assert graph_class_for_type(GraphType.OVERLAY) is GraphOverlay
    assert all(graph_class_for_type(gt) is not None for gt in GraphType)
    with pytest.raises(ValueError, match='Unsupported graph type'):
        graph_class_for_type('not_a_graph_type')  # type: ignore[arg-type]


def test_graph_overlay_multi_curve_reuse_and_style_only_switch():
    canvas = make_canvas()
    c1 = CapturedSpectrum(
        spectrum=make_spectrum({400: 10.0, 550: 100.0, 700: 40.0}, name='one'),
        visible=True,
    )
    c2 = CapturedSpectrum(
        spectrum=make_spectrum({400: 20.0, 550: 200.0, 700: 60.0}, name='two'),
        visible=True,
    )
    c3 = CapturedSpectrum(
        spectrum=make_spectrum({400: 30.0, 550: 300.0, 700: 80.0}, name='three'),
        visible=True,
    )

    graph = GraphOverlay(canvas)
    assert graph.zoomable is True
    assert graph.DEFAULT_TITLE == 'Overlay'

    graph.update(c1.spectrum, [c2, c3], current_item=c1)
    assert len(graph._line_pool) == 3
    assert canvas.axis.get_title() == 'Overlay (3 spectra, 10.0 ms)'
    assert graph.xlim == (400, 700)
    assert graph.ylim == pytest.approx((0.0, 100.0 * XYGraph.Y_MARGIN))

    lines = {uid: graph._line_pool.get(uid).artist for uid in (c1.uid, c2.uid, c3.uid)}
    colors = {uid: line.get_color() for uid, line in lines.items()}
    assert len(set(colors.values())) == 3
    for line in lines.values():
        assert line.get_linewidth() == pytest.approx(GraphOverlay.LINE_WIDTH)
        assert line.get_linestyle() == '-'
    assert lines[c1.uid].get_alpha() == pytest.approx(1.0)
    assert lines[c1.uid].get_zorder() == 5
    assert lines[c2.uid].get_alpha() == pytest.approx(GraphOverlay.DIMMED_ALPHA)
    assert lines[c2.uid].get_zorder() == 3

    # Spy on set_data to verify switching current between c1 and c2 does NOT call set_data
    set_data_calls = []
    for uid, line in lines.items():
        orig_set_data = line.set_data

        def _spy(xdata, ydata, _uid=uid, _orig=orig_set_data):
            set_data_calls.append(_uid)
            return _orig(xdata, ydata)

        line.set_data = _spy

    graph.update(c2.spectrum, [c1, c3], current_item=c2)
    assert not set_data_calls
    assert graph.ylim == pytest.approx((0.0, 200.0 * XYGraph.Y_MARGIN))
    assert graph._line_pool.get(c1.uid).artist is lines[c1.uid]
    assert graph._line_pool.get(c2.uid).artist is lines[c2.uid]
    assert lines[c1.uid].get_color() == colors[c1.uid]
    assert lines[c2.uid].get_color() == colors[c2.uid]
    for line in lines.values():
        assert line.get_linewidth() == pytest.approx(GraphOverlay.LINE_WIDTH)
        assert line.get_linestyle() == '-'
    assert lines[c2.uid].get_alpha() == pytest.approx(1.0)
    assert lines[c2.uid].get_zorder() == 5
    assert lines[c1.uid].get_alpha() == pytest.approx(GraphOverlay.DIMMED_ALPHA)
    assert lines[c1.uid].get_zorder() == 3


def test_graph_overlay_live_frame_slot_reuse_and_clear():
    canvas = make_canvas()
    c1 = CapturedSpectrum(
        spectrum=make_spectrum({400: 10.0, 550: 100.0, 700: 40.0}, name='one'),
        visible=True,
    )
    c2 = CapturedSpectrum(
        spectrum=make_spectrum({400: 20.0, 550: 200.0, 700: 60.0}, name='two'),
        visible=True,
    )
    live_box = [make_spectrum({400: 15.0, 550: 150.0, 700: 30.0}, name=None)]
    live_item = LiveCapturedSpectrum(visible=True, spectrum_callable=lambda: live_box[0])

    graph = GraphOverlay(canvas)
    graph.update(c1.spectrum, [live_item, c2], current_item=c1)
    c2_color = graph._line_pool.get(c2.uid).artist.get_color()
    live_line = graph._line_pool.get(live_item.uid).artist
    live_color = live_line.get_color()

    set_data_calls = []
    for uid in (c1.uid, c2.uid, live_item.uid):
        artist = graph._line_pool.get(uid).artist
        orig = artist.set_data

        def _spy(xdata, ydata, _uid=uid, _orig=orig):
            set_data_calls.append(_uid)
            return _orig(xdata, ydata)

        artist.set_data = _spy

    # Live frame update only calls set_data for live curve
    live_box[0] = make_spectrum({400: 25.0, 550: 250.0, 700: 50.0}, name=None)
    graph.update(c1.spectrum, [live_item, c2], current_item=c1)
    assert set_data_calls == [live_item.uid]
    assert live_line.get_color() == live_color

    # Removing c2 releases its color slot so c3 reuses c2's freed color
    c3 = CapturedSpectrum(
        spectrum=make_spectrum({400: 40.0, 550: 180.0, 700: 90.0}, name='three'),
        visible=True,
    )
    graph.update(c1.spectrum, [live_item], current_item=c1)
    assert c2.uid not in graph._line_pool
    graph.update(c1.spectrum, [live_item, c3], current_item=c1)
    assert graph._line_pool.get(c3.uid).artist.get_color() == c2_color

    # Clear & destroy reset everything
    graph.update(None, [])
    assert len(graph._line_pool) == 0
    assert graph._legend is None
    assert graph._ratio_guide.get_visible() is False
    assert graph._match_guide.get_visible() is False
    graph.destroy()


def test_graph_overlay_legend_cap_priority_truncation_toggle_and_caching(monkeypatch):
    canvas = make_canvas()
    legend_calls = []
    orig_legend = canvas.axis.legend

    def _spy_legend(*args, **kwargs):
        legend_calls.append((args, kwargs))
        return orig_legend(*args, **kwargs)

    monkeypatch.setattr(canvas.axis, 'legend', _spy_legend)

    items = [
        CapturedSpectrum(
            spectrum=make_spectrum({400: 10.0, 550: 100.0 + i, 700: 20.0}, name=f'spec-{i}'),
            visible=True,
        )
        for i in range(12)
    ]
    long_name = 'A' * 40
    items[5] = CapturedSpectrum(
        spectrum=make_spectrum({400: 10.0, 550: 150.0, 700: 20.0}, name=long_name),
        visible=True,
    )
    live_box = [make_spectrum({400: 10.0, 550: 90.0, 700: 20.0}, name=None)]
    live_item = LiveCapturedSpectrum(visible=True, spectrum_callable=lambda: live_box[0])

    # 13 plotted items (> MAX_LEGEND_ITEMS=10): current (live) + reference first, then + 3 more
    graph = GraphOverlay(canvas)
    graph.update(
        live_item.spectrum,
        items,
        current_item=live_item,
        reference=items[5],
    )
    assert len(legend_calls) == 1
    assert graph._legend is not None
    texts = [t.get_text() for t in graph._legend.get_texts()]
    assert len(texts) == GraphOverlay.MAX_LEGEND_ITEMS + 1
    assert texts[0] == 'Live'
    assert graph._legend.get_texts()[0].get_fontweight() == 'bold'
    assert texts[1].endswith('…')
    assert len(texts[1]) == GraphOverlay.MAX_LABEL_LEN
    assert texts[-1] == '+ 3 more'
    assert graph._legend.get_texts()[-1].get_fontstyle() == 'italic'

    # Short reference label includes ' [ref]'
    short_ref = CapturedSpectrum(
        spectrum=make_spectrum({400: 10.0, 550: 150.0, 700: 20.0}, name='D65'),
        visible=True,
    )
    items[5] = short_ref
    graph.update(live_item.spectrum, items, current_item=live_item, reference=short_ref)
    assert len(legend_calls) == 2
    assert graph._legend.get_texts()[1].get_text() == 'D65 [ref]'

    # Updating live frame without changing live name hits legend signature cache (no rebuild)
    live_box[0] = make_spectrum({400: 12.0, 550: 95.0, 700: 22.0}, name=None)
    graph.update(live_item.spectrum, items, current_item=live_item, reference=short_ref)
    assert len(legend_calls) == 2

    # Toggling show_legend=False removes legend without touching curves
    assert graph.apply_options('display', {'raw_data': False, 'show_legend': False}) == (
        OptionApplyResult(redraw=True)
    )
    assert graph._legend is None
    assert len(legend_calls) == 2

    # Toggling show_legend=True rebuilds legend
    assert graph.apply_options('display', {'raw_data': False, 'show_legend': True}) == (
        OptionApplyResult(redraw=True)
    )
    assert graph._legend is not None
    assert len(legend_calls) == 3


def test_graph_overlay_reference_scaling_hidden_ref_guides_and_zoom_preservation():
    canvas = make_canvas()
    cur = CapturedSpectrum(
        spectrum=make_spectrum({400: 50.0, 550: 100.0, 700: 200.0}, name='cur'),
        visible=True,
    )
    hidden_ref = CapturedSpectrum(
        spectrum=make_spectrum({400: 100.0, 550: 50.0, 700: 100.0}, name='ref'),
        visible=False,
    )

    graph = GraphOverlay(canvas)
    graph.update(cur.spectrum, [], current_item=cur, reference=hidden_ref)

    # Simulate user zooming X axis before enabling reference scaling
    canvas.axis.set_xlim(480.0, 620.0)

    # 1. Switch to ratio scaling with hidden reference (auto Y follows current, unclipped!)
    res_ratio = graph.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550})
    assert res_ratio == OptionApplyResult(redraw=True)
    assert canvas.axis.get_xlim() == pytest.approx((480.0, 620.0))  # X zoom preserved!
    assert len(graph._line_pool) == 1  # hidden reference is NOT drawn
    assert graph._line_pool.get(cur.uid).artist.get_ydata() == pytest.approx([0.5, 2.0, 2.0])
    assert graph.ylim == pytest.approx((0.0, 2.0 * XYGraph.Y_MARGIN))
    assert canvas.axis.get_ylim() == pytest.approx((0.0, 2.0 * XYGraph.Y_MARGIN))
    assert graph._ratio_guide.get_visible() is True
    assert graph._match_guide.get_visible() is False
    assert canvas.axis.get_ylabel() == 'Relative intensity (ref = 1.0)'

    # Changing wavelength while mode='ratio' is a no-op
    assert graph.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 600}) == (
        OptionApplyResult()
    )

    # 2. Switch to match @ 550 nm (ref(550)=50, cur(550)=100 -> factor=0.5 -> [25, 50, 100])
    res_match = graph.apply_options('reference_scale', {'mode': 'match', 'wavelength': 550})
    assert res_match == OptionApplyResult(redraw=True)
    assert canvas.axis.get_xlim() == pytest.approx((480.0, 620.0))
    assert graph._line_pool.get(cur.uid).artist.get_ydata() == pytest.approx([25.0, 50.0, 100.0])
    assert graph._ratio_guide.get_visible() is False
    assert graph._match_guide.get_visible() is True
    assert list(graph._match_guide.get_xdata()) == pytest.approx([550.0, 550.0])
    assert canvas.axis.get_ylabel() == 'Counts (matched @ 550 nm)'

    # 3. Visible reference is thin solid black; clearing reference restores palette color & dims
    hidden_ref.visible = True
    graph.update(cur.spectrum, [hidden_ref], current_item=cur, reference=hidden_ref)
    ref_entry = graph._line_pool.get(hidden_ref.uid)
    ref_line = ref_entry.artist
    orig_ref_color = ref_entry.meta['color']
    assert ref_line.get_color() == GraphOverlay.REFERENCE_COLOR
    assert ref_line.get_linestyle() == '-'
    assert ref_line.get_linewidth() == pytest.approx(GraphOverlay.LINE_WIDTH)
    assert ref_line.get_alpha() == pytest.approx(1.0)
    assert ref_line.get_zorder() == 4

    # Clearing explicit reference restores palette color & dims it, while scaling falls back to cur
    graph.update(cur.spectrum, [hidden_ref], current_item=cur, reference=None)
    assert ref_line.get_color() == orig_ref_color
    assert ref_line.get_alpha() == pytest.approx(GraphOverlay.DIMMED_ALPHA)
    assert ref_line.get_zorder() == 3
    assert ref_line.get_ydata() == pytest.approx([200.0, 100.0, 200.0])
    assert canvas.axis.get_ylabel() == 'Counts (matched to current @ 550 nm)'
    assert graph._ratio_guide.get_visible() is False
    assert graph._match_guide.get_visible() is True


def test_graph_overlay_scaling_falls_back_to_current():
    canvas = make_canvas()
    cur = CapturedSpectrum(
        spectrum=make_spectrum({400: 50.0, 550: 100.0, 700: 200.0}, name='cur'),
        visible=True,
    )
    other = CapturedSpectrum(
        spectrum=make_spectrum({400: 100.0, 550: 50.0, 700: 100.0}, name='other'),
        visible=True,
    )
    zero_spec = CapturedSpectrum(
        spectrum=make_spectrum({400: 0.0, 550: 0.0, 700: 0.0}, name='zero'),
        visible=False,
    )

    graph = GraphOverlay(
        canvas,
        options={'reference_scale': {'mode': 'ratio', 'wavelength': 550}},
    )
    graph.update(cur.spectrum, [other], current_item=cur, reference=None)
    assert graph._line_pool.get(cur.uid).artist.get_ydata() == pytest.approx([1.0, 1.0, 1.0])
    assert graph._line_pool.get(other.uid).artist.get_ydata() == pytest.approx([2.0, 0.5, 0.5])
    assert canvas.axis.get_ylabel() == 'Relative intensity (current = 1.0)'
    assert graph._ratio_guide.get_visible() is True

    # All-zero explicit reference or all-zero current with no ref falls back cleanly
    graph.update(cur.spectrum, [], current_item=cur, reference=zero_spec)
    assert canvas.axis.get_ylabel() == 'Counts (invalid reference)'
    assert graph._ratio_guide.get_visible() is False

    graph.update(zero_spec.spectrum, [other], current_item=zero_spec, reference=None)
    assert canvas.axis.get_ylabel() == 'Counts (invalid reference)'
    assert graph._ratio_guide.get_visible() is False


def test_graph_overlay_and_graph_line_options_store_coexistence():
    store = GraphOptionsStore()
    overlay_disp = next(s for s in GraphOverlay.OPTION_PANELS if s.key == 'display')
    line_disp = next(s for s in GraphLine.OPTION_PANELS if s.key == 'display')
    spec_disp = next(s for s in GraphSpectrum.OPTION_PANELS if s.key == 'display')
    locus_disp = next(s for s in GraphCIE1931.OPTION_PANELS if s.key == 'display')

    changed, eff = store.set(
        GraphType.OVERLAY, overlay_disp, {'raw_data': True, 'show_legend': False}
    )
    assert changed is True
    assert eff == {'raw_data': True, 'subtract_dark': True, 'show_legend': False}

    # GraphLine sees raw_data + subtract_dark + show_shadows; GraphSpectrum sees raw_data + sd
    assert store.get(GraphType.LINE, line_disp) == {
        'raw_data': True, 'subtract_dark': True, 'show_shadows': False,
    }
    assert store.get(GraphType.SPECTRUM, spec_disp) == {'raw_data': True, 'subtract_dark': True}

    # Toggling show_shadows on GraphLine shares with Locus types without clobbering show_legend
    changed, eff = store.set(
        GraphType.LINE, line_disp, {'raw_data': True, 'show_shadows': True}
    )
    assert changed is True
    assert eff == {'raw_data': True, 'subtract_dark': True, 'show_shadows': True}
    assert store.get(GraphType.CIE1931, locus_disp) == {
        'subtract_dark': True,
        'show_legend': False,
        'show_shadows': True,
        'show_bb_locus': True,
        'show_isotherms': True,
    }
    assert store.get(GraphType.CIE1976UCS, locus_disp) == {
        'subtract_dark': True,
        'show_legend': False,
        'show_shadows': True,
        'show_bb_locus': True,
        'show_isotherms': True,
    }

    # Toggling raw_data on GraphSpectrum preserves GraphOverlay's show_legend and Line/Locus shadows
    store.set(GraphType.SPECTRUM, spec_disp, {'raw_data': False})
    assert store.get(GraphType.LINE, line_disp) == {
        'raw_data': False, 'subtract_dark': True, 'show_shadows': True,
    }
    assert store.get(GraphType.CIE1931, locus_disp) == {
        'subtract_dark': True,
        'show_legend': False,
        'show_shadows': True,
        'show_bb_locus': True,
        'show_isotherms': True,
    }
    assert store.get(GraphType.OVERLAY, overlay_disp) == {
        'raw_data': False,
        'subtract_dark': True,
        'show_legend': False,
    }


@pytest.mark.parametrize('locus_cls', [GraphCIE1931, GraphCIE1960UCS, GraphCIE1976UCS])
def test_locus_graph_shadows_incremental_reuse_ref_styling_and_clear(monkeypatch, locus_cls):
    canvas = make_canvas()
    graph = locus_cls(canvas)
    bg_lines = len(canvas.axis.lines)

    c1 = CapturedSpectrum(
        spectrum=make_spectrum({wl: 100.0 for wl in range(380, 781, 10)}, name='flat'),
        visible=True,
    )
    c2 = CapturedSpectrum(
        spectrum=make_spectrum(
            {wl: (200.0 if wl < 550 else 50.0) for wl in range(380, 781, 10)},
            name='cool',
        ),
        visible=True,
    )
    c3 = CapturedSpectrum(
        spectrum=make_spectrum(
            {wl: (50.0 if wl < 550 else 200.0) for wl in range(380, 781, 10)},
            name='warm',
        ),
        visible=True,
    )

    # Shadows are OFF by default even when additional_items are passed
    graph.update(c1.spectrum, [c2, c3], current_item=c1, reference=c3)
    assert len(graph._shadow_pool) == 0
    assert len(canvas.axis.lines) == bg_lines + 1
    assert (leg := canvas.axis.get_legend()) is not None and len(leg.get_texts()) == 1

    # Redundant off emit is a no-op
    assert graph.apply_options('display', {'show_shadows': False}) == OptionApplyResult()

    # Enabling shadows renders unfilled solid translucent outlines (dark outline for ref)
    assert graph.apply_options('display', {'show_shadows': True}) == OptionApplyResult(
        redraw=True
    )
    assert len(graph._shadow_pool) == 2
    assert len(canvas.axis.lines) == bg_lines + 1
    assert (leg := canvas.axis.get_legend()) is not None and len(leg.get_texts()) == 1
    assert graph._point.get_markeredgewidth() == pytest.approx(1.2)

    def _assert_shadow_style(coll, zorder, lw):
        # Solid translucent outlines have no dash sequence (None)
        assert len(coll.get_facecolors()) == 0
        assert coll.get_alpha() == pytest.approx(0.5)
        assert coll.get_zorder() == zorder
        assert coll.get_linewidths()[0] == pytest.approx(lw)
        ls = coll.get_linestyles()
        assert len(ls) == 1 and ls[0][1] is None

    coll2 = graph._shadow_pool.get(c2.uid).artist
    coll3 = graph._shadow_pool.get(c3.uid).artist
    _assert_shadow_style(coll2, 8, 1.0)
    _assert_shadow_style(coll3, 9, 1.2)

    # Spy on _compute_locus_point: unchanged shadows must NOT recompute colorimetry
    computed = []
    orig_compute = graph._compute_locus_point

    def _spy_compute(spec):
        computed.append(spec.name)
        return orig_compute(spec)

    monkeypatch.setattr(graph, '_compute_locus_point', _spy_compute)
    # Switch reference from c3 to c2 (same spectra, same current)
    graph.update(c1.spectrum, [c2, c3], current_item=c1, reference=c2)
    assert computed == ['flat']  # only primary computed; shadows skipped!
    assert coll2.get_zorder() == 9
    assert coll3.get_zorder() == 8
    assert len(coll2.get_facecolors()) == 0

    # Evict hidden shadow
    graph.update(c1.spectrum, [c2], current_item=c1, reference=c2)
    assert len(graph._shadow_pool) == 1
    assert c3.uid not in graph._shadow_pool

    # Disabling shadows via option clears _shadow_pool
    assert graph.apply_options('display', {'show_shadows': False}) == OptionApplyResult(
        redraw=True
    )
    assert len(graph._shadow_pool) == 0

    # Re-enabling then _clear clears shadows while keeping background intact
    assert graph.apply_options('display', {'show_shadows': True}) == OptionApplyResult(
        redraw=True
    )
    assert len(graph._shadow_pool) == 1
    graph.update(None, [])
    assert len(graph._shadow_pool) == 0
    assert len(canvas.axis.lines) == bg_lines + 1
    graph.destroy()


def _make_raw_spec(name: str, spd: dict[int, float], raw_wls: list[float], raw_vals: list[float]):
    return Spectrum(
        status=ExposureStatus.NORMAL,
        exposure=ExposureMode.MANUAL,
        time=10.0,
        spd=spd,
        wavelength_range=range(380, 780),
        wavelengths_raw=raw_wls,
        spd_raw=raw_vals,
        ts=datetime(2026, 1, 1, 12, 0, 0),
        name=name,
        y_axis='Counts',
        device='fake',
        meta={},
    )


def test_graph_line_shadows_optional_dashed_gray_reuse_raw_and_clear():
    canvas = make_canvas()
    graph = GraphLine(canvas)
    c1 = CapturedSpectrum(
        spectrum=_make_raw_spec(
            'c1', {400: 10.0, 550: 100.0, 700: 40.0}, [395.5, 550.5], [8.0, 110.0]
        ),
        visible=True,
    )
    c2 = CapturedSpectrum(
        spectrum=_make_raw_spec(
            'c2', {400: 20.0, 550: 200.0, 700: 60.0}, [398.2, 552.4], [15.0, 210.0]
        ),
        visible=True,
    )
    c3 = CapturedSpectrum(
        spectrum=_make_raw_spec(
            'c3', {400: 30.0, 550: 300.0, 700: 80.0}, [401.1, 554.0], [25.0, 310.0]
        ),
        visible=True,
    )

    # Shadows start OFF by default
    graph.update(c1.spectrum, [c2, c3], current_item=c1, reference=c3)
    assert len(graph._shadow_pool) == 0
    assert len(canvas.axis.lines) == 1

    # Redundant show_shadows=False emit is a no-op
    assert graph.apply_options('display', {'raw_data': False, 'show_shadows': False}) == (
        OptionApplyResult()
    )

    # Simulate zoomed X axis before enabling shadows
    canvas.axis.set_xlim(450.0, 650.0)
    assert graph.apply_options('display', {'raw_data': False, 'show_shadows': True}) == (
        OptionApplyResult(redraw=True)
    )
    assert canvas.axis.get_xlim() == pytest.approx((450.0, 650.0))
    assert len(graph._shadow_pool) == 2
    assert len(canvas.axis.lines) == 3

    line2 = graph._shadow_pool.get(c2.uid).artist
    line3 = graph._shadow_pool.get(c3.uid).artist
    assert line2.get_linestyle() == GraphLine.SHADOW_LINESTYLE == '--'
    assert line2.get_linewidth() == pytest.approx(GraphLine.SHADOW_LINEWIDTH)
    assert line2.get_color() == GraphLine.SHADOW_COLOR
    assert line2.get_alpha() == pytest.approx(GraphLine.SHADOW_ALPHA)
    assert line2.get_zorder() == 2 < graph._line.get_zorder()
    assert line3.get_color() == GraphLine.SHADOW_REF_COLOR
    assert line3.get_alpha() == pytest.approx(GraphLine.SHADOW_REF_ALPHA)
    assert line3.get_zorder() == 3 < graph._line.get_zorder()

    # Updating primary or switching reference does NOT call set_data on unchanged shadows
    set_data_calls = []
    for uid in (c2.uid, c3.uid):
        artist = graph._shadow_pool.get(uid).artist
        orig = artist.set_data

        def _spy(xdata, ydata, _uid=uid, _orig=orig):
            set_data_calls.append(_uid)
            return _orig(xdata, ydata)

        artist.set_data = _spy

    graph.update(c1.spectrum, [c2, c3], current_item=c1, reference=c2)
    assert not set_data_calls
    assert line2.get_color() == GraphLine.SHADOW_REF_COLOR
    assert line2.get_zorder() == 3
    assert line3.get_color() == GraphLine.SHADOW_COLOR
    assert line3.get_zorder() == 2

    # Toggling raw_data=True updates shadows to raw wavelengths and values
    assert graph.apply_options('display', {'raw_data': True, 'show_shadows': True}) == (
        OptionApplyResult(redraw=True, xlim_changed=True)
    )
    assert list(line2.get_xdata()) == pytest.approx([398.2, 552.4])
    assert list(line2.get_ydata()) == pytest.approx([15.0, 210.0])

    # Evict one shadow, toggle off, clear, and destroy
    graph.update(c1.spectrum, [c2], current_item=c1, reference=c2)
    assert c3.uid not in graph._shadow_pool
    assert graph.apply_options('display', {'raw_data': True, 'show_shadows': False}) == (
        OptionApplyResult(redraw=True)
    )
    assert len(graph._shadow_pool) == 0

    graph.apply_options('display', {'raw_data': True, 'show_shadows': True})
    assert len(graph._shadow_pool) == 1
    graph.update(None, [])
    assert len(graph._shadow_pool) == 0
    graph.destroy()


def test_graph_line_app_settings_styling_and_live_update():
    from tobes_ui.app_settings import AppSettings  # pylint: disable=import-outside-toplevel

    canvas = make_canvas()
    initial = AppSettings(
        line_color='#112233',
        line_style='-.',
        line_alpha=0.8,
        line_width=1.75,
        ref_line_color='#550055',
        ref_line_style='--',
        ref_line_alpha=0.9,
        ref_line_width=1.5,
        line_shadow_color='#446688',
        line_shadow_style=':',
        line_shadow_alpha=0.5,
        line_shadow_width=0.75,
    )
    graph = GraphLine(
        canvas,
        options={'display': {'raw_data': False, 'show_shadows': True}},
        app_settings=initial,
    )
    c1 = CapturedSpectrum(
        spectrum=make_spectrum({400: 10.0, 550: 100.0}, name='c1'),
        visible=True,
    )
    c2 = CapturedSpectrum(
        spectrum=make_spectrum({400: 20.0, 550: 200.0}, name='c2'),
        visible=True,
    )
    c3 = CapturedSpectrum(
        spectrum=make_spectrum({400: 30.0, 550: 300.0}, name='c3'),
        visible=True,
    )
    graph.update(c1.spectrum, [c2, c3], current_item=c1, reference=c3)

    assert graph._line.get_color() == '#112233'
    assert graph._line.get_linestyle() == '-.'
    assert graph._line.get_alpha() == pytest.approx(0.8)
    assert graph._line.get_linewidth() == pytest.approx(1.75)

    line2 = graph._shadow_pool.get(c2.uid).artist
    line3 = graph._shadow_pool.get(c3.uid).artist
    assert line2.get_color() == '#446688'
    assert line2.get_linestyle() == ':'
    assert line2.get_alpha() == pytest.approx(0.5)
    assert line2.get_linewidth() == pytest.approx(0.75)
    assert line3.get_color() == '#550055'
    assert line3.get_linestyle() == '--'
    assert line3.get_alpha() == pytest.approx(0.9)
    assert line3.get_linewidth() == pytest.approx(1.5)

    # Identical settings are a no-op
    assert graph.apply_app_settings(initial) is False

    # Live update restyles existing artists without calling set_data
    set_data_calls = []
    for artist in (graph._line, line2, line3):
        orig = artist.set_data
        artist.set_data = lambda x, y, _o=orig: (set_data_calls.append(True), _o(x, y))[1]

    updated = AppSettings(
        line_color='#cc3300',
        line_style='--',
        line_alpha=0.9,
        line_width=2.0,
        ref_line_color=GraphLine.SHADOW_REF_COLOR,
        ref_line_style='-',
        ref_line_alpha=GraphLine.SHADOW_REF_ALPHA,
        ref_line_width=1.0,
        line_shadow_color='#808080',
        line_shadow_style='-',
        line_shadow_alpha=0.4,
        line_shadow_width=1.0,
    )
    assert graph.apply_app_settings(updated) is True
    assert not set_data_calls
    assert graph._line.get_color() == '#cc3300'
    assert graph._line.get_linestyle() == '--'
    assert graph._line.get_alpha() == pytest.approx(0.9)
    assert graph._line.get_linewidth() == pytest.approx(2.0)
    assert line2.get_color() == GraphLine.SHADOW_COLOR
    assert line2.get_linestyle() == '-'
    assert line2.get_alpha() == pytest.approx(0.4)
    assert line3.get_color() == GraphLine.SHADOW_REF_COLOR
    assert line3.get_linestyle() == '-'
    assert line3.get_alpha() == pytest.approx(GraphLine.SHADOW_REF_ALPHA)
    graph.destroy()


def test_overlay_apply_app_settings_live():
    from tobes_ui.app_settings import AppSettings  # pylint: disable=import-outside-toplevel
    from tobes_ui.artist_pool import overlay_palette_colors  # pylint: disable=import-outside-toplevel

    c1 = CapturedSpectrum(
        spectrum=make_spectrum({400: 10.0, 550: 100.0, 700: 40.0}, name='c1'),
        visible=True,
    )
    c2 = CapturedSpectrum(
        spectrum=make_spectrum({400: 20.0, 550: 200.0, 700: 60.0}, name='c2'),
        visible=True,
    )
    c3 = CapturedSpectrum(
        spectrum=make_spectrum({400: 30.0, 550: 150.0, 700: 50.0}, name='c3'),
        visible=True,
    )

    ovl = GraphOverlay(make_canvas())
    ovl.update(c1.spectrum, [c2, c3], current_item=c1, reference=c3)
    lines = tuple(ovl._line_pool.get(item.uid).artist for item in (c1, c2, c3))
    set_data_calls = []
    for artist in lines:
        orig = artist.set_data
        artist.set_data = lambda x, y, _o=orig: (set_data_calls.append(True), _o(x, y))[1]

    custom = AppSettings(
        line_style='-.',
        line_alpha=0.85,
        line_width=2.0,
        ref_line_color='#008800',
        ref_line_style='--',
        ref_line_alpha=0.95,
        ref_line_width=1.5,
        overlay_palette='okabe_ito',
        overlay_inactive_style=':',
        overlay_inactive_alpha=0.35,
        overlay_inactive_width=0.75,
        guide_color='#333333',
        guide_style='--',
        guide_alpha=0.8,
        guide_width=1.75,
        grid_alpha=0.0,
    )
    assert ovl.apply_app_settings(custom) is True
    assert not set_data_calls
    okabe = overlay_palette_colors('okabe_ito')
    assert lines[0].get_color() == okabe[0]
    assert lines[0].get_linestyle() == '-.'
    assert lines[0].get_linewidth() == pytest.approx(2.0)
    assert lines[1].get_color() == okabe[1]
    assert lines[1].get_linestyle() == ':'
    assert lines[1].get_alpha() == pytest.approx(0.35)
    assert lines[2].get_color() == '#008800'
    assert lines[2].get_linestyle() == '--'
    assert lines[2].get_linewidth() == pytest.approx(1.5)
    assert ovl._ratio_guide.get_color() == '#333333'
    assert ovl._ratio_guide.get_linestyle() == '--'
    assert ovl._ratio_guide.get_alpha() == pytest.approx(0.8)
    assert ovl._ratio_guide.get_linewidth() == pytest.approx(1.75)
    assert ovl._match_guide.get_linewidth() == pytest.approx(1.75)
    assert ovl.apply_app_settings(custom) is False

    # Width-only guide update triggers redraw and updates both guides
    wider_guide = AppSettings.from_dict({**custom.to_dict(), 'guide_width': 2.5})
    assert ovl.apply_app_settings(wider_guide) is True
    assert ovl._ratio_guide.get_linewidth() == pytest.approx(2.5)
    assert ovl._match_guide.get_linewidth() == pytest.approx(2.5)
    ovl.destroy()


def test_spectrum_and_locus_apply_app_settings_live():
    from tobes_ui.app_settings import AppSettings  # pylint: disable=import-outside-toplevel

    c1 = CapturedSpectrum(
        spectrum=make_spectrum(
            {wl: 10.0 + (wl - 400) * 0.2 for wl in range(400, 701, 20)},
            name='c1',
        ),
        visible=True,
    )
    c3 = CapturedSpectrum(
        spectrum=make_spectrum(
            {wl: 30.0 + (wl - 400) * 0.1 for wl in range(400, 701, 20)},
            name='c3',
        ),
        visible=True,
    )
    custom = AppSettings(line_width=2.0, ref_line_color='#008800')

    spec_graph = GraphSpectrum(make_canvas(), spectrum=c1.spectrum, app_settings=custom)
    assert spec_graph._line.get_linewidth() == pytest.approx(2.0)
    assert spec_graph.apply_app_settings(AppSettings(line_width=1.25)) is True
    assert spec_graph._line.get_linewidth() == pytest.approx(1.25)
    spec_graph.destroy()

    locus = GraphCIE1931(
        make_canvas(),
        options={'display': {'show_shadows': True}},
        app_settings=custom,
    )
    locus.update(c1.spectrum, [c3], current_item=c1, reference=c3)
    assert locus._ref_edge_color == '#008800'
    assert locus.apply_app_settings(AppSettings(ref_line_color='#aa0000')) is True
    assert locus._ref_edge_color == '#aa0000'
    locus.destroy()


def test_graph_overlay_ylabel_same_and_mixed_units():
    canvas = make_canvas()
    graph = GraphOverlay(canvas)
    c1 = CapturedSpectrum(
        spectrum=make_spectrum({400: 10.0, 550: 100.0}, name='c1', y_axis='Counts'),
        visible=True,
    )
    c2 = CapturedSpectrum(
        spectrum=make_spectrum({400: 20.0, 550: 200.0}, name='c2', y_axis='Counts'),
        visible=True,
    )
    c3 = CapturedSpectrum(
        spectrum=make_spectrum({400: 0.1, 550: 1.0}, name='c3', y_axis='$W\\cdot{}m^{-2}$'),
        visible=True,
    )
    hidden_diff = CapturedSpectrum(
        spectrum=make_spectrum({400: 0.2, 550: 2.0}, name='hdiff', y_axis='Irradiance'),
        visible=False,
    )

    # Single spectrum keeps its unit
    graph.update(c1.spectrum, [], current_item=c1)
    assert canvas.axis.get_ylabel() == 'Counts'

    # Multiple visible spectra with identical units keep the shared unit
    graph.update(c1.spectrum, [c2], current_item=c1)
    assert canvas.axis.get_ylabel() == 'Counts'

    # Hidden spectrum with differing unit does NOT cause 'mixed' label
    graph.update(c1.spectrum, [c2], current_item=c1, reference=hidden_diff)
    assert canvas.axis.get_ylabel() == 'Counts'

    # Visible spectra with differing units report 'mixed'
    graph.update(c1.spectrum, [c2, c3], current_item=c1)
    assert canvas.axis.get_ylabel() == GraphOverlay.MIXED_YLABEL

    # Mixed units in ratio mode without explicit reference fall back to c1
    graph.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550})
    assert canvas.axis.get_ylabel() == 'Relative intensity (current = 1.0, mixed units)'

    # Match mode without explicit reference uses 'mixed' when visible units differ
    graph.apply_options('reference_scale', {'mode': 'match', 'wavelength': 550})
    assert canvas.axis.get_ylabel() == 'mixed (matched to current @ 550 nm)'

    # Mixed visible units with explicit reference sharing one curve's unit still report 'mixed'
    graph.update(c1.spectrum, [c2, c3], current_item=c1, reference=c1)
    assert canvas.axis.get_ylabel() == 'mixed (matched @ 550 nm)'

    # Inactive scaling (all-zero explicit reference) reports 'mixed (invalid reference)'
    zero_ref = CapturedSpectrum(
        spectrum=make_spectrum({400: 0.0, 550: 0.0}, name='zero', y_axis='Irradiance'),
        visible=False,
    )
    graph.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550})
    graph.update(c1.spectrum, [c2, c3], current_item=c1, reference=zero_ref)
    assert canvas.axis.get_ylabel() == 'mixed (invalid reference)'

    # Active ratio scaling with mixed visible units and differing reference reports mixed units
    graph.update(c1.spectrum, [c2, c3], current_item=c1, reference=hidden_diff)
    assert canvas.axis.get_ylabel() == 'Relative intensity (ref = 1.0, mixed units)'

    # Active match scaling with mixed visible units and differing reference reports 'mixed'
    graph.apply_options('reference_scale', {'mode': 'match', 'wavelength': 550})
    assert canvas.axis.get_ylabel() == 'mixed (matched @ 550 nm)'

    # Uniform visible units with no explicit reference keep shared unit in match mode
    graph.update(c1.spectrum, [c2], current_item=c1, reference=None)
    assert canvas.axis.get_ylabel() == 'Counts (matched to current @ 550 nm)'

    # Uniform visible units with same-unit explicit reference keep shared unit in match mode
    graph.update(c1.spectrum, [c2], current_item=c1, reference=c2)
    assert canvas.axis.get_ylabel() == 'Counts (matched @ 550 nm)'

    # Uniform visible units with differing-unit explicit hidden reference report 'mixed'
    graph.update(c1.spectrum, [c2], current_item=c1, reference=hidden_diff)
    assert canvas.axis.get_ylabel() == 'mixed (matched @ 550 nm)'


def test_graph_overlay_auto_ylim_uses_ref_or_current_and_global_uses_all():
    canvas = make_canvas()
    graph = GraphOverlay(canvas)
    c1 = CapturedSpectrum(
        spectrum=make_spectrum({400: 10.0, 550: 100.0, 700: 20.0}, name='c1'),
        visible=True,
    )
    c2 = CapturedSpectrum(
        spectrum=make_spectrum({380: 20.0, 550: 400.0, 720: 40.0}, name='c2'),
        visible=True,
    )
    c3 = CapturedSpectrum(
        spectrum=make_spectrum({420: 30.0, 550: 800.0, 760: 60.0}, name='c3'),
        visible=True,
    )
    hidden_ref = CapturedSpectrum(
        spectrum=make_spectrum({400: 15.0, 550: 120.0, 700: 30.0}, name='href'),
        visible=False,
    )

    # No ref: auto X/Y follow current (c1: 400..700, 100 -> c2: 380..720, 400), global Y uses c3=800
    graph.update(c1.spectrum, [c2, c3], current_item=c1)
    assert graph.xlim == (400, 700)
    assert graph.ylim == pytest.approx((0.0, 100.0 * XYGraph.Y_MARGIN))

    graph.update(c2.spectrum, [c1, c3], current_item=c2)
    assert graph.xlim == (380, 720)
    assert graph.ylim == pytest.approx((0.0, 400.0 * XYGraph.Y_MARGIN))

    assert graph.apply_options('y_axis', {'mode': 'global'}) == OptionApplyResult(redraw=True)
    assert graph.ylim == pytest.approx((0.0, 800.0 * XYGraph.Y_MARGIN))
    assert graph.apply_options('y_axis', {'mode': 'auto'}) == OptionApplyResult(redraw=True)
    assert graph.ylim == pytest.approx((0.0, 400.0 * XYGraph.Y_MARGIN))

    # Visible reference (c1=100) does NOT override auto Y unless include_ref=True
    graph.update(c2.spectrum, [c1, c3], current_item=c2, reference=c1)
    assert graph.ylim == pytest.approx((0.0, 400.0 * XYGraph.Y_MARGIN))
    graph.update(c3.spectrum, [c1, c2], current_item=c3, reference=c1)
    assert graph.ylim == pytest.approx((0.0, 800.0 * XYGraph.Y_MARGIN))

    # Hidden reference (120) expands auto Y when include_ref=True and current peak is lower
    small_cur = CapturedSpectrum(
        spectrum=make_spectrum({400: 10.0, 550: 60.0, 700: 20.0}, name='small'),
        visible=True,
    )
    graph.update(small_cur.spectrum, [c1, c3], current_item=small_cur, reference=hidden_ref)
    assert graph.ylim == pytest.approx((0.0, 60.0 * XYGraph.Y_MARGIN))
    graph.apply_options('y_axis', {'mode': 'auto', 'include_ref': True})
    assert graph.ylim == pytest.approx((0.0, 120.0 * XYGraph.Y_MARGIN))
    graph.apply_options('y_axis', {'mode': 'auto', 'include_ref': False})

    # Hidden reference in match & ratio modes: auto follows current (c2) unless +Ref
    graph.update(c2.spectrum, [c1, c3], current_item=c2, reference=hidden_ref)
    graph.apply_options('reference_scale', {'mode': 'match', 'wavelength': 550})
    assert graph.ylim == pytest.approx((0.0, 120.0 * XYGraph.Y_MARGIN))

    graph.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550})
    # c2 is an exact multiple of hidden_ref (400/120 across all λ) -> symmetric bounds
    assert graph.ylim == pytest.approx((0.0, 2.0 * (400.0 / 120.0)))
    # When current == ref in ratio mode alongside other curves, auto expands to frame them
    graph.update(hidden_ref.spectrum, [c1, c2, c3], current_item=hidden_ref, reference=hidden_ref)
    assert graph.ylim == pytest.approx((0.0, (800.0 / 120.0) * XYGraph.Y_MARGIN))
    # When current == ref is alone, auto still yields symmetric (0.0, 2.0)
    graph.update(hidden_ref.spectrum, [], current_item=hidden_ref, reference=hidden_ref)
    assert graph.ylim == pytest.approx((0.0, 2.0))
    graph.update(c2.spectrum, [c1, c3], current_item=c2, reference=hidden_ref)
    graph.apply_options('y_axis', {'mode': 'global'})
    assert graph.ylim == pytest.approx((0.0, (800.0 / 120.0) * XYGraph.Y_MARGIN))
    graph.apply_options('y_axis', {'mode': 'auto'})
    graph.apply_options('reference_scale', {'mode': 'none', 'wavelength': 550})

    # Clearing reference or having an empty live reference falls back to current (c2=400)
    graph.update(c2.spectrum, [c1, c3], current_item=c2, reference=None)
    assert graph.ylim == pytest.approx((0.0, 400.0 * XYGraph.Y_MARGIN))

    empty_live = LiveCapturedSpectrum(visible=False, spectrum_callable=lambda: None)
    graph.update(c2.spectrum, [c1, c3], current_item=c2, reference=empty_live)
    assert graph.ylim == pytest.approx((0.0, 400.0 * XYGraph.Y_MARGIN))


def test_graph_line_log_y_auto_global_fixed_shadows_and_degenerate_spectra():
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    spec = make_spectrum({400: -10.0, 500: 0.0, 550: 25.0, 700: 400.0}, name='mixed')
    tall = CapturedSpectrum(
        spectrum=make_spectrum({400: 5.0, 550: 800.0, 700: 50.0}, name='tall'),
        visible=True,
    )

    def _log_pad(lo: float, hi: float) -> tuple[float, float]:
        pad = 10.0 ** (XYGraph.LOG_MARGIN_FRAC * math.log10(hi / lo))
        return (lo / pad, hi * pad)

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph = GraphLine(canvas, spectrum=spec, additional_items=[tall])
        canvas.axis.set_xlim(450.0, 650.0)

        # Switching to log uses symlog preserving negative and zero values, keeps X zoom
        res = graph.apply_options(
            'y_axis', {'mode': 'auto', 'min': 0.0, 'max': 65535.0, 'scale': 'log'}
        )
        assert res == OptionApplyResult(redraw=True)
        assert canvas.axis.get_yscale() == 'symlog'
        expected_auto = XYGraph._symlog_limits(-10.0, 400.0)
        assert graph.ylim == pytest.approx(expected_auto)
        assert graph.ylim[0] < -10.0 and graph.ylim[1] > 400.0
        assert canvas.axis.get_ylim() == pytest.approx(expected_auto)
        assert canvas.axis.get_xlim() == pytest.approx((450.0, 650.0))
        agg.draw()

        # Strictly positive spectrum stays pure log (linthresh <= lower bound)
        graph.update(tall.spectrum)
        expected_pos = _log_pad(5.0, 800.0)
        assert graph.ylim == pytest.approx(expected_pos)
        assert canvas.axis.yaxis.get_transform().linthresh <= graph.ylim[0]
        agg.draw()

        # Shadows + global symlog range across mixed and positive spectra
        graph.update(spec, [tall])
        graph.apply_options('display', {'raw_data': False, 'show_shadows': True})
        graph.apply_options('y_axis', {'mode': 'global', 'scale': 'log'})
        assert graph.ylim == pytest.approx(XYGraph._symlog_limits(-10.0, 800.0))
        agg.draw()

        # Fixed mode preserves zero and negative bounds verbatim; invalid min >= max falls back
        graph.apply_options('y_axis', {'mode': 'fixed', 'min': 0.0, 'max': 500.0, 'scale': 'log'})
        assert graph.ylim == pytest.approx((0.0, 500.0))
        graph.apply_options(
            'y_axis', {'mode': 'fixed', 'min': -50.0, 'max': 0.002, 'scale': 'log'}
        )
        assert graph.ylim == pytest.approx((-50.0, 0.002))
        graph.apply_options(
            'y_axis', {'mode': 'fixed', 'min': -100.0, 'max': -5.0, 'scale': 'log'}
        )
        assert graph.ylim == pytest.approx((-100.0, -5.0))
        graph.apply_options(
            'y_axis', {'mode': 'fixed', 'min': 10.0, 'max': 10.0, 'scale': 'log'}
        )
        assert graph.ylim == pytest.approx(XYGraph.DEFAULT_LOG_YLIM)
        agg.draw()

        # destroy() from symlog mode always restores axis back to linear
        graph.apply_options('y_axis', {'mode': 'auto', 'scale': 'log'})
        assert canvas.axis.get_yscale() == 'symlog'
        graph.destroy()
        assert canvas.axis.get_yscale() == 'linear'


def test_graph_line_symlog_degenerate_and_sign_pure_spectra():
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    mixed = make_spectrum({400: -10.0, 500: 0.0, 550: 25.0, 700: 400.0}, name='mixed')

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph = GraphLine(canvas, options={'y_axis': {'mode': 'auto', 'scale': 'log'}})
        graph.update(make_spectrum({400: 0.0, 550: 0.0, 700: 0.0}))
        assert graph.ylim == pytest.approx(XYGraph.LOG_EMPTY_YLIM)
        agg.draw()

        graph.update(make_spectrum({400: -20.0, 550: -5.0, 700: -1.0}))
        neg_pad = 10.0 ** (XYGraph.LOG_MARGIN_FRAC * math.log10(20.0 / 1.0))
        assert graph.ylim == pytest.approx((-20.0 * neg_pad, -1.0 / neg_pad))
        assert canvas.axis.yaxis.get_transform().linthresh <= abs(graph.ylim[1])
        agg.draw()

        graph.update(make_spectrum({400: -25.0, 550: -25.0, 700: -25.0}))
        assert graph.ylim == pytest.approx((-250.0, -2.5))
        agg.draw()

        graph.update(make_spectrum({400: 25.0, 550: 25.0, 700: 25.0}))
        assert graph.ylim == pytest.approx((2.5, 250.0))
        agg.draw()

        graph.update(make_spectrum({400: 0.0, 550: 0.002, 700: 0.0069}))
        assert graph.ylim[0] == pytest.approx(0.0)
        assert graph.ylim[1] > 0.0069
        agg.draw()

        graph.update(make_spectrum({400: -20.0, 550: -5.0, 700: 0.0}))
        assert graph.ylim[0] < -20.0
        assert graph.ylim[1] == pytest.approx(0.0)
        agg.draw()

        # Returning to linear on a dark-corrected spectrum resets yscale cleanly
        graph.update(mixed)
        graph.apply_options('y_axis', {'mode': 'auto', 'scale': 'linear'})
        assert canvas.axis.get_yscale() == 'linear'
        expected_lin = (-10.0 * XYGraph.Y_MARGIN, 400.0 * XYGraph.Y_MARGIN)
        assert graph.ylim == pytest.approx(expected_lin)
        assert canvas.axis.get_ylim() == pytest.approx(expected_lin)
        agg.draw()


def test_graph_overlay_log_y_preserves_reference_first_scaling_and_guides():
    def _log_pad(lo: float, hi: float) -> tuple[float, float]:
        pad = 10.0 ** (XYGraph.LOG_MARGIN_FRAC * math.log10(hi / lo))
        return (lo / pad, hi * pad)

    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    c1 = CapturedSpectrum(
        spectrum=make_spectrum({400: 10.0, 550: 100.0, 700: 40.0}, name='c1'),
        visible=True,
    )
    c2 = CapturedSpectrum(
        spectrum=make_spectrum({400: 2.0, 550: 800.0, 700: 16.0}, name='c2'),
        visible=True,
    )
    hidden_ref = CapturedSpectrum(
        spectrum=make_spectrum({400: 20.0, 550: 200.0, 700: 40.0}, name='href'),
        visible=False,
    )

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph = GraphOverlay(
            canvas,
            options={'y_axis': {'mode': 'auto', 'scale': 'log', 'include_ref': False}},
        )
        graph.update(c1.spectrum, [c2], current_item=c1, reference=hidden_ref)
        assert canvas.axis.get_yscale() == 'symlog'
        # Auto without +Ref uses current spectrum (10..100), not reference (20..200)
        assert graph.ylim == pytest.approx(_log_pad(10.0, 100.0))
        agg.draw()

        # Enabling +Ref includes both current (10..100) and reference (20..200)
        graph.apply_options(
            'y_axis', {'mode': 'auto', 'scale': 'log', 'include_ref': True}
        )
        assert graph.ylim == pytest.approx(_log_pad(10.0, 200.0))

        # Ratio mode without +Ref: c1/href = [0.5, 0.5, 1.0], guide visible
        graph.apply_options(
            'y_axis', {'mode': 'auto', 'scale': 'log', 'include_ref': False}
        )
        graph.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550})
        assert graph.ylim == pytest.approx(_log_pad(0.5, 1.0))
        assert graph._ratio_guide.get_visible() is True
        agg.draw()

        # Ratio mode when current == ref alongside c1/c2: expands to frame c1/c2
        graph.update(hidden_ref.spectrum, [c1, c2], current_item=hidden_ref, reference=hidden_ref)
        assert graph.ylim == pytest.approx(_log_pad(0.1, 4.0))
        # When current == ref is alone, auto yields symmetric decade bounds (0.1, 10.0)
        graph.update(hidden_ref.spectrum, [], current_item=hidden_ref, reference=hidden_ref)
        assert graph.ylim == pytest.approx((0.1, 10.0))
        graph.update(c1.spectrum, [c2], current_item=c1, reference=hidden_ref)

        # Global ratio mode: c2/href = [0.1, 4.0, 0.4], c1/href = [0.5, 0.5, 1.0]
        graph.apply_options('y_axis', {'mode': 'global', 'scale': 'log'})
        assert graph.ylim == pytest.approx(_log_pad(0.1, 4.0))
        agg.draw()

        # Match @ 550 nm in auto mode follows c1 scaled range (20..200)
        graph.apply_options('y_axis', {'mode': 'auto', 'scale': 'log', 'include_ref': False})
        graph.apply_options('reference_scale', {'mode': 'match', 'wavelength': 550})
        assert graph.ylim == pytest.approx(_log_pad(20.0, 200.0))
        assert graph._match_guide.get_visible() is True
        agg.draw()

        # Mixed negative/positive spectrum and ratio mode render cleanly in symlog
        neg_cur = CapturedSpectrum(
            spectrum=make_spectrum({400: -10.0, 550: 100.0, 700: 40.0}, name='neg'),
            visible=True,
        )
        graph.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550})
        graph.update(neg_cur.spectrum, [c2], current_item=neg_cur, reference=hidden_ref)
        # neg_cur / href = [-0.5, 0.5, 1.0]
        assert graph.ylim == pytest.approx(XYGraph._symlog_limits(-0.5, 1.0))
        agg.draw()


def test_graph_spectrum_opts_out_of_log_y_and_store_preserves_log_setting():
    assert GraphSpectrum.SUPPORTS_LOG_Y is False
    assert GraphSpectrum.SUPPORTS_INCLUDE_REF is False
    assert GraphLine.SUPPORTS_INCLUDE_REF is False
    assert GraphOverlay.SUPPORTS_INCLUDE_REF is True

    spec_x = next(s for s in GraphSpectrum.OPTION_PANELS if s.key == 'x_axis')
    line_x = next(s for s in GraphLine.OPTION_PANELS if s.key == 'x_axis')
    overlay_x = next(s for s in GraphOverlay.OPTION_PANELS if s.key == 'x_axis')
    spec_y = next(s for s in GraphSpectrum.OPTION_PANELS if s.key == 'y_axis')
    line_y = next(s for s in GraphLine.OPTION_PANELS if s.key == 'y_axis')
    overlay_y = next(s for s in GraphOverlay.OPTION_PANELS if s.key == 'y_axis')

    assert 'scale' not in spec_y.managed_keys
    assert not spec_y.kwargs.get('show_log', False)
    assert 'scale' in line_y.managed_keys and line_y.kwargs['show_log'] is True
    assert 'scale' in overlay_y.managed_keys and overlay_y.kwargs['show_log'] is True

    for spec in (spec_x, line_x, spec_y, line_y):
        assert 'include_ref' not in spec.managed_keys
        assert not spec.kwargs.get('show_include_ref', False)
    for spec in (overlay_x, overlay_y):
        assert 'include_ref' in spec.managed_keys
        assert spec.kwargs.get('show_include_ref') is True

    # GraphSpectrum stays strictly linear even if options carry scale='log'
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    spec = make_spectrum({400: 10.0, 550: 250.0, 700: 50.0}, wl_range=range(380, 780))
    graph = GraphSpectrum(
        canvas,
        spectrum=spec,
        options={'y_axis': {'mode': 'auto', 'scale': 'log'}},
    )
    assert canvas.axis.get_yscale() == 'linear'
    assert graph.ylim == pytest.approx((0.0, 250.0 * XYGraph.Y_MARGIN))
    agg.draw()

    # X-Axis stays shared (preserving include_ref); Overlay Y-Axis is isolated from Line/Spectrum
    store = GraphOptionsStore()
    store.set(
        GraphType.OVERLAY,
        overlay_x,
        {'mode': 'auto', 'min': 0, 'max': 10000, 'include_ref': True},
    )
    store.set(
        GraphType.OVERLAY,
        overlay_y,
        {'mode': 'fixed', 'min': 0.0, 'max': 2.5, 'include_ref': True, 'scale': 'linear'},
    )
    assert store.get(GraphType.LINE, line_x) == {'mode': 'auto', 'min': 0, 'max': 10000}
    assert store.get(GraphType.LINE, line_y) == {
        'mode': 'auto',
        'min': 0.0,
        'max': 65535.0,
        'scale': 'linear',
    }
    store.set(GraphType.LINE, line_x, {'mode': 'fixed', 'min': 350, 'max': 800})
    store.set(
        GraphType.LINE,
        line_y,
        {'mode': 'fixed', 'min': 1.0, 'max': 1000.0, 'scale': 'log'},
    )
    assert store.get(GraphType.SPECTRUM, spec_x) == {'mode': 'fixed', 'min': 350, 'max': 800}
    assert store.get(GraphType.SPECTRUM, spec_y) == {
        'mode': 'fixed',
        'min': 1.0,
        'max': 1000.0,
    }
    store.set(GraphType.SPECTRUM, spec_x, {'mode': 'auto', 'min': 350, 'max': 800})
    store.set(GraphType.SPECTRUM, spec_y, {'mode': 'fixed', 'min': 0.0, 'max': 500.0})
    assert store.get(GraphType.OVERLAY, overlay_x) == {
        'mode': 'auto',
        'min': 350,
        'max': 800,
        'include_ref': True,
    }
    assert store.get(GraphType.OVERLAY, overlay_y) == {
        'mode': 'fixed',
        'min': 0.0,
        'max': 2.5,
        'include_ref': True,
        'scale': 'linear',
    }
    assert store.get(GraphType.LINE, line_y) == {
        'mode': 'fixed',
        'min': 0.0,
        'max': 500.0,
        'scale': 'log',
    }


@pytest.mark.parametrize(
    ('locus_cls', 'x_name', 'y_name'),
    [(GraphCIE1931, 'x', 'y'), (GraphCIE1960UCS, 'u', 'v'), (GraphCIE1976UCS, "u'", "v'")],
)
def test_locus_graph_optional_coordinate_legend(monkeypatch, locus_cls, x_name, y_name):
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    graph = locus_cls(canvas)
    assert canvas.axis.get_legend() is None

    legend_calls = []
    orig_legend = canvas.axis.legend
    monkeypatch.setattr(
        canvas.axis, 'legend',
        lambda *a, **kw: (legend_calls.append(a), orig_legend(*a, **kw))[1],
    )
    spec1 = make_spectrum({wl: 100.0 for wl in range(380, 781, 10)}, name='flat')
    spec2 = make_spectrum(
        {wl: (200.0 if wl < 550 else 50.0) for wl in range(380, 781, 10)}, name='cool'
    )
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph.update(spec1)
        pt1 = graph._compute_locus_point(spec1)
        assert graph._point.get_linestyle() == 'None'
        assert len(legend_calls) == 1
        assert graph._legend.get_zorder() == 15
        assert graph._legend.get_in_layout() is False
        assert [t.get_text() for t in graph._legend.get_texts()] == [
            f'{x_name}={pt1[0]:.4f}, {y_name}={pt1[1]:.4f}'
        ]
        agg.draw()

        graph.update(spec2)
        pt2 = graph._compute_locus_point(spec2)
        assert len(legend_calls) == 1  # updated in place without recreating Legend
        assert [t.get_text() for t in graph._legend.get_texts()] == [
            f'{x_name}={pt2[0]:.4f}, {y_name}={pt2[1]:.4f}'
        ]
        assert graph.apply_options('display', {'show_legend': False}) == OptionApplyResult(
            redraw=True
        )
        assert canvas.axis.get_legend() is None
        assert graph.apply_options('display', {'show_legend': False}) == OptionApplyResult()
        assert graph.apply_options('display', {'show_legend': True}) == OptionApplyResult(
            redraw=True
        )
        assert canvas.axis.get_legend() is not None
        agg.draw()

        graph.update(None, [])
        assert canvas.axis.get_legend() is None
        graph.update(spec1)
        assert canvas.axis.get_legend() is not None
        graph.destroy()
        assert canvas.axis.get_legend() is None


@pytest.mark.parametrize('locus_cls', [GraphCIE1931, GraphCIE1960UCS, GraphCIE1976UCS])
def test_locus_graph_toggle_bb_locus_and_isotherms(locus_cls):
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    graph = locus_cls(canvas)

    assert len(graph._bb_locus_artists) == 1
    assert len(graph._isotherm_artists) == 14
    assert all(a.get_visible() for a in graph._bb_locus_artists)
    assert all(a.get_visible() for a in graph._isotherm_artists)

    # Horseshoe outline collections and wavelength labels stay visible throughout
    planckian_set = set(graph._bb_locus_artists) | set(graph._isotherm_artists)
    bg_collections = [c for c in canvas.axis.collections if c not in planckian_set]
    bg_texts = [t for t in canvas.axis.texts if t not in planckian_set]
    assert len(bg_collections) >= 2
    assert len(bg_texts) > 0

    # Hide BB locus only
    assert graph.apply_options(
        'display', {'show_bb_locus': False, 'show_isotherms': True}
    ) == OptionApplyResult(redraw=True)
    assert all(not a.get_visible() for a in graph._bb_locus_artists)
    assert all(a.get_visible() for a in graph._isotherm_artists)
    assert all(c.get_visible() for c in bg_collections)
    assert all(t.get_visible() for t in bg_texts)
    assert graph.apply_options(
        'display', {'show_bb_locus': False, 'show_isotherms': True}
    ) == OptionApplyResult()

    # Hide isotherms only
    assert graph.apply_options(
        'display', {'show_bb_locus': False, 'show_isotherms': False}
    ) == OptionApplyResult(redraw=True)
    assert all(not a.get_visible() for a in graph._isotherm_artists)
    assert all(c.get_visible() for c in bg_collections)
    assert all(t.get_visible() for t in bg_texts)
    assert graph.apply_options(
        'display', {'show_bb_locus': False, 'show_isotherms': False}
    ) == OptionApplyResult()

    # Restore both and draw cleanly
    assert graph.apply_options(
        'display', {'show_bb_locus': True, 'show_isotherms': True}
    ) == OptionApplyResult(redraw=True)
    assert all(a.get_visible() for a in graph._bb_locus_artists)
    assert all(a.get_visible() for a in graph._isotherm_artists)
    agg.draw()

    # Initial options with both False hide immediately on construction
    canvas2 = make_canvas()
    graph2 = locus_cls(
        canvas2,
        options={'display': {'show_bb_locus': False, 'show_isotherms': False}},
    )
    assert all(not a.get_visible() for a in graph2._bb_locus_artists)
    assert all(not a.get_visible() for a in graph2._isotherm_artists)


@pytest.mark.parametrize('locus_cls', [GraphCIE1931, GraphCIE1960UCS, GraphCIE1976UCS])
def test_locus_graph_handles_adversarial_spectra_and_mixed_shadows(locus_cls):
    adversarial = [
        make_spectrum({280: -0.00032, 281: -0.00044, 282: 0.00028}, name='uv-neg'),
        make_spectrum({330: 0.07, 331: 0.073}, name='uv-only'),
        make_spectrum({400: 0.1, 550: 1.0, 700: 0.2}, name='coarse'),
        make_spectrum({400: -10.0, 500: -5.0, 600: -1.0}, name='all-neg'),
        make_spectrum({400: 0.0, 500: 0.0, 600: 0.0}, name='all-zero'),
    ]
    canvas = make_canvas()
    graph = locus_cls(
        canvas,
        options={
            'display': {'show_shadows': True},
            'gamut': {'show_hull': True, 'white_mix': True},
        },
    )
    try:
        for spec in adversarial:
            graph.update(spec, [])
            assert graph._compute_locus_point(spec) is None
            assert graph._current_point is None
            assert graph._notice_text is not None and graph._notice_text.get_visible() is True
            assert 'Chromaticity unavailable' in graph._notice_text.get_text()
            assert spec.graph_title() in canvas.axis.get_title()

        # Valid visible spectrum alongside UV-only and all-negative shadows + UV-only reference
        valid = make_spectrum({wl: 1.0 for wl in range(380, 781, 10)}, name='valid')
        uv_ref = CapturedSpectrum(spectrum=adversarial[1], visible=True)
        neg_item = CapturedSpectrum(spectrum=adversarial[3], visible=True)
        graph.update(valid, [uv_ref, neg_item], reference=uv_ref)
        assert graph._current_point is not None
        assert all(math.isfinite(coord) for coord in graph._current_point)
        assert graph._notice_text.get_visible() is False
    finally:
        graph.destroy()


def test_xy_graphs_include_ref_scoped_to_overlay_for_x_and_y():
    cur = make_spectrum({350: 10.0, 550: 100.0, 800: 40.0}, name='cur')
    hidden_ref = CapturedSpectrum(
        spectrum=make_spectrum({250: 20.0, 550: 400.0, 1000: 80.0}, name='ref'),
        visible=False,
    )
    visible_ref = CapturedSpectrum(
        spectrum=make_spectrum({280: 15.0, 550: 300.0, 950: 50.0}, name='vref'),
        visible=True,
    )
    unrelated_wide = CapturedSpectrum(
        spectrum=make_spectrum({200: 5.0, 550: 900.0, 1200: 10.0}, name='wide'),
        visible=True,
    )

    # Line and Spectrum ignore include_ref=True on both construction and apply_options
    for graph_cls in (GraphLine, GraphSpectrum):
        canvas = make_canvas()
        graph = graph_cls(
            canvas,
            options={
                'x_axis': {'mode': 'auto', 'include_ref': True},
                'y_axis': {'mode': 'auto', 'include_ref': True},
            },
        )
        graph.update(cur, [], reference=hidden_ref)
        assert graph.xlim == (350, 800)
        assert graph.ylim == pytest.approx((0.0, 100.0 * XYGraph.Y_MARGIN))

        graph.apply_options('x_axis', {'mode': 'auto', 'include_ref': True})
        graph.apply_options('y_axis', {'mode': 'auto', 'include_ref': True})
        assert graph.xlim == (350, 800)
        assert graph.ylim == pytest.approx((0.0, 100.0 * XYGraph.Y_MARGIN))
        graph.destroy()

    # Overlay honors include_ref on both X and Y for hidden and visible references
    canvas = make_canvas()
    overlay = GraphOverlay(canvas)
    overlay.update(cur, [unrelated_wide], reference=hidden_ref)
    assert overlay.xlim == (350, 800)
    assert overlay.ylim == pytest.approx((0.0, 100.0 * XYGraph.Y_MARGIN))

    assert overlay.apply_options('x_axis', {'mode': 'auto', 'include_ref': True}) == (
        OptionApplyResult(redraw=True, xlim_changed=True, reset_zoom=True)
    )
    assert overlay.xlim == (250, 1000)
    assert canvas.axis.get_xlim() == pytest.approx((250, 1000))
    assert overlay.ylim == pytest.approx((0.0, 100.0 * XYGraph.Y_MARGIN))

    assert overlay.apply_options('y_axis', {'mode': 'auto', 'include_ref': True}) == (
        OptionApplyResult(redraw=True)
    )
    assert overlay.ylim == pytest.approx((0.0, 400.0 * XYGraph.Y_MARGIN))

    # Visible reference also expands bounds without pulling in unrelated_wide
    overlay.update(cur, [visible_ref, unrelated_wide], reference=visible_ref)
    assert overlay.xlim == (280, 950)
    assert overlay.ylim == pytest.approx((0.0, 300.0 * XYGraph.Y_MARGIN))

    # Clearing reference or disabling include_ref restores current-only bounds
    overlay.update(cur, [visible_ref, unrelated_wide], reference=None)
    assert overlay.xlim == (350, 800)
    assert overlay.ylim == pytest.approx((0.0, 100.0 * XYGraph.Y_MARGIN))

    overlay.update(cur, [unrelated_wide], reference=hidden_ref)
    assert overlay.apply_options('x_axis', {'mode': 'auto', 'include_ref': False}) == (
        OptionApplyResult(redraw=True, xlim_changed=True, reset_zoom=True)
    )
    assert overlay.apply_options('y_axis', {'mode': 'auto', 'include_ref': False}) == (
        OptionApplyResult(redraw=True)
    )
    assert overlay.xlim == (350, 800)
    assert overlay.ylim == pytest.approx((0.0, 100.0 * XYGraph.Y_MARGIN))

    # In Match @ λ mode where a reference scales to empty, X +Ref still includes ref span
    short_ref = CapturedSpectrum(
        spectrum=make_spectrum({250: 10.0, 550: 0.0, 700: 10.0}, name='short_ref'),
        visible=False,
    )
    overlay.update(cur, [unrelated_wide], reference=short_ref)
    overlay.apply_options('reference_scale', {'mode': 'match', 'wavelength': 600})
    overlay.apply_options('x_axis', {'mode': 'auto', 'include_ref': True})
    assert overlay.xlim == (250, 800)
    overlay.destroy()


def test_graph_overlay_title_reports_exposure_times():
    from dataclasses import replace  # pylint: disable=import-outside-toplevel

    def _item(name: str, time_ms):
        spec = replace(make_spectrum({400: 10.0, 550: 100.0}, name=name), time=time_ms)
        return CapturedSpectrum(spectrum=spec, visible=True)

    canvas = make_canvas()
    graph = GraphOverlay(canvas)

    # Single common exposure
    s1, s2, s3 = _item('a', 30.0), _item('b', 30.0), _item('c', 30)
    graph.update(s1.spectrum, [s2, s3], current_item=s1)
    assert canvas.axis.get_title() == 'Overlay (3 spectra, 30.0 ms)'

    # Sub-0.1 ms common exposure preserves precision instead of rounding to 0.0 ms
    sub1, sub2 = _item('s1', 0.05), _item('s2', 0.05)
    graph.update(sub1.spectrum, [sub2], current_item=sub1)
    assert canvas.axis.get_title() == 'Overlay (2 spectra, 0.05 ms)'

    # Mixed numeric exposures
    m1, m2 = _item('m1', 10.0), _item('m2', 30.0)
    graph.update(m1.spectrum, [m2], current_item=m1)
    assert canvas.axis.get_title() == 'Overlay (2 spectra, mixed exposures)'

    # Mix of known exposure and None -> mixed exposures
    n1, n2 = _item('n1', 10.0), _item('n2', None)
    graph.update(n1.spectrum, [n2], current_item=n1)
    assert canvas.axis.get_title() == 'Overlay (2 spectra, mixed exposures)'

    # All None -> omit exposure
    z1, z2 = _item('z1', None), _item('z2', None)
    graph.update(z1.spectrum, [z2], current_item=z1)
    assert canvas.axis.get_title() == 'Overlay (2 spectra)'


def test_graph_overlay_short_window_no_collapse_and_adaptive_legend():
    from matplotlib.backend_bases import ResizeEvent  # pylint: disable=import-outside-toplevel
    from matplotlib.figure import Figure  # pylint: disable=import-outside-toplevel

    dpi = 138
    fig = Figure(figsize=(8.0, 250 / dpi), dpi=dpi)
    ax = fig.add_subplot(111)
    canvas = FigureCanvasAgg(fig)
    fig.set_layout_engine('compressed')

    items = [
        CapturedSpectrum(
            spectrum=make_spectrum(
                {wl: float(10 + idx) for wl in range(380, 781, 20)},
                name=f'Spectrum {idx} long name',
            ),
            visible=True,
        )
        for idx in range(17)
    ]

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph = GraphOverlay(canvas)
        assert graph._resize_cid is not None
        graph.update(items[0].spectrum, items[1:], current_item=items[0], reference=items[1])
        canvas.draw()

        assert graph._legend is not None
        assert graph._legend.get_in_layout() is False
        assert ax.bbox.height > 120.0
        leg_bbox = graph._legend.get_window_extent(canvas.get_renderer())
        assert leg_bbox.y0 >= ax.bbox.y0 - 2.0
        texts = [t.get_text() for t in graph._legend.get_texts()]
        assert 2 <= len(texts) < GraphOverlay.MAX_LEGEND_ITEMS + 1
        assert texts[0] == 'Spectrum 0 long name'
        assert texts[1] == 'Spectrum 1 long name [ref]'
        assert texts[-1] == f'+ {len(items) - (len(texts) - 1)} more'

        # Ultra-short figure hides legend cleanly without collapsing or warning
        fig.set_size_inches(8.0, 160 / dpi, forward=False)
        ResizeEvent('resize_event', canvas)._process()
        canvas.draw()
        assert graph._legend is None
        assert ax.bbox.height > 0.0

        # Enlarging figure restores full MAX_LEGEND_ITEMS + '+ 7 more'
        fig.set_size_inches(8.0, 600 / dpi, forward=False)
        ResizeEvent('resize_event', canvas)._process()
        canvas.draw()
        assert graph._legend is not None
        full_texts = [t.get_text() for t in graph._legend.get_texts()]
        assert len(full_texts) == GraphOverlay.MAX_LEGEND_ITEMS + 1
        assert full_texts[-1] == '+ 7 more'

        graph.destroy()
        assert graph._resize_cid is None


def test_graph_overlay_auto_and_global_xlim():
    canvas = make_canvas()
    graph = GraphOverlay(canvas)
    cur = CapturedSpectrum(
        spectrum=Spectrum(
            status=ExposureStatus.NORMAL,
            exposure=ExposureMode.MANUAL,
            time=10.0,
            spd={350: 10.0, 550: 100.0, 800: 20.0},
            wavelength_range=range(350, 800),
            wavelengths_raw=[349.5, 550.0, 800.5],
            spd_raw=[10.0, 100.0, 20.0],
            ts=datetime(2026, 1, 1, 12, 0, 0),
            name='cur',
            y_axis='Counts',
            device='fake',
            meta={},
        ),
        visible=True,
    )
    wide = CapturedSpectrum(
        spectrum=Spectrum(
            status=ExposureStatus.NORMAL,
            exposure=ExposureMode.MANUAL,
            time=10.0,
            spd={250: 5.0, 550: 200.0, 950: 40.0, 1050: 15.0},
            wavelength_range=range(250, 1050),
            wavelengths_raw=[249.25, 550.0, 950.0, 1051.75],
            spd_raw=[5.0, 200.0, 40.0, 15.0],
            ts=datetime(2026, 1, 1, 12, 0, 0),
            name='wide',
            y_axis='Counts',
            device='fake',
            meta={},
        ),
        visible=True,
    )
    mid = CapturedSpectrum(
        spectrum=make_spectrum({400: 20.0, 550: 120.0, 700: 30.0}, name='mid'),
        visible=True,
    )
    wide_ref = CapturedSpectrum(
        spectrum=make_spectrum({250: 10.0, 550: 150.0, 950: 50.0, 1050: 10.0}, name='wref'),
        visible=False,
    )
    empty_cur = CapturedSpectrum(
        spectrum=make_spectrum({}, name='empty'),
        visible=True,
    )

    # Default auto mode tracks current spectrum, not global min/max of visible spectra
    graph.update(cur.spectrum, [wide, mid], current_item=cur)
    assert graph.xlim == (350, 800)
    assert canvas.axis.get_xlim() == pytest.approx((350, 800))

    # Switching current item updates auto xlim in both directions
    graph.update(wide.spectrum, [cur, mid], current_item=wide)
    assert graph.xlim == (250, 1050)
    assert canvas.axis.get_xlim() == pytest.approx((250, 1050))
    graph.update(cur.spectrum, [wide, mid], current_item=cur)
    assert graph.xlim == (350, 800)
    assert canvas.axis.get_xlim() == pytest.approx((350, 800))

    # Global mode spans all visible spectra; auto restores current range
    assert graph.apply_options('x_axis', {'mode': 'global'}) == OptionApplyResult(
        redraw=True, xlim_changed=True, reset_zoom=True
    )
    assert graph.xlim == (250, 1050)
    assert canvas.axis.get_xlim() == pytest.approx((250, 1050))

    assert graph.apply_options('x_axis', {'mode': 'auto'}) == OptionApplyResult(
        redraw=True, xlim_changed=True, reset_zoom=True
    )
    assert graph.xlim == (350, 800)
    assert canvas.axis.get_xlim() == pytest.approx((350, 800))

    # Vis and fixed modes remain exact
    assert graph.apply_options('x_axis', {'mode': 'vis'}) == OptionApplyResult(
        redraw=True, xlim_changed=True, reset_zoom=True
    )
    assert graph.xlim == (380, 780)
    assert graph.apply_options(
        'x_axis', {'mode': 'fixed', 'min': 420, 'max': 650}
    ) == OptionApplyResult(redraw=True, xlim_changed=True, reset_zoom=True)
    assert graph.xlim == (420, 650)

    # Raw mode uses raw bounds of current in auto vs union in global
    graph.apply_options('x_axis', {'mode': 'auto'})
    assert graph.apply_options('display', {'raw_data': True}) == OptionApplyResult(
        redraw=True, xlim_changed=True
    )
    assert graph.xlim == pytest.approx((349.5, 800.5))
    graph.apply_options('x_axis', {'mode': 'global'})
    assert graph.xlim == pytest.approx((249.25, 1051.75))
    graph.apply_options('display', {'raw_data': False})
    graph.apply_options('x_axis', {'mode': 'auto'})

    # Match @ 950 nm scales current to empty, yet auto X stays anchored to current (350..800)
    graph.update(cur.spectrum, [wide, mid], current_item=cur, reference=wide_ref)
    assert graph.apply_options('reference_scale', {'mode': 'match', 'wavelength': 950}) == (
        OptionApplyResult(redraw=True)
    )
    assert graph.xlim == (350, 800)
    graph.apply_options('reference_scale', {'mode': 'none', 'wavelength': 550})

    # Empty current alongside a visible spectrum falls back to the visible spectrum's bounds
    graph.update(empty_cur.spectrum, [wide], current_item=empty_cur)
    assert graph.xlim == (250, 1050)
    assert canvas.axis.get_xlim() == pytest.approx((250, 1050))
    graph.destroy()


@pytest.mark.parametrize('graph_cls', [GraphLine, GraphSpectrum, GraphOverlay])
def test_xy_graph_xlabel_reflects_raw_mode(graph_cls):
    spec = make_spectrum({400: 10.0, 550: 100.0, 700: 20.0}, name='s1')

    # Default initialization (empty and with spectrum) shows 1 nm grid label
    canvas = make_canvas()
    graph = graph_cls(canvas)
    assert canvas.axis.get_xlabel() == XYGraph.DEFAULT_XLABEL
    graph.update(spec, [])
    assert canvas.axis.get_xlabel() == XYGraph.DEFAULT_XLABEL

    # Toggling raw_data updates xlabel immediately and restores on revert
    res = graph.apply_options('display', {'raw_data': True})
    assert res.redraw is True
    assert canvas.axis.get_xlabel() == XYGraph.RAW_XLABEL
    res = graph.apply_options('display', {'raw_data': False})
    assert res.redraw is True
    assert canvas.axis.get_xlabel() == XYGraph.DEFAULT_XLABEL

    # Clearing to empty state and toggling while empty keeps xlabel synced
    graph.update(None, [])
    assert canvas.axis.get_xlabel() == XYGraph.DEFAULT_XLABEL
    graph.apply_options('display', {'raw_data': True})
    assert canvas.axis.get_xlabel() == XYGraph.RAW_XLABEL
    graph.apply_options('display', {'raw_data': False})
    assert canvas.axis.get_xlabel() == XYGraph.DEFAULT_XLABEL
    graph.destroy()

    # Constructing directly with raw_data=True starts with RAW_XLABEL
    raw_canvas = make_canvas()
    raw_graph = graph_cls(raw_canvas, spec, options={'display': {'raw_data': True}})
    assert raw_canvas.axis.get_xlabel() == XYGraph.RAW_XLABEL
    raw_graph.destroy()


def _gridline_props(axis, which: str) -> tuple[bool, str, str, float, float]:
    lines = axis.get_xgridlines() if which == 'x' else axis.get_ygridlines()
    assert lines
    line = lines[0]
    return (
        bool(line.get_visible()),
        str(line.get_color()).lower(),
        str(line.get_linestyle()),
        float(line.get_linewidth()),
        float(line.get_alpha()),
    )


@pytest.mark.parametrize('target_cls', [GraphLine, GraphSpectrum, GraphOverlay])
@pytest.mark.parametrize(
    'source_cls,source_opts',
    [
        (GraphCRI, None),
        (GraphCES, {'ces': {'mode': 'bars'}}),
    ],
)
def test_xy_grid_style_not_polluted_after_bar_charts(target_cls, source_cls, source_opts):
    from tobes_ui.app_settings import (  # pylint: disable=import-outside-toplevel
        DEFAULT_GRID_ALPHA,
        DEFAULT_GRID_COLOR,
        DEFAULT_GRID_STYLE,
        DEFAULT_GRID_WIDTH,
    )

    spec = make_spectrum({wl: 100.0 for wl in range(380, 781)}, name='flat')
    canvas = make_canvas()
    src = source_cls(canvas, spec, options=source_opts)
    src.destroy()

    expected = (
        True,
        DEFAULT_GRID_COLOR,
        DEFAULT_GRID_STYLE,
        DEFAULT_GRID_WIDTH,
        DEFAULT_GRID_ALPHA,
    )
    target = target_cls(canvas, spec)
    try:
        assert _gridline_props(canvas.axis, 'x') == pytest.approx(expected)
        assert _gridline_props(canvas.axis, 'y') == pytest.approx(expected)
    finally:
        target.destroy()


def test_custom_grid_style_isolated_across_cri_switch_and_live_updates():
    import matplotlib as mpl  # pylint: disable=import-outside-toplevel
    from tobes_ui.app_settings import AppSettings  # pylint: disable=import-outside-toplevel

    spec = make_spectrum({wl: 100.0 for wl in range(380, 781)}, name='flat')
    custom = AppSettings(grid_color='#cc0000', grid_style=':', grid_alpha=0.7, grid_width=0.5)
    canvas = make_canvas()

    line_graph = GraphLine(canvas, spec, app_settings=custom)
    expected_custom = (True, '#cc0000', ':', 0.5, 0.7)
    assert _gridline_props(canvas.axis, 'x') == pytest.approx(expected_custom)
    assert _gridline_props(canvas.axis, 'y') == pytest.approx(expected_custom)
    line_graph.destroy()

    cri = GraphCRI(canvas, spec, app_settings=custom)
    expected_cri_y = (True, str(mpl.rcParams['grid.color']).lower(), '--', 0.6, 0.35)
    assert _gridline_props(canvas.axis, 'y') == pytest.approx(expected_cri_y)
    cri.destroy()

    line_again = GraphLine(canvas, spec, app_settings=custom)
    try:
        assert _gridline_props(canvas.axis, 'x') == pytest.approx(expected_custom)
        assert _gridline_props(canvas.axis, 'y') == pytest.approx(expected_custom)

        # Unchanged settings report no redraw needed
        assert line_again.apply_app_settings(custom) is False

        # Live hide via grid_alpha=0.0
        hidden = AppSettings(grid_color='#cc0000', grid_style=':', grid_alpha=0.0, grid_width=0.5)
        assert line_again.apply_app_settings(hidden) is True
        assert _gridline_props(canvas.axis, 'x')[0] is False
        assert _gridline_props(canvas.axis, 'y')[0] is False

        # Live re-show with new color/style/alpha/width
        updated = AppSettings(
            grid_color='#114488', grid_style='-.', grid_alpha=0.55, grid_width=2.0
        )
        assert line_again.apply_app_settings(updated) is True
        expected_updated = (True, '#114488', '-.', 2.0, 0.55)
        assert _gridline_props(canvas.axis, 'x') == pytest.approx(expected_updated)
        assert _gridline_props(canvas.axis, 'y') == pytest.approx(expected_updated)

        # Width-only live update triggers redraw and updates x/y gridlines
        wider = AppSettings.from_dict({**updated.to_dict(), 'grid_width': 3.0})
        assert line_again.apply_app_settings(wider) is True
        expected_wider = (True, '#114488', '-.', 3.0, 0.55)
        assert _gridline_props(canvas.axis, 'x') == pytest.approx(expected_wider)
        assert _gridline_props(canvas.axis, 'y') == pytest.approx(expected_wider)
    finally:
        line_again.destroy()


def _make_dark_fixture():
    wls = list(range(380, 781, 10))
    dark_item = CapturedSpectrum(
        spectrum=make_spectrum({wl: 10.0 for wl in wls}, name='Dark'), visible=True
    )
    ref_item = CapturedSpectrum(
        spectrum=make_spectrum({wl: 110.0 for wl in wls}, name='Ref'), visible=True
    )
    sig_spd = {wl: (50.0 if wl < 550 else 210.0) for wl in wls}
    sig_item = CapturedSpectrum(spectrum=make_spectrum(sig_spd, name='Sig'), visible=True)
    return wls, dark_item, ref_item, sig_item


def test_dark_subtraction_xy_and_overlay():
    _wls, dark_item, ref_item, sig_item = _make_dark_fixture()

    # GraphLine & GraphSpectrum subtract dark; current == dark is not subtracted from itself
    for cls in (GraphLine, GraphSpectrum):
        canvas = make_canvas()
        graph = cls(canvas, sig_item.spectrum, current_item=sig_item, dark=dark_item)
        assert list(graph._line.get_ydata())[0] == pytest.approx(40.0)
        assert list(graph._line.get_ydata())[-1] == pytest.approx(200.0)
        graph.update(dark_item.spectrum, [], current_item=dark_item, dark=dark_item)
        assert list(graph._line.get_ydata())[0] == pytest.approx(10.0)
        graph.update(sig_item.spectrum, [], current_item=sig_item, dark=dark_item)
        res = graph.apply_options('display', {'raw_data': False, 'subtract_dark': False})
        assert res.redraw is True
        assert list(graph._line.get_ydata())[0] == pytest.approx(50.0)
        graph.destroy()

    # GraphOverlay subtracts dark from every visible curve & ref; non-current Dark is omitted
    # while subtract_dark=True and reappears tagged [dark] when subtract_dark=False
    canvas = make_canvas()
    ovl = GraphOverlay(
        canvas,
        sig_item.spectrum,
        [ref_item, dark_item],
        options={'reference_scale': {'mode': 'ratio', 'wavelength': 550}},
        current_item=sig_item,
        reference=ref_item,
        dark=dark_item,
    )
    sig_y = list(ovl._line_pool.get(sig_item.uid).artist.get_ydata())
    assert sig_y[0] == pytest.approx(0.4)  # (50 - 10) / (110 - 10)
    assert sig_y[-1] == pytest.approx(2.0)  # (210 - 10) / (110 - 10)
    assert ovl._line_pool.get(dark_item.uid) is None
    ovl.apply_options(
        'display', {'raw_data': False, 'show_legend': True, 'subtract_dark': False}
    )
    assert list(ovl._line_pool.get(sig_item.uid).artist.get_ydata())[0] == pytest.approx(
        50.0 / 110.0
    )
    dark_entry = ovl._line_pool.get(dark_item.uid)
    assert dark_entry is not None
    assert ovl._format_legend_label(dark_entry) == 'Dark [dark]'
    assert list(dark_entry.artist.get_ydata())[0] == pytest.approx(10.0 / 110.0)

    # Selecting Dark as current with subtract_dark=True suspends transforms
    ovl.apply_options(
        'display', {'raw_data': False, 'show_legend': True, 'subtract_dark': True}
    )
    ovl.update(
        dark_item.spectrum, [sig_item], current_item=dark_item, reference=None, dark=dark_item
    )
    assert ovl._scaling_active is False
    assert ovl._ratio_guide.get_visible() is False
    assert canvas.axis.get_ylabel() == 'Counts (inspecting dark)'
    assert list(ovl._line_pool.get(dark_item.uid).artist.get_ydata())[0] == pytest.approx(10.0)
    assert list(ovl._line_pool.get(sig_item.uid).artist.get_ydata())[0] == pytest.approx(50.0)
    ovl.apply_options('reference_scale', {'mode': 'none', 'wavelength': 550})
    assert canvas.axis.get_ylabel() == 'Counts (inspecting dark)'
    assert list(ovl._line_pool.get(sig_item.uid).artist.get_ydata())[0] == pytest.approx(50.0)
    ovl.destroy()


def test_dark_subtraction_colorimetry_graphs():
    from tobes_ui.graphs import GraphTM3018  # pylint: disable=import-outside-toplevel

    wls, dark_item, _ref_item, _sig_item = _make_dark_fixture()
    warm_item = CapturedSpectrum(
        spectrum=make_spectrum({wl: 100.0 + 0.5 * (wl - 380) for wl in wls}, name='Warm'),
        visible=True,
    )
    for cls in (GraphCIE1931, GraphCRI, GraphTM3018, GraphCES):
        graph = cls(make_canvas(), warm_item.spectrum, current_item=warm_item, dark=dark_item)
        assert graph._last_data[0].spd[380] == pytest.approx(90.0)
        opts = dict(graph._options.get('display', {}))
        opts['subtract_dark'] = False
        assert graph.apply_options('display', opts).redraw is True
        assert graph._last_data[0].spd[380] == pytest.approx(100.0)
        opts['subtract_dark'] = True
        graph.apply_options('display', opts)
        graph.update(dark_item.spectrum, [], current_item=dark_item, dark=dark_item)
        assert graph._last_data[0].spd[380] == pytest.approx(10.0)
        graph.destroy()


def test_overlay_transform_modes_guides_and_dark_absorbance():
    import numpy as np  # pylint: disable=import-outside-toplevel

    wls = [400, 500, 600]
    dark = CapturedSpectrum(spectrum=make_spectrum({w: 10.0 for w in wls}, name='D'), visible=False)
    ref = CapturedSpectrum(spectrum=make_spectrum({w: 110.0 for w in wls}, name='R'), visible=True)
    sig = CapturedSpectrum(
        spectrum=make_spectrum({400: 110.0, 500: 20.0, 600: 210.0}, name='S'), visible=True
    )
    canvas = make_canvas()
    ovl = GraphOverlay(canvas, sig.spectrum, [ref], current_item=sig, reference=ref, dark=dark)
    try:
        # Absorbance (OD) with Dark: (110-10)/(110-10)=1 -> 0, (20-10)/100=0.1 -> 1.0
        ovl.apply_options('reference_scale', {'mode': 'absorbance', 'wavelength': 550, 'delta': 0})
        y_od = list(ovl._line_pool.get(sig.uid).artist.get_ydata())
        assert y_od == pytest.approx([0.0, 1.0, -np.log10(2.0)])
        assert canvas.axis.get_ylabel() == 'Absorbance (OD)'
        assert ovl._ratio_guide.get_visible() is True
        assert list(ovl._ratio_guide.get_ydata()) == pytest.approx([0.0, 0.0])
        assert ovl._match_band.get_visible() is False

        # Difference (I - ref) + symlog Y renders cleanly under -W error
        ovl.apply_options('y_axis', {'mode': 'auto', 'min': 0.0, 'max': 100.0, 'scale': 'log'})
        ovl.apply_options('reference_scale', {'mode': 'difference', 'wavelength': 550, 'delta': 0})
        assert list(ovl._line_pool.get(sig.uid).artist.get_ydata()) == pytest.approx(
            [0.0, -90.0, 100.0]
        )
        assert canvas.axis.get_ylabel() == 'Counts (I − ref)'
        assert list(ovl._ratio_guide.get_ydata()) == pytest.approx([0.0, 0.0])
        assert canvas.axis.get_yscale() == 'symlog'
        ovl.apply_options('y_axis', {'mode': 'auto', 'min': 0.0, 'max': 100.0, 'scale': 'linear'})

        # Peak normalization works without reference and places guide at y = 1.0
        ovl.update(sig.spectrum, [], current_item=sig, reference=None, dark=None)
        ovl.apply_options('reference_scale', {'mode': 'peak', 'wavelength': 550, 'delta': 0})
        assert list(ovl._line_pool.get(sig.uid).artist.get_ydata())[-1] == pytest.approx(1.0)
        assert canvas.axis.get_ylabel() == 'Normalized intensity (peak = 1)'
        assert ovl._ratio_guide.get_visible() is True
        assert list(ovl._ratio_guide.get_ydata()) == pytest.approx([1.0, 1.0])

        # Area normalization integrates to 1.0 and hides horizontal guide
        ovl.apply_options('reference_scale', {'mode': 'area', 'wavelength': 550, 'delta': 0})
        area_line = ovl._line_pool.get(sig.uid).artist
        assert float(np.trapezoid(area_line.get_ydata(), area_line.get_xdata())) == pytest.approx(
            1.0
        )
        assert canvas.axis.get_ylabel() == 'Normalized intensity (area = 1, nm⁻¹)'
        assert ovl._ratio_guide.get_visible() is False

        # Match @ λ ± Δλ shows _match_band and updates ylabel with ±Δλ
        ovl.update(sig.spectrum, [ref], current_item=sig, reference=ref, dark=dark)
        ovl.apply_options('reference_scale', {'mode': 'match', 'wavelength': 500, 'delta': 10.0})
        assert ovl._match_guide.get_visible() is True
        assert ovl._match_band.get_visible() is True
        assert ovl._match_band.get_x() == pytest.approx(490.0)
        assert ovl._match_band.get_width() == pytest.approx(20.0)
        assert canvas.axis.get_ylabel() == 'Counts (matched @ 500±10 nm)'
        ovl.apply_options('reference_scale', {'mode': 'match', 'wavelength': 500, 'delta': 0.0})
        assert ovl._match_band.get_visible() is False
        assert canvas.axis.get_ylabel() == 'Counts (matched @ 500 nm)'
    finally:
        ovl.destroy()


def _make_daylight_like_spectrum(name: str, offset: float = 0.0) -> Spectrum:
    import numpy as np  # pylint: disable=import-outside-toplevel

    wls = range(380, 781)
    # Smooth broadband spectrum around ~5500 K so CIE/TM-30/CES/CRI all succeed cleanly.
    spd = {
        wl: max(
            1.0,
            100.0 * math.exp(-0.5 * ((wl - 560.0) / 170.0) ** 2)
            + 25.0 * (1.0 + 0.15 * math.sin((wl - 380.0) / 40.0))
            + offset,
        )
        for wl in wls
    }
    arr_wl = np.array(list(wls), dtype=float)
    arr_val = np.array([spd[wl] for wl in wls], dtype=float)
    return Spectrum(
        status=ExposureStatus.NORMAL,
        exposure=ExposureMode.MANUAL,
        time=10.0,
        spd=spd,
        wavelength_range=range(380, 781),
        wavelengths_raw=arr_wl.tolist(),
        spd_raw=arr_val.tolist(),
        ts=datetime(2026, 1, 1, 12, 0, 0),
        name=name,
        y_axis='Counts',
        device='fake',
        meta={},
    )


def _make_real_agg_canvas(figsize=(8.0, 5.0), dpi=100.0):
    from matplotlib.figure import Figure  # pylint: disable=import-outside-toplevel

    fig = Figure(figsize=figsize, dpi=dpi)
    fig.add_subplot(111)
    canvas = FigureCanvasAgg(fig)
    canvas.axis = fig.axes[0]
    return canvas


@pytest.mark.parametrize('graph_type', list(GraphType))
def test_all_graphs_show_dark_cue_and_reset_cleanly_on_clear(graph_type):
    graph_cls = graph_class_for_type(graph_type)
    canvas = _make_real_agg_canvas(figsize=(8.0, 5.0))
    dark_vals = {wl: 10.0 for wl in range(380, 781)}
    dark_spec = Spectrum(
        status=ExposureStatus.NORMAL,
        exposure=ExposureMode.MANUAL,
        time=10.0,
        spd=dark_vals,
        wavelength_range=range(380, 781),
        wavelengths_raw=list(dark_vals.keys()),
        spd_raw=list(dark_vals.values()),
        ts=datetime(2026, 1, 1, 12, 0, 0),
        name='Dark Frame',
        y_axis='Counts',
        device='fake',
        meta={},
    )
    sample = CapturedSpectrum(
        spectrum=_make_daylight_like_spectrum('Broadband Lamp', offset=10.0),
        visible=True,
    )
    dark_item = CapturedSpectrum(spectrum=dark_spec, visible=True)

    graph = graph_cls(
        canvas,
        sample.spectrum,
        additional_items=[sample, dark_item],
        current_item=sample,
        dark=dark_item,
    )
    try:
        title_dark = canvas.axis.get_title()
        assert '(−dark)' in title_dark

        # Disabling subtract_dark removes (−dark)
        graph.apply_options('display', {**graph._options.get('display', {}), 'subtract_dark': False})
        assert '−dark' not in canvas.axis.get_title()

        # Re-enabling subtract_dark restores (−dark)
        graph.apply_options('display', {**graph._options.get('display', {}), 'subtract_dark': True})
        assert '(−dark)' in canvas.axis.get_title()

        # Clearing dark removes (−dark)
        graph.update(
            sample.spectrum, [sample], current_item=sample, dark=None
        )
        assert '−dark' not in canvas.axis.get_title()

        # Viewing Dark itself never shows (−dark)
        graph.update(
            dark_item.spectrum, [sample, dark_item], current_item=dark_item, dark=dark_item
        )
        assert '−dark' not in canvas.axis.get_title()

        # _clear() resets to DEFAULT_TITLE and resize does not resurrect stale title
        graph.update(
            sample.spectrum, [sample, dark_item], current_item=sample, dark=dark_item
        )
        assert '(−dark)' in canvas.axis.get_title()
        graph._clear()
        expected_default = graph_cls.DEFAULT_TITLE
        assert canvas.axis.get_title() == expected_default
        graph._on_resize(None)
        assert canvas.axis.get_title() == expected_default
    finally:
        graph.destroy()


@pytest.mark.parametrize(
    'graph_type',
    [
        GraphType.LINE,
        GraphType.SPECTRUM,
        GraphType.CIE1931,
        GraphType.CIE1960UCS,
        GraphType.CIE1976UCS,
        GraphType.TM30,
        GraphType.CES,
        GraphType.CRI,
        GraphType.OVERLAY,
    ],
)
def test_all_graphs_fit_long_dark_title_without_clipping_on_narrow_figure(graph_type):
    graph_cls = graph_class_for_type(graph_type)
    canvas = _make_real_agg_canvas(figsize=(3.2, 2.5), dpi=100.0)
    canvas.draw()
    dark_vals = {wl: 10.0 for wl in range(380, 781)}
    dark_spec = Spectrum(
        status=ExposureStatus.NORMAL,
        exposure=ExposureMode.MANUAL,
        time=10.0,
        spd=dark_vals,
        wavelength_range=range(380, 781),
        wavelengths_raw=list(dark_vals.keys()),
        spd_raw=list(dark_vals.values()),
        ts=datetime(2026, 1, 1, 12, 0, 0),
        name='Dark Frame',
        y_axis='Counts',
        device='fake',
        meta={},
    )
    long_name = 'Extremely Long Laboratory Reference Light Source Measurement Calibration Run'
    sample = CapturedSpectrum(
        spectrum=_make_daylight_like_spectrum(long_name, offset=10.0),
        visible=True,
    )
    dark_item = CapturedSpectrum(spectrum=dark_spec, visible=True)

    graph = graph_cls(
        canvas,
        sample.spectrum,
        additional_items=[sample, dark_item],
        current_item=sample,
        dark=dark_item,
    )
    try:
        modes = ('swatches', 'bars') if graph_type is GraphType.CES else (None,)
        for ces_mode in modes:
            if ces_mode is not None:
                graph.apply_options('ces', {'mode': ces_mode})
            canvas.draw()
            graph._on_resize(None)
            canvas.draw()
            renderer = canvas.get_renderer()
            title_bb = canvas.axis.title.get_window_extent(renderer)
            fig_bb = canvas.figure.bbox
            assert title_bb.x0 >= fig_bb.x0 - 1.0, (graph_type, ces_mode, title_bb, fig_bb)
            assert title_bb.x1 <= fig_bb.x1 + 1.0, (graph_type, ces_mode, title_bb, fig_bb)
            assert '(−dark)' in canvas.axis.get_title(), (graph_type, ces_mode, canvas.axis.get_title())
            if graph_type is GraphType.CES:
                sub_bb = graph._artists.subtitle_text.get_window_extent(renderer)
                assert title_bb.y0 >= sub_bb.y1 - 1.0, (ces_mode, title_bb, sub_bb)
    finally:
        graph.destroy()


def test_tm30_incremental_update_preserves_dark_cue_and_resize_fit():
    canvas = _make_real_agg_canvas(figsize=(3.5, 2.8), dpi=100.0)
    canvas.draw()
    dark_vals = {wl: 10.0 for wl in range(380, 781)}
    dark_spec = Spectrum(
        status=ExposureStatus.NORMAL,
        exposure=ExposureMode.MANUAL,
        time=10.0,
        spd=dark_vals,
        wavelength_range=range(380, 781),
        wavelengths_raw=list(dark_vals.keys()),
        spd_raw=list(dark_vals.values()),
        ts=datetime(2026, 1, 1, 12, 0, 0),
        name='Dark',
        y_axis='Counts',
        device='fake',
        meta={},
    )
    first = CapturedSpectrum(
        spectrum=_make_daylight_like_spectrum('First Lamp', offset=10.0),
        visible=True,
    )
    second = CapturedSpectrum(
        spectrum=_make_daylight_like_spectrum(
            'Second Extremely Long Broadband Daylight Simulator Lamp', offset=20.0
        ),
        visible=True,
    )
    dark_item = CapturedSpectrum(spectrum=dark_spec, visible=True)

    graph = graph_class_for_type(GraphType.TM30)(
        canvas,
        first.spectrum,
        additional_items=[first, dark_item],
        current_item=first,
        dark=dark_item,
    )
    try:
        canvas.draw()
        # Triggers incremental CVG update path
        graph.update(
            second.spectrum, [second, dark_item], current_item=second, dark=dark_item
        )
        assert '(−dark)' in canvas.axis.get_title()
        canvas.draw()
        graph._on_resize(None)
        canvas.draw()
        renderer = canvas.get_renderer()
        title_bb = canvas.axis.title.get_window_extent(renderer)
        fig_bb = canvas.figure.bbox
        assert title_bb.x0 >= fig_bb.x0 - 1.0
        assert title_bb.x1 <= fig_bb.x1 + 1.0
        assert '(−dark)' in canvas.axis.get_title()
    finally:
        graph.destroy()


def _load_example_item(path: str) -> CapturedSpectrum:
    from tobes_ui.loader import Loader  # pylint: disable=import-outside-toplevel

    spec, _meta = Loader.load(path)
    return CapturedSpectrum(spectrum=spec, visible=True)


@pytest.mark.parametrize('graph_type', [GraphType.CIE1931, GraphType.CIE1960UCS, GraphType.CIE1976UCS])
def test_locus_graph_diagnoses_relco_dark_clipping_and_keeps_valid_shadows(graph_type):
    dark_item = _load_example_item('examples/cali-sample.json')
    candle = _load_example_item('examples/candle-330p.ohs')
    sun = _load_example_item('examples/sun-spectra-320.ohs')
    overcast = _load_example_item('examples/overcast-flame-s.json')
    extras = [candle, sun, overcast, dark_item]

    graph_cls = graph_class_for_type(graph_type)
    canvas = _make_real_agg_canvas(figsize=(3.2, 2.5), dpi=100.0)
    graph = graph_cls(
        canvas,
        candle.spectrum,
        additional_items=extras,
        current_item=candle,
        dark=dark_item,
        options={
            'display': {'show_shadows': True},
            'gamut': {'show_hull': True},
        },
    )
    try:
        # All-negative spectrum shows explicit notice, keeps title + (−dark), keeps valid shadow
        assert graph._current_point is None
        assert graph._notice_text is not None and graph._notice_text.get_visible() is True
        notice = graph._notice_text.get_text()
        assert 'non-positive spectral values' in notice and 'check dark' in notice
        assert '(−dark)' in canvas.axis.get_title()
        assert overcast.uid in graph._shadow_pool
        assert graph._shadow_pool.get(overcast.uid).meta['point'] is not None
        assert graph._gamut_overlay._info_text is not None
        hull_note = graph._gamut_overlay._info_text.get_text()
        assert 'Gamut hull: need 3+ valid spectra (' in hull_note and 'invalid)' in hull_note

        # Narrow-figure notice stays within figure width
        canvas.draw()
        renderer = canvas.get_renderer()
        notice_bb = graph._notice_text.get_window_extent(renderer)
        fig_bb = canvas.figure.bbox
        assert notice_bb.x0 >= fig_bb.x0 - 1.0, (graph_type, notice_bb, fig_bb)
        assert notice_bb.x1 <= fig_bb.x1 + 1.0, (graph_type, notice_bb, fig_bb)

        # Mixed-sign spectrum whose XYZ goes negative reports non-positive tristimulus XYZ
        graph.update(sun.spectrum, extras, current_item=sun, dark=dark_item)
        assert graph._notice_text.get_visible() is True
        sun_notice = graph._notice_text.get_text()
        assert 'non-positive tristimulus XYZ' in sun_notice and 'check dark' in sun_notice

        # Disabling subtract_dark recovers valid chromaticity and hides notice
        graph.apply_options('display', {**graph._options.get('display', {}), 'subtract_dark': False})
        assert graph._current_point is not None
        assert graph._notice_text.get_visible() is False

        # Re-enabling dark, then selecting positive spectrum hides notice
        graph.apply_options('display', {**graph._options.get('display', {}), 'subtract_dark': True})
        assert graph._notice_text.get_visible() is True
        graph.update(overcast.spectrum, extras, current_item=overcast, dark=dark_item)
        assert graph._current_point is not None
        assert graph._notice_text.get_visible() is False

        # Clearing with None hides notice and restores default title
        graph.update(sun.spectrum, extras, current_item=sun, dark=dark_item)
        assert graph._notice_text.get_visible() is True
        graph.update(None, [])
        assert graph._notice_text.get_visible() is False
        assert canvas.axis.get_title() == graph_cls.DEFAULT_TITLE
    finally:
        graph.destroy()


@pytest.mark.parametrize(
    'graph_type', [GraphType.TM30, GraphType.CES, GraphType.CRI]
)
def test_colorimetry_graphs_report_precise_relco_dark_errors(graph_type):
    dark_item = _load_example_item('examples/cali-sample.json')
    candle = _load_example_item('examples/candle-330p.ohs')
    sun = _load_example_item('examples/sun-spectra-320.ohs')

    graph_cls = graph_class_for_type(graph_type)
    canvas = _make_real_agg_canvas(figsize=(5.5, 4.0), dpi=100.0)
    graph = graph_cls(
        canvas, candle.spectrum, additional_items=[candle, sun, dark_item],
        current_item=candle, dark=dark_item,
    )
    try:
        candle_txt = [t.get_text() for t in canvas.axis.texts if t.get_visible() and t.get_text()]
        assert len(candle_txt) == 1
        assert 'non-positive spectral values' in candle_txt[0]
        assert 'check dark' in candle_txt[0]
        assert 'need 1-10K' not in candle_txt[0]

        graph.update(
            sun.spectrum, [candle, sun, dark_item], current_item=sun, dark=dark_item
        )
        sun_txt = [t.get_text() for t in canvas.axis.texts if t.get_visible() and t.get_text()]
        assert len(sun_txt) == 1
        assert 'non-positive tristimulus XYZ' in sun_txt[0]
        assert 'check dark' in sun_txt[0]
        assert 'need 1-10K' not in sun_txt[0]

        # Disabling dark subtraction clears the dark-induced failure (cache key honors _dark_active)
        graph.apply_options('display', {**graph._options.get('display', {}), 'subtract_dark': False})
        vis_after = [t.get_text() for t in canvas.axis.texts if t.get_visible()]
        assert all('check dark' not in txt for txt in vis_after)
    finally:
        graph.destroy()


@pytest.mark.parametrize(
    'graph_type',
    [
        GraphType.CIE1931,
        GraphType.CIE1960UCS,
        GraphType.CIE1976UCS,
        GraphType.TM30,
        GraphType.CES,
        GraphType.CRI,
    ],
)
def test_colorimetry_graphs_report_disjoint_dark_overlap(graph_type):
    sample = CapturedSpectrum(
        spectrum=make_spectrum({wl: 100.0 for wl in range(400, 601, 5)}, name='vis-sample'),
        visible=True,
    )
    dark = CapturedSpectrum(
        spectrum=make_spectrum({wl: 10.0 for wl in range(700, 901, 5)}, name='nir-dark'),
        visible=True,
    )
    graph_cls = graph_class_for_type(graph_type)
    canvas = _make_real_agg_canvas(figsize=(5.5, 4.0), dpi=100.0)
    graph = graph_cls(
        canvas, sample.spectrum, [sample, dark], current_item=sample, dark=dark
    )
    try:
        vis_texts = [t.get_text() for t in canvas.axis.texts if t.get_visible()]
        assert any('no wavelength overlap with dark' in txt for txt in vis_texts), (
            graph_type, vis_texts
        )
        assert '(−dark)' in canvas.axis.get_title()
    finally:
        graph.destroy()


