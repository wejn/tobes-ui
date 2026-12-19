"""Panel with reference gamut triangle, hull, and whitepoint mix toggles."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel
from tobes_ui.gamut import DEFAULT_GAMUT_OPTIONS, REFERENCE_GAMUTS
from tobes_ui.tooltip import ToolTip


class GamutControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Control for toggling reference RGB gamut triangles, gamut hull, and whitepoint mix."""

    DEFAULT_DATA = dict(DEFAULT_GAMUT_OPTIONS)

    _SPECS = tuple(
        (spec.key, spec.label, spec.tooltip) for spec in REFERENCE_GAMUTS
    ) + (
        (
            'show_hull',
            'Gamut hull',
            'Connect 3+ visible spectra into a gamut polygon and show reference coverage',
        ),
        (
            'white_mix',
            'White mix',
            'Solve mixing ratios of 3+ visible spectra to match D65 (or Reference)',
        ),
    )

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        self._vars: dict[str, tk.BooleanVar] = {}
        kwargs.setdefault('text', 'Gamut')
        super().__init__(parent, **kwargs)

    def _setup_gui(self):
        """Setup gamut toggle checkboxes in a compact 2-column grid."""
        for idx, (key, label, tooltip) in enumerate(self._SPECS):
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
