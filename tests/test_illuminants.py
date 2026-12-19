"""Tests for reference illuminant specs, IlluminantsControl, and CIE locus overlays."""

import tkinter as tk

from colour.models import xy_to_Luv_uv, xy_to_UCS_uv
import pytest

from tobes_ui.controls.illuminants import IlluminantsControl
from tobes_ui.graph_options import GraphOptionsStore, build_illuminants_option_spec
from tobes_ui.illuminants import (
    DEFAULT_ILLUMINANT_OPTIONS,
    REFERENCE_ILLUMINANTS,
    reference_illuminant_point,
)
from tobes_ui.types import GraphType

# pylint: disable=missing-function-docstring,protected-access,too-many-locals


def test_reference_illuminant_specs_and_coordinates():
    assert len(REFERENCE_ILLUMINANTS) == 8
    markers = [spec.marker for spec in REFERENCE_ILLUMINANTS]
    colors = [spec.color.lower() for spec in REFERENCE_ILLUMINANTS]
    assert len(set(markers)) == len(REFERENCE_ILLUMINANTS)
    assert len(set(colors)) == len(REFERENCE_ILLUMINANTS)
    for spec in REFERENCE_ILLUMINANTS:
        assert spec.marker != 'o'
        assert spec.color.lower() not in ('#fff', '#ffffff', '#f5f5f5', 'white')

    d65_xy = reference_illuminant_point('d65', lambda xy: xy)
    assert d65_xy == pytest.approx((0.3127, 0.3290), abs=1e-4)
    e_xy = reference_illuminant_point('e', lambda xy: xy)
    assert e_xy == pytest.approx((1.0 / 3.0, 1.0 / 3.0), abs=1e-4)

    d65_uv = reference_illuminant_point('d65', xy_to_UCS_uv)
    d65_upvp = reference_illuminant_point('d65', xy_to_Luv_uv)
    assert d65_uv == pytest.approx((0.1978, 0.3122), abs=1e-3)
    assert d65_upvp == pytest.approx((0.1978, 0.4683), abs=1e-3)


def test_illuminants_control_and_option_spec_store_sharing():
    spec = build_illuminants_option_spec()
    assert spec.key == 'illuminants'
    assert spec.shared is True
    assert spec.control_cls is IlluminantsControl
    assert spec.default_data == DEFAULT_ILLUMINANT_OPTIONS
    assert all(val is False for val in spec.default_data.values())

    store = GraphOptionsStore()
    changed, eff = store.set(
        GraphType.CIE1931, spec, spec.default_data | {'d65': True, 'a': True}
    )
    assert changed is True
    assert eff['d65'] is True and eff['a'] is True
    assert store.get(GraphType.CIE1976UCS, spec) == eff

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.withdraw()
    events: list[dict] = []
    try:
        ctrl = IlluminantsControl(root, data=spec.default_data, on_change=events.append)
        assert ctrl._build_data() == spec.default_data
        assert not events
        ctrl._vars['d65'].set(True)
        ctrl._change_cb()
        ctrl._vars['fl11'].set(True)
        ctrl._change_cb()
        assert len(events) == 2
        assert events[-1]['d65'] is True
        assert events[-1]['fl11'] is True
        assert events[-1]['a'] is False
    finally:
        root.destroy()


@pytest.mark.parametrize(
    'locus_cls_name',
    [
        pytest.param('GraphCIE1931', id='cie1931'),
        pytest.param('GraphCIE1960UCS', id='cie1960'),
        pytest.param('GraphCIE1976UCS', id='cie1976'),
    ],
)
def test_locus_graph_reference_illuminants_render_legend_clear_and_destroy(locus_cls_name):
    import warnings  # pylint: disable=import-outside-toplevel
    from matplotlib.backends.backend_agg import (  # pylint: disable=import-outside-toplevel
        FigureCanvasAgg,
    )
    from tobes_ui import graphs as graphs_mod  # pylint: disable=import-outside-toplevel
    from tobes_ui.graph_base import OptionApplyResult  # pylint: disable=import-outside-toplevel
    from tests.test_graph_options import make_canvas, make_spectrum  # pylint: disable=import-outside-toplevel

    cls = getattr(graphs_mod, locus_cls_name)
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    graph = cls(canvas)
    bg_lines = len(canvas.axis.lines)

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        # Off by default: zero extra lines
        assert len(canvas.axis.lines) == bg_lines
        assert canvas.axis.get_legend() is None
        assert graph.apply_options('illuminants', dict(DEFAULT_ILLUMINANT_OPTIONS)) == (
            OptionApplyResult()
        )

        # Render with spectrum=None when enabled
        on_opts = dict(DEFAULT_ILLUMINANT_OPTIONS) | {'d65': True, 'a': True, 'e': True}
        assert graph.apply_options('illuminants', on_opts) == OptionApplyResult(redraw=True)
        assert len(canvas.axis.lines) == bg_lines + 3
        legend_texts = [t.get_text() for t in canvas.axis.get_legend().get_texts()]
        for lbl in ('A', 'D65', 'E'):
            assert lbl in legend_texts
        for key in ('d65', 'a', 'e'):
            marker = graph._illuminants_overlay._markers[key]
            expected = reference_illuminant_point(key, cls.XY_TO_TGT)
            assert (float(marker.get_xdata()[0]), float(marker.get_ydata()[0])) == pytest.approx(
                expected
            )
            assert marker.get_marker() != 'o'
        agg.draw()

        # Redundant emit is a no-op
        assert graph.apply_options('illuminants', on_opts) == OptionApplyResult()

        # Updating with a spectrum keeps illuminants in the legend
        spec = make_spectrum({wl: 100.0 for wl in range(380, 781, 10)}, name='flat')
        graph.update(spec)
        legend_texts = [t.get_text() for t in canvas.axis.get_legend().get_texts()]
        for lbl in ('A', 'D65', 'E'):
            assert lbl in legend_texts

        # Turning off removes all illuminant markers cleanly
        assert graph.apply_options(
            'illuminants', dict(DEFAULT_ILLUMINANT_OPTIONS)
        ) == OptionApplyResult(redraw=True)
        assert len(canvas.axis.lines) == bg_lines + 1
        assert not graph._illuminants_overlay._markers

        # Destroy cleans up even when active
        graph.apply_options('illuminants', on_opts)
        assert len(graph._illuminants_overlay._markers) == 3
        graph.destroy()
        assert not graph._illuminants_overlay._markers
        assert not canvas.axis.lines
