"""Native buttons for the UI"""

import os

import tkinter as tk
from tkinter import ttk

from tobes_ui.calibration.common import ToolTip
from tobes_ui.logger import LOGGER

def _load_icon(name):
    """Load icon as a PhotoImage. Returns None on failure."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(script_dir, '..', 'icons', f'{name}.png')
    try:
        return tk.PhotoImage(file=path)
    except Exception:  # pylint: disable=broad-exception-caught
        return None


class Separator(ttk.Separator):
    """Tool icon separator."""

    def __init__(self, parent):
        super().__init__(parent, orient='vertical')


class Button(ttk.Button):
    """Image-labeled button with tooltip, key shortcuts, and on_change function."""

    def __init__(self, parent, icon_name, tooltip, key_shortcuts=[], on_change=None):
        img = _load_icon(icon_name)
        if img:
            self._image_holder = img  # prevent GC

        super().__init__(parent, image=img, command=self._command, width=3, style='Flat.TButton', takefocus=False)
        ToolTip(self, text=tooltip)

        tl = parent.winfo_toplevel()
        for key in key_shortcuts:
            tl.bind(key, lambda _e: self._command())

        self._on_change = on_change

    def _command(self):
        if self._on_change:
            self._on_change()

    @property
    def on_change(self):
        "Getter for on_change."""
        return self._on_change

    @on_change.setter
    def on_change(self, proc):
        "Setter for on_change."""
        self._on_change = proc


class NameButton(Button):
    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='name',
                         tooltip='Name the current spectrum data\n(key: Enter, A)',
                         key_shortcuts=['a', 'A', '<Return>'],
                         on_change=lambda: print("Name button"))  # FIXME
        self._plot_window = plot_window


class PlotSaveButton(Button):
    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='plot_save',
                         tooltip='Save plot data as png\n(key: S)',
                         key_shortcuts=['s', 'S'],
                         on_change=lambda: print("Plot save button"))  # FIXME
        self._plot_window = plot_window


class RawSaveButton(Button):
    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='raw_save',
                         tooltip='Save raw data as json\n(key: D)',
                         key_shortcuts=['d', 'D'],
                         on_change=lambda: print("Raw save button"))  # FIXME
        self._plot_window = plot_window


class PowerButton(Button):
    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='power',
                         tooltip='Quit application\n(keys: Esc, Ctrl+Q)',
                         key_shortcuts=['<Control-q>', '<Control-Q>', '<Escape>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self):
        if self._plot_window:
            self._plot_window.action_quit()
        else:
            LOGGER.debug("no-op (no window)")
