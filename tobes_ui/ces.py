"""TM-30-18 Color Evaluation Samples (CES01-CES99) colorimetry calculations."""

from dataclasses import dataclass
import math

from colour.algebra import Extrapolator
from colour.appearance import VIEWING_CONDITIONS_CIECAM02, XYZ_to_CIECAM02
from colour.colorimetry import (
    MSDS_CMFS,
    SDS_ILLUMINANTS,
    SpectralShape,
    reshape_msds,
    sd_blackbody,
    sd_to_XYZ,
)
from colour.models import (
    JMh_CIECAM02_to_CAM02UCS,
    UCS_to_uv,
    XYZ_to_UCS,
    XYZ_to_sRGB,
    XYZ_to_xy,
)
from colour.quality import colour_fidelity_index_ANSIIESTM3018
from colour.quality.cfi2017 import (
    delta_E_to_R_f,
    load_TCS_CIE2017,
    tcs_colorimetry_data,
)
from colour.quality.tm3018 import (
    ColourQuality_Specification_ANSIIESTM3018,
    averages_area,
)
from colour.temperature import uv_to_CCT
from colour.utilities import domain_range_scale, tstack
import numpy as np

from .common import safe_colour_eval, spectrum_to_sd_and_xyz, validate_colorimetry_series
from .illuminants import REFERENCE_ILLUMINANTS

CES_COUNT = 99
CES_LABELS: tuple[str, ...] = tuple(f'CES{i:02d}' for i in range(1, CES_COUNT + 1))

CES_REF_MODES: tuple[str, ...] = ('auto', 'history', 'illuminant', 'blackbody')
CES_DEFAULT_REF_MODE = 'auto'
CES_ILLUMINANTS: tuple[str, ...] = tuple(
    spec.illuminant_name for spec in REFERENCE_ILLUMINANTS
)
CES_DEFAULT_ILLUMINANT = 'D65'
CES_BLACKBODY_TEMP_LIMITS: tuple[int, int] = (1000, 25000)
CES_DEFAULT_BLACKBODY_TEMP = 2700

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
_NUM_HUE_BINS = 16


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


def _validate_series(series, prefix: str, *, dark_active: bool = False) -> str | None:
    err = validate_colorimetry_series(series, vis_min=380.0, dark_active=dark_active)
    return f'{prefix}\n({err})' if err is not None else None


def _validate_ces_series(series, *, dark_active: bool = False) -> str | None:
    return _validate_series(series, 'CES unavailable', dark_active=dark_active)


def _validate_ref_series(series) -> str | None:
    return _validate_series(series, 'CES reference unavailable')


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


def _select_common_shape(sd_test, sd_ref) -> SpectralShape:
    """Choose a 1 nm or 5 nm 380-780 nm integration grid covering both SPDs."""
    for sd in (sd_test, sd_ref):
        interval = sd.shape.interval
        if interval is not None and math.isfinite(float(interval)) and float(interval) <= 2.0:
            return SpectralShape(380, 780, 1)
    return SpectralShape(380, 780, 5)


def _compute_rg(
    test_jpapbp: np.ndarray, ref_jpapbp: np.ndarray, bins: np.ndarray
) -> float | None:
    """Compute gamut index Rg from 16 hue-bin mean a'b' coordinates."""
    avg_test = np.empty((_NUM_HUE_BINS, 2), dtype=np.float64)
    avg_ref = np.empty((_NUM_HUE_BINS, 2), dtype=np.float64)
    for idx in range(_NUM_HUE_BINS):
        mask = bins == idx
        if not np.any(mask):
            return None
        avg_test[idx] = np.mean(test_jpapbp[mask, 1:], axis=0)
        avg_ref[idx] = np.mean(ref_jpapbp[mask, 1:], axis=0)
    if not (np.all(np.isfinite(avg_test)) and np.all(np.isfinite(avg_ref))):
        return None
    ref_area = float(averages_area(avg_ref))
    if not math.isfinite(ref_area) or ref_area <= 0.0:
        return None
    rg = float(100.0 * averages_area(avg_test) / ref_area)
    return rg if math.isfinite(rg) else None


def _optional_cct_duv(xyz: np.ndarray) -> tuple[float, float]:
    """Return Ohno 2013 (CCT, Duv) within 1-25 kK, or (nan, nan) if unavailable."""
    try:
        cct_val, duv_val = uv_to_CCT(
            UCS_to_uv(XYZ_to_UCS(xyz)), method='Ohno 2013', start=1000, end=25000
        )
        cct = float(cct_val)
        duv = float(duv_val)
    except (TypeError, ValueError, ZeroDivisionError, FloatingPointError):
        return (math.nan, math.nan)
    if (
        math.isfinite(cct)
        and math.isfinite(duv)
        and _CES_MIN_CCT <= cct <= _CES_MAX_CCT
    ):
        return (cct, duv)
    return (math.nan, math.nan)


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

    hue_bins = tuple(max(1, min(_NUM_HUE_BINS, int(b) + 1)) for b in bins)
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


def _compute_whitepoints_10deg(sd_test, sd_ref, shape, cmfs_10):
    """Return Y=100 XYZ and xy 10-degree whitepoints for test and reference SPDs."""
    xyz_t = np.asarray(
        sd_to_XYZ(sd_test.values, cmfs_10, shape=shape, method='Integration'),
        dtype=np.float64,
    )
    xyz_r = np.asarray(
        sd_to_XYZ(sd_ref.values, cmfs_10, shape=shape, method='Integration'),
        dtype=np.float64,
    )
    if (
        not (np.all(np.isfinite(xyz_t)) and np.all(np.isfinite(xyz_r)))
        or xyz_t[1] <= 0.0
        or xyz_r[1] <= 0.0
    ):
        return None
    xyz_w_test = xyz_t * (100.0 / xyz_t[1])
    xyz_w_ref = xyz_r * (100.0 / xyz_r[1])
    with domain_range_scale('1'):
        xy_w_test = np.asarray(XYZ_to_xy(xyz_w_test), dtype=np.float64)
        xy_w_ref = np.asarray(XYZ_to_xy(xyz_w_ref), dtype=np.float64)
    if not (np.all(np.isfinite(xy_w_test)) and np.all(np.isfinite(xy_w_ref))):
        return None
    return xyz_w_ref, xy_w_test, xy_w_ref


def _build_custom_metrics(  # pylint: disable=too-many-locals
    data_test,
    data_ref,
    whitepoints,
    cct_duv: tuple[float, float],
    *,
    adapt: bool,
) -> CESMetrics | None:
    """Build ``CESMetrics`` from aligned test/reference TCS colorimetry data."""
    xyz_w_ref, xy_w_test, xy_w_ref = whitepoints
    test_xyz = np.asarray(data_test.XYZ, dtype=np.float64)
    ref_xyz = np.asarray(data_ref.XYZ, dtype=np.float64)
    ref_jpapbp = np.asarray(data_ref.Jpapbp, dtype=np.float64)
    ref_jmh = np.asarray(data_ref.JMh, dtype=np.float64)

    if adapt:
        test_jpapbp = np.asarray(data_test.Jpapbp, dtype=np.float64)
        test_srgb_xy = xy_w_test
    else:
        cam_un = XYZ_to_CIECAM02(
            test_xyz,
            xyz_w_ref,
            100,
            20,
            VIEWING_CONDITIONS_CIECAM02['Average'],
            discount_illuminant=True,
            compute_H=False,
        )
        test_jpapbp = np.asarray(
            JMh_CIECAM02_to_CAM02UCS(tstack([cam_un.J, cam_un.M, cam_un.h])),
            dtype=np.float64,
        )
        test_srgb_xy = xy_w_ref

    bins = np.clip(np.floor(ref_jmh[:, 2] / 22.5).astype(np.int64), 0, _NUM_HUE_BINS - 1)
    delta_e = np.linalg.norm(test_jpapbp - ref_jpapbp, axis=1)
    r_s = np.asarray(delta_E_to_R_f(delta_e), dtype=np.float64)
    if not _valid_ces_arrays(r_s, bins, (test_xyz, ref_xyz, test_jpapbp, ref_jpapbp)):
        return None
    if not np.all(np.isfinite(delta_e)):
        return None

    rf = float(delta_E_to_R_f(np.mean(delta_e)))
    rg = _compute_rg(test_jpapbp, ref_jpapbp, bins)
    if not math.isfinite(rf) or rg is None:
        return None

    ref_srgb = _xyz_to_clipped_srgb(ref_xyz, xy_w_ref)
    test_srgb = _xyz_to_clipped_srgb(test_xyz, test_srgb_xy)
    if ref_srgb is None or test_srgb is None:
        return None

    return CESMetrics(
        cct=cct_duv[0],
        duv=cct_duv[1],
        rf=rf,
        rg=rg,
        r_values=tuple(float(v) for v in r_s),
        delta_e=tuple(float(v) for v in delta_e),
        hue_bins=tuple(int(b) + 1 for b in bins),
        ref_srgb=ref_srgb,
        test_srgb=test_srgb,
    )


def _xyz_error_msg(prefix: str, *, dark_active: bool) -> str:
    reason = (
        'non-positive tristimulus XYZ — check dark'
        if dark_active
        else 'non-positive tristimulus XYZ'
    )
    return f'{prefix}\n({reason})'


def _evaluate_ces_custom_spd(
    spectrum, sd_ref_raw, *, adapt: bool, dark_active: bool = False
) -> CESEval:
    sd_xyz = spectrum_to_sd_and_xyz(spectrum, strictly_positive=False)
    if sd_xyz is None:
        return CESEval(
            metrics=None, error=_xyz_error_msg('CES unavailable', dark_active=dark_active)
        )
    spd, xyz = sd_xyz

    shape = _select_common_shape(spd, sd_ref_raw)
    sd_test_aligned = _align_sd_zero_padded(spd, shape)
    sd_ref_aligned = _align_sd_zero_padded(sd_ref_raw, shape)
    cmfs_10 = reshape_msds(
        MSDS_CMFS['CIE 1964 10 Degree Standard Observer'], shape, copy=False
    )
    whitepoints = _compute_whitepoints_10deg(sd_test_aligned, sd_ref_aligned, shape, cmfs_10)
    if whitepoints is None:
        return CESEval(metrics=None, error='CES unavailable for this spectrum')

    data_test, data_ref = tcs_colorimetry_data(
        [sd_test_aligned, sd_ref_aligned], load_TCS_CIE2017(shape), cmfs_10
    )
    metrics = _build_custom_metrics(
        data_test,
        data_ref,
        whitepoints,
        _optional_cct_duv(xyz),
        adapt=adapt,
    )
    if metrics is None:
        return CESEval(metrics=None, error='CES unavailable for this spectrum')
    return CESEval(metrics=metrics)


def _evaluate_ces_spd(spectrum, *, dark_active: bool = False) -> CESEval:
    sd_xyz = spectrum_to_sd_and_xyz(spectrum, strictly_positive=True)
    if sd_xyz is None:
        return CESEval(
            metrics=None, error=_xyz_error_msg('CES unavailable', dark_active=dark_active)
        )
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


def clamp_ces_blackbody_temp(raw_temp) -> int:
    """Parse and clamp a blackbody reference temperature to valid Kelvin bounds."""
    try:
        fval = float(raw_temp)
    except (TypeError, ValueError):
        return CES_DEFAULT_BLACKBODY_TEMP
    if not math.isfinite(fval):
        return CES_DEFAULT_BLACKBODY_TEMP
    lo, hi = CES_BLACKBODY_TEMP_LIMITS
    return max(lo, min(hi, int(round(fval))))


def format_tm30_reference_label(  # pylint: disable=too-many-arguments
    ref_mode: str,
    *,
    illuminant: str = CES_DEFAULT_ILLUMINANT,
    blackbody_temp: int = CES_DEFAULT_BLACKBODY_TEMP,
    ref_spectrum=None,
    adapt: bool = True,
    max_len: int = 28,
) -> str | None:
    """Format a compact display label for a non-auto TM-30 / CES reference."""
    if ref_mode == 'auto':
        return None
    if ref_mode == 'illuminant':
        label = illuminant
    elif ref_mode == 'blackbody':
        label = f'BB {clamp_ces_blackbody_temp(blackbody_temp)} K'
    else:
        raw_title = (
            (ref_spectrum.name or ref_spectrum.graph_title())
            if ref_spectrum is not None
            else 'History'
        )
        label = (
            f'{raw_title[:max_len - 3]}...'
            if len(raw_title) > max_len
            else raw_title
        )
    return label if adapt else f'{label} (unadapted)'


def _resolve_reference_sd(
    ref_mode: str,
    ref_illuminant: str,
    ref_blackbody_temp: int,
    ref_spectrum,
    sd_test=None,
):
    """Return ``(sd_ref, error)`` for custom TM-30 / CES reference modes."""
    result = (None, f'Unsupported CES reference mode: {ref_mode}')
    if ref_mode == 'illuminant':
        if ref_illuminant not in CES_ILLUMINANTS or ref_illuminant not in SDS_ILLUMINANTS:
            result = (None, f'Unsupported CES illuminant: {ref_illuminant}')
        else:
            result = (SDS_ILLUMINANTS[ref_illuminant], None)
    elif ref_mode == 'blackbody':
        interval = 5
        if sd_test is not None and sd_test.shape.interval is not None:
            iv = float(sd_test.shape.interval)
            if math.isfinite(iv) and iv <= 2.0:
                interval = 1
        temp = clamp_ces_blackbody_temp(ref_blackbody_temp)
        result = (sd_blackbody(temp, SpectralShape(380, 780, interval)), None)
    elif ref_mode == 'history':
        if ref_spectrum is None or ref_spectrum.series().empty:
            result = (None, 'No reference spectrum selected in History')
        else:
            ref_err = _validate_ref_series(ref_spectrum.series())
            result = (
                (None, ref_err)
                if ref_err is not None
                else (ref_spectrum.to_spectral_distribution(), None)
            )
    return result


def _build_tm30_custom_spec(  # pylint: disable=too-many-locals
    sd_test_aligned,
    sd_ref_aligned,
    data_test,
    data_ref,
    cct_duv: tuple[float, float],
) -> ColourQuality_Specification_ANSIIESTM3018 | None:
    """Build a TM-30-18 specification object from aligned test/ref colorimetry data."""
    test_jpapbp = np.asarray(data_test.Jpapbp, dtype=np.float64)
    ref_jpapbp = np.asarray(data_ref.Jpapbp, dtype=np.float64)
    ref_jmh = np.asarray(data_ref.JMh, dtype=np.float64)
    bins = np.clip(np.floor(ref_jmh[:, 2] / 22.5).astype(np.int64), 0, _NUM_HUE_BINS - 1)
    delta_e = np.linalg.norm(test_jpapbp - ref_jpapbp, axis=1)
    r_s = np.asarray(delta_E_to_R_f(delta_e), dtype=np.float64)

    avg_test = np.empty((_NUM_HUE_BINS, 2), dtype=np.float64)
    avg_ref = np.empty((_NUM_HUE_BINS, 2), dtype=np.float64)
    r_fs = np.empty(_NUM_HUE_BINS, dtype=np.float64)
    for idx in range(_NUM_HUE_BINS):
        mask = bins == idx
        if not np.any(mask):
            return None
        avg_test[idx] = np.mean(test_jpapbp[mask, 1:], axis=0)
        avg_ref[idx] = np.mean(ref_jpapbp[mask, 1:], axis=0)
        r_fs[idx] = float(delta_E_to_R_f(np.mean(delta_e[mask])))

    average_norms = np.linalg.norm(avg_ref, axis=1)
    ref_area = float(averages_area(avg_ref))
    if (
        not (
            np.all(np.isfinite(delta_e))
            and np.all(np.isfinite(r_s))
            and np.all(np.isfinite(avg_test))
            and np.all(np.isfinite(avg_ref))
            and np.all(np.isfinite(average_norms))
            and np.all(average_norms > 0.0)
            and math.isfinite(ref_area)
            and ref_area > 0.0
        )
    ):
        return None

    rf = float(delta_E_to_R_f(np.mean(delta_e)))
    rg = float(100.0 * averages_area(avg_test) / ref_area)
    angles = (22.5 * np.arange(_NUM_HUE_BINS, dtype=np.float64) + 11.25) / 180.0 * np.pi
    cosines, sines = np.cos(angles), np.sin(angles)
    a_deltas = avg_test[:, 0] - avg_ref[:, 0]
    b_deltas = avg_test[:, 1] - avg_ref[:, 1]
    r_cs = 100.0 * (a_deltas * cosines + b_deltas * sines) / average_norms
    r_hs = (-a_deltas * sines + b_deltas * cosines) / average_norms
    if not (
        math.isfinite(rf)
        and math.isfinite(rg)
        and np.all(np.isfinite(r_fs))
        and np.all(np.isfinite(r_cs))
        and np.all(np.isfinite(r_hs))
    ):
        return None

    return ColourQuality_Specification_ANSIIESTM3018(
        name=sd_test_aligned.name or '',
        sd_test=sd_test_aligned,
        sd_reference=sd_ref_aligned,
        R_f=rf,
        R_s=r_s,
        CCT=cct_duv[0],
        D_uv=cct_duv[1],
        colorimetry_data=(data_test, data_ref),
        R_g=rg,
        bins=bins,
        averages_test=avg_test,
        averages_reference=avg_ref,
        average_norms=average_norms,
        R_fs=r_fs,
        R_cs=r_cs,
        R_hs=r_hs,
    )


def _evaluate_tm30_custom_inner(spectrum, sd_ref_raw, *, dark_active: bool = False):
    sd_xyz = spectrum_to_sd_and_xyz(spectrum, strictly_positive=False)
    if sd_xyz is None:
        return None, _xyz_error_msg('TM-30 unavailable', dark_active=dark_active)
    spd, xyz = sd_xyz

    cct_duv = _optional_cct_duv(xyz)
    if not (math.isfinite(cct_duv[0]) and cct_duv[0] > 0.0 and math.isfinite(cct_duv[1])):
        return None, None

    shape = _select_common_shape(spd, sd_ref_raw)
    sd_test_aligned = _align_sd_zero_padded(spd, shape)
    sd_ref_aligned = _align_sd_zero_padded(sd_ref_raw, shape)
    cmfs_10 = reshape_msds(
        MSDS_CMFS['CIE 1964 10 Degree Standard Observer'], shape, copy=False
    )
    if _compute_whitepoints_10deg(sd_test_aligned, sd_ref_aligned, shape, cmfs_10) is None:
        return None, None

    data_test, data_ref = tcs_colorimetry_data(
        [sd_test_aligned, sd_ref_aligned], load_TCS_CIE2017(shape), cmfs_10
    )
    return (
        _build_tm30_custom_spec(
            sd_test_aligned, sd_ref_aligned, data_test, data_ref, cct_duv
        ),
        None,
    )


def evaluate_tm30_custom(  # pylint: disable=too-many-arguments
    spectrum,
    *,
    ref_mode: str,
    ref_illuminant: str = CES_DEFAULT_ILLUMINANT,
    ref_blackbody_temp: int = CES_DEFAULT_BLACKBODY_TEMP,
    ref_spectrum=None,
    dark_active: bool = False,
) -> tuple[ColourQuality_Specification_ANSIIESTM3018 | None, str | None]:
    """Evaluate a chromatically adapted TM-30-18 spec against a custom reference."""
    series_err = _validate_ces_series(spectrum.series(), dark_active=dark_active)
    if series_err is not None:
        return None, series_err.replace('CES unavailable', 'TM-30 unavailable', 1)

    sd_ref, ref_err = _resolve_reference_sd(
        ref_mode,
        ref_illuminant,
        ref_blackbody_temp,
        ref_spectrum,
        sd_test=spectrum.to_spectral_distribution() if ref_mode == 'blackbody' else None,
    )
    if ref_err is not None or sd_ref is None:
        return None, ref_err or 'TM-30 reference unavailable'

    res = safe_colour_eval(
        lambda: _evaluate_tm30_custom_inner(spectrum, sd_ref, dark_active=dark_active)
    )
    if res is None:
        return None, 'TM-30 unavailable for this spectrum'
    spec_full, err = res
    if spec_full is None:
        return None, err or 'TM-30 unavailable for this spectrum'
    return spec_full, None


def evaluate_ces(  # pylint: disable=too-many-arguments
    spectrum,
    *,
    ref_mode: str = CES_DEFAULT_REF_MODE,
    ref_illuminant: str = CES_DEFAULT_ILLUMINANT,
    ref_blackbody_temp: int = CES_DEFAULT_BLACKBODY_TEMP,
    ref_spectrum=None,
    adapt: bool = True,
    dark_active: bool = False,
) -> CESEval:
    """Evaluate TM-30-18 CES01-CES99 metrics and rendered sRGB pairs safely."""
    series_err = _validate_ces_series(spectrum.series(), dark_active=dark_active)
    if series_err is not None:
        return CESEval(metrics=None, error=series_err)

    if ref_mode == 'auto':
        result = safe_colour_eval(
            lambda: _evaluate_ces_spd(spectrum, dark_active=dark_active)
        )
    else:
        sd_ref, ref_err = _resolve_reference_sd(
            ref_mode,
            ref_illuminant,
            ref_blackbody_temp,
            ref_spectrum,
            sd_test=spectrum.to_spectral_distribution() if ref_mode == 'blackbody' else None,
        )
        if ref_err is not None or sd_ref is None:
            return CESEval(metrics=None, error=ref_err or 'CES reference unavailable')
        result = safe_colour_eval(
            lambda: _evaluate_ces_custom_spd(
                spectrum, sd_ref, adapt=adapt, dark_active=dark_active
            )
        )

    if result is None:
        return CESEval(metrics=None, error='CES unavailable for this spectrum')
    return result
