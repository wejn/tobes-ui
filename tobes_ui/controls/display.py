"""Panel with graph display controls."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel
from tobes_ui.tooltip import ToolTip


class DisplayControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Control for graph display toggles (raw data, legend, and shadows)."""

    INITIAL_RAW_DATA = False
    INITIAL_SHOW_LEGEND = True
    INITIAL_SHOW_SHADOWS = False
    DEFAULT_DATA = {
        'raw_data': INITIAL_RAW_DATA,
    }

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        self._toggles = {
            'raw_data': bool(kwargs.pop('show_raw_data_toggle', True)),
            'show_legend': bool(kwargs.pop('show_legend_toggle', False)),
            'show_shadows': bool(kwargs.pop('show_shadows_toggle', False)),
        }
        self._raw_data = None
        self._show_legend = None
        self._show_shadows = None
        kwargs.setdefault('text', 'Display')
        super().__init__(parent, **kwargs)

    def _add_toggle(self, row: int, text: str, tooltip: str, var: tk.BooleanVar) -> int:
        cbox = ttk.Checkbutton(self, text=text, variable=var, command=self._change_cb)
        ToolTip(cbox, tooltip)
        cbox.grid(row=row, column=0, sticky='w', padx=5, pady=2)
        return row + 1

    def _setup_gui(self):
        """Setup GUI elements for the control."""
        row = 0

        if self._toggles['raw_data']:
            self._raw_data = tk.BooleanVar(
                value=bool(self._data.get('raw_data', self.INITIAL_RAW_DATA))
            )
            row = self._add_toggle(
                row,
                'Raw data',
                "Plot uninterpolated detector wavelengths and intensities",
                self._raw_data,
            )

        if self._toggles['show_legend']:
            self._show_legend = tk.BooleanVar(
                value=bool(self._data.get('show_legend', self.INITIAL_SHOW_LEGEND))
            )
            row = self._add_toggle(
                row,
                'Legend',
                "Show or hide graph legend",
                self._show_legend,
            )

        if self._toggles['show_shadows']:
            self._show_shadows = tk.BooleanVar(
                value=bool(self._data.get('show_shadows', self.INITIAL_SHOW_SHADOWS))
            )
            self._add_toggle(
                row,
                'Shadows',
                "Show other visible spectra as dotted outlines",
                self._show_shadows,
            )

    def _build_data(self):
        """Read current widget values into a state dict."""
        result = {}
        if self._raw_data is not None:
            result['raw_data'] = self._raw_data.get()
        if self._show_legend is not None:
            result['show_legend'] = self._show_legend.get()
        if self._show_shadows is not None:
            result['show_shadows'] = self._show_shadows.get()
        return result
