"""Panel with spectrum transform controls (reference scaling, normalization, match window)."""

import math
import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ClampedSpinbox, ControlPanel
from tobes_ui.reference_scaling import VALID_REFERENCE_MODES
from tobes_ui.tooltip import ToolTip


class ReferenceScaleControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Control for overlay spectrum transform mode, match wavelength, and ±Δλ window."""

    DEFAULT_MODE = 'none'
    DEFAULT_WAVELENGTH = 550.0
    MIN_WAVELENGTH = 100.0
    MAX_WAVELENGTH = 10000.0
    DEFAULT_DELTA = 0.0
    MIN_DELTA = 0.0
    MAX_DELTA = 100.0
    DEFAULT_DATA = {
        'mode': DEFAULT_MODE,
        'wavelength': DEFAULT_WAVELENGTH,
        'delta': DEFAULT_DELTA,
    }
    _MODE_SPECS: tuple[tuple[str, str, int, int, str], ...] = (
        ('none', 'Off', 0, 0, "Plot spectra without transform or scaling"),
        (
            'peak',
            'Peak (max=1)',
            1,
            0,
            "Normalize each spectrum over its full range so its maximum value equals 1 "
            "(reference-free)",
        ),
        (
            'area',
            'Area (∫=1)',
            2,
            0,
            "Normalize each spectrum over its full range so its trapezoidal area equals 1 "
            "(reference-free)",
        ),
        (
            'ratio',
            'Ratio (ref=1)',
            0,
            1,
            "Divide each spectrum by the reference spectrum (or current if no reference is set)",
        ),
        (
            'absorbance',
            'Absorbance (OD)',
            1,
            1,
            "Compute optical density A = -log₁₀(I / ref) relative to the reference spectrum\n"
            "(or current if no reference is set)",
        ),
        (
            'difference',
            'Difference (I-ref)',
            2,
            1,
            "Subtract the reference spectrum from each spectrum (I − ref)\n"
            "(or current if no reference is set)",
        ),
    )

    @classmethod
    def _coerce_wavelength(cls, raw) -> float:
        try:
            val = float(raw)
        except (TypeError, ValueError):
            return cls.DEFAULT_WAVELENGTH
        if not math.isfinite(val):
            return cls.DEFAULT_WAVELENGTH
        return max(cls.MIN_WAVELENGTH, min(cls.MAX_WAVELENGTH, val))

    @classmethod
    def _coerce_delta(cls, raw) -> float:
        try:
            val = float(raw)
        except (TypeError, ValueError):
            return cls.DEFAULT_DELTA
        if not math.isfinite(val):
            return cls.DEFAULT_DELTA
        return max(cls.MIN_DELTA, min(cls.MAX_DELTA, val))

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        self._mode = None
        self._wavelength_spinbox = None
        self._delta_spinbox = None
        kwargs.setdefault('text', 'Transform')
        super().__init__(parent, **kwargs)

    def _setup_gui(self):
        """Setup compact 4-row × 2-column GUI elements for the control."""
        mode = self._data.get('mode', self.DEFAULT_MODE)
        if mode not in VALID_REFERENCE_MODES:
            mode = self.DEFAULT_MODE
        self._mode = tk.StringVar(value=mode)

        for value, label, row, col, tip in self._MODE_SPECS:
            radio = ttk.Radiobutton(self, text=label, variable=self._mode, value=value)
            ToolTip(radio, tip)
            radio.grid(row=row, column=col, sticky='w', padx=3, pady=2)

        match_frame = ttk.Frame(self)
        match_radio = ttk.Radiobutton(
            match_frame, text='Match @ λ:', variable=self._mode, value='match'
        )
        ToolTip(
            match_radio,
            "Scale each spectrum to match the reference mean intensity over λ ± Δλ\n"
            "(or current spectrum if no reference is set)",
        )
        match_radio.grid(row=0, column=0, sticky='sw', pady=(0, 3))

        self._wavelength_spinbox = ClampedSpinbox(
            match_frame,
            min_val=self.MIN_WAVELENGTH,
            max_val=self.MAX_WAVELENGTH,
            allow_float=True,
            increment=1.0,
            min_step=0.1,
            max_step=100.0,
            width=6,
            initial=self._coerce_wavelength(self._data.get('wavelength', self.DEFAULT_WAVELENGTH)),
            on_change=self._change_cb,
        )
        self._wavelength_spinbox.grid(row=0, column=1, sticky='w', padx=(3, 0))
        ToolTip(self._wavelength_spinbox, "Target wavelength λ (nm) for intensity matching")

        ttk.Label(match_frame, text='±').grid(row=0, column=2, sticky='sw', padx=2, pady=(0, 3))

        self._delta_spinbox = ClampedSpinbox(
            match_frame,
            min_val=self.MIN_DELTA,
            max_val=self.MAX_DELTA,
            allow_float=True,
            increment=0.5,
            min_step=0.05,
            max_step=50.0,
            width=4,
            initial=self._coerce_delta(self._data.get('delta', self.DEFAULT_DELTA)),
            on_change=self._change_cb,
        )
        self._delta_spinbox.grid(row=0, column=3, sticky='w')
        ToolTip(
            self._delta_spinbox,
            "Half-width Δλ (nm) for averaging around λ (0 = single interpolated point)",
        )

        ttk.Label(match_frame, text='nm').grid(
            row=0, column=4, sticky='sw', padx=(2, 0), pady=(0, 3)
        )
        match_frame.grid(row=3, column=0, columnspan=2, sticky='w', padx=3, pady=2)

        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)
        self._mode.trace_add('write', self._on_mode_change)

    def _update_enabled_state(self):
        is_match = self._mode.get() == 'match'
        self._set_widgets_enabled((self._wavelength_spinbox, self._delta_spinbox), is_match)

    def _build_data(self):
        """Read current widget values into a state dict."""
        return {
            'mode': self._mode.get(),
            'wavelength': self._coerce_wavelength(self._wavelength_spinbox.get()),
            'delta': self._coerce_delta(self._delta_spinbox.get()),
        }
