"""Headless unit tests for XYGraph negative baselines and GraphOverlay."""

from matplotlib.backends.backend_agg import FigureCanvasAgg
import pytest

from tobes_ui.captured_spectrum import CapturedSpectrum, LiveCapturedSpectrum
from tobes_ui.graph_options import GraphOptionsStore
from tobes_ui.graphs import (
    GraphCIE1931,
    GraphCIE1960UCS,
    GraphCIE1976UCS,
    GraphLine,
    GraphOverlay,
    GraphSpectrum,
    OptionApplyResult,
    XYGraph,
    graph_class_for_type,
)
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


def test_graph_class_for_type_returns_overlay_and_raises_on_unknown():
    assert graph_class_for_type(GraphType.OVERLAY) is GraphOverlay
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
    assert canvas.axis.get_title() == 'Overlay (3 spectra)'
    assert graph.xlim == (400, 700)
    assert graph.ylim == pytest.approx((0.0, 300.0 * XYGraph.Y_MARGIN))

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
        reference=True,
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
        reference=True,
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
        reference=True,
    )

    graph = GraphOverlay(canvas)
    graph.update(cur.spectrum, [], current_item=cur, reference=hidden_ref)

    # Simulate user zooming X axis before enabling reference scaling
    canvas.axis.set_xlim(480.0, 620.0)

    # 1. Switch to ratio scaling with hidden reference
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

    hidden_ref.reference = False
    graph.update(cur.spectrum, [hidden_ref], current_item=cur, reference=None)
    assert ref_line.get_color() == orig_ref_color
    assert ref_line.get_alpha() == pytest.approx(GraphOverlay.DIMMED_ALPHA)
    assert ref_line.get_zorder() == 3
    assert canvas.axis.get_ylabel() == 'Counts (no reference)'
    assert graph._ratio_guide.get_visible() is False
    assert graph._match_guide.get_visible() is False

    # All-zero reference in ratio mode also falls back cleanly
    zero_ref = CapturedSpectrum(
        spectrum=make_spectrum({400: 0.0, 550: 0.0, 700: 0.0}, name='zero'),
        visible=False,
        reference=True,
    )
    graph.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550})
    graph.update(cur.spectrum, [], current_item=cur, reference=zero_ref)
    assert canvas.axis.get_ylabel() == 'Counts (no reference)'
    assert graph._ratio_guide.get_visible() is False


def test_graph_overlay_and_graph_line_options_store_coexistence():
    store = GraphOptionsStore()
    overlay_disp = next(s for s in GraphOverlay.OPTION_PANELS if s.key == 'display')
    line_disp = next(s for s in GraphLine.OPTION_PANELS if s.key == 'display')
    locus_disp = next(s for s in GraphCIE1931.OPTION_PANELS if s.key == 'display')

    changed, eff = store.set(
        GraphType.OVERLAY, overlay_disp, {'raw_data': True, 'show_legend': False}
    )
    assert changed is True
    assert eff == {'raw_data': True, 'show_legend': False}

    # GraphLine only sees 'raw_data'
    assert store.get(GraphType.LINE, line_disp) == {'raw_data': True}

    # Toggling raw_data on GraphLine preserves GraphOverlay's show_legend=False
    store.set(GraphType.LINE, line_disp, {'raw_data': False})
    assert store.get(GraphType.OVERLAY, overlay_disp) == {
        'raw_data': False,
        'show_legend': False,
    }

    # Locus show_shadows shares across Locus types without clobbering raw_data or show_legend
    assert store.get(GraphType.CIE1931, locus_disp) == {'show_shadows': False}
    changed, eff = store.set(GraphType.CIE1931, locus_disp, {'show_shadows': True})
    assert changed is True
    assert eff == {'show_shadows': True}
    assert store.get(GraphType.CIE1976UCS, locus_disp) == {'show_shadows': True}
    assert store.get(GraphType.OVERLAY, overlay_disp) == {
        'raw_data': False,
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
        reference=True,
    )

    # Shadows are OFF by default even when additional_items are passed
    graph.update(c1.spectrum, [c2, c3], current_item=c1, reference=c3)
    assert len(graph._shadow_pool) == 0
    assert len(canvas.axis.lines) == bg_lines + 1
    assert canvas.axis.get_legend() is None

    # Redundant off emit is a no-op
    assert graph.apply_options('display', {'show_shadows': False}) == OptionApplyResult()

    # Enabling shadows renders unfilled dotted gray outlines (dark outline for ref)
    assert graph.apply_options('display', {'show_shadows': True}) == OptionApplyResult(
        redraw=True
    )
    assert len(graph._shadow_pool) == 2
    assert len(canvas.axis.lines) == bg_lines + 1
    assert canvas.axis.get_legend() is None

    coll2 = graph._shadow_pool.get(c2.uid).artist
    coll3 = graph._shadow_pool.get(c3.uid).artist
    assert len(coll2.get_facecolors()) == 0
    assert len(coll3.get_facecolors()) == 0
    assert coll2.get_zorder() == 8
    assert coll2.get_linewidths()[0] == pytest.approx(1.0)
    assert coll3.get_zorder() == 9
    assert coll3.get_linewidths()[0] == pytest.approx(1.2)
    # Dotted linestyles have short dash length == linewidth (unlike dashed ~3.7 * lw)
    ls2 = coll2.get_linestyles()
    assert len(ls2) == 1
    assert ls2[0][1][0] == pytest.approx(1.0)

    # Spy on _compute_locus_point: unchanged shadows must NOT recompute colorimetry
    computed = []
    orig_compute = graph._compute_locus_point

    def _spy_compute(spec):
        computed.append(spec.name)
        return orig_compute(spec)

    monkeypatch.setattr(graph, '_compute_locus_point', _spy_compute)
    # Switch reference from c3 to c2 (same spectra, same current)
    c3.reference = False
    c2.reference = True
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
