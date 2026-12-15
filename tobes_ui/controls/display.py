"""Panel with graph display controls."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel
from tobes_ui.tooltip import ToolTip


class DisplayControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Control for graph display toggles (raw data, and optional legend toggle)."""

    INITIAL_RAW_DATA = False
    INITIAL_SHOW_LEGEND = True
    DEFAULT_DATA = {
        'raw_data': INITIAL_RAW_DATA,
    }

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        self._show_legend_toggle = bool(kwargs.pop('show_legend_toggle', False))
        self._show_legend = None
        self._show_legend_cbox = None
        kwargs.setdefault('text', 'Display')
        super().__init__(parent, **kwargs)

    def _setup_gui(self):
        """Setup GUI elements for the control."""
        self._raw_data = tk.BooleanVar(
            value=bool(self._data.get('raw_data', self.INITIAL_RAW_DATA))
        )

        self._raw_data_cbox = ttk.Checkbutton(
            self,
            text='Raw data',
            variable=self._raw_data,
            command=self._change_cb,
        )
        ToolTip(
            self._raw_data_cbox,
            "Plot uninterpolated detector wavelengths and intensities",
        )

        self._raw_data_cbox.grid(row=0, column=0, sticky='w', padx=5, pady=2)

        if self._show_legend_toggle:
            self._show_legend = tk.BooleanVar(
                value=bool(self._data.get('show_legend', self.INITIAL_SHOW_LEGEND))
            )
            self._show_legend_cbox = ttk.Checkbutton(
                self,
                text='Legend',
                variable=self._show_legend,
                command=self._change_cb,
            )
            ToolTip(
                self._show_legend_cbox,
                "Show or hide graph legend",
            )
            self._show_legend_cbox.grid(row=1, column=0, sticky='w', padx=5, pady=2)

    def _build_data(self):
        """Read current widget values into a state dict."""
        if self._show_legend_toggle:
            return {
                'raw_data': self._raw_data.get(),
                'show_legend': self._show_legend.get(),
            }
        return {
            'raw_data': self._raw_data.get(),
        }
