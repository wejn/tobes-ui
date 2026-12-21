"""Headless unit tests for compute_wrap_layout, WrapFrame, and CollapsiblePanedWindow sizing."""

import tkinter as tk
from tkinter import font as tkfont
from types import SimpleNamespace

import pytest

from tests.test_graph_options import make_spectrum
from tobes_ui.graph_options import GraphOptionsPanel, GraphOptionsStore, OptionSpec
from tobes_ui.new_plot import PlotGUI
from tobes_ui.types import RefreshType
from tobes_ui.ui_elements import CollapsibleFrame, CollapsiblePanedWindow
from tobes_ui.wrap_frame import WrapFrame, compute_wrap_layout

# pylint: disable=missing-function-docstring,missing-class-docstring,too-few-public-methods,protected-access


class _StubWidget:
    """Minimal headless Tk widget stub recording place/place_forget calls."""

    def __init__(self, reqwidth: int, reqheight: int):
        self.reqwidth = reqwidth
        self.reqheight = reqheight
        self.place_calls: list[dict[str, int]] = []
        self.forgot_count = 0

    def winfo_reqwidth(self) -> int:
        return self.reqwidth

    def winfo_reqheight(self) -> int:
        return self.reqheight

    def place(self, **kwargs) -> None:
        self.place_calls.append(dict(kwargs))

    def place_forget(self) -> None:
        self.forgot_count += 1


def _make_headless_wrap_frame(
    monkeypatch,
    *,
    padx: int = 5,
    pady: int = 5,
    on_height_change=None,
    initial_width: int = 1,
):
    """Build a WrapFrame instance without a Tk display by stubbing tk.Frame methods."""
    bindings: dict[str, object] = {}
    config_calls: list[dict[str, object]] = []
    width_box = {'width': initial_width}

    def _fake_frame_init(self, parent, **_kwargs):
        self.parent = parent

    monkeypatch.setattr(tk.Frame, '__init__', _fake_frame_init)
    monkeypatch.setattr(
        WrapFrame, 'bind', lambda self, seq, cb: bindings.__setitem__(seq, cb)
    )
    monkeypatch.setattr(WrapFrame, 'winfo_width', lambda self: width_box['width'])
    monkeypatch.setattr(
        WrapFrame, 'configure', lambda self, **kw: config_calls.append(dict(kw))
    )

    frame = WrapFrame(
        parent=object(),
        padx=padx,
        pady=pady,
        on_height_change=on_height_change,
    )
    return frame, bindings, config_calls, width_box


# ---- compute_wrap_layout tests ---------------------------------------------


def test_compute_wrap_layout_empty():
    placements, total_height = compute_wrap_layout([], available_width=500, padx=5, pady=5)
    assert not placements
    assert total_height == 0


def test_compute_wrap_layout_single_row_with_varying_heights():
    placements, total_height = compute_wrap_layout(
        [(100, 40), (120, 60), (80, 50)],
        available_width=400,
        padx=5,
        pady=6,
    )
    # All three fit: 5 + 100 + 5 + 120 + 5 + 80 + 5 = 320 <= 400
    # Every item in row 0 receives the row's max height (60) and keeps its own width.
    assert placements == [
        (5, 6, 100, 60),
        (110, 6, 120, 60),
        (235, 6, 80, 60),
    ]
    assert total_height == 6 + 60 + 6


def test_compute_wrap_layout_exact_fit_and_wrap_boundary():
    # Two 100px widgets with padx=5 need 5 + 100 + 5 + 100 + 5 = 215px
    fit_placements, fit_height = compute_wrap_layout(
        [(100, 40), (100, 50)], available_width=215, padx=5, pady=5
    )
    assert fit_placements == [(5, 5, 100, 50), (110, 5, 100, 50)]
    assert fit_height == 60

    # 1px narrower forces a wrap onto row 1
    wrap_placements, wrap_height = compute_wrap_layout(
        [(100, 40), (100, 50)], available_width=214, padx=5, pady=5
    )
    assert wrap_placements == [(5, 5, 100, 40), (5, 50, 100, 50)]
    assert wrap_height == 105


def test_compute_wrap_layout_multi_row_independent_widths():
    # Wider item on row 1 must NOT widen narrow items on row 0
    placements, total_height = compute_wrap_layout(
        [(80, 30), (90, 40), (200, 55), (70, 25)],
        available_width=220,
        padx=5,
        pady=5,
    )
    # Row 0: 80 + 90 -> 5 + 80 + 5 + 90 + 5 = 185 <= 220 (row_h=40)
    # Row 1: 200 -> 5 + 200 + 5 = 210 <= 220 (row_h=55)
    # Row 2: 70 -> 5 + 70 + 5 = 80 <= 220 (row_h=25)
    assert placements == [
        (5, 5, 80, 40),
        (90, 5, 90, 40),
        (5, 50, 200, 55),
        (5, 110, 70, 25),
    ]
    assert total_height == 140


def test_compute_wrap_layout_oversized_first_and_middle_items():
    # Oversized first item stays on row 0 (no empty row 0)
    placements, total_height = compute_wrap_layout(
        [(500, 40), (100, 30)], available_width=200, padx=5, pady=5
    )
    assert placements == [
        (5, 5, 500, 40),
        (5, 50, 100, 30),
    ]
    assert total_height == 85

    # Oversized middle item wraps to its own row and next item wraps below it
    placements2, total_height2 = compute_wrap_layout(
        [(80, 20), (350, 45), (60, 25)], available_width=200, padx=5, pady=5
    )
    assert placements2 == [
        (5, 5, 80, 20),
        (5, 30, 350, 45),
        (5, 80, 60, 25),
    ]
    assert total_height2 == 110


def test_compute_wrap_layout_zero_or_negative_width_and_padding():
    placements, total_height = compute_wrap_layout(
        [(100, 30), (120, 40)], available_width=0, padx=-3, pady=-2
    )
    assert placements == [(0, 0, 100, 30), (0, 30, 120, 40)]
    assert total_height == 70


# ---- WrapFrame tests --------------------------------------------------------


def test_wrap_frame_initial_unmapped_layout_and_resize_reflow(monkeypatch):
    heights: list[int] = []
    frame, bindings, config_calls, _width_box = _make_headless_wrap_frame(
        monkeypatch, padx=5, pady=5, on_height_change=heights.append, initial_width=1
    )
    assert '<Configure>' in bindings

    w1 = _StubWidget(100, 40)
    w2 = _StubWidget(120, 60)
    w3 = _StubWidget(90, 50)
    frame.add_many([w1, w2, w3])

    assert tuple(frame._items) == (w1, w2, w3)
    # Before mapping (winfo_width == 1), laid out on a single row (height 5 + 60 + 5 = 70)
    assert w1.place_calls[-1] == {'x': 5, 'y': 5, 'width': 100, 'height': 60}
    assert w2.place_calls[-1] == {'x': 110, 'y': 5, 'width': 120, 'height': 60}
    assert w3.place_calls[-1] == {'x': 235, 'y': 5, 'width': 90, 'height': 60}
    assert config_calls == [{'height': 70}]
    assert heights == [70]

    # Configure with width <= 1 is ignored
    on_configure = bindings['<Configure>']
    on_configure(SimpleNamespace(width=1, height=70))
    assert len(w1.place_calls) == 1

    # Configure wide enough for 1 row: places at same height -> no height change callback
    on_configure(SimpleNamespace(width=400, height=70))
    assert len(w1.place_calls) == 2
    assert config_calls == [{'height': 70}]
    assert heights == [70]

    # Repeated Configure with identical width is cached no-op (prevents resize loop)
    assert frame.reflow(400) is False
    on_configure(SimpleNamespace(width=400, height=70))
    assert len(w1.place_calls) == 2

    # Narrower width forces wrap to 2 rows -> updates height and fires callback
    on_configure(SimpleNamespace(width=240, height=70))
    assert w1.place_calls[-1] == {'x': 5, 'y': 5, 'width': 100, 'height': 60}
    assert w2.place_calls[-1] == {'x': 110, 'y': 5, 'width': 120, 'height': 60}
    assert w3.place_calls[-1] == {'x': 5, 'y': 70, 'width': 90, 'height': 50}
    assert config_calls == [{'height': 70}, {'height': 125}]
    assert heights == [70, 125]

    # Subsequent Configure with same width (after height update) is cached no-op
    on_configure(SimpleNamespace(width=240, height=125))
    assert len(w3.place_calls) == 3
    assert heights == [70, 125]

    # Widening back to 1 row shrinks height cleanly
    on_configure(SimpleNamespace(width=400, height=125))
    assert config_calls[-1] == {'height': 70}
    assert heights == [70, 125, 70]


def test_wrap_frame_deduplicates_add_many_and_child_resize(monkeypatch):
    heights: list[int] = []
    frame, _bindings, _config_calls, _width_box = _make_headless_wrap_frame(
        monkeypatch, padx=5, pady=5, on_height_change=heights.append, initial_width=250
    )

    w1 = _StubWidget(100, 40)
    w2 = _StubWidget(100, 50)
    frame.add_many([w1, w1, w2])
    frame.add_many([w1])
    assert tuple(frame._items) == (w1, w2)
    assert heights == [60]

    # Changing a child's requested width invalidates cache on next reflow()
    w2.reqwidth = 160
    assert frame.reflow() is True
    assert w2.place_calls[-1] == {'x': 5, 'y': 50, 'width': 160, 'height': 50}
    assert heights == [60, 105]


# ---- CollapsiblePanedWindow.update_collapsible_size tests -------------------


def test_collapsible_paned_window_update_collapsible_size():
    orient = {'value': 'vertical'}

    class _HeadlessPaned(CollapsiblePanedWindow):  # pylint: disable=too-many-ancestors,too-many-instance-attributes
        def __getitem__(self, key):
            assert key == 'orient'
            return orient['value']

    pw = _HeadlessPaned.__new__(_HeadlessPaned)
    pw._collapsible_panel = None
    pw._main_panel = None
    pw._last_pos = {}

    paneconfigs: list[tuple[object, dict[str, int]]] = []
    sash_places: list[tuple[int, int, int]] = []
    idle_cbs: list[object] = []

    pw.after_idle = idle_cbs.append
    pw.update_idletasks = lambda: None
    pw.paneconfigure = lambda panel, **kw: paneconfigs.append((panel, dict(kw)))
    pw.sash_coord = lambda _idx: (12, 80)
    pw.sash_place = lambda idx, x, y: sash_places.append((idx, x, y))

    panel = SimpleNamespace(winfo_reqwidth=lambda: 220, winfo_reqheight=lambda: 145)
    other = SimpleNamespace(winfo_reqwidth=lambda: 100, winfo_reqheight=lambda: 50)
    main = SimpleNamespace()

    # Inactive panel -> no-op
    pw.update_collapsible_size(panel)
    assert not idle_cbs

    # Active vertical panel -> updates minsize and vertical sash y
    pw._collapsible_panel = panel
    pw._main_panel = main
    pw.update_collapsible_size(panel)
    assert len(idle_cbs) == 1
    idle_cbs.pop()()
    assert paneconfigs == [(panel, {'minsize': 145})]
    assert sash_places == [(0, 12, 145)]

    # Panel collapsed before idle callback runs -> ignored
    pw.update_collapsible_size(panel)
    pw._collapsible_panel = other
    idle_cbs.pop()()
    assert len(paneconfigs) == 1

    # Horizontal orientation updates reqwidth and sash x
    orient['value'] = 'horizontal'
    pw._collapsible_panel = panel
    pw.update_collapsible_size(panel)
    idle_cbs.pop()()
    assert paneconfigs[-1] == (panel, {'minsize': 220})
    assert sash_places[-1] == (0, 220, 80)

    # TclError during destroyed-widget idle callback is swallowed cleanly
    def _boom():
        raise tk.TclError('widget destroyed')

    pw.update_idletasks = _boom
    pw.update_collapsible_size(panel)
    idle_cbs.pop()()


def test_graph_options_panel_wraps_controls_via_wrap_frame(monkeypatch):
    bindings: dict[str, object] = {}
    config_calls: list[dict[str, object]] = []
    heights: list[int] = []

    def _fake_frame_init(self, parent, **_kwargs):
        self.parent = parent

    monkeypatch.setattr(tk.Frame, '__init__', _fake_frame_init)
    monkeypatch.setattr(WrapFrame, 'grid', lambda self, **_kw: None)
    monkeypatch.setattr(
        WrapFrame, 'bind', lambda self, seq, cb: bindings.__setitem__(seq, cb)
    )
    monkeypatch.setattr(WrapFrame, 'winfo_width', lambda self: 1)
    monkeypatch.setattr(
        WrapFrame, 'configure', lambda self, **kw: config_calls.append(dict(kw))
    )

    class _SizedControl(_StubWidget):
        DEFAULT_DATA = {'v': 1}

        def __init__(self, parent, **kwargs):
            super().__init__(kwargs.pop('req_w', 120), kwargs.pop('req_h', 40))
            self.parent = parent
            self.kwargs = kwargs

    specs = (
        OptionSpec(
            key='a', control_cls=_SizedControl, title='A', kwargs={'req_w': 150, 'req_h': 40}
        ),
        OptionSpec(
            key='b', control_cls=_SizedControl, title='B', kwargs={'req_w': 160, 'req_h': 50}
        ),
        OptionSpec(
            key='c', control_cls=_SizedControl, title='C', kwargs={'req_w': 140, 'req_h': 45}
        ),
    )

    panel = GraphOptionsPanel(
        parent=object(),
        specs=specs,
        initial_options={},
        on_change=None,
        on_height_change=heights.append,
    )

    assert isinstance(panel._frame, WrapFrame)
    assert len(panel._frame._items) == 3
    # Initially 1 row (height 5 + 50 + 5 = 60)
    assert heights == [60]

    # Narrow container wraps 'c' onto row 1 (150 + 160 + 15 = 325 <= 350; + 140 + 5 = 470 > 350)
    bindings['<Configure>'](SimpleNamespace(width=350, height=60))
    assert panel._controls['a'].place_calls[-1] == {'x': 5, 'y': 5, 'width': 150, 'height': 50}
    assert panel._controls['b'].place_calls[-1] == {'x': 160, 'y': 5, 'width': 160, 'height': 50}
    assert panel._controls['c'].place_calls[-1] == {'x': 5, 'y': 60, 'width': 140, 'height': 45}
    assert heights == [60, 110]
    assert config_calls[-1] == {'height': 110}


def test_collapsible_frame_show_switch_hide_and_orient(monkeypatch):
    monkeypatch.setattr(
        tk.Frame, '__init__', lambda self, parent, **_kw: setattr(self, 'parent', parent)
    )

    with pytest.raises(ValueError, match='Unsupported orient'):
        CollapsibleFrame(object(), orient='diagonal')

    class _Panel:
        def __init__(self, name):
            self.name = name
            self.pack_calls = []
            self.forget_count = 0

        def pack(self, **kw):
            self.pack_calls.append(dict(kw))

        def pack_forget(self):
            self.forget_count += 1

    # Vertical orientation
    cf = CollapsibleFrame(object(), orient='vertical')
    assert not hasattr(cf, 'sash_coord')
    main1, main2 = _Panel('main1'), _Panel('main2')
    p1, p2 = _Panel('p1'), _Panel('p2')

    cf.set_main(main1)
    assert main1.pack_calls[-1] == {'side': 'bottom', 'fill': 'both', 'expand': True}

    cf.set_collapsible(p1)
    assert p1.pack_calls[-1] == {'side': 'top', 'fill': 'x', 'before': main1}
    assert cf.set_collapsible(p1) is p1  # idempotent no-op
    assert len(p1.pack_calls) == 1

    cf.set_collapsible(p2)
    assert p1.forget_count == 1
    assert p2.pack_calls[-1] == {'side': 'top', 'fill': 'x', 'before': main1}

    # Replacing main keeps active collapsible panel ordered before new main
    cf.set_main(main2)
    assert main1.forget_count == 1
    assert main2.pack_calls[-1] == {'side': 'bottom', 'fill': 'both', 'expand': True}
    assert p2.pack_calls[-1] == {'side': 'top', 'fill': 'x', 'before': main2}

    # update_collapsible_size calls update_idletasks only when panel is active and swallows TclError
    idle_calls = []
    cf.update_idletasks = lambda: idle_calls.append(True)
    cf.update_collapsible_size(None)
    cf.update_collapsible_size(p1)
    assert not idle_calls
    cf.update_collapsible_size(p2)
    assert idle_calls == [True]

    def _boom():
        raise tk.TclError('destroyed')

    cf.update_idletasks = _boom
    cf.update_collapsible_size(p2)

    cf.set_collapsible(None)
    assert p2.forget_count == 1

    # Horizontal orientation
    cf_h = CollapsibleFrame(object(), orient='horizontal')
    mh, ph = _Panel('mh'), _Panel('ph')
    cf_h.set_main(mh)
    cf_h.set_collapsible(ph)
    assert mh.pack_calls[-1] == {'side': 'right', 'fill': 'both', 'expand': True}
    assert ph.pack_calls[-1] == {'side': 'left', 'fill': 'y', 'before': mh}


def test_collapsible_frame_live_tk_wrap_resize_without_sash():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.withdraw()

    try:
        from tkinter import ttk  # pylint: disable=import-outside-toplevel

        root.geometry('520x400')
        cf = CollapsibleFrame(root, orient='vertical')
        cf.pack(fill='both', expand=True)

        main = tk.Frame(cf)
        cf.set_main(main)

        panel = tk.Frame(cf)
        wf = WrapFrame(
            panel, padx=5, pady=5, on_height_change=lambda _h: cf.update_collapsible_size(panel)
        )
        wf.pack(fill='both', expand=True)
        wf.add_many([ttk.Button(wf, text=f'Opt {i}', width=14) for i in range(6)])

        root.update()
        assert panel.winfo_manager() == ''

        cf.set_collapsible(panel)
        root.geometry('520x400')
        root.update()
        root.update_idletasks()
        h_wide = panel.winfo_height()
        assert panel.winfo_manager() == 'pack'
        assert h_wide > 20
        assert main.winfo_y() == h_wide

        # Shrinking width wraps buttons to more rows and pushes main down automatically
        root.geometry('240x400')
        root.update()
        root.update_idletasks()
        h_narrow = panel.winfo_height()
        assert h_narrow > h_wide
        assert main.winfo_y() == h_narrow

        # Collapsing frees the entire area back to main
        cf.set_collapsible(None)
        root.update()
        root.update_idletasks()
        assert panel.winfo_manager() == ''
        assert main.winfo_y() == 0
    finally:
        root.destroy()


def test_collapsible_paned_window_invalid_max_fraction(monkeypatch):
    monkeypatch.setattr(
        tk.PanedWindow, '__init__', lambda self, parent, **_kw: setattr(self, 'parent', parent)
    )
    for bad in (0.0, -0.1, 1.0, 1.5):
        with pytest.raises(ValueError, match='max_collapsible_fraction'):
            CollapsiblePanedWindow(object(), orient='horizontal', max_collapsible_fraction=bad)


def _ui_scale(root) -> float:
    dpi_scale = root.winfo_fpixels('1i') / 96.0
    font_scale = tkfont.nametofont('TkDefaultFont').metrics('linespace') / 17.0
    return max(1.0, dpi_scale, font_scale)


def _scaled_geometry(root, width: int, height: int) -> str:
    scale = _ui_scale(root)
    return f'{int(round(width * scale))}x{int(round(height * scale))}'


def _drag_sash_right(main_frame, root, target_x: int) -> None:
    sx, _sy = main_frame.sash_coord(0)
    main_frame.event_generate('<ButtonPress-1>', x=sx + 1, y=40)
    main_frame.event_generate('<B1-Motion>', x=target_x, y=40)
    main_frame.event_generate('<ButtonRelease-1>', x=target_x, y=40)
    root.update()


def test_plot_gui_history_sash_is_movable_up_to_half_width():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.overrideredirect(True)

    gui = PlotGUI(
        root, None, refresh_type=RefreshType.DISABLED, graph_options_store=GraphOptionsStore()
    )
    try:
        scale = _ui_scale(root)
        root.geometry(_scaled_geometry(root, 1024, 680))
        root.update()
        main_frame = gui._view.plot_area.main_frame
        history_frame = gui._view.history.frame
        plot_and_opt = gui._view.plot_area.plot_and_opt_frame

        # Capture/graph options frame stays non-movable without sash controls
        assert isinstance(plot_and_opt, CollapsibleFrame)
        assert not hasattr(plot_and_opt, 'sash_coord')
        assert isinstance(main_frame, CollapsiblePanedWindow)

        # Add a very long spectrum (>50% of 1024px); initial width must remain compact
        extra_long = '2026-12-16_01-00-00_' + ('Extremely_Long_Spectrum_Label_' * 4)
        extra_spec = make_spectrum({400: 10.0, 550: 100.0}, name=extra_long)
        gui._apply_state_change(gui._state.add_loaded(None, extra_spec, dirty=False), 'load')

        gui.action_show_history_panel(True)
        root.update()
        total_w = main_frame.winfo_width()
        initial_w = history_frame.winfo_width()
        assert initial_w == history_frame.winfo_reqwidth()
        assert initial_w < total_w // 2

        # Real mouse drag across the sash expands cleanly, capped at 50%
        _drag_sash_right(main_frame, root, total_w - 40)
        dragged_w = history_frame.winfo_width()
        assert dragged_w > initial_w + 50
        assert dragged_w <= total_w // 2
        assert dragged_w == total_w // 2

        # Regression: at wide window widths (e.g. 1278x958), back-to-back press+motion drag
        # must still reach 50% rather than stalling against unstretched pane reqwidth
        target_wide_w = int(round(1278 * scale))
        root.geometry(f'{target_wide_w}x{int(round(958 * scale))}')
        root.update()
        wide_w = main_frame.winfo_width()
        assert wide_w == target_wide_w
        main_frame.sash_place(0, initial_w + 1, 1)
        root.update()
        assert history_frame.winfo_width() == initial_w
        _drag_sash_right(main_frame, root, wide_w - 40)
        assert history_frame.winfo_width() == wide_w // 2

        # Shrinking the outer window clamps an expanded history sash back to <= 50%
        target_shrink_w = int(round(820 * scale))
        root.geometry(f'{target_shrink_w}x{int(round(680 * scale))}')
        root.update()
        assert main_frame.winfo_width() <= target_shrink_w
        assert history_frame.winfo_width() <= main_frame.winfo_width() // 2
    finally:
        gui.close()


def test_plot_gui_history_sash_caps_at_natural_width_when_under_half():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.overrideredirect(True)

    gui = PlotGUI(
        root, None, refresh_type=RefreshType.DISABLED, graph_options_store=GraphOptionsStore()
    )
    try:
        root.geometry(_scaled_geometry(root, 1024, 680))
        root.update()
        main_frame = gui._view.plot_area.main_frame
        history_frame = gui._view.history.frame
        history_table = gui._view.history.table

        # Empty/short history keeps initial width compact and doesn't expand past natural width
        gui.action_show_history_panel(True)
        root.update()
        total_w = main_frame.winfo_width()
        req_w = history_frame.winfo_reqwidth()
        assert history_frame.winfo_width() == req_w

        # Add a medium spectrum (~375px natural width: wider than req_w, narrower than 50%)
        med_spec = make_spectrum({400: 10.0, 550: 100.0}, name='Sample_A')
        med_delta = gui._state.add_loaded(None, med_spec, dirty=False)
        gui._apply_state_change(med_delta, 'load')
        root.update()

        natural_target = gui._view.history_natural_width()
        assert req_w + 20 < natural_target < total_w // 2 - 20
        # Adding the item must NOT expand history automatically
        assert history_frame.winfo_width() == req_w

        # Dragging sash right expands to show the full name and stops at natural_target (< 50%)
        main_frame.sash_place(0, total_w - 50, 1)
        root.update()
        expanded_w = history_frame.winfo_width()
        assert expanded_w >= history_table.natural_width()
        assert expanded_w == natural_target
        assert expanded_w < total_w // 2

        # Deleting the medium-long entry clamps the sash back down to req_w
        gui._apply_state_change(gui._state.delete([med_delta.added[0].uid]), 'delete')
        root.update()
        assert history_frame.winfo_width() == history_frame.winfo_reqwidth()
    finally:
        gui.close()


def test_collapsible_frame_simultaneous_panels_and_deterministic_order(monkeypatch):
    monkeypatch.setattr(tk.Frame, '__init__', lambda _self, _parent, **_kw: None)

    class _Panel:
        def __init__(self, name):
            self.name = name
            self.pack_calls = []
            self.forget_count = 0

        def pack(self, **kw):
            self.pack_calls.append(dict(kw))

        def pack_forget(self):
            self.forget_count += 1

    cf = CollapsibleFrame(object(), orient='vertical')
    cap, gopt, main, new_main = _Panel('cap'), _Panel('gopt'), _Panel('main'), _Panel('new_main')
    cf.register_collapsible(cap)
    cf.register_collapsible(gopt)
    cf.set_main(main)

    # Opening lower panel first, then upper panel preserves [cap, gopt, main] order
    assert cf.show_collapsible(gopt, True) is True
    assert gopt.pack_calls[-1] == {'side': 'top', 'fill': 'x', 'before': main}
    assert cf.show_collapsible(gopt, True) is False  # idempotent
    assert cf.show_collapsible(cap, True) is True
    assert cap.pack_calls[-1] == {'side': 'top', 'fill': 'x', 'before': gopt}
    assert cf.is_collapsible_visible(cap) is True
    assert cf.is_collapsible_visible(gopt) is True

    idle_calls = []
    cf.update_idletasks = lambda: idle_calls.append(True)
    cf.update_collapsible_size(cap)
    cf.update_collapsible_size(gopt)
    assert idle_calls == [True, True]

    # Hiding gopt leaves cap visible without forgetting cap
    assert cf.show_collapsible(gopt, False) is True
    assert cf.is_collapsible_visible(gopt) is False
    assert cf.is_collapsible_visible(cap) is True
    assert cap.forget_count == 0
    assert cf.show_collapsible(gopt, False) is False

    # Re-opening gopt packs before main (below cap)
    assert cf.show_collapsible(gopt, True) is True
    assert gopt.pack_calls[-1] == {'side': 'top', 'fill': 'x', 'before': main}

    # Replacing main repacks both visible panels in order before new_main
    cf.set_main(new_main)
    assert cap.pack_calls[-1]['before'] is new_main
    assert gopt.pack_calls[-1]['before'] is new_main


def test_plot_gui_opens_capture_and_graph_options_simultaneously(tmp_path):
    from tobes_ui.spectrometers.fake import FakeSpectrometer  # pylint: disable=import-outside-toplevel
    import tobes_ui.loaders  # noqa: F401  # pylint: disable=import-outside-toplevel,unused-import
    from tobes_ui.types import GraphType  # pylint: disable=import-outside-toplevel

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.overrideredirect(True)

    spec_file = tmp_path / 'sample.json'
    spec_file.write_text(make_spectrum({400: 0.5, 550: 1.0, 700: 0.5}).to_json(), encoding='utf-8')
    gui = PlotGUI(
        root,
        FakeSpectrometer(str(spec_file)),
        refresh_type=RefreshType.NONE,
        graph_type=GraphType.LINE,
        graph_options_store=GraphOptionsStore(),
    )
    try:
        root.geometry(_scaled_geometry(root, 960, 720))
        cap_btn = gui._view.toolbar.capture_options_toggle_button
        gopt_btn = gui._view.toolbar.graph_options_toggle_button
        cap_frame = gui._view.capture.frame
        gopt_frame = gui._view.plot_area.graph_options_frame
        plot_frame = gui._view.plot_area.plot_frame

        assert cap_btn is not None and gopt_btn is not None

        # Open graph options first, then capture options: both stay open & capture stacks on top
        gopt_btn.toggle()
        cap_btn.toggle()
        root.update()
        root.update_idletasks()

        assert bool(cap_btn._var.get()) is True
        assert bool(gopt_btn._var.get()) is True
        assert cap_frame.winfo_manager() == 'pack'
        assert gopt_frame.winfo_manager() == 'pack'
        assert cap_frame.winfo_ismapped()
        assert gopt_frame.winfo_ismapped()
        assert cap_frame.winfo_y() < gopt_frame.winfo_y() < plot_frame.winfo_y()

        # Closing capture options leaves graph options intact
        cap_btn.toggle()
        root.update()
        assert bool(cap_btn._var.get()) is False
        assert cap_frame.winfo_manager() == ''
        assert gopt_frame.winfo_manager() == 'pack'
        assert bool(gopt_btn._var.get()) is True
    finally:
        gui.close()


def _simulate_pre311_mpl_dpr(self, _event=None):
    ratio = self._tkcanvas.winfo_fpixels('1i') / 96.0
    if self._set_device_pixel_ratio(ratio):
        pw, ph = self.get_width_height(physical=True)
        self._tkcanvas.configure(width=pw, height=ph)


def test_plot_gui_startup_hidpi_map_without_clipping_or_layout_warnings(tmp_path, monkeypatch):
    import warnings  # pylint: disable=import-outside-toplevel
    from matplotlib.backends._backend_tk import FigureCanvasTk  # pylint: disable=import-outside-toplevel
    from tobes_ui.types import GraphType  # pylint: disable=import-outside-toplevel

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.withdraw()

    monkeypatch.setattr(FigureCanvasTk, '_update_device_pixel_ratio', _simulate_pre311_mpl_dpr)
    top = tk.Toplevel(root)
    top.overrideredirect(True)
    top.withdraw()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        gui = PlotGUI(
            top,
            None,
            initial_data={
                'sun.json': make_spectrum(
                    {wl: 30.0 for wl in range(350, 801, 10)},
                    name=f'sun-{tmp_path.name}',
                )
            },
            graph_type=GraphType.SPECTRUM,
            refresh_type=RefreshType.DISABLED,
            graph_options_store=GraphOptionsStore(),
        )
        try:
            canvas = gui._view.plot_area.plot_canvas
            tkc = canvas.get_tk_widget()
            orig_fp = tkc.winfo_fpixels
            monkeypatch.setattr(tkc, 'winfo_fpixels', lambda s: 138.0 if s == '1i' else orig_fp(s))

            # Configure layout at 1278x958 BEFORE <Map>, then map under 138 DPI
            top.geometry('1278x958')
            top.update_idletasks()
            top.deiconify()
            top.update()
            top.update_idletasks()
            top.update()

            actual_size = (tkc.winfo_width(), tkc.winfo_height())
            assert actual_size[0] > 800 and actual_size[1] > 600
            assert canvas.device_pixel_ratio == pytest.approx(138.0 / 96.0)
            assert canvas.get_width_height(physical=True) == actual_size
            assert (canvas._tkphoto.width(), canvas._tkphoto.height()) == actual_size
            assert not any('constrained_layout' in str(w.message) for w in caught)
        finally:
            gui.close()
            root.destroy()


def test_plot_gui_hidpi_icons_canvas_and_cursor_blit():
    from tobes_ui.types import GraphType  # pylint: disable=import-outside-toplevel
    from tobes_ui.ui_elements import icon_pixel_size  # pylint: disable=import-outside-toplevel

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.overrideredirect(True)
    gui = PlotGUI(
        root,
        None,
        initial_data={
            'sun.json': make_spectrum({wl: 30.0 for wl in range(380, 781, 10)}, name='sun')
        },
        graph_type=GraphType.SPECTRUM,
        refresh_type=RefreshType.DISABLED,
        graph_options_store=GraphOptionsStore(),
    )
    try:
        root.update()
        root.update_idletasks()
        root.update()

        expected_icon = icon_pixel_size(root)
        btn = gui._view.toolbar.buttons['plot_save_button']
        assert (btn._image_holder.width(), btn._image_holder.height()) == (
            expected_icon,
            expected_icon,
        )

        canvas = gui._view.plot_area.plot_canvas
        tkc = canvas.get_tk_widget()
        actual_size = (tkc.winfo_width(), tkc.winfo_height())
        assert canvas.get_width_height(physical=True) == actual_size
        assert (canvas._tkphoto.width(), canvas._tkphoto.height()) == actual_size
        expected_dpr = tkc.winfo_fpixels('1i') / 96.0
        if expected_dpr >= 1.0:
            assert canvas.device_pixel_ratio == pytest.approx(expected_dpr, rel=1e-2)
            assert canvas.figure.dpi == pytest.approx(100.0 * expected_dpr, rel=1e-2)

        canvas.draw()
        assert gui._graph._cursor.blit() is True
    finally:
        gui.close()


def test_history_toolbar_wraps_groups_without_clipping():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.overrideredirect(True)

    gui = PlotGUI(
        root, None, refresh_type=RefreshType.DISABLED, graph_options_store=GraphOptionsStore()
    )
    try:
        buttons_frame = gui._view.history.buttons_frame
        groups = gui._view.history.button_groups
        assert isinstance(buttons_frame, WrapFrame)
        assert len(groups) == 3

        root.geometry(_scaled_geometry(root, 1024, 680))
        gui.action_show_history_panel(True)
        root.update()
        root.update_idletasks()
        root.update()

        bf_w = buttons_frame.winfo_width()
        for grp in groups:
            assert grp.winfo_x() >= 0
            assert grp.winfo_x() + grp.winfo_width() <= bf_w

        # Explicit narrow reflow wraps groups across multiple rows without clipping
        narrow_w = max(g.winfo_reqwidth() for g in groups) + 14
        buttons_frame.reflow(narrow_w)
        narrow_ys = {int(grp.place_info()['y']) for grp in groups}
        assert len(narrow_ys) >= 2
        for grp in groups:
            assert int(grp.place_info()['x']) + int(grp.place_info()['width']) <= narrow_w

        # Explicit wide reflow places all groups back on a single row
        wide_w = sum(g.winfo_reqwidth() for g in groups) + 6 * (len(groups) + 1)
        buttons_frame.reflow(wide_w)
        assert len({int(grp.place_info()['y']) for grp in groups}) == 1
    finally:
        gui.close()


def test_plot_gui_switches_icon_size_live_without_clipping_history():
    from tobes_ui.app_settings import AppSettings  # pylint: disable=import-outside-toplevel
    from tobes_ui.ui_elements import (  # pylint: disable=import-outside-toplevel
        icon_pixel_size,
        set_icon_size,
    )

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.overrideredirect(True)

    gui = PlotGUI(
        root, None, refresh_type=RefreshType.DISABLED, graph_options_store=GraphOptionsStore()
    )
    try:
        root.geometry(_scaled_geometry(root, 1024, 680))
        gui.action_show_history_panel(True)
        root.update()

        t_btn = gui._view.toolbar.buttons['plot_save_button']
        h_btn = gui._view.history.buttons['add_spectra_button']
        buttons_frame = gui._view.history.buttons_frame
        groups = gui._view.history.button_groups

        for preset in ('huge', 'small', 'normal'):
            gui.apply_app_settings(AppSettings(icon_size=preset), persist=False)
            root.update()
            root.update_idletasks()
            root.update()

            expected = icon_pixel_size(root, size=preset)
            assert (t_btn._image_holder.width(), t_btn._image_holder.height()) == (
                expected,
                expected,
            )
            assert (h_btn._image_holder.width(), h_btn._image_holder.height()) == (
                expected,
                expected,
            )
            bf_w = buttons_frame.winfo_width()
            for grp in groups:
                assert grp.winfo_x() >= 0
                assert grp.winfo_x() + grp.winfo_width() <= bf_w
    finally:
        set_icon_size('normal')
        gui.close()


def test_wrap_frame_effective_width_uses_master_width_before_map(monkeypatch):
    frame, _bindings, _config_calls, width_box = _make_headless_wrap_frame(
        monkeypatch, padx=5, pady=5
    )
    sizes = [(100, 30), (120, 30)]

    # Self unmapped, master mapped -> uses master width
    width_box['width'] = 1
    frame.master = SimpleNamespace(winfo_width=lambda: 640)
    assert frame._effective_width(None, sizes) == 640

    # Self unmapped, master unmapped -> falls back to single-row width
    frame.master = SimpleNamespace(winfo_width=lambda: 1)
    assert frame._effective_width(None, sizes) == 100 + 120 + 5 * 3

    # Self unmapped, master raises TclError -> falls back cleanly
    def _boom():
        raise tk.TclError('destroyed')

    frame.master = SimpleNamespace(winfo_width=_boom)
    assert frame._effective_width(None, sizes) == 100 + 120 + 5 * 3

    # Self unmapped, master absent -> falls back cleanly
    frame.master = None
    assert frame._effective_width(None, sizes) == 100 + 120 + 5 * 3

    # Explicit width and mapped self take precedence over master
    frame.master = SimpleNamespace(winfo_width=lambda: 640)
    width_box['width'] = 420
    assert frame._effective_width(None, sizes) == 420
    assert frame._effective_width(300, sizes) == 300
