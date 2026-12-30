"""Native Tk UI elements"""

# pylint: disable=too-many-ancestors

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
import io
import tkinter as tk
from tkinter import ttk
from typing import Any

from PIL import Image

from tobes_ui.tooltip import ToolTip
from tobes_ui.types import GraphType

ICON_BASE_SIZES: dict[str, int] = {
    'small': 16,
    'normal': 24,
    'huge': 32,
}
BASE_ICON_SIZE = ICON_BASE_SIZES['normal']
APP_ICON_NAME = 'app_icon'
APP_ICON_SMALL_NAME = 'spectrum_graph'
APP_ICON_SMALL_MAX_SIZE = 24
APP_ICON_SIZES: tuple[int, ...] = (256, 128, 96, 64, 48, 32, 24, 16)
_ICON_STATE = {'size': 'normal'}


def get_icon_size() -> str:
    """Return the active icon size preset name."""
    return _ICON_STATE['size']


def set_icon_size(size: str) -> str:
    """Set the active icon size preset (``'small'``, ``'normal'``, or ``'huge'``)."""
    if size not in ICON_BASE_SIZES:
        raise ValueError(
            f'Icon size must be one of {tuple(ICON_BASE_SIZES)}, got {size!r}'
        )
    _ICON_STATE['size'] = size
    return size


def icon_pixel_size(widget: Any = None, *, size: str | None = None) -> int:
    """Return target icon pixel dimension scaled for the display DPI (96 DPI baseline)."""
    preset = _ICON_STATE['size'] if size is None else size
    base = ICON_BASE_SIZES.get(preset, BASE_ICON_SIZE)
    target = widget if widget is not None else getattr(tk, '_default_root', None)
    if target is not None and hasattr(target, 'winfo_fpixels'):
        try:
            dpi = float(target.winfo_fpixels('1i'))
        except (tk.TclError, ValueError, TypeError):
            dpi = 96.0
    else:
        dpi = 96.0
    scale = max(1.0, dpi / 96.0)
    return max(base, int(round(base * scale)))


@lru_cache(maxsize=128)
def _icon_png_bytes(name: str, size: int) -> bytes:
    """Load packaged icon PNG bytes and resize with LANCZOS if needed."""
    icon_resource = resources.files('tobes_ui').joinpath('icons').joinpath(f'{name}.png')
    raw = icon_resource.read_bytes()
    with Image.open(io.BytesIO(raw)) as img:
        if img.size == (size, size):
            return raw
        resized = img.convert('RGBA').resize((size, size), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        resized.save(buf, format='PNG')
        return buf.getvalue()


def _load_icon(name: str, *, widget: Any = None) -> tk.PhotoImage:
    """Load a packaged icon scaled to display DPI as a Tk PhotoImage."""
    size = icon_pixel_size(widget)
    png_bytes = _icon_png_bytes(name, size)
    if widget is not None:
        return tk.PhotoImage(data=png_bytes, master=widget)
    return tk.PhotoImage(data=png_bytes)


def load_app_icon_photos(
    master: Any,
    *,
    name: str = APP_ICON_NAME,
    sizes: Iterable[int] = APP_ICON_SIZES,
    small_name: str | None = None,
    small_max_size: int = APP_ICON_SMALL_MAX_SIZE,
) -> tuple[tk.PhotoImage, ...]:
    """Load multi-resolution RGBA app icon PhotoImages (largest first) for ``master``."""
    resolved_small = (
        APP_ICON_SMALL_NAME
        if small_name is None and name == APP_ICON_NAME
        else small_name
    )
    return tuple(
        tk.PhotoImage(
            data=_icon_png_bytes(
                resolved_small
                if resolved_small is not None and size <= small_max_size
                else name,
                size,
            ),
            master=master,
        )
        for size in sizes
    )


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
        self._icon_name = icon_name
        img = _load_icon(icon_name)
        if img:
            self._image_holder = img  # prevent GC

        super().__init__(parent,
                         image=img,
                         command=self._command,
                         width=0,
                         style='Flat.TButton',
                         takefocus=False)
        ToolTip(self, text=tooltip)

        self._on_change = on_change

    def reload_icon(self) -> None:
        """Reload the button icon at the current display DPI."""
        img = _load_icon(self._icon_name)
        if img is not None:
            self._image_holder = img
            self.configure(image=img)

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

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, parent, icon_name, tooltip, on_change=None,
        default_value=False, *, allow_deselect: bool = True,
    ):
        self._icon_name = icon_name
        self._allow_deselect = bool(allow_deselect)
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
                         width=0)
        ToolTip(self, text=tooltip)

        self._on_change = on_change

    def reload_icon(self) -> None:
        """Reload the toggle button icon at the current display DPI."""
        img = _load_icon(self._icon_name)
        if img is not None:
            self._image_holder = img
            self.configure(image=img)

    def toggle(self):
        """Toggle the button (with on_change cb) unless disabled."""
        if self.disabled:
            return
        if not self._allow_deselect:
            if self._var.get():
                return
            self._var.set(True)
            self._command()
            return
        self._var.set(not self._var.get())
        self._command()

    def set_state(self, state):
        """Set state, do not call on_change."""
        self._var.set(state)

    def _command(self):
        if self.disabled:
            return
        if not self._allow_deselect and not self._var.get():
            self._var.set(True)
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
class ActionSpec:  # pylint: disable=too-many-instance-attributes
    """Declarative specification for a toolbar or history action button."""

    name: str
    icon: str
    tooltip: str
    callback: Callable[..., None]
    shortcuts: tuple[str, ...] = ()
    toggle: bool = False
    default_value: bool = False
    allow_deselect: bool = True


_SHORTCUT_MODIFIERS = {
    'Control': 'Ctrl',
    'Shift': 'Shift',
    'Alt': 'Alt',
}

_SHORTCUT_KEYS = {
    'Escape': 'Esc',
    'Return': 'Enter',
    'Delete': 'Del',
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
    modifiers = [
        _SHORTCUT_MODIFIERS.get(part, part)
        for part in parts[:-1]
        if part not in ('Key', 'KeyPress')
    ]
    if key in _SHORTCUT_KEYS:
        key_label = _SHORTCUT_KEYS[key]
    elif len(key) == 1:
        key_label = key.upper()
    else:
        key_label = key
    return '+'.join([*modifiers, key_label])


def format_shortcuts(shortcuts: Iterable[str]) -> list[str]:
    """Return deduplicated human-readable shortcut labels for ``shortcuts``."""
    return list(dict.fromkeys(_format_shortcut(seq) for seq in shortcuts if seq))


def format_shortcut_tooltip(tooltip: str, shortcuts: Iterable[str]) -> str:
    """Append deduplicated human-readable shortcut hints to ``tooltip``."""
    labels = format_shortcuts(shortcuts)
    if not labels:
        return tooltip
    prefix = 'key' if len(labels) == 1 else 'keys'
    return f'{tooltip}\n({prefix}: {", ".join(labels)})'


class ShortcutRegistry:
    """Central registry preventing duplicate keyboard bindings per Tk widget scope."""

    def __init__(self):
        self._bindings: dict[tuple[int, str], tuple[Any, ActionSpec]] = {}
        self._order: list[tuple[Any, ActionSpec]] = []

    def register(
        self,
        target,
        spec: ActionSpec,
        *,
        handler: Callable[[], Any] | None = None,
        bind: bool = True,
    ) -> None:
        """Register ``spec`` on ``target``, rejecting duplicate sequences in the same scope."""
        target_key = id(target)
        for key in spec.shortcuts:
            if (target_key, key) in self._bindings:
                _, existing = self._bindings[(target_key, key)]
                raise ValueError(
                    f"Duplicate shortcut {key!r} on target {target!r}: "
                    f"already bound to {existing.name!r}, cannot bind {spec.name!r}"
                )

        cb = spec.callback if handler is None else handler

        def _invoke(_event, fn=cb):
            result = fn()
            return 'break' if result is None else result

        for key in spec.shortcuts:
            self._bindings[(target_key, key)] = (target, spec)
            if bind and target is not None:
                target.bind(key, _invoke)
        self._order.append((target, spec))

    def register_many(
        self,
        target,
        specs: Iterable[ActionSpec],
        *,
        bind: bool = True,
    ) -> None:
        """Register every ``ActionSpec`` in ``specs`` against ``target``."""
        for spec in specs:
            self.register(target, spec, bind=bind)

    def sequences_for(self, target) -> set[str]:
        """Return all shortcut sequences registered for ``target``."""
        target_key = id(target)
        return {seq for (tid, seq) in self._bindings if tid == target_key}

    def all_sequences(self) -> set[str]:
        """Return all registered shortcut sequences across all targets."""
        return {seq for (_tid, seq) in self._bindings}

    def entries(self, target=None) -> list[ActionSpec]:
        """Return registered ActionSpecs (all or filtered to ``target``)."""
        if target is None:
            return [spec for _t, spec in self._order]
        return [spec for t, spec in self._order if t is target]


def create_action_widget(
    parent,
    spec: ActionSpec,
    root=None,
    *,
    registry: ShortcutRegistry | None = None,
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
            allow_deselect=spec.allow_deselect,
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
        if registry is not None:
            registry.register(target, spec, handler=shortcut_callback)
        else:
            def _invoke(_event, cb=shortcut_callback):
                result = cb()
                return 'break' if result is None else result

            for key in spec.shortcuts:
                target.bind(key, _invoke)

    return widget


class CollapsiblePanedWindow(tk.PanedWindow):  # pylint: disable=too-many-instance-attributes
    """Paned window that can collapse (hide) first of its panels."""

    _POST_SASH_BINDTAG = 'CollapsiblePanedWindowPostSash'

    def __init__(self, parent, orient="horizontal", max_collapsible_fraction: float | None = None):
        if max_collapsible_fraction is not None and not 0.0 < max_collapsible_fraction < 1.0:
            raise ValueError(
                "max_collapsible_fraction must be between 0 and 1, "
                f"got {max_collapsible_fraction!r}"
            )
        super().__init__(parent, orient=orient, sashrelief=tk.RAISED)
        self._collapsible_panel = None
        self._main_panel = None
        self._last_pos = {}
        self._pending_sash_panel = None
        self._restored_sash: dict[object, int] = {}
        self._dragging_sash = False
        self._max_collapsible_fraction = max_collapsible_fraction
        self._max_size_cb: dict[object, Callable[[], int]] = {}

        if max_collapsible_fraction is not None:
            self.bind('<Configure>', self._on_configure, add='+')
            self.bind('<Map>', self._on_map, add='+')
        if getattr(self, '_w', None) is not None:
            self._attach_post_sash_binding()

    def _on_map(self, _event=None) -> None:
        if self._pending_sash_panel is not None:
            self.after_idle(self._on_configure)

    def _attach_post_sash_binding(self) -> None:
        """Flush idle pane layout right after Tk's ``MarkSash`` press handler.

        ``::tk::panedwindow::MarkSash`` triggers a zero-delta ``sash place`` on
        ``<ButtonPress-1>``, leaving a stretched trailing pane at its requested
        size until idle layout runs. Flushing idletasks immediately after
        ``Panedwindow``'s class binding prevents immediate ``<B1-Motion>``
        events from clamping against the stale unstretched pane width.
        """
        tags = list(self.bindtags())
        if self._POST_SASH_BINDTAG not in tags:
            idx = tags.index('Panedwindow') + 1 if 'Panedwindow' in tags else len(tags)
            tags.insert(idx, self._POST_SASH_BINDTAG)
            self.bindtags(tuple(tags))
        if not self.bind_class(self._POST_SASH_BINDTAG, '<ButtonPress-1>'):
            self.bind_class(
                self._POST_SASH_BINDTAG,
                '<ButtonPress-1>',
                self._on_post_sash_press,
            )
        if not self.bind_class(self._POST_SASH_BINDTAG, '<ButtonRelease-1>'):
            self.bind_class(
                self._POST_SASH_BINDTAG,
                '<ButtonRelease-1>',
                self._on_post_sash_release,
            )

    @staticmethod
    def _on_post_sash_press(event) -> None:
        widget = getattr(event, 'widget', None)
        if not isinstance(widget, CollapsiblePanedWindow):
            return
        try:
            if widget.identify(event.x, event.y):
                widget._dragging_sash = True  # pylint: disable=protected-access
                widget._pending_sash_panel = None  # pylint: disable=protected-access
                widget.update_idletasks()
        except tk.TclError:
            pass

    @staticmethod
    def _on_post_sash_release(event) -> None:
        widget = getattr(event, 'widget', None)
        if (
            not isinstance(widget, CollapsiblePanedWindow)
            or not widget._dragging_sash  # pylint: disable=protected-access
        ):
            return
        widget._dragging_sash = False  # pylint: disable=protected-access
        panel = widget._collapsible_panel  # pylint: disable=protected-access
        if (
            panel is not None
            and widget._main_panel is not None  # pylint: disable=protected-access
            and panel in widget._restored_sash  # pylint: disable=protected-access
            and widget._current_total_size() > 1  # pylint: disable=protected-access
        ):
            try:
                coord = widget.sash_coord(0)
                axis_idx = 0 if widget._is_horizontal() else 1  # pylint: disable=protected-access
                pos = int(coord[axis_idx])
                if pos > 0:
                    widget._restored_sash[panel] = pos  # pylint: disable=protected-access
                    widget._last_pos[panel] = coord  # pylint: disable=protected-access
                    widget._apply_fraction_constraints()  # pylint: disable=protected-access
            except (tk.TclError, IndexError, ValueError, TypeError):
                pass

    def _is_horizontal(self) -> bool:
        return self["orient"] == "horizontal"

    def _sash_metrics(self) -> tuple[int, int]:
        """Return ``(borderwidth, total_frame_overhead)`` for sash bounds math."""
        try:
            bd = int(self.cget('bd'))
            sashwidth = int(self.cget('sashwidth'))
            sashpad = int(self.cget('sashpad'))
            return bd, 2 * bd + sashwidth + 2 * sashpad
        except (AttributeError, tk.TclError, ValueError, TypeError):
            return 0, 0

    def _pane_bounds(self, panel) -> tuple[int, int, int, int] | None:
        """Return ``(bd, coll_min, max_coll, main_min)`` or ``None`` if unconstrained/unmapped."""
        frac = getattr(self, '_max_collapsible_fraction', None)
        if frac is None:
            return None
        horizontal = self._is_horizontal()
        total = self.winfo_width() if horizontal else self.winfo_height()
        if total <= 1:
            return None
        bd, overhead = self._sash_metrics()
        frac_limit = max(1, min(int(total * frac), total - overhead - 1))
        req = panel.winfo_reqwidth() if horizontal else panel.winfo_reqheight()
        coll_min = max(1, min(req, frac_limit))
        cb = getattr(self, '_max_size_cb', {}).get(panel)
        if cb is not None:
            try:
                natural = int(cb())
            except (tk.TclError, ValueError, TypeError):
                natural = frac_limit
            restored = getattr(self, '_restored_sash', {}).get(panel)
            if restored is not None:
                natural = max(natural, restored - bd)
            max_coll = max(coll_min, min(natural, frac_limit))
        else:
            max_coll = frac_limit
        main_min = max(1, total - max_coll - overhead)
        return bd, coll_min, max_coll, main_min

    def _place_collapsible_size(self, target_size: int, bd: int) -> None:
        x, y = self.sash_coord(0)
        pos = bd + target_size
        if self._is_horizontal():
            self.sash_place(0, pos, y)
        else:
            self.sash_place(0, x, pos)

    def _apply_fraction_constraints(self) -> None:
        """Apply dynamic fractional minsizes and clamp sash into ``[coll_min, max_coll]``."""
        if self._main_panel is None or self._collapsible_panel is None:
            return
        bounds = self._pane_bounds(self._collapsible_panel)
        if bounds is None:
            return
        bd, coll_min, max_coll, main_min = bounds
        self.paneconfigure(self._main_panel, minsize=main_min)
        self.paneconfigure(self._collapsible_panel, minsize=coll_min)
        sx, sy = self.sash_coord(0)
        cur_size = (sx if self._is_horizontal() else sy) - bd
        if cur_size > max_coll:
            self._place_collapsible_size(max_coll, bd)
        elif cur_size < coll_min:
            self._place_collapsible_size(coll_min, bd)

    def _current_total_size(self) -> int:
        try:
            return int(self.winfo_width() if self._is_horizontal() else self.winfo_height())
        except (tk.TclError, ValueError, TypeError):
            return 0

    def _panes_laid_out(self, panel) -> bool:
        """Return whether both panes have received real geometry from Tk."""
        if self._main_panel is None:
            return False
        horizontal = self._is_horizontal()
        coll_size = panel.winfo_width() if horizontal else panel.winfo_height()
        main_size = (
            self._main_panel.winfo_width()
            if horizontal
            else self._main_panel.winfo_height()
        )
        return coll_size > 1 and main_size > 1

    def _defer_saved_sash(self, panel) -> None:
        self._pending_sash_panel = panel
        if self.winfo_ismapped():
            self.after_idle(self._on_configure)

    def _apply_saved_sash(self, panel, bounds: tuple[int, int, int, int]) -> None:
        bd, coll_min, max_coll, main_min = bounds
        self.paneconfigure(self._main_panel, minsize=main_min)
        self.paneconfigure(panel, minsize=coll_min)
        self.update_idletasks()
        if panel in self._last_pos:
            self.sash_place(0, *self._last_pos[panel])
            axis_idx = 0 if self._is_horizontal() else 1
            desired_size = int(self._last_pos[panel][axis_idx]) - bd
            self._pending_sash_panel = panel if desired_size > max_coll else None
        else:
            self._pending_sash_panel = None
            self._place_collapsible_size(coll_min, bd)

    def _on_configure(self, _event=None) -> None:
        if getattr(self, '_max_collapsible_fraction', None) is None or self._main_panel is None:
            return
        try:
            if self._collapsible_panel is None:
                self.paneconfigure(self._main_panel, minsize=0)
                return
            if self._pending_sash_panel == self._collapsible_panel:
                bounds = self._pane_bounds(self._collapsible_panel)
                if bounds is not None:
                    if not self._panes_laid_out(self._collapsible_panel):
                        self._defer_saved_sash(self._collapsible_panel)
                        return
                    self._pending_sash_panel = None
                    self._apply_saved_sash(self._collapsible_panel, bounds)
            self._apply_fraction_constraints()
        except tk.TclError:
            pass

    def _after_show_collapsible(self, panel) -> None:
        if panel != self._collapsible_panel or self._main_panel is None:
            return
        try:
            self.update_idletasks()
            bounds = self._pane_bounds(panel)
            if bounds is None:
                self._pending_sash_panel = panel
                return
            if not self._panes_laid_out(panel):
                self._defer_saved_sash(panel)
                return
            self._pending_sash_panel = None
            self._apply_saved_sash(panel, bounds)
            self._apply_fraction_constraints()
        except tk.TclError:
            pass

    def _forget_collapsible(self) -> None:
        """Hide the active collapsible panel while preserving its last sash position."""
        if not self._collapsible_panel:
            return
        was_pending = self._pending_sash_panel == self._collapsible_panel
        self._pending_sash_panel = None
        if self._main_panel and not was_pending and self._current_total_size() > 1:
            self._last_pos[self._collapsible_panel] = self.sash_coord(0)
        self.forget(self._collapsible_panel)
        self._collapsible_panel = None

    def is_collapsible_visible(self, panel) -> bool:
        """Return whether ``panel`` is currently displayed in the collapsible slot."""
        return panel is not None and panel == self._collapsible_panel

    def get_collapsible_sash(self, panel) -> int | None:
        """Return the current or last-saved sash coordinate for ``panel``."""
        if panel is None:
            return None
        axis_idx = 0 if self._is_horizontal() else 1
        if (
            panel == self._collapsible_panel
            and self._main_panel is not None
            and self._pending_sash_panel != panel
            and self._current_total_size() > 1
        ):
            try:
                val = int(self.sash_coord(0)[axis_idx])
                if val > 0:
                    return val
            except (tk.TclError, IndexError, ValueError, TypeError):
                pass
        if panel in self._last_pos:
            val = int(self._last_pos[panel][axis_idx])
            if val > 0:
                return val
        return None

    def set_collapsible_sash(self, panel, pos: int) -> None:
        """Pre-seed or immediately apply a sash position for ``panel``."""
        if panel is None or pos <= 0:
            return
        coord = (int(pos), 0) if self._is_horizontal() else (0, int(pos))
        self._last_pos[panel] = coord
        self._restored_sash[panel] = int(pos)
        if panel == self._collapsible_panel and self._main_panel is not None:
            if self._current_total_size() > 1:
                try:
                    bounds = self._pane_bounds(panel)
                    if bounds is not None:
                        if not self._panes_laid_out(panel):
                            self._defer_saved_sash(panel)
                            return
                        self._apply_saved_sash(panel, bounds)
                        self._apply_fraction_constraints()
                    else:
                        self.sash_place(0, *coord)
                        self._pending_sash_panel = None
                except tk.TclError:
                    pass
            else:
                self._pending_sash_panel = panel

    def set_collapsible(self, panel, *, max_size: Callable[[], int] | None = None):
        """Sets collapsible panel. Replaces old if any."""
        if panel and max_size is not None:
            self._max_size_cb[panel] = max_size

        if panel == self._collapsible_panel:
            return panel  # no-op

        frac = getattr(self, '_max_collapsible_fraction', None)
        self._forget_collapsible()

        if not panel:
            if frac is not None and self._main_panel is not None:
                self.paneconfigure(self._main_panel, minsize=0)
            return panel

        if self._main_panel:
            self.add(panel, before=self._main_panel)
            if frac is None and panel in self._last_pos:
                old_last_pos = self._last_pos[panel]
                self.after_idle(lambda: self.sash_place(0, *old_last_pos))
        else:
            self.add(panel)
        self._collapsible_panel = panel

        if frac is not None and self._main_panel is not None:
            self.after_idle(lambda p=panel: self._after_show_collapsible(p))
        else:
            self.after_idle(lambda: self._set_minsize(panel))

        return panel

    def refresh_collapsible_bounds(self, panel) -> None:
        """Recompute dynamic min/max sash bounds without expanding ``panel``."""
        if panel is None or panel != self._collapsible_panel:
            return
        self.after_idle(self._on_configure)

    def update_collapsible_size(self, panel):
        """Refresh minsize and sash position for the active collapsible panel."""
        if panel is None or panel != self._collapsible_panel:
            return
        self.after_idle(lambda p=panel: self._set_minsize(p, move_sash=True))

    def _set_minsize(self, panel, *, move_sash=False):
        if getattr(self, '_max_collapsible_fraction', None) is not None:
            if panel != self._collapsible_panel:
                return
            try:
                self.update_idletasks()
                self._apply_fraction_constraints()
            except tk.TclError:
                pass
            return

        if move_sash:
            if panel != self._collapsible_panel:
                return
        elif panel not in (self._collapsible_panel, self._main_panel):
            return
        try:
            self.update_idletasks()
            horizontal = self._is_horizontal()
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
        if getattr(self, '_max_collapsible_fraction', None) is not None:
            self.after_idle(self._on_configure)
        else:
            self.after_idle(lambda: self._set_minsize(panel))

        return panel


class CollapsibleFrame(tk.Frame):
    """Frame stacking collapsible panels before a main panel without a movable sash."""

    def __init__(self, parent, orient="vertical"):
        super().__init__(parent)
        if orient not in ("horizontal", "vertical"):
            raise ValueError(f"Unsupported orient: {orient!r}")
        self._orient = orient
        self._panels_order: list = []
        self._visible_panels: list = []
        self._main_panel = None

    def register_collapsible(self, panel) -> None:
        """Register ``panel`` in stacking order without displaying it yet."""
        if panel is not None and panel not in self._panels_order:
            self._panels_order.append(panel)

    def _pack_collapsible(self, panel, *, before=None) -> None:
        pack_opts = (
            {'side': 'top', 'fill': 'x'}
            if self._orient == 'vertical'
            else {'side': 'left', 'fill': 'y'}
        )
        if before is not None:
            pack_opts['before'] = before
        panel.pack(**pack_opts)

    def is_collapsible_visible(self, panel) -> bool:
        """Return whether ``panel`` is currently visible inside this container."""
        return panel in self._visible_panels

    def show_collapsible(self, panel, visible: bool) -> bool:
        """Show or hide ``panel`` while preserving stacking order of all other visible panels."""
        if panel is None:
            return False
        if visible:
            if panel in self._visible_panels:
                return False
            self.register_collapsible(panel)
            self._visible_panels.append(panel)
            self._visible_panels.sort(key=self._panels_order.index)
            idx = self._visible_panels.index(panel)
            before = (
                self._visible_panels[idx + 1]
                if idx + 1 < len(self._visible_panels)
                else self._main_panel
            )
            self._pack_collapsible(panel, before=before)
            return True
        if panel not in self._visible_panels:
            return False
        panel.pack_forget()
        self._visible_panels.remove(panel)
        return True

    def set_collapsible(self, panel):
        """Show ``panel`` exclusively in the collapsible slot, hiding all other panels."""
        if not panel:
            for existing in list(self._visible_panels):
                existing.pack_forget()
            self._visible_panels.clear()
            return panel

        if self._visible_panels == [panel]:
            return panel

        for existing in list(self._visible_panels):
            if existing != panel:
                existing.pack_forget()
                self._visible_panels.remove(existing)

        if panel not in self._visible_panels:
            self.register_collapsible(panel)
            self._visible_panels.append(panel)
            self._visible_panels.sort(key=self._panels_order.index)
            self._pack_collapsible(panel, before=self._main_panel)
        return panel

    def update_collapsible_size(self, panel):
        """Refresh layout when any visible collapsible panel changes requested size."""
        if panel is None or panel not in self._visible_panels:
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
        for visible_panel in self._visible_panels:
            self._pack_collapsible(visible_panel, before=self._main_panel)
        return panel


# ---------------------------------------------------------------------------
#
# Specific classes
#
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GraphTypeSpec:
    """Declarative metadata for a graph type toolbar button and shortcut."""

    name: str
    icon: str
    tooltip: str
    shortcuts: tuple[str, ...]
    graph_key: GraphType

    @property
    def button_name(self) -> str:
        """Return the canonical toolbar widget key for this graph type."""
        return f'graph_type_{self.graph_key.name.lower()}'


GRAPH_TYPE_SPECS: tuple[GraphTypeSpec, ...] = (
    GraphTypeSpec('Line graph', 'line_graph', 'Line graph', ('<Control-Key-1>',), GraphType.LINE),
    GraphTypeSpec(
        'Spectrum', 'spectrum_graph', 'Spectrum graph', ('<Control-Key-2>',), GraphType.SPECTRUM
    ),
    GraphTypeSpec(
        'CIE1931',
        'cie1931_graph',
        'CIE1931 locus graph',
        ('<Control-Key-3>',),
        GraphType.CIE1931,
    ),
    GraphTypeSpec(
        'CIE1960UCS',
        'cie1960ucs_graph',
        'CIE1960UCS locus graph',
        ('<Control-Key-6>',),
        GraphType.CIE1960UCS,
    ),
    GraphTypeSpec(
        'CIE1976UCS',
        'cie1976ucs_graph',
        'CIE1976UCS locus graph',
        ('<Control-Key-7>',),
        GraphType.CIE1976UCS,
    ),
    GraphTypeSpec('TM30', 'tm30_graph', 'TM30 graph', ('<Control-Key-8>',), GraphType.TM30),
    GraphTypeSpec('CES', 'ces_graph', 'CES color chart', (), GraphType.CES),
    GraphTypeSpec('CRI', 'cri_graph', 'CRI graph', ('<Control-Key-4>',), GraphType.CRI),
    GraphTypeSpec(
        'Overlay',
        'overlay_graph',
        'Overlay graph',
        ('<Control-Key-9>', '<F11>'),
        GraphType.OVERLAY,
    ),
)
