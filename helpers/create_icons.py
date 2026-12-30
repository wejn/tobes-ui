#!/usr/bin/env python3
"""Generate 29 cohesive 96x96 RGBA UI icons plus the 256x256 RGBA app icon."""

from collections.abc import Callable, Sequence
import math
from pathlib import Path

import colour
import numpy as np
from PIL import Image, ImageChops, ImageDraw

from tobes_ui.rainbow import DATA as RAINBOW_DATA

REPO_ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = REPO_ROOT / 'tobes_ui' / 'icons'

SIZE = 192
OUT_SIZE = 96
APP_ICON_SIZE = 256
APP_ICON_SUPERSAMPLE = 512
APP_ICON_CURVE_WIDTH = 5.0
APP_ICON_AXES_WIDTH = 6.0
CENTER = SIZE / 2.0

Color = tuple[int, int, int, int]
Point = tuple[float, float]
ArcSpec = tuple[Point, float, float, float]

TRANSPARENT: Color = (0, 0, 0, 0)
INK: Color = (36, 46, 60, 255)
INK_MUTED: Color = (88, 102, 120, 255)
SURFACE: Color = (248, 250, 252, 255)
SURFACE_TINT: Color = (220, 229, 240, 255)
BLUE: Color = (29, 108, 224, 255)
EMERALD: Color = (15, 138, 95, 255)
AMBER: Color = (217, 119, 6, 255)
AMBER_LIGHT: Color = (245, 158, 11, 255)
WOOD: Color = (242, 208, 156, 255)
TEAL: Color = (13, 136, 148, 255)
CRIMSON: Color = (204, 41, 54, 255)

_GEAR_PROFILE: tuple[tuple[float, int], ...] = (
    (0.0, 1), (0.20, 1), (0.30, 0), (0.56, 0), (0.66, 1), (0.86, 1),
)


def _triangle_pts(tip: Point, unit_dir: Point, head_len: float,
                  half_ratio: float = 0.54) -> list[Point]:
    """Return vertices of a crisp symmetric arrowhead pointing along ``unit_dir``."""
    ux, uy = unit_dir
    nx, ny = -uy, ux
    base = (tip[0] - ux * head_len, tip[1] - uy * head_len)
    half_w = head_len * half_ratio
    return [
        tip,
        (base[0] + nx * half_w, base[1] + ny * half_w),
        (base[0] - nx * half_w, base[1] - ny * half_w),
    ]


class _Canvas:
    """8x supersampled RGBA drawing surface with anti-aliased LANCZOS output."""

    def __init__(self, size: int = SIZE) -> None:
        self.size = size
        self.img = Image.new('RGBA', (size, size), TRANSPARENT)
        self.draw = ImageDraw.Draw(self.img)

    def circle(self, center: Point, radius: float, fill: Color | None,
               outline: Color | None = None, width: int = 0) -> None:
        """Draw a circle centered at ``center``."""
        cx, cy = center
        box = [cx - radius, cy - radius, cx + radius, cy + radius]
        self.draw.ellipse(box, fill=fill, outline=outline, width=width)

    def polyline(self, pts: Sequence[Point], fill: Color, width: int,
                 closed: bool = False) -> None:
        """Draw a smooth polyline with rounded joints and caps."""
        if len(pts) < 2:
            return
        seq = list(pts)
        if closed:
            seq.append(seq[0])
        self.draw.line(seq, fill=fill, width=width, joint='curve')
        cap_r = width / 2.0
        for pt in seq:
            self.circle(pt, cap_r, fill=fill)

    def arrow(self, tail: Point, tip: Point, fill: Color,
              *, width: int = 16, head_len: float = 44.0) -> None:
        """Draw a straight line arrow with a crisp triangular head."""
        dx, dy = tip[0] - tail[0], tip[1] - tail[1]
        length = math.hypot(dx, dy)
        if length == 0:
            return
        unit = (dx / length, dy / length)
        back = head_len - width * 0.35
        shaft_end = (tip[0] - unit[0] * back, tip[1] - unit[1] * back)
        self.polyline([tail, shaft_end], fill=fill, width=width)
        self.draw.polygon(_triangle_pts(tip, unit, head_len, half_ratio=0.56), fill=fill)

    def arc_points(self, arc: ArcSpec, steps: int = 48) -> list[Point]:
        """Sample points along ``(center, radius, start_deg, end_deg)``."""
        (cx, cy), radius, start_deg, end_deg = arc
        return [
            (
                cx + radius * math.cos(math.radians(start_deg + (end_deg - start_deg) * i / steps)),
                cy + radius * math.sin(math.radians(start_deg + (end_deg - start_deg) * i / steps)),
            )
            for i in range(steps + 1)
        ]

    def arc_arrow(
        self,
        arc: ArcSpec,
        fill: Color,
        *,
        width: int = 15,
        head_scale: float = 2.5,
        half_ratio: float = 0.52,
    ) -> None:
        """Draw a circular arc ending with a tangent arrowhead at ``end_deg``."""
        _, _, start_deg, end_deg = arc
        pts = self.arc_points(arc)
        self.polyline(pts[:-1], fill=fill, width=width)
        head_len = width * head_scale
        ang = math.radians(end_deg)
        direction = 1.0 if end_deg >= start_deg else -1.0
        unit = (-math.sin(ang) * direction, math.cos(ang) * direction)
        tip = (
            pts[-1][0] + unit[0] * (head_len * 0.35),
            pts[-1][1] + unit[1] * (head_len * 0.35),
        )
        self.draw.polygon(_triangle_pts(tip, unit, head_len, half_ratio=half_ratio), fill=fill)

    def punch_mask(self, draw_hole: Callable[[ImageDraw.ImageDraw], None]) -> None:
        """Subtract a drawn shape from this canvas's alpha channel."""
        cut = Image.new('L', (self.size, self.size), 255)
        draw_hole(ImageDraw.Draw(cut))
        self.img.putalpha(ImageChops.darker(self.img.getchannel('A'), cut))

    def gear(self, center: Point, radii: tuple[float, float, float],
             fill: Color, *, teeth: int = 8, hole_fill: Color | None = None) -> None:
        """Draw an angular mechanical gear; ``radii = (outer_r, root_r, hole_r)``."""
        cx, cy = center
        step = 2.0 * math.pi / teeth
        pts = [
            (
                cx + radii[r_idx] * math.cos(idx * step + frac * step),
                cy + radii[r_idx] * math.sin(idx * step + frac * step),
            )
            for idx in range(teeth)
            for frac, r_idx in _GEAR_PROFILE
        ]
        self.draw.polygon(pts, fill=fill)
        hole_r = radii[2]
        if hole_fill is not None:
            self.circle(center, hole_r, fill=hole_fill)
        else:
            self.punch_mask(lambda d: d.ellipse(
                [cx - hole_r, cy - hole_r, cx + hole_r, cy + hole_r], fill=0))

    def save(self, path: Path, out_size: int = OUT_SIZE) -> None:
        """Downsample with LANCZOS and write a square RGBA PNG."""
        self.img.resize((out_size, out_size), Image.Resampling.LANCZOS).save(path, format='PNG')


def _axes(canvas: _Canvas, box: tuple[float, float, float, float],
          width: int = 10, fill: Color = INK_MUTED) -> None:
    """Draw clean L-shaped plot axes inside ``(x0, y0, x1, y1)``."""
    x0, y0, x1, y1 = box
    canvas.polyline([(x0, y0), (x0, y1), (x1, y1)], fill=fill, width=width)


def _spectrum_curve_pts(box: tuple[float, float, float, float], steps: int = 64) -> list[Point]:
    """Generate a smooth double-peaked spectral distribution polyline inside ``box``."""
    x0, y0, x1, y1 = box
    w = x1 - x0
    h = y1 - y0
    pts: list[Point] = []
    for idx in range(steps + 1):
        t = idx / steps
        amp = (
            0.06
            + 0.72 * math.exp(-((t - 0.24) / 0.085) ** 2)
            + 0.88 * math.exp(-((t - 0.62) / 0.19) ** 2)
        )
        pts.append((x0 + t * w, y1 - min(1.0, amp) * h))
    return pts


def _build_name(canvas: _Canvas) -> None:
    """Toolbar: diagonal pencil over a crisp underline (Name spectrum)."""
    canvas.polyline([(26, 168), (166, 168)], fill=INK, width=13)
    cx0, cy0 = 40.0, 142.0
    inv_sqrt2 = 1.0 / math.sqrt(2.0)

    def pt(along: float, perp: float) -> Point:
        return (
            cx0 + (along + perp) * inv_sqrt2,
            cy0 + (-along + perp) * inv_sqrt2,
        )

    canvas.draw.polygon([pt(28, -16), pt(118, -16), pt(118, 16), pt(28, 16)], fill=AMBER)
    canvas.draw.polygon([pt(28, -16), pt(118, -16), pt(118, -2), pt(28, -2)], fill=AMBER_LIGHT)
    canvas.draw.polygon([pt(118, -16), pt(134, -16), pt(134, 16), pt(118, 16)], fill=SURFACE_TINT)
    canvas.draw.polygon(
        [pt(134, -15), pt(152, -13), pt(156, -7), pt(156, 7), pt(152, 13), pt(134, 15)],
        fill=CRIMSON,
    )
    canvas.draw.polygon([pt(28, -16), pt(0, 0), pt(28, 16)], fill=WOOD)
    canvas.draw.polygon([pt(12, -7), pt(0, 0), pt(12, 7)], fill=INK)


def _save_badge_arrow(canvas: _Canvas, center: Point, fill: Color) -> None:
    """Draw a clean downward save arrow badge with a subtle cutout halo."""
    cx, cy = center
    halo_pts = [
        (cx - 12, cy - 34), (cx + 12, cy - 34), (cx + 12, cy - 4),
        (cx + 34, cy - 4), (cx + 34, cy + 8), (cx + 4, cy + 40),
        (cx - 4, cy + 40), (cx - 34, cy + 8), (cx - 34, cy - 4), (cx - 12, cy - 4),
    ]
    canvas.draw.polygon(halo_pts, fill=SURFACE)
    canvas.arrow((cx, cy - 26), (cx, cy + 32), fill=fill, width=14, head_len=36)


def _build_plot_save(canvas: _Canvas) -> None:
    """Toolbar: rounded plot card with curve + emerald downward save badge."""
    canvas.draw.rounded_rectangle(
        [20, 22, 150, 146], radius=20, fill=SURFACE, outline=INK, width=10)
    _axes(canvas, (44, 46, 128, 120), width=8)
    pts = [(46, 114), (66, 60), (88, 92), (112, 54), (128, 108)]
    canvas.polyline(pts, fill=BLUE, width=11)
    _save_badge_arrow(canvas, (140, 134), EMERALD)


def _build_raw_save(canvas: _Canvas) -> None:
    """Toolbar: folded-corner document + blue downward save badge."""
    doc_poly = [(34, 20), (106, 20), (144, 58), (144, 162), (34, 162)]
    canvas.draw.polygon(doc_poly, fill=SURFACE)
    canvas.polyline(doc_poly, fill=INK, width=10, closed=True)
    canvas.draw.polygon([(106, 20), (106, 58), (144, 58)], fill=SURFACE_TINT)
    canvas.polyline([(106, 20), (106, 58), (144, 58)], fill=INK, width=9)
    for y_pos, x_end in ((80, 116), (104, 108), (128, 92)):
        canvas.polyline([(56, y_pos), (x_end, y_pos)], fill=INK_MUTED, width=9)
    _save_badge_arrow(canvas, (138, 132), BLUE)


def _build_history(canvas: _Canvas) -> None:
    """Toolbar: circular clock hands with full counterclockwise history rewind arrow."""
    canvas.arc_arrow(
        ((CENTER, CENTER), 66, 175, -138),
        INK,
        width=15,
        head_scale=3.0,
        half_ratio=0.60,
    )
    canvas.polyline([(CENTER, 56), (CENTER, CENTER), (128, 114)], fill=BLUE, width=14)


def _build_auto_capture(canvas: _Canvas) -> None:
    """Toolbar: dual emerald auto-cycle arrows surrounding a central lens dot."""
    canvas.arc_arrow(((CENTER, CENTER), 66, 208, 340), EMERALD, width=14)
    canvas.arc_arrow(((CENTER, CENTER), 66, 28, 160), EMERALD, width=14)
    canvas.circle((CENTER, CENTER), 32, fill=SURFACE, outline=INK, width=10)
    canvas.circle((CENTER, CENTER), 14, fill=EMERALD)


def _build_snapshot(canvas: _Canvas) -> None:
    """Toolbar: clean camera silhouette with centered circular glass lens."""
    canvas.draw.polygon([(62, 52), (76, 30), (116, 30), (130, 52)], fill=INK)
    canvas.draw.rounded_rectangle([20, 48, 172, 160], radius=22, fill=INK)
    canvas.circle((CENTER, 106), 38, fill=SURFACE)
    canvas.circle((CENTER, 106), 24, fill=BLUE)
    canvas.circle((86, 96), 8, fill=SURFACE)
    canvas.circle((146, 70), 8, fill=AMBER_LIGHT)


def _build_capture_opts(canvas: _Canvas) -> None:
    """Toolbar: three crisp equalizer sliders with emerald knobs."""
    for y_pos, knob_x in ((48, 62), (96, 128), (144, 80)):
        canvas.polyline([(26, y_pos), (166, y_pos)], fill=INK, width=12)
        canvas.circle((knob_x, y_pos), 22, fill=SURFACE)
        canvas.circle((knob_x, y_pos), 16, fill=EMERALD, outline=INK, width=5)


def _build_refresh(canvas: _Canvas) -> None:
    """Toolbar: paired teal and slate clockwise refresh loop arrows."""
    canvas.arc_arrow(((CENTER, CENTER), 62, 198, 336), TEAL, width=15)
    canvas.arc_arrow(((CENTER, CENTER), 62, 18, 156), INK, width=15)


def _build_oneshot(canvas: _Canvas) -> None:
    """Toolbar: single clockwise sweep arrow encircling a bold geometric '1'."""
    canvas.arc_arrow(((CENTER, CENTER), 66, 140, 415), BLUE, width=14)
    canvas.polyline([(74, 76), (98, 56), (98, 134)], fill=INK, width=15)
    canvas.polyline([(72, 134), (122, 134)], fill=INK, width=15)


def _build_graph_opts(canvas: _Canvas) -> None:
    """Toolbar: mini blue spectrum chart with amber 6-tooth gear badge."""
    _axes(canvas, (24, 24, 136, 130), width=10)
    canvas.polyline(
        [(26, 118), (52, 54), (78, 92), (104, 42), (126, 102)],
        fill=BLUE, width=13)
    canvas.circle((134, 134), 46, fill=SURFACE)
    canvas.gear((134, 134), (40, 27, 13), fill=AMBER, teeth=6, hole_fill=SURFACE)


def _build_app_opts(canvas: _Canvas) -> None:
    """Toolbar: centered 8-tooth preferences gear with bright blue hub."""
    canvas.gear((CENTER, CENTER), (74, 54, 24), fill=INK, teeth=8, hole_fill=SURFACE)
    canvas.circle((CENTER, CENTER), 14, fill=BLUE)


def _build_power(canvas: _Canvas) -> None:
    """Toolbar: classic open power ring with vertical crimson stem."""
    pts = canvas.arc_points(((CENTER, 104), 56, -42, 222), steps=64)
    canvas.polyline(pts, fill=CRIMSON, width=16)
    canvas.polyline([(CENTER, 24), (CENTER, 92)], fill=CRIMSON, width=16)


def _build_hist_live(canvas: _Canvas) -> None:
    """History: crimson live beacon dot flanked by symmetric signal arcs."""
    canvas.circle((CENTER, CENTER), 21, fill=CRIMSON)
    for radius, color in ((45, CRIMSON), (70, INK)):
        canvas.polyline(
            canvas.arc_points(((CENTER, CENTER), radius, -42, 42), steps=24),
            fill=color, width=12)
        canvas.polyline(
            canvas.arc_points(((CENTER, CENTER), radius, 138, 222), steps=24),
            fill=color, width=12)


def _build_hist_start(canvas: _Canvas) -> None:
    """History: stop bar on left + bold left-pointing arrow (|<-)."""
    canvas.polyline([(30, 40), (30, 152)], fill=INK, width=16)
    canvas.arrow((162, CENTER), (52, CENTER), fill=INK, width=16, head_len=50)


def _build_hist_back(canvas: _Canvas) -> None:
    """History: bold left-pointing arrow (<-)."""
    canvas.arrow((160, CENTER), (32, CENTER), fill=INK, width=16, head_len=56)


def _build_hist_forward(canvas: _Canvas) -> None:
    """History: bold right-pointing arrow (->)."""
    canvas.arrow((32, CENTER), (160, CENTER), fill=INK, width=16, head_len=56)


def _build_hist_end(canvas: _Canvas) -> None:
    """History: bold right-pointing arrow + stop bar on right (->|)."""
    canvas.arrow((30, CENTER), (140, CENTER), fill=INK, width=16, head_len=50)
    canvas.polyline([(162, 40), (162, 152)], fill=INK, width=16)


def _build_hist_add(canvas: _Canvas) -> None:
    """History: bold emerald plus sign (+)."""
    canvas.polyline([(34, CENTER), (158, CENTER)], fill=EMERALD, width=22)
    canvas.polyline([(CENTER, 34), (CENTER, 158)], fill=EMERALD, width=22)


def _build_remove(canvas: _Canvas) -> None:
    """History: bold crimson cross (x)."""
    canvas.polyline([(46, 46), (146, 146)], fill=CRIMSON, width=22)
    canvas.polyline([(146, 46), (46, 146)], fill=CRIMSON, width=22)


def _build_clear(canvas: _Canvas) -> None:
    """History: crisp crimson trash bin with transparent interior slat cutouts."""
    canvas.polyline([(74, 38), (74, 24), (118, 24), (118, 38)], fill=CRIMSON, width=11)
    canvas.polyline([(34, 44), (158, 44)], fill=CRIMSON, width=14)
    bucket = [(48, 60), (144, 60), (132, 166), (60, 166)]
    canvas.draw.polygon(bucket, fill=CRIMSON)
    canvas.polyline(bucket, fill=CRIMSON, width=10, closed=True)
    canvas.punch_mask(lambda d: (
        d.rounded_rectangle([76, 76, 88, 148], radius=4, fill=0),
        d.rounded_rectangle([104, 76, 116, 148], radius=4, fill=0),
    ))


def _build_line_graph(canvas: _Canvas) -> None:
    """GraphType: clean L-axes + smooth double-peaked blue curve."""
    box = (24.0, 26.0, 166.0, 164.0)
    _axes(canvas, box, width=11)
    pts = _spectrum_curve_pts((34.0, 28.0, 164.0, 154.0))
    canvas.polyline(pts, fill=BLUE, width=14)


def _build_spectrum_graph(
    canvas: _Canvas,
    *,
    curve_width: float = 10.0,
    axes_width: float = 11.0,
    flush_bottom: bool = False,
) -> None:
    """GraphType: smooth spectral curve filled underneath with rainbow strip."""
    scale = canvas.size / SIZE
    box = (24.0 * scale, 26.0 * scale, 166.0 * scale, 164.0 * scale)
    bottom = 160.0 if flush_bottom else 154.0
    pts = _spectrum_curve_pts(
        (34.0 * scale, 28.0 * scale, 164.0 * scale, bottom * scale),
        steps=max(64, int(round(64 * scale))),
    )
    poly_y = (bottom + 4.0) * scale
    poly = [(34.0 * scale, poly_y), *pts, (164.0 * scale, poly_y)]

    mask = Image.new('L', (canvas.size, canvas.size), 0)
    ImageDraw.Draw(mask).polygon(poly, fill=255)

    # Trim faint UV/IR dark tails so violet-through-red bands pop crisply at small sizes
    strip_u8 = np.clip(RAINBOW_DATA[0, 160:1720] * 255.0, 0, 255).astype(np.uint8)
    strip_img = Image.fromarray(strip_u8[None, :, :], mode='RGB').resize(
        (canvas.size, canvas.size), Image.Resampling.BILINEAR)
    filled = strip_img.convert('RGBA')
    filled.putalpha(mask)
    canvas.img = Image.alpha_composite(canvas.img, filled)
    canvas.draw = ImageDraw.Draw(canvas.img)

    canvas.polyline(pts, fill=INK, width=max(1, round(curve_width * scale)))
    _axes(canvas, box, width=max(1, round(axes_width * scale)), fill=INK)


def _gamut_fill_rgb(xyz: np.ndarray) -> np.ndarray:
    """Map positive ``XYZ`` vectors to vivid saturated sRGB in ``[0, 1]``."""
    rgb = colour.XYZ_to_sRGB(xyz, apply_cctf_encoding=False)
    min_c = rgb.min(axis=1)
    y_lum = np.maximum(xyz[:, 1], 1e-6)
    neg = min_c < 0.0
    if np.any(neg):
        y_m = y_lum[neg, None]
        factor = y_m / np.maximum(y_m - min_c[neg, None], 1e-6)
        rgb[neg] = y_m + factor * (rgb[neg] - y_m)
    rgb = np.clip(rgb, 0.0, None)
    rgb /= np.maximum(rgb.max(axis=1, keepdims=True), 1e-6)
    return np.clip(colour.models.eotf_inverse_sRGB(rgb), 0.0, 1.0)


def _cie_boundary_and_white(space: str) -> tuple[np.ndarray, np.ndarray]:
    """Return spectral locus boundary points and D65 white point for ``space``."""
    xyz_locus = colour.MSDS_CMFS['CIE 1931 2 Degree Standard Observer'].values
    d65_xy = colour.CCS_ILLUMINANTS['CIE 1931 2 Degree Standard Observer']['D65']
    if space == '1931':
        return colour.XYZ_to_xy(xyz_locus), np.asarray(d65_xy)
    if space == '1960':
        return (
            colour.UCS_to_uv(colour.XYZ_to_UCS(xyz_locus)),
            colour.UCS_to_uv(colour.XYZ_to_UCS(colour.xy_to_XYZ(d65_xy))),
        )
    return (
        colour.xy_to_Luv_uv(colour.XYZ_to_xy(xyz_locus)),
        colour.xy_to_Luv_uv(d65_xy),
    )


def _cie_coords_to_xyz(space: str, coords: np.ndarray) -> np.ndarray:
    """Convert ``(N, 2)`` diagram coordinates in ``space`` back into CIE XYZ."""
    if space == '1931':
        return colour.xy_to_XYZ(coords)
    if space == '1960':
        return colour.UCS_to_XYZ(colour.uv_to_UCS(coords))
    return colour.xy_to_XYZ(colour.Luv_uv_to_xy(coords))


def _cie_grid_rgba(
    mask: Image.Image,
    bounds: tuple[np.ndarray, float, float, float],
    space: str,
) -> Image.Image:
    """Compute sRGB RGBA pixels inside ``mask`` using diagram transforms."""
    min_c, off_x, off_y, scale = bounds
    yy, xx = np.nonzero(np.asarray(mask) > 0)
    coords = np.column_stack([
        min_c[0] + (xx - off_x) / scale,
        min_c[1] + (SIZE - off_y - yy) / scale,
    ])
    rgba = np.zeros((SIZE, SIZE, 4), dtype=np.uint8)
    rgb = _gamut_fill_rgb(_cie_coords_to_xyz(space, coords))
    rgba[yy, xx, :3] = np.clip(rgb * 255.0, 0, 255).astype(np.uint8)
    rgba[yy, xx, 3] = 255
    return Image.fromarray(rgba, mode='RGBA')


def _draw_cie_locus(canvas: _Canvas, space: str) -> None:
    """Render an authentic CIE chromaticity horseshoe filled with true sRGB gradient."""
    pts_norm, white_pt = _cie_boundary_and_white(space)
    min_c, max_c = pts_norm.min(axis=0), pts_norm.max(axis=0)
    scale = (SIZE - 48.0) / max(float(max_c[0] - min_c[0]), float(max_c[1] - min_c[1]))
    off_x = (SIZE - (max_c[0] - min_c[0]) * scale) / 2.0
    off_y = (SIZE - (max_c[1] - min_c[1]) * scale) / 2.0

    def to_px(pt: np.ndarray) -> Point:
        return (
            float(off_x + (pt[0] - min_c[0]) * scale),
            float(SIZE - off_y - (pt[1] - min_c[1]) * scale),
        )

    poly_px = [to_px(p) for p in pts_norm]
    mask = Image.new('L', (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).polygon(poly_px, fill=255)
    interior = _cie_grid_rgba(mask, (min_c, off_x, off_y, scale), space)
    canvas.img = Image.alpha_composite(canvas.img, interior)
    canvas.draw = ImageDraw.Draw(canvas.img)

    canvas.polyline(poly_px, fill=INK, width=9, closed=True)
    canvas.circle(to_px(white_pt), 11, fill=SURFACE, outline=INK, width=5)


def _build_cie1931_graph(canvas: _Canvas) -> None:
    """GraphType: CIE 1931 xy chromaticity diagram."""
    _draw_cie_locus(canvas, '1931')


def _build_cie1960ucs_graph(canvas: _Canvas) -> None:
    """GraphType: CIE 1960 UCS uv chromaticity diagram."""
    _draw_cie_locus(canvas, '1960')


def _build_cie1976ucs_graph(canvas: _Canvas) -> None:
    """GraphType: CIE 1976 UCS u'v' chromaticity diagram."""
    _draw_cie_locus(canvas, '1976')


def _hue_wheel_rgba(radius: float) -> Image.Image:
    """Render a crisp rainbow hue-wheel backdrop disc of ``radius``."""
    yy, xx = np.mgrid[0:SIZE, 0:SIZE]
    dx, dy = xx - CENTER, yy - CENTER
    dist = np.hypot(dx, dy)
    hue = (np.degrees(np.arctan2(-dy, dx)) % 360.0) / 360.0
    sat = np.clip(0.18 + 0.72 * (dist / radius), 0.18, 0.90)
    rgb = colour.HSV_to_RGB(np.stack([hue, sat, np.full_like(hue, 0.98)], axis=-1))

    rgba = np.zeros((SIZE, SIZE, 4), dtype=np.uint8)
    inside = dist <= radius
    rgba[inside, :3] = np.clip(rgb[inside] * 255.0, 0, 255).astype(np.uint8)
    rgba[inside, 3] = 255
    return Image.fromarray(rgba, mode='RGBA')


def _build_tm30_graph(canvas: _Canvas) -> None:
    """GraphType: TM-30-18 circular hue backdrop + reference ring + distorted polygon."""
    canvas.img = Image.alpha_composite(canvas.img, _hue_wheel_rgba(74.0))
    canvas.draw = ImageDraw.Draw(canvas.img)
    canvas.circle((CENTER, CENTER), 74, fill=None, outline=INK, width=7)
    canvas.circle((CENTER, CENTER), 46, fill=None, outline=INK, width=7)

    gamut_pts = [
        (
            CENTER + rad * math.cos(ang),
            CENTER + rad * math.sin(ang),
        )
        for idx in range(12)
        for ang in (math.radians(idx * 30.0),)
        for rad in (46.0 * (1.0 + 0.18 * math.cos(2.0 * ang - 0.6) - 0.08 * math.sin(3.0 * ang)),)
    ]
    canvas.polyline(gamut_pts, fill=CRIMSON, width=9, closed=True)


def _build_ces_graph(canvas: _Canvas) -> None:
    """GraphType: 3x3 TM-30 CES color chart swatch grid inside a rounded frame."""
    canvas.draw.rounded_rectangle(
        [24.0, 24.0, 168.0, 168.0],
        radius=18.0,
        fill=SURFACE,
        outline=INK,
        width=9,
    )
    swatches = (
        (202, 97, 131, 255), (218, 96, 74, 255), (254, 180, 95, 255),
        (235, 217, 105, 255), (101, 152, 74, 255), (0, 161, 138, 255),
        (48, 145, 196, 255), (97, 88, 157, 255), (174, 74, 121, 255),
    )
    cell = 34.0
    gap = 8.0
    origin = (SIZE - (3.0 * cell + 2.0 * gap)) / 2.0
    for idx, color in enumerate(swatches):
        row, col = divmod(idx, 3)
        x0 = origin + col * (cell + gap)
        y0 = origin + row * (cell + gap)
        canvas.draw.rounded_rectangle(
            [x0, y0, x0 + cell, y0 + cell],
            radius=5.0,
            fill=color,
        )


def _build_overlay_graph(canvas: _Canvas) -> None:
    """GraphType: clean axes with three distinct overlaid spectral curves."""
    _axes(canvas, (24.0, 26.0, 166.0, 164.0), width=11)
    xs = [34.0 + (idx / 48.0) * 130.0 for idx in range(49)]
    specs = (
        (BLUE, 0.35, 0.28, 36.0),
        (CRIMSON, 0.56, 0.36, 72.0),
        (EMERALD, 0.72, 0.25, 108.0),
    )
    for color, peak_t, amp, base_y in specs:
        pts = [
            (
                x,
                max(26.0, min(154.0, base_y + 42.0 - amp * 120.0 * math.exp(
                    -(((idx / 48.0) - peak_t) / 0.18) ** 2))),
            )
            for idx, x in enumerate(xs)
        ]
        canvas.polyline(pts, fill=color, width=11)


def _build_cri_graph(canvas: _Canvas) -> None:
    """GraphType: clean L-axes + five colored CRI R_i bars."""
    bar_specs = (
        (40.0, 72.0, (194, 143, 134, 255)),
        (65.0, 32.0, (255, 221, 61, 255)),
        (90.0, 56.0, (17, 162, 114, 255)),
        (115.0, 88.0, (2, 85, 160, 255)),
        (140.0, 48.0, (190, 30, 51, 255)),
    )
    bar_w = 18.0
    bottom = 160.0
    for x0, top, color in bar_specs:
        canvas.draw.rectangle([x0, top, x0 + bar_w, bottom], fill=color)
    _axes(canvas, (24.0, 26.0, 166.0, 164.0), width=11, fill=INK)


ICON_BUILDERS: dict[str, Callable[[_Canvas], None]] = {
    'name': _build_name,
    'plot_save': _build_plot_save,
    'raw_save': _build_raw_save,
    'history': _build_history,
    'auto_capture': _build_auto_capture,
    'snapshot': _build_snapshot,
    'capture_opts': _build_capture_opts,
    'refresh': _build_refresh,
    'oneshot': _build_oneshot,
    'graph_opts': _build_graph_opts,
    'app_opts': _build_app_opts,
    'power': _build_power,
    'hist_live': _build_hist_live,
    'hist_start': _build_hist_start,
    'hist_back': _build_hist_back,
    'hist_forward': _build_hist_forward,
    'hist_end': _build_hist_end,
    'hist_add': _build_hist_add,
    'remove': _build_remove,
    'clear': _build_clear,
    'line_graph': _build_line_graph,
    'spectrum_graph': _build_spectrum_graph,
    'cie1931_graph': _build_cie1931_graph,
    'cie1960ucs_graph': _build_cie1960ucs_graph,
    'cie1976ucs_graph': _build_cie1976ucs_graph,
    'tm30_graph': _build_tm30_graph,
    'ces_graph': _build_ces_graph,
    'cri_graph': _build_cri_graph,
    'overlay_graph': _build_overlay_graph,
}


def main() -> None:
    """Regenerate all 29 96x96 RGBA UI icon PNGs and the 256x256 RGBA app icon."""
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    for name, builder in ICON_BUILDERS.items():
        canvas = _Canvas(SIZE)
        builder(canvas)
        canvas.save(ICON_DIR / f'{name}.png')
    app_canvas = _Canvas(APP_ICON_SUPERSAMPLE)
    _build_spectrum_graph(
        app_canvas,
        curve_width=APP_ICON_CURVE_WIDTH,
        axes_width=APP_ICON_AXES_WIDTH,
        flush_bottom=True,
    )
    app_canvas.save(ICON_DIR / 'app_icon.png', out_size=APP_ICON_SIZE)


if __name__ == '__main__':
    main()
