"""Panels with TM-30 / CES color chart view and reference controls."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.ces import (
    CES_BLACKBODY_TEMP_LIMITS,
    CES_DEFAULT_BLACKBODY_TEMP,
    CES_DEFAULT_ILLUMINANT,
    CES_DEFAULT_REF_MODE,
    CES_ILLUMINANTS,
    CES_REF_MODES,
    clamp_ces_blackbody_temp,
)
from tobes_ui.controls.common import ClampedSpinbox, ControlPanel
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


class CESReferenceControl(ControlPanel):  # pylint: disable=too-many-ancestors,too-many-instance-attributes
    """Control for choosing the TM-30 / CES comparison reference and adaptation."""

    VALID_REF_MODES = CES_REF_MODES
    DEFAULT_REF_MODE = CES_DEFAULT_REF_MODE
    VALID_ILLUMINANTS = CES_ILLUMINANTS
    DEFAULT_ILLUMINANT = CES_DEFAULT_ILLUMINANT
    BLACKBODY_TEMP_LIMITS = CES_BLACKBODY_TEMP_LIMITS
    DEFAULT_BLACKBODY_TEMP = CES_DEFAULT_BLACKBODY_TEMP
    BLACKBODY_TEMP_INCREMENT = 100
    DEFAULT_ADAPT = True
    DEFAULT_DATA = {
        'ref_mode': DEFAULT_REF_MODE,
        'illuminant': DEFAULT_ILLUMINANT,
        'blackbody_temp': DEFAULT_BLACKBODY_TEMP,
        'adapt': DEFAULT_ADAPT,
    }

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        self._show_adapt = bool(kwargs.pop('show_adapt_toggle', True))
        self._ref_mode = None
        self._illuminant = None
        self._illuminant_combo = None
        self._blackbody_spinbox = None
        self._adapt = None
        self._adapt_cbox = None
        kwargs.setdefault('text', 'Reference')
        super().__init__(parent, **kwargs)

    def _setup_gui(self):  # pylint: disable=too-many-locals
        """Setup GUI elements for reference mode, illuminant, blackbody, and adaptation."""
        ref_mode = self._data.get('ref_mode', self.DEFAULT_REF_MODE)
        if ref_mode not in self.VALID_REF_MODES:
            ref_mode = self.DEFAULT_REF_MODE
        illuminant = self._data.get('illuminant', self.DEFAULT_ILLUMINANT)
        if illuminant not in self.VALID_ILLUMINANTS:
            illuminant = self.DEFAULT_ILLUMINANT
        bb_temp = clamp_ces_blackbody_temp(
            self._data.get('blackbody_temp', self.DEFAULT_BLACKBODY_TEMP)
        )

        self._ref_mode = tk.StringVar(value=ref_mode)
        self._illuminant = tk.StringVar(value=illuminant)

        auto_radio = ttk.Radiobutton(
            self, text='Auto (TM-30)', variable=self._ref_mode, value='auto'
        )
        ToolTip(auto_radio, "Use standard TM-30-18 CCT-matched reference illuminant")

        history_radio = ttk.Radiobutton(
            self, text='History (R)', variable=self._ref_mode, value='history'
        )
        ToolTip(
            history_radio,
            "Compare against the spectrum marked as Reference (R) in History",
        )

        illum_radio = ttk.Radiobutton(
            self, text='Illuminant:', variable=self._ref_mode, value='illuminant'
        )
        ToolTip(illum_radio, "Compare against a standard CIE illuminant")

        self._illuminant_combo = ttk.Combobox(
            self,
            textvariable=self._illuminant,
            values=self.VALID_ILLUMINANTS,
            state='readonly',
            width=6,
        )
        self._illuminant_combo.bind('<<ComboboxSelected>>', self._change_cb)
        ToolTip(self._illuminant_combo, "Select built-in CIE reference illuminant")

        bb_radio = ttk.Radiobutton(
            self, text='Blackbody:', variable=self._ref_mode, value='blackbody'
        )
        ToolTip(bb_radio, "Compare against a Planckian blackbody radiator at temperature K")

        bb_frame = ttk.Frame(self)
        self._blackbody_spinbox = ClampedSpinbox(
            bb_frame,
            min_val=self.BLACKBODY_TEMP_LIMITS[0],
            max_val=self.BLACKBODY_TEMP_LIMITS[1],
            allow_float=False,
            width=5,
            increment=self.BLACKBODY_TEMP_INCREMENT,
            initial=bb_temp,
            on_change=self._change_cb,
        )
        self._blackbody_spinbox.grid(row=0, column=0, sticky='w')
        ToolTip(
            self._blackbody_spinbox,
            f"Blackbody reference temperature in Kelvin "
            f"({self.BLACKBODY_TEMP_LIMITS[0]}..{self.BLACKBODY_TEMP_LIMITS[1]} K)",
        )
        ttk.Label(bb_frame, text='K').grid(row=0, column=1, sticky='w', padx=(2, 0))

        auto_radio.grid(row=0, column=0, sticky='w', padx=5, pady=2)
        history_radio.grid(row=0, column=1, sticky='w', padx=5, pady=2)
        illum_radio.grid(row=1, column=0, sticky='w', padx=5, pady=2)
        self._illuminant_combo.grid(row=1, column=1, sticky='w', padx=5, pady=2)
        bb_radio.grid(row=2, column=0, sticky='w', padx=5, pady=2)
        bb_frame.grid(row=2, column=1, sticky='w', padx=5, pady=2)

        if self._show_adapt:
            self._adapt = tk.BooleanVar(
                value=bool(self._data.get('adapt', self.DEFAULT_ADAPT))
            )
            self._adapt_cbox = ttk.Checkbutton(
                self,
                text='Adapt whitepoint',
                variable=self._adapt,
                command=self._change_cb,
            )
            ToolTip(
                self._adapt_cbox,
                "Adapt test and reference separately to their own whitepoints "
                "(uncheck to render under the reference whitepoint and show color cast)",
            )
            self._adapt_cbox.grid(row=3, column=0, columnspan=2, sticky='w', padx=5, pady=2)

        self.columnconfigure(1, weight=1)
        self._ref_mode.trace_add('write', self._on_mode_change)

    def _update_enabled_state(self):
        ref_mode = self._ref_mode.get()
        self._illuminant_combo.config(
            state='readonly' if ref_mode == 'illuminant' else 'disabled'
        )
        is_bb = ref_mode == 'blackbody'
        self._blackbody_spinbox.disabled = not is_bb
        self._set_widgets_enabled((self._blackbody_spinbox,), is_bb)
        if self._adapt_cbox is not None:
            self._adapt_cbox.config(
                state='disabled' if ref_mode == 'auto' else 'normal'
            )

    def _build_data(self):
        """Read current widget values into a state dict."""
        result = {
            'ref_mode': self._ref_mode.get(),
            'illuminant': self._illuminant.get(),
            'blackbody_temp': self._blackbody_spinbox.get(),
        }
        if self._adapt is not None:
            result['adapt'] = bool(self._adapt.get())
        return result
