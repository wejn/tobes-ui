"""Unit tests for GraphTM3018 single-pass computation and incremental artist updates."""

from dataclasses import replace
from types import SimpleNamespace
import warnings

import colour
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.patches import FancyArrow
import numpy as np

import tobes_ui.graphs as graphs_mod
from tobes_ui.graphs import GraphTM3018
from tobes_ui.tm30_cvg import (
    discover_tm30_cvg_handles,
    extract_tm30_cvg_data,
    update_tm30_cvg_handles,
)

from tests.test_graph_options import make_canvas, make_spectrum

# pylint: disable=missing-function-docstring,protected-access,too-many-locals


def _spectrum_from_illuminant(key: str, *, name: str):
    sd = colour.SDS_ILLUMINANTS[key]
    spd = {
        int(round(wl)): float(val)
        for wl, val in zip(sd.wavelengths, sd.values)
        if 380 <= wl <= 780
    }
    return make_spectrum(spd, name=name)


def _visible_texts(axis):
    return [text for text in axis.texts if text.get_visible()]


def _visible_placeholder_text(axis) -> str:
    vis = _visible_texts(axis)
    assert len(vis) == 1
    return vis[0].get_text()


def test_graph_tm3018_computes_fidelity_index_once_per_update(monkeypatch):
    tm30_calls = []
    plot_calls = []
    orig_tm30 = graphs_mod.colour_fidelity_index_ANSIIESTM3018
    orig_plot = graphs_mod.plot_colour_vector_graphic

    def _spy_tm30(spd, additional_data=False):
        result = orig_tm30(spd, additional_data)
        tm30_calls.append((spd, additional_data, result))
        return result

    def _spy_plot(spec_full, **kwargs):
        plot_calls.append(spec_full)
        return orig_plot(spec_full, **kwargs)

    monkeypatch.setattr(graphs_mod, 'colour_fidelity_index_ANSIIESTM3018', _spy_tm30)
    monkeypatch.setattr(graphs_mod, 'plot_colour_vector_graphic', _spy_plot)

    canvas = make_canvas()
    ax = canvas.axis

    with warnings.catch_warnings():
        warnings.simplefilter('error')

        # 1. Valid broadband spectrum: computed once with True and plotted with same spec_full
        flat = make_spectrum({wl: 100.0 for wl in range(380, 781, 5)}, name='broadband')
        graph = GraphTM3018(canvas, spectrum=flat)
        assert len(tm30_calls) == 1
        assert tm30_calls[0][1] is True
        assert len(plot_calls) == 1
        assert plot_calls[0] is tm30_calls[0][2]
        assert 'broadband' in ax.get_title()

        # 2. In-range CCT narrowband (532 nm, Rf < 50): computed once, shows red diagnostic
        narrow_532 = make_spectrum(
            {wl: (1000.0 if wl == 532 else 0.0) for wl in range(380, 781, 1)},
            name='narrow-532',
        )
        graph.update(narrow_532)
        assert len(tm30_calls) == 2
        assert tm30_calls[1][1] is True
        assert len(plot_calls) == 1
        text_532 = _visible_placeholder_text(ax)
        assert '$R_f$=' in text_532 and 'CCT=' in text_532

        # 3. Out-of-range CCT narrowband (450 nm, CCT ~36490 K): gated before TM-30 call
        narrow_450 = make_spectrum(
            {wl: (1000.0 if wl == 450 else 0.0) for wl in range(380, 781, 5)},
            name='narrow-450',
        )
        graph.update(narrow_450)
        assert len(tm30_calls) == 2
        assert len(plot_calls) == 1
        text_450 = _visible_placeholder_text(ax)
        assert '$R_f$=n/a' in text_450 and 'CCT=' in text_450

        # 4. All-zero spectrum: gated on intensity before XYZ/CCT/TM-30 without warnings
        zeros = make_spectrum({wl: 0.0 for wl in range(380, 781, 5)}, name='zeros')
        graph.update(zeros)
        assert len(tm30_calls) == 2
        assert len(plot_calls) == 1
        text_zero = _visible_placeholder_text(ax)
        assert 'TM-30 unavailable' in text_zero and 'non-positive' in text_zero

        # 5. Empty spectrum: clears to placeholder without invoking TM-30
        graph.update(make_spectrum({}, name='empty'))
        assert len(tm30_calls) == 2
        assert _visible_placeholder_text(ax) == 'No data'

        # 6. Returning to a valid spectrum reuses cached CVG artists without re-plotting
        fl2 = _spectrum_from_illuminant('FL2', name='fl2')
        graph.update(fl2)
        assert len(tm30_calls) == 3
        assert len(plot_calls) == 1
        assert not graph._placeholder_text.get_visible()
        assert 'fl2' in ax.get_title()


def test_graph_tm3018_incremental_update_is_pixel_identical_and_reuses_artists(
    monkeypatch,
):
    plot_calls = []
    orig_plot = graphs_mod.plot_colour_vector_graphic

    def _spy_plot(spec_full, **kwargs):
        plot_calls.append(spec_full)
        return orig_plot(spec_full, **kwargs)

    monkeypatch.setattr(graphs_mod, 'plot_colour_vector_graphic', _spy_plot)

    fl2 = _spectrum_from_illuminant('FL2', name='fl2')
    d65 = _spectrum_from_illuminant('D65', name='d65')

    canvas_inc = make_canvas()
    agg_inc = FigureCanvasAgg(canvas_inc.figure)
    graph_inc = GraphTM3018(canvas_inc, spectrum=fl2)
    assert len(plot_calls) == 1

    ax_inc = canvas_inc.axis
    bg_img = ax_inc.images[0]
    lines_snapshot = list(ax_inc.lines)
    patches_snapshot = list(ax_inc.patches)
    texts_snapshot = list(ax_inc.texts)
    handles = graph_inc._cvg_handles
    assert handles is not None
    assert len(handles.arrows) == 16
    assert set(handles.corner_values) == {'R_f', 'R_g', 'CCT', 'D_uv'}

    # Incremental update to distinct spectrum D65 reuses exact artist objects
    graph_inc.update(d65)
    assert len(plot_calls) == 1
    assert ax_inc.images[0] is bg_img
    assert list(ax_inc.lines) == lines_snapshot
    assert list(ax_inc.patches) == patches_snapshot
    assert list(ax_inc.texts) == texts_snapshot
    assert 'd65' in ax_inc.get_title()

    # Fresh reference draw directly from D65 must produce byte-identical RGBA output
    canvas_ref = make_canvas()
    agg_ref = FigureCanvasAgg(canvas_ref.figure)
    GraphTM3018(canvas_ref, spectrum=d65)
    assert len(plot_calls) == 2

    agg_inc.draw()
    agg_ref.draw()
    assert np.array_equal(
        np.asarray(agg_inc.buffer_rgba()),
        np.asarray(agg_ref.buffer_rgba()),
    )


def test_graph_tm3018_caches_unchanged_spectrum_across_renames(monkeypatch):
    tm30_calls = []
    plot_calls = []
    orig_tm30 = graphs_mod.colour_fidelity_index_ANSIIESTM3018
    orig_plot = graphs_mod.plot_colour_vector_graphic

    def _spy_tm30(spd, additional_data=False):
        tm30_calls.append(additional_data)
        return orig_tm30(spd, additional_data)

    def _spy_plot(spec_full, **kwargs):
        plot_calls.append(spec_full)
        return orig_plot(spec_full, **kwargs)

    monkeypatch.setattr(graphs_mod, 'colour_fidelity_index_ANSIIESTM3018', _spy_tm30)
    monkeypatch.setattr(graphs_mod, 'plot_colour_vector_graphic', _spy_plot)

    fl2 = _spectrum_from_illuminant('FL2', name='initial-name')
    canvas = make_canvas()
    graph = GraphTM3018(canvas, spectrum=fl2)
    assert len(tm30_calls) == 1
    assert len(plot_calls) == 1
    assert 'initial-name' in canvas.axis.get_title()

    renamed = replace(fl2, name='renamed-lamp')
    graph.update(renamed)
    assert len(tm30_calls) == 1
    assert len(plot_calls) == 1
    assert 'renamed-lamp' in canvas.axis.get_title()


def test_graph_tm3018_upstream_resilience_fallbacks(monkeypatch):
    fl2 = _spectrum_from_illuminant('FL2', name='fl2')
    d65 = _spectrum_from_illuminant('D65', name='d65')
    narrow = make_spectrum(
        {wl: (1000.0 if wl == 450 else 0.0) for wl in range(380, 781, 5)},
        name='narrow',
    )

    # (a) Upstream plot changes artist layout (drop one arrow) -> graceful unmanaged fallback
    orig_plot = graphs_mod.plot_colour_vector_graphic
    drop_arrow_calls = []

    def _plot_missing_arrow(spec_full, **kwargs):
        drop_arrow_calls.append(spec_full)
        res = orig_plot(spec_full, **kwargs)
        arrows = [p for p in kwargs['axes'].patches if isinstance(p, FancyArrow)]
        arrows[-1].remove()
        return res

    monkeypatch.setattr(graphs_mod, 'plot_colour_vector_graphic', _plot_missing_arrow)
    c_drop = make_canvas()
    g_drop = GraphTM3018(c_drop, spectrum=fl2)
    assert g_drop._cvg_handles is None
    assert g_drop._unmanaged_cvg is True
    assert len(drop_arrow_calls) == 1

    g_drop.update(d65)
    assert len(drop_arrow_calls) == 2

    # Transitioning from unmanaged CVG to invalid clears unmanaged artists cleanly
    g_drop.update(narrow)
    assert g_drop._unmanaged_cvg is False
    assert not c_drop.axis.patches and not c_drop.axis.lines
    assert len(_visible_texts(c_drop.axis)) == 1

    # (b) Equal R_f/R_g still disambiguate corners, and format/attr drift falls back cleanly
    monkeypatch.setattr(graphs_mod, 'plot_colour_vector_graphic', orig_plot)
    orig_tm30 = graphs_mod.colour_fidelity_index_ANSIIESTM3018

    # D65 is a daylight reference (R_f=100, R_g=100), so both corner strings match initially
    c_eq = make_canvas()
    g_eq = GraphTM3018(c_eq, spectrum=d65)
    assert g_eq._cvg_handles is not None
    assert g_eq._cvg_handles.corner_values['R_f'].get_text() == '100'
    assert g_eq._cvg_handles.corner_values['R_g'].get_text() == '100'
    assert g_eq._cvg_handles.corner_values['R_f'] is not g_eq._cvg_handles.corner_values['R_g']

    # Updating to FL2 updates both corner annotations independently (R_f=70, R_g=86)
    g_eq.update(fl2)
    assert g_eq._cvg_handles.corner_values['R_f'].get_text() == '70'
    assert g_eq._cvg_handles.corner_values['R_g'].get_text() == '86'

    # Divergent corner format (e.g. '70.0' instead of '70') refuses handle matching cleanly
    real_spec = orig_tm30(fl2.to_spectral_distribution(), True)
    g_eq._cvg_handles.corner_values['R_f'].set_text('70.0')
    assert discover_tm30_cvg_handles(c_eq.axis, extract_tm30_cvg_data(real_spec)) is None

    # Hidden averages_test -> extract_tm30_cvg_data returns None cleanly
    proxy_missing_attr = SimpleNamespace(R_f=real_spec.R_f)
    assert extract_tm30_cvg_data(proxy_missing_attr) is None

    # Update error inside update_tm30_cvg_handles returns False cleanly
    broken_handles = replace(
        g_eq._cvg_handles,
        corner_values={'missing': g_eq._cvg_handles.corner_values['CCT']},
    )
    assert (
        update_tm30_cvg_handles(
            c_eq.axis,
            broken_handles,
            extract_tm30_cvg_data(real_spec),
            title='t',
            xlim=(-1.5, 1.5),
            ylim=(-1.5, 1.5),
        )
        is False
    )

    # (c) External ax.clear() invalidates handles and next update recovers seamlessly
    c_ext = make_canvas()
    g_ext = GraphTM3018(c_ext, spectrum=fl2)
    old_handles = g_ext._cvg_handles
    assert old_handles is not None
    c_ext.axis.clear()
    g_ext.update(d65)
    assert g_ext._cvg_handles is not None
    assert g_ext._cvg_handles is not old_handles
    assert len(c_ext.axis.patches) == 21
    g_ext.destroy()


def test_graph_tm3018_adversarial_spectra_produce_no_warnings_or_crashes():
    fl2 = _spectrum_from_illuminant('FL2', name='fl2')
    d65 = _spectrum_from_illuminant('D65', name='d65')

    adversarial_cases = [
        ('zeros', make_spectrum({wl: 0.0 for wl in range(380, 781, 5)}, name='zeros')),
        ('negatives', make_spectrum({wl: -10.0 for wl in range(380, 781, 5)}, name='neg')),
        (
            'neg-z',
            make_spectrum(
                {wl: (-500.0 if wl < 460 else 100.0) for wl in range(380, 781, 5)},
                name='neg-z',
            ),
        ),
        (
            'cancel-y',
            make_spectrum(
                {wl: (-100.0 if wl == 555 else 5.0) for wl in range(380, 781, 5)},
                name='cancel-y',
            ),
        ),
        (
            'nan',
            make_spectrum(
                {wl: (float('nan') if wl == 550 else 100.0) for wl in range(380, 781, 5)},
                name='nan',
            ),
        ),
        (
            'inf',
            make_spectrum(
                {wl: (float('inf') if wl == 550 else 100.0) for wl in range(380, 781, 5)},
                name='inf',
            ),
        ),
        ('uv-only', make_spectrum({wl: 100.0 for wl in range(250, 351, 5)}, name='uv')),
        ('ir-only', make_spectrum({wl: 100.0 for wl in range(850, 1001, 5)}, name='ir')),
        ('single-pt', make_spectrum({550: 100.0}, name='single')),
        ('odd-3nm', make_spectrum({400: 100.0, 403: 100.0, 406: 100.0}, name='odd3nm')),
        ('coarse-10nm', make_spectrum({wl: 100.0 for wl in range(380, 781, 10)}, name='c10nm')),
        (
            'spike-450',
            make_spectrum(
                {wl: (1000.0 if wl == 450 else 0.0) for wl in range(380, 781, 5)},
                name='s450',
            ),
        ),
        (
            'spike-660',
            make_spectrum(
                {wl: (1000.0 if wl == 660 else 0.0) for wl in range(380, 781, 5)},
                name='s660',
            ),
        ),
        (
            'spike-532',
            make_spectrum(
                {wl: (1000.0 if wl == 532 else 0.0) for wl in range(380, 781, 1)},
                name='s532',
            ),
        ),
        (
            'rb-dual',
            make_spectrum(
                {wl: (1000.0 if wl in (450, 620) else 0.0) for wl in range(380, 781, 5)},
                name='rb',
            ),
        ),
        (
            'extreme-bipole',
            make_spectrum(
                {
                    wl: (-1e6 if wl == 500 else 1e6 if wl == 550 else 100.0)
                    for wl in range(380, 781, 5)
                },
                name='bipole',
            ),
        ),
        ('empty', make_spectrum({}, name='empty')),
    ]

    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    ax = canvas.axis

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph = GraphTM3018(canvas, spectrum=fl2)
        agg.draw()

        for label, spec in adversarial_cases:
            graph.update(spec)
            agg.draw()
            vis_texts = _visible_texts(ax)
            assert len(vis_texts) == 1, f'unexpected visible texts for {label}'
            assert not any(im.get_visible() for im in ax.images), label

        # Recover cleanly back to a valid spectrum
        graph.update(d65)
        agg.draw()
        assert len(ax.images) == 1
        assert ax.images[0].get_visible() is True
        assert 'd65' in ax.get_title()
        graph.destroy()


def test_graph_tm3018_custom_references_and_incremental_updates(monkeypatch):
    from pathlib import Path  # pylint: disable=import-outside-toplevel
    from tobes_ui.graph_base import OptionApplyResult  # pylint: disable=import-outside-toplevel
    from tobes_ui.loader import Loader  # pylint: disable=import-outside-toplevel

    examples = Path(__file__).resolve().parent.parent / 'examples'
    candle, _ = Loader.load(str(examples / 'candle-330p.ohs'))
    halogen, _ = Loader.load(str(examples / 'halogen.json'))

    custom_calls = []
    orig_custom = graphs_mod.evaluate_tm30_custom
    monkeypatch.setattr(
        graphs_mod,
        'evaluate_tm30_custom',
        lambda spec, **kw: (custom_calls.append(kw), orig_custom(spec, **kw))[1],
    )

    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    ax = canvas.axis

    def _apply_ref(mode, illum='D65', bb_temp=2700):
        return graph.apply_options(
            'tm30_reference',
            {'ref_mode': mode, 'illuminant': illum, 'blackbody_temp': bb_temp},
        )

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph = GraphTM3018(canvas, spectrum=candle)
        agg.draw()
        assert 'Ref:' not in ax.get_title()
        assert not custom_calls
        orig_line_id = id(graph._cvg_handles.gamut_line)

        # Blackbody 2000 K updates CVG incrementally and shows Ref label
        assert _apply_ref('blackbody', bb_temp=2000) == OptionApplyResult(redraw=True)
        agg.draw()
        assert len(custom_calls) == 1
        assert id(graph._cvg_handles.gamut_line) == orig_line_id
        assert 'Ref: BB 2000 K' in ax.get_title()
        assert graph._cvg_handles.corner_values['R_f'].get_text() == '98'

        # Illuminant D65 renders candle even though Rf (~49.5) < 50
        assert _apply_ref('illuminant', illum='D65') == OptionApplyResult(redraw=True)
        agg.draw()
        assert len(custom_calls) == 2
        assert id(graph._cvg_handles.gamut_line) == orig_line_id
        assert 'Ref: D65' in ax.get_title()
        assert int(graph._cvg_handles.corner_values['R_f'].get_text()) < 55

        # History reference with nothing marked shows gray placeholder
        assert _apply_ref('history') == OptionApplyResult(redraw=True)
        assert len(custom_calls) == 2
        assert _visible_placeholder_text(ax) == 'No reference spectrum selected in History'
        assert _visible_texts(ax)[0].get_color() == 'gray'

        # Setting History reference evaluates and reuses CVG artists
        graph.update(candle, reference=make_spectrum(dict(halogen.spd), name='Ref Halogen'))
        agg.draw()
        assert len(custom_calls) == 3
        assert id(graph._cvg_handles.gamut_line) == orig_line_id
        assert 'Ref: Ref Halogen' in ax.get_title()

        # Renaming reference with identical SPD hits cache
        graph.update(candle, reference=make_spectrum(dict(halogen.spd), name='Renamed Ref'))
        agg.draw()
        assert len(custom_calls) == 3
        assert 'Ref: Renamed Ref' in ax.get_title()
        graph.destroy()


def test_tm30_ces_shared_reference_store_preserves_adapt():
    from tobes_ui.graph_ces import GraphCES  # pylint: disable=import-outside-toplevel
    from tobes_ui.graph_options import GraphOptionsStore  # pylint: disable=import-outside-toplevel
    from tobes_ui.types import GraphType  # pylint: disable=import-outside-toplevel

    # Shared GraphOptionsStore keeps CES adapt=False when TM-30 edits shared ref
    store = GraphOptionsStore()
    ces_ref_spec = next(s for s in GraphCES.OPTION_PANELS if s.key == 'tm30_reference')
    tm30_ref_spec = next(s for s in GraphTM3018.OPTION_PANELS if s.key == 'tm30_reference')
    store.set(
        GraphType.CES,
        ces_ref_spec,
        {'ref_mode': 'auto', 'illuminant': 'D65', 'blackbody_temp': 2700, 'adapt': False},
    )
    store.set(
        GraphType.TM30,
        tm30_ref_spec,
        {'ref_mode': 'blackbody', 'illuminant': 'A', 'blackbody_temp': 2000},
    )
    assert store.get(GraphType.CES, ces_ref_spec) == {
        'ref_mode': 'blackbody',
        'illuminant': 'A',
        'blackbody_temp': 2000,
        'adapt': False,
    }
