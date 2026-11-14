"""History panel (Treeview)."""

# pylint: disable=too-many-ancestors

from collections.abc import Callable, Container
from dataclasses import dataclass

import tkinter as tk
from tkinter import ttk

from tobes_ui.captured_spectrum import CapturedSpectrum
from tobes_ui.logger import LOGGER


@dataclass
class HistoryColumn:
    """Holds config for columns of HistoryTreeview"""
    text: str
    anchor: str
    width: int
    stretch: bool
    reader: Callable[[CapturedSpectrum], str]


class HistoryTreeview(ttk.Treeview):
    """Implements Treeview for SpectrumHistory"""

    HISTORY_COLUMNS = {
        'visible': HistoryColumn(text='V', anchor='center', width=24, stretch=False,
                                 reader=lambda e: '·' if e.visible else '✗'),
        'locked': HistoryColumn(text='L', anchor='center', width=24, stretch=False,
                                reader=lambda e: '✓' if e.locked else '·'),
        'dirty': HistoryColumn(text='D', anchor='center', width=24, stretch=False,
                               reader=lambda e: '!' if e.dirty else '·'),
        'name': HistoryColumn(text='Name', anchor='w', width=120, stretch=True,
                              reader=lambda e: str(e.spectrum.graph_title())),
    }

    CURRENT_TAG = 'current'
    NOT_VISIBLE_TAG = 'notvisible'

    def __init__(self, parent, plot_window=None, container=None, **kwargs):
        self._plot_window = plot_window
        self._container = container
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
        default_font = tk.font.nametofont(style.lookup('Treeview', 'font'))
        bold_font = default_font.copy()
        bold_font.configure(weight='bold')
        self.tag_configure(self.CURRENT_TAG, font=bold_font, background='lightgray')
        self.tag_configure(self.NOT_VISIBLE_TAG, foreground='lightgray')

        self.bind('<Delete>', self._on_delete)
        self.bind('<KeyPress-Delete>', self._on_delete)
        self.bind('<Double-1>', self._on_double_click)
        self.bind('<Return>', self._on_select)
        self.bind('<v>', self._on_vis_toggle)
        self.bind('<V>', self._on_vis_toggle)
        self.bind('<l>', self._on_lock_toggle)
        self.bind('<L>', self._on_lock_toggle)
        self.bind('<d>', self._on_save)
        self.bind('<D>', self._on_save)
        self.bind('<n>', self._on_rename)
        self.bind('<N>', self._on_rename)
        self.bind("<FocusOut>", lambda _e: self.selection_set(()))

    def handle_eviction(self, entry):
        """Handle eviction callback from container (so we can remove evicted entry)"""
        if id(entry) not in self._uid_to_iid:
            LOGGER.debug('no uid to iid: %d', id(entry))
            self._full_item_refresh()
            return

        iid = self._uid_to_iid[id(entry)]

        if not self.exists(iid):
            LOGGER.debug('no iid present: %d', iid)
            self._full_item_refresh()
            return

        self.delete(iid)
        self._uid_to_iid.pop(id(entry), None)
        self._iid_to_uid.pop(iid, None)
        LOGGER.debug('removed %d / %s', id(entry), iid)
        if self._current_iid == iid:
            LOGGER.debug('removed current, forcing history move')
            self._plot_window.action_history_move(absolute=self._container.current_index)

    @property
    def container(self):
        """Container getter"""
        return self._container

    @container.setter
    def container(self, container):
        """Container setter"""
        LOGGER.debug("%s", container)
        self._container = container

    def _uids_to_container_idxs(self, uids : int | Container[int]) -> Container[int]:
        """Convert list of uids to (current) indexes in history container."""
        if self._container is None:
            LOGGER.debug('no container')
            return

        if not isinstance(uids, Container):
            uids = [uids]

        idxs = [i for (i,_e) in self._container.indexed(predicate=lambda e: id(e) in uids)]
        if len(idxs) != len(uids):
            # shouldn't happen
            LOGGER.debug('bug idxs: %s (%d/%d)', idxs, len(idxs), len(uids))

        return idxs

    def _on_double_click(self, event):
        """Handler for dblclicking points on the history."""
        if self._plot_window is None:
            return

        region = self.identify_region(event.x, event.y)
        if region == 'nothing':
            LOGGER.debug('empty space clicked')
            # FIXME: empty space -> add spectra
        elif region == 'heading':
            LOGGER.debug('heading clicked')
            # FIXME: heading -> mass actions
        elif region == 'cell':
            iid = self.identify_row(event.y)
            col_id = self.identify_column(event.x)
            col_key = list(self.HISTORY_COLUMNS.keys())[int(col_id[1:]) - 1]
            uid = self._iid_to_uid[iid]
            idxs = self._uids_to_container_idxs(uid)
            idx = None
            if len(idxs) == 1:
                idx = idxs[0]
            #LOGGER.debug('on entry: (%s,%s,%s) / %s', iid, uid, idx, col_key)
            match col_key:
                case 'visible':
                    if self._current_iid != iid:
                        self._plot_window.action_toggle_visible(idx)
                case 'locked':
                    self._plot_window.action_toggle_locked(idx)
                case 'dirty':
                    self._plot_window.action_save(idx)
                case 'name':
                    if not self._container[idx].visible:
                        self._plot_window.action_toggle_visible(idx)
                    self._plot_window.action_history_move(absolute=idx)
                case _:
                    LOGGER.debug('action %s has no dblclick handler', col_key)

    def _on_vis_toggle(self, _event):
        """Handler for toggling visibility on from the treeview (history)"""
        if self._plot_window is None:
            return

        if not self.selection():
            return

        uids = [self._iid_to_uid[iid] for iid in self.selection() if iid != self._current_iid]
        idxs = self._uids_to_container_idxs(uids)
        if idxs:
            self._plot_window.action_toggle_visible(idxs)

    def _on_lock_toggle(self, _event):
        """Handler for toggling lock on from the treeview (history)"""
        if self._plot_window is None:
            return

        if not self.selection():
            return

        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        idxs = self._uids_to_container_idxs(uids)
        self._plot_window.action_toggle_locked(idxs)

    def _on_save(self, _event):
        """Handler for saving items from the treeview (history)"""
        if self._plot_window is None:
            return

        if not self.selection():
            return

        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        idxs = self._uids_to_container_idxs(uids)
        self._plot_window.action_save(idxs)

    def _on_rename(self, _event):
        """Handler for renaming items from the treeview (history)"""
        if self._plot_window is None:
            return

        if not self.selection():
            return

        if len(self.selection()) > 1:
            self._plot_window.update_status(
                    'Renaming more than one spectrum at a time is not supported.')
            return

        # Only one
        uid = self._iid_to_uid[self.selection()[0]]
        idxs = self._uids_to_container_idxs(uid)
        idx = None
        if len(idxs) == 1:
            idx = idxs[0]
        self._plot_window.action_rename(idx)

    def _on_select(self, _event):
        """Handler for selecting entries from the treeview (history)"""
        if self._plot_window is None:
            return

        if not self.selection():
            return

        if len(self.selection()) > 1:
            self._plot_window.update_status(
                    'Selecting more than one spectrum at a time is not supported.')
            return

        # Only one
        uid = self._iid_to_uid[self.selection()[0]]
        idxs = self._uids_to_container_idxs(uid)
        idx = None
        if len(idxs) == 1:
            idx = idxs[0]

        if not self._container[idx].visible:
            self._plot_window.action_toggle_visible(idx)
        self._plot_window.action_history_move(absolute=idx)

    def _on_delete(self, _event):
        """Handler for deleting entries from the treeview (+history)"""
        if self._plot_window is None:
            return

        if not self.selection():
            return

        uids = [self._iid_to_uid[iid] for iid in self.selection()]
        idxs = self._uids_to_container_idxs(uids)
        self._plot_window.action_delete(idxs)

    def _values_for(self, item):
        """Give treeview values for given item"""
        if self._container is None:
            LOGGER.debug('container not set, abort')
            return []

        values = []
        for _col, config in self.HISTORY_COLUMNS.items():
            values.append(config.reader(item))
        return values

    def _tags_for(self, item, is_current=False):
        """Give treeview tags for given item"""
        if self._container is None:
            LOGGER.debug('container not set, abort')
            return []

        tags = []
        if not item.visible:
            tags.append(self.NOT_VISIBLE_TAG)
        if is_current:
            tags.append(self.CURRENT_TAG)
        return tags

    def _append(self, row, index):
        """Append given row to treeview, earmarked as index"""
        iid=self.insert('', 'end',
                        values=self._values_for(row),
                        tags=self._tags_for(row))
        LOGGER.debug("item: %d (%s) -> %s", index, id(row), iid)
        self._uid_to_iid[id(row)] = iid
        self._iid_to_uid[iid] = id(row)

    def _full_item_refresh(self):
        """Does full item refresh of the Treeview from container."""
        if self._container is None:
            LOGGER.debug('container not set, abort')
            return

        self.delete(*self.get_children())
        self._current_iid = None
        self._uid_to_iid = {}
        self._iid_to_uid = {}

        for index, row in enumerate(self._container):
            self._append(row, index)
        self._index_refresh()

    def sync_add(self, index):
        """Synchronize index added to container into the treeview"""
        cur = self.get_children()
        if len(cur) == index:
            self._append(self._container[index], index)
            #self._index_refresh()  # FIXME: causes issues with snapshot; figure out
            return
        LOGGER.debug("current len != index, forcing full refresh")
        self._full_item_refresh()

    def _full_index_refresh(self):
        """Does full index refresh cos something went wrong"""
        index = self._container.current_index
        if index is None:
            LOGGER.debug('no current index, bye')
            return
        iid = self._uid_to_iid.get(id(self._container[index]), None)
        if iid is None:
            LOGGER.debug('no iid for current index %d, bye', index)
            return
        for child in self.get_children():
            tags = list(self.item(child, 'tags'))
            if iid == child:
                LOGGER.debug('current is: %s', iid)
                tags.append(self.CURRENT_TAG)
                self._current_iid = iid
            else:
                if self.CURRENT_TAG in tags:
                    tags.remove(self.CURRENT_TAG)
            self.item(child, tags=tags)

    def _index_refresh(self, index=None):
        """Synchronize current index from container to treeview"""
        if index is None:
            if self._container is None:
                LOGGER.debug('container not set, abort')
                return
            index = self._container.current_index

        new_iid = self._uid_to_iid.get(id(self._container[index]), None)
        if new_iid is None:
            LOGGER.debug('new iid for %d is null, full refresh', index)
            self._full_index_refresh()
            return

        if self._current_iid is not None:
            ci = self._current_iid
            if ci == new_iid:
                return  # no-op: same id

            if self.exists(ci):
                tags = list(self.item(ci, 'tags'))
                if self.CURRENT_TAG in tags:
                    tags.remove(self.CURRENT_TAG)
                    self.item(ci, tags=tags)
                    self._current_iid = None
                else:
                    LOGGER.debug('current index not marked current, forcing full idx refresh')
                    self._full_index_refresh()
                    return
            else:
                LOGGER.debug('current index invalid, forcing full idx refresh')
                self._full_index_refresh()
                return

        if new_iid is not None and self.exists(new_iid):
            tags = list(self.item(new_iid, 'tags'))
            tags.append(self.CURRENT_TAG)
            self._current_iid = new_iid
            self.item(new_iid, tags=tags)
            return

        LOGGER.debug('new_iid %s not present, forcing full idx refresh', new_iid)
        self._full_index_refresh()

    def sync_index(self):
        """Synchronize current index change from container to treeview"""
        self._index_refresh()

    def clear_index(self):
        """Clear current index (if any) on treeview"""
        if self._current_iid is not None:
            ci = self._current_iid
            if self.exists(ci):
                tags = list(self.item(ci, 'tags'))
                if self.CURRENT_TAG in tags:
                    tags.remove(self.CURRENT_TAG)
                    self.item(ci, tags=tags)
                    self._current_iid = None
                    return
        for child in self.get_children():
            tags = list(self.item(child, 'tags'))
            if self.CURRENT_TAG in tags:
                tags.remove(self.CURRENT_TAG)
            self.item(child, tags=tags)
        self._current_iid = None

    def sync_item(self, index):
        """Synchronize status of an item at given history index."""
        if self._container is None:
            LOGGER.debug('container not set, abort')
            return

        item = self._container[index]
        iid = self._uid_to_iid.get(id(item), None)
        if iid is None:
            LOGGER.debug('index %d not on list', iid)
            self._full_item_refresh()
            return
        self.item(iid,
                  values=self._values_for(item),
                  tags=self._tags_for(item, is_current=self._current_iid==iid))

    def sync_delete(self, index):
        """Delete item at given history index."""
        if self._container is None:
            LOGGER.debug('container not set, abort')
            return

        item = self._container[index]
        iid = self._uid_to_iid.get(id(item), None)
        if iid is None:
            LOGGER.debug('index %d not on list', iid)
            self._full_item_refresh()
            return
        self.delete(iid)
        self._uid_to_iid.pop(id(item), None)
        self._iid_to_uid.pop(iid, None)

    # XXX: Breadcrumbs: tooltip probably needs <Motion> and <Leave> bindings
