"""TM-30-18 Color Evaluation Samples (CES01-CES99) colorimetry calculations."""

from dataclasses import dataclass
import math

from colour.algebra import Extrapolator
from colour.colorimetry import MSDS_CMFS, reshape_msds, sd_to_XYZ
from colour.models import UCS_to_uv, XYZ_to_UCS, XYZ_to_sRGB, XYZ_to_xy
from colour.quality import colour_fidelity_index_ANSIIESTM3018
from colour.temperature import uv_to_CCT
from colour.utilities import domain_range_scale
import numpy as np

from .common import safe_colour_eval, spectrum_to_sd_and_xyz

CES_COUNT = 99
CES_LABELS: tuple[str, ...] = tuple(f'CES{i:02d}' for i in range(1, CES_COUNT + 1))

# Canonical ANSI/IES TM-30-18 hex colors for CES01-CES99.
CES_BAR_COLORS: tuple[str, ...] = (
    '#F1BDCD', '#CA6183', '#573A40', '#CD8791', '#AD3F55', '#925F62', '#933440',
    '#8C3942', '#413D3E', '#FA8070', '#C35644', '#DA604A', '#824E39', '#BCA89F',
    '#C29A89', '#8D593C', '#915E3F', '#99745B', '#D39257', '#D07F2C', '#FEB45F',
    '#EFA248', '#F0DFBD', '#FED586', '#D0981E', '#FED06A', '#B5AC81', '#645D37',
    '#EAD163', '#9E9464', '#EBD969', '#C4B135', '#E6DE9C', '#99912C', '#61603A',
    '#C2C2AF', '#6D703B', '#D2D7A1', '#4B5040', '#6B7751', '#D3DCC3', '#88B33A',
    '#8EBF3E', '#3E3F3D', '#65984A', '#83A96E', '#92AE86', '#91CD8E', '#477746',
    '#568C6A', '#659477', '#276E49', '#008D62', '#B6E2D4', '#A5D9CD', '#39C4AD',
    '#00A18A', '#009786', '#B4E1D9', '#CDDDDC', '#99C1C0', '#909FA1', '#494D4E',
    '#009FA8', '#32636A', '#007788', '#007F95', '#66A0B2', '#687D88', '#75B6DB',
    '#1E5574', '#AAB9C3', '#3091C4', '#3B3E41', '#274D72', '#376FB8', '#496692',
    '#3B63AC', '#A0AED5', '#9293C8', '#61589D', '#D4D3E5', '#ACA6CA', '#3E3B45',
    '#5F5770', '#A08CC7', '#664782', '#A77AB5', '#6A4172', '#7D4983', '#C4BFC4',
    '#937391', '#AE91AA', '#764068', '#BF93B1', '#D7A9C5', '#9D587F', '#CE6997',
    '#AE4A79',
)

_CES_MIN_CCT = 1000.0
_CES_MAX_CCT = 25000.0


@dataclass(frozen=True)
class CESMetrics:  # pylint: disable=too-many-instance-attributes
    """Computed TM-30-18 CES01-CES99 metrics and rendered sRGB pairs."""

    cct: float
    duv: float
    rf: float
    rg: float
    r_values: tuple[float, ...]
    delta_e: tuple[float, ...]
    hue_bins: tuple[int, ...]
    ref_srgb: np.ndarray
    test_srgb: np.ndarray


@dataclass(frozen=True)
class CESEval:
    """Outcome of evaluating a spectrum for TM-30-18 CES chart display."""

    metrics: CESMetrics | None
    error: str | None = None


def _align_sd_zero_padded(sd, shape):
    """Copy and align ``sd`` onto ``shape`` with constant zero extrapolation."""
    aligned = sd.copy()
    if aligned.shape.start > shape.start or aligned.shape.end < shape.end:
        aligned.extrapolator = Extrapolator
        aligned.extrapolator_kwargs = {
            'method': 'constant',
            'left': 0.0,
            'right': 0.0,
        }
    aligned.align(shape=shape)
    if aligned.shape.boundaries != shape.boundaries:
        aligned.trim(shape)
    return aligned


def _illuminant_xy_10deg(sd, ref_shape, cmfs_10) -> np.ndarray:
    """Compute CIE 1964 10-degree observer chromaticity ``xy`` for ``sd``."""
    aligned_sd = _align_sd_zero_padded(sd, ref_shape)
    with domain_range_scale('1'):
        return np.asarray(XYZ_to_xy(sd_to_XYZ(aligned_sd, cmfs_10)), dtype=np.float64)


def _xyz_to_clipped_srgb(xyz: np.ndarray, illuminant_xy: np.ndarray) -> np.ndarray | None:
    """Convert CIE XYZ (Y=100 white) to read-only clipped sRGB in ``[0, 1]``."""
    srgb = np.asarray(
        XYZ_to_sRGB(
            xyz / 100.0,
            illuminant=illuminant_xy,
            chromatic_adaptation_transform='CAT02',
        ),
        dtype=np.float64,
    )
    if srgb.shape != (CES_COUNT, 3) or not np.all(np.isfinite(srgb)):
        return None
    clipped = np.clip(srgb, 0.0, 1.0)
    clipped.flags.writeable = False
    return clipped


def _validate_ces_series(series) -> str | None:
    if series.wavelengths.size < 2:
        return 'CES unavailable (need at least 2 wavelength samples)'
    if not (np.all(np.isfinite(series.wavelengths)) and np.all(np.isfinite(series.values))):
        return 'CES unavailable (non-finite spectral values)'
    if series.bounds.y_max <= 0.0:
        return 'CES unavailable (non-positive spectral values)'
    if series.bounds.x_max <= 380.0 or series.bounds.x_min >= 780.0:
        return 'CES unavailable (spectrum outside 380-780 nm)'
    return None


def _valid_ces_arrays(
    r_s: np.ndarray,
    bins: np.ndarray,
    arrays_3d: tuple[np.ndarray, ...],
) -> bool:
    """Return True if CES arrays have expected shapes and strictly finite values."""
    if r_s.shape != (CES_COUNT,) or bins.shape != (CES_COUNT,):
        return False
    if any(arr.shape != (CES_COUNT, 3) for arr in arrays_3d):
        return False
    return bool(np.all(np.isfinite(r_s)) and all(np.all(np.isfinite(a)) for a in arrays_3d))


def _extract_ces_metrics(spec_full) -> CESMetrics | None:  # pylint: disable=too-many-locals
    """Extract and validate ``CESMetrics`` from a TM-30 full specification."""
    rf = float(spec_full.R_f)
    rg = float(spec_full.R_g)
    cct = float(spec_full.CCT)
    duv = float(spec_full.D_uv)
    if not all(math.isfinite(v) for v in (rf, rg, cct, duv)):
        return None

    r_s = np.asarray(spec_full.R_s, dtype=np.float64)
    bins = np.asarray(spec_full.bins, dtype=np.int64)
    test_xyz = np.asarray(spec_full.colorimetry_data[0].XYZ, dtype=np.float64)
    ref_xyz = np.asarray(spec_full.colorimetry_data[1].XYZ, dtype=np.float64)
    test_jpapbp = np.asarray(spec_full.colorimetry_data[0].Jpapbp, dtype=np.float64)
    ref_jpapbp = np.asarray(spec_full.colorimetry_data[1].Jpapbp, dtype=np.float64)

    if not _valid_ces_arrays(r_s, bins, (test_xyz, ref_xyz, test_jpapbp, ref_jpapbp)):
        return None

    delta_e = np.linalg.norm(test_jpapbp - ref_jpapbp, axis=1)
    ref_shape = spec_full.sd_reference.shape
    cmfs_10 = reshape_msds(
        MSDS_CMFS['CIE 1964 10 Degree Standard Observer'], ref_shape, copy=False
    )
    xy_w_test = _illuminant_xy_10deg(spec_full.sd_test, ref_shape, cmfs_10)
    xy_w_ref = _illuminant_xy_10deg(spec_full.sd_reference, ref_shape, cmfs_10)
    if not (
        np.all(np.isfinite(delta_e))
        and np.all(np.isfinite(xy_w_test))
        and np.all(np.isfinite(xy_w_ref))
    ):
        return None

    test_srgb = _xyz_to_clipped_srgb(test_xyz, xy_w_test)
    ref_srgb = _xyz_to_clipped_srgb(ref_xyz, xy_w_ref)
    if test_srgb is None or ref_srgb is None:
        return None

    hue_bins = tuple(max(1, min(16, int(b) + 1)) for b in bins)
    return CESMetrics(
        cct=cct,
        duv=duv,
        rf=rf,
        rg=rg,
        r_values=tuple(float(v) for v in r_s),
        delta_e=tuple(float(v) for v in delta_e),
        hue_bins=hue_bins,
        ref_srgb=ref_srgb,
        test_srgb=test_srgb,
    )


def _evaluate_ces_spd(spectrum) -> CESEval:
    sd_xyz = spectrum_to_sd_and_xyz(spectrum, strictly_positive=True)
    if sd_xyz is None:
        return CESEval(metrics=None, error='CES unavailable for this spectrum')
    spd, xyz = sd_xyz

    uv = UCS_to_uv(XYZ_to_UCS(xyz))
    cct_val, _duv = uv_to_CCT(uv, method='Ohno 2013', start=1000, end=25000)
    cct = float(cct_val)
    if not math.isfinite(cct) or cct < _CES_MIN_CCT or cct > _CES_MAX_CCT:
        cct_str = f'{cct:.0f} K' if math.isfinite(cct) else 'n/a'
        return CESEval(
            metrics=None,
            error=f'CES unavailable (CCT={cct_str} outside 1000-25000 K)',
        )

    spec_full = colour_fidelity_index_ANSIIESTM3018(spd, True)
    metrics = _extract_ces_metrics(spec_full)
    if metrics is None:
        return CESEval(metrics=None, error='CES unavailable for this spectrum')
    return CESEval(metrics=metrics)


def evaluate_ces(spectrum) -> CESEval:
    """Evaluate TM-30-18 CES01-CES99 metrics and rendered sRGB pairs safely."""
    series_err = _validate_ces_series(spectrum.series())
    if series_err is not None:
        return CESEval(metrics=None, error=series_err)

    result = safe_colour_eval(lambda: _evaluate_ces_spd(spectrum))
    if result is None:
        return CESEval(metrics=None, error='CES unavailable for this spectrum')
    return result
