"""Configurable rainbow strip sources (built-in, CIE standard observers, custom Nx1 image)."""

from functools import lru_cache
from pathlib import Path

import colour
import numpy as np
from PIL import Image, UnidentifiedImageError

from tobes_ui.logger import LOGGER
from tobes_ui.rainbow import END, OVERSAMPLE, START, get_rainbow_for_range

DEFAULT_RAINBOW_MODE = 'default'

RAINBOW_MODES: tuple[tuple[str, str], ...] = (
    ('default', 'Built-in (default)'),
    ('cie_1931_2', 'CIE 1931 2° Standard Observer'),
    ('cie_1964_10', 'CIE 1964 10° Standard Observer'),
    ('cie_2015_2', 'CIE 2015 2° Standard Observer'),
    ('cie_2015_10', 'CIE 2015 10° Standard Observer'),
    ('custom', 'Custom image (N×1)'),
)

VALID_RAINBOW_MODES = frozenset(mode for mode, _label in RAINBOW_MODES)

_CIE_OBSERVER_NAMES = {
    'cie_1931_2': 'CIE 1931 2 Degree Standard Observer',
    'cie_1964_10': 'CIE 1964 10 Degree Standard Observer',
    'cie_2015_2': 'CIE 2015 2 Degree Standard Observer',
    'cie_2015_10': 'CIE 2015 10 Degree Standard Observer',
}


@lru_cache(maxsize=8)
def _cie_observer_strip(mode: str) -> np.ndarray:
    """Compute a cached ``(1, width, 3)`` sRGB rainbow strip for a CIE observer."""
    cmfs = colour.MSDS_CMFS[_CIE_OBSERVER_NAMES[mode]]
    width = (END - START) * OVERSAMPLE
    wls = np.linspace(START, END, width)
    xyz = np.column_stack([
        np.interp(wls, cmfs.wavelengths, cmfs.values[:, ch])
        for ch in range(3)
    ])
    rgb = colour.XYZ_to_sRGB(xyz, apply_cctf_encoding=False)

    # Mirror Andrew T. Young gamut compression used in helpers/rainbow_gen.py
    y_lum = xyz[:, 1]
    min_c = rgb.min(axis=1)
    desat_mask = (min_c < 0.0) & (y_lum > 0.0)
    y_m = y_lum[desat_mask, None]
    factor = y_m / (y_m - min_c[desat_mask, None])
    rgb[desat_mask] = y_m + factor * (rgb[desat_mask] - y_m)

    rgb *= 1.0 / 1.4
    max_c = rgb.max(axis=1)
    hi_mask = max_c > 1.0
    rgb[hi_mask] /= max_c[hi_mask, None]

    rgb = np.clip(rgb, 0.0, 1.0)
    rgb = colour.models.eotf_inverse_sRGB(rgb)
    return np.clip(rgb.reshape(1, width, 3), 0.0, 1.0)


def load_custom_rainbow_image(path: str | Path) -> np.ndarray:
    """Load and validate an ``N×1`` image into a float64 ``(1, N, 3)`` strip in ``[0, 1]``."""
    raw = str(path).strip()
    if not raw:
        raise ValueError('Custom rainbow image path must not be empty')

    try:
        with Image.open(raw) as img:
            width, height = img.size
            if height != 1 or width < 2:
                raise ValueError(
                    f'Custom rainbow image must be Nx1 (height=1, width>=2), got {width}x{height}'
                )
            rgb = img.convert('RGB')
            arr = np.asarray(rgb, dtype=np.float64) / 255.0
    except (OSError, UnidentifiedImageError) as exc:
        raise ValueError(f'Cannot read custom rainbow image "{raw}": {exc}') from exc

    return np.clip(arr, 0.0, 1.0)


def validate_custom_rainbow_image(path: str | Path) -> str:
    """Validate a custom ``N×1`` rainbow image path and return normalized string."""
    load_custom_rainbow_image(path)
    return str(path).strip()


def _resample_strip(
    strip: np.ndarray,
    new_start: float,
    new_end: float,
    *,
    endpoint: bool = True,
) -> np.ndarray:
    """Interpolate a ``(1, N, 3)`` strip covering ``[START, END]`` onto ``[new_start, new_end]``."""
    step = 1 / OVERSAMPLE
    new_coords = np.round(np.arange(new_start, new_end + step, step), 9)
    if endpoint:
        src_x = np.linspace(START, END, strip.shape[1])
    else:
        src_x = np.round(np.linspace(START, END - step, strip.shape[1]), 9)
    out = np.zeros((1, len(new_coords), 3), dtype=np.float64)
    for ch in range(3):
        out[0, :, ch] = np.interp(new_coords, src_x, strip[0, :, ch], left=0.0, right=0.0)
    return out


def get_rainbow_strip(
    new_start: float,
    new_end: float,
    *,
    mode: str = DEFAULT_RAINBOW_MODE,
    image_path: str = '',
) -> np.ndarray:
    """Return a ``(1, X, 3)`` sRGB strip for ``[new_start, new_end]`` and source config."""
    if mode == DEFAULT_RAINBOW_MODE:
        return get_rainbow_for_range(new_start, new_end)

    if mode in _CIE_OBSERVER_NAMES:
        return _resample_strip(_cie_observer_strip(mode), new_start, new_end, endpoint=False)

    if mode == 'custom':
        try:
            custom_strip = load_custom_rainbow_image(image_path)
            return _resample_strip(custom_strip, new_start, new_end, endpoint=True)
        except ValueError as exc:
            LOGGER.warning("Falling back to default rainbow strip: %s", exc)
            return get_rainbow_for_range(new_start, new_end)

    LOGGER.warning("Unknown rainbow mode %r; falling back to default", mode)
    return get_rainbow_for_range(new_start, new_end)
