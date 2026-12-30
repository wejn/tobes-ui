"""History panel (Treeview)."""

# pylint: disable=too-many-ancestors,too-many-lines

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial, wraps
from typing import Literal

import tkinter as tk
from tkinter import font as tkfont, ttk

from tobes_ui.captured_spectrum import CapturedSpectrum
from tobes_ui.common_gui import ui_dpi_scale
from tobes_ui.history_badges import (
    BadgeImageCache,
    BadgeState,
    BadgeStripMetrics,
    FLAG_SLOTS,
    SpectrumRole,
    compute_badge_metrics,
)
from tobes_ui.logger import LOGGER
from tobes_ui.tooltip import DynamicToolTip
from tobes_ui.types import split_typed_name
from tobes_ui.ui_elements import ActionSpec, ShortcutRegistry, format_shortcuts

_HISTORY_LEGEND = "Icons: Eye=Visible  Lock=Locked  Dot=Unsaved (U)  Badge=Ref (R)"
_HISTORY_LEGEND_WITH_DARK = (
    "Icons: Eye=Visible  Lock=Locked  Dot=Unsaved (U)  Badge=Role (R/D)"
)
_SHORTCUTS_PER_ROW = 3
_SHIFT_MASK = 0x0001
_TREEVIEW_STYLE = 'History.Treeview'

_HISTORY_SHORTCUT_DEFS = (
    ('history_select', 'Select', '_on_select', ('<Return>',), True),
    ('history_vis_toggle', 'Vis', '_on_vis_toggle', ('<v>', '<V>'), True),
    ('history_lock_toggle', 'Lock', '_on_lock_toggle', ('<l>', '<L>'), True),
    ('history_ref_toggle', 'Ref', '_on_ref_toggle', ('<r>', '<R>'), True),
    ('history_dark_toggle', 'Dark', '_on_dark_toggle', ('<d>', '<D>'), False),
    ('history_save', 'Save', '_on_save', ('<s>', '<S>'), True),
    ('history_rename', 'Rename', '_on_rename', ('<n>', '<N>'), True),
    ('history_delete', 'Remove', '_on_delete', ('<Delete>', '<KeyPress-Delete>'), True),
    ('history_select_all', 'Select all', '_on_select_all', ('<Control-a>',), True),
    ('history_clear_selection', 'Clear selection', '_on_focus_out', ('<Control-A>',), False),
)


def _build_history_shortcuts_text(*, include_dark: bool = False) -> str:
    entries = [
        f'{"/".join(format_shortcuts(shortcuts))}={label}'
        for name, label, _method, shortcuts, show in _HISTORY_SHORTCUT_DEFS
        if show or (include_dark and name == 'history_dark_toggle')
    ]
    entries.append('Ctrl+O=Load')
    rows = [
        '  '.join(entries[idx:idx + _SHORTCUTS_PER_ROW])
        for idx in range(0, len(entries), _SHORTCUTS_PER_ROW)
    ]
    if not rows:
        return 'Keys:'
    return '\n'.join([f'Keys: {rows[0]}', *(f'  {row}' for row in rows[1:])])


def _display_file_name(file_name: str | None) -> str | None:
    """Return bare filename without loader prefix or directory path."""
    if not file_name:
        return None
    _file_type, path = split_typed_name(file_name)
    cleaned = path.rstrip('/\\')
    if not cleaned:
        return None
    base = cleaned.rsplit('/', 1)[-1].rsplit('\\', 1)[-1]
    return base or None


_HISTORY_SHORTCUTS = _build_history_shortcuts_text()
_HISTORY_SHORTCUTS_WITH_DARK = _build_history_shortcuts_text(include_dark=True)

_HEADING_TOOLTIPS = {
    'visible': (
        "Visible: eye shown in overlays, slashed eye hidden\n"
        "Heading click: Left=show all, Middle=toggle all, Right=hide all"
    ),
    'locked': (
        "Locked: amber padlock kept on eviction, dot evictable\n"
        "Heading click: Left=lock all, Middle=toggle all, Right=unlock all"
    ),
    'unsaved': (
        "Unsaved (U): red dot unsaved changes, dot saved\n"
        "Heading click: save all unsaved spectra"
    ),
    'role': (
        "Role (R): R active reference, dot regular\n"
        "Heading click: Right-click=clear reference"
    ),
    'color': "Color: curve color in Overlay graph",
    'name': "Name: spectrum title (bold=current, green=live, gray=hidden)",
}

_ROLE_HEADING_TOOLTIP_WITH_DARK = (
    "Role (R/D): R active reference, D active dark, dot regular\n"
    "Heading click: Right-click=clear reference/dark"
)

_CELL_COL_HINTS = {
    'visible': "Double-click eye: toggle overlay visibility",
    'locked': "Double-click lock: toggle lock (protects from history eviction)",
    'unsaved': "Double-click U dot: save spectrum as JSON",
    'role': "Double-click R: set/clear reference spectrum",
    'color': "Overlay curve color (double-click to select)",
    'name': "Double-click Name: select as active spectrum",
}

_ROLE_CELL_HINT_WITH_DARK = (
    "Double-click R/D: toggle reference (Shift/Middle-click: toggle dark)"
)


def _resolve_font(font_spec: str, fallback: tkfont.Font) -> tkfont.Font:
    if not font_spec:
        return fallback
    try:
        return tkfont.nametofont(font_spec)
    except tk.TclError:
        try:
            return tkfont.Font(font=font_spec)
        except tk.TclError:
            return fallback


def _strip_tree_indicator(layout: list) -> list:
    """Recursively remove ``Treeitem.indicator`` from a Treeview.Item layout."""
    out = []
    for elem, opts in layout:
        if elem == 'Treeitem.indicator':
            continue
        new_opts = dict(opts)
        if 'children' in new_opts:
            new_opts['children'] = _strip_tree_indicator(new_opts['children'])
        out.append((elem, new_opts))
    return out


def _heading_image_left(layout: list) -> list:
    """Place ``Treeheading.image`` on the left to align with ``#0`` row icons."""
    out = []
    for elem, opts in layout:
        new_opts = dict(opts)
        if elem == 'Treeheading.image':
            new_opts['side'] = 'left'
        if 'children' in new_opts:
            new_opts['children'] = _heading_image_left(new_opts['children'])
        out.append((elem, new_opts))
    return out


@dataclass(frozen=True)
class HistoryColumn:
    """Holds config for columns of HistoryTreeview"""
    text: str
    anchor: str
    width: int
    stretch: bool
    reader: Callable[[CapturedSpectrum], str]
    sample_values: tuple[str, ...] = ()


def _compute_column_width(
    config: HistoryColumn,
    measure_fonts: Sequence[tkfont.Font],
    *,
    scale: float = 1.0,
) -> tuple[int, int]:
    """Return ``(width, minwidth)`` measured against actual Treeview/Heading fonts."""
    eff_scale = max(1.0, float(scale))
    pad = int(round(12 * eff_scale))
    if config.stretch:
        heading_w = max(font.measure(config.text) for font in measure_fonts)
        min_w = max(int(round(60 * eff_scale)), heading_w + pad)
        scaled_w = int(round(config.width * eff_scale))
        return (max(scaled_w, min_w), min_w)

    samples = (config.text, *config.sample_values)
    text_w = max(
        (font.measure(sample) for font in measure_fonts for sample in samples),
        default=0,
    )
    tight_w = max(int(round(16 * eff_scale)), text_w + pad)
    return (tight_w, tight_w)


@dataclass(frozen=True)
class HistoryCallbacks:  # pylint: disable=too-many-instance-attributes
    """Typed action and item-lookup callbacks injected into HistoryTreeview."""

    on_select: Callable[[list[int]], None] | None = None
    on_visibility_change: Callable[..., None] | None = None
    on_locked_change: Callable[..., None] | None = None
    on_reference_change: Callable[..., None] | None = None
    on_dark_change: Callable[..., None] | None = None
    on_save: Callable[..., None] | None = None
    on_rename: Callable[[list[int]], None] | None = None
    on_delete: Callable[[list[int]], None] | None = None
    on_add_files: Callable[[], None] | None = None
    get_item: Callable[[int], CapturedSpectrum | None] | None = None
    is_reference: Callable[[int], bool] | None = None
    is_dark: Callable[[int], bool] | None = None


def with_selection(func):
    """Wrapper that ensures callbacks and selection are set."""
    @wraps(func)
    def wrapper(self, *args, **kwargs):
        if self._callbacks is None:  # pylint: disable=protected-access
            return

        if not self.selection():
            return

        func(self, *args, **kwargs)

    return wrapper


class HistoryTreeview(ttk.Treeview):  # pylint: disable=too-many-ancestors,too-many-instance-attributes
    """Implements Treeview for SpectrumHistory with a ``#0`` badge icon strip."""

    FLAG_SLOTS = FLAG_SLOTS

    HISTORY_COLUMNS = {
        'name': HistoryColumn(
            text='Name', anchor='w', width=120, stretch=True,
            reader=lambda e: 'Last acquisition' if e.live else str(e.spectrum.graph_title()),
        ),
    }

    CURRENT_TAG = 'current'
    NOT_VISIBLE_TAG = 'notvisible'
    LIVE_TAG = 'live'
    SHORTCUT_DEFS = _HISTORY_SHORTCUT_DEFS

    def __init__(
        self,
        parent,
        callbacks: HistoryCallbacks | None = None,
        *,
        shortcut_registry: ShortcutRegistry | None = None,
        **kwargs,
    ):
        self._callbacks = callbacks
        self._current_iid = None  # currently active iid in the treeview
        self._uid_to_iid = {}  # unique id to insertion index
        self._iid_to_uid = {}  # insertion index to unique id
        self._iid_to_badge_state: dict[str, BadgeState] = {}
        self._selected_iids: set[str] = set()
        self._item_colors: dict[int, str] = {}
        self._show_color_slot: bool = False
        self._badge_metrics = compute_badge_metrics(1.0)
        self._badge_cache: BadgeImageCache | None = None
        self._context_menu: tk.Menu | None = None
        self._see_after_id: str | None = None

        super().__init__(
            parent,
            style=_TREEVIEW_STYLE,
            columns=list(self.HISTORY_COLUMNS.keys()),
            show="tree headings",
            **kwargs,
        )

        self._configure_columns_and_tags()
        self._register_shortcuts(shortcut_registry)

        self.bind('<<TreeviewSelect>>', self._on_selection_change)
        self.bind('<Double-1>', self._on_double_click)
        self.bind('<FocusOut>', self._on_focus_out)
        self.bind('<Button-1>', self._on_click)
        self.bind('<Button-2>', self._on_click)
        self.bind('<Button-3>', self._on_click)

        self._tooltip = DynamicToolTip(self, self._tooltip_for_event)

    def destroy(self) -> None:
        """Cancel pending idle scroll callbacks before destroying the widget."""
        self._cancel_pending_see()
        self._destroy_context_menu()
        super().destroy()

    @property
    def _metrics(self) -> BadgeStripMetrics:
        return getattr(self, '_badge_metrics', None) or compute_badge_metrics(1.0)

    def _apply_badge_style(
        self, style: ttk.Style, eff_scale: float, metrics: BadgeStripMetrics, linespace: int
    ) -> None:
        """Configure the custom ``History.Treeview`` layout, indent, and rowheight."""
        try:
            style.layout(f'{_TREEVIEW_STYLE}.Item',
                         _strip_tree_indicator(style.layout('Treeview.Item')))
            style.layout(f'{_TREEVIEW_STYLE}.Heading',
                         _heading_image_left(style.layout('Treeview.Heading')))
        except tk.TclError:
            pass
        rowheight = max(int(round(20 * eff_scale)), linespace + int(round(4 * eff_scale)),
                        metrics.strip_height + int(round(4 * eff_scale)))
        style.configure(_TREEVIEW_STYLE, indent=0, rowheight=rowheight)

    def _refresh_row_images(self, cache: BadgeImageCache) -> None:
        """Re-apply row badge strip images from ``cache`` before swapping caches."""
        selected_iids = getattr(self, '_selected_iids', set())
        for iid in self.get_children():
            sel = iid in selected_iids
            item = self._item_for_iid(iid)
            if item is not None:
                state = self._badge_state_for(item, selected=sel)
            else:
                state = replace(self._iid_to_badge_state.get(iid, BadgeState()), selected=sel)
            self._iid_to_badge_state[iid] = state
            self.item(iid, image=cache.row_photo(state))

    def _configure_columns_and_tags(self) -> None:
        """Configure the ``#0`` badge strip, stretched name column, and row tags."""
        style = ttk.Style(self)
        default_font = _resolve_font(
            style.lookup('Treeview', 'font') or 'TkDefaultFont', tkfont.nametofont('TkDefaultFont')
        )
        bold_font = default_font.copy()
        bold_font.configure(weight='bold')
        heading_font = _resolve_font(
            style.lookup('Treeview.Heading', 'font') or 'TkHeadingFont', default_font
        )
        measure_fonts = (default_font, bold_font, heading_font)
        self._name_measure_fonts = (bold_font, heading_font)
        eff_scale = max(1.0, float(ui_dpi_scale(self)))
        metrics = compute_badge_metrics(
            eff_scale, include_color=getattr(self, '_show_color_slot', False)
        )
        linespace = max(default_font.metrics('linespace'), bold_font.metrics('linespace'))
        self._apply_badge_style(style, eff_scale, metrics, linespace)

        new_cache = BadgeImageCache(self, metrics)
        self.heading('#0', text='', image=new_cache.header_photo(), anchor='w')
        self.column('#0', width=metrics.column_width, minwidth=metrics.column_width,
                    anchor='w', stretch=False)

        for col, config in self.HISTORY_COLUMNS.items():
            width, minwidth = _compute_column_width(config, measure_fonts, scale=eff_scale)
            self.heading(col, text=config.text)
            self.column(col, width=width, minwidth=minwidth,
                        anchor=config.anchor, stretch=config.stretch)

        # Re-apply row images before replacing self._badge_cache so Tk never drops live photos.
        self._refresh_row_images(new_cache)
        self._badge_metrics = metrics
        self._badge_cache = new_cache
        self.tag_configure(self.CURRENT_TAG, font=bold_font, background='lightgray')
        self.tag_configure(self.NOT_VISIBLE_TAG, foreground='lightgray')
        self.tag_configure(self.LIVE_TAG, foreground='green')

    def refresh_columns(self) -> None:
        """Recompute badge strip, column widths, row height, and fonts (e.g. after DPI change)."""
        self._configure_columns_and_tags()

    def _register_shortcuts(self, shortcut_registry: ShortcutRegistry | None) -> None:
        """Register declarative keyboard shortcuts via ``shortcut_registry``."""
        registry = ShortcutRegistry() if shortcut_registry is None else shortcut_registry
        for name, label, method_name, shortcuts, _show in self.SHORTCUT_DEFS:
            handler = partial(getattr(self, method_name), None)
            spec = ActionSpec(name=name, icon='', tooltip=label,
                              callback=handler, shortcuts=shortcuts)
            registry.register(self, spec, handler=handler)

    def natural_width(self) -> int:
        """Return total width needed to show all columns and full entry names."""
        scale = ui_dpi_scale(self)
        fixed_w = int(self.column('#0', 'width')) + sum(
            int(self.column(col, 'width'))
            for col, cfg in self.HISTORY_COLUMNS.items()
            if not cfg.stretch
        )
        name_idx = list(self.HISTORY_COLUMNS.keys()).index('name')
        texts = [self.HISTORY_COLUMNS['name'].text]
        for iid in self.get_children():
            vals = self.item(iid, 'values')
            if vals and len(vals) > name_idx:
                texts.append(str(vals[name_idx]))
        max_text_w = max(
            (font.measure(text) for font in self._name_measure_fonts for text in texts),
            default=0,
        )
        name_w = max(
            int(self.column('name', 'minwidth')),
            max_text_w + int(round(16 * scale)),
        )
        return fixed_w + name_w + int(round(4 * scale))

    @classmethod
    def _column_key_from_id(cls, col_id: str) -> str | None:
        if not isinstance(col_id, str) or not col_id.startswith('#'):
            return None
        try:
            idx = int(col_id[1:]) - 1
        except ValueError:
            return None
        keys = list(cls.HISTORY_COLUMNS.keys())
        if 0 <= idx < len(keys):
            return keys[idx]
        return None

    def _resolve_target_key(
        self, x: int, col_id: str, region: str, iid: str | None
    ) -> str | None:
        """Resolve a pointer X position and Treeview column id to a slot or column key."""
        if col_id == '#0':
            col_x0 = 0
            if region in ('tree', 'cell') and iid:
                try:
                    box = self.bbox(iid, '#0')
                except (tk.TclError, AttributeError):
                    box = ''
                if box:
                    col_x0 = int(box[0])
            return self._metrics.slot_at_x(x - col_x0)
        return self._column_key_from_id(col_id)

    def _item_for_iid(self, iid: str | None) -> CapturedSpectrum | None:
        if not iid or self._callbacks is None or self._callbacks.get_item is None:
            return None
        uid = getattr(self, '_iid_to_uid', {}).get(iid)
        if uid is None:
            return None
        return self._callbacks.get_item(uid)

    def _has_dark_support(self) -> bool:
        cb = self._callbacks
        return cb is not None and (cb.on_dark_change is not None or cb.is_dark is not None)

    def _is_reference(self, item: CapturedSpectrum) -> bool:
        cb = self._callbacks.is_reference if self._callbacks is not None else None
        return bool(cb(item.uid)) if cb is not None else False

    def _is_dark(self, item: CapturedSpectrum) -> bool:
        cb = self._callbacks.is_dark if self._callbacks is not None else None
        return bool(cb(item.uid)) if cb is not None else False

    def _role_for(self, item: CapturedSpectrum) -> SpectrumRole:
        if self._is_reference(item):
            return 'reference'
        if self._is_dark(item):
            return 'dark'
        return None

    def _badge_state_for(self, item: CapturedSpectrum, *, selected: bool = False) -> BadgeState:
        show_color = getattr(self, '_show_color_slot', False)
        item_colors = getattr(self, '_item_colors', {})
        return BadgeState(
            visible=bool(item.visible),
            locked=bool(item.locked),
            unsaved=bool(item.dirty),
            role=self._role_for(item),
            selected=selected,
            color=item_colors.get(item.uid) if show_color else None,
        )

    def _update_changed_row_colors(
        self, old_colors: dict[int, str], new_colors: dict[int, str]
    ) -> None:
        cache = getattr(self, '_badge_cache', None)
        if cache is None:
            return
        states = getattr(self, '_iid_to_badge_state', None)
        selected_iids = getattr(self, '_selected_iids', set())
        for uid in set(old_colors) | set(new_colors):
            if old_colors.get(uid) == new_colors.get(uid):
                continue
            iid = self._uid_to_iid.get(uid)
            if iid is None or not self.exists(iid):
                continue
            sel = iid in selected_iids
            item = self._item_for_iid(iid)
            if item is not None:
                state = self._badge_state_for(item, selected=sel)
            else:
                prev = states.get(iid, BadgeState()) if states is not None else BadgeState()
                state = replace(prev, selected=sel, color=new_colors.get(uid))
            if states is not None:
                states[iid] = state
            self.item(iid, image=cache.row_photo(state))
        if states is not None:
            cache.prune(set(states.values()))

    def set_item_colors(self, colors: Mapping[int, str] | None) -> bool:
        """Show/hide the 5th color swatch slot and update per-row curve colors.

        Returns True when the ``#0`` badge column width changed.
        """
        new_show = colors is not None
        new_colors = dict(colors) if colors is not None else {}
        old_show = getattr(self, '_show_color_slot', False)
        old_colors = getattr(self, '_item_colors', {})

        if new_show != old_show:
            self._show_color_slot = new_show
            self._item_colors = new_colors
            eff_scale = max(1.0, float(ui_dpi_scale(self)))
            metrics = compute_badge_metrics(eff_scale, include_color=new_show)
            new_cache = BadgeImageCache(self, metrics)
            self.heading('#0', text='', image=new_cache.header_photo(), anchor='w')
            self.column('#0', width=metrics.column_width, minwidth=metrics.column_width,
                        anchor='w', stretch=False)
            self._refresh_row_images(new_cache)
            self._badge_metrics = metrics
            self._badge_cache = new_cache
            return True

        if new_colors == old_colors:
            return False

        self._item_colors = new_colors
        self._update_changed_row_colors(old_colors, new_colors)
        return False

    def _sync_selection_badges(self) -> None:
        """Swap row badge strip images for rows whose selection state changed."""
        try:
            current_sel = set(self.selection())
        except (tk.TclError, AttributeError):
            return
        prev_sel = getattr(self, '_selected_iids', set())
        changed = prev_sel ^ current_sel
        self._selected_iids = current_sel
        cache = getattr(self, '_badge_cache', None)
        if cache is None or not changed:
            return
        states = getattr(self, '_iid_to_badge_state', None)
        for iid in changed:
            if not self.exists(iid):
                continue
            sel = iid in current_sel
            item = self._item_for_iid(iid)
            if item is not None:
                state = self._badge_state_for(item, selected=sel)
            else:
                prev = states.get(iid, BadgeState()) if states is not None else BadgeState()
                state = replace(prev, selected=sel)
            if states is not None:
                states[iid] = state
            self.item(iid, image=cache.row_photo(state))

    def _on_selection_change(self, _event=None) -> None:
        self._sync_selection_badges()

    def _legend_text(self) -> str:
        return _HISTORY_LEGEND_WITH_DARK if self._has_dark_support() else _HISTORY_LEGEND

    def _shortcuts_text(self) -> str:
        return _HISTORY_SHORTCUTS_WITH_DARK if self._has_dark_support() else _HISTORY_SHORTCUTS

    def tooltip_text_for(
        self, region: str, col_key: str | None, iid: str | None
    ) -> str:
        """Build context-aware tooltip text for the hovered Treeview region."""
        legend = self._legend_text()
        shortcuts = self._shortcuts_text()
        has_dark = self._has_dark_support()

        if region == 'heading':
            if col_key == 'role' and has_dark:
                col_desc = _ROLE_HEADING_TOOLTIP_WITH_DARK
            else:
                col_desc = _HEADING_TOOLTIPS.get(col_key or '', legend)
            return f'{col_desc}\n{shortcuts}'

        if region in ('tree', 'cell'):
            if col_key == 'role' and has_dark:
                col_hint = _ROLE_CELL_HINT_WITH_DARK
            else:
                col_hint = _CELL_COL_HINTS.get(col_key or '', 'Double-click: toggle/select item')
            item = self._item_for_iid(iid)
            if item is not None:
                title = (
                    'Last acquisition (live)'
                    if item.live
                    else (
                        str(item.spectrum.graph_title())
                        if item.spectrum is not None
                        else f'#{item.uid}'
                    )
                )
                flags: list[str] = []
                if item.live:
                    flags.append('live')
                if iid == getattr(self, '_current_iid', None):
                    flags.append('current')
                flags.append('visible' if item.visible else 'hidden')
                flags.append('locked' if item.locked else 'unlocked')
                flags.append('unsaved' if item.dirty else 'saved')
                role = self._role_for(item)
                if role is not None:
                    flags.append(role)
                lines = [title]
                file_basename = _display_file_name(item.file_name)
                if file_basename is not None:
                    lines.append(f'File: {file_basename}')
                lines.extend([
                    f"Flags: {', '.join(flags)}",
                    col_hint,
                    shortcuts,
                ])
                return '\n'.join(lines)
            return f'{col_hint}\n{legend}\n{shortcuts}'

        return (
            "History list\n"
            f"{legend}\n"
            "Double-click empty area (or press Ctrl+O) to load spectra\n"
            f"{shortcuts}"
        )

    def _tooltip_for_event(self, event) -> str:
        region = self.identify_region(event.x, event.y)
        iid = self.identify_row(event.y) if region in ('tree', 'cell') else None
        col_key = self._resolve_target_key(event.x, self.identify_column(event.x), region, iid)
        return self.tooltip_text_for(region, col_key, iid)

    def _on_select_all(self, _event):
        """Select all"""
        self.selection_set(self.get_children())
        self._sync_selection_badges()

    def _on_focus_out(self, _event):
        """Clear selection on focus out"""
        if self._is_context_menu_open():
            return
        self.selection_remove(self.selection())
        self.focus("")
        self._sync_selection_badges()

    @staticmethod
    def _invoke(cb, *args, **kwargs):
        if cb is not None:
            cb(*args, **kwargs)

    def _is_context_menu_open(self) -> bool:
        menu = getattr(self, '_context_menu', None)
        if menu is None:
            return False
        try:
            return bool(menu.winfo_exists()) and bool(menu.winfo_ismapped())
        except tk.TclError:
            return False

    def _destroy_context_menu(self) -> None:
        menu = getattr(self, '_context_menu', None)
        if menu is not None:
            for op in (menu.unpost, menu.destroy):
                try:
                    op()
                except tk.TclError:
                    pass
            self._context_menu = None

    def _popup_menu(self, menu: tk.Menu, event) -> None:
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            if self.tk.call('tk', 'windowingsystem') != 'x11':
                menu.grab_release()

    def _active_role_flags(self) -> tuple[bool, bool]:
        cb = self._callbacks
        if cb is None:
            return (False, False)
        has_ref = cb.is_reference is not None and any(cb.is_reference(u) for u in self._uid_to_iid)
        has_dark = cb.is_dark is not None and any(cb.is_dark(u) for u in self._uid_to_iid)
        return (has_ref, has_dark)

    def _clear_both_roles(self) -> None:
        cb = self._callbacks
        if cb is None:
            return
        self._invoke(cb.on_reference_change, None, mode='unset')
        if cb.on_dark_change is not None:
            self._invoke(cb.on_dark_change, None, mode='unset')

    def _add_menu_entries(self, menu: tk.Menu, entries, uids: list[int] | None) -> None:
        for label, state, action, kw in entries:
            menu.add_command(
                label=label, state=state, command=lambda a=action, k=kw: self._invoke(a, uids, **k)
            )

    def _build_single_row_menu(
        self, menu: tk.Menu, iid: str, uid: int, item: CapturedSpectrum | None
    ) -> None:
        cb, uids = self._callbacks, [uid]
        cur = 'disabled' if iid == getattr(self, '_current_iid', None) else 'normal'
        live = 'disabled' if (item is not None and item.live) else 'normal'
        vis_lbl = 'Hide in overlays' if (item is None or item.visible) else 'Show in overlays'
        lock_lbl = 'Unlock' if (item is not None and item.locked) else 'Lock'
        ref_lbl = 'Clear Reference' if (cb.is_reference and cb.is_reference(uid)) else (
            'Set as Reference (R)')
        menu.add_command(label='Select as active', state=cur,
                         command=lambda: self._invoke(cb.on_select, uids))
        menu.add_separator()
        entries = [
            (vis_lbl, cur, cb.on_visibility_change, {'mode': 'toggle'}),
            (lock_lbl, live, cb.on_locked_change, {'mode': 'toggle'}),
            (ref_lbl, 'normal', cb.on_reference_change, {'mode': 'toggle'}),
        ]
        if self._has_dark_support():
            dark_lbl = 'Clear Dark' if (cb.is_dark and cb.is_dark(uid)) else 'Set as Dark (D)'
            entries.append((dark_lbl, 'normal', cb.on_dark_change, {'mode': 'toggle'}))
        self._add_menu_entries(menu, entries, uids)
        menu.add_separator()
        self._add_menu_entries(menu, (
            ('Save…', 'normal', cb.on_save, {}),
            ('Rename…', 'normal', cb.on_rename, {}),
            ('Remove', live, cb.on_delete, {}),
        ), uids)

    def _build_multi_row_menu(self, menu: tk.Menu, uids: list[int]) -> None:
        cb, n = self._callbacks, len(uids)
        self._add_menu_entries(menu, (
            (f'Show selected ({n})', 'normal', cb.on_visibility_change, {'mode': 'set'}),
            (f'Hide selected ({n})', 'normal', cb.on_visibility_change, {'mode': 'unset'}),
            (f'Lock selected ({n})', 'normal', cb.on_locked_change, {'mode': 'set'}),
            (f'Unlock selected ({n})', 'normal', cb.on_locked_change, {'mode': 'unset'}),
        ), uids)
        menu.add_separator()
        self._add_menu_entries(menu, (
            (f'Save selected ({n})', 'normal', cb.on_save, {}),
            (f'Remove selected ({n})', 'normal', cb.on_delete, {}),
        ), uids)

    def _build_role_clear_menu(self, menu: tk.Menu) -> None:
        cb = self._callbacks
        self._add_menu_entries(menu, (
            ('Clear Reference', 'normal', cb.on_reference_change, {'mode': 'unset'}),
            ('Clear Dark', 'normal', cb.on_dark_change, {'mode': 'unset'}),
        ), None)
        menu.add_command(label='Clear Both', command=self._clear_both_roles)

    def _build_bulk_menu(self, menu: tk.Menu) -> None:
        cb = self._callbacks
        uids = list(self._uid_to_iid.keys())
        has_ref, has_dark = self._active_role_flags()
        self._add_menu_entries(menu, (
            ('Show all in overlays', 'normal', cb.on_visibility_change, {'mode': 'set'}),
            ('Hide all in overlays', 'normal', cb.on_visibility_change, {'mode': 'unset'}),
            ('Lock all', 'normal', cb.on_locked_change, {'mode': 'set'}),
            ('Unlock all', 'normal', cb.on_locked_change, {'mode': 'unset'}),
            ('Save all unsaved', 'normal', cb.on_save, {'only_dirty': True}),
        ), uids)
        role_entries = []
        if has_ref:
            role_entries.append(
                ('Clear Reference', 'normal', cb.on_reference_change, {'mode': 'unset'})
            )
        if self._has_dark_support() and has_dark:
            role_entries.append(('Clear Dark', 'normal', cb.on_dark_change, {'mode': 'unset'}))
        self._add_menu_entries(menu, role_entries, None)
        menu.add_separator()
        menu.add_command(label='Load spectra…', command=lambda: self._invoke(cb.on_add_files))

    def build_context_menu(
        self, region: str, col_key: str | None, iid: str | None
    ) -> tk.Menu | None:
        """Build a context menu for the target region, or ``None`` for direct actions."""
        if self._callbacks is None:
            return None

        if region in ('tree', 'cell') and iid in self._iid_to_uid:
            current_sel = tuple(self.selection())
            if iid not in current_sel:
                self.selection_set((iid,))
                self._sync_selection_badges()
                selected_iids = (iid,)
            else:
                selected_iids = current_sel
            uids = [self._iid_to_uid[sel] for sel in selected_iids if sel in self._iid_to_uid]
            menu = tk.Menu(self, tearoff=False)
            if len(uids) == 1:
                self._build_single_row_menu(
                    menu, selected_iids[0], uids[0], self._item_for_iid(selected_iids[0])
                )
            else:
                self._build_multi_row_menu(menu, uids)
            return menu

        if region == 'heading' and col_key == 'role':
            has_ref, has_dark = self._active_role_flags()
            if has_ref and has_dark and self._callbacks.on_dark_change is not None:
                menu = tk.Menu(self, tearoff=False)
                self._build_role_clear_menu(menu)
                return menu
            return None

        if region == 'nothing' or (region == 'heading' and col_key == 'name'):
            menu = tk.Menu(self, tearoff=False)
            self._build_bulk_menu(menu)
            return menu

        return None

    def _open_context_menu(self, event, region: str, col_key: str | None, iid: str | None) -> bool:
        menu = self.build_context_menu(region, col_key, iid)
        if menu is None:
            return False
        self._destroy_context_menu()
        self._context_menu = menu
        self._popup_menu(menu, event)
        return True

    def _handle_heading_click(self, event, col_key: str | None) -> bool:
        if event.num not in (1, 2, 3):
            return False
        cb, uids = self._callbacks, list(self._uid_to_iid.keys())
        num_to_mode = {1: 'set', 2: 'toggle', 3: 'unset'}
        match col_key:
            case 'visible':
                self._invoke(cb.on_visibility_change, uids, mode=num_to_mode[event.num])
            case 'locked':
                self._invoke(cb.on_locked_change, uids, mode=num_to_mode[event.num])
            case 'unsaved':
                self._invoke(cb.on_save, uids, only_dirty=True)
            case 'role':
                if event.num == 3:
                    if self._open_context_menu(event, 'heading', col_key, None):
                        return True
                    self._clear_both_roles()
            case 'name':
                return event.num == 3 and self._open_context_menu(event, 'heading', col_key, None)
            case _:
                LOGGER.debug('action %s has no click-%d handler', col_key, event.num)
        return False

    def _on_click(self, event):
        """Handler for clicking headings, badge strip slots, and context menus."""
        if self._callbacks is None:
            return None
        region, cb = self.identify_region(event.x, event.y), self._callbacks
        if region == 'heading':
            col_key = self._resolve_target_key(event.x, self.identify_column(event.x), region, None)
            return 'break' if self._handle_heading_click(event, col_key) else None
        if region in ('tree', 'cell'):
            iid = self.identify_row(event.y)
            col_key = self._resolve_target_key(event.x, self.identify_column(event.x), region, iid)
            if event.num == 3 and self._open_context_menu(event, region, col_key, iid):
                return 'break'
            if region == 'tree' and event.num == 2 and cb.on_dark_change is not None:
                if col_key == 'role' and iid in self._iid_to_uid:
                    self._invoke(cb.on_dark_change, [self._iid_to_uid[iid]], mode='toggle')
        elif region == 'nothing' and event.num == 3:
            if self._open_context_menu(event, region, None, None):
                return 'break'
        return None

    def _dispatch_row_double_click(self, event, region: str) -> None:
        cb = self._callbacks
        iid = self.identify_row(event.y)
        if cb is None or iid not in self._iid_to_uid:
            return
        col_key = self._resolve_target_key(event.x, self.identify_column(event.x), region, iid)
        uid = self._iid_to_uid[iid]
        match col_key:
            case 'visible':
                self._invoke(cb.on_visibility_change, [uid], mode='toggle')
            case 'locked':
                self._invoke(cb.on_locked_change, [uid], mode='toggle')
            case 'unsaved':
                self._invoke(cb.on_save, [uid])
            case 'role':
                shift_held = bool(getattr(event, 'state', 0) & _SHIFT_MASK)
                if shift_held and cb.on_dark_change is not None:
                    self._invoke(cb.on_dark_change, [uid], mode='toggle')
                else:
                    self._invoke(cb.on_reference_change, [uid], mode='toggle')
            case 'name' | 'color':
                self._invoke(cb.on_select, [uid])
            case _:
                LOGGER.debug('action %s has no dblclick handler', col_key)

    def _on_double_click(self, event):
        """Handler for double-clicking points on the history."""
        if self._callbacks is None:
            return

        region = self.identify_region(event.x, event.y)
        if region == 'nothing':
            self._invoke(self._callbacks.on_add_files)
        elif region == 'heading':
            self._on_click(event)
        elif region in ('tree', 'cell'):
            self._dispatch_row_double_click(event, region)

    @with_selection
    def _on_vis_toggle(self, _event):
        """Handler for toggling visibility on from the treeview (history)"""
        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        self._invoke(self._callbacks.on_visibility_change, uids, mode='toggle')

    @with_selection
    def _on_lock_toggle(self, _event):
        """Handler for toggling lock on from the treeview (history)"""
        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        self._invoke(self._callbacks.on_locked_change, uids, mode='toggle')

    @with_selection
    def _on_ref_toggle(self, _event):
        """Handler for toggling reference on from the treeview (history)"""
        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        self._invoke(self._callbacks.on_reference_change, uids, mode='toggle')

    @with_selection
    def _on_dark_toggle(self, _event):
        """Handler for toggling dark spectrum role from the treeview (history)"""
        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        self._invoke(self._callbacks.on_dark_change, uids, mode='toggle')

    @with_selection
    def _on_save(self, _event):
        """Handler for saving items from the treeview (history)"""
        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        self._invoke(self._callbacks.on_save, uids)

    @with_selection
    def _on_rename(self, _event):
        """Handler for renaming items from the treeview (history)"""
        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        self._invoke(self._callbacks.on_rename, uids)

    @with_selection
    def _on_select(self, _event):
        """Handler for selecting entries from the treeview (history)"""
        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        self._invoke(self._callbacks.on_select, uids)

    @with_selection
    def _on_delete(self, _event):
        """Handler for deleting entries from the treeview (+history)"""
        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        self._invoke(self._callbacks.on_delete, uids)

    def _values_for(self, item):
        """Give treeview values for given item"""
        return [config.reader(item) for config in self.HISTORY_COLUMNS.values()]

    def _tags_for(self, item, is_current=False):
        """Give treeview tags for given item"""
        tags = []
        if item.live:
            tags.append(self.LIVE_TAG)
        if is_current:
            tags.append(self.CURRENT_TAG)
        if not item.visible:
            tags.append(self.NOT_VISIBLE_TAG)
        return tags

    def __len__(self):
        return len(self.get_children())

    def __iter__(self):
        return iter([self._iid_to_uid[c] for c in self.get_children()])

    def add_item(
        self,
        item: CapturedSpectrum,
        select=False,
        position: int | Literal['end'] = 'end',
    ):
        """Add item into the treeview at given position, optionally selecting it"""
        if item.uid in self._uid_to_iid:
            LOGGER.debug('item %s already on the list, bail', item.uid)
            return

        state = self._badge_state_for(item)
        cache = getattr(self, '_badge_cache', None)
        img_kwargs = {'image': cache.row_photo(state)} if cache is not None else {}
        iid = self.insert(
            '',
            position,
            values=self._values_for(item),
            tags=self._tags_for(item),
            **img_kwargs,
        )
        LOGGER.debug("item: %s -> %s", item.uid, iid)
        self._uid_to_iid[item.uid] = iid
        self._iid_to_uid[iid] = item.uid
        states = getattr(self, '_iid_to_badge_state', None)
        if states is not None:
            states[iid] = state

        if select:
            self.select_item(item)

    def delete_item(self, item: CapturedSpectrum):
        """Delete item from the treeview, including deselecting the index (if active).

        Returns True if item was active.
        """
        iid = self._uid_to_iid.get(item.uid, None)
        if iid is None:
            LOGGER.debug('item %d not on list', item.uid)
            return False
        self.delete(iid)
        self._uid_to_iid.pop(item.uid, None)
        self._iid_to_uid.pop(iid, None)
        states = getattr(self, '_iid_to_badge_state', None)
        if states is not None:
            states.pop(iid, None)
        selected_iids = getattr(self, '_selected_iids', None)
        if selected_iids is not None:
            selected_iids.discard(iid)
        if self._current_iid == iid:
            self._cancel_pending_see()
            self._current_iid = None
            return True
        return False

    def _cancel_pending_see(self) -> None:
        after_id = getattr(self, '_see_after_id', None)
        if after_id is not None:
            self._see_after_id = None
            try:
                self.after_cancel(after_id)
            except tk.TclError:
                pass

    def _unclip_row(self, iid: str) -> None:
        self._see_after_id = None
        try:
            if (
                not self.winfo_exists()
                or not self.winfo_ismapped()
                or iid != self._current_iid
                or not self.exists(iid)
            ):
                return
            height = self.winfo_height()
            if height <= 1:
                return
            box = self.bbox(iid)
            if box and box[1] + box[3] > height:
                prev_iid = self.prev(iid)
                if prev_iid and self.bbox(prev_iid):
                    self.yview_scroll(1, 'units')
        except tk.TclError:
            pass

    def _ensure_iid_visible(self, iid: str) -> None:
        self._cancel_pending_see()
        self.see(iid)
        try:
            self._see_after_id = self.after_idle(self._unclip_row, iid)
        except tk.TclError:
            self._see_after_id = None

    def see_current(self) -> None:
        """Scroll the treeview so the currently active row is fully visible."""
        if self._current_iid is not None and self.exists(self._current_iid):
            self._ensure_iid_visible(self._current_iid)

    def update_item(self, item: CapturedSpectrum):
        """Update item in the treeview"""
        iid = self._uid_to_iid.get(item.uid, None)
        if iid is None:
            LOGGER.debug('item %d not on list', item.uid)
            return
        sel = iid in getattr(self, '_selected_iids', ())
        state = self._badge_state_for(item, selected=sel)
        cache = getattr(self, '_badge_cache', None)
        img_kwargs = {'image': cache.row_photo(state)} if cache is not None else {}
        states = getattr(self, '_iid_to_badge_state', None)
        if states is not None:
            states[iid] = state
        self.item(
            iid,
            values=self._values_for(item),
            tags=self._tags_for(item, is_current=self._current_iid == iid),
            **img_kwargs,
        )

    def select_item(self, item: CapturedSpectrum | None):
        """Select given item as current, or None"""
        prev_iid = self._current_iid
        # First deselect
        if self._current_iid is not None:
            # First try targeted
            ci = self._current_iid
            if self.exists(ci):
                tags = list(self.item(ci, 'tags'))
                if self.CURRENT_TAG in tags:
                    tags.remove(self.CURRENT_TAG)
                    self.item(ci, tags=tags)
                    self._current_iid = None
            # Then global (if needed)
            if self._current_iid is not None:
                for child in self.get_children():
                    tags = list(self.item(child, 'tags'))
                    if self.CURRENT_TAG in tags:
                        tags.remove(self.CURRENT_TAG)
                    self.item(child, tags=tags)
                self._current_iid = None
        # Now select (if any)
        if item is not None:
            iid = self._uid_to_iid.get(item.uid, None)
            if iid is not None and self.exists(iid):
                tags = list(self.item(iid, 'tags'))
                if self.CURRENT_TAG not in tags:
                    tags.append(self.CURRENT_TAG)
                self.item(iid, tags=tags)
                self._current_iid = iid
                if iid != prev_iid:
                    self._ensure_iid_visible(iid)
        if self._current_iid is None:
            self._cancel_pending_see()
