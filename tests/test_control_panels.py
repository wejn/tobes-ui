"""Tests for ControlPanel subclasses' initialization and change-callback semantics."""

import abc
import tkinter as tk
from tkinter import ttk

import pytest

from tobes_ui.calibration.x_axis_control import XAxisControl
from tobes_ui.controls.axis_control import AxisControl
from tobes_ui.controls.capture import CaptureControl
from tobes_ui.controls.common import ControlPanel
from tobes_ui.controls.display import DisplayControl
from tobes_ui.controls.integration import IntegrationControl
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

# pylint: disable=missing-function-docstring,missing-class-docstring,protected-access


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
    (CaptureControl, {}),
    (DisplayControl, {}),
    (DisplayControl, {'show_legend_toggle': True}),
    (DisplayControl, {'show_shadows_toggle': True}),
    (DisplayControl, {'show_raw_data_toggle': False, 'show_shadows_toggle': True}),
    (IntegrationControl, {}),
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
    assert disp.controls_state == {'raw_data': True}
    disp._raw_data.set(False)
    disp._change_cb()
    assert events == [{'raw_data': False}]
    disp.on_change = None
    disp._raw_data.set(True)
    disp._change_cb()
    assert disp.controls_state == {'raw_data': True}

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
    assert disp_leg.controls_state == {'raw_data': False, 'show_legend': False}
    disp_leg._show_legend.set(True)
    disp_leg._change_cb()
    assert events == [{'raw_data': False, 'show_legend': True}]
    assert dict(DisplayControl.DEFAULT_DATA) == {'raw_data': False}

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
    assert disp_shad.controls_state == {'show_shadows': False}
    assert disp_shad._raw_data is None
    assert len(disp_shad.winfo_children()) == 1
    disp_shad._show_shadows.set(True)
    disp_shad._change_cb()
    assert events == [{'show_shadows': True}]
    assert disp_shad.controls_state == {'show_shadows': True}
    assert dict(DisplayControl.DEFAULT_DATA) == {'raw_data': False}

    # DisplayControl with both raw_data and show_shadows toggles (GraphLine)
    events.clear()
    disp_both = DisplayControl(
        tk_root,
        data={'raw_data': False, 'show_shadows': False},
        show_shadows_toggle=True,
        on_change=events.append,
    )
    assert not events
    assert disp_both.controls_state == {'raw_data': False, 'show_shadows': False}
    assert len(disp_both.winfo_children()) == 2
    disp_both._show_shadows.set(True)
    disp_both._change_cb()
    assert events == [{'raw_data': False, 'show_shadows': True}]
    assert disp_both.controls_state == {'raw_data': False, 'show_shadows': True}

    # ReferenceScaleControl
    events.clear()
    ref_ctrl = ReferenceScaleControl(
        tk_root,
        data={'mode': 'none', 'wavelength': 550},
        on_change=events.append,
    )
    assert not events
    assert ref_ctrl.controls_state == {'mode': 'none', 'wavelength': 550}
    assert str(ref_ctrl._wavelength_spinbox.spinbox().cget('state')) == 'disabled'

    ref_ctrl._mode.set('ratio')
    assert str(ref_ctrl._wavelength_spinbox.spinbox().cget('state')) == 'disabled'
    assert events[-1] == {'mode': 'ratio', 'wavelength': 550}

    ref_ctrl._mode.set('match')
    assert str(ref_ctrl._wavelength_spinbox.spinbox().cget('state')) == 'normal'
    assert events[-1] == {'mode': 'match', 'wavelength': 550}

    ref_ctrl._wavelength_spinbox.set(620)
    assert events[-1] == {'mode': 'match', 'wavelength': 620}
    ref_ctrl.on_change = None
    ref_ctrl._wavelength_spinbox.set(480)
    assert ref_ctrl.controls_state == {'mode': 'match', 'wavelength': 480}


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
    assert events == [('display', {'raw_data': True})]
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
    cfg, disabled = gui._initial_integration_config()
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
    cfg, disabled = gui._initial_integration_config()
    assert cfg == {'mode': 'auto', 'min': 5, 'max': 250}
    assert disabled is False

    # 3. Manual mode without auto min/max support -> disabled_minmax=True
    gui = make_headless_plot_gui(
        spectrometer=_FakeSM({
            'exposure_mode': ExposureMode.MANUAL,
            'exposure_time': 75000,
        })
    )
    cfg, disabled = gui._initial_integration_config()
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

    frame = gui._setup_capture_options_frame(tk_root)
    assert not gui._spectrometer.set_many_calls
    assert gui._spectrometer.property_get('auto_min_exposure_time') is None
    assert gui._spectrometer.property_get('auto_max_exposure_time') is None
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
