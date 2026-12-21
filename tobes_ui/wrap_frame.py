"""Flow/wrapping container widget for dynamically wrapping controls across rows."""

# pylint: disable=too-many-ancestors

from collections.abc import Callable, Iterable, Sequence
import tkinter as tk
from typing import Any


def _group_rows(
    item_sizes: Sequence[tuple[int, int]],
    available_width: int,
    pad_x: int,
) -> list[tuple[list[tuple[int, int]], int]]:
    """Group item sizes into rows of ``([(x, width), ...], row_height)``."""
    rows: list[tuple[list[tuple[int, int]], int]] = []
    cur_row: list[tuple[int, int]] = []
    cur_x = pad_x
    cur_height = 0

    for raw_w, raw_h in item_sizes:
        width = max(0, int(raw_w))
        height = max(0, int(raw_h))
        if cur_row and cur_x + width + pad_x > available_width:
            rows.append((cur_row, cur_height))
            cur_row = []
            cur_x = pad_x
            cur_height = 0

        cur_row.append((cur_x, width))
        cur_x += width + pad_x
        cur_height = max(cur_height, height)

    rows.append((cur_row, cur_height))
    return rows


def compute_wrap_layout(
    item_sizes: Sequence[tuple[int, int]],
    available_width: int,
    padx: int = 5,
    pady: int = 5,
) -> tuple[list[tuple[int, int, int, int]], int]:
    """Compute row-wrapped ``(x, y, width, height)`` placements and total height.

    Each item keeps its own requested width (so wider widgets on later rows never
    stretch earlier columns) and stretches vertically to match the tallest sibling
    on the same row. The first item on any row always stays on that row even when
    wider than ``available_width``, preventing empty rows or infinite wrapping.
    """
    if not item_sizes:
        return [], 0

    pad_x = max(0, int(padx))
    pad_y = max(0, int(pady))

    placements: list[tuple[int, int, int, int]] = []
    cur_y = pad_y
    for row_items, row_height in _group_rows(item_sizes, available_width, pad_x):
        placements.extend((x, cur_y, w, row_height) for x, w in row_items)
        cur_y += row_height + pad_y

    return placements, cur_y


class WrapFrame(tk.Frame):
    """Frame that arranges registered child widgets in wrapping horizontal rows."""

    def __init__(
        self,
        parent: Any,
        *,
        padx: int = 5,
        pady: int = 5,
        on_height_change: Callable[[int], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(parent, **kwargs)
        self._padx = padx
        self._pady = pady
        self._on_height_change = on_height_change
        self._items: list[Any] = []
        self._last_layout_key: tuple[int, tuple[tuple[int, int], ...]] | None = None
        self._last_height: int | None = None
        self.bind('<Configure>', self._on_configure)

    def add_many(self, widgets: Iterable[Any]) -> None:
        """Register multiple child widgets and lay them out once."""
        added = False
        for widget in widgets:
            if widget not in self._items:
                self._items.append(widget)
                added = True
        if added:
            self._last_layout_key = None
            self.reflow()

    def _measure_items(self) -> tuple[tuple[int, int], ...]:
        return tuple(
            (widget.winfo_reqwidth(), widget.winfo_reqheight())
            for widget in self._items
        )

    def _effective_width(
        self,
        available_width: int | None,
        sizes: Sequence[tuple[int, int]],
    ) -> int:
        if available_width is not None:
            return int(available_width)
        current_width = int(self.winfo_width())
        if current_width > 1:
            return current_width
        master = getattr(self, 'master', None)
        if master is not None and callable(getattr(master, 'winfo_width', None)):
            try:
                master_width = int(master.winfo_width())
            except (tk.TclError, ValueError, TypeError):
                master_width = 0
            if master_width > 1:
                return master_width
        if not sizes:
            return 0
        # Before Tk maps the frame, lay out on a single row so initial reqheight
        # is one row tall rather than every widget stacked in a 1px column.
        pad_x = max(0, int(self._padx))
        return sum(max(0, int(w)) for w, _h in sizes) + pad_x * (len(sizes) + 1)

    def reflow(self, available_width: int | None = None) -> bool:
        """Recompute placements and update frame height if layout changed.

        Returns ``True`` when placements or height were updated, ``False`` if the
        cached layout for ``(effective_width, item_sizes)`` was already active.
        """
        sizes = self._measure_items()
        width = self._effective_width(available_width, sizes)
        layout_key = (width, sizes)
        if layout_key == self._last_layout_key:
            return False

        placements, total_height = compute_wrap_layout(
            sizes, width, padx=self._padx, pady=self._pady
        )
        for widget, (pos_x, pos_y, item_w, item_h) in zip(self._items, placements):
            widget.place(x=pos_x, y=pos_y, width=item_w, height=item_h)

        self._last_layout_key = layout_key
        if total_height != self._last_height:
            self._last_height = total_height
            self.configure(height=total_height)
            if self._on_height_change is not None:
                self._on_height_change(total_height)
        return True

    def _on_configure(self, event: Any) -> None:
        if event.width <= 1:
            return
        self.reflow(event.width)
