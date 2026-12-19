"""Tests for gamut geometry, coverage, whitepoint mixing, GamutControl, and CIE overlays."""

import math

from colour.models import xy_to_Luv_uv, xy_to_UCS_uv
import numpy as np
import pytest

from tobes_ui.gamut import (
    D65_XY,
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

# pylint: disable=missing-function-docstring,protected-access,too-many-locals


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
    assert spec.default_data == {
        'srgb': False,
        'dci_p3': False,
        'adobe_rgb': False,
        'bt2020': False,
        'show_hull': False,
        'white_mix': False,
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
