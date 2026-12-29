"""Panel with graph display controls."""

import math
import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel
from tobes_ui.tooltip import ToolTip


class DisplayControl(ControlPanel):  # pylint: disable=too-many-ancestors,too-many-instance-attributes
    """Control for graph display toggles (raw data, subtract dark, legend, shadows, locus)."""

    INITIAL_RAW_DATA = False
    INITIAL_SUBTRACT_DARK = True
    INITIAL_SHOW_LEGEND = True
    INITIAL_SHOW_SHADOWS = False
    INITIAL_SHOW_BB_LOCUS = True
    INITIAL_SHOW_ISOTHERMS = True
    MAX_ROWS = 4
    DEFAULT_DATA = {
        'raw_data': INITIAL_RAW_DATA,
        'subtract_dark': INITIAL_SUBTRACT_DARK,
    }

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        self._toggles = {
            'raw_data': bool(kwargs.pop('show_raw_data_toggle', True)),
            'subtract_dark': bool(kwargs.pop('show_subtract_dark_toggle', True)),
            'show_legend': bool(kwargs.pop('show_legend_toggle', False)),
            'show_shadows': bool(kwargs.pop('show_shadows_toggle', False)),
            'show_bb_locus': bool(kwargs.pop('show_bb_locus_toggle', False)),
            'show_isotherms': bool(kwargs.pop('show_isotherms_toggle', False)),
        }
        self._dark_available = bool(kwargs.pop('dark_available', False))
        self._raw_data = None
        self._subtract_dark = None
        self._subtract_dark_cbox = None
        self._show_legend = None
        self._show_shadows = None
        self._show_bb_locus = None
        self._show_isotherms = None
        kwargs.setdefault('text', 'Display')
        super().__init__(parent, **kwargs)

    def _add_toggle(
        self, row: int, col: int, text: str, tooltip: str, var: tk.BooleanVar
    ) -> ttk.Checkbutton:
        cbox = ttk.Checkbutton(self, text=text, variable=var, command=self._change_cb)
        ToolTip(cbox, tooltip)
        cbox.grid(row=row, column=col, sticky='w', padx=5, pady=2)
        return cbox

    def _setup_gui(self):
        """Setup GUI elements for the control (up to MAX_ROWS rows, 2 columns when needed)."""
        items: list[tuple[str, str, str, bool]] = []
        if self._toggles['raw_data']:
            items.append((
                'raw_data',
                'Raw data',
                "Plot native detector wavelengths and intensities\n"
                "(unchecked: plotted on the 1 nm grid)",
                self.INITIAL_RAW_DATA,
            ))
        if self._toggles['subtract_dark']:
            items.append((
                'subtract_dark',
                'Subtract Dark',
                "Subtract the designated Dark (D) spectrum from displayed spectra\n"
                "(requires a Dark spectrum in History)",
                self.INITIAL_SUBTRACT_DARK,
            ))
        if self._toggles['show_legend']:
            items.append((
                'show_legend',
                'Legend',
                "Show or hide graph legend",
                self.INITIAL_SHOW_LEGEND,
            ))
        if self._toggles['show_shadows']:
            items.append((
                'show_shadows',
                'Shadows',
                "Show other visible spectra as shadows",
                self.INITIAL_SHOW_SHADOWS,
            ))
        if self._toggles['show_bb_locus']:
            items.append((
                'show_bb_locus',
                'Blackbody locus',
                "Show or hide the Planckian (blackbody) locus curve",
                self.INITIAL_SHOW_BB_LOCUS,
            ))
        if self._toggles['show_isotherms']:
            items.append((
                'show_isotherms',
                'Isotherms',
                "Show or hide correlated color temperature (CCT) isotherm lines and labels",
                self.INITIAL_SHOW_ISOTHERMS,
            ))

        rows = len(items) if len(items) <= self.MAX_ROWS else math.ceil(len(items) / 2)
        for idx, (key, text, tooltip, default) in enumerate(items):
            col, row = divmod(idx, rows) if rows > 0 else (0, 0)
            var = tk.BooleanVar(value=bool(self._data.get(key, default)))
            setattr(self, f'_{key}', var)
            cbox = self._add_toggle(row, col, text, tooltip, var)
            if key == 'subtract_dark':
                self._subtract_dark_cbox = cbox

    def _update_enabled_state(self):
        if self._subtract_dark_cbox is not None:
            state = tk.NORMAL if self._dark_available else tk.DISABLED
            self._subtract_dark_cbox.config(state=state)

    def set_dark_available(self, available: bool) -> None:
        """Enable or disable the Subtract Dark checkbox without emitting on_change."""
        self._dark_available = bool(available)
        self._update_enabled_state()

    def _build_data(self):
        """Read current widget values into a state dict."""
        result = {}
        for key in (
            'raw_data',
            'subtract_dark',
            'show_legend',
            'show_shadows',
            'show_bb_locus',
            'show_isotherms',
        ):
            var = getattr(self, f'_{key}')
            if var is not None:
                result[key] = var.get()
        return result
