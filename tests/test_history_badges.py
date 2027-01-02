"""Unit and live-Tk tests for HistoryTreeview PIL badge strip rendering."""

import io
import itertools
import tkinter as tk

from PIL import Image
import pytest

from tobes_ui.history_badges import (
    BadgeImageCache,
    BadgeState,
    FLAG_SLOTS,
    compute_badge_metrics,
    render_header_strip_png,
    render_row_strip_png,
)

# pylint: disable=missing-function-docstring


def test_badge_metrics_scale_monotonically_and_stay_compact():
    m1 = compute_badge_metrics(1.0)
    m144 = compute_badge_metrics(1.44)
    m2 = compute_badge_metrics(2.0)

    assert m1.column_width < 85
    assert m1.strip_width < m144.strip_width < m2.strip_width
    assert m1.strip_height < m144.strip_height < m2.strip_height
    assert m1.column_width < m144.column_width < m2.column_width

    # Clamped below 1.0
    assert compute_badge_metrics(0.5) == m1


def test_slot_at_x_hits_all_slots_gaps_and_edges():
    metrics = compute_badge_metrics(1.0)
    assert metrics.slot_at_x(-1) is None
    assert metrics.slot_at_x(-0.1) is None
    assert metrics.slot_at_x(metrics.column_width) is None
    assert metrics.slot_at_x(metrics.column_width + 5) is None

    # Left and right padding map cleanly to outer slots
    assert metrics.slot_at_x(0) == FLAG_SLOTS[0]
    assert metrics.slot_at_x(metrics.column_width - 1) == FLAG_SLOTS[-1]

    for slot in FLAG_SLOTS:
        cx = metrics.slot_center_x(slot)
        assert metrics.slot_at_x(cx) == slot

    # Exact midpoint between adjacent slots breaks ties to the left slot
    for left, right in itertools.pairwise(FLAG_SLOTS):
        mid = (metrics.slot_center_x(left) + metrics.slot_center_x(right)) / 2.0
        assert metrics.slot_at_x(mid) == left
        assert metrics.slot_at_x(mid + 1.0) == right


def test_all_badge_states_and_header_render_distinct_rgba_pngs():
    metrics = compute_badge_metrics(1.0)
    expected_size = (metrics.strip_width, metrics.strip_height)

    header_png = render_header_strip_png(metrics)
    with Image.open(io.BytesIO(header_png)) as header_img:
        assert header_img.mode == 'RGBA'
        assert header_img.size == expected_size

    seen_pngs: set[bytes] = set()
    states = [
        BadgeState(visible=v, locked=lk, unsaved=u, role=r, selected=s)
        for s in (False, True)
        for v in (False, True)
        for lk in (False, True)
        for u in (False, True)
        for r in (None, 'reference', 'dark')
    ]
    assert len(states) == 48

    for state in states:
        png = render_row_strip_png(state, metrics)
        assert png not in seen_pngs
        seen_pngs.add(png)
        with Image.open(io.BytesIO(png)) as img:
            assert img.mode == 'RGBA'
            assert img.size == expected_size

    assert header_png not in seen_pngs


def _slot_max_color_dist(
    strip_img: Image.Image, metrics, slot: str, bg: tuple[int, int, int], *, non_red: bool = False
) -> float:
    x0, x1 = metrics.slot_x_range(FLAG_SLOTS.index(slot))
    raw = strip_img.crop((x0, 0, x1, metrics.strip_height)).tobytes()
    best = 0.0
    for idx in range(0, len(raw), 4):
        if raw[idx + 3] < 10:
            continue
        alpha = raw[idx + 3] / 255.0
        comp = tuple(ch * alpha + bch * (1.0 - alpha) for ch, bch in zip(raw[idx:idx + 3], bg))
        if non_red and (comp[0] - max(comp[1], comp[2])) > 40:
            continue
        best = max(best, sum((c - bch) ** 2 for c, bch in zip(comp, bg)) ** 0.5)
    return best


def test_selected_row_icons_have_high_contrast_on_selection_blue():
    metrics = compute_badge_metrics(1.0)
    sel_bg = (74, 105, 132)  # ttk default '#4a6984'

    cases = [
        (BadgeState(visible=True, locked=False, unsaved=False, role=None, selected=True),
         [('visible', False, 110.0), ('locked', False, 60.0),
          ('unsaved', False, 60.0), ('role', False, 60.0)]),
        (BadgeState(visible=False, locked=True, unsaved=True, role='reference', selected=True),
         [('visible', True, 110.0), ('locked', False, 110.0),
          ('unsaved', False, 110.0), ('role', False, 110.0)]),
        (BadgeState(visible=False, locked=False, unsaved=False, role='dark', selected=True),
         [('visible', True, 110.0), ('role', False, 110.0)]),
    ]
    for state, checks in cases:
        with Image.open(io.BytesIO(render_row_strip_png(state, metrics))) as img:
            for slot, non_red, min_dist in checks:
                assert _slot_max_color_dist(img, metrics, slot, sel_bg, non_red=non_red) > min_dist


def test_badge_image_cache_creates_and_reuses_photoimages():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Cannot open Tk display: {exc}')
        return
    try:
        root.withdraw()
        metrics = compute_badge_metrics(1.5)
        cache = BadgeImageCache(root, metrics)

        h1 = cache.header_photo()
        h2 = cache.header_photo()
        assert h1 is h2
        assert h1.width() == metrics.strip_width
        assert h1.height() == metrics.strip_height

        s_ref = BadgeState(visible=True, locked=True, unsaved=True, role='reference')
        s_dark = BadgeState(visible=False, locked=False, unsaved=False, role='dark')
        r1 = cache.row_photo(s_ref)
        r2 = cache.row_photo(s_ref)
        d1 = cache.row_photo(s_dark)

        assert r1 is r2
        assert r1 is not d1
        assert r1.width() == metrics.strip_width
        assert r1.height() == metrics.strip_height
    finally:
        root.destroy()


def test_color_slot_metrics_and_slot_at_x():
    from tobes_ui.history_badges import FLAG_SLOTS_WITH_COLOR  # pylint: disable=import-outside-toplevel

    m4 = compute_badge_metrics(1.0)
    m5 = compute_badge_metrics(1.0, include_color=True)
    m5_hi = compute_badge_metrics(2.0, include_color=True)

    assert m4.slots == FLAG_SLOTS
    assert m5.slots == FLAG_SLOTS_WITH_COLOR
    assert m5.strip_width == m4.strip_width + m5.slot_w + m5.slot_gap
    assert m5.column_width == m4.column_width + m5.slot_w + m5.slot_gap
    assert m5_hi.column_width > m5.column_width
    assert m5.slot_at_x(m5.slot_center_x('color')) == 'color'
    assert m5.slot_at_x(m5.column_width - 1) == 'color'
    assert m5.slot_at_x(m5.column_width) is None


def test_color_swatch_rendering_and_contrast():
    m4 = compute_badge_metrics(1.0)
    m5 = compute_badge_metrics(1.0, include_color=True)

    # Color ignored when include_color=False so 4-slot PNGs remain identical
    base = render_row_strip_png(BadgeState(color=None), m4)
    assert render_row_strip_png(BadgeState(color='#1f77b4'), m4) == base

    header5 = render_header_strip_png(m5)
    with Image.open(io.BytesIO(header5)) as img:
        assert img.size == (m5.strip_width, m5.strip_height)

    # Distinct colors produce distinct PNGs; None and invalid hex stay transparent in 5th slot
    png_none = render_row_strip_png(BadgeState(color=None), m5)
    png_bad = render_row_strip_png(BadgeState(color='not-a-hex'), m5)
    assert png_none == png_bad
    png_blue = render_row_strip_png(BadgeState(color='#1f77b4'), m5)
    png_short = render_row_strip_png(BadgeState(color='#f00'), m5)
    assert png_blue != png_none
    assert png_short != png_blue

    x0, x1 = m5.slot_x_range(4)
    with Image.open(io.BytesIO(png_none)) as img_none:
        raw_none = img_none.crop((x0, 0, x1, m5.strip_height)).tobytes()
        assert all(a == 0 for a in raw_none[3::4])

    # Contrast checks: pale yellow on white (unselected) and near-black on selection blue
    def _color_slot_dist(state: BadgeState, bg: tuple[int, int, int]) -> float:
        with Image.open(io.BytesIO(render_row_strip_png(state, m5))) as img:
            raw = img.crop((x0, 0, x1, m5.strip_height)).tobytes()
        best = 0.0
        for idx in range(0, len(raw), 4):
            if raw[idx + 3] < 10:
                continue
            alpha = raw[idx + 3] / 255.0
            comp = tuple(ch * alpha + bch * (1.0 - alpha) for ch, bch in zip(raw[idx:idx + 3], bg))
            best = max(best, sum((c - bch) ** 2 for c, bch in zip(comp, bg)) ** 0.5)
        return best

    assert _color_slot_dist(BadgeState(color='#f0e442', selected=False), (255, 255, 255)) > 110.0
    assert _color_slot_dist(BadgeState(color='#111111', selected=True), (74, 105, 132)) > 110.0


def test_color_swatch_borderless_and_enlarged():
    m5 = compute_badge_metrics(1.0, include_color=True)
    x0, x1 = m5.slot_x_range(4)

    png_orange = render_row_strip_png(BadgeState(color='#ff7f0e', selected=False), m5)
    png_orange_sel = render_row_strip_png(BadgeState(color='#ff7f0e', selected=True), m5)
    assert png_orange != png_orange_sel
    with Image.open(io.BytesIO(png_orange)) as img_orange:
        raw_orange = img_orange.crop((x0, 0, x1, m5.strip_height)).tobytes()
    opaque_orange = [
        raw_orange[idx:idx + 3]
        for idx in range(0, len(raw_orange), 4)
        if raw_orange[idx + 3] >= 200
    ]
    assert len(opaque_orange) >= 55
    assert all(px[0] >= 200 for px in opaque_orange)


def test_badge_image_cache_prune_keeps_active_states():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Cannot open Tk display: {exc}')
        return
    try:
        root.withdraw()
        cache = BadgeImageCache(root, compute_badge_metrics(1.0, include_color=True))
        active = BadgeState(color='#1f77b4')
        stale = BadgeState(color='#ff7f0e')
        p_active = cache.row_photo(active)
        cache.row_photo(stale)
        cache.prune({active}, max_entries=1)
        assert cache.row_photo(active) is p_active
        assert stale not in cache._rows  # pylint: disable=protected-access
    finally:
        root.destroy()
