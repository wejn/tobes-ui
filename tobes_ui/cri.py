"""Color Rendering Index (CRI R1-R15, Ra, Re, CCT) colorimetry calculations."""

from dataclasses import dataclass
import math
import warnings

from colour.colorimetry import (
    MSDS_CMFS,
    SPECTRAL_SHAPE_DEFAULT,
    SpectralDistribution,
    reshape_msds,
    reshape_sd,
    sd_CIE_illuminant_D_series,
    sd_blackbody,
    sd_to_XYZ,
)
from colour.models import UCS_to_uv, XYZ_to_UCS, XYZ_to_xyY
from colour.quality import colour_rendering_index
from colour.temperature import CCT_to_xy_CIE_D, uv_to_CCT_Robertson1968
from colour.utilities import ColourRuntimeWarning, ColourUsageWarning, domain_range_scale
import numpy as np

from .common import ColourBug1426Workaround

CRI_LABELS: tuple[str, ...] = tuple(f'R{i}' for i in range(1, 16))

CRI_NAMES: tuple[str, ...] = (
    'Light greyish red',
    'Dark greyish yellow',
    'Strong yellow green',
    'Moderate yellowish green',
    'Light bluish green',
    'Light blue',
    'Light violet',
    'Light reddish purple',
    'Strong red',
    'Strong yellow',
    'Strong green',
    'Strong blue',
    'Light yellowish pink',
    'Moderate olive green',
    'Asian skin tone',
)

CRI_BAR_COLORS: tuple[str, ...] = (
    '#ba8980',
    '#a4915f',
    '#8b9e43',
    '#5aa374',
    '#67a0a5',
    '#7297c6',
    '#a289bf',
    '#bd87b0',
    '#b71e34',
    '#e9c836',
    '#0c8e64',
    '#004c91',
    '#eabea0',
    '#576537',
    '#bd917f',
)

# JIS Z 8726 / CIE 2024 TCS15 (Asian skin tone) 5 nm spectral reflectance factor.
_DATA_TCS15_JIS: dict[int, float] = {
    380: 0.131, 385: 0.139, 390: 0.147, 395: 0.153, 400: 0.158, 405: 0.162,
    410: 0.164, 415: 0.167, 420: 0.17, 425: 0.175, 430: 0.182, 435: 0.192,
    440: 0.203, 445: 0.212, 450: 0.221, 455: 0.229, 460: 0.236, 465: 0.243,
    470: 0.249, 475: 0.254, 480: 0.259, 485: 0.264, 490: 0.269, 495: 0.276,
    500: 0.284, 505: 0.291, 510: 0.296, 515: 0.298, 520: 0.296, 525: 0.289,
    530: 0.282, 535: 0.276, 540: 0.274, 545: 0.276, 550: 0.281, 555: 0.286,
    560: 0.291, 565: 0.289, 570: 0.286, 575: 0.28, 580: 0.285, 585: 0.314,
    590: 0.354, 595: 0.398, 600: 0.44, 605: 0.47, 610: 0.494, 615: 0.511,
    620: 0.524, 625: 0.535, 630: 0.544, 635: 0.552, 640: 0.559, 645: 0.565,
    650: 0.571, 655: 0.576, 660: 0.581, 665: 0.586, 670: 0.59, 675: 0.594,
    680: 0.599, 685: 0.603, 690: 0.606, 695: 0.61, 700: 0.612, 705: 0.614,
    710: 0.616, 715: 0.616, 720: 0.616, 725: 0.616, 730: 0.615, 735: 0.613,
    740: 0.612, 745: 0.61, 750: 0.609, 755: 0.608, 760: 0.607, 765: 0.607,
    770: 0.609, 775: 0.61, 780: 0.611,
}


@dataclass(frozen=True)
class CRIMetrics:
    """Computed CIE CRI metrics for a valid spectrum."""

    cct: float
    duv: float
    ra: float
    re: float
    r_values: tuple[float, ...]


@dataclass(frozen=True)
class CRIEval:
    """Outcome of evaluating a spectrum for CIE CRI metrics."""

    metrics: CRIMetrics | None
    error: str | None = None


def _von_kries_uv(
    uv_tcs: tuple[float, float],
    uv_test: tuple[float, float],
    uv_ref: tuple[float, float],
) -> tuple[float, float]:
    def _cd(u: float, v: float) -> tuple[float, float]:
        return (
            (4.0 - u - 10.0 * v) / v,
            (1.708 * v + 0.404 - 1.481 * u) / v,
        )

    c_t, d_t = _cd(float(uv_test[0]), float(uv_test[1]))
    c_r, d_r = _cd(float(uv_ref[0]), float(uv_ref[1]))
    c_i, d_i = _cd(float(uv_tcs[0]), float(uv_tcs[1]))
    cr_ct = c_r / c_t
    dr_dt = d_r / d_t
    denom = 16.518 + 1.481 * cr_ct * c_i - dr_dt * d_i
    return (
        (10.872 + 0.404 * cr_ct * c_i - 4.0 * dr_dt * d_i) / denom,
        5.52 / denom,
    )


def _tcs_uvw(
    xyz_tcs: np.ndarray,
    uv_ref: tuple[float, float],
    uv_override: tuple[float, float] | None = None,
) -> np.ndarray:
    y_val = float(XYZ_to_xyY(xyz_tcs)[-1])
    w_star = 25.0 * math.cbrt(y_val) - 17.0
    u_val, v_val = (
        uv_override
        if uv_override is not None
        else tuple(float(val) for val in UCS_to_uv(XYZ_to_UCS(xyz_tcs)))
    )
    return np.array(
        [
            13.0 * w_star * (u_val - float(uv_ref[0])),
            13.0 * w_star * (v_val - float(uv_ref[1])),
            w_star,
        ],
        dtype=np.float64,
    )


def _reference_sd(cct: float, shape) -> SpectralDistribution:
    if cct < 5000.0:
        return sd_blackbody(cct, shape)
    sd_ref = sd_CIE_illuminant_D_series(CCT_to_xy_CIE_D(cct))
    sd_ref.align(shape)
    return sd_ref


def _compute_tcs15_ri(sd_test: SpectralDistribution) -> float:
    """Compute CIE 13.3 R15 (JIS Z 8726 TCS15) when colour lacks CIE 2024."""
    cmfs = reshape_msds(
        MSDS_CMFS['CIE 1931 2 Degree Standard Observer'],
        SPECTRAL_SHAPE_DEFAULT,
        copy=False,
    )
    shape = cmfs.shape
    sd_aligned = reshape_sd(sd_test, shape, copy=False)
    sd_tcs15 = reshape_sd(
        SpectralDistribution(_DATA_TCS15_JIS, name='TCS15'), shape, copy=False
    )

    with domain_range_scale('1'):
        uv_t = UCS_to_uv(XYZ_to_UCS(sd_to_XYZ(sd_aligned, cmfs)))
    cct, _ = uv_to_CCT_Robertson1968(uv_t)
    sd_ref = _reference_sd(float(cct), shape)
    with domain_range_scale('1'):
        uv_r = UCS_to_uv(XYZ_to_UCS(sd_to_XYZ(sd_ref, cmfs)))

    xyz_tcs_t = sd_to_XYZ(sd_tcs15, cmfs, sd_aligned)
    xyz_tcs_r = sd_to_XYZ(sd_tcs15, cmfs, sd_ref)
    adapted_uv = _von_kries_uv(UCS_to_uv(XYZ_to_UCS(xyz_tcs_t)), uv_t, uv_r)
    uvw_t = _tcs_uvw(xyz_tcs_t, uv_r, uv_override=adapted_uv)
    uvw_r = _tcs_uvw(xyz_tcs_r, uv_r)
    return float(100.0 - 4.6 * np.linalg.norm(uvw_r - uvw_t))


def _compute_cri_r_values(spd: SpectralDistribution) -> tuple[float, tuple[float, ...]]:
    try:
        spec = colour_rendering_index(spd, additional_data=True, method='CIE 2024')
        r_vals = tuple(float(spec.Q_as[idx].Q_a) for idx in range(1, 16))
        return float(spec.Q_a), r_vals
    except (TypeError, ValueError, KeyError):
        spec = colour_rendering_index(spd, additional_data=True)
        r_1_to_14 = tuple(float(spec.Q_as[idx].Q_a) for idx in range(1, 15))
        r15 = _compute_tcs15_ri(spd)
        return float(spec.Q_a), (*r_1_to_14, r15)


def _validate_cri_series(series) -> str | None:
    if series.wavelengths.size < 2:
        return 'CRI unavailable (need at least 2 wavelength samples)'
    if not (np.all(np.isfinite(series.wavelengths)) and np.all(np.isfinite(series.values))):
        return 'CRI unavailable (non-finite spectral values)'
    if series.bounds.y_max <= 0.0:
        return 'CRI unavailable (non-positive spectral values)'
    if series.bounds.x_max <= 380.0 or series.bounds.x_min >= 780.0:
        return 'CRI unavailable (spectrum outside 380-780 nm)'
    return None


def _evaluate_cri_spd(spectrum) -> CRIMetrics | None:
    spd = spectrum.to_spectral_distribution()
    xyz = np.asarray(sd_to_XYZ(spd), dtype=np.float64)
    if (
        xyz.shape != (3,)
        or not np.all(np.isfinite(xyz))
        or xyz[1] <= 0.0
        or np.any(xyz < 0.0)
    ):
        return None

    cct_raw, duv_raw = uv_to_CCT_Robertson1968(UCS_to_uv(XYZ_to_UCS(xyz)))
    cct = float(cct_raw)
    duv = float(duv_raw)
    if not (math.isfinite(cct) and cct > 0.0 and math.isfinite(duv)):
        return None

    ra, r_values = _compute_cri_r_values(spd)
    re = float(np.mean(r_values))
    if not (
        math.isfinite(ra)
        and math.isfinite(re)
        and all(math.isfinite(val) for val in r_values)
    ):
        return None
    return CRIMetrics(cct=cct, duv=duv, ra=ra, re=re, r_values=r_values)


def evaluate_cri(spectrum) -> CRIEval:
    """Evaluate CCT, Duv, Ra, Re, and R1-R15 CRI values safely for ``spectrum``."""
    series_err = _validate_cri_series(spectrum.series())
    if series_err is not None:
        return CRIEval(metrics=None, error=series_err)

    with warnings.catch_warnings(), ColourBug1426Workaround():
        warnings.filterwarnings('ignore', category=ColourRuntimeWarning)
        warnings.filterwarnings('ignore', category=ColourUsageWarning)
        warnings.filterwarnings(
            'ignore', category=RuntimeWarning, module=r'^(colour|numpy)\b'
        )
        try:
            metrics = _evaluate_cri_spd(spectrum)
        except (
            ValueError,
            AssertionError,
            IndexError,
            TypeError,
            ZeroDivisionError,
            FloatingPointError,
        ):
            metrics = None
    if metrics is None:
        return CRIEval(metrics=None, error='CRI unavailable for this spectrum')
    return CRIEval(metrics=metrics)
