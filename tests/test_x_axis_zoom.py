"""Tests for XAxisZoomControl redraw suppression and scrollbar behavior."""

import tkinter as tk
from types import SimpleNamespace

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
    def __init__(self, xlim=(0.0, 1000.0), bbox_width=400.0):
        self._xlim = tuple(float(v) for v in xlim)
        self.bbox = SimpleNamespace(width=float(bbox_width))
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


def test_middle_mouse_pan_math_clamping_and_scrollbar_sync(tk_root):
    ctrl, canvas, axis = _make_control(tk_root, xlim=(0.0, 1000.0))
    ctrl.zoom_in(center=500.0)
    start_xlim = tuple(ctrl.xlim)
    start_width = start_xlim[1] - start_xlim[0]
    axis.bbox.width = 400.0

    # Press middle button (2) at pixel 200 inside axes
    press = SimpleNamespace(button=2, inaxes=axis, x=200.0)
    assert ctrl.button_press_handler(press) is True
    assert ctrl.is_panning is True

    # Dragging right by 60 px shifts xlim left by (60/400) * start_width (grab-and-drag)
    canvas.reset_calls()
    axis.reset_calls()
    drag_right = SimpleNamespace(inaxes=axis, x=260.0, buttons=frozenset({2}))
    assert ctrl.motion_handler(drag_right) is True
    expected_dx = -60.0 / 400.0 * start_width
    assert ctrl.xlim == pytest.approx((start_xlim[0] + expected_dx, start_xlim[1] + expected_dx))
    assert canvas.draw_idle_calls == 1
    assert len(axis.set_xlim_calls) == 1
    expected_scroll = (ctrl.xlim[0] / (1000.0 - start_width)) * 100.0
    assert ctrl._scrollbar.get() == pytest.approx(expected_scroll)

    # Dragging far right clamps to left edge 0.0; further drags do not redraw
    canvas.reset_calls()
    assert ctrl.motion_handler(SimpleNamespace(inaxes=axis, x=900.0, buttons=frozenset({2})))
    assert ctrl.xlim == pytest.approx((0.0, start_width))
    assert ctrl._scrollbar.get() == pytest.approx(0.0)
    assert canvas.draw_idle_calls == 1
    canvas.reset_calls()
    assert ctrl.motion_handler(SimpleNamespace(inaxes=axis, x=1200.0, buttons=frozenset({2})))
    assert canvas.draw_idle_calls == 0

    # Dragging far left clamps to right edge 1000.0
    canvas.reset_calls()
    assert ctrl.motion_handler(SimpleNamespace(inaxes=axis, x=-500.0, buttons=frozenset({2})))
    assert ctrl.xlim == pytest.approx((1000.0 - start_width, 1000.0))
    assert ctrl._scrollbar.get() == pytest.approx(100.0)
    assert canvas.draw_idle_calls == 1

    # Release ends drag cleanly
    release = SimpleNamespace(button=2, inaxes=axis, x=-500.0)
    assert ctrl.button_release_handler(release) is True
    assert ctrl.is_panning is False
    assert ctrl.button_release_handler(release) is False


def test_middle_mouse_pan_guards_and_cancellation(tk_root):
    ctrl, canvas, axis = _make_control(tk_root, xlim=(0.0, 1000.0))

    # Ignored while unzoomed (showing_all)
    assert ctrl.button_press_handler(SimpleNamespace(button=2, inaxes=axis, x=100.0)) is False

    ctrl.zoom_in(center=500.0)
    # Wrong button or outside axes are ignored
    assert ctrl.button_press_handler(SimpleNamespace(button=1, inaxes=axis, x=100.0)) is False
    assert ctrl.button_press_handler(SimpleNamespace(button=3, inaxes=axis, x=100.0)) is False
    assert ctrl.button_press_handler(SimpleNamespace(button=2, inaxes=object(), x=100.0)) is False

    # Missing button 2 during motion cancels stale drag without redraw
    assert ctrl.button_press_handler(SimpleNamespace(button=2, inaxes=axis, x=100.0)) is True
    canvas.reset_calls()
    assert ctrl.motion_handler(SimpleNamespace(inaxes=axis, x=200.0, buttons=frozenset())) is False
    assert ctrl.is_panning is False
    assert canvas.draw_idle_calls == 0

    # Cancel on disable, zoom, and reset_zoom
    assert ctrl.button_press_handler(SimpleNamespace(button=2, inaxes=axis, x=100.0)) is True
    ctrl.disabled = True
    assert ctrl.is_panning is False
    assert ctrl.button_press_handler(SimpleNamespace(button=2, inaxes=axis, x=100.0)) is False

    ctrl.disabled = False
    assert ctrl.button_press_handler(SimpleNamespace(button=2, inaxes=axis, x=100.0)) is True
    ctrl.zoom_in(center=500.0)
    assert ctrl.is_panning is False

    assert ctrl.button_press_handler(SimpleNamespace(button=2, inaxes=axis, x=100.0)) is True
    ctrl.update_limits(xlim=(0.0, 1200.0), reset_zoom=True)
    assert ctrl.is_panning is False


def test_middle_mouse_pan_real_matplotlib_events(tk_root):
    from matplotlib.backend_bases import MouseButton, MouseEvent  # pylint: disable=import-outside-toplevel
    from matplotlib.backends.backend_agg import FigureCanvasAgg  # pylint: disable=import-outside-toplevel
    from matplotlib.figure import Figure  # pylint: disable=import-outside-toplevel

    fig = Figure(figsize=(5, 3), dpi=100)
    ax = fig.add_subplot(111)
    ax.set_xlim(300.0, 900.0)
    canvas = FigureCanvasAgg(fig)
    canvas.draw_idle = canvas.draw  # type: ignore[method-assign]
    canvas.draw()

    ctrl = XAxisZoomControl(tk_root, canvas, ax)
    canvas.mpl_connect('button_press_event', ctrl.button_press_handler)
    canvas.mpl_connect('motion_notify_event', ctrl.motion_handler)
    canvas.mpl_connect('button_release_event', ctrl.button_release_handler)

    ctrl.zoom_in(center=600.0)
    start_x0, start_x1 = ax.get_xlim()
    cx = 0.5 * (ax.bbox.x0 + ax.bbox.x1)
    cy = 0.5 * (ax.bbox.y0 + ax.bbox.y1)

    canvas.callbacks.process(
        'button_press_event',
        MouseEvent('button_press_event', canvas, cx, cy, button=MouseButton.MIDDLE),
    )
    assert ctrl.is_panning is True
    canvas.callbacks.process(
        'motion_notify_event',
        MouseEvent('motion_notify_event', canvas, cx - 50.0, cy, buttons=[MouseButton.MIDDLE]),
    )
    assert ax.get_xlim()[0] > start_x0
    assert ax.get_xlim()[1] > start_x1
    assert (ax.get_xlim()[1] - ax.get_xlim()[0]) == pytest.approx(start_x1 - start_x0)
    canvas.callbacks.process(
        'button_release_event',
        MouseEvent('button_release_event', canvas, cx - 50.0, cy, button=MouseButton.MIDDLE),
    )
    assert ctrl.is_panning is False


@pytest.mark.parametrize('theme', ['default', 'aqua'])
def test_zoom_buttons_use_toolbutton_on_aqua(monkeypatch, tk_root, theme):
    class _StyleStub:  # pylint: disable=too-few-public-methods
        def __init__(self, _widget):
            pass

        def theme_use(self, themename=None):
            assert themename is None
            return theme

    monkeypatch.setattr('tobes_ui.controls.x_axis_zoom.ttk.Style', _StyleStub)
    canvas = _SpyCanvas()
    axis = _SpyAxis()
    ctrl = XAxisZoomControl(tk_root, canvas, axis)

    expected_width = 2 if theme == 'aqua' else 3
    expected_style = 'Toolbutton' if theme == 'aqua' else ''
    for btn in (ctrl._zoom_in_btn, ctrl._zoom_out_btn):
        assert int(btn.cget('width')) == expected_width
        assert str(btn.cget('style')) == expected_style
