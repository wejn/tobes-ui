"""Panel with capture controls."""

# Technically not "Calibration" CP.

import tkinter as tk
from tkinter import ttk

from tobes_ui.calibration.common import (CalibrationControlPanel, ClampedSpinbox, ToolTip)


class CaptureControl(CalibrationControlPanel):  # pylint: disable=too-many-ancestors
    """Control for capture control."""

    def __init__(self, parent, initial_data=None, **kwargs):
        self._initial_data = initial_data if initial_data is not None else {}
        super().__init__(parent, text='Capture', **kwargs)

    def _setup_gui(self):
        """Setup GUI elements for the control."""
        self._initialized = False

        # --- Variables ---
        self._correct_dark = tk.BooleanVar(value=self._initial_data.get('correct_dark_counts', False))
        #self._correct_dark.trace_add('write', self._change_cb)
        self._correct_nonl = tk.BooleanVar(value=self._initial_data.get('correct_nonlinearity', False))
        #self._correct_nonl.trace_add('write', self._change_cb)

        # --- Widgets ---
        self._max_fps_spinbox = ClampedSpinbox(self, label_text='Max FPS:',
                                               min_val=0.5, max_val=999,
                                               allow_float=True, increment=0.5,
                                               initial=self._initial_data.get('max_fps', 0.8),
                                               on_change=self._change_cb)
        ToolTip(self._max_fps_spinbox, "Max frames (spectra) to acquire per second")

        self._cd_cbox = ttk.Checkbutton(self, text='dark corr',
                                        variable=self._correct_dark, command=self._change_cb)
        ToolTip(self._cd_cbox, "Correct dark current (using avg of electric dark pixels)?")

        self._nl_cbox = ttk.Checkbutton(self, text='nl corr',
                                        variable=self._correct_nonl, command=self._change_cb)
        ToolTip(self._nl_cbox, "Correct nonlinearity?")

        # --- Layout ---
        self._cd_cbox.grid(row=0, column=0, padx=5, pady=2)
        self._nl_cbox.grid(row=0, column=1, padx=5, pady=2)
        self._max_fps_spinbox.grid(row=1, column=0, columnspan=2, sticky='w', padx=5, pady=2)

        self._initialized = True
        self._change_cb()  # Set initial state & trigger first callback

    def _change_cb(self, *_args):
        """Callback for when any control value changes."""
        if not self._initialized:
            self._data = {}
            return
        if self.on_change:
            self._data = {
                    'correct_dark_counts': self._correct_dark.get(),
                    'correct_nonlinearity': self._correct_nonl.get(),
                    'max_fps': self._max_fps_spinbox.get(),
            }
            self.on_change(self._data)
