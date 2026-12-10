"""Panel with Y axis controls."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel, ClampedSpinbox
from tobes_ui.tooltip import ToolTip


class YAxisControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Control for Y-axis display mode."""

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        self._ylim_fetcher = kwargs.pop('ylim_fetcher', None)
        if not callable(self._ylim_fetcher):
            self._ylim_fetcher = None
        super().__init__(parent, text='Y-Axis', **kwargs)

    def _setup_gui(self):
        """Setup GUI elements for the control."""
        self._mode = tk.StringVar(value=self._data.get('mode', 'auto'))

        # --- Widgets ---
        auto_radio = ttk.Radiobutton(self, text="Auto", variable=self._mode,
                                    value='auto')
        ToolTip(auto_radio, "Use automatic range for Y axis")
        fixed_radio = ttk.Radiobutton(self, text="Fixed:", variable=self._mode, value='fixed')
        ToolTip(fixed_radio, "Use fixed min..max for Y axis")
        global_radio = ttk.Radiobutton(self, text="Global", variable=self._mode,
                                          value='global')
        ToolTip(global_radio,
                "Use global min..max range for Y axis\n(all visible spectra considered)")

        if self._ylim_fetcher is not None:
            to_fixed_label = ttk.Label(self, text="(→ Fixed)", anchor="center")
            to_fixed_label.bind("<Button-1>", self._on_to_fixed_click)
            ToolTip(to_fixed_label, "Copy auto range min/max to fixed range")

        fixed_widgets_frame = ttk.Frame(self)
        initial_min = self._data.get('min', 0.0)
        self._fixed_min_spinbox = ClampedSpinbox(fixed_widgets_frame, min_val=0.0, max_val=65535.0,
                                                 initial=initial_min, allow_float=True,
                                                 on_change=self._change_cb)
        initial_max = self._data.get('max', 65535.0)
        self._fixed_max_spinbox = ClampedSpinbox(fixed_widgets_frame, min_val=0.0, max_val=65535.0,
                                                 initial=initial_max, allow_float=True,
                                                 on_change=self._change_cb)
        self._fixed_min_spinbox.max_val = lambda: min(self._fixed_max_spinbox.get(), 65535.0) - 1
        self._fixed_max_spinbox.min_val = lambda: max(self._fixed_min_spinbox.get(), 0.0) + 1
        self._fixed_min_spinbox.grid(row=0, column=0, sticky="w")
        ToolTip(self._fixed_min_spinbox, "Min for Y axis (for first pixel)")

        ttk.Label(fixed_widgets_frame, text="..").grid(row=0, column=1, sticky="w", padx=2)

        self._fixed_max_spinbox.grid(row=0, column=2, sticky="w")
        ToolTip(self._fixed_max_spinbox, "Max for Y axis (for last pixel)")

        # --- Layout ---
        if self._ylim_fetcher is None:
            auto_radio.grid(row=0, column=0, sticky='w', padx=5, pady=2, columnspan=2)
        else:
            auto_radio.grid(row=0, column=0, sticky='w', padx=5, pady=2)
            to_fixed_label.grid(row=0, column=1, sticky='nsew', padx=5, pady=2)
        fixed_radio.grid(row=1, column=0, sticky='w', padx=5, pady=2)
        fixed_widgets_frame.grid(row=1, column=1, sticky='w', padx=5, pady=2)
        global_radio.grid(row=2, column=0, sticky='w', padx=5, pady=2, columnspan=2)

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

    def _on_to_fixed_click(self, _event):
        if self._ylim_fetcher is not None:
            try:
                self._suppress_on_change = True
                self._mode.set('fixed')
                ylim = self._ylim_fetcher()
                if ylim is not None:
                    self._fixed_min_spinbox.set(ylim[0])
                    self._fixed_max_spinbox.set(ylim[1])
            finally:
                self._suppress_on_change = False
                self._change_cb()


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
