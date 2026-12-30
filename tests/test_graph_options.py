"""Headless unit tests for OptionSpec, GraphOptionsStore, GraphOptionsPanel, and Graphs."""

from datetime import datetime
import json

import matplotlib

from matplotlib.figure import Figure
import pytest

from tobes_ui.captured_spectrum import CapturedSpectrum, LiveCapturedSpectrum
from tobes_ui.controls.axis_control import AxisControl
from tobes_ui.controls.display import DisplayControl
from tobes_ui.graph_options import GraphOptionsPanel, GraphOptionsStore, OptionSpec
from tobes_ui.graphs import (
    GraphCIE1931, GraphLine, GraphOverlay, GraphSpectrum, GraphTM3018, OptionApplyResult, XYGraph,
)
from tobes_ui.new_plot import PlotGUI
from tobes_ui.plot_view import PlotAreaWidgets
from tobes_ui.spectrometer import ExposureMode, ExposureStatus, Spectrum
from tobes_ui.types import GraphType, RefreshType

from tests.gui_helpers import (
    FakePlotView,
    HeadlessRoot,
    _MemorySettingsStore,
    make_headless_plot_gui,
)

matplotlib.use('Agg')

# pylint: disable=missing-function-docstring,missing-class-docstring,too-few-public-methods,too-many-lines


class _DummyCanvas:
    """Minimal headless matplotlib canvas stub."""

    def __init__(self):
        self.figure = Figure()
        self.axis = self.figure.add_subplot(111)
        self.draw_idle_calls = 0

    def draw_idle(self):
        self.draw_idle_calls += 1


class _StubControl:
    """Fake control class for testing OptionSpec and GraphOptionsPanel without Tk."""

    DEFAULT_DATA = {'mode': 'auto', 'nested': {'a': 1}}

    def __init__(self, parent, text=None, data=None, on_change=None, **kwargs):
        self.parent = parent
        self.text = text
        self.data = data
        self.on_change = on_change
        self.kwargs = kwargs
        self.grid_calls = []

    def grid(self, **kwargs):
        self.grid_calls.append(kwargs)


def make_spectrum(
    spd: dict[int, float],
    name: str = 'test',
    y_axis: str = 'Counts',
    wl_range: range | None = None,
) -> Spectrum:
    if wl_range is None:
        wl_range = range(min(spd), max(spd)) if spd else range(380, 780)
    return Spectrum(
        status=ExposureStatus.NORMAL,
        exposure=ExposureMode.MANUAL,
        time=10.0,
        spd=dict(spd),
        wavelength_range=wl_range,
        wavelengths_raw=list(spd.keys()),
        spd_raw=list(spd.values()),
        ts=datetime(2026, 1, 1, 12, 0, 0),
        name=name,
        y_axis=y_axis,
        device='fake',
        meta={},
    )


def make_canvas() -> _DummyCanvas:
    return _DummyCanvas()


# ---- OptionSpec tests -------------------------------------------------------


def test_option_spec_default_data_from_control_cls_is_deep_copied():
    spec = OptionSpec(key='y_axis', control_cls=_StubControl, title='Y')
    d1 = spec.default_data
    d2 = spec.default_data
    assert d1 == {'mode': 'auto', 'nested': {'a': 1}}
    d1['mode'] = 'fixed'
    d1['nested']['a'] = 999
    assert d2 == {'mode': 'auto', 'nested': {'a': 1}}
    assert _StubControl.DEFAULT_DATA == {'mode': 'auto', 'nested': {'a': 1}}


def test_option_spec_explicit_default_overrides_control_cls_and_is_deep_copied():
    explicit = {'mode': 'global', 'tags': ['x']}
    spec = OptionSpec(
        key='x_axis', control_cls=_StubControl, title='X', default=explicit
    )
    d1 = spec.default_data
    assert d1 == {'mode': 'global', 'tags': ['x']}
    d1['tags'].append('y')
    assert spec.default_data == {'mode': 'global', 'tags': ['x']}
    assert explicit == {'mode': 'global', 'tags': ['x']}


# ---- GraphOptionsStore tests ------------------------------------------------


def test_store_shared_options_persist_across_graph_types():
    store = GraphOptionsStore()
    spec = OptionSpec(
        key='x_axis',
        control_cls=AxisControl,
        title='X-Axis',
        shared=True,
        managed_keys=frozenset({'mode', 'min', 'max'}),
    )

    assert store.get(GraphType.LINE, spec) == {'mode': 'auto'}
    changed, effective = store.set(
        GraphType.LINE, spec, {'mode': 'fixed', 'min': 400, 'max': 700}
    )
    assert changed is True
    assert effective == {'mode': 'fixed', 'min': 400, 'max': 700}
    assert store.get(GraphType.SPECTRUM, spec) == {
        'mode': 'fixed',
        'min': 400,
        'max': 700,
    }


def test_store_unshared_options_isolated_per_graph_type():
    store = GraphOptionsStore()
    spec = OptionSpec(
        key='overlay_cfg',
        control_cls=_StubControl,
        title='Overlay',
        shared=False,
        default={'alpha': 0.5},
    )

    changed, effective = store.set(GraphType.LINE, spec, {'alpha': 0.8})
    assert changed is True
    assert effective == {'alpha': 0.8}
    assert store.get(GraphType.LINE, spec) == {'alpha': 0.8}
    assert store.get(GraphType.SPECTRUM, spec) == {'alpha': 0.5}


def test_store_managed_keys_projection_and_non_clobbering_merge():
    store = GraphOptionsStore()
    line_y_spec = OptionSpec(
        key='y_axis',
        control_cls=AxisControl,
        title='Y-Axis',
        shared=True,
        managed_keys=frozenset({'mode', 'min', 'max', 'scale'}),
        default={'mode': 'auto', 'scale': 'linear'},
    )
    spectrum_y_spec = OptionSpec(
        key='y_axis',
        control_cls=AxisControl,
        title='Y-Axis',
        shared=True,
        managed_keys=frozenset({'mode', 'min', 'max'}),
        default={'mode': 'auto'},
    )

    # Line sets log scale + fixed range
    changed, eff = store.set(
        GraphType.LINE,
        line_y_spec,
        {'mode': 'fixed', 'min': 0.0, 'max': 1000.0, 'scale': 'log'},
    )
    assert changed is True
    assert eff == {'mode': 'fixed', 'min': 0.0, 'max': 1000.0, 'scale': 'log'}

    # Spectrum only sees its managed_keys (no 'scale')
    assert store.get(GraphType.SPECTRUM, spectrum_y_spec) == {
        'mode': 'fixed',
        'min': 0.0,
        'max': 1000.0,
    }

    # Spectrum edits max; unmanaged 'scale': 'log' must survive
    changed, eff = store.set(
        GraphType.SPECTRUM,
        spectrum_y_spec,
        {'mode': 'fixed', 'min': 0.0, 'max': 500.0},
    )
    assert changed is True
    assert eff == {'mode': 'fixed', 'min': 0.0, 'max': 500.0}

    # Back on Line: 'scale': 'log' is still intact and new max carried over
    assert store.get(GraphType.LINE, line_y_spec) == {
        'mode': 'fixed',
        'min': 0.0,
        'max': 500.0,
        'scale': 'log',
    }

    # Spectrum switches back to auto; stale min/max removed, 'scale' still survives
    changed, eff = store.set(GraphType.SPECTRUM, spectrum_y_spec, {'mode': 'auto'})
    assert changed is True
    assert eff == {'mode': 'auto'}
    assert store.get(GraphType.LINE, line_y_spec) == {'mode': 'auto', 'scale': 'log'}


def test_store_changed_flag_accuracy_and_deep_copy_isolation():
    store = GraphOptionsStore()
    spec = OptionSpec(
        key='x_axis',
        control_cls=AxisControl,
        title='X-Axis',
        managed_keys=frozenset({'mode', 'min', 'max'}),
    )

    # Redundant emit of default on untouched store -> False
    changed, eff = store.set(GraphType.LINE, spec, {'mode': 'auto'})
    assert changed is False
    assert eff == {'mode': 'auto'}

    # Genuine change -> True
    changed, eff = store.set(GraphType.LINE, spec, {'mode': 'global'})
    assert changed is True
    assert eff == {'mode': 'global'}

    # Mutating returned dict does not mutate store
    eff['mode'] = 'corrupted'
    assert store.get(GraphType.LINE, spec) == {'mode': 'global'}

    # Redundant identical emit -> False
    changed, eff = store.set(GraphType.LINE, spec, {'mode': 'global'})
    assert changed is False
    assert eff == {'mode': 'global'}

    # Reverting back to default -> True
    changed, eff = store.set(GraphType.LINE, spec, {'mode': 'auto'})
    assert changed is True
    assert eff == {'mode': 'auto'}

    # options_for returns keyed map
    opts = store.options_for(GraphType.LINE, (spec,))
    assert opts == {'x_axis': {'mode': 'auto'}}


# ---- GraphOptionsPanel tests (headless via monkeypatched tk/ttk) ------------


def test_options_panel_suppresses_startup_emit_and_forwards_changes(monkeypatch):
    frames_created = []
    wrap_frames_created = []

    class _FakeFrame:
        def __init__(self, parent):
            self.parent = parent
            self.destroyed = False
            self.gridded = False
            frames_created.append(self)

        def grid(self, **_kwargs):
            self.gridded = True

        def grid_columnconfigure(self, *_args, **_kwargs):
            pass

        def grid_rowconfigure(self, *_args, **_kwargs):
            pass

        def destroy(self):
            self.destroyed = True

    class _FakeWrapFrame(_FakeFrame):
        def __init__(self, parent, *, padx=5, pady=5, on_height_change=None):
            super().__init__(parent)
            self.padx = padx
            self.pady = pady
            self.on_height_change = on_height_change
            self.added = []
            wrap_frames_created.append(self)

        def add_many(self, widgets):
            self.added.extend(widgets)

    labels_created = []

    class _FakeLabel:
        def __init__(self, parent, text=''):
            self.parent = parent
            self.text = text
            labels_created.append(self)

        def grid(self, **_kwargs):
            pass

    monkeypatch.setattr('tobes_ui.graph_options.tk.Frame', _FakeFrame)
    monkeypatch.setattr('tobes_ui.graph_options.WrapFrame', _FakeWrapFrame)
    monkeypatch.setattr('tobes_ui.graph_options.ttk.Label', _FakeLabel)

    events = []
    height_cb = lambda _h: None  # pylint: disable=unnecessary-lambda-assignment
    xlim_fn = lambda: (380, 780)  # pylint: disable=unnecessary-lambda-assignment
    spec = OptionSpec(
        key='x_axis',
        control_cls=_StubControl,
        title='X-Axis',
        kwargs={'allow_float': False},
        lim_fetcher='xlim',
    )

    panel = GraphOptionsPanel(
        parent=object(),
        specs=(spec,),
        initial_options={'x_axis': {'mode': 'auto'}},
        on_change=lambda k, v: events.append((k, v)),
        lim_fetchers={'xlim': xlim_fn},
        on_height_change=height_cb,
    )

    # Construction must not emit spurious startup events
    assert not events
    assert not labels_created

    # Control received title, kwargs, lim_fetcher, and was registered in WrapFrame
    ctrl = panel._controls['x_axis']  # pylint: disable=protected-access
    assert ctrl.text == 'X-Axis'
    assert ctrl.kwargs == {'allow_float': False, 'lim_fetcher': xlim_fn}
    assert not ctrl.grid_calls
    assert len(wrap_frames_created) == 1
    assert wrap_frames_created[0].added == [ctrl]
    assert wrap_frames_created[0].on_height_change is height_cb

    # Post-init user edit is forwarded
    ctrl.on_change({'mode': 'global'})
    assert events == [('x_axis', {'mode': 'global'})]

    # Destroy cleans up underlying WrapFrame
    panel.destroy()
    assert wrap_frames_created[0].destroyed is True

    # Empty specs shows empty_text label inside a regular Frame
    empty_panel = GraphOptionsPanel(
        parent=object(),
        specs=(),
        initial_options={},
        on_change=lambda k, v: events.append((k, v)),
        empty_text='Nothing here.',
    )
    assert len(labels_created) == 1
    assert labels_created[0].text == 'Nothing here.'
    empty_panel.destroy()
    assert frames_created[-1].destroyed is True


# ---- XYGraph / GraphLine tests ----------------------------------------------


def test_graph_line_auto_mode_bounds_and_y_margin():
    canvas = make_canvas()
    spec = make_spectrum({400: 100.0, 550: 400.0, 700: 200.0})
    graph = GraphLine(canvas, spectrum=spec)

    assert graph.zoomable is True
    assert graph.xlim == (400, 700)
    assert graph.ylim == pytest.approx((0.0, 400.0 * XYGraph.Y_MARGIN))
    assert canvas.axis.get_xlim() == pytest.approx((400, 700))
    assert canvas.axis.get_ylim() == pytest.approx((0.0, 400.0 * XYGraph.Y_MARGIN))


def test_graph_line_global_mode_with_mixed_additional_items():
    canvas = make_canvas()
    cur = make_spectrum({420: 100.0, 680: 200.0}, name='cur')
    raw_extra = make_spectrum({350: 50.0, 600: 500.0}, name='raw')
    cap_extra = CapturedSpectrum(
        spectrum=make_spectrum({500: 80.0, 820: 300.0}, name='cap'),
        visible=True,
    )
    live_none = LiveCapturedSpectrum(
        spectrum_callable=lambda: None,
        visible=True,
    )
    cap_none = CapturedSpectrum(spectrum=None, visible=True)

    graph = GraphLine(
        canvas,
        spectrum=cur,
        additional_items=[raw_extra, cap_extra, live_none, cap_none],
        options={
            'x_axis': {'mode': 'global'},
            'y_axis': {'mode': 'global'},
        },
    )

    assert graph.xlim == (350, 820)
    assert graph.ylim == pytest.approx((0.0, 500.0 * XYGraph.Y_MARGIN))
    assert canvas.axis.get_xlim() == pytest.approx((350, 820))
    assert canvas.axis.get_ylim() == pytest.approx((0.0, 500.0 * XYGraph.Y_MARGIN))


def test_graph_line_fixed_and_vis_modes_even_when_spectrum_is_none():
    canvas = make_canvas()
    graph = GraphLine(
        canvas,
        spectrum=None,
        options={
            'x_axis': {'mode': 'fixed', 'min': 380, 'max': 750},
            'y_axis': {'mode': 'fixed', 'min': 10.0, 'max': 500.0},
        },
    )

    assert graph.xlim == (380, 750)
    assert graph.ylim == (10.0, 500.0)
    assert canvas.axis.get_xlim() == pytest.approx((380, 750))
    assert canvas.axis.get_ylim() == pytest.approx((10.0, 500.0))

    # Direct 'vis' mode fallback on X axis also resolves to VISIBLE_SPECTRUM
    assert graph.apply_options('x_axis', {'mode': 'vis'}) == OptionApplyResult(
        redraw=True, xlim_changed=True, reset_zoom=True
    )
    assert graph.xlim == AxisControl.VISIBLE_SPECTRUM
    assert canvas.axis.get_xlim() == pytest.approx(AxisControl.VISIBLE_SPECTRUM)


def test_graph_line_apply_options_recomputes_from_cached_last_data():
    canvas = make_canvas()
    cur = make_spectrum({450: 100.0, 650: 200.0})
    wider = CapturedSpectrum(
        spectrum=make_spectrum({380: 50.0, 780: 800.0}),
        visible=True,
    )
    graph = GraphLine(canvas)
    graph.update(cur, additional_items=[wider])

    # Starts in auto mode
    assert graph.xlim == (450, 650)
    assert graph.ylim == pytest.approx((0.0, 200.0 * XYGraph.Y_MARGIN))

    # Switch to global without calling update() again
    assert graph.apply_options('x_axis', {'mode': 'global'}) == OptionApplyResult(
        redraw=True, xlim_changed=True, reset_zoom=True
    )
    assert graph.xlim == (380, 780)
    assert graph.apply_options('y_axis', {'mode': 'global'}) == OptionApplyResult(
        redraw=True
    )
    assert graph.ylim == pytest.approx((0.0, 800.0 * XYGraph.Y_MARGIN))

    # Switch to fixed
    assert graph.apply_options(
        'x_axis', {'mode': 'fixed', 'min': 500, 'max': 600}
    ) == OptionApplyResult(redraw=True, xlim_changed=True, reset_zoom=True)
    assert graph.xlim == (500, 600)
    assert canvas.axis.get_xlim() == pytest.approx((500, 600))

    # Back to auto
    assert graph.apply_options('x_axis', {'mode': 'auto'}) == OptionApplyResult(
        redraw=True, xlim_changed=True, reset_zoom=True
    )
    assert graph.apply_options('y_axis', {'mode': 'auto'}) == OptionApplyResult(
        redraw=True
    )
    assert graph.xlim == (450, 650)
    assert graph.ylim == pytest.approx((0.0, 200.0 * XYGraph.Y_MARGIN))

    # Unknown option key returns no-op OptionApplyResult
    assert graph.apply_options('unknown_key', {'foo': 'bar'}) == OptionApplyResult()


def test_xy_graph_degenerate_spectra_produce_safe_non_singular_limits():
    # 1. spectrum=None
    canvas = make_canvas()
    graph = GraphLine(canvas, spectrum=None)
    assert graph.xlim == XYGraph.DEFAULT_XLIM
    assert graph.ylim == XYGraph.DEFAULT_YLIM
    assert graph.xlim[0] < graph.xlim[1]
    assert graph.ylim[0] < graph.ylim[1]

    # 2. empty spd={}
    empty_spec = make_spectrum({})
    graph.update(empty_spec)
    assert graph.xlim == XYGraph.DEFAULT_XLIM
    assert graph.ylim == XYGraph.DEFAULT_YLIM

    # 3. all-zero spd -> safe Y fallback (0.0, 1.0)
    zero_spec = make_spectrum({400: 0.0, 500: 0.0, 700: 0.0})
    graph.update(zero_spec)
    assert graph.xlim == (400, 700)
    assert graph.ylim == (0.0, 1.0)

    # 4. single-point spd -> non-singular X range and symmetric Y range around 100.0
    single_spec = make_spectrum({550: 100.0})
    graph.update(single_spec)
    assert graph.xlim[0] < graph.xlim[1]
    assert graph.ylim == pytest.approx((0.0, 200.0))

    # 5. invalid fixed min >= max -> falls back to defaults
    graph.apply_options('x_axis', {'mode': 'fixed', 'min': 700, 'max': 400})
    assert graph.xlim == XYGraph.DEFAULT_XLIM


# ---- GraphSpectrum rainbow extent tests -------------------------------------


def test_graph_spectrum_rainbow_extent_tracks_ylim_across_modes():
    canvas = make_canvas()
    cur = make_spectrum(
        {400: 100.0, 550: 200.0, 700: 150.0},
        wl_range=range(380, 780),
    )
    tall = CapturedSpectrum(
        spectrum=make_spectrum({400: 50.0, 600: 600.0, 700: 100.0}),
        visible=True,
    )

    # Before any spectrum, extent uses DEFAULT_XLIM and DEFAULT_YLIM (or fixed)
    graph = GraphSpectrum(canvas)
    assert list(graph._im.get_extent()) == pytest.approx(  # pylint: disable=protected-access
        [380, 780, XYGraph.DEFAULT_YLIM[0], XYGraph.DEFAULT_YLIM[1]]
    )

    # Auto mode
    graph.update(cur, additional_items=[tall])
    expected_auto_y = (0.0, 200.0 * XYGraph.Y_MARGIN)
    assert graph.ylim == pytest.approx(expected_auto_y)
    extent = graph._im.get_extent()  # pylint: disable=protected-access
    assert (extent[0], extent[1]) == pytest.approx((380, 780))
    assert (extent[2], extent[3]) == pytest.approx(expected_auto_y)

    # Global mode via apply_options
    assert graph.apply_options('y_axis', {'mode': 'global'}) == OptionApplyResult(
        redraw=True
    )
    expected_global_y = (0.0, 600.0 * XYGraph.Y_MARGIN)
    assert graph.ylim == pytest.approx(expected_global_y)
    extent = graph._im.get_extent()  # pylint: disable=protected-access
    assert (extent[2], extent[3]) == pytest.approx(expected_global_y)
    assert canvas.axis.get_ylim() == pytest.approx(expected_global_y)

    # Fixed mode via apply_options
    assert graph.apply_options(
        'y_axis', {'mode': 'fixed', 'min': 25.0, 'max': 350.0}
    ) == OptionApplyResult(redraw=True)
    assert graph.ylim == (25.0, 350.0)
    extent = graph._im.get_extent()  # pylint: disable=protected-access
    assert (extent[2], extent[3]) == pytest.approx((25.0, 350.0))
    assert canvas.axis.get_ylim() == pytest.approx((25.0, 350.0))


# ---- Graph.destroy() & non-XY graphs tests ----------------------------------


def test_graph_destroy_removes_extra_axes_clears_and_resets_aspect():
    canvas = make_canvas()
    graph = GraphLine(canvas, spectrum=make_spectrum({400: 10.0, 700: 20.0}))

    ax = canvas.axis
    ax.set_aspect('equal')
    ax.twinx()
    assert len(canvas.figure.axes) == 2
    assert len(ax.lines) > 0

    graph.destroy()

    remaining_axes = list(canvas.figure.axes)
    assert remaining_axes == [ax]
    assert not ax.lines
    assert ax.get_aspect() == 'auto'


def test_graph_tm3018_enforces_clean_limits_and_centers_error_text():
    canvas = make_canvas()
    # Narrow monochromatic-like spectrum -> triggers TM30 error text branch
    narrow_spd = {wl: (1000.0 if wl == 450 else 0.0) for wl in range(380, 781, 5)}
    narrow = make_spectrum(narrow_spd, name='blue-only')

    graph = GraphTM3018(canvas, spectrum=narrow)

    assert graph.zoomable is False
    assert len(graph.OPTION_PANELS) == 2
    ref_spec = next(s for s in graph.OPTION_PANELS if s.key == 'tm30_reference')
    assert ref_spec.key == 'tm30_reference'
    assert ref_spec.shared is True
    assert 'adapt' not in ref_spec.managed_keys
    ax = canvas.axis
    assert graph.xlim == (-1.5, 1.5)
    assert graph.ylim == (-1.5, 1.5)
    assert ax.get_xlim() == pytest.approx((-1.5, 1.5))
    assert ax.get_ylim() == pytest.approx((-1.5, 1.5))
    assert len(ax.texts) == 1
    assert ax.texts[0].get_transform() == ax.transAxes


def test_locus_graph_class_attributes():
    from tobes_ui.controls.gamut import GamutControl  # pylint: disable=import-outside-toplevel
    from tobes_ui.controls.illuminants import (  # pylint: disable=import-outside-toplevel
        IlluminantsControl,
    )
    from tobes_ui.gamut import DEFAULT_GAMUT_OPTIONS  # pylint: disable=import-outside-toplevel
    from tobes_ui.illuminants import (  # pylint: disable=import-outside-toplevel
        DEFAULT_ILLUMINANT_OPTIONS,
    )

    assert GraphCIE1931.ZOOMABLE is False
    assert len(GraphCIE1931.OPTION_PANELS) == 3
    spec, gamut_spec, illum_spec = GraphCIE1931.OPTION_PANELS
    assert spec.key == 'display'
    assert spec.control_cls is DisplayControl
    assert spec.shared is True
    assert spec.managed_keys == frozenset({
        'subtract_dark', 'show_legend', 'show_shadows', 'show_bb_locus', 'show_isotherms',
    })
    assert gamut_spec.key == 'gamut'
    assert gamut_spec.control_cls is GamutControl
    assert gamut_spec.shared is True
    assert gamut_spec.managed_keys == frozenset(DEFAULT_GAMUT_OPTIONS)
    assert illum_spec.key == 'illuminants'
    assert illum_spec.control_cls is IlluminantsControl
    assert illum_spec.shared is True
    assert illum_spec.managed_keys == frozenset(DEFAULT_ILLUMINANT_OPTIONS)
    assert GraphCIE1931.default_options() == {
        'display': {
            'subtract_dark': True,
            'show_legend': True,
            'show_shadows': False,
            'show_bb_locus': True,
            'show_isotherms': True,
        },
        'gamut': dict(DEFAULT_GAMUT_OPTIONS),
        'illuminants': dict(DEFAULT_ILLUMINANT_OPTIONS),
    }


def test_graph_line_class_attributes():
    assert GraphLine.ZOOMABLE is True
    assert len(GraphLine.OPTION_PANELS) == 4
    y_spec = next(s for s in GraphLine.OPTION_PANELS if s.key == 'y_axis')
    assert y_spec.kwargs['show_log'] is True
    assert 'scale' in y_spec.managed_keys
    disp = next(s for s in GraphLine.OPTION_PANELS if s.key == 'display')
    assert disp.control_cls is DisplayControl
    assert disp.kwargs == {'show_shadows_toggle': True}
    assert disp.shared is True
    assert disp.managed_keys == frozenset({'raw_data', 'subtract_dark', 'show_shadows'})
    assert GraphLine.default_options()['display'] == {
        'raw_data': False,
        'subtract_dark': True,
        'show_shadows': False,
    }
    ovl = next(s for s in GraphLine.OPTION_PANELS if s.key == 'overlays')
    assert ovl.shared is True
    assert ovl.managed_keys == frozenset({
        'spectrum_bands', 'photopic', 'scotopic', 'melanopic', 'blackbody', 'blackbody_temp',
    })
    assert GraphLine.default_options()['overlays'] == {
        'spectrum_bands': False, 'photopic': False, 'scotopic': False,
        'melanopic': False, 'blackbody': False, 'blackbody_temp': 5500,
    }


# ---- Empty-state (_clear) regression tests ----------------------------------


def test_graph_line_clears_ghost_artists_on_none_and_empty_spectrum():
    canvas = make_canvas()
    spec = make_spectrum({400: 100.0, 550: 300.0, 700: 150.0}, name='lamp', y_axis='Irradiance')

    graph = GraphLine(canvas)
    # Initial empty state has no line data
    assert len(graph._line.get_xdata()) == 0  # pylint: disable=protected-access

    graph.update(spec)
    assert list(graph._line.get_xdata()) == [400, 550, 700]  # pylint: disable=protected-access
    assert canvas.axis.get_ylabel() == 'Irradiance'
    assert 'lamp' in canvas.axis.get_title()

    # Clearing via None removes plotted line and restores defaults
    graph.update(None, [])
    assert len(graph._line.get_xdata()) == 0  # pylint: disable=protected-access
    assert len(graph._line.get_ydata()) == 0  # pylint: disable=protected-access
    assert canvas.axis.get_ylabel() == XYGraph.DEFAULT_YLABEL
    assert canvas.axis.get_title() == XYGraph.DEFAULT_TITLE
    assert graph.xlim == XYGraph.DEFAULT_XLIM
    assert graph.ylim == XYGraph.DEFAULT_YLIM

    # Re-plotting then passing an empty spd also clears cleanly
    graph.update(spec)
    assert len(graph._line.get_xdata()) == 3  # pylint: disable=protected-access
    graph.update(make_spectrum({}))
    assert len(graph._line.get_xdata()) == 0  # pylint: disable=protected-access
    assert canvas.axis.get_title() == XYGraph.DEFAULT_TITLE


def test_graph_spectrum_clears_and_hides_rainbow_on_none():
    canvas = make_canvas()
    spec = make_spectrum(
        {400: 100.0, 550: 250.0, 700: 120.0},
        name='sun',
        y_axis='Counts (avg)',
        wl_range=range(380, 780),
    )

    graph = GraphSpectrum(canvas)
    assert graph._im.get_visible() is False  # pylint: disable=protected-access
    assert len(graph._line.get_xdata()) == 0  # pylint: disable=protected-access

    graph.update(spec)
    assert graph._im.get_visible() is True  # pylint: disable=protected-access
    assert list(graph._line.get_xdata()) == [400, 550, 700]  # pylint: disable=protected-access
    assert canvas.axis.get_ylabel() == 'Counts (avg)'
    assert 'sun' in canvas.axis.get_title()

    graph.update(None, [])
    assert graph._im.get_visible() is False  # pylint: disable=protected-access
    assert len(graph._line.get_xdata()) == 0  # pylint: disable=protected-access
    assert canvas.axis.get_ylabel() == XYGraph.DEFAULT_YLABEL
    assert canvas.axis.get_title() == XYGraph.DEFAULT_TITLE
    assert graph.xlim == XYGraph.DEFAULT_XLIM
    assert graph.ylim == XYGraph.DEFAULT_YLIM

    # Subsequent valid spectrum makes rainbow visible again
    graph.update(spec)
    assert graph._im.get_visible() is True  # pylint: disable=protected-access
    assert list(graph._line.get_xdata()) == [400, 550, 700]  # pylint: disable=protected-access


def test_locus_graph_clears_point_without_destroying_background():
    canvas = make_canvas()
    spec = make_spectrum(
        {wl: 100.0 for wl in range(380, 781, 10)},
        name='flat-white',
    )

    graph = GraphCIE1931(canvas)
    bg_images = len(canvas.axis.images)
    bg_lines = len(canvas.axis.lines)
    assert graph._point is None  # pylint: disable=protected-access
    assert canvas.axis.get_title() == GraphCIE1931.DEFAULT_TITLE

    graph.update(spec)
    assert graph._point is not None  # pylint: disable=protected-access
    assert graph._point.get_visible() is True  # pylint: disable=protected-access
    assert len(graph._point.get_xdata()) == 1  # pylint: disable=protected-access
    assert 'flat-white' in canvas.axis.get_title()

    # Clear via None: point hidden & emptied, title restored, background preserved
    graph.update(None, [])
    assert graph._point.get_visible() is False  # pylint: disable=protected-access
    assert len(graph._point.get_xdata()) == 0  # pylint: disable=protected-access
    assert canvas.axis.get_title() == GraphCIE1931.DEFAULT_TITLE
    assert len(canvas.axis.images) == bg_images
    assert len(canvas.axis.lines) == bg_lines + 1

    # Re-plotting restores visibility
    graph.update(spec)
    assert graph._point.get_visible() is True  # pylint: disable=protected-access
    assert len(graph._point.get_xdata()) == 1  # pylint: disable=protected-access


def test_graph_tm3018_clears_on_none():
    canvas = make_canvas()
    narrow_spd = {wl: (1000.0 if wl == 450 else 0.0) for wl in range(380, 781, 5)}
    narrow = make_spectrum(narrow_spd, name='blue-only')

    graph = GraphTM3018(canvas, spectrum=narrow)
    assert len(canvas.axis.texts) == 1

    graph.update(None, [])
    assert len(canvas.axis.texts) == 1
    assert canvas.axis.texts[0].get_text() == 'No data'
    assert canvas.axis.texts[0].get_transform() == canvas.axis.transAxes
    assert canvas.axis.get_title() == GraphTM3018.DEFAULT_TITLE
    assert not canvas.axis.lines
    assert not canvas.axis.patches
    assert canvas.axis.axison is False
    assert canvas.axis.get_xlim() == pytest.approx((-1.5, 1.5))
    assert canvas.axis.get_ylim() == pytest.approx((-1.5, 1.5))


# ---- AxisControl state preservation & raw_data graph tests ------------------


def test_axis_control_preserves_fixed_min_max_across_auto_and_vis_switches():
    """AxisControl always emits min/max and emits mode='vis' directly."""
    class _Var:
        def __init__(self, val):
            self._val = val

        def get(self):
            return self._val

        def set(self, val):
            self._val = val

    ctrl = AxisControl.__new__(AxisControl)
    ctrl._suppress_on_change = False  # pylint: disable=protected-access
    ctrl._mode = _Var('fixed')  # pylint: disable=protected-access
    ctrl._fixed_min_spinbox = _Var(400)  # pylint: disable=protected-access
    ctrl._fixed_max_spinbox = _Var(700)  # pylint: disable=protected-access
    emitted = []
    ctrl.on_change = emitted.append

    store = GraphOptionsStore()
    x_spec = XYGraph.OPTION_PANELS[0]

    # Fixed 400..700 on Line
    ctrl._change_cb()  # pylint: disable=protected-access
    changed, eff = store.set(GraphType.LINE, x_spec, emitted[-1])
    assert changed is True
    assert eff == {'mode': 'fixed', 'min': 400, 'max': 700}

    # Switch to Auto -> min/max preserved in store across graph switch
    ctrl._mode.set('auto')  # pylint: disable=protected-access
    ctrl._change_cb()  # pylint: disable=protected-access
    changed, eff = store.set(GraphType.LINE, x_spec, emitted[-1])
    assert changed is True
    assert eff == {'mode': 'auto', 'min': 400, 'max': 700}
    assert store.get(GraphType.SPECTRUM, x_spec) == {'mode': 'auto', 'min': 400, 'max': 700}

    # Switch to Vis -> emits mode='vis' without overwriting 400..700
    ctrl._mode.set('vis')  # pylint: disable=protected-access
    ctrl._change_cb()  # pylint: disable=protected-access
    changed, eff = store.set(GraphType.SPECTRUM, x_spec, emitted[-1])
    assert changed is True
    assert eff == {'mode': 'vis', 'min': 400, 'max': 700}
    assert store.get(GraphType.LINE, x_spec) == {'mode': 'vis', 'min': 400, 'max': 700}

    # Redundant emit of unchanged default on fresh store -> changed=False
    fresh_store = GraphOptionsStore()
    changed, _ = fresh_store.set(
        GraphType.LINE, x_spec, {'mode': 'auto', 'min': 0, 'max': 10000}
    )
    assert changed is False


def test_xy_graph_renders_raw_series_when_display_raw_data_enabled():
    canvas = make_canvas()
    spec = Spectrum(
        status=ExposureStatus.NORMAL,
        exposure=ExposureMode.MANUAL,
        time=10.0,
        spd={400: 10.0, 700: 20.0},
        wavelength_range=range(380, 780),
        wavelengths_raw=[395.5, 550.25, 705.75],
        spd_raw=[5.0, 250.0, 15.0],
        ts=datetime(2026, 1, 1, 12, 0, 0),
        name='raw-test',
        y_axis='Counts',
        device='fake',
        meta={},
    )
    graph = GraphLine(
        canvas,
        spectrum=spec,
        options={'display': {'raw_data': True}},
    )
    assert list(graph._line.get_xdata()) == pytest.approx(  # pylint: disable=protected-access
        [395.5, 550.25, 705.75]
    )
    assert list(graph._line.get_ydata()) == pytest.approx(  # pylint: disable=protected-access
        [5.0, 250.0, 15.0]
    )
    assert graph.xlim == pytest.approx((395.5, 705.75))
    assert graph.ylim == pytest.approx((0.0, 250.0 * XYGraph.Y_MARGIN))

    # Toggling raw_data back to False via apply_options re-renders interpolated spd
    assert graph.apply_options('display', {'raw_data': False}) == OptionApplyResult(
        redraw=True, xlim_changed=True
    )
    assert list(graph._line.get_xdata()) == pytest.approx([400.0, 700.0])  # pylint: disable=protected-access
    assert list(graph._line.get_ydata()) == pytest.approx([10.0, 20.0])  # pylint: disable=protected-access
    assert graph.xlim == pytest.approx((400.0, 700.0))

    # Redundant same-value display emit does not force redraw
    assert graph.apply_options('display', {'raw_data': False}) == OptionApplyResult()

    # Toggling back to True restores raw series
    assert graph.apply_options('display', {'raw_data': True}) == OptionApplyResult(
        redraw=True, xlim_changed=True
    )
    assert list(graph._line.get_xdata()) == pytest.approx(  # pylint: disable=protected-access
        [395.5, 550.25, 705.75]
    )


def test_graph_spectrum_raw_data_updates_rainbow_range():
    canvas = make_canvas()
    spec = Spectrum(
        status=ExposureStatus.NORMAL,
        exposure=ExposureMode.MANUAL,
        time=10.0,
        spd={400: 10.0, 700: 20.0},
        wavelength_range=range(400, 700),
        wavelengths_raw=[348.8, 550.2, 812.4],
        spd_raw=[5.0, 150.0, 10.0],
        ts=datetime(2026, 1, 1, 12, 0, 0),
        name='raw-spec',
        y_axis='Counts',
        device='fake',
        meta={},
    )
    graph = GraphSpectrum(canvas, spectrum=spec)
    assert graph._range == range(400, 700)  # pylint: disable=protected-access

    assert graph.apply_options('display', {'raw_data': True}) == OptionApplyResult(
        redraw=True, xlim_changed=True
    )
    assert graph._range == range(348, 813)  # pylint: disable=protected-access
    extent = graph._im.get_extent()  # pylint: disable=protected-access
    assert (extent[0], extent[1]) == pytest.approx((348, 813))
    assert (extent[2], extent[3]) == pytest.approx((0.0, 150.0 * XYGraph.Y_MARGIN))


def test_y_axis_option_change_preserves_zoomed_x_axis():
    for graph_cls in (GraphLine, GraphSpectrum):
        canvas = make_canvas()
        spec = make_spectrum({380: 10.0, 550: 200.0, 780: 50.0}, wl_range=range(380, 780))
        graph = graph_cls(canvas, spectrum=spec)

        # Simulate XAxisZoomControl zooming into 500..600
        canvas.axis.set_xlim(500.0, 600.0)

        # Changing Y-axis must NOT clobber the zoomed X range
        assert graph.apply_options(
            'y_axis', {'mode': 'fixed', 'min': 0.0, 'max': 500.0}
        ) == OptionApplyResult(redraw=True)
        assert canvas.axis.get_ylim() == pytest.approx((0.0, 500.0))
        assert canvas.axis.get_xlim() == pytest.approx((500.0, 600.0))
        if isinstance(graph, GraphSpectrum):
            extent = graph._im.get_extent()  # pylint: disable=protected-access
            assert (extent[2], extent[3]) == pytest.approx((0.0, 500.0))

        # Changing X-axis explicitly DOES update X limits
        assert graph.apply_options('x_axis', {'mode': 'vis'}) == OptionApplyResult(
            redraw=True, xlim_changed=True, reset_zoom=True
        )
        assert canvas.axis.get_xlim() == pytest.approx(AxisControl.VISIBLE_SPECTRUM)
        assert canvas.axis.get_ylim() == pytest.approx((0.0, 500.0))


def test_plot_gui_option_change_zoom_sync():
    class _StubZoom:
        def __init__(self, showing_all=False):
            self.showing_all = showing_all
            self.calls = []

        def update_limits(self, xlim=None, reset_zoom=False):
            self.calls.append((xlim, reset_zoom))

    canvas = make_canvas()
    spec = Spectrum(
        status=ExposureStatus.NORMAL,
        exposure=ExposureMode.MANUAL,
        time=10.0,
        spd={400: 10.0, 700: 200.0},
        wavelength_range=range(400, 700),
        wavelengths_raw=[390.5, 550.0, 710.5],
        spd_raw=[5.0, 250.0, 15.0],
        ts=datetime(2026, 1, 1, 12, 0, 0),
        name='zoom-sync',
        y_axis='Counts',
        device='fake',
        meta={},
    )
    graph = GraphLine(canvas, spectrum=spec)
    canvas.axis.set_xlim(500.0, 600.0)

    xaz = _StubZoom(showing_all=False)
    gui = make_headless_plot_gui(
        graph=graph,
        graph_type=GraphType.LINE,
        plot_area=PlotAreaWidgets(xaxis_zoom=xaz),
    )

    # 1. Y-axis change: does NOT touch xaxis_zoom and keeps zoomed X on axis
    gui._on_graph_option_change(  # pylint: disable=protected-access
        'y_axis', {'mode': 'fixed', 'min': 0.0, 'max': 100.0}
    )
    assert not xaz.calls
    assert canvas.axis.get_xlim() == pytest.approx((500.0, 600.0))
    assert canvas.axis.get_ylim() == pytest.approx((0.0, 100.0))

    # 2. Display raw_data toggle: updates zoom limits preserving current zoom (reset_zoom=False)
    gui._on_graph_option_change('display', {'raw_data': True})  # pylint: disable=protected-access
    assert xaz.calls == [((390.5, 710.5), False)]

    # 3. X-axis change: resets zoom (reset_zoom=True)
    gui._on_graph_option_change('x_axis', {'mode': 'vis'})  # pylint: disable=protected-access
    assert xaz.calls[-1] == (AxisControl.VISIBLE_SPECTRUM, True)

    # 4. Display toggle when showing_all=True resets zoom to track full range
    xaz.showing_all = True
    gui._on_graph_option_change('display', {'raw_data': False})  # pylint: disable=protected-access
    assert xaz.calls[-1] == (AxisControl.VISIBLE_SPECTRUM, True)


def test_locus_and_tm30_ignore_raw_data_on_non_uniform_real_spectrum():
    # Non-uniform sub-nm raw wavelengths (like OceanOptics Flame-S) must not crash colorimetry
    spec = Spectrum.from_file('examples/cali-sample.json')

    canvas_locus = make_canvas()
    locus = GraphCIE1931(canvas_locus, spectrum=spec, options={'display': {'raw_data': True}})
    assert locus._point is not None  # pylint: disable=protected-access

    canvas_tm30 = make_canvas()
    tm30 = GraphTM3018(canvas_tm30, spectrum=spec, options={'display': {'raw_data': True}})
    assert tm30.xlim == (-1.5, 1.5)


def test_display_control_option_spec_and_shared_store():
    display_spec = next(s for s in XYGraph.OPTION_PANELS if s.key == 'display')
    assert display_spec.control_cls is DisplayControl
    assert display_spec.shared is True
    assert display_spec.default_data == {'raw_data': False, 'subtract_dark': True}
    assert dict(DisplayControl.DEFAULT_DATA) == {'raw_data': False, 'subtract_dark': True}

    # Y-axis spec keeps spinbox width <= 8 and supports negative/large float bounds
    y_spec = next(s for s in XYGraph.OPTION_PANELS if s.key == 'y_axis')
    assert y_spec.kwargs['spinbox_width'] == 8
    assert y_spec.kwargs['absolute_limits'][0] < 0.0
    assert y_spec.kwargs['absolute_limits'][1] > 65535.0

    store = GraphOptionsStore()
    changed, eff = store.set(GraphType.LINE, display_spec, {'raw_data': True})
    assert changed is True
    assert eff == {'raw_data': True, 'subtract_dark': True}
    assert store.get(GraphType.SPECTRUM, display_spec) == {
        'raw_data': True, 'subtract_dark': True,
    }


def _verify_overlay_y_axis_isolation(store, cfg_path, shared_y):
    overlay_x = next(s for s in GraphOverlay.OPTION_PANELS if s.key == 'x_axis')
    overlay_y = next(s for s in GraphOverlay.OPTION_PANELS if s.key == 'y_axis')
    line_x = next(s for s in GraphLine.OPTION_PANELS if s.key == 'x_axis')
    assert overlay_y.shared is False
    assert shared_y.shared is True
    store.set(
        GraphType.OVERLAY, overlay_x, {'mode': 'auto', 'min': 0, 'max': 10000, 'include_ref': True}
    )
    store.set(
        GraphType.OVERLAY,
        overlay_y,
        {'mode': 'fixed', 'min': 0.0, 'max': 2.5, 'include_ref': True, 'scale': 'linear'},
    )
    store.save()
    raw_after = json.loads(cfg_path.read_text(encoding='utf-8'))
    assert raw_after['per_graph']['OVERLAY']['y_axis'] == {
        'mode': 'fixed', 'min': 0.0, 'max': 2.5, 'include_ref': True, 'scale': 'linear',
    }
    assert raw_after['shared']['y_axis'] == {
        'mode': 'fixed', 'min': 1.0, 'max': 250.0, 'scale': 'log',
    }
    reloaded = GraphOptionsStore(path=cfg_path)
    reloaded.load()
    assert (
        reloaded.get(GraphType.OVERLAY, overlay_x)['include_ref']
        and reloaded.get(GraphType.OVERLAY, overlay_y)['include_ref']
        and reloaded.get(GraphType.OVERLAY, overlay_y)['max'] == 2.5
        and reloaded.get(GraphType.LINE, shared_y)['max'] == 250.0
        and reloaded.get(GraphType.LINE, shared_y)['scale'] == 'log'
        and 'include_ref' not in reloaded.get(GraphType.LINE, line_x)
        and 'include_ref' not in reloaded.get(GraphType.LINE, shared_y)
    )
    return reloaded


def test_graph_options_store_persistence_round_trip_and_recovery(tmp_path):
    shared_y = next(s for s in GraphLine.OPTION_PANELS if s.key == 'y_axis')
    shared_disp = next(s for s in GraphLine.OPTION_PANELS if s.key == 'display')
    per_graph_spec = OptionSpec(
        key='custom_per_type',
        control_cls=_StubControl,
        title='Custom',
        shared=False,
        default={'mode': 'auto', 'nested': {'a': 1}},
    )

    cfg_path = tmp_path / 'nested' / 'graph_options.json'
    store = GraphOptionsStore(path=cfg_path)
    assert store.path == cfg_path
    # Missing file load keeps defaults cleanly
    store.load()
    assert store.get(GraphType.LINE, shared_y)['mode'] == 'auto'

    store.set(
        GraphType.LINE,
        shared_y,
        {'mode': 'fixed', 'min': 1.0, 'max': 250.0, 'scale': 'log'},
    )
    store.set(GraphType.LINE, shared_disp, {'raw_data': True, 'show_shadows': True})
    store.set(
        GraphType.CIE1931,
        per_graph_spec,
        {'mode': 'manual', 'nested': {'a': 42}},
    )
    store.save()

    assert cfg_path.exists()
    assert not list(cfg_path.parent.glob('*.tmp'))
    raw = json.loads(cfg_path.read_text(encoding='utf-8'))
    assert raw['shared']['y_axis']['scale'] == 'log'
    assert raw['per_graph']['CIE1931']['custom_per_type'] == {
        'mode': 'manual',
        'nested': {'a': 42},
    }

    reloaded = GraphOptionsStore(path=cfg_path)
    reloaded.load()
    assert reloaded.get(GraphType.LINE, shared_y) == {
        'mode': 'fixed', 'min': 1.0, 'max': 250.0, 'scale': 'log',
    }
    reloaded = _verify_overlay_y_axis_isolation(reloaded, cfg_path, shared_y)
    spectrum_disp = next(s for s in GraphSpectrum.OPTION_PANELS if s.key == 'display')
    assert reloaded.get(GraphType.SPECTRUM, spectrum_disp) == {
        'raw_data': True, 'subtract_dark': True,
    }
    assert reloaded.get(GraphType.CIE1931, per_graph_spec) == {
        'mode': 'manual', 'nested': {'a': 42},
    }
    assert reloaded.get(GraphType.LINE, per_graph_spec) == {'mode': 'auto', 'nested': {'a': 1}}

    # Tolerates unknown GraphType and malformed entries while loading valid ones
    cfg_path.write_text(
        json.dumps(
            {
                'shared': {
                    'display': {'raw_data': True},
                    'bad_scalar': 123,
                },
                'per_graph': {
                    'NO_SUCH_GRAPH': {'custom_per_type': {'mode': 'x'}},
                    'CIE1931': 'not-a-dict',
                    'CIE1960UCS': {'custom_per_type': {'mode': 'valid'}, 'bad': 'skip'},
                },
            }
        ),
        encoding='utf-8',
    )
    reloaded.load()
    assert reloaded.get(GraphType.LINE, shared_disp) == {
        'raw_data': True, 'subtract_dark': True, 'show_shadows': False,
    }
    assert reloaded.get(GraphType.CIE1960UCS, per_graph_spec) == {
        'mode': 'valid',
        'nested': {'a': 1},
    }

    # Corrupt JSON and non-object payload fall back cleanly without raising
    cfg_path.write_text('{invalid json', encoding='utf-8')
    reloaded.load()
    assert reloaded.get(GraphType.LINE, shared_disp)['raw_data'] is False

    cfg_path.write_text('[1, 2, 3]', encoding='utf-8')
    reloaded.load()
    assert reloaded.get(GraphType.LINE, shared_disp)['raw_data'] is False

    # remove() is safe when unbacked, removes existing file, and returns False if absent
    assert GraphOptionsStore().remove() is False
    assert cfg_path.exists()
    assert reloaded.remove() is True
    assert not cfg_path.exists()
    assert reloaded.remove() is False


def test_plot_gui_persists_and_reloads_graph_options(tmp_path, monkeypatch):
    from tobes_ui.app_settings import AppSettings  # pylint: disable=import-outside-toplevel

    cfg_path = tmp_path / 'graph_options.json'

    def _build_gui(store, *, save_graph_options: bool):
        root = HeadlessRoot()
        return PlotGUI(
            root,
            spectrometer=None,
            graph_type=GraphType.LINE,
            refresh_type=RefreshType.DISABLED,
            settings_store=_MemorySettingsStore(
                AppSettings(save_graph_options=save_graph_options)
            ),
            graph_options_store=store,
            view=FakePlotView(
                root,
                plot_area=PlotAreaWidgets(plot_canvas=make_canvas()),
                initial_title=PlotGUI.APP_TITLE,
            ),
        )

    # 1. Opt-in save_graph_options=True persists and reloads across sessions
    store1 = GraphOptionsStore(path=cfg_path)
    gui1 = _build_gui(store1, save_graph_options=True)
    try:
        gui1._on_graph_option_change('display', {'raw_data': True, 'show_shadows': True})  # pylint: disable=protected-access
        gui1._on_graph_option_change(  # pylint: disable=protected-access
            'y_axis', {'mode': 'fixed', 'min': 5.0, 'max': 50.0, 'scale': 'log'}
        )
        assert cfg_path.exists()

        # OSError while saving must log warning and keep in-memory state intact
        monkeypatch.setattr(
            store1, 'save', lambda: (_ for _ in ()).throw(OSError('disk full'))
        )
        gui1._on_graph_option_change('overlays', {'photopic': True})  # pylint: disable=protected-access
        assert gui1._graph._options['overlays']['photopic'] is True  # pylint: disable=protected-access
    finally:
        gui1.close()

    store2 = GraphOptionsStore(path=cfg_path)
    gui2 = _build_gui(store2, save_graph_options=True)
    try:
        assert gui2._graph._options['display']['raw_data'] is True  # pylint: disable=protected-access
        assert gui2._graph._options['display']['show_shadows'] is True  # pylint: disable=protected-access
        assert gui2._graph._options['y_axis']['scale'] == 'log'  # pylint: disable=protected-access
        assert gui2._graph.ylim == pytest.approx((5.0, 50.0))  # pylint: disable=protected-access

        # Disabling with persist=False stops saving new changes without deleting file yet
        gui2.apply_app_settings(AppSettings(save_graph_options=False), persist=False)
        assert cfg_path.exists()
        saved_text = cfg_path.read_text(encoding='utf-8')
        gui2._on_graph_option_change('display', {'raw_data': False, 'show_shadows': False})  # pylint: disable=protected-access
        assert cfg_path.read_text(encoding='utf-8') == saved_text

        # Disabling with persist=True removes the file from disk
        gui2.apply_app_settings(AppSettings(save_graph_options=False), persist=True)
        assert not cfg_path.exists()

        # Re-enabling with persist=True immediately writes current in-memory options
        gui2.apply_app_settings(AppSettings(save_graph_options=True), persist=True)
        assert cfg_path.exists()
        raw = json.loads(cfg_path.read_text(encoding='utf-8'))
        assert raw['shared']['display']['raw_data'] is False
    finally:
        gui2.close()

    # 2. Default save_graph_options=False removes pre-existing file on startup and ignores it
    assert cfg_path.exists()
    store3 = GraphOptionsStore(path=cfg_path)
    gui3 = _build_gui(store3, save_graph_options=False)
    try:
        assert not cfg_path.exists()
        assert gui3._graph._options['y_axis']['scale'] == 'linear'  # pylint: disable=protected-access
        gui3._on_graph_option_change('display', {'raw_data': True})  # pylint: disable=protected-access
        assert not cfg_path.exists()
        assert gui3._graph._options['display']['raw_data'] is True  # pylint: disable=protected-access
    finally:
        gui3.close()


def test_graph_type_switch_with_options_open_draws_once_without_blink():  # pylint: disable=too-many-locals
    import tkinter as tk  # pylint: disable=import-outside-toplevel

    try:
        root = tk.Tk()
        root.geometry('900x650+0+0')
        root.overrideredirect(True)
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')

    def _flush():
        for _ in range(3):
            root.update_idletasks()
            root.update()

    sp = make_spectrum({wl: 1.0 + 10.0 * (wl == 550) for wl in range(380, 781, 5)})
    gui = PlotGUI(
        root,
        None,
        initial_data={'a': sp},
        graph_type=GraphType.LINE,
        graph_options_store=GraphOptionsStore(),
    )
    try:
        gui.action_show_graph_options_panel(True)
        _flush()
        canvas = gui._view.plot_area.plot_canvas  # pylint: disable=protected-access
        tk_widget = canvas.get_tk_widget()
        orig_draw = canvas.draw

        gui.action_show_graph_options_panel(False)
        _flush()
        closed_height = tk_widget.winfo_height()

        gui.action_show_graph_options_panel(True)
        _flush()

        draws: list[tuple[int, int, tuple[int, int]]] = []
        observed_heights: list[int] = []

        def _spy_draw(*args, **kwargs):
            draws.append((
                tk_widget.winfo_width(),
                tk_widget.winfo_height(),
                canvas.get_width_height(physical=True),
            ))
            return orig_draw(*args, **kwargs)

        canvas.draw = _spy_draw
        tk_widget.bind('<Configure>', lambda e: observed_heights.append(e.height), add='+')

        non_empty_prev = True
        for gt in (
            GraphType.CRI,
            GraphType.LINE,
            GraphType.SPECTRUM,
            GraphType.CIE1931,
            GraphType.TM30,
            GraphType.CES,
            GraphType.OVERLAY,
            GraphType.LINE,
        ):
            draws.clear()
            observed_heights.clear()
            gui.action_set_graph_type(gt)
            _flush()

            assert len(draws) == 1, f'{gt.name}: expected 1 draw, got {draws}'
            assert draws[0][2] == draws[0][:2], f'{gt.name}: physical mismatch {draws[0]}'
            has_opts = bool(gui._graph.OPTION_PANELS)  # pylint: disable=protected-access
            if non_empty_prev and has_opts:
                assert all(
                    eh < closed_height - 40 for eh in observed_heights
                ), f'{gt.name}: transient collapse toward {closed_height}: {observed_heights}'
            non_empty_prev = has_opts

        # Class-level draw_idle is restored cleanly (no bound method left on instance dict)
        assert 'draw_idle' not in canvas.__dict__
    finally:
        gui.close()
