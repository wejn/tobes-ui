"""Headless unit tests for PlotGUI behavior."""

from tobes_ui.common import AttrDict
from tobes_ui.graph_options import GraphOptionsStore, OptionSpec
from tobes_ui.graphs import Graph, OptionApplyResult
from tobes_ui.new_plot import PlotGUI
from tobes_ui.types import GraphType

from tests.test_graph_options import make_canvas

# pylint: disable=missing-function-docstring,missing-class-docstring,too-few-public-methods


class _ZoomRecorder:
    def __init__(self, showing_all=False):
        self.showing_all = showing_all
        self.calls = []

    def update_limits(self, xlim=None, reset_zoom=False):
        self.calls.append((xlim, reset_zoom))


def _make_option_gui(graph, *, graph_type=GraphType.LINE, showing_all=False):
    gui = PlotGUI.__new__(PlotGUI)
    gui._graph = graph  # pylint: disable=protected-access
    gui._graph_type = graph_type  # pylint: disable=protected-access
    gui._graph_options_store = GraphOptionsStore()  # pylint: disable=protected-access
    xaz = _ZoomRecorder(showing_all=showing_all)
    gui._ui_elements = AttrDict(xaxis_zoom=xaz)  # pylint: disable=protected-access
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
    gui._on_graph_option_change(  # pylint: disable=protected-access
        'custom_domain', {'span': 'wide'}
    )
    assert xaz.calls == [((300.0, 900.0), True)]
    assert canvas.draw_idle_calls == 1

    # Custom key requesting xlim_changed without reset_zoom respects showing_all
    graph.next_result = OptionApplyResult(redraw=True, xlim_changed=True, reset_zoom=False)
    gui._on_graph_option_change(  # pylint: disable=protected-access
        'custom_domain', {'span': 'medium'}
    )
    assert xaz.calls[-1] == ((300.0, 900.0), False)
    assert canvas.draw_idle_calls == 2

    # Custom key requesting redraw only does not touch zoom
    graph.next_result = OptionApplyResult(redraw=True)
    gui._on_graph_option_change(  # pylint: disable=protected-access
        'custom_domain', {'span': 'narrow'}
    )
    assert len(xaz.calls) == 2
    assert canvas.draw_idle_calls == 3
