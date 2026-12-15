"""History panel (Treeview)."""

# pylint: disable=too-many-ancestors

from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from typing import Literal

from tkinter import font as tkfont, ttk

from tobes_ui.captured_spectrum import CapturedSpectrum
from tobes_ui.logger import LOGGER


@dataclass(frozen=True)
class HistoryColumn:
    """Holds config for columns of HistoryTreeview"""
    text: str
    anchor: str
    width: int
    stretch: bool
    reader: Callable[[CapturedSpectrum], str]


def with_plot_window_and_selection(func):
    """Wrapper that ensures plot window and selection are set"""
    @wraps(func)
    def wrapper(self, *args, **kwargs):
        if self._plot_window is None:  # pylint: disable=protected-access
            return

        if not self.selection():
            return

        func(self, *args, **kwargs)

    return wrapper


class HistoryTreeview(ttk.Treeview):
    """Implements Treeview for SpectrumHistory"""

    HISTORY_COLUMNS = {
        'visible': HistoryColumn(text='V', anchor='center', width=24, stretch=False,
                                 reader=lambda e: '·' if e.visible else '✗'),
        'locked': HistoryColumn(text='L', anchor='center', width=24, stretch=False,
                                reader=lambda e: '✓' if e.locked else '·'),
        'dirty': HistoryColumn(text='D', anchor='center', width=24, stretch=False,
                               reader=lambda e: '!' if e.dirty else '·'),
        'reference': HistoryColumn(text='R', anchor='center', width=24, stretch=False,
                                   reader=lambda e: 'R' if e.reference else '·'),
        'name': HistoryColumn(
            text='Name', anchor='w', width=120, stretch=True,
            reader=lambda e: 'Last acquisition' if e.live else str(e.spectrum.graph_title())),
    }

    CURRENT_TAG = 'current'
    NOT_VISIBLE_TAG = 'notvisible'
    LIVE_TAG = 'live'

    def __init__(self, parent, plot_window=None, **kwargs):
        self._plot_window = plot_window
        self._current_iid = None  # currently active iid in the treeview
        self._uid_to_iid = {}  # unique id to insertion index
        self._iid_to_uid = {}  # insertion index to unique id

        super().__init__(
                parent,
                columns=list(self.HISTORY_COLUMNS.keys()),
                show="headings",
                **kwargs
        )

        for col, config in self.HISTORY_COLUMNS.items():
            self.heading(col, text=config.text)
            self.column(col, width=config.width, anchor=config.anchor, stretch=config.stretch)

        # setup bold font for current entry
        style = ttk.Style()
        default_font = tkfont.nametofont(style.lookup('Treeview', 'font'))
        bold_font = default_font.copy()
        bold_font.configure(weight='bold')
        self.tag_configure(self.CURRENT_TAG, font=bold_font, background='lightgray')
        self.tag_configure(self.NOT_VISIBLE_TAG, foreground='lightgray')
        self.tag_configure(self.LIVE_TAG, foreground='green')

        self.bind('<Delete>', self._on_delete)
        self.bind('<KeyPress-Delete>', self._on_delete)
        self.bind('<Double-1>', self._on_double_click)
        self.bind('<Return>', self._on_select)
        self.bind('<v>', self._on_vis_toggle)
        self.bind('<V>', self._on_vis_toggle)
        self.bind('<l>', self._on_lock_toggle)
        self.bind('<L>', self._on_lock_toggle)
        self.bind('<r>', self._on_ref_toggle)
        self.bind('<R>', self._on_ref_toggle)
        self.bind('<d>', self._on_save)
        self.bind('<D>', self._on_save)
        self.bind('<n>', self._on_rename)
        self.bind('<N>', self._on_rename)
        self.bind('<FocusOut>', self._on_focus_out)
        self.bind('<Button-1>', self._on_click)
        self.bind('<Button-2>', self._on_click)
        self.bind('<Button-3>', self._on_click)
        self.bind('<Control-a>', self._on_select_all)
        self.bind('<Control-A>', self._on_focus_out)

    def _on_select_all(self, _event):
        """Select all"""
        self.selection_set(self.get_children())

    def _on_focus_out(self, _event):
        """Clear selection on focus out"""
        self.selection_remove(self.selection())
        self.focus("")

    def _on_click(self, event):
        """Handler for clicking points on the history."""
        if self._plot_window is None:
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
        match col_key:
            case 'visible':
                self._plot_window.action_visibility_change(uids, mode=num_to_mode[event.num])
            case 'locked':
                self._plot_window.action_locked_change(uids, mode=num_to_mode[event.num])
            case 'dirty':
                self._plot_window.action_save(uids)
            case 'reference':
                if event.num == 3:
                    self._plot_window.action_reference_change(None, mode='unset')
            case _:
                LOGGER.debug('action %s has no click-%d handler', col_key, event.num)

    def _on_double_click(self, event):
        """Handler for dblclicking points on the history."""
        if self._plot_window is None:
            return

        region = self.identify_region(event.x, event.y)
        if region == 'nothing':
            self._plot_window.action_add_more_saved_files()
        elif region == 'heading':
            self._on_click(event)
        elif region == 'cell':
            iid = self.identify_row(event.y)
            col_id = self.identify_column(event.x)
            col_key = list(self.HISTORY_COLUMNS.keys())[int(col_id[1:]) - 1]
            uid = self._iid_to_uid[iid]
            #LOGGER.debug('on entry: (%s,%s,%s) / %s', iid, uid, idx, col_key)
            match col_key:
                case 'visible':
                    self._plot_window.action_visibility_change([uid], mode='toggle')
                case 'locked':
                    self._plot_window.action_locked_change([uid], mode='toggle')
                case 'dirty':
                    self._plot_window.action_save([uid])
                case 'reference':
                    self._plot_window.action_reference_change([uid], mode='toggle')
                case 'name':
                    self._plot_window.action_select([uid])
                case _:
                    LOGGER.debug('action %s has no dblclick handler', col_key)

    @with_plot_window_and_selection
    def _on_vis_toggle(self, _event):
        """Handler for toggling visibility on from the treeview (history)"""
        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        self._plot_window.action_visibility_change(uids, mode='toggle')

    @with_plot_window_and_selection
    def _on_lock_toggle(self, _event):
        """Handler for toggling lock on from the treeview (history)"""
        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        self._plot_window.action_locked_change(uids, mode='toggle')

    @with_plot_window_and_selection
    def _on_ref_toggle(self, _event):
        """Handler for toggling reference on from the treeview (history)"""
        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        self._plot_window.action_reference_change(uids, mode='toggle')

    @with_plot_window_and_selection
    def _on_save(self, _event):
        """Handler for saving items from the treeview (history)"""
        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        self._plot_window.action_save(uids)

    @with_plot_window_and_selection
    def _on_rename(self, _event):
        """Handler for renaming items from the treeview (history)"""
        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        self._plot_window.action_rename(uids)

    @with_plot_window_and_selection
    def _on_select(self, _event):
        """Handler for selecting entries from the treeview (history)"""
        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        self._plot_window.action_select(uids)

    @with_plot_window_and_selection
    def _on_delete(self, _event):
        """Handler for deleting entries from the treeview (+history)"""
        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        self._plot_window.action_delete(uids)

    def _values_for(self, item):
        """Give treeview values for given item"""
        values = []
        for _col, config in self.HISTORY_COLUMNS.items():
            values.append(config.reader(item))
        return values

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

    # pylint: disable-next=fixme
    # XXX: Breadcrumbs: tooltip probably needs <Motion> and <Leave> bindings
