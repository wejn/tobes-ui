"""Unit tests for TM-30-18 CES01-CES99 colorimetry calculations."""

from pathlib import Path
from types import SimpleNamespace
import warnings

import colour
from matplotlib.backends.backend_agg import FigureCanvasAgg
import numpy as np
import pytest

from tobes_ui.ces import (
    CES_BAR_COLORS,
    CES_BLACKBODY_TEMP_LIMITS,
    CES_COUNT,
    CES_DEFAULT_BLACKBODY_TEMP,
    CES_DEFAULT_ILLUMINANT,
    CES_DEFAULT_REF_MODE,
    CES_ILLUMINANTS,
    CES_LABELS,
    CES_REF_MODES,
    CESEval,
    CESMetrics,
    clamp_ces_blackbody_temp,
    evaluate_ces,
    evaluate_tm30_custom,
    format_tm30_reference_label,
)
from tobes_ui.graph_base import OptionApplyResult
from tobes_ui.graph_ces import GraphCES
from tobes_ui.graph_options import GraphOptionsStore
from tobes_ui.loader import Loader
from tobes_ui.tm30_cvg import extract_tm30_cvg_data
from tobes_ui.types import GraphType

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


def test_ces_constants_match_99_samples():
    assert CES_COUNT == 99
    assert len(CES_LABELS) == 99
    assert CES_LABELS[0] == 'CES01'
    assert CES_LABELS[-1] == 'CES99'
    assert len(CES_BAR_COLORS) == 99


def test_evaluate_ces_computes_metrics_and_srgb_pairs_on_real_spectra():
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        d65_eval = evaluate_ces(_spectrum_from_illuminant('D65', name='D65'))
        fl2_eval = evaluate_ces(_spectrum_from_illuminant('FL2', name='FL2'))
        halogen_spec, _ = Loader.load(str(EXAMPLES_DIR / 'halogen.json'))
        hal_eval = evaluate_ces(halogen_spec)
        lcd_spec, _ = Loader.load(str(EXAMPLES_DIR / 'lcd-screen.json'))
        lcd_eval = evaluate_ces(lcd_spec)

    for ev in (d65_eval, fl2_eval, hal_eval, lcd_eval):
        assert ev.error is None and ev.metrics is not None
        m = ev.metrics
        assert len(m.r_values) == CES_COUNT
        assert len(m.delta_e) == CES_COUNT
        assert len(m.hue_bins) == CES_COUNT
        assert set(m.hue_bins) == set(range(1, 17))
        assert m.ref_srgb.shape == (CES_COUNT, 3)
        assert m.test_srgb.shape == (CES_COUNT, 3)
        assert m.ref_srgb.flags.writeable is False
        assert m.test_srgb.flags.writeable is False
        assert np.all((m.ref_srgb >= 0.0) & (m.ref_srgb <= 1.0))
        assert np.all((m.test_srgb >= 0.0) & (m.test_srgb <= 1.0))
        assert all(np.isfinite(m.r_values))
        assert all(np.isfinite(m.delta_e))

    d65 = d65_eval.metrics
    assert d65 is not None
    assert d65.rf > 99.5
    assert d65.rg == pytest.approx(100.0, abs=0.5)
    assert np.max(np.abs(d65.ref_srgb - d65.test_srgb)) < 0.02

    fl2 = fl2_eval.metrics
    assert fl2 is not None
    assert max(fl2.delta_e) > 5.0
    assert np.max(np.abs(fl2.ref_srgb - fl2.test_srgb)) > 0.05

    lcd = lcd_eval.metrics
    assert lcd is not None
    assert max(lcd.delta_e) > 5.0
    assert np.max(np.abs(lcd.ref_srgb - lcd.test_srgb)) > 0.05


def test_evaluate_ces_handles_adversarial_inputs_without_warnings():
    invalid_cases = [
        make_spectrum({}, name='empty'),
        make_spectrum({550: 100.0}, name='single'),
        make_spectrum({200: 1.0, 250: 2.0, 300: 1.0}, name='uv-only'),
        make_spectrum({wl: 0.0 for wl in range(380, 781, 5)}, name='all-zero'),
        make_spectrum({wl: -5.0 for wl in range(380, 781, 5)}, name='negative'),
        make_spectrum({400: 1.0, 500: float('nan'), 600: 1.0}, name='nan'),
        make_spectrum({400: 1.0, 500: float('inf'), 600: 1.0}, name='inf'),
        make_spectrum(
            {wl: (1000.0 if wl == 450 else 0.0) for wl in range(380, 781, 5)},
            name='narrow-450-high-cct',
        ),
    ]
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        for spec in invalid_cases:
            res = evaluate_ces(spec)
            assert res.metrics is None
            assert res.error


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


def test_graph_ces_swatches_bars_switch_reuse_and_caching(monkeypatch):
    eval_calls = []
    orig_eval = evaluate_ces

    def _spy_eval(spec, **kwargs):
        res = orig_eval(spec, **kwargs)
        eval_calls.append(res)
        return res

    monkeypatch.setattr('tobes_ui.graph_ces.evaluate_ces', _spy_eval)

    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    ax = canvas.axis
    fl2 = _spectrum_from_illuminant('FL2', name='FL2 Lamp')

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph = GraphCES(canvas, spectrum=fl2)
        agg.draw()
        assert len(eval_calls) == 1
        assert graph._artists.swatches.ref_polys.get_visible()
        assert not graph._artists.bars.bars[0].get_visible()
        assert 'FL2 Lamp' in ax.get_title()
        assert all(
            tok in graph._artists.subtitle_text.get_text()
            for tok in ('CCT:', 'Duv:', 'Rf:', 'Rg:')
        )

        ref_poly_id = id(graph._artists.swatches.ref_polys)
        bar_ids = [id(rect) for rect in graph._artists.bars.bars]

        # Identical series reuses cached evaluation and existing artists
        fl2_clone = make_spectrum(dict(fl2.spd), name='FL2 Clone')
        graph.update(fl2_clone)
        assert len(eval_calls) == 1
        assert id(graph._artists.swatches.ref_polys) == ref_poly_id
        assert 'FL2 Clone' in ax.get_title()

        # No-op option apply does not request redraw
        assert graph.apply_options('ces', {'mode': 'swatches'}) == OptionApplyResult(redraw=False)

        # Switching to fidelity bars re-renders cached metrics without recomputing
        assert graph.apply_options('ces', {'mode': 'bars'}) == OptionApplyResult(redraw=True)
        agg.draw()
        assert len(eval_calls) == 1
        assert not graph._artists.swatches.ref_polys.get_visible()
        assert len(graph._artists.bars.bars) == CES_COUNT
        assert [id(rect) for rect in graph._artists.bars.bars] == bar_ids
        assert all(rect.get_visible() for rect in graph._artists.bars.bars)
        for color_hex, rect in zip(CES_BAR_COLORS, graph._artists.bars.bars):
            assert rect.get_facecolor()[:3] == pytest.approx(_hex_to_rgb01(color_hex), abs=1e-2)
        assert ax.get_xticklabels()[0].get_text() == 'CES01'
        assert ax.get_xticklabels()[-1].get_text() == 'CES97'
        assert list(graph._artists.bars.rf_mean_line.get_ydata()) == pytest.approx(
            [eval_calls[0].metrics.rf, eval_calls[0].metrics.rf]
        )

        # Switching back to swatches also avoids recomputation
        assert graph.apply_options('ces', {'mode': 'swatches'}) == OptionApplyResult(redraw=True)
        agg.draw()
        assert len(eval_calls) == 1
        assert graph._artists.swatches.ref_polys.get_visible()
        assert not graph._artists.bars.bars[0].get_visible()
        graph.destroy()


def test_graph_ces_negative_rs_expands_bar_ylim_downward(monkeypatch):
    r_vals = tuple(-18.0 if i == 4 else 85.0 for i in range(CES_COUNT))
    srgb = np.full((CES_COUNT, 3), 0.5, dtype=np.float64)
    srgb.flags.writeable = False
    synth_metrics = CESMetrics(
        cct=4000.0,
        duv=0.0,
        rf=84.0,
        rg=100.0,
        r_values=r_vals,
        delta_e=tuple(1.0 for _ in range(CES_COUNT)),
        hue_bins=tuple((i % 16) + 1 for i in range(CES_COUNT)),
        ref_srgb=srgb,
        test_srgb=srgb,
    )
    monkeypatch.setattr(
        'tobes_ui.graph_ces.evaluate_ces',
        lambda _spec, **_kw: CESEval(metrics=synth_metrics),
    )

    canvas = make_canvas()
    graph = GraphCES(
        canvas,
        spectrum=make_spectrum({400: 1.0, 550: 1.0, 700: 1.0}, name='synth'),
        options={'ces': {'mode': 'bars'}},
    )
    FigureCanvasAgg(canvas.figure).draw()
    assert canvas.axis.get_ylim()[0] < -18.0
    assert graph._artists.bars.bars[4].get_height() == pytest.approx(-18.0)
    graph.destroy()


def test_graph_ces_placeholders_recovery_and_hover_cursor():
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    ax = canvas.axis
    fl2 = _spectrum_from_illuminant('FL2', name='FL2')

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph = GraphCES(canvas, spectrum=fl2)
        agg.draw()

        # Swatch hover cursor (top-left cell = CES01)
        assert graph.on_motion(SimpleNamespace(inaxes=ax, xdata=0.5, ydata=8.5)) is True
        assert graph._cursor._annot.get_visible()
        swatch_txt = graph._cursor._annot.get_text()
        assert 'CES01' in swatch_txt and 'Hue bin' in swatch_txt and 'ΔE:' in swatch_txt

        # Out-of-bounds swatch hover hides cursor
        assert graph.on_motion(SimpleNamespace(inaxes=ax, xdata=11.1, ydata=8.5)) is True
        assert not graph._cursor._annot.get_visible()

        # Placeholders and recovery in swatches mode
        graph.update(None)
        assert not graph._artists.swatches.ref_polys.get_visible()
        assert not graph._artists.bars.bars[0].get_visible()
        assert _visible_placeholder(ax) == 'No data'

        graph.update(make_spectrum({250: 1.0, 260: 2.0}, name='uv'))
        assert _visible_placeholder(ax)
        assert '380-780 nm' in _visible_placeholder(ax)

        graph.update(fl2)
        agg.draw()
        assert graph._artists.swatches.ref_polys.get_visible()

        # Bar mode hover cursor
        graph.apply_options('ces', {'mode': 'bars'})
        agg.draw()
        assert graph.on_motion(SimpleNamespace(inaxes=ax, xdata=10.0, ydata=50.0)) is True
        assert graph._cursor._annot.get_visible()
        bar_txt = graph._cursor._annot.get_text()
        assert 'CES10' in bar_txt and 'Rf:' in bar_txt and 'ΔE:' in bar_txt

        assert graph.on_motion(SimpleNamespace(inaxes=ax, xdata=0.2, ydata=50.0)) is True
        assert not graph._cursor._annot.get_visible()

        graph.on_motion(SimpleNamespace(inaxes=ax, xdata=1.0, ydata=50.0))
        assert graph._cursor._annot.get_visible()
        assert graph.on_leave() is True
        assert not graph._cursor._annot.get_visible()

        # Recovery in bars mode after placeholder
        graph.update(None)
        assert _visible_placeholder(ax) == 'No data'
        graph.update(fl2)
        agg.draw()
        assert all(rect.get_visible() for rect in graph._artists.bars.bars)

        graph.destroy()
        assert graph._artists is None
        assert graph._last_metrics is None
        assert graph._ces_cache is None


def test_graph_ces_options_store_round_trip():
    from tobes_ui.graph_options import (  # pylint: disable=import-outside-toplevel
        build_tm30_reference_option_spec,
    )

    _disp_spec, view_spec, ref_spec = GraphCES.OPTION_PANELS
    tm30_ref_spec = build_tm30_reference_option_spec(show_adapt_toggle=False)
    store = GraphOptionsStore()
    assert ref_spec.key == 'tm30_reference' and ref_spec.shared is True
    assert store.get(GraphType.CES, view_spec) == {'mode': 'swatches'}
    assert store.get(GraphType.CES, ref_spec) == {
        'ref_mode': 'auto',
        'illuminant': 'D65',
        'blackbody_temp': 2700,
        'adapt': True,
    }

    changed, effective = store.set(GraphType.CES, view_spec, {'mode': 'bars'})
    assert changed is True and effective == {'mode': 'bars'}
    ref_changed, ref_eff = store.set(
        GraphType.CES,
        ref_spec,
        {
            'ref_mode': 'illuminant',
            'illuminant': 'D50',
            'blackbody_temp': 2000,
            'adapt': False,
        },
    )
    assert ref_changed is True
    assert ref_eff == {
        'ref_mode': 'illuminant',
        'illuminant': 'D50',
        'blackbody_temp': 2000,
        'adapt': False,
    }
    # Updating shared ref via TM-30 spec (without adapt toggle) preserves CES adapt=False
    store.set(
        GraphType.TM30,
        tm30_ref_spec,
        {'ref_mode': 'blackbody', 'illuminant': 'D50', 'blackbody_temp': 3000},
    )

    payload = store.to_dict()
    assert payload == {
        'shared': {
            'tm30_reference': {
                'ref_mode': 'blackbody',
                'illuminant': 'D50',
                'blackbody_temp': 3000,
                'adapt': False,
            }
        },
        'per_graph': {'CES': {'ces': {'mode': 'bars'}}},
    }

    restored = GraphOptionsStore()
    restored.load_dict(payload)
    assert restored.get(GraphType.CES, view_spec) == {'mode': 'bars'}
    assert restored.get(GraphType.CES, ref_spec) == {
        'ref_mode': 'blackbody',
        'illuminant': 'D50',
        'blackbody_temp': 3000,
        'adapt': False,
    }


def test_evaluate_ces_custom_illuminant_and_adaptation():
    assert CES_REF_MODES == ('auto', 'history', 'illuminant', 'blackbody')
    assert CES_DEFAULT_REF_MODE == 'auto'
    assert CES_DEFAULT_ILLUMINANT == 'D65'
    assert 'D65' in CES_ILLUMINANTS and 'A' in CES_ILLUMINANTS and 'FL11' in CES_ILLUMINANTS

    d65 = _spectrum_from_illuminant('D65', name='D65')
    halogen_spec, _ = Loader.load(str(EXAMPLES_DIR / 'halogen.json'))

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        for adapt in (True, False):
            ev = evaluate_ces(
                d65,
                ref_mode='illuminant',
                ref_illuminant='D65',
                adapt=adapt,
            )
            assert ev.error is None and ev.metrics is not None
            assert ev.metrics.rf == pytest.approx(100.0, abs=1e-2)
            assert ev.metrics.rg == pytest.approx(100.0, abs=0.2)
            assert max(ev.metrics.delta_e) < 0.05
            assert np.max(np.abs(ev.metrics.ref_srgb - ev.metrics.test_srgb)) < 0.01

        hal_adapted = evaluate_ces(
            halogen_spec,
            ref_mode='illuminant',
            ref_illuminant='D65',
            adapt=True,
        )
        hal_unadapted = evaluate_ces(
            halogen_spec,
            ref_mode='illuminant',
            ref_illuminant='D65',
            adapt=False,
        )

    assert hal_adapted.error is None and hal_adapted.metrics is not None
    assert hal_unadapted.error is None and hal_unadapted.metrics is not None
    assert hal_adapted.metrics.rf > 50.0
    assert hal_unadapted.metrics.rf < hal_adapted.metrics.rf - 30.0
    assert (
        np.max(np.abs(hal_unadapted.metrics.ref_srgb - hal_unadapted.metrics.test_srgb))
        > 0.3
    )


def test_evaluate_ces_history_reference_and_errors():
    fl2 = _spectrum_from_illuminant('FL2', name='FL2')
    halogen_spec, _ = Loader.load(str(EXAMPLES_DIR / 'halogen.json'))
    lcd_spec, _ = Loader.load(str(EXAMPLES_DIR / 'lcd-screen.json'))

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        self_ev = evaluate_ces(fl2, ref_mode='history', ref_spectrum=fl2)
        assert self_ev.error is None and self_ev.metrics is not None
        assert self_ev.metrics.rf == pytest.approx(100.0, abs=1e-3)
        assert self_ev.metrics.rg == pytest.approx(100.0, abs=1e-6)
        assert max(self_ev.metrics.delta_e) < 1e-6
        assert np.max(np.abs(self_ev.metrics.ref_srgb - self_ev.metrics.test_srgb)) < 1e-6

        for adapt in (True, False):
            pair = evaluate_ces(
                lcd_spec,
                ref_mode='history',
                ref_spectrum=halogen_spec,
                adapt=adapt,
            )
            assert pair.error is None and pair.metrics is not None
            assert len(pair.metrics.r_values) == CES_COUNT
            assert all(np.isfinite(pair.metrics.r_values))

        missing = evaluate_ces(fl2, ref_mode='history', ref_spectrum=None)
        assert missing.metrics is None and 'No reference spectrum' in missing.error

        empty_ref = evaluate_ces(fl2, ref_mode='history', ref_spectrum=make_spectrum({}))
        assert empty_ref.metrics is None and 'No reference spectrum' in empty_ref.error

        uv_ref = evaluate_ces(
            fl2,
            ref_mode='history',
            ref_spectrum=make_spectrum({200: 1.0, 260: 2.0}, name='uv-ref'),
        )
        assert uv_ref.metrics is None and '380-780 nm' in uv_ref.error

        bad_illum = evaluate_ces(fl2, ref_mode='illuminant', ref_illuminant='NOPE')
        assert bad_illum.metrics is None and 'Unsupported CES illuminant' in bad_illum.error

        bad_mode = evaluate_ces(fl2, ref_mode='bogus')
        assert bad_mode.metrics is None and 'Unsupported CES reference mode' in bad_mode.error


def test_graph_ces_reference_switching_and_history_cache(monkeypatch):
    eval_calls = []
    orig_eval = evaluate_ces
    monkeypatch.setattr(
        'tobes_ui.graph_ces.evaluate_ces',
        lambda spec, **kw: (eval_calls.append(kw), orig_eval(spec, **kw))[1],
    )

    canvas = make_canvas()
    agg, ax = FigureCanvasAgg(canvas.figure), canvas.axis
    fl2 = _spectrum_from_illuminant('FL2', name='FL2')
    halogen_spec, _ = Loader.load(str(EXAMPLES_DIR / 'halogen.json'))

    def _apply_ref(mode, illum='D65', bb_temp=2700, adapt=True):
        return graph.apply_options(
            'tm30_reference',
            {
                'ref_mode': mode,
                'illuminant': illum,
                'blackbody_temp': bb_temp,
                'adapt': adapt,
            },
        )

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph = GraphCES(canvas, spectrum=fl2)
        agg.draw()
        sub = graph._artists.subtitle_text
        assert len(eval_calls) == 1 and 'Ref:' not in sub.get_text()
        assert graph._artists.swatches.legend_text.get_text() == (
            'Top-left: Reference   |   Bottom-right: Test'
        )
        # No-op reference option apply does not redraw or recompute
        assert _apply_ref('auto') == OptionApplyResult(redraw=False)
        assert len(eval_calls) == 1

        # Built-in illuminant (adapted and unadapted)
        assert _apply_ref('illuminant', 'D65', 2700, True) == OptionApplyResult(redraw=True)
        agg.draw()
        assert len(eval_calls) == 2 and 'Ref: D65' in sub.get_text()
        assert 'Reference (D65)' in graph._artists.swatches.legend_text.get_text()

        assert _apply_ref('illuminant', 'D65', 2700, False) == OptionApplyResult(redraw=True)
        agg.draw()
        assert len(eval_calls) == 3 and 'Ref: D65 (unadapted)' in sub.get_text()
        assert 'Reference (D65 (unadapted))' in graph._artists.swatches.legend_text.get_text()

        # Blackbody 2000 K reference
        assert _apply_ref('blackbody', 'D65', 2000, True) == OptionApplyResult(redraw=True)
        agg.draw()
        assert len(eval_calls) == 4 and 'Ref: BB 2000 K' in sub.get_text()
        assert 'Reference (BB 2000 K)' in graph._artists.swatches.legend_text.get_text()

        # History reference with nothing marked shows gray placeholder without evaluating
        assert _apply_ref('history') == OptionApplyResult(redraw=True)
        assert len(eval_calls) == 4
        assert sub.get_text() == ''
        assert _visible_placeholder(ax) == 'No reference spectrum selected in History'
        assert (
            [t for t in ax.texts if t.get_visible() and t.get_zorder() >= 100][0].get_color()
            == 'gray'
        )

        # Setting History reference evaluates and updates title + swatch legend
        graph.update(fl2, reference=make_spectrum(dict(halogen_spec.spd), name='Studio Halogen'))
        agg.draw()
        assert len(eval_calls) == 5 and 'Ref: Studio Halogen' in sub.get_text()
        assert 'Reference (Studio Halogen)' in graph._artists.swatches.legend_text.get_text()

        # Renaming the reference spectrum with identical SPD hits cache
        graph.update(fl2, reference=make_spectrum(dict(halogen_spec.spd), name='Renamed Halogen'))
        agg.draw()
        assert len(eval_calls) == 5 and 'Ref: Renamed Halogen' in sub.get_text()

        # Switching view mode preserves the active reference label
        assert graph.apply_options('ces', {'mode': 'bars'}) == OptionApplyResult(redraw=True)
        agg.draw()
        assert len(eval_calls) == 5 and 'Ref: Renamed Halogen' in sub.get_text()
        assert ax.get_title()
        graph.destroy()


def test_clamp_blackbody_temp_and_reference_label_formatting():
    lo, hi = CES_BLACKBODY_TEMP_LIMITS
    assert clamp_ces_blackbody_temp(2000) == 2000
    assert clamp_ces_blackbody_temp(2000.6) == 2001
    assert clamp_ces_blackbody_temp(lo - 500) == lo
    assert clamp_ces_blackbody_temp(hi + 5000) == hi
    assert clamp_ces_blackbody_temp('bad') == CES_DEFAULT_BLACKBODY_TEMP
    assert clamp_ces_blackbody_temp(float('nan')) == CES_DEFAULT_BLACKBODY_TEMP

    assert format_tm30_reference_label('auto') is None
    assert format_tm30_reference_label('illuminant', illuminant='D50') == 'D50'
    assert (
        format_tm30_reference_label('illuminant', illuminant='D50', adapt=False)
        == 'D50 (unadapted)'
    )
    assert format_tm30_reference_label('blackbody', blackbody_temp=2000) == 'BB 2000 K'
    assert (
        format_tm30_reference_label('blackbody', blackbody_temp=2000, adapt=False)
        == 'BB 2000 K (unadapted)'
    )
    long_spec = make_spectrum({500: 1.0, 600: 1.0}, name='A' * 40)
    short_lbl = format_tm30_reference_label('history', ref_spectrum=long_spec)
    assert short_lbl is not None and len(short_lbl) == 28 and short_lbl.endswith('...')


def test_evaluate_ces_blackbody_and_tm30_custom_spec():
    candle_spec, _ = Loader.load(str(EXAMPLES_DIR / 'candle-330p.ohs'))
    halogen_spec, _ = Loader.load(str(EXAMPLES_DIR / 'halogen.json'))
    lcd_spec, _ = Loader.load(str(EXAMPLES_DIR / 'lcd-screen.json'))
    fl2 = _spectrum_from_illuminant('FL2', name='FL2')

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        c_2000 = evaluate_ces(candle_spec, ref_mode='blackbody', ref_blackbody_temp=2000)
        assert c_2000.error is None and c_2000.metrics is not None
        assert c_2000.metrics.rf > 95.0
        assert c_2000.metrics.rg == pytest.approx(98.0, abs=1.5)

        c_6500_ad = evaluate_ces(candle_spec, ref_mode='blackbody', ref_blackbody_temp=6500)
        c_6500_un = evaluate_ces(
            candle_spec, ref_mode='blackbody', ref_blackbody_temp=6500, adapt=False
        )
        assert c_6500_ad.error is None and c_6500_ad.metrics is not None
        assert c_6500_un.error is None and c_6500_un.metrics is not None
        assert c_6500_ad.metrics.rf < 60.0
        assert c_6500_un.metrics.rf < 5.0

        h_2600 = evaluate_ces(halogen_spec, ref_mode='blackbody', ref_blackbody_temp=2600)
        assert h_2600.error is None and h_2600.metrics is not None
        assert h_2600.metrics.rf > 98.0

        for spec, kwargs in (
            (candle_spec, {'ref_mode': 'blackbody', 'ref_blackbody_temp': 2000}),
            (fl2, {'ref_mode': 'illuminant', 'ref_illuminant': 'D65'}),
            (lcd_spec, {'ref_mode': 'history', 'ref_spectrum': halogen_spec}),
        ):
            tm30_spec, err = evaluate_tm30_custom(spec, **kwargs)
            assert err is None and tm30_spec is not None
            assert extract_tm30_cvg_data(tm30_spec) is not None

        assert evaluate_tm30_custom(fl2, ref_mode='history', ref_spectrum=None)[0] is None
        assert (
            evaluate_tm30_custom(fl2, ref_mode='illuminant', ref_illuminant='NOPE')[0] is None
        )
        uv_only = make_spectrum({200: 1.0, 260: 2.0}, name='uv')
        spec_uv, err_uv = evaluate_tm30_custom(
            uv_only, ref_mode='blackbody', ref_blackbody_temp=2000
        )
        assert spec_uv is None and err_uv is not None and 'TM-30 unavailable' in err_uv


def _caption_extents(agg, ax, sub):
    from matplotlib.text import Text  # pylint: disable=import-outside-toplevel

    renderer = agg.get_renderer()
    return (
        ax.get_figure().bbox,
        Text.get_window_extent(ax.title, renderer),
        Text.get_window_extent(sub, renderer),
    )


def test_graph_ces_caption_autofits_overflowing_line_independently():
    candle_spec, _ = Loader.load(str(EXAMPLES_DIR / 'candle-330p.ohs'))
    halogen_spec, _ = Loader.load(str(EXAMPLES_DIR / 'halogen.json'))
    long_ref = make_spectrum(
        dict(halogen_spec.spd), name='Very Long Reference Spectrum Name 12345'
    )

    for mode in ('bars', 'swatches'):
        canvas = make_canvas()
        fig = canvas.figure
        fig.set_size_inches(6.4, 4.8)
        fig.set_layout_engine('compressed')
        agg = FigureCanvasAgg(fig)
        ax = canvas.axis
        graph = GraphCES(
            canvas,
            spectrum=candle_spec,
            reference=long_ref,
            options={
                'ces': {'mode': mode},
                'tm30_reference': {'ref_mode': 'history', 'adapt': False},
            },
        )
        sub = graph._artists.subtitle_text

        for width_in in (6.4, 4.5):
            fig.set_size_inches(width_in, 4.8)
            agg.draw()
            fb, tb1, tb2 = _caption_extents(agg, ax, sub)
            assert sub.get_fontsize() < 12.0
            assert ax.title.get_fontsize() == pytest.approx(12.0)
            assert tb1.x0 >= fb.x0 and tb1.x1 <= fb.x1
            assert tb2.x0 >= fb.x0 and tb2.x1 <= fb.x1
            assert tb1.y1 <= fb.y1 and tb1.y0 > tb2.y1

        fig.set_size_inches(11.0, 4.8)
        agg.draw()
        assert sub.get_fontsize() == pytest.approx(12.0)

        # Long line 1 shrinks independently of shorter line 2
        long_spec = make_spectrum(dict(candle_spec.spd), name='L' + 'o' * 88 + 'ng')
        graph.apply_options('tm30_reference', {'ref_mode': 'auto', 'adapt': True})
        graph.update(long_spec)
        fig.set_size_inches(5.0, 4.8)
        agg.draw()
        fb, tb1, tb2 = _caption_extents(agg, ax, sub)
        assert ax.title.get_fontsize() < 12.0
        assert sub.get_fontsize() > ax.title.get_fontsize()
        assert tb1.x0 >= fb.x0 and tb1.x1 <= fb.x1
        assert tb2.x0 >= fb.x0 and tb2.x1 <= fb.x1

        # Placeholder clears subtitle and keeps title unclipped
        graph.update(None)
        agg.draw()
        assert sub.get_text() == ''
        fb, tb1, _ = _caption_extents(agg, ax, sub)
        assert tb1.x0 >= fb.x0 and tb1.x1 <= fb.x1 and tb1.y1 <= fb.y1
        graph.destroy()


def _make_synth_ces_metrics(
    ref_rgb: tuple[float, float, float],
    test_rgb: tuple[float, float, float],
) -> CESMetrics:
    ref_srgb = np.broadcast_to(np.array(ref_rgb, dtype=np.float64), (CES_COUNT, 3)).copy()
    test_srgb = np.broadcast_to(np.array(test_rgb, dtype=np.float64), (CES_COUNT, 3)).copy()
    ref_srgb.flags.writeable = False
    test_srgb.flags.writeable = False
    return CESMetrics(
        cct=4000.0,
        duv=0.0,
        rf=90.0,
        rg=100.0,
        r_values=tuple(90.0 for _ in range(CES_COUNT)),
        delta_e=tuple(1.0 for _ in range(CES_COUNT)),
        hue_bins=tuple((i % 16) + 1 for i in range(CES_COUNT)),
        ref_srgb=ref_srgb,
        test_srgb=test_srgb,
    )


def _tile_pixel_patch(ax, buf: np.ndarray, pos: tuple[float, float], radii: tuple[int, int]):
    cx, cy = ax.transData.transform(pos)
    px, py = int(round(cx)), buf.shape[0] - 1 - int(round(cy))
    dy, dx = radii
    return buf[py - dy : py + dy + 1, px - dx : px + dx + 1]


def _render_rgb_buffer(agg) -> np.ndarray:
    agg.draw()
    return np.asarray(agg.buffer_rgba())[:, :, :3].astype(float) / 255.0


def _assert_same_color_tiles(ax, buf: np.ndarray, color: tuple[float, float, float]) -> None:
    target = np.array(color)
    for row in range(GraphCES._GRID_ROWS):
        for col in range(GraphCES._GRID_COLS):
            patch = _tile_pixel_patch(ax, buf, (col + 0.5, (8 - row) + 0.5), (1, 1))
            assert np.max(np.abs(patch - target)) < 0.01


def _assert_contrasting_tiles(ax, buf: np.ndarray) -> None:
    for row in range(GraphCES._GRID_ROWS):
        for col in range(GraphCES._GRID_COLS):
            patch = _tile_pixel_patch(ax, buf, (col + 0.5, (8 - row) + 0.5), (1, 1))
            assert float(patch[:, :, 1].max()) < 0.005
            edge = _tile_pixel_patch(
                ax, buf, (col + 0.5, (8 - row) + GraphCES._CELL_PAD), (2, 0)
            )
            assert float(np.max(edge[:, :, 2] - edge[:, :, 1])) < 0.005


@pytest.mark.parametrize('dpi', [100, 138])
def test_graph_ces_swatches_have_no_diagonal_hairline_seam(monkeypatch, dpi):
    same_color = (0.1, 0.2, 0.3)
    metrics_box = [_make_synth_ces_metrics(same_color, same_color)]
    monkeypatch.setattr(
        'tobes_ui.graph_ces.evaluate_ces',
        lambda _spec, **_kw: CESEval(metrics=metrics_box[0]),
    )
    canvas = make_canvas()
    fig, ax = canvas.figure, canvas.axis
    fig.set_facecolor('white')
    fig.set_size_inches(8.3, 5.7)
    fig.set_dpi(dpi)
    ax.set_facecolor('white')
    agg = FigureCanvasAgg(fig)

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        graph = GraphCES(canvas, spectrum=make_spectrum({400: 1.0, 550: 1.0, 700: 1.0}, name='a'))
        swatches = graph._artists.swatches
        assert (
            swatches.ref_polys.get_zorder()
            < swatches.test_polys.get_zorder()
            < swatches.borders.get_zorder()
        )
        assert all(
            col.get_snap() is True
            for col in (swatches.ref_polys, swatches.test_polys, swatches.borders)
        )
        _assert_same_color_tiles(ax, _render_rgb_buffer(agg), same_color)

        metrics_box[0] = _make_synth_ces_metrics((0.0, 0.0, 0.8), (0.8, 0.0, 0.0))
        graph.update(make_spectrum({400: 1.0, 550: 2.0, 700: 1.0}, name='b'))
        _assert_contrasting_tiles(ax, _render_rgb_buffer(agg))
        graph.destroy()
