"""Panel with CIE standard reference illuminant marker toggles."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel
from tobes_ui.illuminants import DEFAULT_ILLUMINANT_OPTIONS, REFERENCE_ILLUMINANTS
from tobes_ui.tooltip import ToolTip


class IlluminantsControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Control for toggling reference illuminant markers on chromaticity diagrams."""

    DEFAULT_DATA = dict(DEFAULT_ILLUMINANT_OPTIONS)
    _SPECS = tuple(
        (spec.key, spec.label, spec.tooltip) for spec in REFERENCE_ILLUMINANTS
    )

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        self._vars: dict[str, tk.BooleanVar] = {}
        kwargs.setdefault('text', 'Illuminants')
        super().__init__(parent, **kwargs)

    def _setup_gui(self):
        """Setup illuminant toggle checkboxes in a compact 2-column grid."""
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
