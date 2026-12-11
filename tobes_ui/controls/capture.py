"""Panel with capture controls."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel, ClampedSpinbox, classproperty
from tobes_ui.tooltip import ToolTip


class CaptureControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Control for capture control."""

    INITIAL_CDC = False  # Correct dark counts
    INITIAL_CNL = False  # Correct non-linearity
    INITIAL_MAX_FPS = 0.8

    @classproperty
    def default_data(cls):  # pylint: disable=no-self-argument
        """Default data, if none passed in."""
        return {
                'correct_dark_counts': cls.INITIAL_CDC,
                'correct_nonlinearity': cls.INITIAL_CNL,
                'max_fps': cls.INITIAL_MAX_FPS,
        }

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        super().__init__(parent, text='Capture', **kwargs)

    def _setup_gui(self):
        """Setup GUI elements for the control."""

        # --- Variables ---
        self._correct_dark = tk.BooleanVar(value=self._data.get('correct_dark_counts',
                                                                self.INITIAL_CDC))
        #self._correct_dark.trace_add('write', self._change_cb)
        self._correct_nonl = tk.BooleanVar(value=self._data.get('correct_nonlinearity',
                                                                self.INITIAL_CNL))
        #self._correct_nonl.trace_add('write', self._change_cb)

        # --- Widgets ---
        self._max_fps_spinbox = ClampedSpinbox(self, label_text='Max FPS:',
                                               min_val=0.5, max_val=999,
                                               allow_float=True, increment=0.5,
                                               initial=self._data.get('max_fps',
                                                                      self.INITIAL_MAX_FPS),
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

        self._suppress_on_change = False
        self._change_cb()  # Set initial state & trigger first callback

    def _change_cb(self, *_args):
        """Callback for when any control value changes."""
        if self._suppress_on_change:
            return
        if self.on_change:
            self._data = {
                    'correct_dark_counts': self._correct_dark.get(),
                    'correct_nonlinearity': self._correct_nonl.get(),
                    'max_fps': self._max_fps_spinbox.get(),
            }
            self.on_change(self._data)
