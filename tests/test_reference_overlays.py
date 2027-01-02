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
    BAND_LABEL_BOTTOM_Y,
    BAND_LABEL_Y,
    DEFAULT_BLACKBODY_TEMP,
    PHOTOSENSITIVITY_STYLES,
    ReferenceOverlayLayer,
    SPECTRUM_COLOR_BANDS,
    SPECTRUM_NON_VISIBLE_BANDS,
    blackbody_area_scale,
    blackbody_curve,
    blackbody_normalized_at,
    photosensitivity_curve,
)
from tobes_ui.plot_view import PlotAreaWidgets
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
    n_patches = len(SPECTRUM_COLOR_BANDS) + len(SPECTRUM_NON_VISIBLE_BANDS)
    n_labels = len(SPECTRUM_NON_VISIBLE_BANDS)
    assert len(layer) == n_patches + n_labels + len(PHOTOSENSITIVITY_STYLES)
    assert len(ax.patches) == n_patches
    assert len(ax.lines) == len(PHOTOSENSITIVITY_STYLES)
    assert len(ax.texts) == n_labels

    band_artist = layer.get(('band', 'blue')).artist
    scotopic_artist = layer.get(('curve', 'scotopic')).artist
    assert isinstance(band_artist, Rectangle)
    assert band_artist.get_data_transform() == ax.get_xaxis_transform()
    assert band_artist.get_clip_on() is True
    assert band_artist.get_label() == '_nolegend_'
    assert isinstance(scotopic_artist, Line2D)
    assert scotopic_artist.get_transform() == ax.transData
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

    # clear() removes all remaining patches, lines, and texts cleanly
    assert layer.clear() is True
    assert len(layer) == 0
    assert not ax.lines and not ax.patches and not ax.texts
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
            plot_area=PlotAreaWidgets(xaxis_zoom=xaz),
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
        n_patches = len(SPECTRUM_COLOR_BANDS) + len(SPECTRUM_NON_VISIBLE_BANDS)
        n_labels = len(SPECTRUM_NON_VISIBLE_BANDS)
        assert graph._overlay_layer.get(('band', 'green')).artist is saved_band
        assert graph._overlay_layer.get(('curve', 'melanopic')).artist is saved_melanopic
        assert len(canvas.axis.patches) == n_patches
        assert len(canvas.axis.lines) == 1 + len(PHOTOSENSITIVITY_STYLES)
        assert len(canvas.axis.texts) == n_labels

        # Clearing spectrum leaves overlay artists managed cleanly without leaking
        graph.update(None, [])
        assert len(canvas.axis.patches) == n_patches
        assert len(canvas.axis.lines) == 1 + len(PHOTOSENSITIVITY_STYLES)
        assert len(canvas.axis.texts) == n_labels

        # Destroy cleans up everything
        graph.destroy()
        assert len(graph._overlay_layer) == 0
        assert not canvas.axis.lines and not canvas.axis.patches and not canvas.axis.texts


def test_graph_spectrum_shows_uv_ir_bands_only_and_shares_band_setting():
    assert GraphSpectrum.SUPPORTS_SPECTRUM_BANDS is True
    assert GraphSpectrum.SUPPORTS_VISIBLE_BANDS is False
    spec_ovl = next(s for s in GraphSpectrum.OPTION_PANELS if s.key == 'overlays')
    line_ovl = next(s for s in GraphLine.OPTION_PANELS if s.key == 'overlays')
    overlay_ovl = next(s for s in GraphOverlay.OPTION_PANELS if s.key == 'overlays')
    assert 'spectrum_bands' in spec_ovl.managed_keys
    assert 'show_bands_toggle' not in spec_ovl.kwargs
    assert 'spectrum_bands' in line_ovl.managed_keys
    assert 'spectrum_bands' in overlay_ovl.managed_keys

    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    spec = make_spectrum({250: 10.0, 550: 250.0, 1050: 50.0}, wl_range=range(250, 1051))
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph = GraphSpectrum(
            canvas,
            spectrum=spec,
            options={'overlays': {'spectrum_bands': True, 'photopic': True}},
        )
        keys = set(graph._overlay_layer.keys())
        assert ('curve', 'photopic') in keys
        assert ('band', 'uva') in keys
        assert ('band', 'nir') in keys
        assert ('band', 'blue') not in keys
        assert ('band', 'green') not in keys
        assert len(canvas.axis.patches) == 1 + len(SPECTRUM_NON_VISIBLE_BANDS)
        assert len(canvas.axis.lines) == 2
        assert len(canvas.axis.texts) == len(SPECTRUM_NON_VISIBLE_BANDS)
        for key in keys:
            if key[0] == 'band':
                assert graph._overlay_layer.get(key).artist.get_zorder() < graph._im.get_zorder()
        agg.draw()
        graph.destroy()
        assert len(graph._overlay_layer) == 0
        assert not canvas.axis.patches and not canvas.axis.texts

    store = GraphOptionsStore()
    store.set(
        GraphType.LINE,
        line_ovl,
        {'spectrum_bands': True, 'photopic': True, 'scotopic': False, 'melanopic': False},
    )
    assert store.get(GraphType.SPECTRUM, spec_ovl) == {
        'spectrum_bands': True,
        'photopic': True,
        'scotopic': False,
        'melanopic': False,
        'blackbody': False,
        'blackbody_temp': DEFAULT_BLACKBODY_TEMP,
    }
    store.set(
        GraphType.SPECTRUM,
        spec_ovl,
        {'spectrum_bands': False, 'photopic': False, 'scotopic': True, 'melanopic': True},
    )
    assert store.get(GraphType.OVERLAY, overlay_ovl) == {
        'spectrum_bands': False,
        'photopic': False,
        'scotopic': True,
        'melanopic': True,
        'blackbody': False,
        'blackbody_temp': DEFAULT_BLACKBODY_TEMP,
    }


def test_graph_overlay_legend_excludes_overlays_and_destroy_cleans_up():
    canvas = make_canvas()
    s1 = make_spectrum({400: 10.0, 550: 100.0, 700: 40.0}, name='one')
    s2 = make_spectrum({400: 20.0, 550: 200.0, 700: 60.0}, name='two')
    c1, c2 = CapturedSpectrum(s1, visible=True), CapturedSpectrum(s2, visible=True)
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
    expected_total = (
        len(SPECTRUM_COLOR_BANDS)
        + 2 * len(SPECTRUM_NON_VISIBLE_BANDS)
        + len(PHOTOSENSITIVITY_STYLES)
    )
    assert len(graph._overlay_layer) == expected_total
    assert [t.get_text() for t in graph._legend.get_texts()] == ['one', 'two']

    graph.destroy()
    assert len(graph._overlay_layer) == 0
    assert not canvas.axis.lines and not canvas.axis.patches and not canvas.axis.texts


def test_blackbody_curve_physics_normalization_and_validation():
    wls_5500, vals_5500 = blackbody_curve(5500, 380.0, 780.0)
    assert wls_5500[0] == pytest.approx(380.0)
    assert wls_5500[-1] == pytest.approx(780.0)
    assert float(vals_5500.max()) == pytest.approx(1.0)
    assert float(vals_5500.min()) > 0.0
    # Wien displacement peak at 5500 K is ~526.9 nm
    peak_wl_5500 = float(wls_5500[int(vals_5500.argmax())])
    assert 520.0 <= peak_wl_5500 <= 535.0

    # 2700 K peaks in IR (> 750 nm) -> rises monotonically across 380..750 nm
    _, vals_2700 = blackbody_curve(2700, 380.0, 750.0)
    assert vals_2700[0] < vals_2700[-1]
    assert vals_2700[-1] == pytest.approx(1.0)

    # 10000 K peaks in UV (< 380 nm) -> falls monotonically across 380..750 nm
    _, vals_10000 = blackbody_curve(10000, 380.0, 750.0)
    assert vals_10000[0] == pytest.approx(1.0)
    assert vals_10000[0] > vals_10000[-1]

    # Extreme short/long ranges avoid overflow warnings in expm1
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        for temp in (500, 50000):
            ewls, evals = blackbody_curve(temp, 0.0, 10000.0)
            assert ewls[0] == pytest.approx(1.0)
            assert float(evals.max()) == pytest.approx(1.0)

    for bad in (0.0, -3000.0, float('nan'), float('inf')):
        with pytest.raises(ValueError, match='Blackbody temperature'):
            blackbody_curve(bad, 380.0, 780.0)


def test_reference_overlay_layer_blackbody_reuses_artist_across_temp_and_xlim():
    canvas = make_canvas()
    ax = canvas.axis
    layer = ReferenceOverlayLayer(ax)

    assert layer.sync(blackbody=True, blackbody_temp=3000, xlim=(380.0, 750.0)) is True
    assert list(layer.keys()) == [('curve', 'blackbody')]
    artist = layer.get(('curve', 'blackbody')).artist
    assert isinstance(artist, Line2D)
    assert artist.get_transform() == ax.transData
    assert artist.get_label() == '_nolegend_'
    y_3000 = artist.get_ydata().copy()

    # Redundant sync is a no-op
    assert layer.sync(blackbody=True, blackbody_temp=3000, xlim=(380.0, 750.0)) is False
    assert layer.get(('curve', 'blackbody')).artist is artist

    # Changing temperature updates existing artist in place
    assert layer.sync(blackbody=True, blackbody_temp=6500, xlim=(380.0, 750.0)) is True
    assert layer.get(('curve', 'blackbody')).artist is artist
    assert len(ax.lines) == 1
    assert not (artist.get_ydata() == y_3000).all()

    # Changing xlim updates X endpoints in place with exact same artist
    assert layer.sync(blackbody=True, blackbody_temp=6500, xlim=(350.0, 1020.0)) is True
    assert layer.get(('curve', 'blackbody')).artist is artist
    assert artist.get_xdata()[0] == pytest.approx(350.0)
    assert artist.get_xdata()[-1] == pytest.approx(1020.0)

    # Changing scale updates Y data in place with exact same artist
    assert layer.sync(
        blackbody=True, blackbody_temp=6500, xlim=(350.0, 1020.0), blackbody_scale=250.0
    ) is True
    assert layer.get(('curve', 'blackbody')).artist is artist
    assert float(artist.get_ydata().max()) == pytest.approx(250.0)

    # Disabling removes artist cleanly
    assert layer.sync(blackbody=False, blackbody_temp=6500, xlim=(350.0, 1020.0)) is True
    assert len(layer) == 0
    assert not ax.lines


def test_xy_graphs_blackbody_overlay_tracks_xlim_log_y_and_excludes_legend():
    spec = make_spectrum({350: 10.0, 550: 400.0, 950: 50.0}, name='wide')

    for graph_cls in (GraphLine, GraphSpectrum):
        canvas = make_canvas()
        agg = FigureCanvasAgg(canvas.figure)
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            graph = graph_cls(
                canvas,
                spectrum=spec,
                options={
                    'overlays': {'blackbody': True, 'blackbody_temp': 3200, 'photopic': True}
                },
            )
            agg.draw()
            bb_artist = graph._overlay_layer.get(('curve', 'blackbody')).artist
            ph_artist = graph._overlay_layer.get(('curve', 'photopic')).artist
            assert bb_artist.get_transform() == canvas.axis.transData
            assert ph_artist.get_transform() == canvas.axis.transData
            assert bb_artist.get_xdata()[0] == pytest.approx(350.0)
            assert bb_artist.get_xdata()[-1] == pytest.approx(950.0)
            # Approach C: blackbody anchored to spectrum peak (400), photopic to ylim[1] * 0.98
            assert float(bb_artist.get_ydata().max()) == pytest.approx(400.0)
            assert float(ph_artist.get_ydata().max()) == pytest.approx(graph.ylim[1] * 0.98)

            # Fixed Y rescales photopic to viewport top, blackbody stays at spectrum peak
            graph.apply_options('y_axis', {'mode': 'fixed', 'min': 10.0, 'max': 200.0})
            assert float(bb_artist.get_ydata().max()) == pytest.approx(400.0)
            assert float(ph_artist.get_ydata().max()) == pytest.approx(200.0 * 0.98)

            # Switching X-Axis mode to vis updates blackbody curve endpoints in place
            result = graph.apply_options('x_axis', {'mode': 'vis'})
            assert result == OptionApplyResult(redraw=True, xlim_changed=True, reset_zoom=True)
            agg.draw()
            assert graph._overlay_layer.get(('curve', 'blackbody')).artist is bb_artist
            assert bb_artist.get_xdata()[0] == pytest.approx(380.0)
            assert bb_artist.get_xdata()[-1] == pytest.approx(780.0)

            if graph.SUPPORTS_LOG_Y:
                graph.apply_options('y_axis', {'mode': 'auto', 'scale': 'log'})
                agg.draw()
                assert graph._overlay_layer.get(('curve', 'blackbody')).artist is bb_artist
                assert float(bb_artist.get_ydata().max()) == pytest.approx(400.0)
                assert float(ph_artist.get_ydata().max()) == pytest.approx(graph.ylim[1] * 0.98)

            graph.destroy()
            assert len(graph._overlay_layer) == 0

    # GraphOverlay excludes blackbody from legend while rendering cleanly
    canvas_ovl = make_canvas()
    agg_ovl = FigureCanvasAgg(canvas_ovl.figure)
    c1 = CapturedSpectrum(
        spectrum=make_spectrum({380: 10.0, 550: 100.0, 750: 40.0}, name='one'),
        visible=True,
    )
    c2 = CapturedSpectrum(
        spectrum=make_spectrum({380: 20.0, 550: 200.0, 750: 60.0}, name='two'),
        visible=True,
    )
    ovl = GraphOverlay(
        canvas_ovl,
        options={'overlays': {'blackbody': True, 'blackbody_temp': 5000}},
    )
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        ovl.update(c1.spectrum, [c2], current_item=c1)
        agg_ovl.draw()
        assert ('curve', 'blackbody') in ovl._overlay_layer.keys()
        assert [t.get_text() for t in ovl._legend.get_texts()] == ['one', 'two']
    ovl.destroy()


def test_non_visible_spectral_bands_grey_shades_colored_labels():
    canvas = make_canvas()
    ax = canvas.axis
    layer = ReferenceOverlayLayer(ax)

    # Full bands include far_red (750..780, #b30000)
    assert layer.sync(spectrum_bands=True, include_visible_bands=True) is True
    far_red = layer.get(('band', 'far_red')).artist
    assert far_red.get_x() == pytest.approx(750.0)
    assert far_red.get_width() == pytest.approx(30.0)
    assert far_red.get_facecolor()[:3] == pytest.approx((0xb3 / 255.0, 0.0, 0.0), abs=1e-3)
    assert layer.clear() is True

    # UV/IR-only mode renders unhatched grey shades with colored labels and no edge lines
    ax.set_xlim(200.0, 1000.0)
    assert layer.sync(spectrum_bands=True, include_visible_bands=False) is True
    assert layer.get(('band', 'blue')) is None
    assert layer.get(('band', 'green')) is None
    assert len(ax.patches) == len(SPECTRUM_NON_VISIBLE_BANDS)
    assert not ax.lines
    assert len(ax.texts) == len(SPECTRUM_NON_VISIBLE_BANDS)

    expected_alphas = {
        'uvc': 0.15,
        'uvb': 0.10,
        'uva': 0.05,
        'nir': 0.05,
        'swir': 0.10,
        'mwir': 0.15,
    }
    for band in SPECTRUM_NON_VISIBLE_BANDS:
        patch = layer.get(('band', band.key)).artist
        assert patch.get_hatch() is None
        assert patch.get_facecolor() == pytest.approx((0.0, 0.0, 0.0, expected_alphas[band.key]))
        assert patch.get_edgecolor()[3] == pytest.approx(0.0)
        assert patch.get_zorder() < 0
        label = layer.get(('band_label', band.key)).artist
        assert label.get_color() == band.color
        assert label.get_fontweight() == 'bold'
    uva = layer.get(('band', 'uva')).artist
    assert uva.get_x() == pytest.approx(315.0)
    assert uva.get_width() == pytest.approx(65.0)

    assert layer.get(('band_label', 'uvc')).artist.get_visible() is True
    assert layer.get(('band_label', 'uvc')).artist.get_position()[0] == pytest.approx(240.0)
    assert layer.get(('band_label', 'uvb')).artist.get_visible() is True
    assert layer.get(('band_label', 'uvb')).artist.get_position()[0] == pytest.approx(297.5)
    assert layer.get(('band_label', 'uva')).artist.get_visible() is True
    assert layer.get(('band_label', 'uva')).artist.get_position()[0] == pytest.approx(347.5)
    assert layer.get(('band_label', 'nir')).artist.get_visible() is True
    assert layer.get(('band_label', 'nir')).artist.get_position()[0] == pytest.approx(890.0)
    assert layer.get(('band_label', 'swir')).artist.get_visible() is False
    assert layer.get(('band_label', 'mwir')).artist.get_visible() is False

    # Redundant sync at unchanged xlim returns False
    assert layer.sync(spectrum_bands=True, include_visible_bands=False) is False

    # Zooming into IR updates labels via xlim_changed callback
    ax.set_xlim(1400.0, 5000.0)
    assert layer.get(('band_label', 'uvc')).artist.get_visible() is False
    assert layer.get(('band_label', 'uva')).artist.get_visible() is False
    assert layer.get(('band_label', 'nir')).artist.get_visible() is False
    assert layer.get(('band_label', 'swir')).artist.get_visible() is True
    assert layer.get(('band_label', 'swir')).artist.get_position()[0] == pytest.approx(2200.0)
    assert layer.get(('band_label', 'mwir')).artist.get_visible() is True
    assert layer.get(('band_label', 'mwir')).artist.get_position()[0] == pytest.approx(4000.0)

    assert layer.clear() is True
    assert layer._xlim_cid is None
    assert not ax.patches and not ax.lines and not ax.texts


def test_grid_visible_over_darkest_non_visible_band():
    import numpy as np  # pylint: disable=import-outside-toplevel

    canvas = make_canvas()
    ax = canvas.axis
    ax.set_xlim(100.0, 1000.0)
    ax.set_ylim(0.0, 100.0)
    ax.grid(True, alpha=0.3)
    layer = ReferenceOverlayLayer(ax)
    assert layer.sync(spectrum_bands=True, include_visible_bands=False) is True

    agg = FigureCanvasAgg(canvas.figure)
    agg.draw()
    buf = np.asarray(agg.buffer_rgba())[:, :, :3]
    bbox = ax.get_window_extent()
    height = float(canvas.figure.bbox.height)
    x_uvc = int(bbox.x0 + 0.05 * bbox.width)
    y_lo = int(height - bbox.y1 + 0.2 * bbox.height)
    y_hi = int(height - bbox.y0 - 0.1 * bbox.height)
    col = buf[y_lo:y_hi, x_uvc, :]
    bg_luma = float(np.median(col.mean(axis=1)))
    assert np.any(col.mean(axis=1) < bg_luma - 4.0)
    layer.clear()


def test_blackbody_normalized_at_and_overlay_match_anchor():
    import numpy as np  # pylint: disable=import-outside-toplevel

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        # Inside [x_min, x_max] matches blackbody_curve interpolation
        wls, vals = blackbody_curve(5500, 380.0, 780.0)
        assert blackbody_normalized_at(5500, 380.0, 780.0, 550.0) == pytest.approx(
            float(np.interp(550.0, wls, vals))
        )
        # Outside [x_min, x_max] evaluates Planck ratio relative to visible peak
        out_val = blackbody_normalized_at(5500, 400.0, 600.0, 700.0)
        assert out_val is not None and 0.0 < out_val < 1.0
        wls_wide, vals_wide = blackbody_curve(5500, 400.0, 700.0)
        peak_in_400_600 = float(np.interp(400.0, wls_wide, vals_wide))
        # At 5500 K peak (~527 nm) is inside 400..600, so ratio matches wide curve at 700 nm
        assert peak_in_400_600 > 0.0
        assert out_val == pytest.approx(float(vals_wide[-1]), rel=1e-3)
        # Invalid / extreme UV wavelengths return None without warnings
        assert blackbody_normalized_at(5500, 380.0, 780.0, 0.0) is None
        assert blackbody_normalized_at(5500, 380.0, 780.0, -50.0) is None
        assert blackbody_normalized_at(5500, 380.0, 780.0, float('nan')) is None
        assert blackbody_normalized_at(500, 380.0, 780.0, 1.0) is None

    # GraphOverlay Match @ λ anchors blackbody to (match_wl, ref(match_wl))
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    cur = CapturedSpectrum(
        spectrum=make_spectrum({380: 10.0, 550: 400.0, 650: 200.0, 780: 50.0}, name='cur'),
        visible=True,
    )
    ref = CapturedSpectrum(
        spectrum=make_spectrum({380: 20.0, 550: 120.0, 650: 180.0, 780: 40.0}, name='ref'),
        visible=True,
    )
    graph = GraphOverlay(
        canvas,
        options={
            'overlays': {'blackbody': True, 'blackbody_temp': 5500},
            'reference_scale': {'mode': 'match', 'wavelength': 550},
        },
    )
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph.update(cur.spectrum, [ref], current_item=cur, reference=ref)
        agg.draw()
        bb_artist = graph._overlay_layer.get(('curve', 'blackbody')).artist
        bb_at_550 = float(np.interp(550.0, bb_artist.get_xdata(), bb_artist.get_ydata()))
        assert bb_at_550 == pytest.approx(120.0, rel=1e-3)

        # Changing temperature pivots around (550 nm, 120.0) in place (same artist)
        graph.apply_options('overlays', {'blackbody': True, 'blackbody_temp': 2700})
        assert graph._overlay_layer.get(('curve', 'blackbody')).artist is bb_artist
        bb_at_550_warm = float(np.interp(550.0, bb_artist.get_xdata(), bb_artist.get_ydata()))
        assert bb_at_550_warm == pytest.approx(120.0, rel=1e-3)

        # Changing match wavelength to 650 nm anchors at (650 nm, 180.0) in place
        graph.apply_options('reference_scale', {'mode': 'match', 'wavelength': 650})
        assert graph._overlay_layer.get(('curve', 'blackbody')).artist is bb_artist
        bb_at_650 = float(np.interp(650.0, bb_artist.get_xdata(), bb_artist.get_ydata()))
        assert bb_at_650 == pytest.approx(180.0, rel=1e-3)

        # Works in Log Y mode and when match_wl is outside fixed xlim
        graph.apply_options('y_axis', {'mode': 'auto', 'scale': 'log'})
        agg.draw()
        assert float(np.interp(650.0, bb_artist.get_xdata(), bb_artist.get_ydata())) == (
            pytest.approx(180.0, rel=1e-3)
        )
        graph.apply_options('x_axis', {'mode': 'fixed', 'min': 400, 'max': 600})
        agg.draw()
        expected_at_500 = 180.0 * (
            blackbody_normalized_at(2700, 400.0, 600.0, 500.0)
            / blackbody_normalized_at(2700, 400.0, 600.0, 650.0)
        )
        assert float(np.interp(500.0, bb_artist.get_xdata(), bb_artist.get_ydata())) == (
            pytest.approx(expected_at_500, rel=1e-3)
        )

        # Reverting reference_scale to 'none' reverts blackbody peak to current spectrum (400.0)
        graph.apply_options('reference_scale', {'mode': 'none', 'wavelength': 650})
        assert float(bb_artist.get_ydata().max()) == pytest.approx(400.0)

        # Clearing explicit reference while in 'match @ 550' anchors to current (550 nm, 400.0)
        graph.apply_options('reference_scale', {'mode': 'match', 'wavelength': 550})
        graph.update(cur.spectrum, [ref], current_item=cur, reference=None)
        for artist in (bb_artist, graph._line_pool.get(ref.uid).artist):
            assert float(np.interp(550.0, artist.get_xdata(), artist.get_ydata())) == (
                pytest.approx(400.0, rel=1e-3)
            )

        graph.destroy()


def test_blackbody_style_live_update_reuses_artist():
    from tobes_ui.app_settings import AppSettings  # pylint: disable=import-outside-toplevel

    canvas = make_canvas()
    spec = make_spectrum({380: 10.0, 550: 200.0, 780: 50.0}, name='bb-style')
    graph = GraphLine(
        canvas,
        spectrum=spec,
        options={'overlays': {'blackbody': True, 'blackbody_temp': 5000}},
    )
    bb_artist = graph._overlay_layer.get(('curve', 'blackbody')).artist
    set_data_calls = []
    orig_set_data = bb_artist.set_data
    bb_artist.set_data = lambda x, y: (set_data_calls.append(True), orig_set_data(x, y))[1]

    updated = AppSettings(
        blackbody_color='#0077cc',
        blackbody_style=':',
        blackbody_alpha=0.8,
        blackbody_width=2.25,
    )
    assert graph.apply_app_settings(updated) is True
    assert graph._overlay_layer.get(('curve', 'blackbody')).artist is bb_artist
    assert not set_data_calls
    assert bb_artist.get_color() == '#0077cc'
    assert bb_artist.get_linestyle() == ':'
    assert bb_artist.get_alpha() == pytest.approx(0.8)
    assert bb_artist.get_linewidth() == pytest.approx(2.25)
    graph.destroy()


def test_blackbody_gated_in_non_intensity_modes_and_area_scaled():
    import numpy as np  # pylint: disable=import-outside-toplevel

    wls, vals = blackbody_curve(5500, 380.0, 780.0)
    scale = blackbody_area_scale(5500, 380.0, 780.0)
    assert scale is not None and scale > 0.0
    assert float(np.trapezoid(vals * scale, wls)) == pytest.approx(1.0, rel=1e-9)
    assert blackbody_area_scale(5500, 500.0, 500.0) is None

    canvas = make_canvas()
    dark = CapturedSpectrum(
        spectrum=make_spectrum({380: 10.0, 550: 10.0, 780: 10.0}, name='dark'),
        visible=False,
    )
    ref = CapturedSpectrum(
        spectrum=make_spectrum({380: 110.0, 550: 210.0, 780: 160.0}, name='ref'),
        visible=True,
    )
    sig = CapturedSpectrum(
        spectrum=make_spectrum({380: 60.0, 550: 110.0, 780: 85.0}, name='sig'),
        visible=True,
    )
    ovl = GraphOverlay(
        canvas,
        sig.spectrum,
        [ref],
        options={'overlays': {'blackbody': True, 'blackbody_temp': 5500}},
        current_item=sig,
        reference=ref,
        dark=dark,
    )
    try:
        # Active intensity modes show blackbody
        for mode in ('none', 'peak', 'match'):
            ovl.apply_options('reference_scale', {'mode': mode, 'wavelength': 550, 'delta': 0.0})
            assert ovl.blackbody_available is True
            assert ('curve', 'blackbody') in ovl._overlay_layer.keys()

        # Area mode scales blackbody to unit integral over xlim
        ovl.apply_options('reference_scale', {'mode': 'area', 'wavelength': 550, 'delta': 0.0})
        assert ovl.blackbody_available is True
        bb_artist = ovl._overlay_layer.get(('curve', 'blackbody')).artist
        assert float(np.trapezoid(bb_artist.get_ydata(), bb_artist.get_xdata())) == (
            pytest.approx(1.0, rel=1e-9)
        )

        # Active non-intensity modes hide blackbody
        for mode in ('ratio', 'absorbance', 'difference'):
            ovl.apply_options('reference_scale', {'mode': mode, 'wavelength': 550, 'delta': 0.0})
            assert ovl.blackbody_available is False
            assert ('curve', 'blackbody') not in ovl._overlay_layer.keys()

        # Fallback (ref_eq_dark -> R - D == 0) restores blackbody since raw counts are shown
        ref_eq_dark = CapturedSpectrum(
            spectrum=make_spectrum({380: 10.0, 550: 10.0, 780: 10.0}, name='ref_eq_dark'),
            visible=False,
        )
        ovl.apply_options(
            'reference_scale', {'mode': 'absorbance', 'wavelength': 550, 'delta': 0.0}
        )
        ovl.update(sig.spectrum, [ref], current_item=sig, reference=ref_eq_dark, dark=dark)
        assert ovl.blackbody_available is True
        assert ('curve', 'blackbody') in ovl._overlay_layer.keys()

        # Inspecting Dark also restores blackbody since transforms are suspended
        ovl.update(dark.spectrum, [ref], current_item=dark, reference=ref, dark=dark)
        assert ovl.blackbody_available is True
        assert ('curve', 'blackbody') in ovl._overlay_layer.keys()
    finally:
        ovl.destroy()


def test_band_labels_avoid_upper_right_legend():
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    c1 = CapturedSpectrum(
        spectrum=make_spectrum({350: 10.0, 550: 100.0, 850: 40.0}, name='Sample Spectrum'),
        visible=True,
    )
    c2 = CapturedSpectrum(
        spectrum=make_spectrum({350: 20.0, 550: 200.0, 850: 60.0}, name='Reference Lamp'),
        visible=True,
    )
    ovl = GraphOverlay(
        canvas,
        c1.spectrum,
        [c2],
        options={'overlays': {'spectrum_bands': True}, 'display': {'show_legend': True}},
        current_item=c1,
    )
    try:
        agg.draw()
        # Re-sync once renderer/layout bbox is finalized
        ovl._overlay_layer.refresh_band_labels()
        agg.draw()
        renderer = agg.get_renderer()
        leg_bb = ovl._legend.get_window_extent(renderer)
        nir_lbl = ovl._overlay_layer.get(('band_label', 'nir')).artist
        uva_lbl = ovl._overlay_layer.get(('band_label', 'uva')).artist
        assert nir_lbl.get_visible() is True
        assert uva_lbl.get_visible() is True
        assert uva_lbl.get_va() == 'top'
        assert uva_lbl.get_position()[1] == pytest.approx(BAND_LABEL_Y)

        nir_bb = nir_lbl.get_window_extent(renderer)
        overlaps = (
            nir_bb.x0 < leg_bb.x1 and nir_bb.x1 > leg_bb.x0
            and nir_bb.y0 < leg_bb.y1 and nir_bb.y1 > leg_bb.y0
        )
        assert not overlaps
        assert nir_lbl.get_va() == 'bottom' or nir_bb.x1 <= leg_bb.x0 + 1.0
        if nir_lbl.get_va() == 'bottom':
            assert nir_lbl.get_position()[1] == pytest.approx(BAND_LABEL_BOTTOM_Y)

        # Hiding legend restores NIR label back to top edge
        ovl.apply_options('display', {'show_legend': False})
        agg.draw()
        assert nir_lbl.get_va() == 'top'
        assert nir_lbl.get_position()[1] == pytest.approx(BAND_LABEL_Y)
    finally:
        ovl.destroy()


def test_blackbody_area_scale_norm_xlim_and_overlay_vis_crop():
    import numpy as np  # pylint: disable=import-outside-toplevel

    full_wls, full_vals = blackbody_curve(3200, 200.0, 2000.0)
    full_area = float(np.trapezoid(full_vals, full_wls))
    full_density = full_vals / full_area

    vis_wls, vis_vals = blackbody_curve(3200, 380.0, 780.0)
    scale = blackbody_area_scale(3200, 380.0, 780.0, norm_xlim=(200.0, 2000.0))
    assert scale is not None and scale > 0.0
    for target_wl in (550.0, 780.0):
        got = float(np.interp(target_wl, vis_wls, vis_vals * scale))
        expected = float(np.interp(target_wl, full_wls, full_density))
        assert got == pytest.approx(expected, rel=1e-3)
    assert blackbody_area_scale(3200, 380.0, 780.0, norm_xlim=(500.0, 500.0)) is None

    # Build a synthetic 3200 K Planck spectrum across 200..2000 nm (1 nm grid)
    spec_wls = np.arange(200.0, 2001.0, 1.0)
    spec_vals = np.interp(spec_wls, full_wls, full_vals) * 1000.0
    spd = {int(wl): float(val) for wl, val in zip(spec_wls, spec_vals)}
    bb_item = CapturedSpectrum(
        spectrum=make_spectrum(spd, name='3200K lamp', wl_range=range(200, 2001)),
        visible=True,
    )
    canvas = make_canvas()
    ovl = GraphOverlay(
        canvas,
        bb_item.spectrum,
        options={
            'reference_scale': {'mode': 'area', 'wavelength': 550, 'delta': 0.0},
            'overlays': {'blackbody': True, 'blackbody_temp': 3200},
            'x_axis': {'mode': 'auto'},
        },
        current_item=bb_item,
    )
    try:
        bb_artist = ovl._overlay_layer.get(('curve', 'blackbody')).artist
        spec_series = ovl._plotted_series[bb_item.uid]

        # Full range (200..2000): matches area-normalized spectrum
        for target_wl in (550.0, 700.0):
            bb_y = float(np.interp(target_wl, bb_artist.get_xdata(), bb_artist.get_ydata()))
            sp_y = float(np.interp(target_wl, spec_series.wavelengths, spec_series.values))
            assert bb_y == pytest.approx(sp_y, rel=1e-2)

        # Cropping X-axis to Vis (380..780) keeps blackbody aligned instead of jumping ~2.5x
        ovl.apply_options('x_axis', {'mode': 'vis'})
        assert ovl.xlim == pytest.approx((380.0, 780.0))
        for target_wl in (550.0, 700.0):
            bb_y = float(np.interp(target_wl, bb_artist.get_xdata(), bb_artist.get_ydata()))
            sp_y = float(np.interp(target_wl, spec_series.wavelengths, spec_series.values))
            assert bb_y == pytest.approx(sp_y, rel=1e-2)
    finally:
        ovl.destroy()
