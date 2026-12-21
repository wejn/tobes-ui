"""History panel (Treeview)."""

# pylint: disable=too-many-ancestors

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial, wraps
from typing import Literal

import tkinter as tk
from tkinter import font as tkfont, ttk

from tobes_ui.captured_spectrum import CapturedSpectrum
from tobes_ui.common_gui import ui_dpi_scale
from tobes_ui.logger import LOGGER
from tobes_ui.tooltip import DynamicToolTip
from tobes_ui.types import split_typed_name
from tobes_ui.ui_elements import ActionSpec, ShortcutRegistry, format_shortcuts

_HISTORY_LEGEND = "Columns: V=Visible  L=Locked  D=Dirty  R=Reference"
_SHORTCUTS_PER_ROW = 3

_HISTORY_SHORTCUT_DEFS = (
    ('history_select', 'Select', '_on_select', ('<Return>',), True),
    ('history_vis_toggle', 'Vis', '_on_vis_toggle', ('<v>', '<V>'), True),
    ('history_lock_toggle', 'Lock', '_on_lock_toggle', ('<l>', '<L>'), True),
    ('history_ref_toggle', 'Ref', '_on_ref_toggle', ('<r>', '<R>'), True),
    ('history_save', 'Save', '_on_save', ('<d>', '<D>'), True),
    ('history_rename', 'Rename', '_on_rename', ('<n>', '<N>'), True),
    ('history_delete', 'Remove', '_on_delete', ('<Delete>', '<KeyPress-Delete>'), True),
    ('history_select_all', 'Select all', '_on_select_all', ('<Control-a>',), True),
    ('history_clear_selection', 'Clear selection', '_on_focus_out', ('<Control-A>',), False),
)


def _build_history_shortcuts_text() -> str:
    entries = [
        f'{"/".join(format_shortcuts(shortcuts))}={label}'
        for _name, label, _method, shortcuts, show in _HISTORY_SHORTCUT_DEFS
        if show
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

_HEADING_TOOLTIPS = {
    'visible': (
        "V (Visible): · shown in overlays, ✗ hidden\n"
        "Heading click: Left=show all, Middle=toggle all, Right=hide all"
    ),
    'locked': (
        "L (Locked): ✓ kept on eviction, · evictable\n"
        "Heading click: Left=lock all, Middle=toggle all, Right=unlock all"
    ),
    'dirty': (
        "D (Dirty): ! unsaved changes, · saved\n"
        "Heading click: save all dirty spectra"
    ),
    'reference': (
        "R (Reference): R active reference, · regular\n"
        "Heading click: Right-click=clear reference"
    ),
    'name': "Name: spectrum title (bold=current, green=live, gray=hidden)",
}

_CELL_COL_HINTS = {
    'visible': "Double-click V: toggle overlay visibility",
    'locked': "Double-click L: toggle lock (protects from history eviction)",
    'dirty': "Double-click D: save spectrum as JSON",
    'reference': "Double-click R: set/clear reference spectrum",
    'name': "Double-click Name: select as active spectrum",
}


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
    on_save: Callable[[list[int]], None] | None = None
    on_rename: Callable[[list[int]], None] | None = None
    on_delete: Callable[[list[int]], None] | None = None
    on_add_files: Callable[[], None] | None = None
    get_item: Callable[[int], CapturedSpectrum | None] | None = None
    is_reference: Callable[[int], bool] | None = None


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


class HistoryTreeview(ttk.Treeview):  # pylint: disable=too-many-ancestors
    """Implements Treeview for SpectrumHistory"""

    HISTORY_COLUMNS = {
        'visible': HistoryColumn(text='V', anchor='center', width=24, stretch=False,
                                 reader=lambda e: '·' if e.visible else '✗',
                                 sample_values=('·', '✗')),
        'locked': HistoryColumn(text='L', anchor='center', width=24, stretch=False,
                                reader=lambda e: '✓' if e.locked else '·',
                                sample_values=('✓', '·')),
        'dirty': HistoryColumn(text='D', anchor='center', width=24, stretch=False,
                               reader=lambda e: '!' if e.dirty else '·',
                               sample_values=('!', '·')),
        'reference': HistoryColumn(text='R', anchor='center', width=24, stretch=False,
                                   reader=lambda _e: '·',
                                   sample_values=('R', '·')),
        'name': HistoryColumn(
            text='Name', anchor='w', width=120, stretch=True,
            reader=lambda e: 'Last acquisition' if e.live else str(e.spectrum.graph_title())),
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

        super().__init__(
                parent,
                columns=list(self.HISTORY_COLUMNS.keys()),
                show="headings",
                **kwargs
        )

        self._configure_columns_and_tags()
        self._register_shortcuts(shortcut_registry)

        self.bind('<Double-1>', self._on_double_click)
        self.bind('<FocusOut>', self._on_focus_out)
        self.bind('<Button-1>', self._on_click)
        self.bind('<Button-2>', self._on_click)
        self.bind('<Button-3>', self._on_click)

        self._tooltip = DynamicToolTip(self, self._tooltip_for_event)

    def _configure_columns_and_tags(self) -> None:
        """Configure tightly sized flag columns, name stretching, and row tags."""
        style = ttk.Style(self)
        default_font_name = style.lookup('Treeview', 'font') or 'TkDefaultFont'
        default_font = _resolve_font(default_font_name, tkfont.nametofont('TkDefaultFont'))
        bold_font = default_font.copy()
        bold_font.configure(weight='bold')
        heading_font = _resolve_font(
            style.lookup('Treeview.Heading', 'font') or 'TkHeadingFont',
            default_font,
        )
        measure_fonts = (default_font, bold_font, heading_font)
        self._name_measure_fonts = (bold_font, heading_font)
        scale = ui_dpi_scale(self)

        for col, config in self.HISTORY_COLUMNS.items():
            width, minwidth = _compute_column_width(config, measure_fonts, scale=scale)
            self.heading(col, text=config.text)
            self.column(
                col,
                width=width,
                minwidth=minwidth,
                anchor=config.anchor,
                stretch=config.stretch,
            )

        self.tag_configure(self.CURRENT_TAG, font=bold_font, background='lightgray')
        self.tag_configure(self.NOT_VISIBLE_TAG, foreground='lightgray')
        self.tag_configure(self.LIVE_TAG, foreground='green')

    def refresh_columns(self) -> None:
        """Recompute column widths, minwidths, and row tag fonts (e.g. after DPI change)."""
        self._configure_columns_and_tags()

    def _register_shortcuts(self, shortcut_registry: ShortcutRegistry | None) -> None:
        """Register declarative keyboard shortcuts via ``shortcut_registry``."""
        registry = ShortcutRegistry() if shortcut_registry is None else shortcut_registry
        for name, label, method_name, shortcuts, _show in self.SHORTCUT_DEFS:
            handler = partial(getattr(self, method_name), None)
            spec = ActionSpec(
                name=name,
                icon='',
                tooltip=label,
                callback=handler,
                shortcuts=shortcuts,
            )
            registry.register(self, spec, handler=handler)

    def natural_width(self) -> int:
        """Return total width needed to show all columns and full entry names."""
        scale = ui_dpi_scale(self)
        fixed_w = sum(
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

    def _item_for_iid(self, iid: str | None) -> CapturedSpectrum | None:
        if not iid or self._callbacks is None or self._callbacks.get_item is None:
            return None
        uid = getattr(self, '_iid_to_uid', {}).get(iid)
        if uid is None:
            return None
        return self._callbacks.get_item(uid)

    def _is_reference(self, item: CapturedSpectrum) -> bool:
        cb = self._callbacks.is_reference if self._callbacks is not None else None
        return bool(cb(item.uid)) if cb is not None else False

    def tooltip_text_for(
        self, region: str, col_key: str | None, iid: str | None
    ) -> str:
        """Build context-aware tooltip text for the hovered Treeview region."""
        if region == 'heading':
            col_desc = _HEADING_TOOLTIPS.get(col_key or '', _HISTORY_LEGEND)
            return f'{col_desc}\n{_HISTORY_SHORTCUTS}'

        if region == 'cell':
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
                if self._is_reference(item):
                    flags.append('reference')
                lines = [title]
                file_basename = _display_file_name(item.file_name)
                if file_basename is not None:
                    lines.append(f'File: {file_basename}')
                lines.extend([
                    f"Flags: {', '.join(flags)}",
                    col_hint,
                    _HISTORY_SHORTCUTS,
                ])
                return '\n'.join(lines)
            return f'{col_hint}\n{_HISTORY_LEGEND}\n{_HISTORY_SHORTCUTS}'

        return (
            "History list\n"
            f"{_HISTORY_LEGEND}\n"
            "Double-click empty area (or press Ctrl+O) to load spectra\n"
            f"{_HISTORY_SHORTCUTS}"
        )

    def _tooltip_for_event(self, event) -> str:
        region = self.identify_region(event.x, event.y)
        col_key = self._column_key_from_id(self.identify_column(event.x))
        iid = self.identify_row(event.y) if region == 'cell' else None
        return self.tooltip_text_for(region, col_key, iid)

    def _on_select_all(self, _event):
        """Select all"""
        self.selection_set(self.get_children())

    def _on_focus_out(self, _event):
        """Clear selection on focus out"""
        self.selection_remove(self.selection())
        self.focus("")

    @staticmethod
    def _invoke(cb, *args, **kwargs):
        if cb is not None:
            cb(*args, **kwargs)

    def _on_click(self, event):
        """Handler for clicking points on the history."""
        if self._callbacks is None:
            return
        region = self.identify_region(event.x, event.y)
        if region != 'heading':
            return
        if event.num not in [1, 2, 3]:
            return

        col_id = self.identify_column(event.x)
        col_key = list(self.HISTORY_COLUMNS.keys())[int(col_id[1:]) - 1]
        uids = list(self._uid_to_iid.keys())  # all
        num_to_mode = {1: 'set', 2: 'toggle', 3: 'unset'}
        cb = self._callbacks
        match col_key:
            case 'visible':
                self._invoke(cb.on_visibility_change, uids, mode=num_to_mode[event.num])
            case 'locked':
                self._invoke(cb.on_locked_change, uids, mode=num_to_mode[event.num])
            case 'dirty':
                self._invoke(cb.on_save, uids)
            case 'reference':
                if event.num == 3:
                    self._invoke(cb.on_reference_change, None, mode='unset')
            case _:
                LOGGER.debug('action %s has no click-%d handler', col_key, event.num)

    def _on_double_click(self, event):
        """Handler for dblclicking points on the history."""
        if self._callbacks is None:
            return

        cb = self._callbacks
        region = self.identify_region(event.x, event.y)
        if region == 'nothing':
            self._invoke(cb.on_add_files)
        elif region == 'heading':
            self._on_click(event)
        elif region == 'cell':
            iid = self.identify_row(event.y)
            col_id = self.identify_column(event.x)
            col_key = list(self.HISTORY_COLUMNS.keys())[int(col_id[1:]) - 1]
            uid = self._iid_to_uid[iid]
            match col_key:
                case 'visible':
                    self._invoke(cb.on_visibility_change, [uid], mode='toggle')
                case 'locked':
                    self._invoke(cb.on_locked_change, [uid], mode='toggle')
                case 'dirty':
                    self._invoke(cb.on_save, [uid])
                case 'reference':
                    self._invoke(cb.on_reference_change, [uid], mode='toggle')
                case 'name':
                    self._invoke(cb.on_select, [uid])
                case _:
                    LOGGER.debug('action %s has no dblclick handler', col_key)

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
        return [
            ('R' if self._is_reference(item) else '·')
            if col == 'reference'
            else config.reader(item)
            for col, config in self.HISTORY_COLUMNS.items()
        ]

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

    def add_item(self, item : CapturedSpectrum, select=False,
                 position : int | Literal['end'] = 'end'):
        """Add item into the treeview at given position, optionally selecting it"""
        if item.uid in self._uid_to_iid:
            LOGGER.debug('item %s already on the list, bail', item.uid)
            return

        iid = self.insert('', position,
                          values=self._values_for(item),
                          tags=self._tags_for(item))
        LOGGER.debug("item: %s -> %s", item.uid, iid)
        self._uid_to_iid[item.uid] = iid
        self._iid_to_uid[iid] = item.uid

        if select:
            self.select_item(item)

    def delete_item(self, item : CapturedSpectrum):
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
        if self._current_iid == iid:
            self._current_iid = None
            return True
        return False

    def update_item(self, item : CapturedSpectrum):
        """Update item in the treeview"""
        iid = self._uid_to_iid.get(item.uid, None)
        if iid is None:
            LOGGER.debug('item %d not on list', item.uid)
            return
        self.item(iid,
                  values=self._values_for(item),
                  tags=self._tags_for(item, is_current=self._current_iid == iid))

    def select_item(self, item : CapturedSpectrum | None):
        """Select given item as current, or None"""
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
        # Now select (if any)
        if item is not None:
            iid = self._uid_to_iid.get(item.uid, None)
            if iid is not None and self.exists(iid):
                tags = list(self.item(iid, 'tags'))
                if self.CURRENT_TAG not in tags:
                    tags.append(self.CURRENT_TAG)
                self.item(iid, tags=tags)
                self._current_iid = iid
