"""Tests for ControlPanel subclasses' initialization and change-callback semantics."""

import abc
import tkinter as tk
from tkinter import ttk

import pytest

from tobes_ui.calibration.x_axis_control import XAxisControl
from tobes_ui.controls.axis_control import AxisControl
from tobes_ui.controls.capture import CaptureControl
from tobes_ui.controls.ces import CESControl, CESReferenceControl
from tobes_ui.controls.common import ControlPanel
from tobes_ui.controls.display import DisplayControl
from tobes_ui.controls.integration import IntegrationControl
from tobes_ui.controls.overlays import OverlaysControl
from tobes_ui.controls.peak_detection import PeakDetectionControl
from tobes_ui.controls.reference_match import ReferenceMatchControl
from tobes_ui.controls.reference_scale import ReferenceScaleControl
from tobes_ui.controls.sampling import SamplingControl
from tobes_ui.controls.smoothing import SmoothingControl
from tobes_ui.controls.strong_lines import StrongLinesControl
from tobes_ui.graph_options import GraphOptionsPanel
from tobes_ui.graphs import XYGraph
from tobes_ui.spectrometer import ExposureMode
from tobes_ui.types import RefreshType

from tests.gui_helpers import make_headless_plot_gui

# pylint: disable=missing-function-docstring,missing-class-docstring,protected-access,too-many-lines


@pytest.fixture(name='tk_root')
def _tk_root_fixture():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    yield root
    root.destroy()


ALL_CONTROL_PANELS = [
    (AxisControl, {'show_vis': True, 'allow_float': False, 'absolute_limits': (0, 10000)}),
    (AxisControl, {'show_log': True, 'absolute_limits': (-1e6, 1e9), 'spinbox_width': 8}),
    (CaptureControl, {}),
    (CaptureControl, {'show_dark_corr': False, 'show_nl_corr': False, 'show_max_fps': True}),
    (CESControl, {}),
    (CESReferenceControl, {}),
    (CESReferenceControl, {'show_adapt_toggle': False}),
    (DisplayControl, {}),
    (DisplayControl, {'show_legend_toggle': True}),
    (DisplayControl, {'show_shadows_toggle': True}),
    (DisplayControl, {'show_raw_data_toggle': False, 'show_shadows_toggle': True}),
    (
        DisplayControl,
        {'show_raw_data_toggle': False, 'show_legend_toggle': True, 'show_shadows_toggle': True},
    ),
    (
        DisplayControl,
        {
            'show_raw_data_toggle': False,
            'show_legend_toggle': True,
            'show_shadows_toggle': True,
            'show_bb_locus_toggle': True,
            'show_isotherms_toggle': True,
        },
    ),
    (IntegrationControl, {}),
    (IntegrationControl, {'exposure_limits': (0.1, 5000.0)}),
    (OverlaysControl, {}),
    (OverlaysControl, {'show_bands_toggle': False}),
    (PeakDetectionControl, {}),
    (ReferenceMatchControl, {}),
    (ReferenceScaleControl, {}),
    (SamplingControl, {}),
    (SmoothingControl, {}),
    (StrongLinesControl, {}),
    (XAxisControl, {}),
]


@pytest.mark.parametrize('ctrl_cls,kwargs', ALL_CONTROL_PANELS)
def test_control_panel_does_not_fire_on_change_during_init(tk_root, ctrl_cls, kwargs):
    events = []
    ctrl = ctrl_cls(tk_root, on_change=events.append, **kwargs)
    assert not events
    assert isinstance(ctrl.controls_state, dict)


def test_axis_control_init_state_and_user_change(tk_root):
    events = []
    ctrl = AxisControl(
        tk_root,
        data={'mode': 'auto', 'min': 400, 'max': 700},
        show_vis=True,
        allow_float=False,
        absolute_limits=(0, 10000),
        on_change=events.append,
    )
    assert not events
    assert ctrl.controls_state == {'mode': 'auto', 'min': 400, 'max': 700}
    # Spinboxes start disabled in auto mode
    assert str(ctrl._fixed_min_spinbox.spinbox().cget('state')) == 'disabled'

    # Switching to fixed enables spinboxes and fires on_change once
    ctrl._mode.set('fixed')
    assert str(ctrl._fixed_min_spinbox.spinbox().cget('state')) == 'normal'
    assert events == [{'mode': 'fixed', 'min': 400, 'max': 700}]
    assert ctrl.controls_state == {'mode': 'fixed', 'min': 400, 'max': 700}

    # Updating spinbox with on_change=None still keeps controls_state synced
    ctrl.on_change = None
    ctrl._fixed_min_spinbox.set(450)
    assert ctrl.controls_state == {'mode': 'fixed', 'min': 450, 'max': 700}


def test_integration_control_init_state_and_user_change(tk_root):
    events = []
    ctrl = IntegrationControl(
        tk_root,
        data={'mode': 'auto', 'min': 5, 'max': 500},
        disabled_minmax=False,
        on_change=events.append,
    )
    assert not events
    assert ctrl.controls_state == {'mode': 'auto', 'min': 5, 'max': 500}
    assert str(ctrl._auto_min_spinbox.spinbox().cget('state')) == 'normal'
    assert str(ctrl._manual_value_spinbox.spinbox().cget('state')) == 'disabled'

    # User switches to manual mode
    ctrl._mode.set('manual')
    assert str(ctrl._auto_min_spinbox.spinbox().cget('state')) == 'disabled'
    assert str(ctrl._manual_value_spinbox.spinbox().cget('state')) == 'normal'
    assert events == [{'mode': 'manual', 'value': IntegrationControl.INITIAL_MANUAL}]

    # With on_change=None, controls_state still tracks edits
    ctrl.on_change = None
    ctrl._manual_value_spinbox.set(250)
    assert ctrl.controls_state == {'mode': 'manual', 'value': 250}


def test_display_capture_sampling_and_smoothing_controls_sync(tk_root):
    # DisplayControl
    events = []
    disp = DisplayControl(tk_root, data={'raw_data': True}, on_change=events.append)
    assert not events
    assert disp.controls_state == {'raw_data': True, 'subtract_dark': True}
    disp._raw_data.set(False)
    disp._change_cb()
    assert events == [{'raw_data': False, 'subtract_dark': True}]
    disp.on_change = None
    disp._raw_data.set(True)
    disp._change_cb()
    assert disp.controls_state == {'raw_data': True, 'subtract_dark': True}

    # CaptureControl
    events.clear()
    cap = CaptureControl(
        tk_root,
        data={'correct_dark_counts': True, 'correct_nonlinearity': False, 'max_fps': 2.0},
        on_change=events.append,
    )
    assert not events
    assert cap.controls_state == {
        'correct_dark_counts': True,
        'correct_nonlinearity': False,
        'max_fps': 2.0,
    }
    cap._max_fps_spinbox.set(5.0)
    assert events[-1]['max_fps'] == pytest.approx(5.0)

    # SamplingControl & SmoothingControl
    events.clear()
    samp = SamplingControl(tk_root, on_change=events.append)
    assert not events
    assert samp.controls_state == {'mode': 'avg', 'samples': 1}
    samp._mode.set('max')
    assert events == [{'mode': 'max', 'samples': 1}]

    events.clear()
    smooth = SmoothingControl(tk_root, on_change=events.append)
    assert not events
    assert smooth.controls_state == {'mode': 'boxcar', 'width': 0}
    smooth._width_spinbox.set(3)
    assert events == [{'mode': 'boxcar', 'width': 3}]


def test_reference_scale_and_legend_display_controls_sync(tk_root):
    # DisplayControl with show_legend_toggle=True
    events = []
    disp_leg = DisplayControl(
        tk_root,
        data={'raw_data': False, 'show_legend': False},
        show_legend_toggle=True,
        on_change=events.append,
    )
    assert not events
    assert disp_leg.controls_state == {
        'raw_data': False, 'subtract_dark': True, 'show_legend': False,
    }
    disp_leg._show_legend.set(True)
    disp_leg._change_cb()
    assert events == [{'raw_data': False, 'subtract_dark': True, 'show_legend': True}]
    assert dict(DisplayControl.DEFAULT_DATA) == {'raw_data': False, 'subtract_dark': True}

    # DisplayControl with show_raw_data_toggle=False and show_shadows_toggle=True
    events.clear()
    disp_shad = DisplayControl(
        tk_root,
        data={'show_shadows': False},
        show_raw_data_toggle=False,
        show_shadows_toggle=True,
        on_change=events.append,
    )
    assert not events
    assert disp_shad.controls_state == {'subtract_dark': True, 'show_shadows': False}
    assert disp_shad._raw_data is None
    assert len(disp_shad.winfo_children()) == 2
    disp_shad._show_shadows.set(True)
    disp_shad._change_cb()
    assert events == [{'subtract_dark': True, 'show_shadows': True}]
    assert disp_shad.controls_state == {'subtract_dark': True, 'show_shadows': True}
    assert dict(DisplayControl.DEFAULT_DATA) == {'raw_data': False, 'subtract_dark': True}

    # DisplayControl with both raw_data and show_shadows toggles (GraphLine)
    events.clear()
    disp_both = DisplayControl(
        tk_root,
        data={'raw_data': False, 'show_shadows': False},
        show_shadows_toggle=True,
        on_change=events.append,
    )
    assert not events
    assert disp_both.controls_state == {
        'raw_data': False, 'subtract_dark': True, 'show_shadows': False,
    }
    assert len(disp_both.winfo_children()) == 3
    disp_both._show_shadows.set(True)
    disp_both._change_cb()
    assert events == [{'raw_data': False, 'subtract_dark': True, 'show_shadows': True}]
    assert disp_both.controls_state == {
        'raw_data': False, 'subtract_dark': True, 'show_shadows': True,
    }


def test_transform_control_sync(tk_root):
    # ReferenceScaleControl (renamed Transform, 4x2 compact layout, ±Δλ spinbox)
    events = []
    ref_ctrl = ReferenceScaleControl(
        tk_root,
        data={'mode': 'none', 'wavelength': 550, 'delta': 0.0},
        on_change=events.append,
    )
    assert not events
    assert str(ref_ctrl.cget('text')) == 'Transform'
    assert ref_ctrl.controls_state == {'mode': 'none', 'wavelength': 550, 'delta': 0.0}
    assert str(ref_ctrl._wavelength_spinbox.spinbox().cget('state')) == 'disabled'
    assert str(ref_ctrl._delta_spinbox.spinbox().cget('state')) == 'disabled'
    max_row = max(int(child.grid_info()['row']) for child in ref_ctrl.winfo_children())
    assert max_row <= 3  # 4 rows max (0-indexed)

    for mode_val in ('ratio', 'absorbance', 'difference', 'peak', 'area'):
        ref_ctrl._mode.set(mode_val)
        assert str(ref_ctrl._wavelength_spinbox.spinbox().cget('state')) == 'disabled'
        assert str(ref_ctrl._delta_spinbox.spinbox().cget('state')) == 'disabled'
        assert events[-1] == {'mode': mode_val, 'wavelength': 550, 'delta': 0.0}

    ref_ctrl._mode.set('match')
    assert str(ref_ctrl._wavelength_spinbox.spinbox().cget('state')) == 'normal'
    assert str(ref_ctrl._delta_spinbox.spinbox().cget('state')) == 'normal'
    assert events[-1] == {'mode': 'match', 'wavelength': 550, 'delta': 0.0}

    ref_ctrl._wavelength_spinbox.set(620)
    assert events[-1] == {'mode': 'match', 'wavelength': 620, 'delta': 0.0}
    ref_ctrl._delta_spinbox._perform_step(1)
    assert events[-1] == {'mode': 'match', 'wavelength': 620, 'delta': 0.5}
    ref_ctrl.on_change = None
    ref_ctrl._wavelength_spinbox.set(632.8)
    ref_ctrl._delta_spinbox.set(2.5)
    assert ref_ctrl.controls_state == {'mode': 'match', 'wavelength': 632.8, 'delta': 2.5}
    ref_ctrl._wavelength_spinbox.set(2500.0)
    assert ref_ctrl.controls_state == {'mode': 'match', 'wavelength': 2500.0, 'delta': 2.5}
    tips = {val: tip for val, _lbl, _r, _c, tip in ref_ctrl._MODE_SPECS}
    assert 'over its full range' in tips['peak']
    assert 'over its full range' in tips['area']


def test_calibration_and_strong_lines_controls_sync(tk_root):
    # PeakDetectionControl & ReferenceMatchControl
    events = []
    peak = PeakDetectionControl(tk_root, on_change=events.append)
    assert not events
    assert peak.controls_state == {'prominence': 50, 'distance': 15, 'window_length': 20}
    peak._distance_spinbox.set(25)
    assert events == [{'prominence': 50, 'distance': 25, 'window_length': 20}]

    events.clear()
    ref = ReferenceMatchControl(tk_root, on_change=events.append)
    assert not events
    assert ref.controls_state == {'delta_plus': 3.0, 'delta_minus': 3.0}
    ref._delta_plus_spinbox.set(4.5)
    assert events == [{'delta_plus': 4.5, 'delta_minus': 3.0}]

    # Calibration XAxisControl
    events.clear()
    xaxis = XAxisControl(tk_root, on_change=events.append)
    assert not events
    assert xaxis.controls_state == {'mode': 'init'}
    assert str(xaxis._fixed_min_spinbox.spinbox().cget('state')) == 'disabled'
    xaxis._mode.set('fixed')
    assert str(xaxis._fixed_min_spinbox.spinbox().cget('state')) == 'normal'
    assert events[-1]['mode'] == 'fixed'

    # StrongLinesControl preserves on_change passed to __init__
    events.clear()
    strong = StrongLinesControl(tk_root, on_change=events.append)
    assert not events
    first_elem = next(iter(strong._vars))
    strong._vars[first_elem].set(True)
    strong._change_cb(first_elem)
    assert len(events) == 1
    assert first_elem in events[0]


def test_graph_options_panel_with_real_controls_does_not_emit_on_init(tk_root):
    events = []
    panel = GraphOptionsPanel(
        parent=tk_root,
        specs=XYGraph.OPTION_PANELS,
        initial_options=XYGraph.default_options(),
        on_change=lambda k, v: events.append((k, v)),
        lim_fetchers={'xlim': lambda: (380, 780), 'ylim': lambda: (0.0, 100.0)},
    )
    assert not events

    # Post-init change propagates cleanly
    panel._controls['display']._raw_data.set(True)
    panel._controls['display']._change_cb()
    assert events == [('display', {'raw_data': True, 'subtract_dark': True})]
    panel.destroy()


def test_initial_integration_config_reads_spectrometer_auto_bounds():
    class _FakeSM:
        def __init__(self, props):
            self._props = dict(props)

        def properties(self):
            return dict(self._props)

        def property_get(self, name):
            return self._props[name]

    # 1. Auto mode with unset auto min/max -> preserves None on spectrometer, no min/max injected
    gui = make_headless_plot_gui(
        spectrometer=_FakeSM({
            'exposure_mode': ExposureMode.AUTOMATIC,
            'exposure_time': 100000,
            'auto_min_exposure_time': None,
            'auto_max_exposure_time': None,
        })
    )
    cfg, disabled = gui._acquisition.initial_integration_config()
    assert cfg == {'mode': 'auto'}
    assert disabled is False

    # 2. Auto mode with configured auto min/max -> converted from us to ms
    gui = make_headless_plot_gui(
        spectrometer=_FakeSM({
            'exposure_mode': ExposureMode.AUTOMATIC,
            'exposure_time': 100000,
            'auto_min_exposure_time': 5000,
            'auto_max_exposure_time': 250000,
        })
    )
    cfg, disabled = gui._acquisition.initial_integration_config()
    assert cfg == {'mode': 'auto', 'min': 5, 'max': 250}
    assert disabled is False

    # 3. Manual mode without auto min/max support -> disabled_minmax=True
    gui = make_headless_plot_gui(
        spectrometer=_FakeSM({
            'exposure_mode': ExposureMode.MANUAL,
            'exposure_time': 75000,
        })
    )
    cfg, disabled = gui._acquisition.initial_integration_config()
    assert cfg == {'mode': 'manual', 'value': 75.0}
    assert disabled is True


def test_setup_capture_options_frame_does_not_overwrite_spectrometer_properties(tk_root):
    class _SpySM:
        def __init__(self):
            self._props = {
                'exposure_mode': ExposureMode.AUTOMATIC,
                'exposure_time': 100000,
                'auto_min_exposure_time': None,
                'auto_max_exposure_time': None,
                'max_fps': 0.8,
                'correct_dark_counts': True,
                'correct_nonlinearity': False,
            }
            self.set_many_calls = []

        def properties(self):
            return dict(self._props)

        def property_get(self, name):
            return self._props[name]

        def property_getdef(self, name, default):
            return self._props.get(name, default)

        def properties_set_many(self, updates):
            self.set_many_calls.append(dict(updates))
            self._props.update(updates)

    gui = make_headless_plot_gui(
        spectrometer=_SpySM(),
        refresh_type=RefreshType.NONE,
    )

    from tobes_ui.plot_view import PlotView  # pylint: disable=import-outside-toplevel

    view = PlotView(gui._root)
    frame = view.build_capture_options_frame(
        tk_root,
        gui._build_capture_panel_config(),
        gui._make_view_config().capture_callbacks,
    )
    sm = gui._acquisition.spectrometer
    assert not sm.set_many_calls
    assert sm.property_get('auto_min_exposure_time') is None
    assert sm.property_get('auto_max_exposure_time') is None
    frame.destroy()


def test_control_panel_requires_default_data_on_concrete_subclasses():
    with pytest.raises(TypeError, match="_MissingDefaultPanel must define DEFAULT_DATA"):
        class _MissingDefaultPanel(ControlPanel):  # pylint: disable=too-many-ancestors
            def _setup_gui(self):
                pass

    # Abstract intermediate subclasses may omit DEFAULT_DATA
    class _AbstractMidPanel(ControlPanel):  # pylint: disable=too-many-ancestors
        @abc.abstractmethod
        def _extra(self):
            pass

        def _setup_gui(self):
            pass

    assert _AbstractMidPanel.DEFAULT_DATA is None

    # Concrete descendant of abstract intermediate still must define DEFAULT_DATA
    with pytest.raises(TypeError, match="_ConcreteLeafMissing must define DEFAULT_DATA"):
        class _ConcreteLeafMissing(_AbstractMidPanel):  # pylint: disable=too-many-ancestors
            def _extra(self):
                pass


def test_control_panel_deep_copies_default_and_passed_data(monkeypatch):
    monkeypatch.setattr(ttk.LabelFrame, '__init__', lambda self, *_a, **_kw: None)

    class _NestedDefaultPanel(ControlPanel):  # pylint: disable=too-many-ancestors
        DEFAULT_DATA = {'mode': 'auto', 'nested': {'items': [1, 2]}}

        def _setup_gui(self):
            pass

    p1 = _NestedDefaultPanel(parent=None)
    p2 = _NestedDefaultPanel(parent=None)
    p1.controls_state['mode'] = 'fixed'
    p1.controls_state['nested']['items'].append(3)

    assert p2.controls_state == {'mode': 'auto', 'nested': {'items': [1, 2]}}
    assert _NestedDefaultPanel.DEFAULT_DATA == {'mode': 'auto', 'nested': {'items': [1, 2]}}

    passed = {'mode': 'manual', 'nested': {'items': [9]}}
    p3 = _NestedDefaultPanel(parent=None, data=passed)
    p3.controls_state['nested']['items'].append(10)
    assert passed == {'mode': 'manual', 'nested': {'items': [9]}}


def test_capture_control_capabilities_and_freerun_max_fps(tk_root):
    # Default CaptureControl allows max_fps=0 (freerun) and clamps negative values to 0.0
    events = []
    cap_all = CaptureControl(tk_root, data={'max_fps': 1.5}, on_change=events.append)
    cap_all._max_fps_spinbox.set(0.0)
    assert cap_all.controls_state['max_fps'] == pytest.approx(0.0)
    assert events[-1]['max_fps'] == pytest.approx(0.0)
    cap_all._max_fps_spinbox.set(-5.0)
    assert cap_all.controls_state['max_fps'] == pytest.approx(0.0)
    cap_all._max_fps_spinbox.set(1000.0)
    assert cap_all.controls_state['max_fps'] == pytest.approx(1000.0)
    cap_all.destroy()

    # FakeSpectrometer-style: max_fps only (no dark or NL checkboxes shown)
    events.clear()
    cap_fps_only = CaptureControl(
        tk_root,
        data={'max_fps': 0.5},
        show_dark_corr=False,
        show_nl_corr=False,
        show_max_fps=True,
        max_fps_limits=(0.0, 1000.0),
        on_change=events.append,
    )
    assert not events
    assert cap_fps_only._cd_cbox is None
    assert cap_fps_only._nl_cbox is None
    assert cap_fps_only._max_fps_spinbox is not None
    assert cap_fps_only._max_fps_spinbox.grid_info()['row'] == 0
    assert cap_fps_only.controls_state == {'max_fps': 0.5}
    cap_fps_only._max_fps_spinbox.set(0.0)
    assert cap_fps_only.controls_state == {'max_fps': 0.0}
    assert events == [{'max_fps': 0.0}]
    cap_fps_only.destroy()

    # Dark-only and NL-only configurations emit only their own keys
    cap_dark = CaptureControl(
        tk_root,
        data={'correct_dark_counts': True},
        show_dark_corr=True,
        show_nl_corr=False,
        show_max_fps=False,
    )
    assert cap_dark._cd_cbox is not None
    assert cap_dark._nl_cbox is None
    assert cap_dark._max_fps_spinbox is None
    assert cap_dark.controls_state == {'correct_dark_counts': True}
    cap_dark.destroy()

    cap_nl = CaptureControl(
        tk_root,
        data={'correct_nonlinearity': True},
        show_dark_corr=False,
        show_nl_corr=True,
        show_max_fps=False,
    )
    assert cap_nl._cd_cbox is None
    assert cap_nl._nl_cbox is not None
    assert cap_nl._max_fps_spinbox is None
    assert cap_nl.controls_state == {'correct_nonlinearity': True}
    cap_nl.destroy()


def test_integration_control_sub_ms_backend_bounds_and_label_click(tk_root):
    events = []
    ctrl = IntegrationControl(
        tk_root,
        data={'mode': 'auto', 'min': 0.5, 'max': 5000.0, 'value': 0.2},
        exposure_limits=(0.1, 5000.0),
        on_change=events.append,
    )
    assert not events
    assert ctrl.controls_state == {'mode': 'auto', 'min': 0.5, 'max': 5000.0}
    assert float(ctrl._auto_min_spinbox.increment) == pytest.approx(0.1)
    assert float(ctrl._auto_max_spinbox.increment) == pytest.approx(1.0)
    assert float(ctrl._manual_value_spinbox.increment) == pytest.approx(0.1)

    ctrl._auto_min_spinbox.set(0.05)
    assert ctrl.controls_state['min'] == pytest.approx(0.1)
    ctrl._auto_max_spinbox.set(10000.0)
    assert ctrl.controls_state['max'] == pytest.approx(5000.0)

    # Label formatting preserves sub-ms float and click copies float into manual mode
    ctrl.integration_time = None
    assert ctrl._integration_time_var.get() == 'n/a'
    ctrl._on_integration_time_click(None)
    assert ctrl._mode.get() == 'auto'

    ctrl.integration_time = 0.5
    assert ctrl._integration_time_var.get() == '0.5'
    assert ctrl.integration_time == pytest.approx(0.5)
    events.clear()
    ctrl._on_integration_time_click(None)
    assert ctrl._mode.get() == 'manual'
    assert ctrl.controls_state == {'mode': 'manual', 'value': pytest.approx(0.5)}
    assert events == [{'mode': 'manual', 'value': pytest.approx(0.5)}]
    ctrl.destroy()


def test_initial_integration_config_and_setup_capture_options_capabilities(tk_root):
    class _BackendSpySM:
        def __init__(self, props, info_map):
            self._props = dict(props)
            self._info_map = dict(info_map)

        def properties(self):
            return dict(self._props)

        def property_get(self, name):
            return self._props[name]

        def property_info(self, name):
            return self._info_map.get(name)

    # TorchBearer-like: (100, 5000000) us -> (0.1, 5000.0) ms, no capture props
    tb_sm = _BackendSpySM(
        {'exposure_mode': ExposureMode.MANUAL, 'exposure_time': 500},
        {'exposure_time': {'name': 'exposure_time', 'min': 100, 'max': 5000000}},
    )
    tb_gui = make_headless_plot_gui(spectrometer=tb_sm, refresh_type=RefreshType.NONE)
    assert tb_gui._acquisition.exposure_limits_ms() == pytest.approx((0.1, 5000.0))
    cfg, disabled = tb_gui._acquisition.initial_integration_config()
    assert cfg == {'mode': 'manual', 'value': pytest.approx(0.5)}
    assert disabled is True
    from tobes_ui.plot_view import PlotView  # pylint: disable=import-outside-toplevel

    tb_view = PlotView(tb_gui._root)
    tb_frame = tb_view.build_capture_options_frame(
        tk_root,
        tb_gui._build_capture_panel_config(),
        tb_gui._make_view_config().capture_callbacks,
    )
    assert tb_view.capture.capture_control is None
    assert tb_view.capture.integration_control._exposure_limits == pytest.approx(
        (0.1, 5000.0)
    )
    tb_frame.destroy()

    # FakeSpectrometer-like: max_fps only (no dark/NL), Ocean-like exposure bounds
    fake_sm = _BackendSpySM(
        {
            'exposure_mode': ExposureMode.AUTOMATIC,
            'exposure_time': 10000,
            'auto_min_exposure_time': None,
            'auto_max_exposure_time': None,
            'max_fps': 0.5,
        },
        {
            'exposure_time': {'name': 'exposure_time', 'min': 1000, 'max': 65000000},
            'max_fps': {'name': 'max_fps', 'min': 0.0, 'max': 1000.0},
        },
    )
    fake_gui = make_headless_plot_gui(spectrometer=fake_sm, refresh_type=RefreshType.NONE)
    fake_view = PlotView(fake_gui._root)
    fake_frame = fake_view.build_capture_options_frame(
        tk_root,
        fake_gui._build_capture_panel_config(),
        fake_gui._make_view_config().capture_callbacks,
    )
    cap_ctrl = fake_view.capture.capture_control
    assert cap_ctrl._cd_cbox is None
    assert cap_ctrl._nl_cbox is None
    assert cap_ctrl._max_fps_spinbox is not None
    assert cap_ctrl.controls_state == {'max_fps': pytest.approx(0.5)}
    assert fake_view.capture.integration_control._exposure_limits == pytest.approx(
        (1.0, 65000.0)
    )
    fake_frame.destroy()


def test_axis_control_show_log_emits_scale_and_preserves_non_log_default(tk_root):
    events = []
    y_ctrl = AxisControl(
        tk_root,
        show_log=True,
        absolute_limits=(-1e6, 1e9),
        spinbox_width=7,
        data={'mode': 'auto', 'min': 0.0, 'max': 65535.0, 'scale': 'linear'},
        on_change=events.append,
    )
    assert not events
    assert y_ctrl._log_scale is not None
    assert y_ctrl.controls_state == {
        'mode': 'auto',
        'min': 0.0,
        'max': 65535.0,
        'scale': 'linear',
    }

    log_cb = next(
        w for w in y_ctrl.winfo_children()
        if isinstance(w, ttk.Checkbutton) and w.cget('text') == 'Log'
    )
    assert log_cb.grid_info()['sticky'] == ''
    assert int(log_cb.grid_info()['column']) == 1

    y_ctrl._log_scale.set(True)
    y_ctrl._change_cb()
    assert events[-1] == {
        'mode': 'auto',
        'min': 0.0,
        'max': 65535.0,
        'scale': 'log',
    }

    y_ctrl._log_scale.set(False)
    y_ctrl._change_cb()
    assert events[-1] == {
        'mode': 'auto',
        'min': 0.0,
        'max': 65535.0,
        'scale': 'linear',
    }
    y_ctrl.destroy()

    y_log = AxisControl(
        tk_root,
        show_log=True,
        data={'mode': 'auto', 'scale': 'log'},
    )
    assert y_log._log_scale.get() is True
    assert y_log.controls_state['scale'] == 'log'
    assert y_log.controls_state['min'] == pytest.approx(0.0)
    y_log.destroy()

    xy_log = AxisControl(tk_root, show_vis=True, show_log=True)
    xy_log_cb = next(
        w for w in xy_log.winfo_children()
        if isinstance(w, ttk.Checkbutton) and w.cget('text') == 'Log'
    )
    assert xy_log_cb.grid_info()['sticky'] == ''
    assert int(xy_log_cb.grid_info()['columnspan']) == 2
    xy_log.destroy()

    x_ctrl = AxisControl(tk_root, show_vis=True, allow_float=False)
    assert x_ctrl._log_scale is None
    assert 'scale' not in x_ctrl.controls_state
    x_ctrl.destroy()


def test_overlays_control_toggles_and_show_bands_flag(tk_root):
    events = []
    ctrl = OverlaysControl(
        tk_root,
        data={
            'spectrum_bands': True,
            'photopic': False,
            'scotopic': True,
            'melanopic': False,
        },
        on_change=lambda data: events.append(dict(data)),
    )
    assert not events
    band_labels = [
        str(child.cget('text'))
        for child in ctrl.winfo_children()
        if child.winfo_class() == 'TCheckbutton'
    ]
    assert 'Spectral bands' in band_labels
    assert ctrl.controls_state == {
        'spectrum_bands': True,
        'photopic': False,
        'scotopic': True,
        'melanopic': False,
        'blackbody': False,
        'blackbody_temp': OverlaysControl.DEFAULT_BLACKBODY_TEMP,
    }
    assert str(ctrl._blackbody_temp_spinbox.spinbox().cget('state')) == 'disabled'

    ctrl._vars['photopic'].set(True)
    ctrl._change_cb()
    assert events == [{
        'spectrum_bands': True,
        'photopic': True,
        'scotopic': True,
        'melanopic': False,
        'blackbody': False,
        'blackbody_temp': OverlaysControl.DEFAULT_BLACKBODY_TEMP,
    }]

    ctrl._vars['blackbody'].set(True)
    ctrl._on_mode_change()
    assert str(ctrl._blackbody_temp_spinbox.spinbox().cget('state')) == 'normal'
    assert events[-1]['blackbody'] is True

    ctrl._blackbody_temp_spinbox.set(6500)
    assert events[-1] == {
        'spectrum_bands': True,
        'photopic': True,
        'scotopic': True,
        'melanopic': False,
        'blackbody': True,
        'blackbody_temp': 6500,
    }
    ctrl.destroy()

    no_bands_events = []
    ctrl_no_bands = OverlaysControl(
        tk_root,
        show_bands_toggle=False,
        data={
            'spectrum_bands': True, 'photopic': True, 'scotopic': False,
            'melanopic': False, 'blackbody': False, 'blackbody_temp': 'bad',
        },
        on_change=lambda data: no_bands_events.append(dict(data)),
    )
    assert not no_bands_events
    assert 'spectrum_bands' not in ctrl_no_bands._vars
    assert ctrl_no_bands.controls_state == {
        'photopic': True,
        'scotopic': False,
        'melanopic': False,
        'blackbody': False,
        'blackbody_temp': OverlaysControl.DEFAULT_BLACKBODY_TEMP,
    }
    ctrl_no_bands._vars['melanopic'].set(True)
    ctrl_no_bands._change_cb()
    assert no_bands_events == [{
        'photopic': True,
        'scotopic': False,
        'melanopic': True,
        'blackbody': False,
        'blackbody_temp': OverlaysControl.DEFAULT_BLACKBODY_TEMP,
    }]
    ctrl_no_bands.destroy()


def test_display_control_bb_locus_and_isotherms_toggles(tk_root):
    events = []
    disp_locus = DisplayControl(
        tk_root,
        data={'show_bb_locus': True, 'show_isotherms': True},
        show_raw_data_toggle=False,
        show_bb_locus_toggle=True,
        show_isotherms_toggle=True,
        on_change=events.append,
    )
    assert not events
    assert disp_locus.controls_state == {
        'subtract_dark': True, 'show_bb_locus': True, 'show_isotherms': True,
    }
    assert len(disp_locus.winfo_children()) == 3
    disp_locus._show_bb_locus.set(False)
    disp_locus._change_cb()
    assert events[-1] == {'subtract_dark': True, 'show_bb_locus': False, 'show_isotherms': True}
    disp_locus._show_isotherms.set(False)
    disp_locus._change_cb()
    assert events[-1] == {'subtract_dark': True, 'show_bb_locus': False, 'show_isotherms': False}
    assert disp_locus.controls_state == {
        'subtract_dark': True, 'show_bb_locus': False, 'show_isotherms': False,
    }
    disp_locus.destroy()


def test_display_control_dark_available_and_two_column_layout(tk_root):
    events = []
    flags = ('show_legend', 'show_shadows', 'show_bb_locus', 'show_isotherms')
    disp = DisplayControl(
        tk_root,
        data={'subtract_dark': True, 'show_shadows': False},
        show_raw_data_toggle=False,
        **{f'{name}_toggle': True for name in flags},
        dark_available=False,
        on_change=events.append,
    )
    assert not events
    assert str(disp._subtract_dark_cbox.cget('state')) == 'disabled'
    assert disp._subtract_dark.get() is True

    # 5 toggles -> 2 columns with at most 4 rows (3 rows x 2 cols)
    grid_infos = [child.grid_info() for child in disp.winfo_children()]
    assert len(grid_infos) == 5
    max_row = max(int(info['row']) for info in grid_infos)
    max_col = max(int(info['column']) for info in grid_infos)
    assert max_row <= 3  # <= 4 rows (0-indexed)
    assert max_col == 1  # 2 columns

    # Enabling/disabling dark availability does not emit on_change and preserves checked state
    disp.set_dark_available(True)
    assert str(disp._subtract_dark_cbox.cget('state')) == 'normal'
    assert disp._subtract_dark.get() is True
    assert not events

    disp._subtract_dark.set(False)
    disp._change_cb()
    assert events[-1]['subtract_dark'] is False
    disp.set_dark_available(False)
    assert str(disp._subtract_dark_cbox.cget('state')) == 'disabled'
    assert disp._subtract_dark.get() is False
    disp.destroy()


def test_ces_control_init_state_and_user_change(tk_root):
    events = []
    ctrl = CESControl(tk_root, on_change=events.append)
    assert not events
    assert ctrl.controls_state == {'mode': 'swatches'}

    ctrl._mode.set('bars')
    assert events == [{'mode': 'bars'}]
    assert ctrl.controls_state == {'mode': 'bars'}
    ctrl.destroy()

    fallback_events = []
    fallback_ctrl = CESControl(
        tk_root,
        data={'mode': 'invalid_mode'},
        on_change=fallback_events.append,
    )
    assert not fallback_events
    assert fallback_ctrl.controls_state == {'mode': 'swatches'}
    fallback_ctrl.destroy()


def test_ces_reference_control_init_state_and_user_change(tk_root):
    events = []
    ctrl = CESReferenceControl(tk_root, on_change=events.append)
    assert not events
    assert ctrl.controls_state == {
        'ref_mode': 'auto',
        'illuminant': 'D65',
        'blackbody_temp': 2700,
        'adapt': True,
    }
    assert str(ctrl._illuminant_combo.cget('state')) == 'disabled'
    assert str(ctrl._blackbody_spinbox.spinbox().cget('state')) == 'disabled'
    assert str(ctrl._adapt_cbox.cget('state')) == 'disabled'

    ctrl._ref_mode.set('history')
    assert str(ctrl._illuminant_combo.cget('state')) == 'disabled'
    assert str(ctrl._blackbody_spinbox.spinbox().cget('state')) == 'disabled'
    assert str(ctrl._adapt_cbox.cget('state')) == 'normal'
    assert events[-1] == {
        'ref_mode': 'history',
        'illuminant': 'D65',
        'blackbody_temp': 2700,
        'adapt': True,
    }

    ctrl._ref_mode.set('illuminant')
    assert str(ctrl._illuminant_combo.cget('state')) == 'readonly'
    assert str(ctrl._blackbody_spinbox.spinbox().cget('state')) == 'disabled'
    assert str(ctrl._adapt_cbox.cget('state')) == 'normal'
    ctrl._illuminant.set('A')
    ctrl._change_cb()
    assert events[-1] == {
        'ref_mode': 'illuminant',
        'illuminant': 'A',
        'blackbody_temp': 2700,
        'adapt': True,
    }

    ctrl._ref_mode.set('blackbody')
    assert str(ctrl._illuminant_combo.cget('state')) == 'disabled'
    assert str(ctrl._blackbody_spinbox.spinbox().cget('state')) == 'normal'
    ctrl._blackbody_spinbox.set(2000)
    assert events[-1] == {
        'ref_mode': 'blackbody',
        'illuminant': 'A',
        'blackbody_temp': 2000,
        'adapt': True,
    }
    ctrl._blackbody_spinbox.set(200)
    assert ctrl.controls_state['blackbody_temp'] == 1000

    ctrl._adapt.set(False)
    ctrl._change_cb()
    assert events[-1] == {
        'ref_mode': 'blackbody',
        'illuminant': 'A',
        'blackbody_temp': 1000,
        'adapt': False,
    }
    ctrl.destroy()

    no_adapt = CESReferenceControl(tk_root, show_adapt_toggle=False)
    assert 'adapt' not in no_adapt.controls_state
    assert no_adapt._adapt_cbox is None
    assert no_adapt.controls_state == {
        'ref_mode': 'auto',
        'illuminant': 'D65',
        'blackbody_temp': 2700,
    }
    no_adapt.destroy()

    fallback_events = []
    fallback_ctrl = CESReferenceControl(
        tk_root,
        data={'ref_mode': 'invalid', 'illuminant': 'NOPE', 'blackbody_temp': 'bad', 'adapt': False},
        on_change=fallback_events.append,
    )
    assert not fallback_events
    assert fallback_ctrl.controls_state == {
        'ref_mode': 'auto',
        'illuminant': 'D65',
        'blackbody_temp': 2700,
        'adapt': False,
    }
    fallback_ctrl.destroy()


def test_axis_control_include_ref_and_log_clamping(tk_root):
    events = []
    ctrl = AxisControl(
        tk_root,
        show_log=True,
        show_include_ref=True,
        absolute_limits=(-1e6, 1e9),
        spinbox_width=8,
        data={'mode': 'auto', 'min': 0.0, 'max': 100.0, 'include_ref': False, 'scale': 'linear'},
        on_change=events.append,
    )
    assert ctrl._ref_cb is not None
    auto_radio = next(
        w for w in ctrl.winfo_children()
        if isinstance(w, ttk.Radiobutton) and w.cget('text') == 'Auto'
    )
    assert int(auto_radio.grid_info()['column']) == 0
    assert int(ctrl._ref_cb.grid_info()['column']) == 1
    assert str(ctrl._ref_cb.cget('state')) == 'normal'
    assert ctrl.controls_state['include_ref'] is False

    # Switching away from Auto disables +Ref checkbox
    ctrl._mode.set('fixed')
    tk_root.update_idletasks()
    assert str(ctrl._ref_cb.cget('state')) == 'disabled'

    # Toggling Log preserves 0.0 visibly in the spinbox (symlog accepts non-positive bounds)
    ctrl._log_scale.set(True)
    ctrl._on_log_toggle()
    assert ctrl._fixed_min_spinbox.get() == pytest.approx(0.0)
    assert ctrl._fixed_min_spinbox.log_mode is True
    assert events[-1]['min'] == pytest.approx(0.0)
    assert events[-1]['scale'] == 'log'

    # Negative/zero bounds are preserved verbatim in symlog mode
    ctrl._log_scale.set(False)
    ctrl._on_log_toggle()
    ctrl._set_fixed_bounds(-10.0, 0.0)
    ctrl._log_scale.set(True)
    ctrl._on_log_toggle()
    assert ctrl._fixed_min_spinbox.get() == pytest.approx(-10.0)
    assert ctrl._fixed_max_spinbox.get() == pytest.approx(0.0)

    ctrl._set_fixed_bounds(-50.0, -5.0)
    assert ctrl._fixed_min_spinbox.get() == pytest.approx(-50.0)
    assert ctrl._fixed_max_spinbox.get() == pytest.approx(-5.0)

    # Small sub-1e-6 positive and negative ranges do NOT collide in symlog mode
    ctrl._set_fixed_bounds(1e-10, 1e-8)
    assert ctrl._fixed_min_spinbox.get() == pytest.approx(1e-10)
    assert ctrl._fixed_max_spinbox.get() == pytest.approx(1e-8)
    ctrl._set_fixed_bounds(-1e-8, -1e-10)
    assert ctrl._fixed_min_spinbox.get() == pytest.approx(-1e-8)
    assert ctrl._fixed_max_spinbox.get() == pytest.approx(-1e-10)

    # Back to Auto re-enables +Ref and emits include_ref=True when checked
    ctrl._mode.set('auto')
    tk_root.update_idletasks()
    assert str(ctrl._ref_cb.cget('state')) == 'normal'
    ctrl._include_ref.set(True)
    ctrl._change_cb()
    assert events[-1]['include_ref'] is True
    ctrl.destroy()


def test_axis_control_lim_fetcher_copies_negative_symlog_bounds(tk_root):
    # With lim_fetcher, Auto stays alone in col 0 while +Ref and (→ Fixed) share col 1
    ctrl_both = AxisControl(
        tk_root,
        show_log=True,
        show_include_ref=True,
        absolute_limits=(-1e6, 1e9),
        lim_fetcher=lambda: (-25.0, 100.0),
    )
    ctrl_both._log_scale.set(True)
    ctrl_both._on_log_toggle()
    ctrl_both._on_to_fixed_click(None)
    assert ctrl_both._fixed_min_spinbox.get() == pytest.approx(-25.0)
    assert ctrl_both._fixed_max_spinbox.get() == pytest.approx(100.0)
    auto_both = next(
        w for w in ctrl_both.winfo_children()
        if isinstance(w, ttk.Radiobutton) and w.cget('text') == 'Auto'
    )
    assert int(auto_both.grid_info()['column']) == 0
    row0_right = ctrl_both._ref_cb.master
    assert row0_right is not ctrl_both
    assert int(row0_right.grid_info()['column']) == 1
    labels = [
        str(w.cget('text'))
        for w in row0_right.winfo_children()
        if isinstance(w, (ttk.Checkbutton, ttk.Label))
    ]
    assert labels == ['+Ref', '(→ Fixed)']
    ctrl_both.destroy()


def test_axis_control_to_fixed_rounds_outward_to_compact_bounds(tk_root):
    y_ctrl = AxisControl(
        tk_root,
        show_log=True,
        absolute_limits=(-1e6, 1e9),
        spinbox_width=8,
        lim_fetcher=lambda: (-0.18473928, 2.3418273),
    )
    y_ctrl._on_to_fixed_click(None)
    lo_val = y_ctrl._fixed_min_spinbox.get()
    hi_val = y_ctrl._fixed_max_spinbox.get()
    assert lo_val == pytest.approx(-0.1848)
    assert hi_val == pytest.approx(2.342)
    assert lo_val <= -0.18473928
    assert hi_val >= 2.3418273
    assert len(y_ctrl._fixed_min_spinbox._value_var.get()) <= 8
    assert len(y_ctrl._fixed_max_spinbox._value_var.get()) <= 8
    y_ctrl.destroy()

    x_ctrl = AxisControl(
        tk_root,
        show_vis=True,
        allow_float=False,
        absolute_limits=(0, 10000),
        lim_fetcher=lambda: (340.2, 1019.7),
    )
    x_ctrl._on_to_fixed_click(None)
    assert x_ctrl._fixed_min_spinbox.get() == 340
    assert x_ctrl._fixed_max_spinbox.get() == 1020
    x_ctrl.destroy()


def test_clamped_spinbox_strip_modifiers_ctrl_keys_and_log_mode(tk_root):
    from tobes_ui.controls.common import ClampedSpinbox  # pylint: disable=import-outside-toplevel

    # Isolate top-level geometry for X11 synthetic key focus (tiling-WM safe)
    top = tk.Toplevel(tk_root)
    top.overrideredirect(True)
    sb = ClampedSpinbox(
        top,
        min_val=-1e6,
        max_val=1e9,
        initial=10.0,
        allow_float=True,
        increment=1.0,
        width=8,
    )
    sb.pack()
    try:
        assert sb._strip is not None
        assert sb._step_descriptor() == '±1'

        top.update()
        sb._spinbox.focus_force()
        top.update()
        sb._spinbox.event_generate('<Control-comma>')
        top.update_idletasks()
        assert sb.effective_step() == pytest.approx(10.0)
        assert sb._step_descriptor() == '±10'

        sb._spinbox.event_generate('<Control-period>')
        top.update_idletasks()
        assert sb.effective_step() == pytest.approx(1.0)

        # Single-step via <<Increment>> / <<Decrement>> (no double-step)
        sb._spinbox.event_generate('<<Increment>>')
        top.update_idletasks()
        assert sb.get() == pytest.approx(11.0)
        sb._spinbox.event_generate('<<Decrement>>')
        top.update_idletasks()
        assert sb.get() == pytest.approx(10.0)

        # Reset user step clears override back to dynamic increment
        sb._shift_step(2)
        assert sb.effective_step() == pytest.approx(10.0)
        sb.reset_user_step()
        assert sb.effective_step() == pytest.approx(1.0)

        # Log mode clamps non-positive values and toggles 1-2-5 <-> ×10
        sb.set(0.0)
        assert sb.set_log_mode(True, clamp_default=1e-6, hard_min=1e-12) is True
        assert sb.log_mode is True
        assert sb.get() == pytest.approx(1e-6)
        assert sb._step_descriptor() == 'log 1-2-5'
        sb._shift_step(1)
        assert sb._step_descriptor() == 'log ×10'
        sb._perform_step(-1)
        assert sb.get() == pytest.approx(1e-7)
    finally:
        top.destroy()


def test_clamped_spinbox_symlog_mode_preserves_and_crosses_zero(tk_root):
    from tobes_ui.controls.common import ClampedSpinbox  # pylint: disable=import-outside-toplevel

    sb = ClampedSpinbox(
        tk_root,
        min_val=-1e6,
        max_val=1e9,
        initial=0.0,
        allow_float=True,
        increment=1.0,
        width=8,
    )
    try:
        assert sb.set_log_mode(
            True, clamp_default=1e-6, hard_min=1e-12, allow_nonpositive=True
        ) is False
        assert sb.get() == pytest.approx(0.0)
        sb._perform_step(-1)
        assert sb.get() == pytest.approx(-1e-6)
        sb._perform_step(1)
        assert sb.get() == pytest.approx(0.0)
        sb._perform_step(1)
        assert sb.get() == pytest.approx(1e-6)
        sb.set(-10.0)
        assert sb.set_log_mode(
            True, clamp_default=1e-6, hard_min=1e-12, allow_nonpositive=True
        ) is False
        assert sb.get() == pytest.approx(-10.0)
    finally:
        sb.destroy()


def test_live_plot_gui_subtract_dark_checkbox_tracks_dark_role(tk_root):
    from tobes_ui.new_plot import PlotGUI  # pylint: disable=import-outside-toplevel
    from tobes_ui.types import GraphType  # pylint: disable=import-outside-toplevel
    from tests.test_graph_options import make_spectrum  # pylint: disable=import-outside-toplevel

    top = tk.Toplevel(tk_root)
    top.overrideredirect(True)
    dark_spec = make_spectrum({wl: 10.0 for wl in range(380, 781, 20)}, name='Dark')
    sig_spec = make_spectrum({wl: 100.0 for wl in range(380, 781, 20)}, name='Sig')
    gui = PlotGUI(
        top,
        spectrometer=None,
        initial_data={'dark.json': dark_spec, 'sig.json': sig_spec},
        graph_type=GraphType.LINE,
        refresh_type=RefreshType.DISABLED,
    )
    try:
        disp = gui._graph_options._controls['display']
        assert str(disp._subtract_dark_cbox.cget('state')) == 'disabled'
        assert disp._subtract_dark.get() is True

        dark_item = gui._state.history[0]
        gui.action_dark_change([dark_item.uid], mode='set')
        assert str(disp._subtract_dark_cbox.cget('state')) == 'normal'

        gui.action_set_graph_type(GraphType.CRI)
        cri_disp = gui._graph_options._controls['display']
        assert str(cri_disp._subtract_dark_cbox.cget('state')) == 'normal'

        gui.action_dark_change([], mode='unset')
        assert str(cri_disp._subtract_dark_cbox.cget('state')) == 'disabled'
    finally:
        gui.close()


def test_clamped_spinbox_get_clamps_falls_back_and_commits_on_disable(tk_root):
    from tobes_ui.controls.common import ClampedSpinbox  # pylint: disable=import-outside-toplevel

    events = []
    sb = ClampedSpinbox(
        tk_root,
        min_val=100.0,
        max_val=10000.0,
        initial=550.0,
        allow_float=True,
        width=6,
        on_change=events.append,
    )
    try:
        for raw_text, expected in (
            ('50', 100.0),
            ('99999', 10000.0),
            ('', 550.0),
            ('-', 550.0),
            ('nan', 550.0),
            ('inf', 550.0),
            ('-inf', 550.0),
        ):
            sb._value_var.set(raw_text)
            assert sb.get() == pytest.approx(expected)
            assert sb._last_valid == '550'

        sb._value_var.set('99999')
        sb.disabled = True
        assert sb.get() == pytest.approx(10000.0)
        assert sb._value_var.get() == '10000'
        assert sb._last_valid == '10000'
        assert not events

        sb.disabled = False
        sb._value_var.set('')
        sb.disabled = True
        assert sb.get() == pytest.approx(10000.0)
        assert sb._value_var.get() == '10000'
        assert not events
    finally:
        sb.destroy()


def test_axis_control_mutual_bounds_no_recursion_on_uncommitted_input(tk_root):
    ctrl = AxisControl(
        tk_root,
        data={'mode': 'fixed', 'min': 10.0, 'max': 100.0},
        absolute_limits=(-1000.0, 1000.0),
        allow_float=True,
    )
    try:
        min_sb = ctrl._fixed_min_spinbox
        max_sb = ctrl._fixed_max_spinbox

        min_sb._value_var.set('500')
        got_min = min_sb.get()
        assert got_min < 100.0
        assert max_sb.get() == pytest.approx(100.0)

        min_sb._value_var.set('')
        assert min_sb.get() == pytest.approx(10.0)

        max_sb._value_var.set('-500')
        got_max = max_sb.get()
        assert got_max > 10.0

        max_sb._value_var.set('-')
        assert max_sb.get() == pytest.approx(100.0)
    finally:
        ctrl.destroy()


def test_step_strip_uses_tk_default_font_family(tk_root):
    from tkinter import font as tkfont  # pylint: disable=import-outside-toplevel

    from tobes_ui.controls.common import ClampedSpinbox  # pylint: disable=import-outside-toplevel

    default_font = tkfont.nametofont('TkDefaultFont', root=tk_root)
    orig_family = default_font.cget('family')
    fallback_family = tkfont.Font(root=tk_root, font=('TkDefaultFont', 7, 'normal')).actual(
        'family'
    )
    installed = list(dict.fromkeys(tkfont.families(tk_root)))
    if 'DejaVu Serif' in installed:
        target_family = 'DejaVu Serif'
    else:
        target_family = next(
            (fam for fam in installed if fam not in (orig_family, fallback_family)),
            orig_family,
        )

    spin = None
    try:
        default_font.configure(family=target_family)
        spin = ClampedSpinbox(tk_root, min_val=0, max_val=100, initial=10)
        assert spin._strip is not None
        spin._strip.redraw()
        text_items = [
            item_id
            for item_id in spin._strip.find_all()
            if spin._strip.type(item_id) == 'text'
        ]
        assert text_items
        font_spec = spin._strip.itemcget(text_items[0], 'font')
        resolved = tkfont.Font(root=tk_root, font=font_spec)
        assert resolved.actual('family') == default_font.actual('family')
        assert 'TkDefaultFont' not in font_spec
    finally:
        if spin is not None:
            spin.destroy()
        default_font.configure(family=orig_family)


def test_transform_grouping_alignment_and_spinbox_label_omission(tk_root):
    from tobes_ui.controls.common import ClampedSpinbox  # pylint: disable=import-outside-toplevel

    ref_ctrl = ReferenceScaleControl(tk_root)
    ov_ctrl = OverlaysControl(tk_root)
    bare_sb = ClampedSpinbox(tk_root, min_val=0, max_val=100, initial=10)
    labeled_sb = ClampedSpinbox(tk_root, min_val=0, max_val=100, initial=10, label_text='Val:')
    try:
        # Reference-free modes in column 0, reference-based modes in column 1
        by_val = {}
        for child in ref_ctrl.winfo_children():
            if isinstance(child, ttk.Radiobutton):
                info = child.grid_info()
                by_val[child.cget('value')] = (int(info['row']), int(info['column']))
        assert by_val['none'] == (0, 0)
        assert by_val['peak'] == (1, 0)
        assert by_val['area'] == (2, 0)
        assert by_val['ratio'] == (0, 1)
        assert by_val['absorbance'] == (1, 1)
        assert by_val['difference'] == (2, 1)

        # Match row siblings bottom-aligned with spinbox entry row
        match_frame = next(c for c in ref_ctrl.winfo_children() if isinstance(c, ttk.Frame))
        for child in match_frame.winfo_children():
            if isinstance(child, (ttk.Radiobutton, ttk.Label)):
                assert 's' in child.grid_info()['sticky']

        # Overlays Blackbody row siblings bottom-aligned with spinbox entry row
        bb_frame = next(c for c in ov_ctrl.winfo_children() if isinstance(c, ttk.Frame))
        for child in bb_frame.winfo_children():
            if isinstance(child, (ttk.Checkbutton, ttk.Label)):
                assert 's' in child.grid_info()['sticky']

        # Empty label_text omits ttk.Label and places spinbox in column 0
        assert not [c for c in bare_sb.winfo_children() if isinstance(c, ttk.Label)]
        assert int(bare_sb.spinbox().grid_info()['column']) == 0
        assert int(bare_sb.spinbox().grid_info()['padx']) == 0
        assert [c for c in labeled_sb.winfo_children() if isinstance(c, ttk.Label)]
        assert int(labeled_sb.spinbox().grid_info()['column']) == 1
    finally:
        for w in (ref_ctrl, ov_ctrl, bare_sb, labeled_sb):
            w.destroy()


def test_overlays_control_blackbody_availability_preserves_state(tk_root):
    events = []
    ov = OverlaysControl(
        tk_root,
        data={'blackbody': True, 'blackbody_temp': 5000},
        on_change=events.append,
        blackbody_available=False,
    )
    try:
        assert str(ov._bb_cbox.cget('state')) == 'disabled'
        assert str(ov._blackbody_temp_spinbox.spinbox().cget('state')) == 'disabled'
        assert ov._vars['blackbody'].get() is True

        ov.set_blackbody_available(True)
        assert str(ov._bb_cbox.cget('state')) == 'normal'
        assert str(ov._blackbody_temp_spinbox.spinbox().cget('state')) == 'normal'
        assert not events

        ov.set_blackbody_available(False)
        assert str(ov._bb_cbox.cget('state')) == 'disabled'
        assert str(ov._blackbody_temp_spinbox.spinbox().cget('state')) == 'disabled'
        assert ov._vars['blackbody'].get() is True
        assert not events
    finally:
        ov.destroy()


def test_live_plot_gui_blackbody_checkbox_tracks_overlay_mode(tk_root):
    from tobes_ui.new_plot import PlotGUI  # pylint: disable=import-outside-toplevel
    from tobes_ui.types import GraphType  # pylint: disable=import-outside-toplevel
    from tests.test_graph_options import make_spectrum  # pylint: disable=import-outside-toplevel

    top = tk.Toplevel(tk_root)
    top.overrideredirect(True)
    ref_spec = make_spectrum({wl: 200.0 for wl in range(380, 781, 20)}, name='Ref')
    sig_spec = make_spectrum({wl: 100.0 for wl in range(380, 781, 20)}, name='Sig')
    gui = PlotGUI(
        top,
        spectrometer=None,
        initial_data={'ref.json': ref_spec, 'sig.json': sig_spec},
        graph_type=GraphType.OVERLAY,
        refresh_type=RefreshType.DISABLED,
    )
    try:
        ref_ctrl = gui._graph_options._controls['reference_scale']
        ov_ctrl = gui._graph_options._controls['overlays']
        assert str(ov_ctrl._bb_cbox.cget('state')) == 'normal'

        ref_ctrl._mode.set('absorbance')
        top.update_idletasks()
        assert str(ov_ctrl._bb_cbox.cget('state')) == 'disabled'

        ref_ctrl._mode.set('match')
        top.update_idletasks()
        assert str(ov_ctrl._bb_cbox.cget('state')) == 'normal'

        ref_ctrl._mode.set('ratio')
        top.update_idletasks()
        assert str(ov_ctrl._bb_cbox.cget('state')) == 'disabled'

        gui.action_set_graph_type(GraphType.LINE)
        line_ov = gui._graph_options._controls['overlays']
        assert str(line_ov._bb_cbox.cget('state')) == 'normal'
    finally:
        gui.close()
