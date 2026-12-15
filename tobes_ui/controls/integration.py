"""Panel with integration controls."""

import math
import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel, ClampedSpinbox
from tobes_ui.tooltip import ToolTip

# pylint: disable=too-many-instance-attributes


class IntegrationControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Integration time control."""

    DEFAULT_MODE = 'auto'
    INITIAL_AUTO = (1, 1000)
    INITIAL_MANUAL = 100
    DEFAULT_LIMITS_MS = (0.1, 65535.0)
    DEFAULT_DATA = {
        'mode': DEFAULT_MODE,
        'min': INITIAL_AUTO[0],
        'max': INITIAL_AUTO[1],
    }

    def __init__(self, parent, disabled_minmax=False, exposure_limits=None, **kwargs):
        self._disabled_minmax = disabled_minmax
        if exposure_limits is None or exposure_limits[0] > exposure_limits[1]:
            self._exposure_limits = self.DEFAULT_LIMITS_MS
        else:
            self._exposure_limits = (float(exposure_limits[0]), float(exposure_limits[1]))
        self._suppress_on_change = True
        super().__init__(parent, text='Integration', **kwargs)

    def _step_for(self, spinbox_getter) -> float:
        """Use 0.1 ms increments below 1 ms when sub-ms exposures are supported."""
        if self._exposure_limits[0] < 1.0 and spinbox_getter() < 1.0:
            return 0.1
        return 1.0

    def _setup_gui(self):
        """Setup GUI elements for the control."""
        self._mode = tk.StringVar(value=self._data.get('mode', self.DEFAULT_MODE))
        self._integration_time_var = tk.StringVar(value='n/a')
        min_ms, max_ms = self._exposure_limits

        # --- Widgets ---
        auto_radio = ttk.Radiobutton(self, text="Auto", variable=self._mode, value='auto')
        ToolTip(auto_radio, "Automatically determine integration period (within bounds)")
        manual_radio = ttk.Radiobutton(self, text="Manual", variable=self._mode, value='manual')
        ToolTip(manual_radio, "Manually set integration period")

        init_min = max(min_ms, min(max_ms, float(self._data.get('min', self.INITIAL_AUTO[0]))))
        init_max = max(init_min, min(max_ms, float(self._data.get('max', self.INITIAL_AUTO[1]))))
        init_manual = max(min_ms, min(max_ms, float(self._data.get('value', self.INITIAL_MANUAL))))

        auto_widgets_frame = ttk.Frame(self)
        self._auto_min_spinbox = ClampedSpinbox(auto_widgets_frame,
                                                min_val=min_ms,
                                                max_val=max_ms,
                                                allow_float=True,
                                                increment=1.0,
                                                initial=init_min,
                                                on_change=self._change_cb)
        self._auto_max_spinbox = ClampedSpinbox(auto_widgets_frame,
                                                min_val=min_ms,
                                                max_val=max_ms,
                                                allow_float=True,
                                                increment=1.0,
                                                initial=init_max,
                                                on_change=self._change_cb)
        self._auto_min_spinbox.max_val = lambda: min(self._auto_max_spinbox.get(), max_ms)
        self._auto_max_spinbox.min_val = lambda: max(self._auto_min_spinbox.get(), min_ms)
        self._auto_min_spinbox.increment = lambda: self._step_for(self._auto_min_spinbox.get)
        self._auto_max_spinbox.increment = lambda: self._step_for(self._auto_max_spinbox.get)

        self._auto_min_spinbox.grid(row=0, column=0, sticky="w")
        ToolTip(self._auto_min_spinbox, "Min integration period [ms]")

        ttk.Label(auto_widgets_frame, text="..").grid(row=0, column=1, sticky="w", padx=2)

        self._auto_max_spinbox.grid(row=0, column=2, sticky="w")
        ToolTip(self._auto_max_spinbox, "Max integration period [ms]")

        manual_widgets_frame = ttk.Frame(self)
        self._manual_value_spinbox = ClampedSpinbox(manual_widgets_frame,
                                                    min_val=min_ms,
                                                    max_val=max_ms,
                                                    allow_float=True,
                                                    increment=1.0,
                                                    initial=init_manual,
                                                    on_change=self._change_cb)
        self._manual_value_spinbox.increment = lambda: self._step_for(
            self._manual_value_spinbox.get
        )
        self._manual_value_spinbox.grid(row=0, column=0, sticky="w")
        ToolTip(self._manual_value_spinbox, "Integration period [ms]")

        self._integration_time_label = ttk.Label(manual_widgets_frame,
                                                 textvariable=self._integration_time_var)
        self._integration_time_label.grid(row=0, column=1, sticky="e", padx=(5, 0))
        ToolTip(self._integration_time_label,
                "Current integration period [ms].\nClick to copy to manual.")
        self._integration_time_label.bind("<Button-1>", self._on_integration_time_click)

        # --- Layout ---
        auto_radio.grid(row=0, column=0, sticky='w', padx=5, pady=2)
        auto_widgets_frame.grid(row=0, column=1, sticky='w', padx=5, pady=2)
        manual_radio.grid(row=1, column=0, sticky='w', padx=5, pady=2)
        manual_widgets_frame.grid(row=1, column=1, sticky='we', padx=5, pady=2)
        manual_widgets_frame.grid_columnconfigure(1, weight=1)

        self._mode.trace_add('write', self._on_mode_change)

    def _update_enabled_state(self):
        is_auto = self._mode.get() == 'auto'
        self._set_widgets_enabled(
            (self._auto_min_spinbox, self._auto_max_spinbox),
            is_auto and not self._disabled_minmax,
        )
        self._set_widgets_enabled((self._manual_value_spinbox,), not is_auto)

    def _build_data(self):
        """Read current widget values into a state dict."""
        mode = self._mode.get()
        if mode == 'auto':
            return {
                'mode': 'auto',
                'min': self._auto_min_spinbox.get(),
                'max': self._auto_max_spinbox.get(),
            }
        return {
            'mode': 'manual',
            'value': self._manual_value_spinbox.get(),
        }

    @property
    def integration_time(self) -> float:
        """Getter for current integration time."""
        return float(self._integration_time_var.get())

    @integration_time.setter
    def integration_time(self, value: float | None):
        """Setter for current integration time."""
        if value is None:
            self._integration_time_var.set('n/a')
            return
        fval = float(value)
        if fval == 0.0:
            fval = 0.0  # avoid '-0'
        self._integration_time_var.set(f'{fval:.6g}')

    def _on_integration_time_click(self, _event):
        """Handle click on current integration time label."""
        try:
            current_time = float(self._integration_time_var.get())
        except ValueError:
            return
        if not math.isfinite(current_time):
            return
        try:
            self._suppress_on_change = True
            self._mode.set('manual')
            self._manual_value_spinbox.set(current_time)
        finally:
            self._suppress_on_change = False
            self._change_cb()
