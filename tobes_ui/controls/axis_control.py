"""Panels with axis controls."""

import math
import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ControlPanel, ClampedSpinbox
from tobes_ui.tooltip import ToolTip


def compute_axis_increment(
    span: float,
    *,
    allow_float: bool = True,
    min_gap: float = 1e-6,
) -> float | int:
    """Choose a clean power-of-10 spinbox step (~10..99 steps across span)."""
    if not math.isfinite(span) or span <= 0:
        return max(1, int(min_gap)) if not allow_float else max(min_gap, 1.0)
    step = 10.0 ** (math.floor(math.log10(span)) - 1)
    if not allow_float:
        return max(1, int(min_gap), int(step))
    return max(min_gap, step)


class AxisControl(ControlPanel):  # pylint: disable=too-many-ancestors,too-many-instance-attributes
    """Control for given axis display mode."""

    VISIBLE_SPECTRUM = (380, 780)
    DEFAULT_MODE = 'auto'
    DEFAULT_SCALE = 'linear'
    VALID_SCALES = ('linear', 'log')
    DEFAULT_DATA = {'mode': DEFAULT_MODE}

    def __init__(self, parent, **kwargs):
        self._suppress_on_change = True
        self._lim_fetcher = kwargs.pop('lim_fetcher', None)
        self._allow_float = kwargs.pop('allow_float', True)
        self._show_vis = kwargs.pop('show_vis', False)
        self._show_log = bool(kwargs.pop('show_log', False))
        self._show_include_ref = bool(kwargs.pop('show_include_ref', False))
        self._min_gap = kwargs.pop('min_gap', 1e-6 if self._allow_float else 1)
        self._spinbox_width = kwargs.pop('spinbox_width', None)
        self._increment = kwargs.pop('increment', None)
        self._fixed_min_spinbox = None
        self._fixed_max_spinbox = None
        self._log_scale = None
        self._include_ref = None
        self._ref_cb = None
        al = (0.0, 1000000.0) if self._allow_float else (0, 1000000)
        self._absolute_limits = kwargs.pop('absolute_limits', al)
        if not callable(self._lim_fetcher):
            self._lim_fetcher = None
        super().__init__(parent, **kwargs)

    def _current_increment(self):
        """Return explicit increment or dynamic order-of-magnitude step."""
        if self._increment is not None:
            return self._increment() if callable(self._increment) else self._increment
        span = self._fixed_max_spinbox.get() - self._fixed_min_spinbox.get()
        return compute_axis_increment(
            span, allow_float=self._allow_float, min_gap=self._min_gap
        )

    def _sync_spinboxes(self):
        """Push updated dynamic bounds and increments to both spinboxes."""
        for sb in (self._fixed_min_spinbox, self._fixed_max_spinbox):
            if hasattr(sb, 'sync_config'):
                sb.sync_config()

    def _setup_fixed_spinboxes(self):
        """Create and wire the min/max ClampedSpinbox widgets inside a frame."""
        frame = ttk.Frame(self)
        initial_min = self._data.get('min', self._absolute_limits[0])
        self._fixed_min_spinbox = ClampedSpinbox(frame,
                                                 min_val=self._absolute_limits[0],
                                                 max_val=self._absolute_limits[1],
                                                 initial=initial_min,
                                                 allow_float=self._allow_float,
                                                 width=self._spinbox_width,
                                                 on_change=self._change_cb)
        initial_max = self._data.get('max', self._absolute_limits[1])
        self._fixed_max_spinbox = ClampedSpinbox(frame,
                                                 min_val=self._absolute_limits[0],
                                                 max_val=self._absolute_limits[1],
                                                 initial=initial_max,
                                                 allow_float=self._allow_float,
                                                 width=self._spinbox_width,
                                                 on_change=self._change_cb)
        self._fixed_min_spinbox.max_val = lambda: (
            min(self._fixed_max_spinbox.get(), self._absolute_limits[1]) - self._min_gap
        )
        self._fixed_max_spinbox.min_val = lambda: (
            max(self._fixed_min_spinbox.get(), self._absolute_limits[0]) + self._min_gap
        )
        self._fixed_min_spinbox.increment = self._current_increment
        self._fixed_max_spinbox.increment = self._current_increment
        self._sync_spinboxes()

        self._fixed_min_spinbox.grid(row=0, column=0, sticky="w")
        ToolTip(self._fixed_min_spinbox, "Min for the axis")

        ttk.Label(frame, text="..").grid(row=0, column=1, sticky="w", padx=2)

        self._fixed_max_spinbox.grid(row=0, column=2, sticky="w")
        ToolTip(self._fixed_max_spinbox, "Max for the axis")
        return frame

    def _build_auto_widget(self):
        """Create the Auto radiobutton, optionally paired with the +Ref checkbutton."""
        if not self._show_include_ref:
            auto_radio = ttk.Radiobutton(self, text="Auto", variable=self._mode, value='auto')
            ToolTip(auto_radio, "Use automatic range")
            return auto_radio
        row0 = ttk.Frame(self)
        auto_radio = ttk.Radiobutton(row0, text="Auto", variable=self._mode, value='auto')
        ToolTip(auto_radio, "Use automatic range")
        self._include_ref = tk.BooleanVar(value=bool(self._data.get('include_ref', False)))
        self._ref_cb = ttk.Checkbutton(
            row0, text="+Ref", variable=self._include_ref, command=self._change_cb
        )
        ToolTip(self._ref_cb, "Also include reference spectrum in Auto range")
        auto_radio.pack(side='left')
        self._ref_cb.pack(side='left', padx=(6, 0))
        return row0

    def _setup_gui(self):
        """Setup GUI elements for the control."""
        mode = self._data.get('mode', self.DEFAULT_MODE)
        self._mode = tk.StringVar(
            value=self.DEFAULT_MODE if mode == 'vis' and not self._show_vis else mode
        )

        # --- Widgets ---
        row0_widget = self._build_auto_widget()
        fixed_radio = ttk.Radiobutton(self, text="Fixed:", variable=self._mode, value='fixed')
        ToolTip(fixed_radio, "Use fixed min..max")
        global_radio = ttk.Radiobutton(self, text="Global", variable=self._mode,
                                          value='global')
        ToolTip(global_radio,
                "Use global min..max range\n(all visible spectra considered)")

        if self._lim_fetcher is not None:
            to_fixed_label = ttk.Label(self, text="(→ Fixed)", anchor="center")
            to_fixed_label.bind("<Button-1>", self._on_to_fixed_click)
            ToolTip(to_fixed_label,
                    "Copy auto range min/max (full, not current view) to fixed range")

        fixed_widgets_frame = self._setup_fixed_spinboxes()

        if self._show_vis:
            vis_radio = ttk.Radiobutton(self, text="Vis", variable=self._mode, value='vis')
            ToolTip(vis_radio, "Use visible range "
                    f"({self.VISIBLE_SPECTRUM[0]}..{self.VISIBLE_SPECTRUM[1]} nm)")

        log_cb = None
        if self._show_log:
            self._log_scale = tk.BooleanVar(
                value=self._data.get('scale', self.DEFAULT_SCALE) == 'log'
            )
            log_cb = ttk.Checkbutton(
                self, text="Log", variable=self._log_scale, command=self._change_cb
            )
            ToolTip(log_cb, "Use logarithmic scale")

        # --- Layout ---
        if self._lim_fetcher is None:
            row0_widget.grid(row=0, column=0, sticky='w', padx=5, pady=2, columnspan=2)
        else:
            row0_widget.grid(row=0, column=0, sticky='w', padx=5, pady=2)
            to_fixed_label.grid(row=0, column=1, sticky='nsew', padx=5, pady=2)
        fixed_radio.grid(row=1, column=0, sticky='w', padx=5, pady=2)
        fixed_widgets_frame.grid(row=1, column=1, sticky='w', padx=5, pady=2)
        if self._show_vis and self._show_log:
            global_radio.grid(row=2, column=0, sticky='w', padx=5, pady=2)
            vis_radio.grid(row=2, column=1, sticky='', padx=5, pady=2)
            log_cb.grid(row=3, column=0, columnspan=2, sticky='', padx=5, pady=2)
        elif self._show_vis:
            global_radio.grid(row=2, column=0, sticky='w', padx=5, pady=2)
            vis_radio.grid(row=2, column=1, sticky='', padx=5, pady=2)
        elif self._show_log:
            global_radio.grid(row=2, column=0, sticky='w', padx=5, pady=2)
            log_cb.grid(row=2, column=1, sticky='', padx=5, pady=2)
        else:
            global_radio.grid(row=2, column=0, sticky='w', padx=5, pady=2, columnspan=2)

        self.columnconfigure(1, weight=1)
        self._mode.trace_add('write', self._on_mode_change)

    def _update_enabled_state(self):
        self._set_widgets_enabled(
            (self._fixed_min_spinbox, self._fixed_max_spinbox),
            self._mode.get() == 'fixed',
        )
        if self._ref_cb is not None:
            self._ref_cb.config(
                state=tk.NORMAL if self._mode.get() == 'auto' else tk.DISABLED
            )

    def _build_data(self):
        """Read current widget values into a state dict."""
        data = {
            'mode': self._mode.get(),
            'min': self._fixed_min_spinbox.get(),
            'max': self._fixed_max_spinbox.get(),
        }
        include_ref_var = getattr(self, '_include_ref', None)
        if include_ref_var is not None:
            data['include_ref'] = bool(include_ref_var.get())
        log_var = getattr(self, '_log_scale', None)
        if log_var is not None:
            data['scale'] = 'log' if log_var.get() else 'linear'
        return data

    def _set_fixed_bounds(self, lo, hi):
        """Set fixed (min, max) spinboxes in non-colliding order."""
        abs_lo, abs_hi = self._absolute_limits
        lo = max(abs_lo, min(abs_hi - self._min_gap, lo))
        hi = max(lo + self._min_gap, min(abs_hi, hi))
        if lo > self._fixed_max_spinbox.get() - self._min_gap:
            self._fixed_max_spinbox.set(hi)
            self._fixed_min_spinbox.set(lo)
        else:
            self._fixed_min_spinbox.set(lo)
            self._fixed_max_spinbox.set(hi)
        self._sync_spinboxes()

    def _on_to_fixed_click(self, _event):
        if self._lim_fetcher is not None:
            try:
                self._suppress_on_change = True
                self._mode.set('fixed')
                lim = self._lim_fetcher()
                if lim is not None:
                    self._set_fixed_bounds(lim[0], lim[1])
            finally:
                self._suppress_on_change = False
                self._change_cb()

    def _change_cb(self, *_args):
        """Callback for when any control value changes."""
        if self._suppress_on_change:
            return
        self._sync_spinboxes()
        super()._change_cb()
