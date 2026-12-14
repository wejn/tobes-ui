"""Headless unit tests for PlotGUI behavior."""

import pytest

from tobes_ui.captured_spectrum import CapturedSpectrum, LiveCapturedSpectrum
from tobes_ui.common import AttrDict
from tobes_ui.graph_options import GraphOptionsStore, OptionSpec
from tobes_ui.graphs import Graph, GraphLine, OptionApplyResult, XYGraph
from tobes_ui.new_plot import PlotGUI
from tobes_ui.spectrum_history import SpectrumHistory
from tobes_ui.types import GraphType

from tests.test_graph_options import make_canvas, make_spectrum

# pylint: disable=missing-function-docstring,missing-class-docstring,too-few-public-methods,protected-access


class _ZoomRecorder:
    def __init__(self, showing_all=False):
        self.showing_all = showing_all
        self.calls = []

    def update_limits(self, xlim=None, reset_zoom=False):
        self.calls.append((xlim, reset_zoom))


def _make_option_gui(graph, *, graph_type=GraphType.LINE, showing_all=False):
    gui = PlotGUI.__new__(PlotGUI)
    gui._graph = graph
    gui._graph_type = graph_type
    gui._graph_options_store = GraphOptionsStore()
    xaz = _ZoomRecorder(showing_all=showing_all)
    gui._ui_elements = AttrDict(xaxis_zoom=xaz)
    return gui, xaz


def test_plot_gui_option_change_is_decoupled_from_option_key_names():
    class _CustomGraph(Graph):
        ZOOMABLE = True
        OPTION_PANELS = (
            OptionSpec(
                key='custom_domain',
                control_cls=object,
                title='Custom',
                default={'span': 'narrow'},
            ),
        )

        def __init__(self, canvas, **_kwargs):
            super().__init__(canvas)
            self._xlim = (400.0, 600.0)
            self._ylim = (0.0, 1.0)
            self.next_result = OptionApplyResult()

        def _clear(self):
            pass

        def _update(self, spectrum, additional_items):
            pass

        def apply_options(self, key: str, options: dict) -> OptionApplyResult:
            super().apply_options(key, options)
            if options.get('span') == 'wide':
                self._xlim = (300.0, 900.0)
            return self.next_result

    canvas = make_canvas()
    graph = _CustomGraph(canvas)
    gui, xaz = _make_option_gui(graph, showing_all=False)

    # Custom key requesting xlim_changed + reset_zoom drives zoom sync without key hardcoding
    graph.next_result = OptionApplyResult(redraw=True, xlim_changed=True, reset_zoom=True)
    gui._on_graph_option_change('custom_domain', {'span': 'wide'})
    assert xaz.calls == [((300.0, 900.0), True)]
    assert canvas.draw_idle_calls == 1

    # Custom key requesting xlim_changed without reset_zoom respects showing_all
    graph.next_result = OptionApplyResult(redraw=True, xlim_changed=True, reset_zoom=False)
    gui._on_graph_option_change('custom_domain', {'span': 'medium'})
    assert xaz.calls[-1] == ((300.0, 900.0), False)
    assert canvas.draw_idle_calls == 2

    # Custom key requesting redraw only does not touch zoom
    graph.next_result = OptionApplyResult(redraw=True)
    gui._on_graph_option_change('custom_domain', {'span': 'narrow'})
    assert len(xaz.calls) == 2
    assert canvas.draw_idle_calls == 3


def test_redraw_graph_includes_visible_live_spectrum_when_viewing_history():
    canvas = make_canvas()
    hist_spec_1 = make_spectrum({450: 100.0, 650: 200.0}, name='hist1')
    hist_spec_2 = make_spectrum({460: 50.0, 640: 150.0}, name='hist2')
    live_spec = make_spectrum({350: 20.0, 820: 900.0}, name='live')

    graph = GraphLine(
        canvas,
        options={'x_axis': {'mode': 'global'}, 'y_axis': {'mode': 'global'}},
    )
    gui = PlotGUI.__new__(PlotGUI)
    gui._graph = graph
    gui._graph_type = GraphType.LINE
    gui._ui_elements = AttrDict()
    gui._history = SpectrumHistory(10)
    h1 = CapturedSpectrum(spectrum=hist_spec_1, visible=True)
    h2 = CapturedSpectrum(spectrum=hist_spec_2, visible=True)
    gui._history.add(h1, select=True)
    gui._history.add(h2, select=False)
    gui._spectrum = live_spec
    gui._live_spectrum = LiveCapturedSpectrum(
        locked=True, visible=False, spectrum_callable=lambda: gui._spectrum
    )
    gui._current_item = h1

    # 1. With _live_spectrum hidden (visible=False), global bounds only span history items
    gui._redraw_graph('hist with hidden live')
    assert graph._last_data[0] is hist_spec_1
    assert graph._last_data[1] == [h2]
    assert graph.xlim == (450, 650)
    assert graph.ylim == pytest.approx((0.0, 200.0 * XYGraph.Y_MARGIN))

    # 2. When _live_spectrum is visible, it is included in additional_items and global bounds
    gui._live_spectrum.visible = True
    gui._redraw_graph('hist with visible live')
    assert graph._last_data[0] is hist_spec_1
    assert graph._last_data[1] == [gui._live_spectrum, h2]
    assert graph.xlim == (350, 820)
    assert graph.ylim == pytest.approx((0.0, 900.0 * XYGraph.Y_MARGIN))

    # 3. When _live_spectrum has spectrum=None, it is excluded even if visible=True
    gui._spectrum = None
    gui._redraw_graph('hist with empty live')
    assert graph._last_data[1] == [h2]
    assert graph.xlim == (450, 650)

    # 4. When viewing _live_spectrum as current_item, it is NOT duplicated in additional_items
    gui._spectrum = live_spec
    gui._live_spectrum.visible = False
    gui._current_item = gui._live_spectrum
    gui._redraw_graph('viewing live')
    assert gui._live_spectrum.visible is True
    assert graph._last_data[0] is live_spec
    assert graph._last_data[1] == [h1, h2]
