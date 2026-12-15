"""Common UI elements for the controls."""

import abc
import copy
import inspect
import re

import tkinter as tk
from tkinter import ttk

_FLOAT_PARTIAL_RE = re.compile(r'^[+-]?((\d+\.?\d*|\.\d+)([eE][+-]?\d*)?|\.?)$')


class ClampedSpinbox(ttk.Frame):  # pylint: disable=too-many-ancestors,too-many-instance-attributes
    """Spinbox that holds a number clamped to min_val, max_val range (inclusive)."""

    def __init__(self, parent, **kwargs):
        self._min_val = kwargs.pop('min_val', 0)
        self._max_val = kwargs.pop('max_val', 10)
        self._allow_float = kwargs.pop('allow_float', False)
        self._on_change = kwargs.pop('on_change', None)
        self._increment = kwargs.pop('increment', 1)

        initial = kwargs.pop('initial', None)
        label_text = kwargs.pop('label_text', "")
        width = kwargs.pop('width', None)

        super().__init__(parent, **kwargs)

        init_val = initial if initial is not None else self.min_val
        self._value_var = tk.StringVar(value=self._format_value(init_val))
        self._last_valid = self._value_var.get()
        self._last_emitted = None
        self._disabled = False

        ttk.Label(self, text=label_text).grid(row=0, column=0, sticky="w")

        spin_width = (
            width if width is not None
            else max(len(str(self.min_val)), len(str(self.max_val)))
        )

        self._spinbox = ttk.Spinbox(
            self,
            from_=self.min_val,
            to=self.max_val,
            textvariable=self._value_var,
            validate="key",
            validatecommand=(self.register(self._validate), "%P"),
            width=spin_width,
            command=self._apply_value,
            increment=self.increment
        )
        self._spinbox.grid(row=0, column=1, sticky="e", padx=(5, 0))

        self._spinbox.bind("<Enter>", lambda _e: self.sync_config())
        self._spinbox.bind("<FocusIn>", lambda _e: self.sync_config())
        self._spinbox.bind("<FocusOut>", lambda _e: self._apply_value())
        self._spinbox.bind("<Return>", lambda _e: self._apply_value(lose_focus=True))

        self.grid_columnconfigure(0, weight=1)

    @property
    def min_val(self):
        """Minimal value of the spinbox."""
        return self._min_val() if callable(self._min_val) else self._min_val

    @min_val.setter
    def min_val(self, val):
        self._min_val = val

    @property
    def max_val(self):
        """Maximal value of the spinbox."""
        return self._max_val() if callable(self._max_val) else self._max_val

    @max_val.setter
    def max_val(self, val):
        self._max_val = val

    @property
    def increment(self):
        """Step increment of the spinbox."""
        return self._increment() if callable(self._increment) else self._increment

    @increment.setter
    def increment(self, val):
        self._increment = val

    def sync_config(self):
        """Sync dynamic min_val, max_val, and increment onto the underlying spinbox."""
        self._spinbox.config(from_=self.min_val, to=self.max_val, increment=self.increment)

    def _format_value(self, value) -> str:
        """Format numeric value compactly for display in the spinbox."""
        if self._allow_float:
            fval = float(value)
            if fval == 0.0:
                fval = 0.0  # avoid '-0'
            return f"{fval:.6g}"
        return str(int(value))

    @property
    def disabled(self):
        """Is the spinbox disabled?"""
        return self._disabled

    @disabled.setter
    def disabled(self, val):
        if val:
            self._spinbox.config(state="disabled")
            self._disabled = True
        else:
            self._spinbox.config(state="normal")
            self._disabled = False

    @property
    def on_change(self):
        "Getter for on_change."""
        return self._on_change

    @on_change.setter
    def on_change(self, proc):
        "Setter for on_change."""
        self._on_change = proc

    def _validate(self, new_value):
        """Per-keystroke validation - allow valid partial numeric input."""
        if new_value in ("", "-"):
            return True
        if self._allow_float:
            return bool(_FLOAT_PARTIAL_RE.match(new_value))
        return new_value.lstrip("-").isdigit()

    def _apply_value(self, lose_focus=False):
        """Apply and clamp value, trigger on_change."""
        if lose_focus:
            self.focus()
        self.sync_config()

        try:
            if self._allow_float:
                value = float(self._value_var.get())
            else:
                value = int(self._value_var.get())
            value = max(self.min_val, min(self.max_val, value))
            value_str = self._format_value(value)
        except (ValueError, TypeError):
            value_str = self._last_valid
            if value_str is None or value_str == '':
                value_str = '0'

        self._value_var.set(value_str)
        self._last_valid = value_str
        self._spinbox.selection_clear()
        self._spinbox.icursor(tk.END)

        self._change_cb()
        self.sync_config()

    def _change_cb(self, *args):
        """Change callback, to be executed when spinbox changes."""
        if self._on_change:
            value = self.get()
            if self._last_emitted is None or self._last_emitted != value:
                self._last_emitted = value
                self._on_change(value)

    def get(self):
        """Return current numeric value."""
        try:
            if self._allow_float:
                return float(self._value_var.get())
            return int(self._value_var.get())
        except ValueError:
            return float(self.min_val) if self._allow_float else self.min_val

    def set(self, value):
        """Set value programmatically (clamped)."""
        self.sync_config()
        value = float(value) if self._allow_float else int(value)
        value = max(self.min_val, min(self.max_val, value))
        value_str = self._format_value(value)
        self._value_var.set(value_str)
        self._last_valid = value_str
        self._change_cb()
        self.sync_config()

    def spinbox(self):
        """Get the underlying spinbox. Used (mainly?) for focus."""
        return self._spinbox


class ControlPanel(ttk.LabelFrame, abc.ABC):  # pylint: disable=too-many-ancestors
    """Control panel template."""

    DEFAULT_DATA: dict | None = None

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if not inspect.isabstract(cls) and cls.DEFAULT_DATA is None:
            raise TypeError(f"{cls.__name__} must define DEFAULT_DATA")

    def __init__(self, parent, text=None, on_change=None, **kwargs):
        data = kwargs.pop('data', None)
        self._data = (
            copy.deepcopy(dict(self.__class__.DEFAULT_DATA))
            if data is None
            else copy.deepcopy(dict(data))
        )
        self._suppress_on_change = True
        super().__init__(parent, text=text or f'{self.__class__.__name__}', pad=5, **kwargs)

        self.on_change = on_change
        self._setup_gui()
        self._update_enabled_state()
        self._data = self._build_data()
        self._suppress_on_change = False

    @abc.abstractmethod
    def _setup_gui(self):
        """Setup GUI elements for the control."""

    def _update_enabled_state(self):
        """Sync child widget enabled/disabled states to current control values."""

    def _on_mode_change(self, *_args):
        """Update enabled widget states and emit change callback."""
        self._update_enabled_state()
        self._change_cb()

    def _build_data(self):
        """Read current widget values into a state dict."""
        return self._data

    def _change_cb(self, *_args):
        """Callback for when any control value changes."""
        if self._suppress_on_change:
            return
        self._data = self._build_data()
        if self.on_change:
            self.on_change(self._data)

    @staticmethod
    def _set_widgets_enabled(widgets, enabled: bool):
        """Enable or disable all child widgets inside the given container widgets."""
        state = tk.NORMAL if enabled else tk.DISABLED
        for widget in widgets:
            for child in widget.winfo_children():
                try:
                    child.config(state=state)
                except tk.TclError:
                    pass

    @property
    def on_change(self):
        """Get on_change callback."""
        return self._on_change

    @on_change.setter
    def on_change(self, proc):
        """Set on_change callback."""
        self._on_change = proc

    @property
    def controls_state(self):
        """Getter for the state that on_change emits."""
        return self._data
