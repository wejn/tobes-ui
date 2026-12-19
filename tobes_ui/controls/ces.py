"""Panel with TM-30 CES color chart view controls."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel
from tobes_ui.tooltip import ToolTip


class CESControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Control for switching between CES color swatches and fidelity bar chart."""

    VALID_MODES = ('swatches', 'bars')
    DEFAULT_MODE = 'swatches'
    DEFAULT_DATA = {
        'mode': DEFAULT_MODE,
    }

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        self._mode = None
        kwargs.setdefault('text', 'CES View')
        super().__init__(parent, **kwargs)

    def _setup_gui(self):
        """Setup GUI elements for the control."""
        mode = self._data.get('mode', self.DEFAULT_MODE)
        if mode not in self.VALID_MODES:
            mode = self.DEFAULT_MODE
        self._mode = tk.StringVar(value=mode)

        swatches_radio = ttk.Radiobutton(
            self, text='Color swatches', variable=self._mode, value='swatches'
        )
        ToolTip(
            swatches_radio,
            "Compare Reference (top-left) vs. Test (bottom-right) rendered colors for CES01-CES99",
        )

        bars_radio = ttk.Radiobutton(
            self, text='Fidelity bars', variable=self._mode, value='bars'
        )
        ToolTip(
            bars_radio,
            "Plot 99-sample Color Sample Fidelity (Rf,CES01-CES99) bar chart",
        )

        swatches_radio.grid(row=0, column=0, sticky='w', padx=5, pady=2)
        bars_radio.grid(row=1, column=0, sticky='w', padx=5, pady=2)

        self._mode.trace_add('write', self._on_mode_change)

    def _build_data(self):
        """Read current widget values into a state dict."""
        return {
            'mode': self._mode.get(),
        }
