"""Resilient incremental Matplotlib artist updates for TM-30 Colour Vector Graphics."""

from dataclasses import dataclass
import math

from matplotlib.artist import Artist
from matplotlib.lines import Line2D
from matplotlib.patches import FancyArrow
from matplotlib.text import Annotation
import numpy as np

from .logger import LOGGER

NUM_HUE_BINS = 16
CORNER_LABELS: dict[str, str] = {
    'R_f': '$R_f$',
    'R_g': '$R_g$',
    'CCT': 'CCT',
    'D_uv': '$D_{uv}$',
}


@dataclass(frozen=True)
class TM30CVGData:
    """Computed TM-30 Colour Vector Graphic geometry and corner readout text."""

    xy_reference: np.ndarray
    offsets: np.ndarray
    xy_test: np.ndarray
    loop: np.ndarray
    corner_values: dict[str, str]


@dataclass(frozen=True)
class TM30CVGHandles:
    """Validated Matplotlib artist handles discovered inside a rendered CVG axis."""

    gamut_line: Line2D
    arrows: tuple[FancyArrow, ...]
    corner_values: dict[str, Annotation]
    all_artists: tuple[Artist, ...]
    aspect: object


def extract_tm30_cvg_data(spec_full) -> TM30CVGData | None:
    """Extract geometry and corner metrics from a TM-30 full specification safely.

    Returns ``None`` if upstream ``spec_full`` fields differ or contain non-finite values.
    """
    try:
        jmh = spec_full.colorimetry_data[1].JMh
        bins = spec_full.bins
        average_hues = np.radians(
            [np.mean(jmh[bins == j, 2]) for j in range(NUM_HUE_BINS)]
        )
        xy_reference = np.transpose(
            np.vstack([np.cos(average_hues), np.sin(average_hues)])
        )
        offsets = (
            spec_full.averages_test - spec_full.averages_reference
        ) / spec_full.average_norms[:, None]
        xy_test = xy_reference + offsets
        loop = np.append(xy_test, xy_test[0, None], axis=0)

        rf = float(spec_full.R_f)
        rg = float(spec_full.R_g)
        cct = float(spec_full.CCT)
        duv = float(spec_full.D_uv)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, ZeroDivisionError):
        return None

    if xy_reference.shape != (NUM_HUE_BINS, 2) or offsets.shape != (NUM_HUE_BINS, 2):
        return None
    if loop.shape != (NUM_HUE_BINS + 1, 2):
        return None
    if not (
        np.all(np.isfinite(xy_reference))
        and np.all(np.isfinite(offsets))
        and np.all(np.isfinite(loop))
    ):
        return None
    if not all(math.isfinite(v) for v in (rf, rg, cct, duv)):
        return None

    corner_values = {
        'R_f': f'{rf:.0f}',
        'R_g': f'{rg:.0f}',
        'CCT': f'{cct:.0f} K',
        'D_uv': f'{duv:.4f}',
    }
    return TM30CVGData(
        xy_reference=xy_reference,
        offsets=offsets,
        xy_test=xy_test,
        loop=loop,
        corner_values=corner_values,
    )


def _find_gamut_line(axis, loop: np.ndarray) -> Line2D | None:
    expected_len = len(loop)
    matches = []
    for line in axis.lines:
        xdata = np.asarray(line.get_xdata(), dtype=np.float64)
        ydata = np.asarray(line.get_ydata(), dtype=np.float64)
        if xdata.shape != (expected_len,) or ydata.shape != (expected_len,):
            continue
        if (
            np.allclose(xdata, loop[:, 0], atol=1e-6)
            and np.allclose(ydata, loop[:, 1], atol=1e-6)
        ):
            matches.append(line)
    return matches[0] if len(matches) == 1 else None


def _arrow_matches_bin(
    arrow: FancyArrow, ref_xy: np.ndarray, test_xy: np.ndarray
) -> bool:
    verts = np.asarray(arrow.get_xy(), dtype=np.float64)
    if verts.ndim != 2 or verts.shape[0] < 5 or verts.shape[1] != 2:
        return False
    tip = verts[0]
    base = 0.5 * (verts[3] + verts[4])
    return bool(
        np.allclose(tip, test_xy, atol=1e-6)
        and np.allclose(base, ref_xy, atol=1e-6)
    )


def _find_arrows(axis, cvg_data: TM30CVGData) -> tuple[FancyArrow, ...] | None:
    arrow_patches = [
        patch
        for patch in axis.patches
        if isinstance(patch, FancyArrow) and callable(getattr(patch, 'set_data', None))
    ]
    if len(arrow_patches) != NUM_HUE_BINS:
        return None

    matched: list[FancyArrow] = []
    used_ids: set[int] = set()
    for idx in range(NUM_HUE_BINS):
        ref_xy = cvg_data.xy_reference[idx]
        test_xy = cvg_data.xy_test[idx]
        candidates = [
            arr for arr in arrow_patches if _arrow_matches_bin(arr, ref_xy, test_xy)
        ]
        if len(candidates) != 1 or id(candidates[0]) in used_ids:
            return None
        used_ids.add(id(candidates[0]))
        matched.append(candidates[0])
    return tuple(matched)


def _find_corner_annotations(
    axis, corner_values: dict[str, str]
) -> dict[str, Annotation] | None:
    annots = [text for text in axis.texts if isinstance(text, Annotation)]
    matched: dict[str, Annotation] = {}
    used_ids: set[int] = set()
    for key, label_text in CORNER_LABELS.items():
        label_matches = [t for t in annots if t.get_text() == label_text]
        if len(label_matches) != 1:
            return None
        lbl_ann = label_matches[0]
        val_matches = [
            t
            for t in annots
            if t is not lbl_ann
            and t.get_text() == corner_values[key]
            and t.get_ha() == lbl_ann.get_ha()
            and t.get_va() == lbl_ann.get_va()
            and np.allclose(t.xy, lbl_ann.xy, atol=1e-6)
        ]
        if len(val_matches) != 1 or id(val_matches[0]) in used_ids:
            return None
        used_ids.add(id(val_matches[0]))
        matched[key] = val_matches[0]
    return matched


def discover_tm30_cvg_handles(axis, cvg_data: TM30CVGData) -> TM30CVGHandles | None:
    """Locate gamut line, 16 hue arrows, and 4 corner value annotations on ``axis``.

    Returns ``None`` if any artist cannot be matched unambiguously.
    """
    try:
        gamut_line = _find_gamut_line(axis, cvg_data.loop)
        arrows = _find_arrows(axis, cvg_data)
        corner_values = _find_corner_annotations(axis, cvg_data.corner_values)
    except (AttributeError, IndexError, TypeError, ValueError):
        return None

    if gamut_line is None or arrows is None or corner_values is None:
        return None

    all_artists = tuple(
        dict.fromkeys(
            (
                *axis.images,
                *axis.lines,
                *axis.patches,
                *axis.texts,
                *axis.collections,
                *getattr(axis, 'artists', ()),
            )
        )
    )
    return TM30CVGHandles(
        gamut_line=gamut_line,
        arrows=arrows,
        corner_values=corner_values,
        all_artists=all_artists,
        aspect=axis.get_aspect(),
    )


def handles_attached(axis, handles: TM30CVGHandles | None) -> bool:
    """Return True if all tracked CVG artists remain attached to ``axis``."""
    return handles is not None and all(
        artist.axes is axis for artist in handles.all_artists
    )


def update_tm30_cvg_handles(  # pylint: disable=too-many-arguments
    axis,
    handles: TM30CVGHandles,
    cvg_data: TM30CVGData,
    *,
    title: str,
    xlim: tuple[float, float],
    ylim: tuple[float, float],
) -> bool:
    """Update cached CVG artists in place; return False if an error occurs."""
    try:
        for artist in handles.all_artists:
            artist.set_visible(True)
        axis.axis('off')
        axis.set_aspect(handles.aspect)

        handles.gamut_line.set_data(cvg_data.loop[:, 0], cvg_data.loop[:, 1])
        for idx, arrow in enumerate(handles.arrows):
            ref_xy = cvg_data.xy_reference[idx]
            off_xy = cvg_data.offsets[idx]
            arrow.set_data(
                x=float(ref_xy[0]),
                y=float(ref_xy[1]),
                dx=float(off_xy[0]),
                dy=float(off_xy[1]),
            )
        for key, text in cvg_data.corner_values.items():
            handles.corner_values[key].set_text(text)

        axis.set_title(title)
        axis.set_xlim(*xlim)
        axis.set_ylim(*ylim)
    except Exception:  # pylint: disable=broad-exception-caught
        LOGGER.debug('Incremental TM-30 CVG update failed', exc_info=True)
        return False
    return True
