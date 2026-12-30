"""Panels with axis controls."""

from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR
import math
import tkinter as tk
from tkinter import ttk

from tobes_ui.controls.common import ClampedSpinbox, ControlPanel, LOG_MIN_HARD_FLOOR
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


def round_bound_outward(val: float, *, up: bool, sig_figs: int = 4) -> float:
    """Round a finite float outward to ``sig_figs`` significant figures using Decimal."""
    fval = float(val)
    if not math.isfinite(fval):
        return fval
    if fval == 0.0:
        return 0.0
    try:
        dec = Decimal(f'{fval:.12g}')
        if dec == 0:
            return 0.0
        quantum = Decimal(1).scaleb(dec.adjusted() - (max(1, int(sig_figs)) - 1))
        mode = ROUND_CEILING if up else ROUND_FLOOR
        res = float(dec.quantize(quantum, rounding=mode))
        return 0.0 if res == 0.0 else res
    except (InvalidOperation, ValueError, OverflowError):
        return fval


class AxisControl(ControlPanel):  # pylint: disable=too-many-ancestors,too-many-instance-attributes
    """Control for given axis display mode."""

    VISIBLE_SPECTRUM = (380, 780)
    DEFAULT_MODE = 'auto'
    DEFAULT_SCALE = 'linear'
    VALID_SCALES = ('linear', 'log')
    LOG_MIN_DEFAULT = 1e-6
    LOG_HARD_MIN = LOG_MIN_HARD_FLOOR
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

    def _is_log(self) -> bool:
        """Return True when this control is currently configured for logarithmic scale."""
        log_var = getattr(self, '_log_scale', None)
        return log_var is not None and bool(log_var.get())

    def _effective_abs_min(self) -> float:
        """Return configured lower bound (symlog accepts negative and zero values)."""
        return self._absolute_limits[0]

    def _effective_gap(self, ref_val: float) -> float:
        """Return minimum separation between min and max spinboxes."""
        if self._is_log():
            return min(float(self._min_gap), max(1e-15, abs(float(ref_val)) * 1e-6))
        return self._min_gap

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

    def _reset_spinbox_user_steps(self):
        """Clear manual step overrides on both spinboxes after auto-copying bounds."""
        for sb in (self._fixed_min_spinbox, self._fixed_max_spinbox):
            if hasattr(sb, 'reset_user_step'):
                sb.reset_user_step()

    def _sync_log_mode(self):
        """Sync symmetric log stepping mode on both spinboxes without clamping negatives."""
        is_log = self._is_log()
        for sb in (self._fixed_min_spinbox, self._fixed_max_spinbox):
            if hasattr(sb, 'set_log_mode'):
                sb.set_log_mode(
                    is_log,
                    clamp_default=self.LOG_MIN_DEFAULT,
                    hard_min=self.LOG_HARD_MIN,
                    allow_nonpositive=True,
                )
        self._sync_spinboxes()

    def _setup_fixed_spinboxes(self):
        """Create and wire the min/max ClampedSpinbox widgets inside a frame."""
        frame = ttk.Frame(self)
        initial_min = self._data.get('min', self._absolute_limits[0])
        self._fixed_min_spinbox = ClampedSpinbox(frame,
                                                 min_val=self._effective_abs_min,
                                                 max_val=self._absolute_limits[1],
                                                 initial=initial_min,
                                                 allow_float=self._allow_float,
                                                 width=self._spinbox_width,
                                                 on_change=self._change_cb)
        initial_max = self._data.get('max', self._absolute_limits[1])
        self._fixed_max_spinbox = ClampedSpinbox(frame,
                                                 min_val=self._effective_abs_min,
                                                 max_val=self._absolute_limits[1],
                                                 initial=initial_max,
                                                 allow_float=self._allow_float,
                                                 width=self._spinbox_width,
                                                 on_change=self._change_cb)
        self._fixed_min_spinbox.max_val = lambda: (
            min(self._fixed_max_spinbox.get(), self._absolute_limits[1])
            - self._effective_gap(self._fixed_max_spinbox.get())
        )
        self._fixed_max_spinbox.min_val = lambda: (
            max(self._fixed_min_spinbox.get(), self._effective_abs_min())
            + self._effective_gap(self._fixed_min_spinbox.get())
        )
        self._fixed_min_spinbox.increment = self._current_increment
        self._fixed_max_spinbox.increment = self._current_increment
        self._sync_spinboxes()

        self._fixed_min_spinbox.grid(row=0, column=0, sticky="w")
        ToolTip(self._fixed_min_spinbox, "Min for the axis")

        ttk.Label(frame, text="..").grid(row=0, column=1, sticky="se", padx=2, pady=3)

        self._fixed_max_spinbox.grid(row=0, column=2, sticky="w")
        ToolTip(self._fixed_max_spinbox, "Max for the axis")
        return frame

    def _build_row0_right(self):
        """Build the column-1 widget for row 0 (+Ref and/or → Fixed), or None."""
        has_to_fixed = self._lim_fetcher is not None
        if not has_to_fixed and not self._show_include_ref:
            return None, ''
        both = has_to_fixed and self._show_include_ref
        parent = ttk.Frame(self) if both else self

        if self._show_include_ref:
            self._include_ref = tk.BooleanVar(value=bool(self._data.get('include_ref', False)))
            self._ref_cb = ttk.Checkbutton(
                parent, text="+Ref", variable=self._include_ref, command=self._change_cb
            )
            ToolTip(self._ref_cb, "Also include reference spectrum in Auto range")

        to_fixed_label = None
        if has_to_fixed:
            to_fixed_label = ttk.Label(parent, text="(→ Fixed)", anchor="center")
            to_fixed_label.bind("<Button-1>", self._on_to_fixed_click)
            ToolTip(
                to_fixed_label,
                "Copy auto range min/max (full, not current view) to fixed range",
            )

        if both:
            self._ref_cb.pack(side='left')
            to_fixed_label.pack(side='right')
            return parent, 'ew'
        if self._show_include_ref:
            return self._ref_cb, 'w'
        return to_fixed_label, 'nsew'

    def _setup_gui(self):
        """Setup GUI elements for the control."""
        mode = self._data.get('mode', self.DEFAULT_MODE)
        self._mode = tk.StringVar(
            value=self.DEFAULT_MODE if mode == 'vis' and not self._show_vis else mode
        )

        # --- Widgets ---
        auto_radio = ttk.Radiobutton(self, text="Auto", variable=self._mode, value='auto')
        ToolTip(auto_radio, "Use automatic range")
        row0_right, row0_right_sticky = self._build_row0_right()

        fixed_radio = ttk.Radiobutton(self, text="Fixed:", variable=self._mode, value='fixed')
        ToolTip(fixed_radio, "Use fixed min..max")
        global_radio = ttk.Radiobutton(self, text="Global", variable=self._mode,
                                          value='global')
        ToolTip(global_radio,
                "Use global min..max range\n(all visible spectra considered)")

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
                self, text="Log", variable=self._log_scale, command=self._on_log_toggle
            )
            ToolTip(log_cb, "Use symmetric logarithmic scale")

        # --- Layout ---
        if row0_right is None:
            auto_radio.grid(row=0, column=0, sticky='w', padx=5, pady=2, columnspan=2)
        else:
            auto_radio.grid(row=0, column=0, sticky='w', padx=5, pady=2)
            row0_right.grid(row=0, column=1, sticky=row0_right_sticky, padx=5, pady=2)
        fixed_radio.grid(row=1, column=0, sticky='sw', padx=5, pady=3)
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
        if self._is_log():
            self._sync_log_mode()

    def _on_log_toggle(self):
        try:
            self._suppress_on_change = True
            self._sync_log_mode()
        finally:
            self._suppress_on_change = False
            self._change_cb()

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

    def _set_fixed_bounds(self, lo, hi, *, reset_steps: bool = True):
        """Set fixed (min, max) spinboxes in non-colliding order."""
        abs_lo = self._effective_abs_min()
        abs_hi = self._absolute_limits[1]
        hi = max(abs_lo + self._effective_gap(abs_lo), min(abs_hi, hi))
        gap = self._effective_gap(hi)
        lo = max(abs_lo, min(hi - gap, lo))
        hi = max(lo + self._effective_gap(lo), min(abs_hi, hi))
        if lo > self._fixed_max_spinbox.get() - self._effective_gap(self._fixed_max_spinbox.get()):
            self._fixed_max_spinbox.set(hi)
            self._fixed_min_spinbox.set(lo)
        else:
            self._fixed_min_spinbox.set(lo)
            self._fixed_max_spinbox.set(hi)
        if reset_steps:
            self._reset_spinbox_user_steps()
        self._sync_spinboxes()

    def _snap_to_fixed_bounds(self, lo: float, hi: float) -> tuple[float, float]:
        """Round auto limits outward so (→ Fixed) bounds enclose the range cleanly."""
        if self._allow_float:
            return (round_bound_outward(lo, up=False), round_bound_outward(hi, up=True))
        return (
            math.floor(lo) if math.isfinite(lo) else lo,
            math.ceil(hi) if math.isfinite(hi) else hi,
        )

    def _on_to_fixed_click(self, _event):
        if self._lim_fetcher is not None:
            try:
                self._suppress_on_change = True
                self._mode.set('fixed')
                lim = self._lim_fetcher()
                if lim is not None:
                    lo, hi = self._snap_to_fixed_bounds(lim[0], lim[1])
                    self._set_fixed_bounds(lo, hi, reset_steps=True)
            finally:
                self._suppress_on_change = False
                self._change_cb()

    def _change_cb(self, *_args):
        """Callback for when any control value changes."""
        if self._suppress_on_change:
            return
        self._suppress_on_change = True
        try:
            self._sync_log_mode()
        finally:
            self._suppress_on_change = False
        super()._change_cb()
