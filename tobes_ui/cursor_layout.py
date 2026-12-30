"""Axes-bounded, obstacle-aware cursor annotation layout utilities."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
import math
from typing import Any

Rect = tuple[float, float, float, float]
Side = tuple[int, int]


@dataclass(frozen=True)
class AnnotationLayoutOptions:
    """Display-pixel geometry parameters for placing a cursor annotation box."""

    gap_px: float = 12.0
    margin_px: float = 6.0
    keepout_px: float = 6.0
    hysteresis_px: float = 12.0
    avoid_vline: bool = False
    avoid_hline: bool = False


def _rect_overlap_area(r1: Rect, r2: Rect) -> float:
    """Return intersection area of two ``(x0, y0, x1, y1)`` rectangles."""
    iw = min(r1[2], r2[2]) - max(r1[0], r2[0])
    ih = min(r1[3], r2[3]) - max(r1[1], r2[1])
    return iw * ih if (iw > 0.0 and ih > 0.0) else 0.0


def _candidate_specs(
    anchor: tuple[float, float], box_size: tuple[float, float], gap_px: float
) -> tuple[tuple[float, float, Side, bool, int], ...]:
    px, py = anchor
    box_w, box_h = box_size
    return (
        (px + gap_px, py + gap_px, (1, 1), False, 0),
        (px - gap_px - box_w, py + gap_px, (-1, 1), False, 1),
        (px + gap_px, py - gap_px - box_h, (1, -1), False, 2),
        (px - gap_px - box_w, py - gap_px - box_h, (-1, -1), False, 3),
        (px + gap_px, py - 0.5 * box_h, (1, 0), True, 4),
        (px - gap_px - box_w, py - 0.5 * box_h, (-1, 0), True, 5),
        (px - 0.5 * box_w, py + gap_px, (0, 1), True, 6),
        (px - 0.5 * box_w, py - gap_px - box_h, (0, -1), True, 7),
    )


def _hysteresis_penalty(
    rect: Rect,
    bounds: Rect,
    switched: tuple[bool, bool],
    hysteresis_px: float,
    obstacle_rects: Sequence[Rect],
) -> int:
    h_switched, v_switched = switched
    if hysteresis_px <= 0.0 or not (h_switched or v_switched):
        return 0

    dx_exp = hysteresis_px if h_switched else 0.0
    dy_exp = hysteresis_px if v_switched else 0.0
    expanded = (rect[0] - dx_exp, rect[1] - dy_exp, rect[2] + dx_exp, rect[3] + dy_exp)
    if (
        expanded[0] < bounds[0]
        or expanded[2] > bounds[2]
        or expanded[1] < bounds[1]
        or expanded[3] > bounds[3]
    ):
        return 1
    if any(_rect_overlap_area(expanded, obs) > 0.0 for obs in obstacle_rects):
        return 1
    return 0


def compute_annotation_box(  # pylint: disable=too-many-arguments,too-many-locals
    ax_rect: Rect,
    anchor: tuple[float, float],
    box_size: tuple[float, float],
    *,
    gap_px: float = 12.0,
    margin_px: float = 6.0,
    keepout_px: float = 6.0,
    hysteresis_px: float = 12.0,
    avoid_vline: bool = False,
    avoid_hline: bool = False,
    obstacle_rects: Iterable[Rect] = (),
    preferred_side: Side | None = None,
) -> tuple[float, float, Side]:
    """Choose clamped ``(x0, y0, side)`` inside ``ax_rect`` minimizing occlusion."""
    layout = AnnotationLayoutOptions(
        gap_px=gap_px,
        margin_px=margin_px,
        keepout_px=keepout_px,
        hysteresis_px=hysteresis_px,
        avoid_vline=avoid_vline,
        avoid_hline=avoid_hline,
    )
    ax_x0, ax_y0, ax_x1, ax_y1 = ax_rect
    box_w, box_h = max(0.0, box_size[0]), max(0.0, box_size[1])
    avail_w, avail_h = max(0.0, ax_x1 - ax_x0), max(0.0, ax_y1 - ax_y0)
    pad_x = min(layout.margin_px, max(0.0, 0.5 * (avail_w - box_w)))
    pad_y = min(layout.margin_px, max(0.0, 0.5 * (avail_h - box_h)))
    min_x, max_left = ax_x0 + pad_x, max(ax_x0 + pad_x, ax_x1 - pad_x - box_w)
    min_y, max_bottom = ax_y0 + pad_y, max(ax_y0 + pad_y, ax_y1 - pad_y - box_h)
    safe_bounds: Rect = (min_x, min_y, ax_x1 - pad_x, ax_y1 - pad_y)
    obstacles = tuple(obstacle_rects)
    px, py = anchor

    best: tuple[tuple[Any, ...], float, float, Side] | None = None
    for raw_x0, raw_y0, side, is_centered, pref_idx in _candidate_specs(
        anchor, (box_w, box_h), layout.gap_px
    ):
        x0 = min(max(raw_x0, min_x), max_left)
        y0 = min(max(raw_y0, min_y), max_bottom)
        rect: Rect = (x0, y0, x0 + box_w, y0 + box_h)
        covers = int(
            rect[0] < px + layout.keepout_px
            and rect[2] > px - layout.keepout_px
            and rect[1] < py + layout.keepout_px
            and rect[3] > py - layout.keepout_px
        )
        crosses = int(
            layout.avoid_vline
            and rect[0] < px + 0.5 * layout.keepout_px
            and rect[2] > px - 0.5 * layout.keepout_px
        ) + int(
            layout.avoid_hline
            and rect[1] < py + 0.5 * layout.keepout_px
            and rect[3] > py - 0.5 * layout.keepout_px
        )
        obs_area = round(sum(_rect_overlap_area(rect, obs) for obs in obstacles), 1)
        shift = round(abs(x0 - raw_x0) + abs(y0 - raw_y0), 1)
        switched = (
            preferred_side is not None and preferred_side[0] not in (0, side[0]),
            preferred_side is not None and preferred_side[1] not in (0, side[1]),
        )
        hyst = _hysteresis_penalty(
            rect, safe_bounds, switched, layout.hysteresis_px, obstacles
        )
        score = (covers, crosses, obs_area, shift, int(is_centered), hyst, pref_idx)
        if best is None or score < best[0]:
            best = (score, x0, y0, side)

    assert best is not None
    return best[1], best[2], best[3]


def get_canvas_renderer(axis, canvas=None):
    """Resolve an active Matplotlib renderer for ``axis``/``canvas`` without redrawing."""
    for candidate in (canvas, getattr(axis.figure, 'canvas', None)):
        if candidate is None:
            continue
        renderer = getattr(candidate, 'renderer', None)
        if renderer is not None:
            return renderer
        get_renderer = getattr(candidate, 'get_renderer', None)
        if callable(get_renderer):
            return get_renderer()
    return None


def visible_legend_rects(axis, renderer) -> list[Rect]:
    """Return display-pixel bounding rect of ``axis``'s visible legend, if any."""
    legend = axis.get_legend()
    if legend is None or not legend.get_visible():
        return []
    bbox = legend.get_window_extent(renderer)
    rect = (float(bbox.x0), float(bbox.y0), float(bbox.x1), float(bbox.y1))
    if not all(math.isfinite(val) for val in rect):
        return []
    if rect[2] <= rect[0] or rect[3] <= rect[1]:
        return []
    return [rect]


def _measure_bbox(annot, renderer, px: float, py: float) -> tuple[float, float, float, float]:
    """Return ``(box_w, box_h, left_pad, bottom_pad)`` at zero-offset anchor ``(px, py)``."""
    annot.update_positions(renderer)
    annot.update_bbox_position_size(renderer)
    patch = annot.get_bbox_patch()
    bbox = (
        patch.get_window_extent(renderer)
        if patch is not None
        else annot.get_window_extent(renderer)
    )
    return (
        float(bbox.width),
        float(bbox.height),
        px - float(bbox.x0),
        py - float(bbox.y0),
    )


def _prepare_placement(
    axis, anchor_data: tuple[float, float], *, canvas=None, renderer=None
):
    """Resolve active renderer, axes bbox, and display-pixel anchor, or None if unavailable."""
    active_renderer = (
        renderer if renderer is not None else get_canvas_renderer(axis, canvas=canvas)
    )
    if active_renderer is None:
        return None
    ax_bb = axis.get_window_extent(active_renderer)
    if ax_bb.width <= 0.0 or ax_bb.height <= 0.0:
        return None
    px, py = axis.transData.transform(anchor_data)
    if not (math.isfinite(px) and math.isfinite(py)):
        return None
    return active_renderer, ax_bb, float(px), float(py)


def _solve_offset_box(  # pylint: disable=too-many-arguments,too-many-locals
    axis,
    active_renderer,
    ax_bb,
    anchor_px: tuple[float, float],
    box_metrics: tuple[float, float, float, float],
    *,
    gap_pt: float,
    margin_pt: float,
    keepout_pt: float,
    hysteresis_pt: float,
    avoid_vline: bool,
    avoid_hline: bool,
    preferred_side: Side | None,
) -> tuple[float, float, float, float, float, float, Side]:
    px, py = anchor_px
    box_w, box_h, left_pad, bottom_pad = box_metrics
    pt_to_px = float(axis.figure.dpi) / 72.0
    x0, y0, side = compute_annotation_box(
        (float(ax_bb.x0), float(ax_bb.y0), float(ax_bb.x1), float(ax_bb.y1)),
        (px, py),
        (box_w, box_h),
        gap_px=gap_pt * pt_to_px,
        margin_px=margin_pt * pt_to_px,
        keepout_px=keepout_pt * pt_to_px,
        hysteresis_px=hysteresis_pt * pt_to_px,
        avoid_vline=avoid_vline,
        avoid_hline=avoid_hline,
        obstacle_rects=visible_legend_rects(axis, active_renderer),
        preferred_side=preferred_side,
    )
    ox_pt = (x0 + left_pad - px) / pt_to_px
    oy_pt = (y0 + bottom_pad - py) / pt_to_px
    return x0, y0, box_w, box_h, ox_pt, oy_pt, side


def place_annotation_in_axes(  # pylint: disable=too-many-arguments,too-many-locals
    axis,
    annot,
    anchor_data: tuple[float, float],
    *,
    canvas=None,
    renderer=None,
    gap_pt: float = 12.0,
    margin_pt: float = 6.0,
    keepout_pt: float = 6.0,
    hysteresis_pt: float = 12.0,
    avoid_vline: bool = False,
    avoid_hline: bool = False,
    preferred_side: Side | None = None,
    update_arrow_relpos: bool = False,
) -> Side | None:
    """Measure and position ``annot`` strictly inside ``axis``; return chosen side or ``None``."""
    prep = _prepare_placement(axis, anchor_data, canvas=canvas, renderer=renderer)
    if prep is None:
        return None
    active_renderer, ax_bb, px, py = prep

    annot.xy = anchor_data
    annot.set_ha('left')
    annot.set_va('bottom')
    annot.set_multialignment('left')
    annot.set_position((0.0, 0.0))

    metrics = _measure_bbox(annot, active_renderer, px, py)
    x0, y0, box_w, box_h, ox_pt, oy_pt, side = _solve_offset_box(
        axis,
        active_renderer,
        ax_bb,
        (px, py),
        metrics,
        gap_pt=gap_pt,
        margin_pt=margin_pt,
        keepout_pt=keepout_pt,
        hysteresis_pt=hysteresis_pt,
        avoid_vline=avoid_vline,
        avoid_hline=avoid_hline,
        preferred_side=preferred_side,
    )

    annot.set_position((ox_pt, oy_pt))
    if update_arrow_relpos and hasattr(annot, '_arrow_relpos'):
        rx = min(max((px - x0) / box_w, 0.0), 1.0) if box_w > 0.0 else 0.5
        ry = min(max((py - y0) / box_h, 0.0), 1.0) if box_h > 0.0 else 0.5
        annot._arrow_relpos = (rx, ry)  # pylint: disable=protected-access

    annot.update_positions(active_renderer)
    annot.update_bbox_position_size(active_renderer)
    return side


def place_offsetbox_in_axes(  # pylint: disable=too-many-arguments,too-many-locals
    axis,
    annot_bbox,
    anchor_data: tuple[float, float],
    *,
    canvas=None,
    renderer=None,
    gap_pt: float = 12.0,
    margin_pt: float = 6.0,
    keepout_pt: float = 6.0,
    hysteresis_pt: float = 12.0,
    avoid_vline: bool = False,
    avoid_hline: bool = False,
    preferred_side: Side | None = None,
) -> Side | None:
    """Measure and position an ``AnnotationBbox`` strictly inside ``axis``."""
    prep = _prepare_placement(axis, anchor_data, canvas=canvas, renderer=renderer)
    if prep is None:
        return None
    active_renderer, ax_bb, px, py = prep

    annot_bbox.xy = anchor_data
    annot_bbox.xybox = (0.0, 0.0)
    annot_bbox.box_alignment = (0.0, 0.0)
    annot_bbox.update_positions(active_renderer)
    bbox = annot_bbox.patch.get_window_extent(active_renderer)
    metrics = (float(bbox.width), float(bbox.height), px - float(bbox.x0), py - float(bbox.y0))
    _x0, _y0, _w, _h, ox_pt, oy_pt, side = _solve_offset_box(
        axis,
        active_renderer,
        ax_bb,
        (px, py),
        metrics,
        gap_pt=gap_pt,
        margin_pt=margin_pt,
        keepout_pt=keepout_pt,
        hysteresis_pt=hysteresis_pt,
        avoid_vline=avoid_vline,
        avoid_hline=avoid_hline,
        preferred_side=preferred_side,
    )
    annot_bbox.xybox = (ox_pt, oy_pt)
    annot_bbox.update_positions(active_renderer)
    return side
