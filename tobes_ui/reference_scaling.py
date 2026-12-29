"""Pure NumPy reference-spectrum scaling helpers."""

from dataclasses import replace
from typing import Literal

import numpy as np

from .spectrometer import Spectrum, SpectrumBounds, SpectrumSeries

ReferenceMode = Literal[
    'none', 'ratio', 'absorbance', 'difference', 'match', 'peak', 'area'
]
VALID_REFERENCE_MODES: tuple[str, ...] = (
    'none', 'ratio', 'absorbance', 'difference', 'match', 'peak', 'area'
)
REFERENCE_FREE_MODES: frozenset[str] = frozenset({'none', 'peak', 'area'})


def _trapezoid(ys: np.ndarray, xs: np.ndarray) -> float:
    """Integrate ys over xs using the trapezoidal rule (NumPy 1.x/2.x compatible)."""
    if hasattr(np, 'trapezoid'):
        return float(np.trapezoid(ys, xs))
    return float(np.trapz(ys, xs))  # type: ignore[attr-defined]  # pylint: disable=no-member


def _safe_subtract(lhs: np.ndarray, rhs: np.ndarray) -> np.ndarray:
    """Subtract rhs from lhs on mutually finite entries (NaN elsewhere)."""
    valid = np.isfinite(lhs) & np.isfinite(rhs)
    out = np.full(lhs.shape, np.nan, dtype=np.float64)
    out[valid] = lhs[valid] - rhs[valid]
    return out


def _finite_trapezoid(vals: np.ndarray, wls: np.ndarray) -> tuple[float, float]:
    """Integrate adjacent finite (wl, val) pairs without bridging NaN/Inf gaps."""
    if wls.size < 2:
        return (0.0, 0.0)
    finite = np.isfinite(wls) & np.isfinite(vals)
    seg = finite[:-1] & finite[1:]
    if not np.any(seg):
        return (0.0, 0.0)
    dx = wls[1:][seg] - wls[:-1][seg]
    span = float(np.sum(dx[dx > 0.0]))
    area = float(np.sum(0.5 * (vals[:-1][seg] + vals[1:][seg]) * dx))
    return (area, span)


def _integrate_window_segment(
    run_wls: np.ndarray, run_vals: np.ndarray, lo: float, hi: float
) -> float:
    interior = (run_wls > lo) & (run_wls < hi)
    xs = np.concatenate(([lo], run_wls[interior], [hi]))
    ys = np.concatenate((
        [float(np.interp(lo, run_wls, run_vals))],
        run_vals[interior],
        [float(np.interp(hi, run_wls, run_vals))],
    ))
    return _trapezoid(ys, xs)


def align_series(target_wls: np.ndarray, source: SpectrumSeries) -> np.ndarray:
    """Align source values onto target_wls via linear interpolation (NaN outside overlap)."""
    if source.wavelengths.size == 0:
        return np.full(target_wls.shape, np.nan, dtype=np.float64)
    if (
        target_wls.shape == source.wavelengths.shape
        and np.array_equal(target_wls, source.wavelengths)
    ):
        return source.values
    return np.interp(
        target_wls,
        source.wavelengths,
        source.values,
        left=np.nan,
        right=np.nan,
    )


def eval_at_wavelength(series: SpectrumSeries, wavelength: float) -> float | None:
    """Evaluate a sorted SpectrumSeries at wavelength via linear interpolation."""
    if series.empty or series.bounds is None or not np.isfinite(wavelength):
        return None
    if wavelength < series.bounds.x_min or wavelength > series.bounds.x_max:
        return None
    val = float(np.interp(wavelength, series.wavelengths, series.values))
    return val if np.isfinite(val) else None


def _eval_window_gapped(
    all_wls: np.ndarray,
    all_vals: np.ndarray,
    finite: np.ndarray,
    lo_req: float,
    hi_req: float,
) -> float | None:
    """Evaluate window mean over contiguous finite runs without bridging NaN/Inf gaps."""
    padded = np.concatenate(([False], finite, [False]))
    total_area = 0.0
    total_len = 0.0
    for start, stop in zip(
        np.flatnonzero(~padded[:-1] & padded[1:]),
        np.flatnonzero(padded[:-1] & ~padded[1:]),
    ):
        seg_lo = max(lo_req, float(all_wls[start]))
        seg_hi = min(hi_req, float(all_wls[stop - 1]))
        if seg_hi > seg_lo:
            total_area += _integrate_window_segment(
                all_wls[start:stop], all_vals[start:stop], seg_lo, seg_hi
            )
            total_len += seg_hi - seg_lo
    if total_len > 0.0:
        return total_area / total_len
    in_window = finite & (all_wls >= lo_req) & (all_wls <= hi_req)
    return float(np.mean(all_vals[in_window])) if np.any(in_window) else None


def eval_window_at_wavelength(
    series: SpectrumSeries, wavelength: float, delta: float = 0.0
) -> float | None:
    """Evaluate the mean value of series over [wavelength - delta, wavelength + delta]."""
    if series.empty or not np.isfinite(wavelength) or not np.isfinite(delta):
        return None
    eff_delta = max(0.0, float(delta))
    if eff_delta == 0.0:
        return eval_at_wavelength(series, float(wavelength))

    finite = np.isfinite(series.wavelengths) & np.isfinite(series.values)
    if not np.any(finite):
        return None
    lo_req = float(wavelength) - eff_delta
    hi_req = float(wavelength) + eff_delta
    if not np.all(finite):
        return _eval_window_gapped(series.wavelengths, series.values, finite, lo_req, hi_req)

    lo = max(lo_req, float(series.wavelengths[0]))
    hi = min(hi_req, float(series.wavelengths[-1]))
    result: float | None = None
    if hi == lo:
        val = float(np.interp(lo, series.wavelengths, series.values))
        result = val if np.isfinite(val) else None
    elif hi > lo:
        result = _integrate_window_segment(series.wavelengths, series.values, lo, hi) / (hi - lo)
    return result


def build_scaled_series(wavelengths: np.ndarray, values: np.ndarray) -> SpectrumSeries:
    """Build a read-only SpectrumSeries preserving NaN gaps with finite-only bounds."""
    wls = np.array(wavelengths, dtype=np.float64, copy=True)
    vals = np.array(values, dtype=np.float64, copy=True)
    if wls.size != vals.size:
        size = min(wls.size, vals.size)
        wls, vals = wls[:size], vals[:size]

    finite = np.isfinite(wls) & np.isfinite(vals)
    if not np.any(finite):
        empty = np.empty(0, dtype=np.float64)
        empty.setflags(write=False)
        return SpectrumSeries(empty, empty, None)

    vals[~finite] = np.nan
    wls.setflags(write=False)
    vals.setflags(write=False)

    finite_wls = wls[finite]
    finite_vals = vals[finite]
    pos = finite_vals[finite_vals > 0]
    bounds = SpectrumBounds(
        x_min=float(finite_wls[0]),
        x_max=float(finite_wls[-1]),
        y_min=float(finite_vals.min()),
        y_min_pos=float(pos.min()) if pos.size else None,
        y_max=float(finite_vals.max()),
    )
    return SpectrumSeries(wls, vals, bounds)


def subtract_dark_series(
    series: SpectrumSeries,
    dark_series: SpectrumSeries,
) -> SpectrumSeries:
    """Subtract dark_series from series (preserving negative noise, NaN outside overlap)."""
    if series.empty or dark_series.empty:
        return series
    dark_aligned = align_series(series.wavelengths, dark_series)
    return build_scaled_series(series.wavelengths, _safe_subtract(series.values, dark_aligned))


def _subtract_dark_spd(
    spd: dict[int, float],
    wavelength_range: range,
    dark: Spectrum,
) -> tuple[dict[int, float], range]:
    if not spd:
        return spd, wavelength_range
    dark_spd = dark.series(raw=False)
    if dark_spd.empty:
        dark_spd = dark.series(raw=True)
    if dark_spd.empty:
        return spd, wavelength_range
    sorted_items = sorted(spd.items(), key=lambda kv: kv[0])
    keys = [k for k, _v in sorted_items]
    vals = np.array([v for _k, v in sorted_items], dtype=np.float64)
    diff = _safe_subtract(vals, align_series(np.array(keys, dtype=np.float64), dark_spd))
    finite = np.isfinite(diff)
    kept_keys = [k for k, ok in zip(keys, finite) if ok]
    new_spd = {k: float(d) for k, d, ok in zip(keys, diff, finite) if ok}
    new_range = wavelength_range
    if len(kept_keys) != len(keys):
        new_range = range(int(kept_keys[0]), int(kept_keys[-1]) + 1) if kept_keys else range(0, 0)
    return new_spd, new_range


def subtract_dark_spectrum(spectrum: Spectrum, dark: Spectrum) -> Spectrum:
    """Return a copy of spectrum with dark subtracted on both 1 nm spd and raw grids."""
    new_spd, new_range = _subtract_dark_spd(spectrum.spd, spectrum.wavelength_range, dark)

    new_raw_wls = spectrum.wavelengths_raw
    new_raw_vals = spectrum.spd_raw
    spec_raw = spectrum.series(raw=True)
    if not spec_raw.empty:
        dark_raw = dark.series(raw=True)
        if dark_raw.empty:
            dark_raw = dark.series(raw=False)
        if not dark_raw.empty:
            diff_raw = _safe_subtract(spec_raw.values, align_series(spec_raw.wavelengths, dark_raw))
            finite_raw = np.isfinite(diff_raw)
            new_raw_wls = spec_raw.wavelengths[finite_raw].tolist()
            new_raw_vals = diff_raw[finite_raw].tolist()

    return replace(
        spectrum,
        spd=new_spd,
        wavelength_range=new_range,
        wavelengths_raw=new_raw_wls,
        spd_raw=new_raw_vals,
    )


def _scale_ratio(
    series: SpectrumSeries,
    ref_series: SpectrumSeries,
) -> tuple[SpectrumSeries, bool]:
    """Divide series by ref_series (interpolated if needed) with zero masking."""
    finite_ref = ref_series.values[np.isfinite(ref_series.values)]
    max_abs_ref = float(np.max(np.abs(finite_ref))) if finite_ref.size else 0.0
    if not np.isfinite(max_abs_ref) or max_abs_ref == 0.0:
        return (series, False)

    ref_aligned = align_series(series.wavelengths, ref_series)

    eps = max(1e-12, 1e-6 * max_abs_ref)
    valid = (
        np.isfinite(series.values)
        & np.isfinite(ref_aligned)
        & (np.abs(ref_aligned) > eps)
    )
    scaled = np.full(series.values.shape, np.nan, dtype=np.float64)
    scaled[valid] = series.values[valid] / ref_aligned[valid]
    return (build_scaled_series(series.wavelengths, scaled), True)


def _scale_absorbance(
    series: SpectrumSeries,
    ref_series: SpectrumSeries,
) -> tuple[SpectrumSeries, bool]:
    """Compute absorbance OD = -log10(I / R) with positive/noise floor masking."""
    finite_ref = ref_series.values[np.isfinite(ref_series.values)]
    max_pos_ref = float(np.max(finite_ref)) if finite_ref.size else 0.0
    if not np.isfinite(max_pos_ref) or max_pos_ref <= 0.0:
        return (series, False)

    ref_aligned = align_series(series.wavelengths, ref_series)
    ref_eps = max(1e-12, 1e-6 * max_pos_ref)
    valid = (
        np.isfinite(ref_aligned)
        & (ref_aligned > ref_eps)
        & np.isfinite(series.values)
        & (series.values > 0.0)
    )
    scaled = np.full(series.values.shape, np.nan, dtype=np.float64)
    if np.any(valid):
        valid_idx = np.flatnonzero(valid)
        trans = series.values[valid_idx] / ref_aligned[valid_idx]
        good = trans > 1e-6
        if np.any(good):
            od = -np.log10(trans[good])
            od = np.where(od == 0.0, 0.0, od)
            scaled[valid_idx[good]] = od
    return (build_scaled_series(series.wavelengths, scaled), True)


def _scale_difference(
    series: SpectrumSeries,
    ref_series: SpectrumSeries,
) -> tuple[SpectrumSeries, bool]:
    """Subtract aligned ref_series from series (I - ref)."""
    diff = _safe_subtract(series.values, align_series(series.wavelengths, ref_series))
    return (build_scaled_series(series.wavelengths, diff), True)


def _scale_peak(series: SpectrumSeries) -> tuple[SpectrumSeries, bool]:
    """Normalize series so its maximum finite value equals 1.0 (reference-free)."""
    finite = np.isfinite(series.values)
    finite_vals = series.values[finite]
    peak = float(np.max(finite_vals)) if finite_vals.size else 0.0
    if not np.isfinite(peak) or peak <= 1e-12:
        return (build_scaled_series(np.empty(0), np.empty(0)), True)
    scaled = np.full(series.values.shape, np.nan, dtype=np.float64)
    scaled[finite] = series.values[finite] / peak
    return (build_scaled_series(series.wavelengths, scaled), True)


def _scale_area(series: SpectrumSeries) -> tuple[SpectrumSeries, bool]:
    """Normalize series so its trapezoidal area over wavelength equals 1.0 (reference-free)."""
    area, span = _finite_trapezoid(series.values, series.wavelengths)
    if span <= 0.0 or not np.isfinite(area) or area <= 1e-12:
        return (build_scaled_series(np.empty(0), np.empty(0)), True)
    finite = np.isfinite(series.wavelengths) & np.isfinite(series.values)
    scaled = np.full(series.values.shape, np.nan, dtype=np.float64)
    scaled[finite] = series.values[finite] / area
    return (build_scaled_series(series.wavelengths, scaled), True)


def _scale_match(
    series: SpectrumSeries,
    ref_series: SpectrumSeries,
    match_wavelength: float | None,
    match_delta: float = 0.0,
) -> tuple[SpectrumSeries, bool]:
    """Scale series to match ref_series mean intensity over match_wavelength ± match_delta."""
    if match_wavelength is None:
        return (series, False)

    ref_val = eval_window_at_wavelength(ref_series, float(match_wavelength), match_delta)
    if ref_val is None or not np.isfinite(ref_val) or ref_val <= 1e-12:
        return (series, False)

    spec_val = eval_window_at_wavelength(series, float(match_wavelength), match_delta)
    eps = max(1e-12, 1e-9 * ref_val)
    if spec_val is None or not np.isfinite(spec_val) or spec_val <= eps:
        return (build_scaled_series(np.empty(0), np.empty(0)), True)

    factor = ref_val / spec_val
    finite = np.isfinite(series.values)
    scaled = np.full(series.values.shape, np.nan, dtype=np.float64)
    scaled[finite] = series.values[finite] * factor
    return (build_scaled_series(series.wavelengths, scaled), True)


def scale_series_against_reference(
    series: SpectrumSeries,
    ref_series: SpectrumSeries | None,
    *,
    mode: str,
    match_wavelength: float | None = None,
    match_delta: float = 0.0,
) -> tuple[SpectrumSeries, bool]:
    """Transform series according to mode (reference-free or relative to ref_series).

    Returns ``(resulting_series, scaling_applied)``.
    """
    if mode not in VALID_REFERENCE_MODES:
        raise ValueError(f"Invalid reference mode: {mode!r}")

    if mode == 'none' or series.empty:
        return (series, False)
    if mode == 'peak':
        return _scale_peak(series)
    if mode == 'area':
        return _scale_area(series)
    if ref_series is None or ref_series.empty:
        return (series, False)

    ref_handlers = {
        'ratio': _scale_ratio,
        'absorbance': _scale_absorbance,
        'difference': _scale_difference,
        'match': lambda s, r: _scale_match(s, r, match_wavelength, match_delta=match_delta),
    }
    return ref_handlers[mode](series, ref_series)
