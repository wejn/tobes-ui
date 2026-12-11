"""Common UI elements for the controls."""

import abc

import tkinter as tk
from tkinter import ttk

from tobes_ui.common import classproperty


class ClampedSpinbox(ttk.Frame):  # pylint: disable=too-many-ancestors,too-many-instance-attributes
    """Spinbox that holds a number clamped to min_val, max_val range (inclusive)."""

    def __init__(self, parent, **kwargs):
        self._min_val = kwargs.pop('min_val', 0)
        self._max_val = kwargs.pop('max_val', 10)
        self._allow_float = kwargs.pop('allow_float', False)
        self._on_change = kwargs.pop('on_change', None)

        initial = kwargs.pop('initial', None)
        increment = kwargs.pop('increment', 1)
        label_text = kwargs.pop('label_text', "")

        super().__init__(parent, **kwargs)

        self._value_var = tk.StringVar(value=str(initial if initial is not None else self.min_val))
        self._last_valid = self._value_var.get()
        self._last_emitted = None
        self._disabled = False

        ttk.Label(self, text=label_text).grid(row=0, column=0, sticky="w")

        self._spinbox = ttk.Spinbox(
            self,
            from_=self.min_val,
            to=self.max_val,
            textvariable=self._value_var,
            validate="key",
            validatecommand=(self.register(self._validate), "%P"),
            width=max(len(str(self.min_val)), len(str(self.max_val))),
            command=self._apply_value,
            increment=increment
        )
        self._spinbox.grid(row=0, column=1, sticky="e", padx=(5, 0))

        self._spinbox.bind("<FocusOut>", lambda e: self._apply_value())
        self._spinbox.bind("<Return>", lambda e: self._apply_value(lose_focus=True))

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
        """Per-keystroke validation - allow any numeric input."""
        if new_value in ("", "-"):
            return True
        if self._allow_float:
            try:
                float(new_value)
                return True
            except ValueError:
                return False
        else:
            return new_value.lstrip("-").isdigit()

    def _apply_value(self, lose_focus=False):
        """Apply and clamp value, trigger on_change."""
        if lose_focus:
            self.focus()
        self._spinbox.config(from_=self.min_val, to=self.max_val)

        try:
            if self._allow_float:
                value = float(self._value_var.get())
            else:
                value = int(self._value_var.get())
            value = max(self.min_val, min(self.max_val, value))
            value_str = str(value)
        except (ValueError, TypeError):
            value_str = self._last_valid
            if value_str is None or value_str == '':
                value_str = '0'
            value = float(value_str) if self._allow_float else int(value_str)

        self._value_var.set(value_str)
        self._last_valid = value_str
        self._spinbox.selection_clear()
        self._spinbox.icursor(tk.END)

        self._change_cb()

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
        self._spinbox.config(from_=self.min_val, to=self.max_val)
        value = float(value) if self._allow_float else int(value)
        value = max(self.min_val, min(self.max_val, value))
        value_str = str(value)
        self._value_var.set(value_str)
        self._last_valid = value_str
        self._change_cb()

    def spinbox(self):
        """Get the underlying spinbox. Used (mainly?) for focus."""
        return self._spinbox


class ControlPanel(ttk.LabelFrame, abc.ABC):  # pylint: disable=too-many-ancestors
    """Control panel template."""

    @classproperty
    @abc.abstractmethod
    def default_data(cls):  # pylint: disable=no-self-argument
        """Default data, if none passed in."""

    def __init__(self, parent, text=None, on_change=None, **kwargs):
        self._data = kwargs.pop('data', self.__class__.default_data)
        super().__init__(parent, text=text or f'{self.__class__.__name__}', pad=5, **kwargs)

        self.on_change = on_change
        self._setup_gui()

    @abc.abstractmethod
    def _setup_gui(self):
        """Setup GUI elements for the control."""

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
