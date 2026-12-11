"""Panel with sampling controls."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel, ClampedSpinbox, classproperty
from tobes_ui.tooltip import ToolTip


class SamplingControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Control for sampling."""

    DEFAULT_MODE = 'avg'
    INIT_SAMPLES = 1

    @classproperty
    def default_data(cls):  # pylint: disable=no-self-argument
        """Default data, if none passed in."""
        return {
                'mode': cls.DEFAULT_MODE,
                'samples': cls.INIT_SAMPLES,
        }

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        super().__init__(parent, text='Sampling', **kwargs)

    def _setup_gui(self):
        """Setup GUI elements for the control."""

        # --- Variables ---
        self._mode = tk.StringVar(value=self._data.get('mode', self.DEFAULT_MODE))
        self._mode.trace_add('write', self._change_cb)

        # --- Widgets ---
        self._num_samples_spinbox = ClampedSpinbox(self,
                                                   label_text='Samples:',
                                                   min_val=1,
                                                   max_val=1000,
                                                   initial=self._data.get('samples',
                                                                          self.INIT_SAMPLES),
                                                   on_change=self._change_cb)
        self._num_samples_spinbox.grid(row=0, column=0, columnspan=3, sticky='w', padx=5, pady=2)
        ToolTip(self._num_samples_spinbox, "Number of samples to sample")

        avg_radio = ttk.Radiobutton(self, text="Avg", variable=self._mode, value='avg')
        ToolTip(avg_radio, "Average the samples")
        max_radio = ttk.Radiobutton(self, text="Max", variable=self._mode, value='max')
        ToolTip(max_radio, "Pick max for each wl from the samples")
        mdn_radio = ttk.Radiobutton(self, text="Mdn", variable=self._mode, value='mdn')
        ToolTip(mdn_radio, "Pick median for each wl from the samples")

        # --- Layout ---
        avg_radio.grid(row=1, column=0, padx=5, pady=2)
        max_radio.grid(row=1, column=1, padx=5, pady=2)
        mdn_radio.grid(row=1, column=2, padx=5, pady=2)

        self._suppress_on_change = False
        self._change_cb()  # Set initial state & trigger first callback

    def _change_cb(self, *_args):
        """Callback for when any control value changes."""
        if self._suppress_on_change:
            return
        if self.on_change:
            self._data = {
                    'mode': self._mode.get(),
                    'samples': self._num_samples_spinbox.get(),
            }
            self.on_change(self._data)
