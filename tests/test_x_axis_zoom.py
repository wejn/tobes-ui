"""Tests for XAxisZoomControl redraw suppression and scrollbar behavior."""

import tkinter as tk

import pytest

from tobes_ui.controls.x_axis_zoom import XAxisZoomControl

# pylint: disable=missing-function-docstring,missing-class-docstring,protected-access


class _SpyCanvas:
    def __init__(self):
        self.draw_idle_calls = 0

    def draw_idle(self):
        self.draw_idle_calls += 1

    def reset_calls(self):
        self.draw_idle_calls = 0


class _SpyAxis:
    def __init__(self, xlim=(0.0, 1000.0)):
        self._xlim = tuple(float(v) for v in xlim)
        self.set_xlim_calls = []

    def get_xlim(self):
        return self._xlim

    def set_xlim(self, lim):
        self._xlim = tuple(float(v) for v in lim)
        self.set_xlim_calls.append(self._xlim)

    def reset_calls(self):
        self.set_xlim_calls.clear()


@pytest.fixture(name='tk_root')
def _tk_root_fixture():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    yield root
    root.destroy()


def _make_control(tk_root, xlim=(0.0, 1000.0)):
    canvas = _SpyCanvas()
    axis = _SpyAxis(xlim=xlim)
    ctrl = XAxisZoomControl(tk_root, canvas, axis)
    return ctrl, canvas, axis


def test_init_does_not_redraw(tk_root):
    ctrl, canvas, axis = _make_control(tk_root)
    assert canvas.draw_idle_calls == 0
    assert not axis.set_xlim_calls
    assert ctrl.showing_all is True


def test_update_limits_redraw_false_does_not_redraw_when_zoomed(tk_root):
    ctrl, canvas, axis = _make_control(tk_root, xlim=(0.0, 1000.0))
    ctrl.zoom_in(center=400.0)
    canvas.reset_calls()
    axis.reset_calls()

    ctrl.update_limits(xlim=(0.0, 1200.0), reset_zoom=False, redraw=False)

    assert canvas.draw_idle_calls == 0
    assert len(axis.set_xlim_calls) == 1
    assert axis.get_xlim() == pytest.approx(tuple(ctrl.xlim))
    assert ctrl._scrollbar.get() == pytest.approx(25.0)


def test_update_limits_redraw_true_draws_once_when_zoomed(tk_root):
    ctrl, canvas, axis = _make_control(tk_root, xlim=(0.0, 1000.0))
    ctrl.zoom_in(center=400.0)
    canvas.reset_calls()
    axis.reset_calls()

    ctrl.update_limits(xlim=(0.0, 1200.0), reset_zoom=False, redraw=True)

    assert canvas.draw_idle_calls == 1
    assert len(axis.set_xlim_calls) == 1
    assert axis.get_xlim() == pytest.approx(tuple(ctrl.xlim))


def test_zoom_in_and_zoom_out_draw_once(tk_root):
    ctrl, canvas, _axis = _make_control(tk_root, xlim=(0.0, 1000.0))

    ctrl.zoom_in(center=400.0)
    assert canvas.draw_idle_calls == 1

    canvas.reset_calls()
    ctrl.zoom_in(center=400.0)
    assert canvas.draw_idle_calls == 1

    canvas.reset_calls()
    ctrl.zoom_out(center=400.0)
    assert canvas.draw_idle_calls == 1
    assert ctrl.showing_all is False

    canvas.reset_calls()
    ctrl.zoom_out(center=400.0)
    assert canvas.draw_idle_calls == 1
    assert ctrl.showing_all is True


def test_toggling_disabled_while_zoomed_does_not_redraw(tk_root):
    ctrl, canvas, _axis = _make_control(tk_root, xlim=(0.0, 1000.0))
    ctrl.zoom_in(center=400.0)
    expected_thumb = ctrl._scrollbar.get()
    assert expected_thumb == pytest.approx(40.0)

    canvas.reset_calls()
    ctrl.disabled = True
    assert canvas.draw_idle_calls == 0
    assert ctrl._scrollbar.get() == 0

    ctrl.disabled = False
    assert canvas.draw_idle_calls == 0
    assert ctrl._scrollbar.get() == pytest.approx(expected_thumb)


def test_scroll_by_and_user_scale_set_redraw_once(tk_root):
    ctrl, canvas, _axis = _make_control(tk_root, xlim=(0.0, 1000.0))
    ctrl.zoom_in(center=400.0)
    initial_left = ctrl.xlim[0]

    canvas.reset_calls()
    ctrl.scroll_by(10)
    assert canvas.draw_idle_calls == 1
    assert ctrl.xlim[0] > initial_left
    assert ctrl._scrollbar.get() == pytest.approx(50.0)

    canvas.reset_calls()
    ctrl._scrollbar.set(75.0)
    assert canvas.draw_idle_calls == 1
    assert ctrl.xlim[0] == pytest.approx(250.0)
    assert ctrl.xlim[1] == pytest.approx(250.0 + 1000.0 / 1.5)


def test_suppress_scroll_restored_on_exception(tk_root, monkeypatch):
    ctrl, canvas, _axis = _make_control(tk_root, xlim=(0.0, 1000.0))
    ctrl.zoom_in(center=400.0)

    def _boom(_value):
        raise tk.TclError("boom")

    monkeypatch.setattr(ctrl._scrollbar, 'set', _boom)
    with pytest.raises(tk.TclError, match="boom"):
        ctrl._update_controls_state()

    assert ctrl._suppress_scroll is False

    monkeypatch.undo()
    canvas.reset_calls()
    prev_left = ctrl.xlim[0]
    ctrl.scroll_by(10)
    assert canvas.draw_idle_calls == 1
    assert ctrl.xlim[0] > prev_left
