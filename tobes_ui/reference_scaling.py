"""Pure NumPy reference-spectrum scaling helpers."""

from typing import Literal

import numpy as np

from .spectrometer import SpectrumBounds, SpectrumSeries

ReferenceMode = Literal['none', 'ratio', 'match']
VALID_REFERENCE_MODES: tuple[str, ...] = ('none', 'ratio', 'match')


def eval_at_wavelength(series: SpectrumSeries, wavelength: float) -> float | None:
    """Evaluate a sorted SpectrumSeries at wavelength via linear interpolation."""
    if series.empty or series.bounds is None or not np.isfinite(wavelength):
        return None
    if wavelength < series.bounds.x_min or wavelength > series.bounds.x_max:
        return None
    return float(np.interp(wavelength, series.wavelengths, series.values))


def build_scaled_series(wavelengths: np.ndarray, values: np.ndarray) -> SpectrumSeries:
    """Build a read-only SpectrumSeries preserving NaN gaps with finite-only bounds."""
    wls = np.array(wavelengths, dtype=np.float64, copy=True)
    vals = np.array(values, dtype=np.float64, copy=True)
    if wls.size != vals.size:
        size = min(wls.size, vals.size)
        wls, vals = wls[:size], vals[:size]

    finite = np.isfinite(vals)
    if not np.any(finite):
        empty = np.empty(0, dtype=np.float64)
        empty.setflags(write=False)
        return SpectrumSeries(empty, empty, None)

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


def _scale_ratio(
    series: SpectrumSeries,
    ref_series: SpectrumSeries,
) -> tuple[SpectrumSeries, bool]:
    """Divide series by ref_series (interpolated if needed) with zero masking."""
    max_abs_ref = float(np.max(np.abs(ref_series.values)))
    if not np.isfinite(max_abs_ref) or max_abs_ref == 0.0:
        return (series, False)

    if (
        series.wavelengths.shape == ref_series.wavelengths.shape
        and np.array_equal(series.wavelengths, ref_series.wavelengths)
    ):
        ref_aligned = ref_series.values
    else:
        ref_aligned = np.interp(
            series.wavelengths,
            ref_series.wavelengths,
            ref_series.values,
            left=np.nan,
            right=np.nan,
        )

    eps = max(1e-12, 1e-6 * max_abs_ref)
    valid = np.isfinite(ref_aligned) & (np.abs(ref_aligned) > eps)
    scaled = np.full(series.values.shape, np.nan, dtype=np.float64)
    scaled[valid] = series.values[valid] / ref_aligned[valid]
    return (build_scaled_series(series.wavelengths, scaled), True)


def _scale_match(
    series: SpectrumSeries,
    ref_series: SpectrumSeries,
    match_wavelength: float | None,
) -> tuple[SpectrumSeries, bool]:
    """Scale series to match ref_series intensity at match_wavelength."""
    if match_wavelength is None:
        return (series, False)

    ref_val = eval_at_wavelength(ref_series, float(match_wavelength))
    if ref_val is None or not np.isfinite(ref_val) or abs(ref_val) <= 1e-12:
        return (series, False)

    spec_val = eval_at_wavelength(series, float(match_wavelength))
    eps = max(1e-12, 1e-9 * abs(ref_val))
    if spec_val is None or not np.isfinite(spec_val) or abs(spec_val) <= eps:
        return (build_scaled_series(np.empty(0), np.empty(0)), True)

    factor = ref_val / spec_val
    return (build_scaled_series(series.wavelengths, series.values * factor), True)


def scale_series_against_reference(
    series: SpectrumSeries,
    ref_series: SpectrumSeries | None,
    *,
    mode: str,
    match_wavelength: float | None = None,
) -> tuple[SpectrumSeries, bool]:
    """Scale series against ref_series according to mode ('none', 'ratio', or 'match').

    Returns ``(resulting_series, scaling_applied)``.
    """
    if mode not in VALID_REFERENCE_MODES:
        raise ValueError(f"Invalid reference mode: {mode!r}")

    if mode == 'none' or ref_series is None or ref_series.empty or series.empty:
        return (series, False)

    if mode == 'ratio':
        return _scale_ratio(series, ref_series)

    return _scale_match(series, ref_series, match_wavelength)
