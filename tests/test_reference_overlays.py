"""Unit tests for artist-managed spectrum and photosensitivity overlays."""

import warnings

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
import pytest

from tobes_ui.captured_spectrum import CapturedSpectrum
from tobes_ui.graph_options import GraphOptionsStore
from tobes_ui.graphs import GraphLine, GraphOverlay, GraphSpectrum, OptionApplyResult, XYGraph
from tobes_ui.reference_overlays import (
    PHOTOSENSITIVITY_STYLES,
    ReferenceOverlayLayer,
    SPECTRUM_COLOR_BANDS,
    photosensitivity_curve,
)
from tobes_ui.types import GraphType

from tests.gui_helpers import make_headless_plot_gui
from tests.test_graph_options import make_canvas, make_spectrum

# pylint: disable=missing-function-docstring,missing-class-docstring,protected-access
# pylint: disable=too-many-locals,too-few-public-methods


def test_reference_overlay_layer_artist_reuse_and_no_leaks():
    canvas = make_canvas()
    ax = canvas.axis
    layer = ReferenceOverlayLayer(ax)

    assert len(layer) == 0
    assert layer.clear() is False
    assert not ax.lines and not ax.patches

    changed = layer.sync(
        spectrum_bands=True, photopic=True, scotopic=True, melanopic=True
    )
    assert changed is True
    assert len(layer) == len(SPECTRUM_COLOR_BANDS) + len(PHOTOSENSITIVITY_STYLES)
    assert len(ax.patches) == len(SPECTRUM_COLOR_BANDS)
    assert len(ax.lines) == len(PHOTOSENSITIVITY_STYLES)

    band_artist = layer.get(('band', 'blue')).artist
    scotopic_artist = layer.get(('curve', 'scotopic')).artist
    assert isinstance(band_artist, Rectangle)
    assert band_artist.get_data_transform() == ax.get_xaxis_transform()
    assert band_artist.get_clip_on() is True
    assert band_artist.get_label() == '_nolegend_'
    assert isinstance(scotopic_artist, Line2D)
    assert scotopic_artist.get_transform() == ax.get_xaxis_transform()
    assert scotopic_artist.get_linestyle() == '-.'
    assert scotopic_artist.get_label() == '_nolegend_'

    # Redundant sync is a no-op and reuses exact same artists
    assert layer.sync(
        spectrum_bands=True, photopic=True, scotopic=True, melanopic=True
    ) is False
    assert layer.get(('band', 'blue')).artist is band_artist
    assert layer.get(('curve', 'scotopic')).artist is scotopic_artist

    # Toggling one curve removes only that artist without recreating siblings
    assert layer.sync(
        spectrum_bands=True, photopic=False, scotopic=True, melanopic=True
    ) is True
    assert layer.get(('curve', 'photopic')) is None
    assert layer.get(('band', 'blue')).artist is band_artist
    assert layer.get(('curve', 'scotopic')).artist is scotopic_artist
    assert len(ax.lines) == 2

    # Unknown photosensitivity curve name raises ValueError
    with pytest.raises(ValueError, match='Unknown photosensitivity curve'):
        photosensitivity_curve('unknown')

    # clear() removes all remaining patches and lines cleanly
    assert layer.clear() is True
    assert len(layer) == 0
    assert not ax.lines and not ax.patches
    assert layer.clear() is False


def test_xy_graph_overlays_default_empty_toggle_and_preserve_limits_and_zoom():
    class _ZoomStub:
        def __init__(self):
            self.showing_all = False
            self.calls = []

        def update_limits(self, xlim=None, reset_zoom=False):
            self.calls.append((xlim, reset_zoom))

    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    spec = make_spectrum({380: -20.0, 500: 0.0, 550: 400.0, 750: 80.0}, name='lamp')

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph = GraphLine(canvas, spectrum=spec)
        assert len(graph._overlay_layer) == 0
        assert len(canvas.axis.patches) == 0
        assert len(canvas.axis.lines) == 1

        # Simulate zoomed X axis & PlotGUI option dispatch
        canvas.axis.set_xlim(460.0, 560.0)
        xaz = _ZoomStub()
        gui = make_headless_plot_gui(
            graph=graph,
            graph_type=GraphType.LINE,
            ui_elements={'xaxis_zoom': xaz},
        )
        all_on = {
            'spectrum_bands': True,
            'photopic': True,
            'scotopic': True,
            'melanopic': True,
        }
        assert graph.apply_options('overlays', all_on) == OptionApplyResult(redraw=True)
        assert not xaz.calls
        assert canvas.axis.get_xlim() == pytest.approx((460.0, 560.0))
        assert graph.ylim == pytest.approx((-20.0 * XYGraph.Y_MARGIN, 400.0 * XYGraph.Y_MARGIN))

        # Redundant option emit returns redraw=False
        assert graph.apply_options('overlays', all_on) == OptionApplyResult()
        gui._on_graph_option_change('overlays', all_on)

        # Repeated updates, Log-Y toggle, and X-zoom preserve exact artist identities
        saved_band = graph._overlay_layer.get(('band', 'green')).artist
        saved_melanopic = graph._overlay_layer.get(('curve', 'melanopic')).artist
        for idx in range(12):
            graph.update(
                make_spectrum({380: 10.0, 550: 200.0 + idx, 750: 50.0}, name=f'u-{idx}')
            )
            agg.draw()

        graph.apply_options('y_axis', {'mode': 'auto', 'scale': 'log'})
        agg.draw()
        assert graph._overlay_layer.get(('band', 'green')).artist is saved_band
        assert graph._overlay_layer.get(('curve', 'melanopic')).artist is saved_melanopic
        assert len(canvas.axis.patches) == len(SPECTRUM_COLOR_BANDS)
        assert len(canvas.axis.lines) == 1 + len(PHOTOSENSITIVITY_STYLES)

        # Clearing spectrum leaves overlay artists managed cleanly without leaking
        graph.update(None, [])
        assert len(canvas.axis.patches) == len(SPECTRUM_COLOR_BANDS)
        assert len(canvas.axis.lines) == 1 + len(PHOTOSENSITIVITY_STYLES)

        # Destroy cleans up everything
        graph.destroy()
        assert len(graph._overlay_layer) == 0
        assert not canvas.axis.lines and not canvas.axis.patches


def test_graph_spectrum_opts_out_of_bands_and_store_preserves_band_setting():
    assert GraphSpectrum.SUPPORTS_SPECTRUM_BANDS is False
    spec_ovl = next(s for s in GraphSpectrum.OPTION_PANELS if s.key == 'overlays')
    line_ovl = next(s for s in GraphLine.OPTION_PANELS if s.key == 'overlays')
    overlay_ovl = next(s for s in GraphOverlay.OPTION_PANELS if s.key == 'overlays')
    assert 'spectrum_bands' not in spec_ovl.managed_keys
    assert spec_ovl.kwargs.get('show_bands_toggle') is False
    assert 'spectrum_bands' in line_ovl.managed_keys
    assert 'spectrum_bands' in overlay_ovl.managed_keys

    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    spec = make_spectrum({400: 10.0, 550: 250.0, 700: 50.0}, wl_range=range(380, 780))
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph = GraphSpectrum(
            canvas,
            spectrum=spec,
            options={'overlays': {'spectrum_bands': True, 'photopic': True}},
        )
        assert list(graph._overlay_layer.keys()) == [('curve', 'photopic')]
        assert len(canvas.axis.lines) == 2
        agg.draw()

    store = GraphOptionsStore()
    store.set(
        GraphType.LINE,
        line_ovl,
        {'spectrum_bands': True, 'photopic': True, 'scotopic': False, 'melanopic': False},
    )
    assert store.get(GraphType.SPECTRUM, spec_ovl) == {
        'photopic': True,
        'scotopic': False,
        'melanopic': False,
    }
    store.set(
        GraphType.SPECTRUM,
        spec_ovl,
        {'photopic': False, 'scotopic': True, 'melanopic': True},
    )
    assert store.get(GraphType.OVERLAY, overlay_ovl) == {
        'spectrum_bands': True,
        'photopic': False,
        'scotopic': True,
        'melanopic': True,
    }


def test_graph_overlay_legend_excludes_overlays_and_destroy_cleans_up():
    canvas = make_canvas()
    c1 = CapturedSpectrum(
        spectrum=make_spectrum({400: 10.0, 550: 100.0, 700: 40.0}, name='one'),
        visible=True,
    )
    c2 = CapturedSpectrum(
        spectrum=make_spectrum({400: 20.0, 550: 200.0, 700: 60.0}, name='two'),
        visible=True,
    )
    graph = GraphOverlay(
        canvas,
        options={
            'overlays': {
                'spectrum_bands': True,
                'photopic': True,
                'scotopic': True,
                'melanopic': True,
            }
        },
    )
    graph.update(c1.spectrum, [c2], current_item=c1)
    assert len(graph._overlay_layer) == len(SPECTRUM_COLOR_BANDS) + len(PHOTOSENSITIVITY_STYLES)
    assert [t.get_text() for t in graph._legend.get_texts()] == ['one', 'two']

    graph.destroy()
    assert len(graph._overlay_layer) == 0
    assert not canvas.axis.lines and not canvas.axis.patches
