"""Panel with graph display controls."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel
from tobes_ui.tooltip import ToolTip


class DisplayControl(ControlPanel):  # pylint: disable=too-many-ancestors,too-many-instance-attributes
    """Control for graph display toggles (raw data, legend, shadows, BB locus, isotherms)."""

    INITIAL_RAW_DATA = False
    INITIAL_SHOW_LEGEND = True
    INITIAL_SHOW_SHADOWS = False
    INITIAL_SHOW_BB_LOCUS = True
    INITIAL_SHOW_ISOTHERMS = True
    DEFAULT_DATA = {
        'raw_data': INITIAL_RAW_DATA,
    }

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        self._toggles = {
            'raw_data': bool(kwargs.pop('show_raw_data_toggle', True)),
            'show_legend': bool(kwargs.pop('show_legend_toggle', False)),
            'show_shadows': bool(kwargs.pop('show_shadows_toggle', False)),
            'show_bb_locus': bool(kwargs.pop('show_bb_locus_toggle', False)),
            'show_isotherms': bool(kwargs.pop('show_isotherms_toggle', False)),
        }
        self._raw_data = None
        self._show_legend = None
        self._show_shadows = None
        self._show_bb_locus = None
        self._show_isotherms = None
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
                "Plot native detector wavelengths and intensities\n"
                "(unchecked: plotted on the 1 nm grid)",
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
            row = self._add_toggle(
                row,
                'Shadows',
                "Show other visible spectra as shadows",
                self._show_shadows,
            )

        if self._toggles['show_bb_locus']:
            self._show_bb_locus = tk.BooleanVar(
                value=bool(self._data.get('show_bb_locus', self.INITIAL_SHOW_BB_LOCUS))
            )
            row = self._add_toggle(
                row,
                'Blackbody locus',
                "Show or hide the Planckian (blackbody) locus curve",
                self._show_bb_locus,
            )

        if self._toggles['show_isotherms']:
            self._show_isotherms = tk.BooleanVar(
                value=bool(self._data.get('show_isotherms', self.INITIAL_SHOW_ISOTHERMS))
            )
            self._add_toggle(
                row,
                'Isotherms',
                "Show or hide correlated color temperature (CCT) isotherm lines and labels",
                self._show_isotherms,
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
        if self._show_bb_locus is not None:
            result['show_bb_locus'] = self._show_bb_locus.get()
        if self._show_isotherms is not None:
            result['show_isotherms'] = self._show_isotherms.get()
        return result
