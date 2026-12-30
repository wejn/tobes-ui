"""Panel with reference spectral bands and photosensitivity overlay toggles."""

import math
import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ClampedSpinbox, ControlPanel
from tobes_ui.reference_overlays import BLACKBODY_TEMP_LIMITS, DEFAULT_BLACKBODY_TEMP
from tobes_ui.tooltip import ToolTip


class OverlaysControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Control for toggling spectral bands, observer curves, and blackbody."""

    DEFAULT_BLACKBODY_TEMP = DEFAULT_BLACKBODY_TEMP
    BLACKBODY_TEMP_LIMITS = BLACKBODY_TEMP_LIMITS
    BLACKBODY_TEMP_INCREMENT = 100

    OVERLAY_KEYS = ('spectrum_bands', 'photopic', 'scotopic', 'melanopic', 'blackbody')
    DEFAULT_DATA = {
        'spectrum_bands': False,
        'photopic': False,
        'scotopic': False,
        'melanopic': False,
        'blackbody': False,
        'blackbody_temp': DEFAULT_BLACKBODY_TEMP,
    }

    _SPECS = (
        ('spectrum_bands', 'Spectral bands',
         'Shade UV, visible (380..780 nm), and IR spectral bands'),
        ('photopic', 'Photopic', 'Overlay CIE 1924 photopic response (dotted)'),
        ('scotopic', 'Scotopic', 'Overlay CIE 1951 scotopic response (dash-dot)'),
        ('melanopic', 'Melanopic', 'Overlay melanopic sensitivity response (dashed)'),
    )

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        self._show_bands = bool(kwargs.pop('show_bands_toggle', True))
        self._blackbody_available = bool(kwargs.pop('blackbody_available', True))
        self._vars: dict[str, tk.BooleanVar] = {}
        self._bb_cbox = None
        self._blackbody_temp_spinbox = None
        kwargs.setdefault('text', 'Overlays')
        super().__init__(parent, **kwargs)

    @classmethod
    def _parse_blackbody_temp(cls, raw_temp) -> int:
        try:
            fval = float(raw_temp)
        except (TypeError, ValueError):
            return cls.DEFAULT_BLACKBODY_TEMP
        if not math.isfinite(fval):
            return cls.DEFAULT_BLACKBODY_TEMP
        lo, hi = cls.BLACKBODY_TEMP_LIMITS
        return max(lo, min(hi, int(round(fval))))

    def _setup_gui(self):
        """Setup overlay toggle checkboxes in a compact 2-column grid."""
        specs = [
            item for item in self._SPECS
            if item[0] != 'spectrum_bands' or self._show_bands
        ]
        for idx, (key, label, tooltip) in enumerate(specs):
            var = tk.BooleanVar(value=bool(self._data.get(key, False)))
            self._vars[key] = var
            cbox = ttk.Checkbutton(
                self, text=label, variable=var, command=self._change_cb
            )
            ToolTip(cbox, tooltip)
            row, col = divmod(idx, 2)
            cbox.grid(row=row, column=col, sticky='w', padx=5, pady=2)

        bb_row = (len(specs) + 1) // 2
        bb_frame = ttk.Frame(self)
        bb_frame.grid(row=bb_row, column=0, columnspan=2, sticky='w', padx=5, pady=2)

        bb_var = tk.BooleanVar(value=bool(self._data.get('blackbody', False)))
        self._vars['blackbody'] = bb_var
        self._bb_cbox = ttk.Checkbutton(
            bb_frame, text='Blackbody at', variable=bb_var, command=self._on_mode_change
        )
        self._bb_cbox.grid(row=0, column=0, sticky='sw', padx=(0, 3), pady=(0, 3))
        ToolTip(
            self._bb_cbox,
            'Overlay normalized Planckian blackbody radiator curve (intensity modes only)',
        )

        initial_temp = self._parse_blackbody_temp(
            self._data.get('blackbody_temp', self.DEFAULT_BLACKBODY_TEMP)
        )
        self._blackbody_temp_spinbox = ClampedSpinbox(
            bb_frame,
            min_val=self.BLACKBODY_TEMP_LIMITS[0],
            max_val=self.BLACKBODY_TEMP_LIMITS[1],
            allow_float=False,
            width=5,
            increment=self.BLACKBODY_TEMP_INCREMENT,
            initial=initial_temp,
            on_change=self._change_cb,
        )
        self._blackbody_temp_spinbox.grid(row=0, column=1, sticky='w')
        ToolTip(
            self._blackbody_temp_spinbox,
            'Blackbody temperature in Kelvin (500..50000 K)',
        )
        ttk.Label(bb_frame, text='K').grid(row=0, column=2, sticky='sw', padx=(2, 0), pady=(0, 3))

    def _update_enabled_state(self):
        if self._bb_cbox is not None:
            self._bb_cbox.config(state=tk.NORMAL if self._blackbody_available else tk.DISABLED)
        enabled = self._blackbody_available and bool(self._vars['blackbody'].get())
        self._blackbody_temp_spinbox.disabled = not enabled
        self._set_widgets_enabled((self._blackbody_temp_spinbox,), enabled)

    def set_blackbody_available(self, available: bool) -> None:
        """Enable or disable the Blackbody overlay controls without emitting on_change."""
        self._blackbody_available = bool(available)
        self._update_enabled_state()

    def _build_data(self):
        """Read current toggle values into a state dict."""
        data = {key: var.get() for key, var in self._vars.items()}
        data['blackbody_temp'] = self._blackbody_temp_spinbox.get()
        return data
