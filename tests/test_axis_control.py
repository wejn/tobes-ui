"""Headless unit tests for AxisControl, compute_axis_increment, and ClampedSpinbox."""

# pylint: disable=missing-function-docstring,missing-class-docstring

import math

import pytest

from tobes_ui.controls.axis_control import (
    AxisControl,
    compute_axis_increment,
    round_bound_outward,
)
from tobes_ui.controls.common import ClampedSpinbox


def test_compute_axis_increment_scales_across_orders_of_magnitude():
    assert compute_axis_increment(0.0069) == pytest.approx(1e-4)
    assert compute_axis_increment(0.4606) == pytest.approx(1e-2)
    assert compute_axis_increment(4.0994) == pytest.approx(0.1)
    assert compute_axis_increment(9.8497) == pytest.approx(0.1)
    assert compute_axis_increment(22715.5) == pytest.approx(1000.0)
    assert compute_axis_increment(65535.0) == pytest.approx(1000.0)
    assert compute_axis_increment(1e-7, min_gap=1e-6) == pytest.approx(1e-6)
    assert compute_axis_increment(0.0) == pytest.approx(1.0)
    assert compute_axis_increment(float('nan')) == pytest.approx(1.0)
    for span, expected in (
        (10000, 1000),
        (370, 10),
        (50, 1),
        (5, 1),
        (0, 1),
        (float('nan'), 1),
    ):
        inc = compute_axis_increment(span, allow_float=False)
        assert isinstance(inc, int) and not isinstance(inc, bool)
        assert inc == expected
    inc_floor = compute_axis_increment(5, allow_float=False, min_gap=5)
    assert isinstance(inc_floor, int) and not isinstance(inc_floor, bool)
    assert inc_floor == 5


def test_axis_control_set_fixed_bounds_handles_small_floats_negatives_and_jumps():
    class _ClampedStub:
        def __init__(self, initial, allow_float=True):
            self._val = float(initial) if allow_float else int(initial)
            self._allow_float = allow_float
            self.min_val = -1e6
            self.max_val = 1e9
            self.synced = 0

        def _resolve(self, v):
            return v() if callable(v) else v

        def get(self):
            return self._val

        def set(self, val):
            val = float(val) if self._allow_float else int(val)
            lo = self._resolve(self.min_val)
            hi = self._resolve(self.max_val)
            self._val = max(lo, min(hi, val))

        def sync_config(self):
            self.synced += 1

    def _make_ctrl(init_lo, init_hi, *, allow_float=True, abs_limits=(-1e6, 1e9)):
        ctrl = AxisControl.__new__(AxisControl)
        ctrl._allow_float = allow_float  # pylint: disable=protected-access
        ctrl._min_gap = 1e-6 if allow_float else 1  # pylint: disable=protected-access
        ctrl._absolute_limits = abs_limits  # pylint: disable=protected-access
        ctrl._increment = None  # pylint: disable=protected-access
        min_sb = _ClampedStub(init_lo, allow_float=allow_float)
        max_sb = _ClampedStub(init_hi, allow_float=allow_float)
        min_sb.min_val = abs_limits[0]
        max_sb.max_val = abs_limits[1]
        min_sb.max_val = (
            lambda: min(max_sb.get(), abs_limits[1]) - ctrl._min_gap  # pylint: disable=protected-access
        )
        max_sb.min_val = (
            lambda: max(min_sb.get(), abs_limits[0]) + ctrl._min_gap  # pylint: disable=protected-access
        )
        ctrl._fixed_min_spinbox = min_sb  # pylint: disable=protected-access
        ctrl._fixed_max_spinbox = max_sb  # pylint: disable=protected-access
        return ctrl

    # 1. Sub-1.0 irradiance spectrum (like examples/lcd-screen.json: 0.0..0.0069)
    y_ctrl = _make_ctrl(0.0, 65535.0, allow_float=True)
    y_ctrl._set_fixed_bounds(0.0, 0.007245)  # pylint: disable=protected-access
    assert y_ctrl._fixed_min_spinbox.get() == pytest.approx(0.0)  # pylint: disable=protected-access
    assert y_ctrl._fixed_max_spinbox.get() == pytest.approx(0.007245)  # pylint: disable=protected-access
    assert y_ctrl._current_increment() == pytest.approx(1e-4)  # pylint: disable=protected-access

    # 2. Negative dark-corrected baseline
    y_ctrl._set_fixed_bounds(-50.0, 450.0)  # pylint: disable=protected-access
    assert y_ctrl._fixed_min_spinbox.get() == pytest.approx(-50.0)  # pylint: disable=protected-access
    assert y_ctrl._fixed_max_spinbox.get() == pytest.approx(450.0)  # pylint: disable=protected-access
    assert y_ctrl._current_increment() == pytest.approx(10.0)  # pylint: disable=protected-access

    # 3. Non-colliding upward jump (400..500 -> 600..900) must NOT clamp min to 499
    x_ctrl = _make_ctrl(400, 500, allow_float=False, abs_limits=(0, 10000))
    x_ctrl._set_fixed_bounds(600, 900)  # pylint: disable=protected-access
    assert x_ctrl._fixed_min_spinbox.get() == 600  # pylint: disable=protected-access
    assert x_ctrl._fixed_max_spinbox.get() == 900  # pylint: disable=protected-access

    # 4. Non-colliding downward jump (600..900 -> 100..200)
    x_ctrl._set_fixed_bounds(100, 200)  # pylint: disable=protected-access
    assert x_ctrl._fixed_min_spinbox.get() == 100  # pylint: disable=protected-access
    assert x_ctrl._fixed_max_spinbox.get() == 200  # pylint: disable=protected-access


def test_clamped_spinbox_float_validation_formatting_and_callable_increment():
    sb = ClampedSpinbox.__new__(ClampedSpinbox)
    sb._allow_float = True  # pylint: disable=protected-access
    sb.increment = lambda: 0.01

    assert float(sb.increment) == pytest.approx(0.01)

    for valid in ('', '-', '.', '-.', '.005', '0.005', '1e', '1e-', '1e+', '1e-3', '-2.5E+4'):
        assert sb._validate(valid) is True, f"expected {valid!r} to be allowed"  # pylint: disable=protected-access

    for invalid in ('abc', '1.2.3', '.e5', 'e5', '1e2e3', '1e2.5', '--1'):
        assert sb._validate(invalid) is False, f"expected {invalid!r} to be rejected"  # pylint: disable=protected-access

    assert sb._format_value(0.007245000000000001) == '0.007245'  # pylint: disable=protected-access
    assert sb._format_value(-0.0) == '0'  # pylint: disable=protected-access
    assert sb._format_value(65535.0) == '65535'  # pylint: disable=protected-access
    assert sb._format_value(38079.5216) == '38079.5'  # pylint: disable=protected-access


def test_visible_spectrum_follows_iso_20473():
    assert AxisControl.VISIBLE_SPECTRUM == (380, 780)


def test_format_step_step_linear_and_step_log():
    from tobes_ui.controls.common import (  # pylint: disable=import-outside-toplevel
        format_step,
        step_linear,
        step_log,
    )

    assert format_step(100.0) == '±100'
    assert format_step(1.0) == '±1'
    assert format_step(0.5) == '±0.5'
    assert format_step(0.01) == '±0.01'
    assert format_step(1e-6) == '±1e-6'
    assert format_step(0.0) == '±0'

    # Linear stepping with modifiers and Decimal precision
    assert step_linear(10.0, 1, 1.0) == pytest.approx(11.0)
    assert step_linear(10.0, -1, 1.0) == pytest.approx(9.0)
    assert step_linear(10.0, 1, 1.0, coarse=True) == pytest.approx(20.0)
    assert step_linear(10.0, 1, 1.0, fine=True) == pytest.approx(10.1)
    assert step_linear(0.1, 1, 0.1) == pytest.approx(0.2)
    assert step_linear(0.3, -1, 0.1) == pytest.approx(0.2)
    assert step_linear(550, 1, 10, allow_float=False, min_val=0, max_val=1000) == 560
    assert step_linear(550, 1, 1, fine=True, allow_float=False, min_val=0, max_val=1000) == 551

    # Log stepping: 1-2-5 default, decade coarse/mode, fine 0.1x, clamping
    assert step_log(1e-6, 1) == pytest.approx(2e-6)
    assert step_log(2e-6, 1) == pytest.approx(5e-6)
    assert step_log(5e-6, 1) == pytest.approx(1e-5)
    assert step_log(1e-6, -1) == pytest.approx(5e-7)
    assert step_log(3.7, 1) == pytest.approx(5.0)
    assert step_log(3.7, -1) == pytest.approx(2.0)
    assert step_log(1.0, 1, coarse=True) == pytest.approx(10.0)
    assert step_log(1.0, -1, coarse=True) == pytest.approx(0.1)
    assert step_log(1.0, 1, mode='decade') == pytest.approx(10.0)
    assert step_log(1.0, -1, mode='decade') == pytest.approx(0.1)
    assert step_log(1.0, 1, fine=True) == pytest.approx(1.1)
    assert step_log(1.0, -1, fine=True) == pytest.approx(0.9)
    assert step_log(0.1, -1, fine=True) == pytest.approx(0.09)
    assert step_log(1e-12, -1, min_val=1e-12) == pytest.approx(1e-12)
    assert step_log(1e-12, -1, fine=True, min_val=1e-12) == pytest.approx(1e-12)
    assert step_log(1e9, 1, max_val=1e9) == pytest.approx(1e9)


def test_step_symlog():
    from tobes_ui.controls.common import step_symlog  # pylint: disable=import-outside-toplevel

    assert step_symlog(0.0, 1, zero_step=1e-6) == pytest.approx(1e-6)
    assert step_symlog(0.0, -1, zero_step=1e-6) == pytest.approx(-1e-6)
    assert step_symlog(1e-6, -1, zero_step=1e-6) == 0.0
    assert step_symlog(-1e-6, 1, zero_step=1e-6) == 0.0
    assert step_symlog(1e-6, 1, zero_step=1e-6) == pytest.approx(2e-6)
    assert step_symlog(-1e-6, -1, zero_step=1e-6) == pytest.approx(-2e-6)
    assert step_symlog(-2.0, 1) == pytest.approx(-1.0)
    assert step_symlog(-2.0, -1) == pytest.approx(-5.0)
    assert step_symlog(-1.0, 1, coarse=True) == pytest.approx(-0.1)
    assert step_symlog(-1.0, -1, mode='decade') == pytest.approx(-10.0)
    assert step_symlog(-1.0, 1, fine=True) == pytest.approx(-0.9)
    assert step_symlog(-1.0, -1, fine=True) == pytest.approx(-1.1)
    assert step_symlog(1e-8, 1, zero_step=1e-6) == pytest.approx(2e-8)
    assert step_symlog(1e-8, -1, zero_step=1e-6) == pytest.approx(5e-9)
    assert step_symlog(-1e-8, 1, zero_step=1e-6) == pytest.approx(-5e-9)
    assert step_symlog(1e-12, -1, zero_step=1e-6) == 0.0
    assert step_symlog(-1e-12, 1, zero_step=1e-6) == 0.0
    assert step_symlog(-1e6, -1, min_val=-1e6) == pytest.approx(-1e6)
    assert step_symlog(1e9, 1, max_val=1e9) == pytest.approx(1e9)
    zero_norm = step_symlog(-0.0, 0)
    assert zero_norm == 0.0 and math.copysign(1.0, zero_norm) > 0.0


def test_round_bound_outward_preserves_containment_and_clean_digits():
    # Dirty absorbance / irradiance / count bounds round outward to 4 sig figs
    assert round_bound_outward(-0.18473928, up=False) == pytest.approx(-0.1848)
    assert round_bound_outward(2.3418273, up=True) == pytest.approx(2.342)
    assert round_bound_outward(0.0, up=False) == 0.0
    assert round_bound_outward(0.007245123, up=True) == pytest.approx(0.007246)
    assert round_bound_outward(65535.0, up=True) == pytest.approx(65540.0)
    assert round_bound_outward(65535.0, up=False) == pytest.approx(65530.0)

    # Exact clean values remain unchanged without binary-float drift
    for exact in (-25.0, 100.0, 0.007245, 0.3):
        assert round_bound_outward(exact, up=False) == exact
        assert round_bound_outward(exact, up=True) == exact

    # Carry across powers of 10
    assert round_bound_outward(0.99999, up=True) == 1.0
    assert round_bound_outward(-9.9999, up=False) == -10.0

    # Scientific magnitudes
    assert round_bound_outward(-1.23456e-7, up=False) == pytest.approx(-1.235e-7)

    # Tight nonzero offset span stays strictly ordered and enclosing
    lo, hi = 1.000001, 1.000002
    lo_r = round_bound_outward(lo, up=False)
    hi_r = round_bound_outward(hi, up=True)
    assert lo_r <= lo < hi <= hi_r

    # Zero / -0.0 normalize to +0.0; non-finite values pass through safely
    for zval in (0.0, -0.0):
        for up in (False, True):
            zres = round_bound_outward(zval, up=up)
            assert zres == 0.0 and math.copysign(1.0, zres) > 0.0
    assert math.isnan(round_bound_outward(float('nan'), up=True))
    assert round_bound_outward(float('inf'), up=True) == float('inf')
    assert round_bound_outward(float('-inf'), up=False) == float('-inf')
