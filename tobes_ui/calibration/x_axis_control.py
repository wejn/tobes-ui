"""Panel with X axis controls."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.common import classproperty
from tobes_ui.controls.common import ControlPanel, ClampedSpinbox
from tobes_ui.tooltip import ToolTip


class XAxisControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Control for X-axis display mode."""

    DEFAULT_MODE = 'init'
    ABSOLUTE_LIMITS = (1.0, 2500.0)

    @classproperty
    def default_data(cls):  # pylint: disable=no-self-argument
        """Default data, if none passed in."""
        return {'mode': cls.DEFAULT_MODE}

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        self._new_radio = None
        super().__init__(parent, text='X-Axis', **kwargs)

    def _setup_gui(self):
        """Setup GUI elements for the control."""
        self._mode = tk.StringVar(value=self._data.get('mode', self.DEFAULT_MODE))

        # --- Widgets ---
        old_radio = ttk.Radiobutton(self, text="Initial calibration", variable=self._mode,
                                    value='init')
        ToolTip(old_radio, "Use initial calibration for X axis")
        self._new_radio = ttk.Radiobutton(self, text="New calibration", variable=self._mode,
                                          value='new', state='disabled')
        ToolTip(self._new_radio, "Use new (currently setup) calibration for X axis")
        fixed_radio = ttk.Radiobutton(self, text="Fixed:", variable=self._mode, value='fixed')
        ToolTip(fixed_radio, "Use fixed min..max for X axis")

        fixed_widgets_frame = ttk.Frame(self)
        initial_min = self._data.get('min', self.ABSOLUTE_LIMITS[0])
        self._fixed_min_spinbox = ClampedSpinbox(fixed_widgets_frame,
                                                 min_val=self.ABSOLUTE_LIMITS[0],
                                                 max_val=self.ABSOLUTE_LIMITS[1],
                                                 initial=initial_min,
                                                 allow_float=True,
                                                 on_change=self._change_cb)
        initial_max = self._data.get('max', self.ABSOLUTE_LIMITS[1])
        self._fixed_max_spinbox = ClampedSpinbox(fixed_widgets_frame,
                                                 min_val=self.ABSOLUTE_LIMITS[0],
                                                 max_val=self.ABSOLUTE_LIMITS[1],
                                                 initial=initial_max,
                                                 allow_float=True,
                                                 on_change=self._change_cb)
        self._fixed_min_spinbox.max_val = lambda: min(self._fixed_max_spinbox.get(),
                                                      self.ABSOLUTE_LIMITS[1]) - 10
        self._fixed_max_spinbox.min_val = lambda: max(self._fixed_min_spinbox.get(),
                                                      self.ABSOLUTE_LIMITS[0]) + 10
        self._fixed_min_spinbox.grid(row=0, column=0, sticky="w")
        ToolTip(self._fixed_min_spinbox, "Min for X axis (for first pixel)")

        ttk.Label(fixed_widgets_frame, text="..").grid(row=0, column=1, sticky="w", padx=2)

        self._fixed_max_spinbox.grid(row=0, column=2, sticky="w")
        ToolTip(self._fixed_max_spinbox, "Max for X axis (for last pixel)")

        # --- Layout ---
        old_radio.grid(row=0, column=0, sticky='w', padx=5, pady=2, columnspan=2)
        self._new_radio.grid(row=1, column=0, sticky='w', padx=5, pady=2, columnspan=2)
        fixed_radio.grid(row=2, column=0, sticky='w', padx=5, pady=2)
        fixed_widgets_frame.grid(row=2, column=1, sticky='w', padx=5, pady=2)

        self.columnconfigure(1, weight=1)

        # --- Enable/disable logic ---
        def _toggle_enabled_state(*_args):
            is_fixed = self._mode.get() == 'fixed'
            for spinbox_frame in [self._fixed_min_spinbox, self._fixed_max_spinbox]:
                for child in spinbox_frame.winfo_children():
                    try:
                        child.config(state=tk.NORMAL if is_fixed else tk.DISABLED)
                    except tk.TclError:
                        pass
            self._change_cb()
        self._mode.trace_add('write', _toggle_enabled_state)

        self._suppress_on_change = False
        _toggle_enabled_state()  # Set initial state & trigger first callback

    def new_enabled(self, enabled):
        """Callback to set whether the new is enabled (selectable) or not."""
        if enabled:
            self._new_radio.config(state='normal')
        else:
            self._new_radio.config(state='disabled')
            if self._mode.get() == 'new':
                self._mode.set('init')

    def _change_cb(self, *_args):
        """Callback for when any control value changes."""
        if self._suppress_on_change:
            return
        if self.on_change:
            mode = self._mode.get()
            if mode == 'fixed':
                self._data = {
                        'mode': 'fixed',
                        'min': self._fixed_min_spinbox.get(),
                        'max': self._fixed_max_spinbox.get(),
                }
            else:
                self._data = {
                        'mode': mode,
                }
            self.on_change(self._data)
