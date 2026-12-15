"""Panel with capture controls."""

import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel, ClampedSpinbox
from tobes_ui.tooltip import ToolTip


class CaptureControl(ControlPanel):  # pylint: disable=too-many-ancestors,too-many-instance-attributes
    """Control for capture control."""

    INITIAL_CDC = False  # Correct dark counts
    INITIAL_CNL = False  # Correct non-linearity
    INITIAL_MAX_FPS = 0.8
    DEFAULT_MAX_FPS_LIMITS = (0.0, 1000.0)
    DEFAULT_DATA = {
        'correct_dark_counts': INITIAL_CDC,
        'correct_nonlinearity': INITIAL_CNL,
        'max_fps': INITIAL_MAX_FPS,
    }

    def __init__(
        self,
        parent,
        *,
        show_dark_corr: bool = True,
        show_nl_corr: bool = True,
        show_max_fps: bool = True,
        max_fps_limits: tuple[float, float] | None = None,
        **kwargs,
    ):
        self._suppress_on_change = True
        self._features = {
            'correct_dark_counts': bool(show_dark_corr),
            'correct_nonlinearity': bool(show_nl_corr),
            'max_fps': bool(show_max_fps),
        }
        if max_fps_limits is None or max_fps_limits[0] > max_fps_limits[1]:
            self._max_fps_limits = self.DEFAULT_MAX_FPS_LIMITS
        else:
            self._max_fps_limits = (float(max_fps_limits[0]), float(max_fps_limits[1]))
        self._correct_dark = None
        self._correct_nonl = None
        self._cd_cbox = None
        self._nl_cbox = None
        self._max_fps_spinbox = None
        super().__init__(parent, text='Capture', **kwargs)

    def _setup_gui(self):
        """Setup GUI elements for the control."""
        row = 0
        col = 0

        if self._features['correct_dark_counts']:
            self._correct_dark = tk.BooleanVar(
                value=bool(self._data.get('correct_dark_counts', self.INITIAL_CDC))
            )
            self._cd_cbox = ttk.Checkbutton(
                self, text='dark corr', variable=self._correct_dark, command=self._change_cb
            )
            ToolTip(self._cd_cbox, "Correct dark current (using avg of electric dark pixels)?")
            self._cd_cbox.grid(row=row, column=col, padx=5, pady=2)
            col += 1

        if self._features['correct_nonlinearity']:
            self._correct_nonl = tk.BooleanVar(
                value=bool(self._data.get('correct_nonlinearity', self.INITIAL_CNL))
            )
            self._nl_cbox = ttk.Checkbutton(
                self, text='nl corr', variable=self._correct_nonl, command=self._change_cb
            )
            ToolTip(self._nl_cbox, "Correct nonlinearity?")
            self._nl_cbox.grid(row=row, column=col, padx=5, pady=2)
            col += 1

        if col > 0:
            row += 1

        if self._features['max_fps']:
            min_fps, max_fps = self._max_fps_limits
            init_fps = max(
                min_fps, min(max_fps, float(self._data.get('max_fps', self.INITIAL_MAX_FPS)))
            )
            self._max_fps_spinbox = ClampedSpinbox(
                self,
                label_text='Max FPS:',
                min_val=min_fps,
                max_val=max_fps,
                allow_float=True,
                increment=0.5,
                initial=init_fps,
                on_change=self._change_cb,
            )
            ToolTip(
                self._max_fps_spinbox,
                "Max frames (spectra) to acquire per second (0 = freerun)",
            )
            self._max_fps_spinbox.grid(
                row=row, column=0, columnspan=max(col, 1), sticky='w', padx=5, pady=2
            )

    def _build_data(self):
        """Read current widget values into a state dict."""
        result = {}
        if self._correct_dark is not None:
            result['correct_dark_counts'] = self._correct_dark.get()
        if self._correct_nonl is not None:
            result['correct_nonlinearity'] = self._correct_nonl.get()
        if self._max_fps_spinbox is not None:
            result['max_fps'] = self._max_fps_spinbox.get()
        return result
