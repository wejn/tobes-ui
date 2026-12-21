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
        BadgeState(visible=v, locked=lk, unsaved=u, role=r)
        for v in (False, True)
        for lk in (False, True)
        for u in (False, True)
        for r in (None, 'reference', 'dark')
    ]
    assert len(states) == 24

    for state in states:
        png = render_row_strip_png(state, metrics)
        assert png not in seen_pngs
        seen_pngs.add(png)
        with Image.open(io.BytesIO(png)) as img:
            assert img.mode == 'RGBA'
            assert img.size == expected_size

    assert header_png not in seen_pngs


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
