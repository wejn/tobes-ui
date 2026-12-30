"""Common UI elements for the controls."""

import abc
import copy
from decimal import Decimal, InvalidOperation
import inspect
import math
import re
import tkinter as tk
from tkinter import font as tkfont, ttk

from tobes_ui.tooltip import ToolTip

_FLOAT_PARTIAL_RE = re.compile(r'^[+-]?((\d+\.?\d*|\.\d+)([eE][+-]?\d*)?|\.?)$')
LOG_MIN_HARD_FLOOR = 1e-12
LOG_MAX_DEFAULT = 1e9
_DEFAULT_MIN_FLOAT_STEP = 1e-12
_DEFAULT_MAX_STEP = 1e9


def _ui_dpi_scale(widget: tk.Misc) -> float:
    """Return HiDPI UI scale factor relative to 96 DPI (clamped to >= 1.0)."""
    try:
        return max(1.0, float(widget.winfo_fpixels('1i')) / 96.0)
    except (tk.TclError, ValueError, TypeError):
        return 1.0


def _clamp(val: float, min_val: float, max_val: float) -> float:
    return max(min_val, min(max_val, val))


def _to_decimal(val: float) -> Decimal:
    return Decimal(f'{float(val):.12g}')


def _decimal_add(val: float, delta: Decimal) -> float:
    """Add Decimal delta to float val without IEEE-754 representation artifacts."""
    try:
        return float(_to_decimal(val) + delta)
    except (InvalidOperation, ValueError, OverflowError):
        return float(val) + float(delta)


def format_step(step: float) -> str:
    """Return compact human-readable step label such as '±100', '±0.01', '±1e-6'."""
    if not math.isfinite(step) or step == 0:
        return '±0'
    abs_s = abs(float(step))
    exp = int(math.floor(math.log10(abs_s) + 1e-9))
    if -4 <= exp <= 5:
        return f'±{format(_to_decimal(abs_s).normalize(), "f")}'
    mant = abs_s / (10.0 ** exp)
    if abs(mant - round(mant)) < 1e-9:
        return f'±{int(round(mant))}e{exp}'
    return f'±{mant:.3g}e{exp}'


def _shift_step_value(
    cur_step: float,
    delta: int,
    *,
    allow_float: bool,
    min_step: float | None = None,
    max_step: float | None = None,
) -> float | int:
    """Multiply/divide linear step by 10 and clamp to allowed step bounds."""
    base = abs(float(cur_step)) if (math.isfinite(cur_step) and cur_step != 0) else 1.0
    factor = Decimal(10) if delta > 0 else Decimal('0.1')
    try:
        nxt = float(_to_decimal(base) * factor)
    except (InvalidOperation, ValueError, OverflowError):
        nxt = base * (10.0 if delta > 0 else 0.1)
    lo = float(min_step) if min_step is not None else (
        _DEFAULT_MIN_FLOAT_STEP if allow_float else 1.0
    )
    hi = float(max_step) if max_step is not None else _DEFAULT_MAX_STEP
    if not allow_float:
        lo = max(1.0, lo)
        hi = max(lo, hi)
        if delta < 0 and nxt < 1.0:
            return 1
        return int(round(_clamp(max(1.0, nxt), lo, hi)))
    hi = max(lo, hi)
    return _clamp(nxt, lo, hi)


def step_linear(  # pylint: disable=too-many-arguments
    val: float,
    direction: int,
    step: float,
    *,
    coarse: bool = False,
    fine: bool = False,
    allow_float: bool = True,
    min_val: float = -1e9,
    max_val: float = 1e9,
) -> float | int:
    """Step val linearly by step (×10 coarse, ÷10 fine) and clamp to [min_val, max_val]."""
    if direction == 0:
        return float(val) if allow_float else int(round(val))
    step_dir = 1 if direction > 0 else -1
    base_step = abs(float(step)) if (math.isfinite(step) and step != 0) else 1.0
    eff_dec = _to_decimal(base_step)
    if coarse:
        eff_dec *= Decimal(10)
    elif fine:
        eff_dec /= Decimal(10)
    if not allow_float:
        eff_dec = max(Decimal(1), eff_dec.to_integral_value())
    new_val = _decimal_add(float(val), eff_dec * step_dir)
    if new_val == 0.0:
        new_val = 0.0
    clamped = _clamp(new_val, float(min_val), float(max_val))
    return clamped if allow_float else int(round(clamped))


def _next_125(val: float, direction: int) -> float:
    """Return the next/previous value in the 1-2-5 × 10^k sequence."""
    exp = int(math.floor(math.log10(val)))
    mant = val / (10.0 ** exp)
    eps = 1e-9
    if mant >= 10.0 - eps:
        exp += 1
        mant = 1.0
    elif mant < 1.0 - eps:
        exp -= 1
        mant = 10.0 * mant

    seq = (1, 2, 5)
    if direction > 0:
        for mult in seq:
            if mult > mant + eps:
                return float(f'{mult}e{exp}')
        return float(f'1e{exp + 1}')

    for mult in reversed(seq):
        if mult < mant - eps:
            return float(f'{mult}e{exp}')
    return float(f'5e{exp - 1}')


def _step_log_fine(cur: float, log_v: float, step_dir: int, lo: float) -> float:
    """Step by 0.1x own decade magnitude (dropping from exact 10^k to 0.9x10^k)."""
    is_pow10 = abs(log_v - round(log_v)) < 1e-9
    exp = (int(round(log_v)) if (step_dir < 0 and is_pow10) else math.floor(log_v + 1e-9)) - 1
    new_val = _decimal_add(cur, (Decimal(10) ** exp) * step_dir)
    return new_val if new_val > 0 else lo


def step_log(  # pylint: disable=too-many-arguments
    val: float,
    direction: int,
    *,
    mode: str = '1-2-5',
    coarse: bool = False,
    fine: bool = False,
    min_val: float = LOG_MIN_HARD_FLOOR,
    max_val: float = LOG_MAX_DEFAULT,
) -> float:
    """Step a positive value multiplicatively on a logarithmic scale."""
    lo = max(LOG_MIN_HARD_FLOOR, float(min_val))
    hi = max(lo, float(max_val))
    cur = float(val) if math.isfinite(val) and val > 0 else lo
    if direction == 0:
        return _clamp(cur, lo, hi)
    step_dir = 1 if direction > 0 else -1
    log_v = math.log10(cur)

    if coarse or (mode == 'decade' and not fine):
        target_exp = math.floor(log_v + 1e-9) + 1 if step_dir > 0 else math.ceil(log_v - 1e-9) - 1
        new_val = float(f'1e{target_exp}')
    elif fine:
        new_val = _step_log_fine(cur, log_v, step_dir, lo)
    else:
        new_val = _next_125(cur, step_dir)

    return _clamp(new_val, lo, hi)


def _step_symlog_pos(  # pylint: disable=too-many-arguments
    mag: float,
    mag_dir: int,
    *,
    mode: str,
    coarse: bool,
    fine: bool,
    zero_step: float,
    max_abs: float,
) -> float:
    """Step a positive magnitude outward (+1) or toward zero (-1) on a symlog scale."""
    next_mag = step_log(
        mag,
        mag_dir,
        mode=mode,
        coarse=coarse,
        fine=fine,
        min_val=LOG_MIN_HARD_FLOOR,
        max_val=max(LOG_MIN_HARD_FLOOR, max_abs),
    )
    if mag_dir < 0:
        eps = zero_step * 1e-9
        if not fine and next_mag < zero_step - eps <= mag:
            return 0.0
        if mag <= LOG_MIN_HARD_FLOOR * (1.0 + 1e-9):
            return 0.0
    return next_mag


def step_symlog(  # pylint: disable=too-many-arguments
    val: float,
    direction: int,
    *,
    mode: str = '1-2-5',
    coarse: bool = False,
    fine: bool = False,
    min_val: float = -LOG_MAX_DEFAULT,
    max_val: float = LOG_MAX_DEFAULT,
    zero_step: float = 1e-6,
) -> float:
    """Step a signed value symmetrically on a logarithmic scale, crossing zero cleanly."""
    lo, hi = float(min_val), max(float(min_val), float(max_val))
    z_step = (
        max(LOG_MIN_HARD_FLOOR, float(zero_step))
        if math.isfinite(zero_step) and zero_step > 0.0
        else LOG_MIN_HARD_FLOOR
    )
    cur = float(val) if math.isfinite(val) else 0.0
    if direction == 0:
        return 0.0 if (res := _clamp(cur, lo, hi)) == 0.0 else res

    if cur == 0.0:
        new_val = (1 if direction > 0 else -1) * z_step
    else:
        new_val = math.copysign(
            _step_symlog_pos(
                abs(cur),
                (1 if direction > 0 else -1) if cur > 0.0 else (-1 if direction > 0 else 1),
                mode=mode,
                coarse=coarse,
                fine=fine,
                zero_step=z_step,
                max_abs=max(abs(lo), abs(hi), abs(cur), z_step),
            ),
            cur,
        )

    res = _clamp(new_val, lo, hi)
    return 0.0 if res == 0.0 else res


def _default_font_family(widget: tk.Misc) -> str:
    """Return the active family name of ``TkDefaultFont`` for tuple font specs."""
    try:
        family = tkfont.nametofont('TkDefaultFont', root=widget).actual('family')
        if family:
            return str(family)
    except (tk.TclError, RuntimeError):
        pass
    return 'TkDefaultFont'


class _StepStrip(tk.Canvas):  # pylint: disable=too-many-ancestors
    """Compact step-order indicator strip positioned directly above a spinbox."""

    def __init__(self, parent, *, scale: float, text_fn, tooltip_fn, on_shift) -> None:
        height = max(13, int(round(14 * scale)))
        super().__init__(
            parent,
            height=height,
            width=10,
            highlightthickness=0,
            bd=0,
            cursor='hand2',
            takefocus=0,
        )
        self._scale = scale
        self._text_fn = text_fn
        self._on_shift = on_shift
        self._focused = False
        self._disabled = False
        self._log_mode = False

        self.bind('<Configure>', lambda _e: self.redraw())
        self.bind('<Button-1>', lambda _e: self._on_shift(1))
        self.bind('<Button-3>', lambda _e: self._on_shift(-1))
        self.bind('<MouseWheel>', self._on_wheel)
        self.bind('<Button-4>', lambda _e: self._shift_and_break(1))
        self.bind('<Button-5>', lambda _e: self._shift_and_break(-1))
        ToolTip(self, tooltip_fn)

    def _shift_and_break(self, delta: int):
        self._on_shift(delta)
        return 'break'

    def _on_wheel(self, event):
        delta = int(getattr(event, 'delta', 0))
        if delta > 0:
            self._on_shift(1)
        elif delta < 0:
            self._on_shift(-1)
        return 'break'

    def set_state(self, *, focused: bool, disabled: bool, log_mode: bool) -> None:
        """Update visual focus/disabled/log flags and redraw."""
        self._focused = focused
        self._disabled = disabled
        self._log_mode = log_mode
        self.config(cursor='' if disabled else 'hand2')
        self.redraw()

    def redraw(self) -> None:
        """Redraw strip background, border, and centered step label."""
        self.delete('all')
        width = max(12, self.winfo_width())
        height = max(10, self.winfo_height())
        if self._disabled:
            bg, fg, border = '#e5e5e5', '#999999', '#c0c0c0'
        elif self._log_mode:
            bg = '#dff2ee' if self._focused else '#eef6f4'
            fg = '#165f52'
            border = '#2b8a78' if self._focused else '#9ac2b9'
        else:
            bg = '#e3f5e8' if self._focused else '#f7f7f7'
            fg = '#1b5e20' if self._focused else '#333333'
            border = '#2e9e4f' if self._focused else '#b5b5b5'

        self.create_rectangle(0, 0, width - 1, height - 1, fill=bg, outline=border, width=1)
        font_size = 7 if self._scale < 1.25 else 8
        weight = 'bold' if (self._focused and not self._disabled) else 'normal'
        self.create_text(
            width / 2,
            height / 2,
            text=self._text_fn(),
            fill=fg,
            font=(_default_font_family(self), font_size, weight),
        )


class ClampedSpinbox(ttk.Frame):  # pylint: disable=too-many-ancestors,too-many-instance-attributes
    """Spinbox that holds a number clamped to min_val, max_val range (inclusive)."""

    def __init__(self, parent, **kwargs):
        self._min_val = kwargs.pop('min_val', 0)
        self._max_val = kwargs.pop('max_val', 10)
        self._allow_float = kwargs.pop('allow_float', False)
        self._on_change = kwargs.pop('on_change', None)
        self._increment = kwargs.pop('increment', 1)
        self._min_step = kwargs.pop('min_step', None)
        self._max_step = kwargs.pop('max_step', None)
        self._show_step_strip = bool(kwargs.pop('show_step_strip', True))
        self._log_mode = bool(kwargs.pop('log_mode', False))
        self._log_allow_nonpositive = bool(kwargs.pop('log_allow_nonpositive', False))
        self._log_zero_step = float(kwargs.pop('log_zero_step', 1e-6))
        log_step_mode = kwargs.pop('log_step_mode', '1-2-5')
        self._log_step_mode = log_step_mode if log_step_mode in ('1-2-5', 'decade') else '1-2-5'
        self._user_step = None

        initial = kwargs.pop('initial', None)
        label_text = kwargs.pop('label_text', "")
        width = kwargs.pop('width', None)

        super().__init__(parent, **kwargs)

        init_val = initial if initial is not None else self.min_val
        self._value_var = tk.StringVar(value=self._format_value(init_val))
        self._last_valid = self._value_var.get()
        self._last_emitted = None
        self._in_get = False
        self._disabled = False
        self._focused = False

        spin_width = (
            width if width is not None
            else max(len(str(self.min_val)), len(str(self.max_val)))
        )

        has_label = bool(label_text)
        spin_col = 1 if has_label else 0
        spin_padx: tuple[int, int] | int = (5, 0) if has_label else 0

        self._strip: _StepStrip | None = None
        spin_row = 0
        if self._show_step_strip:
            self._strip = _StepStrip(
                self,
                scale=_ui_dpi_scale(self),
                text_fn=self._step_descriptor,
                tooltip_fn=self._strip_tooltip_text,
                on_shift=self._shift_step,
            )
            self._strip.grid(row=0, column=spin_col, sticky='ew', padx=spin_padx, pady=(0, 1))
            spin_row = 1

        if has_label:
            ttk.Label(self, text=label_text).grid(row=spin_row, column=0, sticky="w")

        # increment=0 lets bindings own stepping cleanly without Tcl double-stepping.
        self._spinbox = ttk.Spinbox(
            self,
            from_=self.min_val,
            to=self.max_val,
            textvariable=self._value_var,
            validate="key",
            validatecommand=(self.register(self._validate), "%P"),
            width=spin_width,
            increment=0,
        )
        self._spinbox.grid(row=spin_row, column=spin_col, sticky="ew", padx=spin_padx)
        self._bind_spinbox_events()
        self.grid_columnconfigure(0, weight=1)
        self._refresh_strip()

    def _bind_spinbox_events(self) -> None:
        sb = self._spinbox
        sb.bind("<Enter>", lambda _e: self.sync_config())
        sb.bind("<FocusIn>", self._on_focus_in)
        sb.bind("<FocusOut>", self._on_focus_out)
        sb.bind("<Return>", lambda _e: self._apply_value(lose_focus=True))

        sb.bind("<<Increment>>", lambda _e: self._perform_step(1))
        sb.bind("<<Decrement>>", lambda _e: self._perform_step(-1))

        for seq, direction in (
            ("<Up>", 1),
            ("<Shift-Up>", 1),
            ("<Control-Up>", 1),
            ("<Down>", -1),
            ("<Shift-Down>", -1),
            ("<Control-Down>", -1),
        ):
            sb.bind(seq, lambda e, d=direction: self._on_key_step(e, d))

        sb.bind("<MouseWheel>", self._on_wheel)
        sb.bind("<Button-4>", lambda e: self._on_wheel(e, 1))
        sb.bind("<Button-5>", lambda e: self._on_wheel(e, -1))
        sb.bind("<Control-comma>", lambda _e: self._shift_and_break(1))
        sb.bind("<Control-period>", lambda _e: self._shift_and_break(-1))

    @staticmethod
    def _mods(event) -> tuple[bool, bool]:
        state = int(getattr(event, 'state', 0))
        return bool(state & 0x0001), bool(state & 0x0004)

    def _on_focus_in(self, _event=None) -> None:
        self._focused = True
        self.sync_config()
        self._refresh_strip()

    def _on_focus_out(self, _event=None) -> None:
        self._focused = False
        self._apply_value()
        self._refresh_strip()

    def _on_key_step(self, event, direction: int):
        if self._disabled:
            return 'break'
        coarse, fine = self._mods(event)
        self._perform_step(direction, coarse=coarse, fine=fine)
        return 'break'

    def _on_wheel(self, event, direction_override: int | None = None):
        if self._disabled:
            return 'break'
        if direction_override is not None:
            direction = direction_override
        else:
            delta = int(getattr(event, 'delta', 0))
            direction = 1 if delta > 0 else (-1 if delta < 0 else 0)
        if direction != 0:
            coarse, fine = self._mods(event)
            self._perform_step(direction, coarse=coarse, fine=fine)
        return 'break'

    def _shift_and_break(self, delta: int):
        self._shift_step(delta)
        return 'break'

    def _shift_step(self, delta: int) -> None:
        if self._disabled:
            return
        if self._log_mode:
            target = 'decade' if delta > 0 else '1-2-5'
            if target == self._log_step_mode:
                target = '1-2-5' if self._log_step_mode == 'decade' else 'decade'
            self._log_step_mode = target
            self._refresh_strip()
            return
        cur = self.effective_step()
        self._user_step = _shift_step_value(
            cur,
            delta,
            allow_float=self._allow_float,
            min_step=self._min_step,
            max_step=self._max_step,
        )
        self._refresh_strip()

    def _step_descriptor(self) -> str:
        if self._log_mode:
            return 'log 1-2-5' if self._log_step_mode == '1-2-5' else 'log ×10'
        return format_step(self.effective_step())

    def _strip_tooltip_text(self) -> str:
        if self._log_mode:
            return (
                f'Log step: {self._log_step_mode}\n'
                'Click or scroll to toggle 1-2-5 / ×10\n'
                'Shift: ×10 decade | Ctrl: fine 0.1× | Ctrl+, / Ctrl+.'
            )
        return (
            f'Step: {format_step(self.effective_step())}\n'
            'Left-click: ×10 | Right-click: ÷10 | Scroll: change\n'
            'Shift: ×10 | Ctrl: ÷10 | Ctrl+, / Ctrl+.'
        )

    def _refresh_strip(self) -> None:
        if self._strip is not None:
            self._strip.set_state(
                focused=self._focused,
                disabled=self._disabled,
                log_mode=self._log_mode,
            )

    def _perform_step(self, direction: int, *, coarse: bool = False, fine: bool = False):
        if self._disabled:
            return self.get()
        self.sync_config()
        old_val = self.get()
        lo, hi = self.min_val, self.max_val
        if self._log_mode:
            if self._log_allow_nonpositive:
                new_val = step_symlog(
                    float(old_val),
                    direction,
                    mode=self._log_step_mode,
                    coarse=coarse,
                    fine=fine,
                    min_val=float(lo),
                    max_val=float(hi),
                    zero_step=self._log_zero_step,
                )
            else:
                new_val = step_log(
                    float(old_val),
                    direction,
                    mode=self._log_step_mode,
                    coarse=coarse,
                    fine=fine,
                    min_val=max(LOG_MIN_HARD_FLOOR, float(lo)),
                    max_val=float(hi),
                )
        else:
            new_val = step_linear(
                float(old_val),
                direction,
                float(self.effective_step()),
                coarse=coarse,
                fine=fine,
                allow_float=self._allow_float,
                min_val=float(lo),
                max_val=float(hi),
            )
        value_str = self._format_value(new_val)
        self._value_var.set(value_str)
        self._last_valid = value_str
        self._change_cb()
        self.sync_config()
        return new_val

    @property
    def min_val(self):
        """Minimal value of the spinbox."""
        return self._min_val() if callable(self._min_val) else self._min_val

    @min_val.setter
    def min_val(self, val):
        self._min_val = val

    @property
    def max_val(self):
        """Maximal value of the spinbox."""
        return self._max_val() if callable(self._max_val) else self._max_val

    @max_val.setter
    def max_val(self, val):
        self._max_val = val

    @property
    def increment(self):
        """Configured base step increment of the spinbox."""
        return self._increment() if callable(self._increment) else self._increment

    @increment.setter
    def increment(self, val):
        self._increment = val

    def effective_step(self):
        """Return active linear step (user override if set, else configured increment)."""
        return self._user_step if self._user_step is not None else self.increment

    def reset_user_step(self) -> None:
        """Clear any user-adjusted step override so dynamic increment applies again."""
        self._user_step = None
        self._refresh_strip()

    @property
    def log_mode(self) -> bool:
        """Whether multiplicative logarithmic stepping is active."""
        return self._log_mode

    def set_log_mode(  # pylint: disable=too-many-arguments
        self,
        enabled: bool,
        *,
        clamp_default: float = 1e-6,
        hard_min: float = LOG_MIN_HARD_FLOOR,
        allow_nonpositive: bool = False,
    ) -> bool:
        """Toggle log stepping mode; clamp non-positive values unless allow_nonpositive."""
        self._log_mode = bool(enabled)
        self._log_allow_nonpositive = bool(allow_nonpositive)
        self._log_zero_step = max(hard_min, float(clamp_default))
        clamped = False
        if self._log_mode and not self._log_allow_nonpositive:
            cur = self.get()
            if cur <= 0:
                target = max(hard_min, clamp_default)
                self.set(target)
                clamped = True
            elif cur < hard_min:
                self.set(hard_min)
                clamped = True
        self.sync_config()
        return clamped

    def sync_config(self):
        """Sync dynamic min_val, max_val, and strip display onto the underlying widgets."""
        self._spinbox.config(from_=self.min_val, to=self.max_val, increment=0)
        self._refresh_strip()

    def _format_value(self, value) -> str:
        """Format numeric value compactly for display in the spinbox."""
        if self._allow_float:
            fval = float(value)
            if fval == 0.0:
                fval = 0.0  # avoid '-0'
            return f"{fval:.6g}"
        return str(int(value))

    @property
    def disabled(self):
        """Is the spinbox disabled?"""
        return self._disabled

    @disabled.setter
    def disabled(self, val):
        new_disabled = bool(val)
        if new_disabled and not self._disabled:
            self._commit_text()
        self._disabled = new_disabled
        self._spinbox.config(state="disabled" if self._disabled else "normal")
        self._refresh_strip()

    @property
    def on_change(self):
        "Getter for on_change."
        return self._on_change

    @on_change.setter
    def on_change(self, proc):
        "Setter for on_change."
        self._on_change = proc

    def _validate(self, new_value):
        """Per-keystroke validation - allow valid partial numeric input."""
        if new_value in ("", "-"):
            return True
        if self._allow_float:
            return bool(_FLOAT_PARTIAL_RE.match(new_value))
        return new_value.lstrip("-").isdigit()

    def _parse_text(self, text: str) -> float | int:
        if self._allow_float:
            val = float(text)
            if not math.isfinite(val):
                raise ValueError(f"Non-finite float: {text!r}")
            return val
        return int(text)

    def _last_valid_value(self) -> float | int:
        last_valid = getattr(self, '_last_valid', None)
        if last_valid is not None and last_valid != '':
            try:
                return self._parse_text(last_valid)
            except (ValueError, TypeError):
                pass
        return float(self.min_val) if self._allow_float else int(self.min_val)

    def _commit_text(self) -> None:
        """Clamp/restore entry text to a valid formatted value without emitting on_change."""
        value = self.get()
        value_str = self._format_value(value)
        self._value_var.set(value_str)
        self._last_valid = value_str
        self._spinbox.selection_clear()
        self._spinbox.icursor(tk.END)

    def _apply_value(self, lose_focus=False):
        """Apply and clamp value, trigger on_change."""
        if lose_focus:
            self.focus()
        self.sync_config()
        self._commit_text()
        self._change_cb()
        self.sync_config()

    def _change_cb(self, *args):
        """Change callback, to be executed when spinbox changes."""
        if self._on_change:
            value = self.get()
            if self._last_emitted is None or self._last_emitted != value:
                self._last_emitted = value
                self._on_change(value)

    def get(self):
        """Return current numeric value, clamped to [min_val, max_val]."""
        if getattr(self, '_in_get', False):
            return self._last_valid_value()
        self._in_get = True
        try:
            try:
                val = self._parse_text(self._value_var.get())
            except (ValueError, TypeError):
                val = self._last_valid_value()
            lo, hi = self.min_val, self.max_val
            hi = max(hi, lo)
            clamped = max(lo, min(hi, val))
            return float(clamped) if self._allow_float else int(round(clamped))
        finally:
            self._in_get = False

    def set(self, value):
        """Set value programmatically (clamped)."""
        self.sync_config()
        value = float(value) if self._allow_float else int(value)
        value = max(self.min_val, min(self.max_val, value))
        value_str = self._format_value(value)
        self._value_var.set(value_str)
        self._last_valid = value_str
        self._change_cb()
        self.sync_config()

    def spinbox(self):
        """Get the underlying spinbox. Used (mainly?) for focus."""
        return self._spinbox


class ControlPanel(ttk.LabelFrame, abc.ABC):  # pylint: disable=too-many-ancestors
    """Control panel template."""

    DEFAULT_DATA: dict | None = None

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if not inspect.isabstract(cls) and cls.DEFAULT_DATA is None:
            raise TypeError(f"{cls.__name__} must define DEFAULT_DATA")

    def __init__(self, parent, text=None, on_change=None, **kwargs):
        data = kwargs.pop('data', None)
        self._data = (
            copy.deepcopy(dict(self.__class__.DEFAULT_DATA))
            if data is None
            else copy.deepcopy(dict(data))
        )
        self._suppress_on_change = True
        super().__init__(parent, text=text or f'{self.__class__.__name__}', pad=5, **kwargs)

        self.on_change = on_change
        self._setup_gui()
        self._update_enabled_state()
        self._data = self._build_data()
        self._suppress_on_change = False

    @abc.abstractmethod
    def _setup_gui(self):
        """Setup GUI elements for the control."""

    def _update_enabled_state(self):
        """Sync child widget enabled/disabled states to current control values."""

    def _on_mode_change(self, *_args):
        """Update enabled widget states and emit change callback."""
        self._update_enabled_state()
        self._change_cb()

    def _build_data(self):
        """Read current widget values into a state dict."""
        return self._data

    def _change_cb(self, *_args):
        """Callback for when any control value changes."""
        if self._suppress_on_change:
            return
        self._data = self._build_data()
        if self.on_change:
            self.on_change(self._data)

    @staticmethod
    def _set_widgets_enabled(widgets, enabled: bool):
        """Enable or disable widgets (using .disabled when available, else children)."""
        state = tk.NORMAL if enabled else tk.DISABLED
        for widget in widgets:
            if hasattr(widget, 'disabled'):
                widget.disabled = not enabled
                continue
            for child in widget.winfo_children():
                try:
                    child.config(state=state)
                except tk.TclError:
                    pass

    @property
    def on_change(self):
        """Get on_change callback."""
        return self._on_change

    @on_change.setter
    def on_change(self, proc):
        """Set on_change callback."""
        self._on_change = proc

    @property
    def controls_state(self):
        """Getter for the state that on_change emits."""
        return self._data
