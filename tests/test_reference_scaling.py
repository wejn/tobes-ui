"""Headless unit tests for pure-NumPy reference scaling helpers."""

import numpy as np
import pytest

from tobes_ui.reference_scaling import (
    build_scaled_series,
    eval_at_wavelength,
    scale_series_against_reference,
)
from tobes_ui.spectrometer import SpectrumSeries

# pylint: disable=missing-function-docstring


def _series(wls, vals) -> SpectrumSeries:
    return build_scaled_series(np.asarray(wls, dtype=float), np.asarray(vals, dtype=float))


def test_eval_at_wavelength_handles_bounds_interpolation_and_empty():
    empty = _series([], [])
    assert empty.empty
    assert eval_at_wavelength(empty, 550.0) is None

    s = _series([400.0, 500.0, 600.0], [10.0, 30.0, 50.0])
    assert eval_at_wavelength(s, 399.9) is None
    assert eval_at_wavelength(s, 600.1) is None
    assert eval_at_wavelength(s, float('nan')) is None
    assert eval_at_wavelength(s, 400.0) == pytest.approx(10.0)
    assert eval_at_wavelength(s, 450.0) == pytest.approx(20.0)
    assert eval_at_wavelength(s, 600.0) == pytest.approx(50.0)


def test_build_scaled_series_readonly_and_finite_only_bounds():
    s = build_scaled_series(
        np.array([400.0, 450.0, 500.0, 550.0]),
        np.array([np.nan, -5.0, np.nan, 25.0]),
    )
    assert s.wavelengths.flags.writeable is False
    assert s.values.flags.writeable is False
    assert np.isnan(s.values[0]) and np.isnan(s.values[2])
    assert s.bounds is not None
    assert s.bounds.x_min == 450.0
    assert s.bounds.x_max == 550.0
    assert s.bounds.y_min == -5.0
    assert s.bounds.y_min_pos == 25.0
    assert s.bounds.y_max == 25.0

    all_nan = build_scaled_series(np.array([400.0, 500.0]), np.array([np.nan, np.inf]))
    assert all_nan.empty
    assert all_nan.bounds is None
    assert all_nan.wavelengths.flags.writeable is False
    assert all_nan.values.flags.writeable is False


def test_scale_invalid_mode_and_inactive_cases():
    s = _series([400.0, 500.0], [100.0, 200.0])
    ref = _series([400.0, 500.0], [50.0, 100.0])
    empty = _series([], [])

    with pytest.raises(ValueError):
        scale_series_against_reference(s, ref, mode='bogus')

    assert scale_series_against_reference(s, ref, mode='none') == (s, False)
    assert scale_series_against_reference(s, None, mode='ratio') == (s, False)
    assert scale_series_against_reference(s, empty, mode='ratio') == (s, False)
    assert scale_series_against_reference(empty, ref, mode='ratio') == (empty, False)


def test_scale_ratio_same_grid_interpolated_masking_and_all_zero_ref():
    # 1. Same grid + ref-vs-ref == 1.0 with zero masking
    ref = _series([400.0, 500.0, 600.0, 700.0], [0.0, 1e-8, 100.0, 200.0])
    target = _series([400.0, 500.0, 600.0, 700.0], [50.0, 50.0, 300.0, 100.0])

    scaled, applied = scale_series_against_reference(target, ref, mode='ratio')
    assert applied is True
    # eps = max(1e-12, 1e-6 * 200) = 2e-4 -> 400 (0.0) and 500 (1e-8) are masked to NaN
    assert np.isnan(scaled.values[0])
    assert np.isnan(scaled.values[1])
    assert scaled.values[2] == pytest.approx(3.0)
    assert scaled.values[3] == pytest.approx(0.5)
    assert scaled.bounds.x_min == 600.0
    assert scaled.bounds.x_max == 700.0
    assert scaled.bounds.y_min == pytest.approx(0.5)
    assert scaled.bounds.y_max == pytest.approx(3.0)

    ref_self, self_applied = scale_series_against_reference(ref, ref, mode='ratio')
    assert self_applied is True
    assert np.isnan(ref_self.values[0]) and np.isnan(ref_self.values[1])
    assert ref_self.values[2] == pytest.approx(1.0)
    assert ref_self.values[3] == pytest.approx(1.0)

    # 2. Interpolated raw grid with out-of-ref edges masked
    raw_ref = _series([450.0, 550.0, 650.0], [100.0, 200.0, 100.0])
    raw_target = _series([400.0, 500.0, 600.0, 700.0], [80.0, 150.0, 300.0, 90.0])
    raw_scaled, raw_applied = scale_series_against_reference(
        raw_target, raw_ref, mode='ratio'
    )
    assert raw_applied is True
    assert np.isnan(raw_scaled.values[0])
    assert np.isnan(raw_scaled.values[3])
    assert raw_scaled.values[1] == pytest.approx(1.0)  # 150 / interp(500)=150
    assert raw_scaled.values[2] == pytest.approx(2.0)  # 300 / interp(600)=150

    # 3. All-zero reference falls back cleanly with applied=False
    zero_ref = _series([400.0, 500.0, 600.0], [0.0, 0.0, 0.0])
    assert scale_series_against_reference(target, zero_ref, mode='ratio') == (target, False)


def test_scale_match_exact_interpolated_out_of_range_and_unmatched():
    ref = _series([450.0, 550.0, 650.0], [100.0, 200.0, 100.0])
    target = _series([450.0, 550.0, 650.0], [50.0, 100.0, 80.0])

    # None match_wavelength -> inactive
    assert scale_series_against_reference(
        target, ref, mode='match', match_wavelength=None
    ) == (target, False)

    # Out-of-range reference wavelength -> inactive fallback
    assert scale_series_against_reference(
        target, ref, mode='match', match_wavelength=700.0
    ) == (target, False)

    # Exact wavelength match (factor = 200 / 100 = 2.0)
    matched, applied = scale_series_against_reference(
        target, ref, mode='match', match_wavelength=550.0
    )
    assert applied is True
    assert matched.values == pytest.approx([100.0, 200.0, 160.0])

    # Interpolated wavelength match @ 500 nm: ref=150, target=75 -> factor=2.0
    matched_interp, applied_interp = scale_series_against_reference(
        target, ref, mode='match', match_wavelength=500.0
    )
    assert applied_interp is True
    assert matched_interp.values == pytest.approx([100.0, 200.0, 160.0])

    # Reference vs itself -> factor == 1.0
    self_matched, self_applied = scale_series_against_reference(
        ref, ref, mode='match', match_wavelength=550.0
    )
    assert self_applied is True
    assert self_matched.values == pytest.approx(ref.values)

    # Unmatched spectrum (out of range at lambda0) -> empty series with applied=True
    narrow = _series([400.0, 500.0], [50.0, 100.0])
    omitted, omitted_applied = scale_series_against_reference(
        narrow, ref, mode='match', match_wavelength=550.0
    )
    assert omitted_applied is True
    assert omitted.empty

    # Zero-at-lambda0 spectrum -> empty series with applied=True
    zero_at_550 = _series([450.0, 550.0, 650.0], [50.0, 0.0, 80.0])
    omitted2, omitted2_applied = scale_series_against_reference(
        zero_at_550, ref, mode='match', match_wavelength=550.0
    )
    assert omitted2_applied is True
    assert omitted2.empty


def test_subtract_dark_series_and_spectrum_edges():
    from dataclasses import replace  # pylint: disable=import-outside-toplevel
    from tobes_ui.reference_scaling import (  # pylint: disable=import-outside-toplevel
        subtract_dark_series,
        subtract_dark_spectrum,
    )
    from tests.test_graph_options import make_spectrum  # pylint: disable=import-outside-toplevel

    empty = _series([], [])
    sig = _series([400.0, 500.0, 600.0], [50.0, 100.0, 20.0])
    dark = _series([400.0, 500.0, 600.0], [10.0, 120.0, 15.0])
    assert subtract_dark_series(empty, dark) is empty
    assert subtract_dark_series(sig, empty) is sig

    # Preserves negative noise values on exact grid
    sub = subtract_dark_series(sig, dark)
    assert sub.values == pytest.approx([40.0, -20.0, 5.0])
    assert sub.bounds is not None and sub.bounds.y_min == pytest.approx(-20.0)

    # Interpolated grid masks non-overlapping edges to NaN
    dark_narrow = _series([450.0, 550.0], [10.0, 30.0])
    sub_interp = subtract_dark_series(sig, dark_narrow)
    assert np.isnan(sub_interp.values[0]) and np.isnan(sub_interp.values[2])
    assert sub_interp.values[1] == pytest.approx(80.0)  # 100 - interp(500)=20

    # subtract_dark_spectrum handles both spd and raw arrays and preserves metadata
    spec = make_spectrum({400: 50.0, 500: 100.0, 600: 10.0}, name='Sample')
    dark_spec = make_spectrum({400: 10.0, 500: 25.0, 600: 30.0}, name='Dark')
    spec_sub = subtract_dark_spectrum(spec, dark_spec)
    assert spec_sub.name == 'Sample'
    assert spec_sub.spd == pytest.approx({400: 40.0, 500: 75.0, 600: -20.0})
    assert spec_sub.spd_raw == pytest.approx([40.0, 75.0, -20.0])

    # Fallback when dark has only spd (no raw) or partial overlap trims range
    dark_spd_only = replace(
        make_spectrum({400: 10.0, 500: 20.0}, name='DarkSpdOnly'),
        wavelengths_raw=[],
        spd_raw=[],
    )
    spec_partial = subtract_dark_spectrum(spec, dark_spd_only)
    assert set(spec_partial.spd.keys()) == {400, 500}
    assert spec_partial.spd == pytest.approx({400: 40.0, 500: 80.0})
    assert spec_partial.wavelength_range == range(400, 501)
    assert spec_partial.wavelengths_raw == pytest.approx([400.0, 500.0])
    assert spec_partial.spd_raw == pytest.approx([40.0, 80.0])


def test_eval_window_at_wavelength_and_windowed_match():
    from tobes_ui.reference_scaling import (  # pylint: disable=import-outside-toplevel
        eval_window_at_wavelength,
    )

    empty = _series([], [])
    assert eval_window_at_wavelength(empty, 550.0, 5.0) is None

    # delta <= 0 delegates to exact point interpolation
    lin = _series([500.0, 550.0, 600.0], [100.0, 200.0, 300.0])
    assert eval_window_at_wavelength(lin, 550.0, 0.0) == pytest.approx(200.0)
    assert eval_window_at_wavelength(lin, 550.0, -2.0) == pytest.approx(200.0)
    assert eval_window_at_wavelength(lin, float('nan'), 5.0) is None
    assert eval_window_at_wavelength(lin, 550.0, float('nan')) is None
    assert eval_window_at_wavelength(lin, 400.0, 10.0) is None

    # Linear function mean over symmetric window equals midpoint value
    assert eval_window_at_wavelength(lin, 550.0, 25.0) == pytest.approx(200.0)

    # Constant function invariance on non-uniform raw grid
    const_raw = _series([400.0, 401.3, 407.9, 415.0], [42.0, 42.0, 42.0, 42.0])
    assert eval_window_at_wavelength(const_raw, 405.0, 3.0) == pytest.approx(42.0)

    # Partial overlap clips to series bounds cleanly
    assert eval_window_at_wavelength(lin, 500.0, 25.0) == pytest.approx(125.0)

    # Single-point touch at boundary
    assert eval_window_at_wavelength(lin, 490.0, 10.0) == pytest.approx(100.0)

    # Windowed match damps single-pixel noise spike at lambda0
    ref = _series([545.0, 550.0, 555.0], [100.0, 100.0, 100.0])
    noisy = _series([545.0, 550.0, 555.0], [100.0, 500.0, 100.0])
    # Point match scales by 100/500 = 0.2; window mean = 300 -> scales by 100/300 = 1/3
    m_pt, ok_pt = scale_series_against_reference(
        noisy, ref, mode='match', match_wavelength=550.0, match_delta=0.0
    )
    m_win, ok_win = scale_series_against_reference(
        noisy, ref, mode='match', match_wavelength=550.0, match_delta=5.0
    )
    assert ok_pt is True and m_pt.values[0] == pytest.approx(20.0)
    assert ok_win is True and m_win.values[0] == pytest.approx(100.0 / 3.0)


def test_scale_absorbance_and_difference_modes():
    ref = _series([400.0, 500.0, 600.0, 700.0, 800.0], [100.0, 100.0, 100.0, 0.0, 100.0])
    sig = _series([400.0, 500.0, 600.0, 700.0, 800.0], [100.0, 10.0, 1.0, 50.0, -5.0])

    # Absorbance: I==R -> 0.0 (not -0.0), 10%T -> 1.0, 1%T -> 2.0, zero/neg masked
    od, applied = scale_series_against_reference(sig, ref, mode='absorbance')
    assert applied is True
    assert od.values[0] == 0.0 and not np.signbit(od.values[0])
    assert od.values[1] == pytest.approx(1.0)
    assert od.values[2] == pytest.approx(2.0)
    assert np.isnan(od.values[3]) and np.isnan(od.values[4])

    # Extremely low transmission (<= 1e-6) masked to NaN to avoid OD noise blow-ups
    tiny = _series([400.0, 500.0], [200.0, 1e-7])
    tiny_ref = _series([400.0, 500.0], [100.0, 100.0])
    od_tiny, ok_tiny = scale_series_against_reference(tiny, tiny_ref, mode='absorbance')
    assert ok_tiny is True
    assert od_tiny.values[0] == pytest.approx(-np.log10(2.0))
    assert np.isnan(od_tiny.values[1])

    # Non-positive reference falls back cleanly with applied=False
    neg_ref = _series([400.0, 500.0], [0.0, -10.0])
    assert scale_series_against_reference(tiny, neg_ref, mode='absorbance') == (tiny, False)

    # Difference: I - ref (exact and mismatched grid)
    diff, diff_ok = scale_series_against_reference(sig, ref, mode='difference')
    assert diff_ok is True
    assert diff.values == pytest.approx([0.0, -90.0, -99.0, 50.0, -105.0])

    narrow_ref = _series([450.0, 550.0], [100.0, 100.0])
    diff_m, diff_m_ok = scale_series_against_reference(sig, narrow_ref, mode='difference')
    assert diff_m_ok is True
    assert np.isnan(diff_m.values[0]) and diff_m.values[1] == pytest.approx(-90.0)


def test_scale_peak_and_area_reference_free_modes():
    # Peak normalization works with ref_series=None and preserves 0
    s = _series([400.0, 500.0, 600.0], [0.0, 50.0, 200.0])
    pk, pk_ok = scale_series_against_reference(s, None, mode='peak')
    assert pk_ok is True
    assert pk.values == pytest.approx([0.0, 0.25, 1.0])

    # All-zero or all-negative -> empty with applied=True
    for bad in (
        _series([400.0, 500.0], [0.0, 0.0]),
        _series([400.0, 500.0], [-10.0, -5.0]),
    ):
        out, ok = scale_series_against_reference(bad, None, mode='peak')
        assert ok is True and out.empty

    # Area normalization integrates to 1.0 on both uniform and non-uniform grids
    nonuni = _series([400.0, 410.0, 450.0, 500.0], [0.0, 20.0, 40.0, 0.0])
    ar, ar_ok = scale_series_against_reference(nonuni, None, mode='area')
    assert ar_ok is True
    assert float(np.trapezoid(ar.values, ar.wavelengths)) == pytest.approx(1.0)

    # Single-point or zero/negative area -> empty with applied=True
    for bad_area in (
        _series([500.0], [10.0]),
        _series([400.0, 500.0], [0.0, 0.0]),
        _series([400.0, 500.0], [-10.0, -2.0]),
    ):
        out, ok = scale_series_against_reference(bad_area, None, mode='area')
        assert ok is True and out.empty


def test_scale_ratio_with_nan_ref_and_align_empty_source():
    from tobes_ui.reference_scaling import align_series  # pylint: disable=import-outside-toplevel

    ref_nan = _series([400.0, 500.0, 600.0], [np.nan, 100.0, 200.0])
    sig = _series([400.0, 500.0, 600.0], [50.0, 200.0, 100.0])
    out, applied = scale_series_against_reference(sig, ref_nan, mode='ratio')
    assert applied is True
    assert np.isnan(out.values[0])
    assert out.values[1] == pytest.approx(2.0)
    assert out.values[2] == pytest.approx(0.5)

    empty = _series([], [])
    aligned = align_series(np.array([400.0, 500.0]), empty)
    assert aligned.shape == (2,)
    assert np.all(np.isnan(aligned))


def test_nan_gap_handling_in_eval_window_and_area():
    from tobes_ui.reference_scaling import (  # pylint: disable=import-outside-toplevel
        eval_window_at_wavelength,
    )

    # Gap centered at 500 nm must not be bridged by point or small window eval
    gapped = _series([400.0, 450.0, 500.0, 550.0, 600.0], [10.0, 20.0, np.nan, 30.0, 40.0])
    assert eval_at_wavelength(gapped, 500.0) is None
    assert eval_window_at_wavelength(gapped, 500.0, 0.0) is None
    assert eval_window_at_wavelength(gapped, 500.0, 10.0) is None

    # Window overlapping finite runs integrates only contiguous segments (not gap)
    # Run 1 [440..450]: vals [18..20], mean=19, len=10
    # Run 2 [550..560]: vals [30..32], mean=31, len=10 -> combined mean = 25
    assert eval_window_at_wavelength(gapped, 500.0, 60.0) == pytest.approx(25.0)

    # Isolated finite point inside window returns mean of in-window finite points
    isolated = _series([400.0, 500.0, 600.0], [np.nan, 42.0, np.nan])
    assert eval_window_at_wavelength(isolated, 500.0, 10.0) == pytest.approx(42.0)

    # Area normalization integrates only contiguous finite segments (no gap bridging)
    # Run 1 [400..450]: trapz([10,20],[400,450]) = 750
    # Run 2 [550..600]: trapz([30,40],[550,600]) = 1750 -> total = 2500
    area_s, area_ok = scale_series_against_reference(gapped, None, mode='area')
    assert area_ok is True
    assert np.isnan(area_s.values[2])
    assert area_s.values[0] == pytest.approx(10.0 / 2500.0)
    assert area_s.values[4] == pytest.approx(40.0 / 2500.0)

    # No contiguous finite pair -> empty with applied=True
    only_isolated, only_ok = scale_series_against_reference(isolated, None, mode='area')
    assert only_ok is True and only_isolated.empty


def test_scale_match_rejects_nonpositive_ref_and_negative_noise():
    # Non-positive reference window falls back cleanly with applied=False
    sig = _series([400.0, 550.0, 650.0], [50.0, 100.0, 200.0])
    neg_ref = _series([400.0, 550.0, 650.0], [-5.0, -2.0, -1.0])
    assert scale_series_against_reference(
        sig, neg_ref, mode='match', match_wavelength=550.0
    ) == (sig, False)

    # Negative dark-subtracted noise at λ omits spectrum instead of flipping peak sign
    ref = _series([400.0, 550.0, 650.0], [100.0, 100.0, 100.0])
    noisy_neg = _series([400.0, 550.0, 650.0], [0.0, -0.5, 500.0])
    out, applied = scale_series_against_reference(
        noisy_neg, ref, mode='match', match_wavelength=550.0, match_delta=0.0
    )
    assert applied is True
    assert out.empty


def test_inf_sanitization_and_safe_subtract_no_warnings():
    import warnings  # pylint: disable=import-outside-toplevel
    from tobes_ui.reference_scaling import (  # pylint: disable=import-outside-toplevel
        subtract_dark_series,
    )

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        s_inf = build_scaled_series(
            np.array([400.0, 500.0, 600.0]),
            np.array([10.0, np.inf, -np.inf]),
        )
        assert s_inf.values[0] == pytest.approx(10.0)
        assert np.isnan(s_inf.values[1]) and np.isnan(s_inf.values[2])
        assert not np.any(np.isinf(s_inf.values))

        # Raw SpectrumSeries with inf values (bypassing build_scaled_series)
        raw_inf_a = SpectrumSeries(
            wavelengths=np.array([400.0, 500.0, 600.0]),
            values=np.array([10.0, np.inf, 20.0]),
            bounds=None,
        )
        raw_inf_b = SpectrumSeries(
            wavelengths=np.array([400.0, 500.0, 600.0]),
            values=np.array([5.0, np.inf, 30.0]),
            bounds=None,
        )
        diff = subtract_dark_series(raw_inf_a, raw_inf_b)
        assert diff is raw_inf_a  # bounds=None marks empty

        from tobes_ui.spectrometer import SpectrumBounds  # pylint: disable=import-outside-toplevel

        b = SpectrumBounds(400.0, 600.0, 10.0, 10.0, np.inf)
        raw_a = SpectrumSeries(raw_inf_a.wavelengths, raw_inf_a.values, b)
        raw_b = SpectrumSeries(raw_inf_b.wavelengths, raw_inf_b.values, b)
        sub = subtract_dark_series(raw_a, raw_b)
        assert sub.values[0] == pytest.approx(5.0)
        assert np.isnan(sub.values[1])
        assert sub.values[2] == pytest.approx(-10.0)
        d_out, d_ok = scale_series_against_reference(raw_a, raw_b, mode='difference')
        assert d_ok is True
        assert d_out.values[0] == pytest.approx(5.0)
        assert np.isnan(d_out.values[1])
        assert d_out.values[2] == pytest.approx(-10.0)


def test_scale_ratio_rejects_negative_ref_and_masks_negative_wings():
    sig = _series([400.0, 450.0, 500.0, 550.0], [100.0, 100.0, 100.0, 100.0])
    neg_wing_ref = _series([400.0, 450.0, 500.0, 550.0], [-0.4, 0.0, -5.0, 1000.0])
    out, applied = scale_series_against_reference(sig, neg_wing_ref, mode='ratio')
    assert applied is True
    assert np.all(np.isnan(out.values[:3]))
    assert out.values[3] == pytest.approx(0.1)

    all_neg_ref = _series([400.0, 450.0, 500.0], [-100.0, -50.0, -20.0])
    assert scale_series_against_reference(sig, all_neg_ref, mode='ratio') == (sig, False)


def test_scale_match_common_window_partial_and_gapped_overlap():
    # Identical sloped curves where sample starts at 545 nm inside [540, 560] window
    w_ref = np.arange(380.0, 781.0, 1.0)
    w_edge = np.arange(545.0, 781.0, 1.0)
    ref = build_scaled_series(w_ref, 100.0 + 10.0 * (w_ref - 540.0))
    edge = build_scaled_series(w_edge, 100.0 + 10.0 * (w_edge - 540.0))
    matched, ok = scale_series_against_reference(
        edge, ref, mode='match', match_wavelength=550.0, match_delta=10.0
    )
    assert ok is True
    assert matched.values == pytest.approx(edge.values, rel=1e-12)

    # Scaled by 3.0 with interior NaN gap in sample inside the match window
    gapped_vals = 3.0 * (100.0 + 10.0 * (w_ref - 540.0))
    gapped_vals[(w_ref >= 546.0) & (w_ref <= 552.0)] = np.nan
    gapped_sample = build_scaled_series(w_ref, gapped_vals)
    m_gap, ok_gap = scale_series_against_reference(
        gapped_sample, ref, mode='match', match_wavelength=550.0, match_delta=10.0
    )
    assert ok_gap is True
    finite = np.isfinite(m_gap.values)
    assert m_gap.values[finite] == pytest.approx(ref.values[finite], rel=1e-12)

    # Single shared boundary point overlap at 540 nm
    left_only = _series([500.0, 540.0], [100.0, 200.0])
    right_only = _series([540.0, 580.0], [400.0, 800.0])
    m_pt, ok_pt = scale_series_against_reference(
        right_only, left_only, mode='match', match_wavelength=540.0, match_delta=10.0
    )
    assert ok_pt is True
    assert m_pt.values[0] == pytest.approx(200.0)


def test_scale_invariant_tiny_irradiance():
    wls = np.array([400.0, 500.0, 600.0])
    tiny_ref = build_scaled_series(wls, np.array([1e-14, 2e-14, 1e-14]))
    tiny_sig = build_scaled_series(wls, np.array([0.5e-14, 1e-14, 0.5e-14]))

    r_out, r_ok = scale_series_against_reference(tiny_sig, tiny_ref, mode='ratio')
    assert r_ok is True and r_out.values == pytest.approx([0.5, 0.5, 0.5], rel=1e-12)

    a_out, a_ok = scale_series_against_reference(tiny_sig, tiny_ref, mode='absorbance')
    assert a_ok is True and a_out.values == pytest.approx([np.log10(2.0)] * 3, rel=1e-12)

    m_out, m_ok = scale_series_against_reference(
        tiny_sig, tiny_ref, mode='match', match_wavelength=500.0, match_delta=10.0
    )
    assert m_ok is True and m_out.values == pytest.approx(tiny_ref.values, rel=1e-12)

    p_out, p_ok = scale_series_against_reference(tiny_sig, None, mode='peak')
    assert p_ok is True and p_out.values == pytest.approx([0.5, 1.0, 0.5], rel=1e-12)

    ar_out, ar_ok = scale_series_against_reference(tiny_sig, None, mode='area')
    assert ar_ok is True
    assert float(np.trapezoid(ar_out.values, wls)) == pytest.approx(1.0, rel=1e-12)


def test_cancellation_residue_rejected():
    # Large negative curve with tiny positive float-cancellation residue is still rejected
    wls = np.array([400.0, 500.0, 600.0])
    neg_residue = build_scaled_series(wls, np.array([-1000.0, 1e-13, -1000.0]))
    p_bad, p_bad_ok = scale_series_against_reference(neg_residue, None, mode='peak')
    assert p_bad_ok is True and p_bad.empty

    cancel_area = build_scaled_series(wls, np.array([-1000.0, 1000.0 + 1e-13, -1000.0]))
    ar_bad, ar_bad_ok = scale_series_against_reference(cancel_area, None, mode='area')
    assert ar_bad_ok is True and ar_bad.empty
