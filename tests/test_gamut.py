"""Tests for gamut geometry, coverage, whitepoint mixing, GamutControl, and CIE overlays."""

import math

from colour.models import xy_to_Luv_uv, xy_to_UCS_uv
import numpy as np
import pytest

from tobes_ui.gamut import (
    D65_XY,
    DEFAULT_GAMUT_OPTIONS,
    REFERENCE_GAMUTS,
    clip_convex_polygon,
    convex_hull_2d,
    ensure_ccw,
    format_white_mix_text,
    gamut_coverage,
    polygon_area,
    reference_gamut_vertices,
    solve_whitepoint_mix,
)

# pylint: disable=missing-function-docstring,protected-access,too-many-locals,too-many-statements


def _gaussian_xyz(peak_nm: float, fwhm_nm: float) -> np.ndarray:
    from colour import sd_gaussian, sd_to_XYZ  # pylint: disable=import-outside-toplevel

    return np.asarray(sd_to_XYZ(sd_gaussian(peak_nm, fwhm_nm, method='FWHM')), dtype=float)


def test_reference_gamut_vertices_in_cie_spaces():
    assert len(REFERENCE_GAMUTS) == 4
    srgb_xy = reference_gamut_vertices('srgb', lambda xy: xy)
    assert srgb_xy.shape == (3, 2)
    np.testing.assert_allclose(
        srgb_xy,
        [[0.64, 0.33], [0.30, 0.60], [0.15, 0.06]],
        atol=1e-4,
    )

    srgb_uv = reference_gamut_vertices('srgb', xy_to_UCS_uv)
    srgb_upvp = reference_gamut_vertices('srgb', xy_to_Luv_uv)
    assert srgb_uv.shape == (3, 2)
    assert srgb_upvp.shape == (3, 2)
    assert np.all(np.isfinite(srgb_uv))
    assert np.all(np.isfinite(srgb_upvp))


def test_convex_hull_area_clipping_and_coverage():
    assert convex_hull_2d([]).shape == (0, 2)
    assert convex_hull_2d([[0.1, 0.1], [0.2, 0.2]]).shape == (0, 2)
    # Collinear points produce empty hull
    assert convex_hull_2d([[0.0, 0.0], [0.5, 0.5], [1.0, 1.0]]).shape == (0, 2)

    # Interior point and duplicate are excluded from CCW square hull
    hull = convex_hull_2d([[0, 0], [1, 0], [1, 1], [0, 1], [0.5, 0.5], [1, 0]])
    assert len(hull) == 4
    assert polygon_area(hull) == pytest.approx(1.0)
    np.testing.assert_allclose(ensure_ccw(hull[::-1]), ensure_ccw(hull))

    # Disjoint polygons have empty intersection
    other = np.array([[2.0, 2.0], [3.0, 2.0], [3.0, 3.0]], dtype=float)
    assert clip_convex_polygon(hull, other).shape == (0, 2)

    # sRGB vs sRGB is 100% coverage and 100% area ratio
    srgb = reference_gamut_vertices('srgb', lambda xy: xy)
    dci_p3 = reference_gamut_vertices('dci_p3', lambda xy: xy)
    bt2020 = reference_gamut_vertices('bt2020', lambda xy: xy)

    self_cov = gamut_coverage(srgb, srgb, key='srgb', label='sRGB')
    assert self_cov.coverage_pct == pytest.approx(100.0)
    assert self_cov.area_ratio_pct == pytest.approx(100.0)

    # sRGB is strictly contained inside DCI-P3 and BT.2020
    srgb_in_p3 = gamut_coverage(srgb, dci_p3, key='dci_p3', label='DCI-P3')
    assert 70.0 < srgb_in_p3.coverage_pct < 85.0
    assert srgb_in_p3.area_ratio_pct == pytest.approx(srgb_in_p3.coverage_pct, abs=0.5)

    p3_in_srgb = gamut_coverage(dci_p3, srgb, key='srgb', label='sRGB')
    assert p3_in_srgb.coverage_pct == pytest.approx(100.0, abs=0.2)
    assert p3_in_srgb.area_ratio_pct > 120.0

    # Same ordering holds in CIE 1976 u'v'
    srgb_uv = reference_gamut_vertices('srgb', xy_to_Luv_uv)
    bt2020_uv = reference_gamut_vertices('bt2020', xy_to_Luv_uv)
    cov_uv = gamut_coverage(srgb_uv, bt2020_uv, key='bt2020', label='BT.2020')
    assert 50.0 < cov_uv.coverage_pct < 70.0
    assert bt2020.shape == (3, 2)


def test_solve_whitepoint_mix_exact_scale_invariance_and_edge_cases():
    r_xyz = _gaussian_xyz(630.0, 20.0)
    g_xyz = _gaussian_xyz(525.0, 25.0)
    b_xyz = _gaussian_xyz(455.0, 20.0)
    channels = [('Red', r_xyz), ('Green', g_xyz), ('Blue', b_xyz)]

    # Fewer than 3 valid channels or bad target returns None
    assert solve_whitepoint_mix(channels[:2], D65_XY) is None
    assert solve_whitepoint_mix(channels, (0.3, 0.0)) is None

    res = solve_whitepoint_mix(channels, D65_XY, target_label='D65')
    assert res is not None
    assert res.reachable is True
    assert res.delta_xy < 1e-4
    assert sum(ch.weight for ch in res.channels) == pytest.approx(1.0)
    assert sum(ch.luminance_share for ch in res.channels) == pytest.approx(1.0)

    # Verify linear superposition lands on D65
    mix = sum(ch.weight * vec for ch, (_, vec) in zip(res.channels, channels))
    mix_s = float(mix.sum())
    assert mix[0] / mix_s == pytest.approx(D65_XY[0], abs=1e-4)
    assert mix[1] / mix_s == pytest.approx(D65_XY[1], abs=1e-4)

    # Scaling one channel by 10x scales its raw contribution down by 10x
    scaled_channels = [('Red', r_xyz * 10.0), ('Green', g_xyz), ('Blue', b_xyz)]
    res_scaled = solve_whitepoint_mix(scaled_channels, D65_XY)
    assert res_scaled is not None and res_scaled.reachable is True
    ratio_orig = res.channels[0].weight / res.channels[1].weight
    ratio_scaled = res_scaled.channels[0].weight / res_scaled.channels[1].weight
    assert ratio_scaled == pytest.approx(ratio_orig / 10.0, rel=1e-3)
    assert res_scaled.channels[0].luminance_share == pytest.approx(
        res.channels[0].luminance_share, abs=1e-3
    )

    # 4-channel RGBW works cleanly
    w_xyz = _gaussian_xyz(555.0, 120.0)
    res_4 = solve_whitepoint_mix(channels + [('White', w_xyz)], D65_XY)
    assert res_4 is not None and res_4.reachable is True
    assert len(res_4.channels) == 4
    assert sum(ch.weight for ch in res_4.channels) == pytest.approx(1.0)

    # Unreachable target outside triangle reports reachable=False
    outside = solve_whitepoint_mix(channels, (0.05, 0.75), target_label='Far')
    assert outside is not None
    assert outside.reachable is False
    assert math.isfinite(outside.delta_xy) and outside.delta_xy > 0.05

    # Formatting checks
    assert format_white_mix_text(None) == 'White mix -> D65:\nNeed 3+ visible spectra'
    assert 'Outside gamut' in format_white_mix_text(outside)
    formatted = format_white_mix_text(res)
    assert formatted.startswith('White mix -> D65:')
    assert 'Red:' in formatted and 'Green:' in formatted and 'Blue:' in formatted

    # Long names truncated and max_channels honored
    many_channels = tuple(
        (f'very_long_channel_name_{i}', r_xyz) for i in range(8)
    )
    res_many = solve_whitepoint_mix(many_channels, D65_XY)
    assert res_many is not None
    # Force reachable mock to test truncation/capping
    from tobes_ui.gamut import WhiteMixChannel, WhiteMixResult  # pylint: disable=import-outside-toplevel

    mock_many = WhiteMixResult(
        target_label='D65',
        target_xy=D65_XY,
        reachable=True,
        delta_xy=0.0,
        channels=tuple(
            WhiteMixChannel(f'super_long_channel_label_{i}', 1.0 / 8.0, 1.0 / 8.0)
            for i in range(8)
        ),
    )
    many_lines = format_white_mix_text(mock_many, max_channels=4).splitlines()
    assert len(many_lines) == 5  # header + 4 channels
    assert '...' in many_lines[1]


def test_gamut_control_and_option_spec_store_sharing():
    import tkinter as tk  # pylint: disable=import-outside-toplevel
    from tobes_ui.controls.gamut import GamutControl  # pylint: disable=import-outside-toplevel
    from tobes_ui.graph_options import (  # pylint: disable=import-outside-toplevel
        GraphOptionsStore,
        build_gamut_option_spec,
    )
    from tobes_ui.types import GraphType  # pylint: disable=import-outside-toplevel

    spec = build_gamut_option_spec()
    assert spec.key == 'gamut'
    assert spec.shared is True
    assert spec.control_cls is GamutControl
    assert spec.default_data == DEFAULT_GAMUT_OPTIONS
    assert set(spec.default_data) == {
        'srgb', 'dci_p3', 'adobe_rgb', 'bt2020', 'show_hull', 'white_mix',
    }

    store = GraphOptionsStore()
    changed, eff = store.set(
        GraphType.CIE1931, spec, spec.default_data | {'srgb': True, 'show_hull': True}
    )
    assert changed is True
    assert eff['srgb'] is True and eff['show_hull'] is True
    assert store.get(GraphType.CIE1976UCS, spec) == eff

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.withdraw()
    events: list[dict] = []
    try:
        ctrl = GamutControl(root, data=spec.default_data, on_change=events.append)
        assert ctrl._build_data() == spec.default_data
        assert not events
        ctrl._vars['srgb'].set(True)
        ctrl._change_cb()
        ctrl._vars['white_mix'].set(True)
        ctrl._change_cb()
        assert len(events) == 2
        assert events[-1]['srgb'] is True
        assert events[-1]['white_mix'] is True
        assert events[-1]['bt2020'] is False
    finally:
        root.destroy()


def _gaussian_spectrum(name: str, peak_nm: float, fwhm_nm: float):
    from colour import sd_gaussian  # pylint: disable=import-outside-toplevel
    from tests.test_graph_options import make_spectrum  # pylint: disable=import-outside-toplevel

    sd = sd_gaussian(peak_nm, fwhm_nm, method='FWHM')
    return make_spectrum(
        {int(wl): float(val) for wl, val in zip(sd.wavelengths, sd.values)},
        name=name,
    )


@pytest.mark.parametrize(
    'locus_cls',
    [
        pytest.param('GraphCIE1931', id='cie1931'),
        pytest.param('GraphCIE1960UCS', id='cie1960'),
        pytest.param('GraphCIE1976UCS', id='cie1976'),
    ],
)
def test_locus_graph_reference_gamuts_hull_coverage_and_white_mix(locus_cls):
    import warnings  # pylint: disable=import-outside-toplevel
    from matplotlib.backends.backend_agg import (  # pylint: disable=import-outside-toplevel
        FigureCanvasAgg,
    )
    from tobes_ui import graphs as graphs_mod  # pylint: disable=import-outside-toplevel
    from tobes_ui.captured_spectrum import (  # pylint: disable=import-outside-toplevel
        CapturedSpectrum,
    )
    from tobes_ui.graph_base import OptionApplyResult  # pylint: disable=import-outside-toplevel
    from tests.test_graph_options import make_canvas  # pylint: disable=import-outside-toplevel

    cls = getattr(graphs_mod, locus_cls)
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    graph = cls(canvas)
    bg_lines = len(canvas.axis.lines)

    red = CapturedSpectrum(spectrum=_gaussian_spectrum('Red', 630.0, 20.0), visible=True)
    green = CapturedSpectrum(spectrum=_gaussian_spectrum('Green', 525.0, 25.0), visible=True)
    blue = CapturedSpectrum(spectrum=_gaussian_spectrum('Blue', 455.0, 20.0), visible=True)
    ref_d65 = CapturedSpectrum(
        spectrum=_gaussian_spectrum('WarmWhite', 575.0, 140.0), visible=True
    )

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        # Default: zero extra gamut artists
        graph.update(red.spectrum, [green, blue], current_item=red)
        assert len(canvas.axis.lines) == bg_lines + 1

        # Redundant off emit is a no-op
        assert graph.apply_options('gamut', {'srgb': False}) == OptionApplyResult()

        # Enable all 4 reference triangles
        refs_on = dict(DEFAULT_GAMUT_OPTIONS) | {
            'srgb': True, 'dci_p3': True, 'adobe_rgb': True, 'bt2020': True,
        }
        res = graph.apply_options('gamut', refs_on)
        assert res == OptionApplyResult(redraw=True)
        assert len(canvas.axis.lines) == bg_lines + 5
        legend_texts = [t.get_text() for t in canvas.axis.get_legend().get_texts()]
        for lbl in ('sRGB', 'DCI-P3', 'Adobe RGB', 'BT.2020'):
            assert lbl in legend_texts
        agg.draw()

        # Enable hull with 3 visible spectra -> polygon + fill + coverage in legend
        hull_on = refs_on | {'show_hull': True}
        res = graph.apply_options('gamut', hull_on)
        assert res == OptionApplyResult(redraw=True)
        assert graph._gamut_overlay._hull_line is not None
        assert graph._gamut_overlay._hull_fill is not None
        legend_texts = [t.get_text() for t in canvas.axis.get_legend().get_texts()]
        assert any('sRGB:' in txt and '% cov' in txt and '% area' in txt for txt in legend_texts)
        assert any('Gamut hull (3 pts)' in txt for txt in legend_texts)

        # Enable white mix -> targets D65 and renders channel percentages
        mix_on = hull_on | {'white_mix': True}
        res = graph.apply_options('gamut', mix_on)
        assert res == OptionApplyResult(redraw=True)
        assert graph._gamut_overlay._mix_marker is not None
        info = graph._gamut_overlay._info_text.get_text()
        assert 'White mix -> D65:' in info
        assert 'Red:' in info and 'Green:' in info and 'Blue:' in info
        agg.draw()

        # Setting a Reference spectrum targets it and excludes it from channel weights
        graph.update(red.spectrum, [green, blue, ref_d65], current_item=red, reference=ref_d65)
        info_ref = graph._gamut_overlay._info_text.get_text()
        assert 'White mix -> Ref (WarmWhite):' in info_ref
        assert 'WarmWhite:' not in info_ref

        # Fewer than 3 visible spectra shows friendly note without crashing
        graph.update(red.spectrum, [], current_item=red)
        assert graph._gamut_overlay._hull_line is None
        info_few = graph._gamut_overlay._info_text.get_text()
        assert 'Gamut hull: need 3+ visible spectra' in info_few
        assert 'Need 3+ visible spectra' in info_few

        # Turning gamuts off removes all artists
        res = graph.apply_options('gamut', dict(DEFAULT_GAMUT_OPTIONS))
        assert res == OptionApplyResult(redraw=True)
        assert len(canvas.axis.lines) == bg_lines + 1
        assert graph._gamut_overlay._info_text is None

        # Destroy cleans up even when active
        graph.apply_options('gamut', {'srgb': True, 'show_hull': True, 'white_mix': True})
        graph.update(red.spectrum, [green, blue], current_item=red)
        graph.destroy()
        assert len(canvas.axis.lines) == 0
        assert not graph._gamut_overlay._ref_lines
        assert graph._gamut_overlay._hull_line is None
        assert graph._gamut_overlay._hull_fill is None
        assert graph._gamut_overlay._mix_marker is None
        assert graph._gamut_overlay._info_text is None
