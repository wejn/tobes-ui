"""Panel with graph display controls."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.common import classproperty
from tobes_ui.controls.common import ControlPanel
from tobes_ui.tooltip import ToolTip


class DisplayControl(ControlPanel):  # pylint: disable=too-many-ancestors
    """Control for graph display toggles (raw data, and future display options)."""

    INITIAL_RAW_DATA = False

    @classproperty
    def default_data(cls):  # pylint: disable=no-self-argument
        """Default data, if none passed in."""
        return {
            'raw_data': cls.INITIAL_RAW_DATA,
        }

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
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

    def _build_data(self):
        """Read current widget values into a state dict."""
        return {
            'raw_data': self._raw_data.get(),
        }
