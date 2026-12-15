"""Unit tests for GraphTM3018 single-pass TM-30 specification computation."""

import tobes_ui.graphs as graphs_mod
from tobes_ui.graphs import GraphTM3018

from tests.test_graph_options import make_canvas, make_spectrum

# pylint: disable=missing-function-docstring,protected-access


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

    # 1. Valid broadband spectrum: computed once with True and plotted with same spec_full
    flat = make_spectrum({wl: 100.0 for wl in range(380, 781, 5)}, name='broadband')
    graph = GraphTM3018(canvas, spectrum=flat)
    assert len(tm30_calls) == 1
    assert tm30_calls[0][1] is True
    assert len(plot_calls) == 1
    assert plot_calls[0] is tm30_calls[0][2]
    assert 'broadband' in ax.get_title()

    # 2. Invalid narrowband spectrum (Rf < 50): computed once, shows red diagnostic
    narrow = make_spectrum(
        {wl: (1000.0 if wl == 450 else 0.0) for wl in range(380, 781, 5)},
        name='narrow',
    )
    graph.update(narrow)
    assert len(tm30_calls) == 2
    assert tm30_calls[1][1] is True
    assert len(plot_calls) == 1
    assert len(ax.texts) == 1
    assert '$R_f$=' in ax.texts[0].get_text() and 'CCT=' in ax.texts[0].get_text()

    # 3. All-zero spectrum (Rf=nan, CCT=nan): computed once, falls back cleanly
    zeros = make_spectrum({wl: 0.0 for wl in range(380, 781, 5)}, name='zeros')
    graph.update(zeros)
    assert len(tm30_calls) == 3
    assert tm30_calls[2][1] is True
    assert len(plot_calls) == 1
    assert '$R_f$=' in ax.texts[0].get_text() and 'CCT=' in ax.texts[0].get_text()

    # 4. Empty spectrum: clears to placeholder without invoking TM-30
    graph.update(make_spectrum({}, name='empty'))
    assert len(tm30_calls) == 3
    assert ax.texts[0].get_text() == 'No data'
