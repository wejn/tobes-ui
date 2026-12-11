"""Panel with integration controls."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel, ClampedSpinbox, classproperty
from tobes_ui.tooltip import ToolTip

# pylint: disable=too-many-instance-attributes


class IntegrationControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Integration time control."""

    DEFAULT_MODE = 'auto'
    INITIAL_AUTO = (1, 1000)
    INITIAL_MANUAL = 100

    @classproperty
    def default_data(cls):  # pylint: disable=no-self-argument
        """Default data, if none passed in."""
        return {
                'mode': cls.DEFAULT_MODE,
                'min': cls.INITIAL_AUTO[0],
                'max': cls.INITIAL_AUTO[1],
        }

    def __init__(self, parent, disabled_minmax=False, **kwargs):
        self._disabled_minmax = disabled_minmax
        self._suppress_on_change = True
        super().__init__(parent, text='Integration', **kwargs)

    def _setup_gui(self):
        """Setup GUI elements for the control."""
        self._mode = tk.StringVar(value=self._data.get('mode', self.DEFAULT_MODE))
        self._integration_time_var = tk.StringVar(value='n/a')

        # --- Widgets ---
        auto_radio = ttk.Radiobutton(self, text="Auto", variable=self._mode, value='auto')
        ToolTip(auto_radio, "Automatically determine integration period (within bounds)")
        manual_radio = ttk.Radiobutton(self, text="Manual", variable=self._mode, value='manual')
        ToolTip(manual_radio, "Manually set integration period")

        auto_widgets_frame = ttk.Frame(self)
        self._auto_min_spinbox = ClampedSpinbox(auto_widgets_frame,
                                                min_val=1,
                                                max_val=65535,
                                                initial=self._data.get('min', self.INITIAL_AUTO[0]),
                                                on_change=self._change_cb)
        self._auto_max_spinbox = ClampedSpinbox(auto_widgets_frame,
                                                min_val=1,
                                                max_val=65535,
                                                initial=self._data.get('max', self.INITIAL_AUTO[1]),
                                                on_change=self._change_cb)
        self._auto_min_spinbox.max_val = lambda: min(self._auto_max_spinbox.get(), 65535)
        self._auto_max_spinbox.min_val = lambda: max(self._auto_min_spinbox.get(), 1)

        self._auto_min_spinbox.grid(row=0, column=0, sticky="w")
        ToolTip(self._auto_min_spinbox, "Min integration period [ms]")

        ttk.Label(auto_widgets_frame, text="..").grid(row=0, column=1, sticky="w", padx=2)

        self._auto_max_spinbox.grid(row=0, column=2, sticky="w")
        ToolTip(self._auto_max_spinbox, "Max integration period [ms]")

        manual_widgets_frame = ttk.Frame(self)
        self._manual_value_spinbox = ClampedSpinbox(manual_widgets_frame,
                                                    min_val=1,
                                                    max_val=65535,
                                                    initial=self._data.get('value',
                                                                           self.INITIAL_MANUAL),
                                                    on_change=self._change_cb)
        self._manual_value_spinbox.grid(row=0, column=0, sticky="w")
        ToolTip(self._manual_value_spinbox, "Integration period [ms]")

        self._integration_time_label = ttk.Label(manual_widgets_frame,
                                                 textvariable=self._integration_time_var)
        self._integration_time_label.grid(row=0, column=1, sticky="e", padx=(5,0))
        ToolTip(self._integration_time_label,
                "Current integration period [ms].\nClick to copy to manual.")
        self._integration_time_label.bind("<Button-1>", self._on_integration_time_click)

        # --- Layout ---
        auto_radio.grid(row=0, column=0, sticky='w', padx=5, pady=2)
        auto_widgets_frame.grid(row=0, column=1, sticky='w', padx=5, pady=2)
        manual_radio.grid(row=1, column=0, sticky='w', padx=5, pady=2)
        manual_widgets_frame.grid(row=1, column=1, sticky='we', padx=5, pady=2)
        manual_widgets_frame.grid_columnconfigure(1, weight=1)

        # --- Enable/disable logic ---
        def _toggle_enabled_state(*_args):
            is_auto = self._mode.get() == 'auto'
            minmax_disabled = self._mode.get() != 'auto' or self._disabled_minmax
            for spinbox_frame in [self._auto_min_spinbox, self._auto_max_spinbox]:
                for child in spinbox_frame.winfo_children():
                    try:
                        child.config(state=tk.DISABLED if minmax_disabled else tk.NORMAL)
                    except tk.TclError:
                        pass
            for child in self._manual_value_spinbox.winfo_children():
                try:
                    child.config(state=tk.DISABLED if is_auto else tk.NORMAL)
                except tk.TclError:
                    pass
            self._change_cb()
        self._mode.trace_add('write', _toggle_enabled_state)

        self._suppress_on_change = False
        _toggle_enabled_state()  # Set initial state & trigger first callback

    @property
    def integration_time(self) -> int:
        """Getter for current integration time."""
        return int(self._integration_time_var.get())

    @integration_time.setter
    def integration_time(self, value: int):
        """Setter for current integration time."""
        self._integration_time_var.set(str(int(value)))

    def _on_integration_time_click(self, _event):
        """Handle click on current integration time label."""
        current_time_str = self._integration_time_var.get()
        if current_time_str.isdigit():
            current_time = int(current_time_str)
            try:
                self._suppress_on_change = True
                self._mode.set('manual')
                self._manual_value_spinbox.set(current_time)
            finally:
                self._suppress_on_change = False
                self._change_cb()


    def _change_cb(self, *_args):
        """Callback for when any control value changes."""
        if self._suppress_on_change:
            return
        if self.on_change:
            mode = self._mode.get()
            if mode == 'auto':
                self._data = {
                        'mode': 'auto',
                        'min': self._auto_min_spinbox.get(),
                        'max': self._auto_max_spinbox.get(),
                }
            else:
                self._data = {
                        'mode': 'manual',
                        'value': self._manual_value_spinbox.get(),
                }
            self.on_change(self._data)
