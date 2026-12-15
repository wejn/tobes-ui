"""Native Tk UI elements"""

# pylint: disable=too-many-ancestors

import os

import tkinter as tk
from tkinter import ttk

from tobes_ui.tooltip import ToolTip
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

# ---------------------------------------------------------------------------
#
# Generic classes
#
# ---------------------------------------------------------------------------


class Separator(ttk.Separator):
    """Element separator, by default vertical."""

    def __init__(self, parent, orient='vertical'):
        super().__init__(parent, orient=orient)


class Button(ttk.Button):
    """Image-labeled button with tooltip, key shortcuts, and on_change function."""

    def __init__(self, parent, icon_name, tooltip, key_shortcuts=None, on_change=None):
        if key_shortcuts is None:
            key_shortcuts = []
        img = _load_icon(icon_name)
        if img:
            self._image_holder = img  # prevent GC

        super().__init__(parent,
                         image=img,
                         command=self._command,
                         width=3,
                         style='Flat.TButton',
                         takefocus=False)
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

    @property
    def disabled(self):
        """Getter for disabled state."""
        return self.instate(['disabled'])

    @disabled.setter
    def disabled(self, disabled):
        """Setter for disabled state."""
        if disabled:
            self.state(["disabled"])
        else:
            self.state(["!disabled"])


class ToggleButton(ttk.Checkbutton):
    """Image-labeled toggle button with tooltip, key shortcuts, and on_change function."""

    def __init__(self, parent, icon_name, tooltip, key_shortcuts=None, on_change=None,
                 default_value=False):
        if key_shortcuts is None:
            key_shortcuts = []
        img = _load_icon(icon_name)
        if img:
            self._image_holder = img  # prevent GC

        self._var = tk.BooleanVar(value=default_value)

        super().__init__(parent,
                         image=img,
                         variable=self._var,
                         command=self._command,
                         style='Flat.TCheckbutton',
                         takefocus=False,
                         width=3)
        ToolTip(self, text=tooltip)

        tl = parent.winfo_toplevel()
        for key in key_shortcuts:
            tl.bind(key, lambda _e: self.toggle())

        self._on_change = on_change

    def toggle(self):
        """Toggle the button (with on_change cb)."""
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

    @property
    def disabled(self):
        """Getter for disabled state."""
        return self.instate(['disabled'])

    @disabled.setter
    def disabled(self, disabled):
        """Setter for disabled state."""
        if disabled:
            self.state(["disabled"])
        else:
            self.state(["!disabled"])


class CollapsiblePanedWindow(tk.PanedWindow):
    """Paned window that can collapse (hide) first of its panels."""

    def __init__(self, parent, orient="horizontal"):
        super().__init__(parent, orient=orient, sashrelief=tk.RAISED)
        self._collapsible_panel = None
        self._main_panel = None
        self._last_pos = {}

    def set_collapsible(self, panel):
        """Sets collapsible panel. Replaces old if any."""
        if panel == self._collapsible_panel:
            return panel  # no-op

        # Remove old, if any (remembering old pos).
        if self._collapsible_panel:
            if self._main_panel:
                self._last_pos[self._collapsible_panel] = self.sash_coord(0)
            self.forget(self._collapsible_panel)
            self._collapsible_panel = None

        # If no new panel, gtfo.
        if not panel:
            return panel

        # Add the new panel.
        if self._main_panel:
            self.add(panel, before=self._main_panel)
            # Restore last position if it's known
            old_last_pos = self._last_pos.get(panel, None)
            if old_last_pos:
                self.after_idle(lambda: self.sash_place(0, *old_last_pos))
        else:
            self.add(panel)
        self._collapsible_panel = panel

        # Set minsize, if needed (after idletasks)
        self.after_idle(lambda: self._set_minsize(panel))

        return panel

    def update_collapsible_size(self, panel):
        """Refresh minsize and sash position for the active collapsible panel."""
        if panel is None or panel != self._collapsible_panel:
            return
        self.after_idle(lambda p=panel: self._set_minsize(p, move_sash=True))

    def _set_minsize(self, panel, *, move_sash=False):
        if move_sash:
            if panel != self._collapsible_panel:
                return
        elif panel not in (self._collapsible_panel, self._main_panel):
            return
        try:
            self.update_idletasks()
            horizontal = self["orient"] == "horizontal"
            size = panel.winfo_reqwidth() if horizontal else panel.winfo_reqheight()
            self.paneconfigure(panel, minsize=size)
            if move_sash and self._main_panel:
                x, y = self.sash_coord(0)
                self.sash_place(0, size if horizontal else x, y if horizontal else size)
        except tk.TclError:
            pass

    def set_main(self, panel):
        """Sets main panel. Replaces old if any."""
        if self._main_panel:
            self.forget(self._main_panel)
            self._main_panel = None

        super().add(panel)
        self._main_panel = panel
        self.after_idle(lambda: self._set_minsize(panel))

        return panel



# ---------------------------------------------------------------------------
#
# Specific classes
#
# ---------------------------------------------------------------------------


class NameButton(Button):
    """Name this spectra button"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='name',
                         tooltip='Name the current spectrum data\n(key: Ctrl+Enter)',
                         key_shortcuts=['<Control-Return>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self):
        if self._plot_window:
            self._plot_window.action_rename('current')
        else:
            LOGGER.debug("no-op (no window)")


class PlotSaveButton(Button):
    """Save plot data (png) button"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='plot_save',
                         tooltip='Save plot data as png\n(key: Ctrl+E)',
                         key_shortcuts=['<Control-e>', '<Control-E>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self):
        if self._plot_window:
            self._plot_window.action_plot_save()
        else:
            LOGGER.debug("no-op (no window)")


class RawSaveButton(Button):
    """Save raw spectra (json)"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='raw_save',
                         tooltip='Save raw data as json\n(keys: Ctrl+S, F2)',
                         key_shortcuts=['<Control-s>', '<Control-S>', '<F2>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self):
        if self._plot_window:
            self._plot_window.action_save('current')
        else:
            LOGGER.debug("no-op (no window)")


class PowerButton(Button):
    """Quit the app button"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='power',
                         tooltip='Quit application\n(keys: Ctrl+Esc, Ctrl+Q)',
                         key_shortcuts=['<Control-q>', '<Control-Q>', '<Control-Escape>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self):
        if self._plot_window:
            self._plot_window.action_quit()
        else:
            LOGGER.debug("no-op (no window)")


class CaptureOptionsToggleButton(ToggleButton):
    """Show me capture options toggle button"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='capture_opts',
                         tooltip='Capture options\n(key: Ctrl+C)',
                         key_shortcuts=['<Control-c>', '<Control-C>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self, value):
        if self._plot_window:
            self._plot_window.action_show_capture_options_panel(value)
        else:
            LOGGER.debug("no-op (no window)")


class OneShotButton(Button):
    """One good capture button"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='oneshot',
                         tooltip='One good acquisition\n(keys: F5, Ctrl+G)',
                         key_shortcuts=['<F5>', '<Control-g>', '<Control-G>'],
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
                         tooltip='Keep refreshing data\n(key: Ctrl+R)',
                         key_shortcuts=['<Control-r>', '<Control-R>'],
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
                         tooltip='Remove the current spectrum data\n(key: Ctrl+Delete, Ctrl+X)',
                         key_shortcuts=['<Control-Delete>', '<Control-x>', '<Control-X>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self):
        if self._plot_window:
            self._plot_window.action_delete('current')
        else:
            LOGGER.debug("no-op (no window)")


class ClearButton(Button):
    """Clear all spectrum data"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='clear',
                         tooltip='Clear all spectrum data\n(key: Ctrl+F12)',
                         key_shortcuts=['<Control-F12>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self):
        if self._plot_window:
            self._plot_window.action_delete('all')
        else:
            LOGGER.debug("no-op (no window)")


class GraphTypeDropdown(IconDropdown):
    """Graph type dropdown"""

    # FTR: F7+F8 are assigned in new_plot.py as prev/next graph type
    GRAPHS = [
            {'name': 'Line graph',
             'icon': lambda: _load_icon('line_graph'),
             'tooltip': 'Line graph\n(key: Ctrl+1)',
             'key_shortcuts': ['<Control-Key-1>'],
             'graph_key': GraphType.LINE,
            },
            {'name': 'Spectrum',
             'icon': lambda: _load_icon('spectrum_graph'),
             'tooltip': 'Spectrum graph\n(key: Ctrl+2)',
             'key_shortcuts': ['<Control-Key-2>'],
             'graph_key': GraphType.SPECTRUM,
            },
            {'name': 'CIE1931',
             'icon': lambda: _load_icon('cie1931_graph'),
             'tooltip': 'CIE1931 locus graph\n(key: Ctrl+3)',
             'key_shortcuts': ['<Control-Key-3>'],
             'graph_key': GraphType.CIE1931,
            },
            {'name': 'CIE1960UCS',
             'icon': lambda: _load_icon('cie1960ucs_graph'),
             'tooltip': 'CIE1960UCS locus graph\n(key: Ctrl+6)',
             'key_shortcuts': ['<Control-Key-6>'],
             'graph_key': GraphType.CIE1960UCS,
            },
            {'name': 'CIE1976UCS',
             'icon': lambda: _load_icon('cie1976ucs_graph'),
             'tooltip': 'CIE1976UCS locus graph\n(key: Ctrl+7)',
             'key_shortcuts': ['<Control-Key-7>'],
             'graph_key': GraphType.CIE1976UCS,
            },
            {'name': 'TM30',
             'icon': lambda: _load_icon('tm30_graph'),
             'tooltip': 'TM30 graph\n(key: Ctrl+8)',
             'key_shortcuts': ['<Control-Key-8>'],
             'graph_key': GraphType.TM30,
            },
            {'name': 'Overlay',
             'icon': lambda: _load_icon('overlay_graph'),
             'tooltip': 'Overlay graph\n(keys: Ctrl+9, F11)',
             'key_shortcuts': ['<Control-Key-9>', '<F11>'],
             'graph_key': GraphType.OVERLAY,
            }
    ]

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         items=self.GRAPHS,
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self, value):
        if self._plot_window:
            self._plot_window.action_set_graph_type(value['graph_key'])
        else:
            LOGGER.debug("no-op (no window)")

    def set_active(self, value : GraphType, suppress_callback=True):
        """Select given graph type as active, optionally suppressing callback."""
        idx = next((i for i, d in enumerate(self.GRAPHS) if d['graph_key'] == value), None)
        if idx is None:
            raise ValueError(f"graph type: {value} not known")
        self.select(idx, suppress_callback)

class GraphOptionsToggleButton(ToggleButton):
    """Show me graph options toggle button"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='graph_opts',
                         tooltip='Graph options\n(key: F4)',
                         key_shortcuts=['<F4>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self, value):
        if self._plot_window:
            self._plot_window.action_show_graph_options_panel(value)
        else:
            LOGGER.debug("no-op (no window)")


class AppOptionsButton(Button):
    """Show me application options button"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='app_opts',
                         tooltip='Application options\n(key: F10)',
                         key_shortcuts=['<F10>'],
                         on_change=lambda: print("AppOptions button"))  # FIXME
        self._plot_window = plot_window


class HistoryToggleButton(ToggleButton):
    """Show history frame toggle"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='history',
                         tooltip='Show history panel\n(keys: F6, Ctrl+H)',
                         key_shortcuts=['<F6>', '<Control-h>', '<Control-H>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self, value):
        if self._plot_window:
            self._plot_window.action_show_history_panel(value)
        else:
            LOGGER.debug("no-op (no window)")


class AutoCaptureToggleButton(ToggleButton):
    """Automatically capture newly acquired spectra into history toggle"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='auto_capture',
                         tooltip='Capture each newly acquired spectra into history\n(key: F9)',
                         key_shortcuts=['<F9>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self, value):
        if self._plot_window:
            self._plot_window.action_auto_capture_into_history(value)
        else:
            LOGGER.debug("no-op (no window)")


class SnapshotButton(Button):
    """Snapshot the current live spectrum button"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='snapshot',
                         tooltip=('Snapshot the current live spectrum into history.\n'
                                  'Available when auto capture is off.\n'
                                  '(key: F3)'),
                         key_shortcuts=['<F3>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self):
        if self._plot_window:
            self._plot_window.action_snapshot_current_spectrum()
        else:
            LOGGER.debug("no-op (no window)")



class HistoryBackButton(Button):
    """Go back in history"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='hist_back',
                         tooltip=('Go back in history\n(keys: Ctrl+Left (←), Ctrl+PgUp)'),
                         key_shortcuts=['<Control-Left>', '<Control-Prior>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self):
        if self._plot_window:
            self._plot_window.action_history_move(relative=-1)
        else:
            LOGGER.debug("no-op (no window)")


class HistoryForwardButton(Button):
    """Go forward in history"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='hist_forward',
                         tooltip=('Go forward in history\n(keys: Ctrl+Right (→), Ctrl+PgDn)'),
                         key_shortcuts=['<Control-Right>', '<Control-Next>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self):
        if self._plot_window:
            self._plot_window.action_history_move(relative=1)
        else:
            LOGGER.debug("no-op (no window)")


class HistoryStartButton(Button):
    """Go to the start of history"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='hist_start',
                         tooltip=('Go to the start of history\n(keys: Ctrl+Up (↑), Ctrl+Home)'),
                         key_shortcuts=['<Control-Up>', '<Control-Home>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self):
        if self._plot_window:
            self._plot_window.action_history_move(absolute=0)
        else:
            LOGGER.debug("no-op (no window)")


class HistoryEndButton(Button):
    """Go to the end of history"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='hist_end',
                         tooltip=('Go to the end of history\n(keys: Ctrl+Down (↓), Ctrl+End)'),
                         key_shortcuts=['<Control-Down>', '<Control-End>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self):
        if self._plot_window:
            self._plot_window.action_history_move(absolute=-1)
        else:
            LOGGER.debug("no-op (no window)")


class HistoryLastSpectrumButton(Button):
    """Go to the live spectrum"""

    def __init__(self, parent, plot_window=None):
        super().__init__(parent=parent,
                         icon_name='hist_live',
                         tooltip=('Go to the last acquired spectrum\n(key: Ctrl+L)'),
                         key_shortcuts=['<Control-l>', '<Control-L>'],
                         on_change=self._action)
        self._plot_window = plot_window

    def _action(self):
        if self._plot_window:
            self._plot_window.action_show_live_capture()
        else:
            LOGGER.debug("no-op (no window)")
