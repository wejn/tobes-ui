"""Panel with reference-spectrum scaling controls."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ClampedSpinbox, ControlPanel
from tobes_ui.tooltip import ToolTip


class ReferenceScaleControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Control for reference spectrum scaling mode and match wavelength."""

    DEFAULT_MODE = 'none'
    DEFAULT_WAVELENGTH = 550
    DEFAULT_DATA = {
        'mode': DEFAULT_MODE,
        'wavelength': DEFAULT_WAVELENGTH,
    }

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        self._mode = None
        self._wavelength_spinbox = None
        kwargs.setdefault('text', 'Reference')
        super().__init__(parent, **kwargs)

    def _setup_gui(self):
        """Setup GUI elements for the control."""
        mode = self._data.get('mode', self.DEFAULT_MODE)
        if mode not in ('none', 'ratio', 'match'):
            mode = self.DEFAULT_MODE
        self._mode = tk.StringVar(value=mode)

        off_radio = ttk.Radiobutton(self, text='Off', variable=self._mode, value='none')
        ToolTip(off_radio, "Plot spectra without reference scaling")

        ratio_radio = ttk.Radiobutton(
            self, text='Ratio (ref=1)', variable=self._mode, value='ratio'
        )
        ToolTip(
            ratio_radio,
            "Divide each spectrum by the reference spectrum (or current if no reference is set)",
        )

        match_radio = ttk.Radiobutton(
            self, text='Match @ λ:', variable=self._mode, value='match'
        )
        ToolTip(
            match_radio,
            "Scale each spectrum to match the reference intensity at wavelength λ\n"
            "(or current spectrum if no reference is set)",
        )

        wl_frame = ttk.Frame(self)
        self._wavelength_spinbox = ClampedSpinbox(
            wl_frame,
            min_val=100,
            max_val=2000,
            allow_float=False,
            width=4,
            initial=self._data.get('wavelength', self.DEFAULT_WAVELENGTH),
            on_change=self._change_cb,
        )
        self._wavelength_spinbox.grid(row=0, column=0, sticky='w')
        ToolTip(self._wavelength_spinbox, "Target wavelength λ (nm) for intensity matching")

        ttk.Label(wl_frame, text='nm').grid(row=0, column=1, sticky='w', padx=(2, 0))

        off_radio.grid(row=0, column=0, columnspan=2, sticky='w', padx=5, pady=2)
        ratio_radio.grid(row=1, column=0, columnspan=2, sticky='w', padx=5, pady=2)
        match_radio.grid(row=2, column=0, sticky='w', padx=5, pady=2)
        wl_frame.grid(row=2, column=1, sticky='w', padx=5, pady=2)

        self.columnconfigure(1, weight=1)
        self._mode.trace_add('write', self._on_mode_change)

    def _update_enabled_state(self):
        is_match = self._mode.get() == 'match'
        self._wavelength_spinbox.disabled = not is_match
        self._set_widgets_enabled((self._wavelength_spinbox,), is_match)

    def _build_data(self):
        """Read current widget values into a state dict."""
        return {
            'mode': self._mode.get(),
            'wavelength': self._wavelength_spinbox.get(),
        }
