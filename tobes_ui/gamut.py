"""Gamut geometry, reference RGB triangles, coverage, whitepoint mixing, and CIE overlays."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import math
from typing import Any

from colour import RGB_COLOURSPACES
from matplotlib.patches import Polygon
import numpy as np
from scipy.optimize import nnls

D65_XY: tuple[float, float] = (0.3127, 0.3290)
_MIN_POLYGON_AREA = 1e-12
_EPS = 1e-12


@dataclass(frozen=True)
class ReferenceGamutSpec:
    """Descriptor for a standard RGB reference gamut overlay."""

    key: str
    label: str
    colourspace_name: str
    color: str
    linestyle: str
    tooltip: str


REFERENCE_GAMUTS: tuple[ReferenceGamutSpec, ...] = (
    ReferenceGamutSpec(
        'srgb',
        'sRGB',
        'sRGB',
        '#1b1b1b',
        '-',
        'Overlay sRGB (Rec.709) gamut triangle',
    ),
    ReferenceGamutSpec(
        'dci_p3',
        'DCI-P3',
        'DCI-P3',
        '#005f99',
        '--',
        'Overlay DCI-P3 / Display P3 gamut triangle',
    ),
    ReferenceGamutSpec(
        'adobe_rgb',
        'Adobe RGB',
        'Adobe RGB (1998)',
        '#7b2cbf',
        '-.',
        'Overlay Adobe RGB (1998) gamut triangle',
    ),
    ReferenceGamutSpec(
        'bt2020',
        'BT.2020',
        'ITU-R BT.2020',
        '#b51700',
        ':',
        'Overlay ITU-R BT.2020 gamut triangle',
    ),
)

REFERENCE_GAMUT_BY_KEY: dict[str, ReferenceGamutSpec] = {
    spec.key: spec for spec in REFERENCE_GAMUTS
}
REFERENCE_GAMUT_KEYS: tuple[str, ...] = tuple(spec.key for spec in REFERENCE_GAMUTS)

DEFAULT_GAMUT_OPTIONS: dict[str, bool] = {
    'srgb': False,
    'dci_p3': False,
    'adobe_rgb': False,
    'bt2020': False,
    'show_hull': False,
    'white_mix': False,
}


@dataclass(frozen=True)
class GamutCoverage:
    """Coverage and area ratio of a measured gamut hull against a reference triangle."""

    key: str
    label: str
    coverage_pct: float
    area_ratio_pct: float


@dataclass(frozen=True)
class WhiteMixChannel:
    """Normalized weight and luminance contribution for one mixing channel."""

    name: str
    weight: float
    luminance_share: float


@dataclass(frozen=True)
class WhiteMixResult:
    """Non-negative channel mixing solution for hitting a target chromaticity."""

    target_label: str
    target_xy: tuple[float, float]
    reachable: bool
    delta_xy: float
    channels: tuple[WhiteMixChannel, ...]


def reference_gamut_vertices(key: str, xy_to_tgt: Callable[[Any], Any]) -> np.ndarray:
    """Return ``(3, 2)`` triangle vertices for reference gamut ``key`` in target coords."""
    spec = REFERENCE_GAMUT_BY_KEY[key]
    primaries = RGB_COLOURSPACES[spec.colourspace_name].primaries
    pts = [np.asarray(xy_to_tgt(xy), dtype=float) for xy in primaries]
    return np.asarray(pts, dtype=float).reshape(3, 2)


def _signed_area(vertices: np.ndarray) -> float:
    if len(vertices) < 3:
        return 0.0
    xs = vertices[:, 0]
    ys = vertices[:, 1]
    return 0.5 * float(np.dot(xs, np.roll(ys, -1)) - np.dot(ys, np.roll(xs, -1)))


def polygon_area(vertices: np.ndarray) -> float:
    """Return unsigned area of a 2D polygon using the shoelace formula."""
    return abs(_signed_area(vertices))


def ensure_ccw(vertices: np.ndarray) -> np.ndarray:
    """Return polygon vertices ordered counter-clockwise."""
    verts = np.asarray(vertices, dtype=float)
    if len(verts) >= 3 and _signed_area(verts) < 0.0:
        return verts[::-1].copy()
    return verts


def _cross(origin: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    return (a[0] - origin[0]) * (b[1] - origin[1]) - (a[1] - origin[1]) * (b[0] - origin[0])


def convex_hull_2d(points: Sequence[Sequence[float]] | np.ndarray) -> np.ndarray:
    """Return CCW convex hull vertices via Andrew's monotone chain, or empty if degenerate."""
    pts_arr = np.asarray(points, dtype=float)
    if pts_arr.ndim != 2 or pts_arr.shape[1] != 2 or len(pts_arr) < 3:
        return np.empty((0, 2), dtype=float)
    finite_mask = np.isfinite(pts_arr).all(axis=1)
    pts_list = sorted({(float(p[0]), float(p[1])) for p in pts_arr[finite_mask]})
    if len(pts_list) < 3:
        return np.empty((0, 2), dtype=float)

    lower: list[tuple[float, float]] = []
    for pt in pts_list:
        while len(lower) >= 2 and _cross(lower[-2], lower[-1], pt) <= _EPS:
            lower.pop()
        lower.append(pt)

    upper: list[tuple[float, float]] = []
    for pt in reversed(pts_list):
        while len(upper) >= 2 and _cross(upper[-2], upper[-1], pt) <= _EPS:
            upper.pop()
        upper.append(pt)

    hull = np.asarray(lower[:-1] + upper[:-1], dtype=float)
    if len(hull) < 3 or polygon_area(hull) <= _MIN_POLYGON_AREA:
        return np.empty((0, 2), dtype=float)
    return hull


def _intersect_segment_with_edge(
    start: np.ndarray,
    end: np.ndarray,
    edge_a: np.ndarray,
    edge_b: np.ndarray,
) -> np.ndarray:
    d_seg = end - start
    d_edge = edge_b - edge_a
    denom = float(d_seg[0] * d_edge[1] - d_seg[1] * d_edge[0])
    if abs(denom) <= _EPS:
        return end.copy()
    diff = edge_a - start
    t_val = float(diff[0] * d_edge[1] - diff[1] * d_edge[0]) / denom
    return start + t_val * d_seg


def clip_convex_polygon(subject: np.ndarray, clip: np.ndarray) -> np.ndarray:
    """Clip CCW convex ``subject`` polygon against CCW convex ``clip`` (Sutherland-Hodgman)."""
    output = [np.asarray(pt, dtype=float) for pt in ensure_ccw(subject)]
    clip_ccw = ensure_ccw(clip)
    if len(output) < 3 or len(clip_ccw) < 3:
        return np.empty((0, 2), dtype=float)

    for idx, edge_a in enumerate(clip_ccw):
        if not output:
            return np.empty((0, 2), dtype=float)
        edge_b = clip_ccw[(idx + 1) % len(clip_ccw)]
        edge_vec = edge_b - edge_a

        def _is_inside(pt: np.ndarray, ea: np.ndarray = edge_a, ev: np.ndarray = edge_vec) -> bool:
            return float(ev[0] * (pt[1] - ea[1]) - ev[1] * (pt[0] - ea[0])) >= -_EPS

        inp = output
        output = []
        prev = inp[-1]
        prev_in = _is_inside(prev)
        for curr in inp:
            curr_in = _is_inside(curr)
            if curr_in:
                if not prev_in:
                    output.append(_intersect_segment_with_edge(prev, curr, edge_a, edge_b))
                output.append(curr)
            elif prev_in:
                output.append(_intersect_segment_with_edge(prev, curr, edge_a, edge_b))
            prev = curr
            prev_in = curr_in

    if len(output) < 3:
        return np.empty((0, 2), dtype=float)
    result = np.asarray(output, dtype=float)
    if polygon_area(result) <= _MIN_POLYGON_AREA:
        return np.empty((0, 2), dtype=float)
    return result


def gamut_coverage(
    hull: np.ndarray,
    ref_vertices: np.ndarray,
    *,
    key: str,
    label: str,
) -> GamutCoverage:
    """Compute coverage % and area ratio % of ``hull`` relative to ``ref_vertices``."""
    ref_area = polygon_area(ref_vertices)
    if ref_area <= _MIN_POLYGON_AREA:
        return GamutCoverage(key=key, label=label, coverage_pct=0.0, area_ratio_pct=0.0)
    hull_area = polygon_area(hull)
    inter = clip_convex_polygon(ensure_ccw(hull), ensure_ccw(ref_vertices))
    inter_area = polygon_area(inter)
    coverage_pct = min(100.0, 100.0 * inter_area / ref_area)
    area_ratio_pct = 100.0 * hull_area / ref_area
    return GamutCoverage(
        key=key,
        label=label,
        coverage_pct=coverage_pct,
        area_ratio_pct=area_ratio_pct,
    )


def _filter_valid_channels(
    channels: Sequence[tuple[str, np.ndarray]],
) -> tuple[list[str], list[np.ndarray]]:
    valid_names: list[str] = []
    valid_cols: list[np.ndarray] = []
    for name, raw_xyz in channels:
        vec = np.asarray(raw_xyz, dtype=float).reshape(-1)
        if vec.shape != (3,) or not np.isfinite(vec).all():
            continue
        if float(vec.sum()) <= _EPS or float(vec[1]) < 0.0:
            continue
        if float(np.linalg.norm(vec)) <= _EPS:
            continue
        valid_names.append(str(name))
        valid_cols.append(vec)
    return (valid_names, valid_cols)


def _normalize_mix_channels(
    names: Sequence[str],
    raw_weights: np.ndarray,
    y_values: np.ndarray,
) -> tuple[WhiteMixChannel, ...]:
    weight_sum = float(raw_weights.sum())
    y_contribs = raw_weights * y_values
    y_sum = float(y_contribs.sum())
    return tuple(
        WhiteMixChannel(
            name=name,
            weight=float(raw_w) / weight_sum,
            luminance_share=(float(y_c) / y_sum if y_sum > _EPS else 0.0),
        )
        for name, raw_w, y_c in zip(names, raw_weights, y_contribs)
    )


def solve_whitepoint_mix(
    channels: Sequence[tuple[str, np.ndarray]],
    target_xy: tuple[float, float] = D65_XY,
    *,
    target_label: str = 'D65',
    tolerance: float = 1e-3,
) -> WhiteMixResult | None:
    """Solve non-negative weights for 3+ channel XYZ vectors to match ``target_xy``."""
    tx, ty = float(target_xy[0]), float(target_xy[1])
    if not (math.isfinite(tx) and math.isfinite(ty) and ty > _EPS):
        return None
    valid_names, valid_cols = _filter_valid_channels(channels)
    if len(valid_cols) < 3:
        return None

    matrix = np.column_stack(valid_cols)
    scales = np.linalg.norm(matrix, axis=0)
    raw_weights = nnls(
        matrix / scales, np.array([tx / ty, 1.0, (1.0 - tx - ty) / ty], dtype=float)
    )[0] / scales
    mix_xyz = matrix @ raw_weights
    if float(raw_weights.sum()) <= _EPS or float(mix_xyz.sum()) <= _EPS:
        return WhiteMixResult(
            target_label,
            (tx, ty),
            False,
            float('inf'),
            tuple(WhiteMixChannel(n, 0.0, 0.0) for n in valid_names),
        )

    mix_xy = mix_xyz[:2] / float(mix_xyz.sum())
    delta_xy = math.hypot(float(mix_xy[0]) - tx, float(mix_xy[1]) - ty)
    return WhiteMixResult(
        target_label=target_label,
        target_xy=(tx, ty),
        reachable=delta_xy <= tolerance,
        delta_xy=delta_xy,
        channels=_normalize_mix_channels(valid_names, raw_weights, matrix[1, :]),
    )


def _truncate_label(text: str, max_len: int = 18) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + '...'


def format_white_mix_text(
    result: WhiteMixResult | None,
    *,
    target_label: str = 'D65',
    max_channels: int = 6,
) -> str:
    """Format a compact multi-line readout for :class:`WhiteMixResult`."""
    if result is None:
        return f'White mix -> {target_label}:\nNeed 3+ visible spectra'
    if not result.reachable:
        return f'White mix -> {result.target_label}:\nOutside gamut (Δxy={result.delta_xy:.4f})'
    lines = [f'White mix -> {result.target_label}:']
    channels = result.channels
    if len(channels) > max_channels:
        nonzero = [ch for ch in channels if ch.weight > 1e-4]
        channels = tuple(nonzero[:max_channels]) if nonzero else channels[:max_channels]
    for ch in channels:
        lines.append(f'{_truncate_label(ch.name)}: {ch.weight * 100:.1f}%')
    return '\n'.join(lines)


class LocusGamutOverlay:  # pylint: disable=too-many-instance-attributes
    """Manages lazy matplotlib artists for reference gamuts, measured hull, and white mix."""

    def __init__(self, axis, xy_to_tgt: Callable[[Any], Any]) -> None:
        self._axis = axis
        self._xy_to_tgt = xy_to_tgt
        self._ref_lines: dict[str, Any] = {}
        self._hull_line = None
        self._hull_fill = None
        self._mix_marker = None
        self._mix_target: tuple[str, tuple[float, float]] | None = None
        self._info_text = None
        self._legend_entries: list[tuple[Any, str]] = []

    @property
    def legend_entries(self) -> list[tuple[Any, str]]:
        """Return ``(artist, label)`` entries for active gamut overlays."""
        return list(self._legend_entries)

    @property
    def mix_target(self) -> tuple[str, tuple[float, float]] | None:
        """Return ``(label, target_coords)`` for the active white-mix marker, if any."""
        return self._mix_target

    @staticmethod
    def _remove_artist(artist) -> None:
        if artist is not None:
            try:
                artist.remove()
            except ValueError:
                pass

    def _sync_reference_triangles(
        self, options: Mapping[str, Any]
    ) -> dict[str, np.ndarray]:
        active_verts: dict[str, np.ndarray] = {}
        for spec in REFERENCE_GAMUTS:
            enabled = bool(options.get(spec.key, False))
            if not enabled:
                self._remove_artist(self._ref_lines.pop(spec.key, None))
                continue
            verts = reference_gamut_vertices(spec.key, self._xy_to_tgt)
            closed = np.vstack([verts, verts[0]])
            active_verts[spec.key] = verts
            line = self._ref_lines.get(spec.key)
            if line is None:
                (line,) = self._axis.plot(
                    closed[:, 0],
                    closed[:, 1],
                    color=spec.color,
                    linestyle=spec.linestyle,
                    linewidth=1.25,
                    alpha=0.9,
                    zorder=6,
                )
                self._ref_lines[spec.key] = line
            else:
                line.set_data(closed[:, 0], closed[:, 1])
        return active_verts

    def _clear_hull(self) -> None:
        self._remove_artist(self._hull_line)
        self._remove_artist(self._hull_fill)
        self._hull_line = None
        self._hull_fill = None

    def _sync_hull(
        self,
        enabled: bool,
        hull_samples: Sequence[tuple[str, np.ndarray, tuple[float, float]]],
    ) -> np.ndarray:
        if not enabled:
            self._clear_hull()
            return np.empty((0, 2), dtype=float)
        hull = convex_hull_2d([sample[2] for sample in hull_samples])
        if len(hull) < 3:
            self._clear_hull()
            return np.empty((0, 2), dtype=float)
        closed = np.vstack([hull, hull[0]])
        if self._hull_line is None:
            (self._hull_line,) = self._axis.plot(
                closed[:, 0],
                closed[:, 1],
                color='#111111',
                linestyle='-',
                linewidth=1.8,
                zorder=11,
            )
        else:
            self._hull_line.set_data(closed[:, 0], closed[:, 1])
        if self._hull_fill is None:
            self._hull_fill = Polygon(
                hull,
                closed=True,
                facecolor='#ffffff',
                edgecolor='none',
                alpha=0.14,
                zorder=7,
            )
            self._axis.add_patch(self._hull_fill)
        else:
            self._hull_fill.set_xy(hull)
        return hull

    def _sync_mix_marker(
        self,
        target_xy: tuple[float, float] | None,
        *,
        target_label: str | None = None,
    ) -> None:
        if target_xy is None:
            self._remove_artist(self._mix_marker)
            self._mix_marker = None
            self._mix_target = None
            return
        tgt = self._xy_to_tgt(target_xy)
        tgt_pt = (float(tgt[0]), float(tgt[1]))
        self._mix_target = (target_label or 'Target', tgt_pt)
        if self._mix_marker is None:
            (self._mix_marker,) = self._axis.plot(
                [tgt_pt[0]],
                [tgt_pt[1]],
                marker='+',
                color='#111111',
                markersize=8,
                markeredgewidth=1.5,
                linestyle='none',
                zorder=12,
            )
        else:
            self._mix_marker.set_data([tgt_pt[0]], [tgt_pt[1]])

    def _sync_info_text(self, text: str) -> None:
        if not text:
            self._remove_artist(self._info_text)
            self._info_text = None
            return
        if self._info_text is None:
            self._info_text = self._axis.text(
                0.98,
                0.02,
                text,
                transform=self._axis.transAxes,
                ha='right',
                va='bottom',
                fontsize='x-small',
                zorder=14,
                bbox={
                    'facecolor': 'white',
                    'edgecolor': '#888888',
                    'alpha': 0.85,
                    'pad': 4,
                },
            )
        else:
            self._info_text.set_text(text)

    def _build_legend_entries(
        self,
        active_verts: Mapping[str, np.ndarray],
        hull: np.ndarray,
        show_hull: bool,
    ) -> list[tuple[Any, str]]:
        entries: list[tuple[Any, str]] = []
        for spec in REFERENCE_GAMUTS:
            verts = active_verts.get(spec.key)
            if verts is None:
                continue
            if len(hull) >= 3:
                cov = gamut_coverage(hull, verts, key=spec.key, label=spec.label)
                label = (
                    f'{spec.label}: {cov.coverage_pct:.1f}% cov '
                    f'({cov.area_ratio_pct:.1f}% area)'
                )
            else:
                label = spec.label
            entries.append((self._ref_lines[spec.key], label))
        if show_hull and len(hull) >= 3 and self._hull_line is not None:
            entries.append((self._hull_line, f'Gamut hull ({len(hull)} pts)'))
        return entries

    def sync(
        self,
        gamut_options: Mapping[str, Any],
        hull_samples: Sequence[tuple[str, np.ndarray, tuple[float, float]]],
        *,
        mix_samples: Sequence[tuple[str, np.ndarray, tuple[float, float]]] | None = None,
        target_white: tuple[str, tuple[float, float]] | None = None,
        invalid_count: int = 0,
    ) -> None:
        """Synchronize all gamut overlay artists and legend entries from options and samples."""
        active_verts = self._sync_reference_triangles(gamut_options)
        show_hull = bool(gamut_options.get('show_hull', False))
        hull = self._sync_hull(show_hull, hull_samples)
        self._legend_entries = self._build_legend_entries(active_verts, hull, show_hull)

        notes: list[str] = []
        if show_hull and len(hull) < 3:
            if invalid_count > 0:
                notes.append(f'Gamut hull: need 3+ valid spectra ({invalid_count} invalid)')
            else:
                notes.append('Gamut hull: need 3+ visible spectra')

        if bool(gamut_options.get('white_mix', False)):
            t_label, t_xy = target_white if target_white is not None else ('D65', D65_XY)
            self._sync_mix_marker(t_xy, target_label=t_label)
            ch_src = hull_samples if mix_samples is None else mix_samples
            mix_res = solve_whitepoint_mix(
                [(name, xyz) for name, xyz, _pt in ch_src],
                t_xy,
                target_label=t_label,
            )
            notes.append(format_white_mix_text(mix_res, target_label=t_label))
        else:
            self._sync_mix_marker(None)

        self._sync_info_text('\n'.join(notes))

    def destroy(self) -> None:
        """Remove all gamut overlay artists from the axes."""
        for line in self._ref_lines.values():
            self._remove_artist(line)
        self._ref_lines.clear()
        self._clear_hull()
        self._sync_mix_marker(None)
        self._sync_info_text('')
        self._legend_entries = []
