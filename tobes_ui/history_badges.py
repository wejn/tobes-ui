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
FLAG_SLOTS_WITH_COLOR: tuple[str, ...] = ('visible', 'locked', 'unsaved', 'role', 'color')

_CANVAS_SIZE = 64
_TRANSPARENT = (0, 0, 0, 0)
_INK = (36, 46, 60, 255)
_INK_MUTED = (96, 110, 128, 215)
_EYE_HIDDEN = (118, 130, 146, 180)
_DOT_OFF = (132, 144, 160, 165)
_BLUE = (29, 108, 224, 255)
_BLUE_TINT = (206, 224, 250, 255)
_DARK_BADGE = (52, 60, 82, 255)
_DARK_BADGE_SEL = (34, 40, 56, 255)
_AMBER = (217, 119, 6, 255)
_AMBER_SEL = (252, 192, 56, 255)
_UNSAVED_COLOR = (214, 72, 42, 255)
_UNSAVED_COLOR_SEL = (255, 112, 76, 255)
_HIDDEN_COLOR = (192, 58, 66, 235)
_HIDDEN_COLOR_SEL = (255, 118, 118, 255)
_EYE_VISIBLE_SEL = (242, 246, 252, 235)
_EYE_HIDDEN_SEL = (226, 234, 244, 200)
_DOT_OFF_SEL = (224, 234, 246, 175)
_PALETTE_BLUE = (31, 119, 180, 255)
_PALETTE_ORANGE = (255, 127, 14, 255)
_PALETTE_GREEN = (44, 160, 44, 255)
_WHITE = (255, 255, 255, 255)


@dataclass(frozen=True)
class BadgeState:
    """Visual flag state rendered into a single HistoryTreeview row strip."""

    visible: bool = True
    locked: bool = False
    unsaved: bool = False
    role: SpectrumRole = None
    selected: bool = False
    color: str | None = None


@dataclass(frozen=True)
class BadgeStripMetrics:
    """DPI-scaled pixel geometry for the ``#0`` flag badge strip column."""

    scale: float
    slot_w: int
    slot_h: int
    slot_gap: int
    margin_x: int
    col_pad: int
    include_color: bool = False

    @property
    def slots(self) -> tuple[str, ...]:
        """Return ordered slot names present in this strip."""
        return FLAG_SLOTS_WITH_COLOR if self.include_color else FLAG_SLOTS

    @property
    def strip_width(self) -> int:
        """Return rendered strip PNG width in pixels."""
        count = len(self.slots)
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
        index = self.slots.index(slot)
        x0, x1 = self.slot_x_range(index)
        return self.col_pad + (x0 + x1) // 2

    def slot_at_x(self, rel_x: float) -> str | None:
        """Map a column-relative X coordinate to the nearest flag slot name."""
        if rel_x < 0 or rel_x >= self.column_width:
            return None
        slots = self.slots
        return min(
            slots,
            key=lambda slot: (abs(rel_x - self.slot_center_x(slot)), slots.index(slot)),
        )


def compute_badge_metrics(
    scale: float = 1.0, *, include_color: bool = False
) -> BadgeStripMetrics:
    """Compute DPI-scaled badge strip geometry clamped to >= 1.0x baseline."""
    eff_scale = max(1.0, float(scale))
    return BadgeStripMetrics(
        scale=eff_scale,
        slot_w=max(12, int(round(14 * eff_scale))),
        slot_h=max(12, int(round(14 * eff_scale))),
        slot_gap=max(1, int(round(2 * eff_scale))),
        margin_x=max(1, int(round(2 * eff_scale))),
        col_pad=max(3, int(round(4 * eff_scale))),
        include_color=bool(include_color),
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


def _draw_dot(
    draw: ImageDraw.ImageDraw,
    color: tuple[int, int, int, int],
    radius: float,
    *,
    outline: tuple[int, int, int, int] | None = None,
    width: int = 0,
) -> None:
    cx = cy = _CANVAS_SIZE / 2.0
    draw.ellipse(
        (cx - radius, cy - radius, cx + radius, cy + radius),
        fill=color,
        outline=outline,
        width=width,
    )


def _draw_eye(
    draw: ImageDraw.ImageDraw,
    color: tuple[int, int, int, int],
    *,
    slashed: bool = False,
    slash_color: tuple[int, int, int, int] = _HIDDEN_COLOR,
    line_width: int = 6,
) -> None:
    cx = cy = _CANVAS_SIZE / 2.0
    pts = _eye_outline_points(cx, cy, half_w=24.0, half_h=15.0)
    draw.line(pts + [pts[0]], fill=color, width=line_width, joint='curve')
    pupil_r = 6.5 if not slashed else 5.5
    draw.ellipse((cx - pupil_r, cy - pupil_r, cx + pupil_r, cy + pupil_r), fill=color)
    if slashed:
        draw.line((12, 52, 52, 12), fill=slash_color, width=8)
        draw.ellipse((8, 48, 16, 56), fill=slash_color)
        draw.ellipse((48, 8, 56, 16), fill=slash_color)


def _draw_padlock(
    draw: ImageDraw.ImageDraw,
    color: tuple[int, int, int, int],
    *,
    filled: bool,
    keyhole_color: tuple[int, int, int, int] = _WHITE,
) -> None:
    # Shackle arc
    draw.arc((20, 9, 44, 34), start=180, end=0, fill=color, width=6)
    draw.line((20, 21, 20, 30), fill=color, width=6)
    draw.line((44, 21, 44, 30), fill=color, width=6)
    body = (14, 28, 50, 56)
    if filled:
        draw.rounded_rectangle(body, radius=7, fill=color)
        draw.ellipse((28, 37, 36, 45), fill=keyhole_color)
        draw.rectangle((30, 42, 34, 50), fill=keyhole_color)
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


def _draw_role_badge(
    draw: ImageDraw.ImageDraw,
    role: Literal['reference', 'dark'],
    *,
    selected: bool = False,
) -> None:
    if role == 'reference':
        if selected:
            draw.rounded_rectangle((5, 5, 59, 59), radius=14, fill=_WHITE)
            _draw_vector_r(draw, _BLUE)
        else:
            draw.rounded_rectangle((5, 5, 59, 59), radius=14, fill=_BLUE)
            _draw_vector_r(draw, _WHITE)
    elif selected:
        draw.rounded_rectangle((5, 5, 59, 59), radius=14, fill=_DARK_BADGE_SEL,
                               outline=_WHITE, width=5)
        _draw_vector_d(draw, _WHITE)
    else:
        draw.rounded_rectangle((5, 5, 59, 59), radius=14, fill=_DARK_BADGE)
        _draw_vector_d(draw, _WHITE)


def _parse_hex_rgba(color: str | None) -> tuple[int, int, int, int] | None:
    """Parse ``#rgb``, ``#rrggbb``, or ``#rrggbbaa`` hex string to RGBA bytes."""
    if not isinstance(color, str):
        return None
    hex_str = color.strip().lstrip('#')
    if len(hex_str) == 3:
        hex_str = ''.join(ch * 2 for ch in hex_str) + 'ff'
    elif len(hex_str) == 6:
        hex_str = hex_str + 'ff'
    elif len(hex_str) != 8:
        return None
    try:
        r = int(hex_str[0:2], 16)
        g = int(hex_str[2:4], 16)
        b = int(hex_str[4:6], 16)
        a = int(hex_str[6:8], 16)
    except ValueError:
        return None
    return (r, g, b, a)


def _draw_color_header(draw: ImageDraw.ImageDraw) -> None:
    # 3-dot palette triangle representing curve colors in Overlay graph
    radius = 11.0
    for (cx, cy), fill in (
        ((32.0, 19.0), _PALETTE_BLUE),
        ((19.0, 43.0), _PALETTE_ORANGE),
        ((45.0, 43.0), _PALETTE_GREEN),
    ):
        draw.ellipse(
            (cx - radius, cy - radius, cx + radius, cy + radius),
            fill=fill,
            outline=_INK,
            width=3,
        )


def _draw_color_swatch(
    draw: ImageDraw.ImageDraw, color: str | None, *, selected: bool = False
) -> None:
    rgba = _parse_hex_rgba(color)
    if rgba is None:
        return
    outline = _WHITE if selected else _INK
    width = 6 if selected else 5
    _draw_dot(draw, rgba, radius=17.5, outline=outline, width=width)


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
    include_color: bool = False,
) -> bytes:
    drawers = [
        lambda d: _draw_eye(d, _INK, line_width=6),
        lambda d: _draw_padlock(d, _INK, filled=False),
        lambda d: _draw_floppy(d, _INK),
        _draw_role_header,
    ]
    if include_color:
        drawers.append(_draw_color_header)
    tiles = []
    for drawer in drawers:
        canvas, draw = _new_slot_canvas()
        drawer(draw)
        tiles.append(_downsample(canvas, slot_w, slot_h))
    return _compose_strip_png(tiles, slot_w, slot_h, slot_gap, margin_x)


def render_header_strip_png(metrics: BadgeStripMetrics) -> bytes:
    """Render the 4- or 5-slot header icon strip PNG bytes for ``metrics``."""
    return _render_header_strip_png_cached(
        metrics.slot_w,
        metrics.slot_h,
        metrics.slot_gap,
        metrics.margin_x,
        metrics.include_color,
    )


@lru_cache(maxsize=512)
def _render_row_strip_png_cached(
    geometry: tuple[int, int, int, int],
    state: BadgeState,
    include_color: bool = False,
) -> bytes:
    slot_w, slot_h, slot_gap, margin_x = geometry
    sel = state.selected
    dot_color = _DOT_OFF_SEL if sel else _DOT_OFF
    tiles: list[Image.Image] = []

    canvas, draw = _new_slot_canvas()
    if state.visible:
        _draw_eye(draw, _EYE_VISIBLE_SEL if sel else _INK_MUTED, line_width=5)
    else:
        _draw_eye(
            draw,
            _EYE_HIDDEN_SEL if sel else _EYE_HIDDEN,
            slashed=True,
            slash_color=_HIDDEN_COLOR_SEL if sel else _HIDDEN_COLOR,
            line_width=5,
        )
    tiles.append(_downsample(canvas, slot_w, slot_h))

    canvas, draw = _new_slot_canvas()
    if state.locked:
        _draw_padlock(
            draw, _AMBER_SEL if sel else _AMBER, filled=True,
            keyhole_color=_DARK_BADGE if sel else _WHITE,
        )
    else:
        _draw_dot(draw, dot_color, radius=6.5)
    tiles.append(_downsample(canvas, slot_w, slot_h))

    canvas, draw = _new_slot_canvas()
    if state.unsaved:
        if sel:
            _draw_dot(draw, _UNSAVED_COLOR_SEL, radius=16.0, outline=_WHITE, width=4)
        else:
            _draw_dot(draw, _UNSAVED_COLOR, radius=16.0)
    else:
        _draw_dot(draw, dot_color, radius=6.5)
    tiles.append(_downsample(canvas, slot_w, slot_h))

    canvas, draw = _new_slot_canvas()
    if state.role in ('reference', 'dark'):
        _draw_role_badge(draw, state.role, selected=sel)
    else:
        _draw_dot(draw, dot_color, radius=6.5)
    tiles.append(_downsample(canvas, slot_w, slot_h))

    if include_color:
        canvas, draw = _new_slot_canvas()
        _draw_color_swatch(draw, state.color, selected=sel)
        tiles.append(_downsample(canvas, slot_w, slot_h))

    return _compose_strip_png(tiles, slot_w, slot_h, slot_gap, margin_x)


def render_row_strip_png(state: BadgeState, metrics: BadgeStripMetrics) -> bytes:
    """Render a 4- or 5-slot row badge strip PNG bytes for ``state`` and ``metrics``."""
    effective_state = (
        state if metrics.include_color else BadgeState(
            visible=state.visible,
            locked=state.locked,
            unsaved=state.unsaved,
            role=state.role,
            selected=state.selected,
        )
    )
    return _render_row_strip_png_cached(
        (metrics.slot_w, metrics.slot_h, metrics.slot_gap, metrics.margin_x),
        effective_state,
        metrics.include_color,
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

    def prune(self, active_states: set[BadgeState], *, max_entries: int = 128) -> None:
        """Evict unused row PhotoImages once cache size exceeds ``max_entries``."""
        if len(self._rows) <= max_entries:
            return
        for state in list(self._rows):
            if state not in active_states:
                self._rows.pop(state, None)
