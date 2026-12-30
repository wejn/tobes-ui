"""Unit tests for CIE CRI R1-R15 colorimetry calculations and GraphCRI bar graph."""

from pathlib import Path
from types import SimpleNamespace
import warnings

import colour
from matplotlib.backends.backend_agg import FigureCanvasAgg
import numpy as np
import pytest

import tobes_ui.cri as cri_mod
from tobes_ui.cri import CRI_BAR_COLORS, CRI_LABELS, CRI_NAMES, evaluate_cri
from tobes_ui.graph_cri import GraphCRI
from tobes_ui.loader import Loader

from tests.test_graph_options import make_canvas, make_spectrum

# pylint: disable=missing-function-docstring,protected-access

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / 'examples'


def _spectrum_from_illuminant(key: str, *, name: str):
    sd = colour.SDS_ILLUMINANTS[key]
    spd = {
        int(round(wl)): float(val)
        for wl, val in zip(sd.wavelengths, sd.values)
        if 380 <= wl <= 780
    }
    return make_spectrum(spd, name=name)


def _visible_placeholder(axis) -> str:
    vis = [txt for txt in axis.texts if txt.get_visible() and txt.get_zorder() >= 100]
    assert len(vis) == 1
    return vis[0].get_text()


def _hex_to_rgb01(hex_color: str) -> tuple[float, float, float]:
    return (
        int(hex_color[1:3], 16) / 255.0,
        int(hex_color[3:5], 16) / 255.0,
        int(hex_color[5:7], 16) / 255.0,
    )


def test_evaluate_cri_computes_r1_to_r15_ra_re_and_cct_on_real_spectra():
    d65_eval = evaluate_cri(_spectrum_from_illuminant('D65', name='D65'))
    assert d65_eval.error is None and d65_eval.metrics is not None
    assert len(d65_eval.metrics.r_values) == 15
    assert d65_eval.metrics.cct == pytest.approx(6504.0, abs=15.0)
    assert d65_eval.metrics.ra == pytest.approx(float(np.mean(d65_eval.metrics.r_values[:8])))
    assert d65_eval.metrics.re == pytest.approx(float(np.mean(d65_eval.metrics.r_values)))
    assert d65_eval.metrics.ra > 99.5 and d65_eval.metrics.re > 99.5

    halogen_spec, _ = Loader.load(str(EXAMPLES_DIR / 'halogen.json'))
    hal = evaluate_cri(halogen_spec)
    assert hal.error is None and hal.metrics is not None
    assert 2550.0 < hal.metrics.cct < 2650.0
    assert hal.metrics.ra > 97.0 and hal.metrics.re > 97.0

    # LCD screen has strongly negative R9 pulling Re below Ra
    lcd_spec, _ = Loader.load(str(EXAMPLES_DIR / 'lcd-screen.json'))
    lcd = evaluate_cri(lcd_spec)
    assert lcd.error is None and lcd.metrics is not None
    assert len(lcd.metrics.r_values) == 15
    assert lcd.metrics.r_values[8] < 0.0  # R9
    assert lcd.metrics.re == pytest.approx(float(np.mean(lcd.metrics.r_values)))
    assert lcd.metrics.re < lcd.metrics.ra


def test_evaluate_cri_fallback_with_jis_tcs15_matches_cie2024(monkeypatch):
    fl2 = _spectrum_from_illuminant('FL2', name='FL2')
    baseline = evaluate_cri(fl2)
    assert baseline.error is None and baseline.metrics is not None

    orig_fn = cri_mod.colour_rendering_index

    def _no_cie2024(spd, additional_data=False, **kwargs):
        if 'method' in kwargs:
            raise TypeError("unexpected keyword argument 'method'")
        return orig_fn(spd, additional_data=additional_data)

    monkeypatch.setattr(cri_mod, 'colour_rendering_index', _no_cie2024)
    fallback = evaluate_cri(fl2)
    assert fallback.error is None and fallback.metrics is not None
    assert fallback.metrics.ra == pytest.approx(baseline.metrics.ra, abs=1e-6)
    assert fallback.metrics.re == pytest.approx(baseline.metrics.re, abs=1e-6)
    assert fallback.metrics.r_values == pytest.approx(baseline.metrics.r_values, abs=1e-6)


def test_evaluate_cri_handles_adversarial_inputs_without_warnings():
    invalid_cases = [
        make_spectrum({}, name='empty'),
        make_spectrum({550: 100.0}, name='single'),
        make_spectrum({200: 1.0, 250: 2.0, 300: 1.0}, name='uv-only'),
        make_spectrum({wl: 0.0 for wl in range(380, 781, 5)}, name='all-zero'),
        make_spectrum({wl: -5.0 for wl in range(380, 781, 5)}, name='negative'),
        make_spectrum({400: 1.0, 500: float('nan'), 600: 1.0}, name='nan'),
        make_spectrum({400: 1.0, 500: float('inf'), 600: 1.0}, name='inf'),
    ]
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        for spec in invalid_cases:
            res = evaluate_cri(spec)
            assert res.metrics is None
            assert res.error

        # Monochromatic spike returns finite R values without raising or warning
        mono = make_spectrum({wl: (100.0 if wl == 550 else 0.0) for wl in range(380, 781, 5)})
        mono_res = evaluate_cri(mono)
        assert mono_res.error is None and mono_res.metrics is not None
        assert all(np.isfinite(mono_res.metrics.r_values))


def test_graph_cri_rendering_artist_reuse_caching_and_negative_bounds(monkeypatch):
    eval_calls = []
    orig_eval = evaluate_cri

    def _spy_eval(spec, **kwargs):
        res = orig_eval(spec, **kwargs)
        eval_calls.append(res)
        return res

    monkeypatch.setattr('tobes_ui.graph_cri.evaluate_cri', _spy_eval)

    canvas = make_canvas()
    ax = canvas.axis
    d65 = _spectrum_from_illuminant('D65', name='Daylight')
    lcd_spec, _ = Loader.load(str(EXAMPLES_DIR / 'lcd-screen.json'))

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph = GraphCRI(canvas, spectrum=d65)
        FigureCanvasAgg(canvas.figure).draw()
        assert len(eval_calls) == 1
        assert len(graph._artists.bars) == 15
        assert [lbl.get_text() for lbl in ax.get_xticklabels()] == list(CRI_LABELS)

        bar_ids = [id(rect) for rect in graph._artists.bars]
        label_ids = [id(lbl) for lbl in graph._artists.value_labels]
        for color_hex, rect in zip(CRI_BAR_COLORS, graph._artists.bars):
            assert rect.get_visible()
            assert rect.get_facecolor()[:3] == pytest.approx(
                _hex_to_rgb01(color_hex), abs=1e-2
            )

        assert 'Daylight' in ax.get_title()
        assert all(key in ax.get_title() for key in ('CCT:', 'Ra:', 'Re:'))
        assert ax.get_ylim()[0] == 0.0

        # Identical series reuses cached evaluation and existing artists
        d65_clone = make_spectrum(dict(d65.spd), name='Daylight Clone')
        graph.update(d65_clone)
        assert len(eval_calls) == 1
        assert [id(rect) for rect in graph._artists.bars] == bar_ids
        assert 'Daylight Clone' in ax.get_title()

        # Negative R9 spectrum extends Y-axis downward and flips R9 label va='top'
        graph.update(lcd_spec)
        FigureCanvasAgg(canvas.figure).draw()
        assert len(eval_calls) == 2
        assert [id(rect) for rect in graph._artists.bars] == bar_ids
        assert [id(lbl) for lbl in graph._artists.value_labels] == label_ids
        assert ax.get_ylim()[0] < -50.0
        assert graph._artists.value_labels[8].get_va() == 'top'
        graph.destroy()


def test_graph_cri_placeholders_recovery_and_hover_cursor():
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    ax = canvas.axis
    d65 = _spectrum_from_illuminant('D65', name='Daylight')

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph = GraphCRI(canvas, spectrum=d65)
        agg.draw()
        bar_ids = [id(rect) for rect in graph._artists.bars]

        graph.update(None)
        assert not any(rect.get_visible() for rect in graph._artists.bars)
        assert _visible_placeholder(ax) == 'No data'

        graph.update(make_spectrum({250: 1.0, 260: 2.0}, name='uv'))
        assert not any(rect.get_visible() for rect in graph._artists.bars)
        assert '380-780 nm' in _visible_placeholder(ax)

        graph.update(d65)
        agg.draw()
        assert all(rect.get_visible() for rect in graph._artists.bars)
        assert ax.get_ylim()[0] == 0.0
        assert [id(rect) for rect in graph._artists.bars] == bar_ids

        moved = graph.on_motion(SimpleNamespace(inaxes=ax, xdata=8.2, ydata=50.0))
        assert moved is True
        assert graph._cursor._annot.get_visible()
        cursor_txt = graph._cursor._annot.get_text()
        assert 'R9:' in cursor_txt and CRI_NAMES[8] in cursor_txt

        assert graph.on_motion(SimpleNamespace(inaxes=ax, xdata=-1.5, ydata=50.0)) is True
        assert not graph._cursor._annot.get_visible()

        graph.on_motion(SimpleNamespace(inaxes=ax, xdata=0.1, ydata=50.0))
        assert graph._cursor._annot.get_visible()
        assert graph.on_leave() is True
        assert not graph._cursor._annot.get_visible()

        graph.destroy()
        assert graph._artists is None
        assert graph._last_metrics is None
