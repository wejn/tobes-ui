"""Native tk toolbar elements for the UI"""

import os

import tkinter as tk
from tkinter import ttk

from tobes_ui.calibration.common import ToolTip
from tobes_ui.icon_dropdown import IconDropdown
from tobes_ui.logger import LOGGER
from tobes_ui.types import GraphType, RefreshType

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
        """Getter for on_change."""
        return self._on_change

    @on_change.setter
    def on_change(self, proc):
        """Setter for on_change."""
        self._on_change = proc


class ToggleButton(ttk.Checkbutton):
    """Image-labeled toggle button with tooltip, key shortcuts, and on_change function."""

    def __init__(self, parent, icon_name, tooltip, key_shortcuts=[], on_change=None, default_value=False):
        img = _load_icon(icon_name)
        if img:
            self._image_holder = img  # prevent GC

        self._var = tk.BooleanVar(value=default_value)

        super().__init__(parent, image=img, variable=self._var, command=self._command, style='Flat.TCheckbutton', takefocus=False, width=3)
        ToolTip(self, text=tooltip)

        tl = parent.winfo_toplevel()
        for key in key_shortcuts:
            tl.bind(key, lambda _e: self.toggle())

        self._on_change = on_change

    def toggle(self):
        self._var.set(not self._var.get())
        self._command()

    def set_state(self, state):
        """Set state, do not call on_change."""
        self._var.set(state)

    def _command(self):
        if self._on_change:
            self._on_change(self._var.get())

    @property
    def on_change(self):
        """Getter for on_change."""
        return self._on_change

    @on_change.setter
    def on_change(self, proc):
        """Setter for on_change."""
        self._on_change = proc


class NameButton(Button):
    """Name this spectra button"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='name',
                         tooltip='Name the current spectrum data\n(key: Enter, A)',
                         key_shortcuts=['a', 'A', '<Return>'],
                         on_change=lambda: print("Name button"))  # FIXME
        self._plot_window = plot_window


class PlotSaveButton(Button):
    """Save plot data (png) button"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='plot_save',
                         tooltip='Save plot data as png\n(key: S)',
                         key_shortcuts=['s', 'S'],
                         on_change=lambda: print("Plot save button"))  # FIXME
        self._plot_window = plot_window


class RawSaveButton(Button):
    """Save raw spectra (json)"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='raw_save',
                         tooltip='Save raw data as json\n(key: D)',
                         key_shortcuts=['d', 'D'],
                         on_change=lambda: print("Raw save button"))  # FIXME
        self._plot_window = plot_window


class PowerButton(Button):
    """Quit the app button"""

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


class CaptureOptionsButton(Button):
    """Show me capture options button"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='capture_opts',
                         tooltip='Capture options\n(keys: ?, ?)',  # FIXME
                         key_shortcuts=[],  # FIXME
                         on_change=lambda: print("CaptureOptions button"))  # FIXME
        self._plot_window = plot_window


class OneShotButton(Button):
    """One good capture button"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='oneshot',
                         tooltip='One good acquisition\n(keys: 1, O)',
                         key_shortcuts=['1', 'o', 'O'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self):
        if self._plot_window:
            self._plot_window.action_set_refresh(RefreshType.ONESHOT)
        else:
            LOGGER.debug("no-op (no window)")


class RefreshToggleButton(ToggleButton):
    """Continuous capture (refresh) toggle"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='refresh',
                         tooltip='Keep refreshing data\n(key: R)',
                         key_shortcuts=['r', 'R'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self, value):
        if self._plot_window:
            self._plot_window.action_set_refresh(
                    RefreshType.CONTINUOUS if value else RefreshType.NONE)
        else:
            LOGGER.debug("no-op (no window)")


class RemoveButton(Button):
    """Remove the current spectrum data"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='remove',
                         tooltip='Remove the current spectrum data\n(key: delete, X)',
                         key_shortcuts=['<Delete>', 'x', 'X'],
                         on_change=lambda: print("Delete current spectrum"))  # FIXME
        self._plot_window = plot_window


class ClearButton(Button):
    """Clear all spectrum data"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='clear',
                         tooltip='Clear all spectrum data\n(key: -)',
                         key_shortcuts=['-', '_'],
                         on_change=lambda: print("Clear all spectra"))  # FIXME
        self._plot_window = plot_window


class GraphTypeDropdown(IconDropdown):
    """Graph type dropdown"""

    GRAPHS = [
            {'name': 'Line graph',
             'icon': lambda: _load_icon('line_graph'),
             'tooltip': 'Line graph\n(keys: Q, L)',
             'key_shortcuts': ['Q', 'q', 'L', 'l'],
             'graph_key': GraphType.LINE,
            },
            {'name': 'Spectrum',
             'icon': lambda: _load_icon('spectrum_graph'),
             'tooltip': 'Spectrum graph\n(key: C)',
             'key_shortcuts': ['C', 'c'],
             'graph_key': GraphType.SPECTRUM,
            },
            {'name': 'CIE1931',
             'icon': lambda: _load_icon('cie1931_graph'),
             'tooltip': 'CIE1931 locus graph\n(key: 3)',
             'key_shortcuts': ['3'],
             'graph_key': GraphType.CIE1931,
            },
            {'name': 'CIE1960UCS',
             'icon': lambda: _load_icon('cie1960ucs_graph'),
             'tooltip': 'CIE1960UCS locus graph\n(key: 6)',
             'key_shortcuts': ['6'],
             'graph_key': GraphType.CIE1960UCS,
            },
            {'name': 'CIE1976UCS',
             'icon': lambda: _load_icon('cie1976ucs_graph'),
             'tooltip': 'CIE1976UCS locus graph\n(key: 7)',
             'key_shortcuts': ['7'],
             'graph_key': GraphType.CIE1976UCS,
            },
            {'name': 'TM30',
             'icon': lambda: _load_icon('tm30_graph'),
             'tooltip': 'TM30 graph\n(key: T)',
             'key_shortcuts': ['t', 'T'],
             'graph_key': GraphType.TM30,
            },
            {'name': 'Overlay',
             'icon': lambda: _load_icon('overlay_graph'),
             'tooltip': 'Overlay graph\n(key: V)',
             'key_shortcuts': ['v', 'V'],
             'graph_key': GraphType.OVERLAY,
            }
    ]

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         items=self.GRAPHS,
                         on_change=lambda g: print(f"Graph: {g['graph_key']!r}"))  # FIXME
        self._plot_window = plot_window


class GraphOptionsButton(Button):
    """Show me graph options button"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='graph_opts',
                         tooltip='Graph options\n(keys: ?, ?)',  # FIXME
                         key_shortcuts=[],  # FIXME
                         on_change=lambda: print("GraphOptions button"))  # FIXME
        self._plot_window = plot_window


class AppOptionsButton(Button):
    """Show me application options button"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='app_opts',
                         tooltip='Application options\n(keys: ?, ?)',  # FIXME
                         key_shortcuts=[],  # FIXME
                         on_change=lambda: print("AppOptions button"))  # FIXME
        self._plot_window = plot_window
