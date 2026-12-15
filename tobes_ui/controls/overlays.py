"""Panel with reference spectrum bands and photosensitivity overlay toggles."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel
from tobes_ui.tooltip import ToolTip


class OverlaysControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Control for toggling visible spectrum color bands and observer curves."""

    OVERLAY_KEYS = ('spectrum_bands', 'photopic', 'scotopic', 'melanopic')
    DEFAULT_DATA = {
        'spectrum_bands': False,
        'photopic': False,
        'scotopic': False,
        'melanopic': False,
    }

    _SPECS = (
        ('spectrum_bands', 'Color bands', 'Shade visible wavelength color bands (380..750 nm)'),
        ('photopic', 'Photopic', 'Overlay CIE 1924 photopic response (dotted)'),
        ('scotopic', 'Scotopic', 'Overlay CIE 1951 scotopic response (dash-dot)'),
        ('melanopic', 'Melanopic', 'Overlay melanopic sensitivity response (dashed)'),
    )

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        self._show_bands = bool(kwargs.pop('show_bands_toggle', True))
        self._vars: dict[str, tk.BooleanVar] = {}
        kwargs.setdefault('text', 'Overlays')
        super().__init__(parent, **kwargs)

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

    def _build_data(self):
        """Read current toggle values into a state dict."""
        return {key: var.get() for key, var in self._vars.items()}
