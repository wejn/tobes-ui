"""PIL-composited badge strip icons and hit-testing for HistoryTreeview."""

from dataclasses import dataclass
from functools import lru_cache
import io
import math
import tkinter as tk
from typing import Literal

from PIL import Image, ImageDraw

SpectrumRole = Literal['reference', 'dark'] | None

FLAG_SLOTS: tuple[str, ...] = ('visible', 'locked', 'unsaved', 'role')

_CANVAS_SIZE = 64
_TRANSPARENT = (0, 0, 0, 0)
_INK = (36, 46, 60, 255)
_INK_MUTED = (120, 134, 150, 185)
_DOT_OFF = (156, 168, 182, 125)
_BLUE = (29, 108, 224, 255)
_BLUE_TINT = (206, 224, 250, 255)
_DARK_BADGE = (52, 60, 82, 255)
_AMBER = (217, 119, 6, 255)
_UNSAVED_COLOR = (214, 72, 42, 255)
_HIDDEN_COLOR = (180, 68, 76, 215)
_WHITE = (255, 255, 255, 255)


@dataclass(frozen=True)
class BadgeState:
    """Visual flag state rendered into a single HistoryTreeview row strip."""

    visible: bool = True
    locked: bool = False
    unsaved: bool = False
    role: SpectrumRole = None


@dataclass(frozen=True)
class BadgeStripMetrics:
    """DPI-scaled pixel geometry for the ``#0`` flag badge strip column."""

    scale: float
    slot_w: int
    slot_h: int
    slot_gap: int
    margin_x: int
    col_pad: int

    @property
    def strip_width(self) -> int:
        """Return rendered strip PNG width in pixels."""
        count = len(FLAG_SLOTS)
        return 2 * self.margin_x + count * self.slot_w + (count - 1) * self.slot_gap

    @property
    def strip_height(self) -> int:
        """Return rendered strip PNG height in pixels."""
        return self.slot_h

    @property
    def column_width(self) -> int:
        """Return total width for the ``#0`` column including outer padding."""
        return self.strip_width + 2 * self.col_pad

    def slot_x_range(self, index: int) -> tuple[int, int]:
        """Return ``(x0, x1)`` pixel span of slot ``index`` inside the strip image."""
        x0 = self.margin_x + index * (self.slot_w + self.slot_gap)
        return (x0, x0 + self.slot_w)

    def slot_center_x(self, slot: str) -> int:
        """Return horizontal center pixel of ``slot`` inside column ``#0``."""
        index = FLAG_SLOTS.index(slot)
        x0, x1 = self.slot_x_range(index)
        return self.col_pad + (x0 + x1) // 2

    def slot_at_x(self, rel_x: float) -> str | None:
        """Map a column-relative X coordinate to the nearest flag slot name."""
        if rel_x < 0 or rel_x >= self.column_width:
            return None
        return min(
            FLAG_SLOTS,
            key=lambda slot: (abs(rel_x - self.slot_center_x(slot)), FLAG_SLOTS.index(slot)),
        )


def compute_badge_metrics(scale: float = 1.0) -> BadgeStripMetrics:
    """Compute DPI-scaled badge strip geometry clamped to >= 1.0x baseline."""
    eff_scale = max(1.0, float(scale))
    return BadgeStripMetrics(
        scale=eff_scale,
        slot_w=max(12, int(round(14 * eff_scale))),
        slot_h=max(12, int(round(14 * eff_scale))),
        slot_gap=max(1, int(round(2 * eff_scale))),
        margin_x=max(1, int(round(2 * eff_scale))),
        col_pad=max(3, int(round(4 * eff_scale))),
    )


def _new_slot_canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new('RGBA', (_CANVAS_SIZE, _CANVAS_SIZE), _TRANSPARENT)
    return img, ImageDraw.Draw(img)


def _eye_outline_points(
    cx: float, cy: float, half_w: float, half_h: float
) -> list[tuple[float, float]]:
    """Return closed polygon points for a symmetric almond eye outline."""
    steps = 16
    top = []
    bottom = []
    for i in range(steps + 1):
        t = i / steps
        x = cx - half_w + 2.0 * half_w * t
        arch = math.sin(math.pi * t) ** 0.85
        top.append((x, cy - half_h * arch))
        bottom.append((x, cy + half_h * arch))
    return top + bottom[-2:0:-1]


def _draw_dot(draw: ImageDraw.ImageDraw, color: tuple[int, int, int, int], radius: float) -> None:
    cx = cy = _CANVAS_SIZE / 2.0
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=color)


def _draw_eye(
    draw: ImageDraw.ImageDraw,
    color: tuple[int, int, int, int],
    *,
    slashed: bool = False,
    line_width: int = 6,
) -> None:
    cx = cy = _CANVAS_SIZE / 2.0
    pts = _eye_outline_points(cx, cy, half_w=24.0, half_h=15.0)
    draw.line(pts + [pts[0]], fill=color, width=line_width, joint='curve')
    pupil_r = 6.5 if not slashed else 5.5
    draw.ellipse((cx - pupil_r, cy - pupil_r, cx + pupil_r, cy + pupil_r), fill=color)
    if slashed:
        draw.line((12, 52, 52, 12), fill=_HIDDEN_COLOR, width=8)
        draw.ellipse((8, 48, 16, 56), fill=_HIDDEN_COLOR)
        draw.ellipse((48, 8, 56, 16), fill=_HIDDEN_COLOR)


def _draw_padlock(
    draw: ImageDraw.ImageDraw,
    color: tuple[int, int, int, int],
    *,
    filled: bool,
) -> None:
    # Shackle arc
    draw.arc((20, 9, 44, 34), start=180, end=0, fill=color, width=6)
    draw.line((20, 21, 20, 30), fill=color, width=6)
    draw.line((44, 21, 44, 30), fill=color, width=6)
    body = (14, 28, 50, 56)
    if filled:
        draw.rounded_rectangle(body, radius=7, fill=color)
        draw.ellipse((28, 37, 36, 45), fill=_WHITE)
        draw.rectangle((30, 42, 34, 50), fill=_WHITE)
    else:
        draw.rounded_rectangle(body, radius=7, outline=color, width=6)
        draw.ellipse((28, 39, 36, 47), fill=color)


def _draw_floppy(draw: ImageDraw.ImageDraw, color: tuple[int, int, int, int]) -> None:
    # Classic save disk outline with chamfered top-right corner
    outline = [(12, 10), (44, 10), (54, 20), (54, 54), (12, 54), (12, 10)]
    draw.line(outline, fill=color, width=6, joint='curve')
    draw.rectangle((21, 12, 41, 25), outline=color, width=5)
    draw.rectangle((20, 36, 46, 52), outline=color, width=5)


def _draw_role_header(draw: ImageDraw.ImageDraw) -> None:
    # Split light/dark circle representing Dark (left) and Reference (right)
    box = (10, 10, 54, 54)
    draw.pieslice(box, start=90, end=270, fill=_DARK_BADGE)
    draw.pieslice(box, start=270, end=90, fill=_BLUE_TINT)
    draw.ellipse(box, outline=_INK, width=6)
    draw.line((32, 10, 32, 54), fill=_INK, width=4)


def _draw_vector_r(draw: ImageDraw.ImageDraw, color: tuple[int, int, int, int]) -> None:
    w = 7
    draw.line((21, 17, 21, 47), fill=color, width=w)
    draw.line((21, 17, 35, 17), fill=color, width=w)
    draw.arc((27, 17, 45, 33), start=270, end=90, fill=color, width=w)
    draw.line((21, 33, 35, 33), fill=color, width=w)
    draw.line((32, 33, 45, 47), fill=color, width=w)
    for px, py in ((21, 17), (21, 47), (45, 47)):
        draw.ellipse((px - 3, py - 3, px + 3, py + 3), fill=color)


def _draw_vector_d(draw: ImageDraw.ImageDraw, color: tuple[int, int, int, int]) -> None:
    w = 7
    draw.line((21, 17, 21, 47), fill=color, width=w)
    draw.line((21, 17, 32, 17), fill=color, width=w)
    draw.line((21, 47, 32, 47), fill=color, width=w)
    draw.arc((18, 17, 47, 47), start=270, end=90, fill=color, width=w)
    for px, py in ((21, 17), (21, 47)):
        draw.ellipse((px - 3, py - 3, px + 3, py + 3), fill=color)


def _draw_role_badge(draw: ImageDraw.ImageDraw, role: Literal['reference', 'dark']) -> None:
    bg = _BLUE if role == 'reference' else _DARK_BADGE
    draw.rounded_rectangle((5, 5, 59, 59), radius=14, fill=bg)
    if role == 'reference':
        _draw_vector_r(draw, _WHITE)
    else:
        _draw_vector_d(draw, _WHITE)


def _downsample(img: Image.Image, slot_w: int, slot_h: int) -> Image.Image:
    return img.resize((slot_w, slot_h), Image.Resampling.LANCZOS)


def _compose_strip_png(
    slots: list[Image.Image],
    slot_w: int,
    slot_h: int,
    slot_gap: int,
    margin_x: int,
) -> bytes:
    count = len(slots)
    width = 2 * margin_x + count * slot_w + (count - 1) * slot_gap
    strip = Image.new('RGBA', (width, slot_h), _TRANSPARENT)
    for idx, tile in enumerate(slots):
        x0 = margin_x + idx * (slot_w + slot_gap)
        strip.paste(tile, (x0, 0), tile)
    buf = io.BytesIO()
    strip.save(buf, format='PNG')
    return buf.getvalue()


@lru_cache(maxsize=32)
def _render_header_strip_png_cached(
    slot_w: int,
    slot_h: int,
    slot_gap: int,
    margin_x: int,
) -> bytes:
    tiles = []
    for drawer in (
        lambda d: _draw_eye(d, _INK, line_width=6),
        lambda d: _draw_padlock(d, _INK, filled=False),
        lambda d: _draw_floppy(d, _INK),
        _draw_role_header,
    ):
        canvas, draw = _new_slot_canvas()
        drawer(draw)
        tiles.append(_downsample(canvas, slot_w, slot_h))
    return _compose_strip_png(tiles, slot_w, slot_h, slot_gap, margin_x)


def render_header_strip_png(metrics: BadgeStripMetrics) -> bytes:
    """Render the 4-slot header icon strip PNG bytes for ``metrics``."""
    return _render_header_strip_png_cached(
        metrics.slot_w, metrics.slot_h, metrics.slot_gap, metrics.margin_x
    )


@lru_cache(maxsize=128)
def _render_row_strip_png_cached(
    slot_w: int,
    slot_h: int,
    slot_gap: int,
    margin_x: int,
    state: BadgeState,
) -> bytes:
    vis_img, vis_draw = _new_slot_canvas()
    if state.visible:
        _draw_eye(vis_draw, _INK_MUTED, line_width=5)
    else:
        _draw_eye(vis_draw, _DOT_OFF, slashed=True, line_width=5)

    lock_img, lock_draw = _new_slot_canvas()
    if state.locked:
        _draw_padlock(lock_draw, _AMBER, filled=True)
    else:
        _draw_dot(lock_draw, _DOT_OFF, radius=6.5)

    unsaved_img, unsaved_draw = _new_slot_canvas()
    if state.unsaved:
        _draw_dot(unsaved_draw, _UNSAVED_COLOR, radius=16.0)
    else:
        _draw_dot(unsaved_draw, _DOT_OFF, radius=6.5)

    role_img, role_draw = _new_slot_canvas()
    if state.role in ('reference', 'dark'):
        _draw_role_badge(role_draw, state.role)
    else:
        _draw_dot(role_draw, _DOT_OFF, radius=6.5)

    tiles = [
        _downsample(canvas, slot_w, slot_h)
        for canvas in (vis_img, lock_img, unsaved_img, role_img)
    ]
    return _compose_strip_png(tiles, slot_w, slot_h, slot_gap, margin_x)


def render_row_strip_png(state: BadgeState, metrics: BadgeStripMetrics) -> bytes:
    """Render a 4-slot row badge strip PNG bytes for ``state`` and ``metrics``."""
    return _render_row_strip_png_cached(
        metrics.slot_w, metrics.slot_h, metrics.slot_gap, metrics.margin_x, state
    )


class BadgeImageCache:
    """Owns Tk PhotoImage instances for one HistoryTreeview DPI configuration."""

    def __init__(self, master: tk.Misc, metrics: BadgeStripMetrics) -> None:
        self.master = master
        self.metrics = metrics
        self._header: tk.PhotoImage | None = None
        self._rows: dict[BadgeState, tk.PhotoImage] = {}

    def header_photo(self) -> tk.PhotoImage:
        """Return the cached Tk PhotoImage for the ``#0`` header strip."""
        if self._header is None:
            data = render_header_strip_png(self.metrics)
            self._header = tk.PhotoImage(data=data, master=self.master)
        return self._header

    def row_photo(self, state: BadgeState) -> tk.PhotoImage:
        """Return the cached Tk PhotoImage for a row ``BadgeState``."""
        photo = self._rows.get(state)
        if photo is None:
            data = render_row_strip_png(state, self.metrics)
            photo = tk.PhotoImage(data=data, master=self.master)
            self._rows[state] = photo
        return photo
