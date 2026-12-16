"""Native Tk UI elements"""

# pylint: disable=too-many-ancestors

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from importlib import resources
import tkinter as tk
from tkinter import ttk

from tobes_ui.icon_dropdown import IconDropdown
from tobes_ui.logger import LOGGER
from tobes_ui.tooltip import ToolTip
from tobes_ui.types import GraphType


def _load_icon(name: str) -> tk.PhotoImage:
    """Load a packaged icon as a Tk PhotoImage."""
    icon_resource = resources.files('tobes_ui').joinpath('icons').joinpath(f'{name}.png')
    return tk.PhotoImage(data=icon_resource.read_bytes())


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
    """Image-labeled button with tooltip and on_change callback."""

    def __init__(self, parent, icon_name, tooltip, on_change=None):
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

        self._on_change = on_change

    def trigger(self):
        """Trigger the button callback unless disabled."""
        self._command()

    def _command(self):
        if self.disabled:
            return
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
    """Image-labeled toggle button with tooltip and on_change callback."""

    def __init__(self, parent, icon_name, tooltip, on_change=None,
                 default_value=False):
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

        self._on_change = on_change

    def toggle(self):
        """Toggle the button (with on_change cb) unless disabled."""
        if self.disabled:
            return
        self._var.set(not self._var.get())
        self._command()

    def set_state(self, state):
        """Set state, do not call on_change."""
        self._var.set(state)

    def _command(self):
        if self.disabled:
            return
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


@dataclass(frozen=True)
class ActionSpec:
    """Declarative specification for a toolbar or history action button."""

    name: str
    icon: str
    tooltip: str
    callback: Callable[..., None]
    shortcuts: tuple[str, ...] = ()
    toggle: bool = False
    default_value: bool = False


_SHORTCUT_MODIFIERS = {
    'Control': 'Ctrl',
    'Shift': 'Shift',
    'Alt': 'Alt',
}

_SHORTCUT_KEYS = {
    'Escape': 'Esc',
    'Return': 'Enter',
    'Prior': 'PgUp',
    'Next': 'PgDn',
    'Up': 'Up (↑)',
    'Down': 'Down (↓)',
    'Left': 'Left (←)',
    'Right': 'Right (→)',
}


def _format_shortcut(sequence: str) -> str:
    """Format a Tk event sequence like ``'<Control-r>'`` as ``'Ctrl+R'``."""
    parts = [p for p in sequence.strip().strip('<>').split('-') if p]
    if not parts:
        return sequence
    key = parts[-1]
    modifiers = [_SHORTCUT_MODIFIERS.get(part, part) for part in parts[:-1] if part != 'Key']
    if key in _SHORTCUT_KEYS:
        key_label = _SHORTCUT_KEYS[key]
    elif len(key) == 1:
        key_label = key.upper()
    else:
        key_label = key
    return '+'.join([*modifiers, key_label])


def format_shortcut_tooltip(tooltip: str, shortcuts: Iterable[str]) -> str:
    """Append deduplicated human-readable shortcut hints to ``tooltip``."""
    labels = list(dict.fromkeys(_format_shortcut(seq) for seq in shortcuts if seq))
    if not labels:
        return tooltip
    prefix = 'key' if len(labels) == 1 else 'keys'
    return f'{tooltip}\n({prefix}: {", ".join(labels)})'


def create_action_widget(
    parent,
    spec: ActionSpec,
    root=None,
) -> Button | ToggleButton:
    """Build a Button or ToggleButton from ``spec`` and wire its shortcuts."""
    tooltip = format_shortcut_tooltip(spec.tooltip, spec.shortcuts)
    if spec.toggle:
        widget: Button | ToggleButton = ToggleButton(
            parent=parent,
            icon_name=spec.icon,
            tooltip=tooltip,
            on_change=spec.callback,
            default_value=spec.default_value,
        )
        shortcut_callback = widget.toggle
    else:
        widget = Button(
            parent=parent,
            icon_name=spec.icon,
            tooltip=tooltip,
            on_change=spec.callback,
        )
        shortcut_callback = widget.trigger

    if spec.shortcuts:
        target = parent.winfo_toplevel() if root is None else root
        for key in spec.shortcuts:
            target.bind(key, lambda _e, cb=shortcut_callback: cb())

    return widget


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


class CollapsibleFrame(tk.Frame):
    """Frame with a collapsible panel and a main panel separated without a movable sash."""

    def __init__(self, parent, orient="vertical"):
        super().__init__(parent)
        if orient not in ("horizontal", "vertical"):
            raise ValueError(f"Unsupported orient: {orient!r}")
        self._orient = orient
        self._collapsible_panel = None
        self._main_panel = None

    def _pack_collapsible(self, panel):
        pack_opts = (
            {'side': 'top', 'fill': 'x'}
            if self._orient == 'vertical'
            else {'side': 'left', 'fill': 'y'}
        )
        if self._main_panel is not None:
            pack_opts['before'] = self._main_panel
        panel.pack(**pack_opts)

    def set_collapsible(self, panel):
        """Show ``panel`` in the collapsible slot, replacing or hiding the previous one."""
        if panel == self._collapsible_panel:
            return panel

        if self._collapsible_panel is not None:
            self._collapsible_panel.pack_forget()
            self._collapsible_panel = None

        if not panel:
            return panel

        self._pack_collapsible(panel)
        self._collapsible_panel = panel
        return panel

    def update_collapsible_size(self, panel):
        """Refresh layout when the active collapsible panel changes requested size."""
        if panel is None or panel != self._collapsible_panel:
            return
        try:
            self.update_idletasks()
        except tk.TclError:
            pass

    def set_main(self, panel):
        """Place ``panel`` into the primary expanding slot."""
        if self._main_panel is not None:
            self._main_panel.pack_forget()
            self._main_panel = None

        pack_opts = (
            {'side': 'bottom', 'fill': 'both', 'expand': True}
            if self._orient == 'vertical'
            else {'side': 'right', 'fill': 'both', 'expand': True}
        )
        panel.pack(**pack_opts)
        self._main_panel = panel
        if self._collapsible_panel is not None:
            self._pack_collapsible(self._collapsible_panel)
        return panel


# ---------------------------------------------------------------------------
#
# Specific classes
#
# ---------------------------------------------------------------------------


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

    def __init__(
        self,
        parent,
        on_change: Callable[[GraphType], None] | None = None,
    ):
        self._graph_on_change = on_change
        super().__init__(
            parent=parent,
            items=self.GRAPHS,
            on_change=self._action,
        )

    def _action(self, value):
        if self._graph_on_change is not None:
            self._graph_on_change(value['graph_key'])
        else:
            LOGGER.debug("no-op (no on_change handler)")

    def set_active(self, value: GraphType, suppress_callback=True):
        """Select given graph type as active, optionally suppressing callback."""
        idx = next((i for i, d in enumerate(self.GRAPHS) if d['graph_key'] == value), None)
        if idx is None:
            raise ValueError(f"graph type: {value} not known")
        self.select(idx, suppress_callback)
