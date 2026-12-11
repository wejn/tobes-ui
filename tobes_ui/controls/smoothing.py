"""Panel with smoothing controls."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel, ClampedSpinbox, classproperty
from tobes_ui.tooltip import ToolTip


class SmoothingControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Control for smoothing."""

    DEFAULT_MODE = 'boxcar'
    INIT_WIDTH = 0

    @classproperty
    def default_data(cls):  # pylint: disable=no-self-argument
        """Default data, if none passed in."""
        return {
                'mode': cls.DEFAULT_MODE,
                'width': cls.INIT_WIDTH,
        }

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        super().__init__(parent, text='Smoothing', **kwargs)

    def _setup_gui(self):
        """Setup GUI elements for the control."""

        # --- Variables ---
        self._mode = tk.StringVar(value=self._data.get('mode', self.DEFAULT_MODE))
        self._mode.trace_add('write', self._change_cb)

        # --- Widgets ---
        self._width_spinbox = ClampedSpinbox(self,
                                             label_text='Width:',
                                             min_val=0,
                                             max_val=20,
                                             initial=self._data.get('width', self.INIT_WIDTH),
                                             on_change=self._change_cb)
        self._width_spinbox.grid(row=0, column=0, columnspan=3, sticky='w', padx=5, pady=2)
        ToolTip(self._width_spinbox,
                "Width for the smoothing\n(number of pixels on each side to consider)")

        box_radio = ttk.Radiobutton(self, text="Box", variable=self._mode, value='boxcar')
        ToolTip(box_radio, "Boxcar (uniform weights)")
        tri_radio = ttk.Radiobutton(self, text="Tri", variable=self._mode, value='triangular')
        ToolTip(tri_radio, "Triangular (Bartlett)")
        gau_radio = ttk.Radiobutton(self, text="Gau", variable=self._mode, value='gaussian')
        ToolTip(gau_radio, "Gaussian (bell curve)")

        # --- Layout ---
        box_radio.grid(row=1, column=0, padx=5, pady=2)
        tri_radio.grid(row=1, column=1, padx=5, pady=2)
        gau_radio.grid(row=1, column=2, padx=5, pady=2)

        self._suppress_on_change = False
        self._change_cb()  # Set initial state & trigger first callback

    def _change_cb(self, *_args):
        """Callback for when any control value changes."""
        if self._suppress_on_change:
            return
        if self.on_change:
            self._data = {
                    'mode': self._mode.get(),
                    'width': self._width_spinbox.get(),
            }
            self.on_change(self._data)
