"""Synthetic combinatorial verification suite for Overlay Transform modes."""

from __future__ import annotations

from datetime import datetime
from itertools import product
import math
import tkinter as tk
from types import SimpleNamespace

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
import numpy as np
import pytest

from tobes_ui.app_settings import AppSettingsStore
from tobes_ui.graph_options import GraphOptionsStore
from tobes_ui.graph_overlay import GraphOverlay
from tobes_ui.new_plot import PlotGUI
from tobes_ui.reference_scaling import (
    VALID_REFERENCE_MODES,
    eval_window_at_wavelength,
    subtract_dark_series,
)
from tobes_ui.spectrometer import ExposureMode, ExposureStatus, Spectrum
from tobes_ui.types import GraphType

# pylint: disable=missing-function-docstring,protected-access,redefined-outer-name


def _trapezoid(ys: np.ndarray, xs: np.ndarray) -> float:
    if hasattr(np, 'trapezoid'):
        return float(np.trapezoid(ys, xs))
    return float(np.trapz(ys, xs))  # type: ignore[attr-defined]  # pylint: disable=no-member


def _r_true(wls: np.ndarray) -> np.ndarray:
    return 1000.0 * np.exp(-((wls - 550.0) / 150.0) ** 2) + 200.0


def _d_true(wls: np.ndarray) -> np.ndarray:
    return (
        50.0
        + 0.05 * (wls - 380.0)
        + 120.0 * np.exp(-((wls - 550.0) / 4.0) ** 2)
        + 3.0 * np.sin(wls * 0.7)
    )


def _t_filter(wls: np.ndarray) -> np.ndarray:
    pts_x = np.array([
        380.0, 440.0, 450.0, 460.0, 540.0, 550.0, 560.0,
        640.0, 650.0, 660.0, 715.0, 780.0,
    ])
    pts_y = np.array([
        0.80, 0.01, 0.01, 0.01, 0.50, 0.50, 0.50,
        2.00, 2.00, 2.00, 0.60, 0.60,
    ])
    return np.interp(wls, pts_x, pts_y)


def _synth_spectrum(  # pylint: disable=too-many-arguments
    name: str,
    wls_1nm: np.ndarray,
    vals_1nm: np.ndarray,
    *,
    wls_raw: np.ndarray | None = None,
    vals_raw: np.ndarray | None = None,
    time_ms: float = 10.0,
    y_axis: str = 'Counts',
    ts_sec: int = 1,
) -> Spectrum:
    spd = {int(round(w)): float(v) for w, v in zip(wls_1nm, vals_1nm)}
    wr = range(int(wls_1nm[0]), int(wls_1nm[-1]) + 1) if len(wls_1nm) else range(0, 0)
    return Spectrum(
        status=ExposureStatus.NORMAL,
        exposure=ExposureMode.MANUAL,
        time=time_ms,
        spd=spd,
        wavelength_range=wr,
        wavelengths_raw=[] if wls_raw is None else [float(x) for x in wls_raw],
        spd_raw=[] if vals_raw is None else [float(v) for v in vals_raw],
        ts=datetime(2026, 12, 29, 12, 0, ts_sec % 60),
        name=name,
        y_axis=y_axis,
        device='SyntheticSpec',
        meta={},
    )


def _wrap_item(uid: int, spec: Spectrum):
    return SimpleNamespace(uid=uid, spectrum=spec, live=False, file_name=f'{spec.name}.json')


def _make_agg_canvas() -> FigureCanvasAgg:
    fig = Figure(figsize=(8, 5), dpi=100)
    fig.add_subplot(111)
    return FigureCanvasAgg(fig)


def _hover_event(axis, x_pos: float):
    return SimpleNamespace(inaxes=axis, xdata=x_pos, ydata=0.5)


def _filter_with_blocked_band(wls: np.ndarray) -> np.ndarray:
    true_i = _r_true(wls) * _t_filter(wls)
    true_i = np.where((wls >= 720.0) & (wls <= 730.0), -3.0, true_i)
    return true_i + _d_true(wls)


def _ref_with_zero_trough(wls: np.ndarray) -> np.ndarray:
    rt = np.where((wls >= 400.0) & (wls <= 410.0), 0.0, _r_true(wls))
    return rt + _d_true(wls)


def _build_dark_variants(w1: np.ndarray, w_raw_ref: np.ndarray) -> list[Spectrum]:
    dark_1 = _d_true(w1)
    w1_part = np.arange(420, 741, dtype=float)
    w_raw_part = w_raw_ref[(w_raw_ref >= 420.0) & (w_raw_ref <= 740.0)]
    return [
        _synth_spectrum('dark', w1, dark_1, wls_raw=w_raw_ref, vals_raw=_d_true(w_raw_ref),
                        ts_sec=1),
        _synth_spectrum('dark_spd_only', w1, dark_1, ts_sec=2),
        _synth_spectrum('dark_partial', w1_part, _d_true(w1_part),
                        wls_raw=w_raw_part, vals_raw=_d_true(w_raw_part), ts_sec=3),
    ]


def _build_sample_variants(w1: np.ndarray, w_raw_ref: np.ndarray,
                           w_raw_smp: np.ndarray) -> list[Spectrum]:
    dark_1 = _d_true(w1)
    dark_r = _d_true(w_raw_ref)
    spike_1 = 2.0 * _r_true(w1) + dark_1
    spike_1[w1 == 550.0] += 5000.0
    spike_r = 2.0 * _r_true(w_raw_smp) + _d_true(w_raw_smp)
    spike_r[int(np.argmin(np.abs(w_raw_smp - 550.0)))] += 5000.0
    w1_sh = np.arange(420, 701, dtype=float)
    w_raw_sh = w_raw_smp[(w_raw_smp >= 420.0) & (w_raw_smp <= 700.0)]
    return [
        _synth_spectrum('ref', w1, _r_true(w1) + dark_1,
                        wls_raw=w_raw_ref, vals_raw=_r_true(w_raw_ref) + dark_r, ts_sec=4),
        _synth_spectrum('sample_filter', w1, _filter_with_blocked_band(w1),
                        wls_raw=w_raw_smp, vals_raw=_filter_with_blocked_band(w_raw_smp),
                        ts_sec=5),
        _synth_spectrum('sample_spike', w1, spike_1,
                        wls_raw=w_raw_smp, vals_raw=spike_r, ts_sec=6),
        _synth_spectrum('sample_shifted', w1_sh, 0.75 * _r_true(w1_sh) + _d_true(w1_sh),
                        wls_raw=w_raw_sh, vals_raw=0.75 * _r_true(w_raw_sh) + _d_true(w_raw_sh),
                        time_ms=25.0, y_axis='Irradiance', ts_sec=7),
        _synth_spectrum('ref_zero_trough', w1, _ref_with_zero_trough(w1),
                        wls_raw=w_raw_ref, vals_raw=_ref_with_zero_trough(w_raw_ref), ts_sec=8),
        _synth_spectrum('ref_equals_dark', w1, dark_1,
                        wls_raw=w_raw_ref, vals_raw=dark_r, ts_sec=9),
        _synth_spectrum('sample_all_neg', w1, dark_1 - 5.0,
                        wls_raw=w_raw_smp, vals_raw=_d_true(w_raw_smp) - 5.0, ts_sec=10),
    ]


def _build_synthetic_dataset() -> dict[str, SimpleNamespace]:
    w1 = np.arange(380, 781, dtype=float)
    w_raw_ref = np.sort(
        np.linspace(380.2, 779.8, 320) + 0.15 * np.sin(np.linspace(0, 12, 320))
    )
    w_raw_smp = np.sort(
        np.linspace(380.0, 780.0, 340) - 0.12 * np.cos(np.linspace(0, 10, 340))
    )
    specs = _build_dark_variants(w1, w_raw_ref) + _build_sample_variants(w1, w_raw_ref, w_raw_smp)
    return {spec.name: _wrap_item(idx + 1, spec) for idx, spec in enumerate(specs)}


@pytest.fixture(scope='module')
def synthetic_ds():
    return _build_synthetic_dataset()


def _make_overlay(  # pylint: disable=too-many-arguments
    canvas, current, additional, options, *, ref=None, dark=None,
) -> GraphOverlay:
    return GraphOverlay(
        canvas,
        current.spectrum,
        additional_items=additional,
        options=options,
        current_item=current,
        reference=ref,
        dark=dark,
    )


def _assert_transform_math(
    graph: GraphOverlay,
    spec: tuple[str, float, float],
    eff_pair: tuple,
    sample_uid: int,
) -> None:
    mode, m_wl, m_delta = spec
    smp_eff, ref_eff = eff_pair
    plotted = graph._plotted_series[sample_uid]
    if mode == 'ratio':
        assert np.allclose(plotted.values, smp_eff.values / ref_eff.values, atol=1e-9)
        assert graph._ratio_guide.get_visible()
        assert graph._ratio_guide.get_ydata()[0] == 1.0
    elif mode == 'absorbance':
        i550 = int(np.searchsorted(plotted.wavelengths, 550.0))
        exp550 = -math.log10(smp_eff.values[i550] / ref_eff.values[i550])
        assert plotted.values[i550] == pytest.approx(exp550, abs=1e-9)
        assert graph._ratio_guide.get_visible()
        assert graph._ratio_guide.get_ydata()[0] == 0.0
    elif mode == 'difference':
        assert np.allclose(plotted.values, smp_eff.values - ref_eff.values, atol=1e-9)
        assert graph._ratio_guide.get_visible()
        assert graph._ratio_guide.get_ydata()[0] == 0.0
    elif mode == 'match':
        if m_wl <= 780.0:
            got_w = eval_window_at_wavelength(plotted, m_wl, m_delta)
            ref_w = eval_window_at_wavelength(ref_eff, m_wl, m_delta)
            assert got_w == pytest.approx(ref_w, abs=1e-9)
            assert graph._match_guide.get_visible()
            assert graph._match_guide.get_xdata()[0] == m_wl
            assert graph._match_band.get_visible() is (m_delta > 0.0)
            if m_delta > 0.0:
                assert graph._match_band.get_x() == pytest.approx(m_wl - m_delta)
                assert graph._match_band.get_width() == pytest.approx(2.0 * m_delta)
        else:
            assert not graph._scaling_active
            assert not graph._match_guide.get_visible()
            assert not graph._match_band.get_visible()
    elif mode == 'peak':
        assert float(np.nanmax(plotted.values)) == pytest.approx(1.0, abs=1e-12)
        assert graph._ratio_guide.get_visible()
        assert graph._ratio_guide.get_ydata()[0] == 1.0
    elif mode == 'area':
        finite = np.isfinite(plotted.values)
        assert _trapezoid(plotted.values[finite], plotted.wavelengths[finite]) == pytest.approx(
            1.0, abs=1e-12
        )
        assert not graph._ratio_guide.get_visible()


@pytest.mark.parametrize(
    'dark_cfg',
    [
        (False, True, False),
        (True, True, False),
        (True, False, False),
        (True, True, True),
    ],
    ids=['none', 'hidden_sd', 'hidden_nosd', 'visible_sd'],
)
@pytest.mark.parametrize('ref_visible', [False, True])
@pytest.mark.parametrize(
    'mode_cfg',
    [
        ('none', 550.0, 0.0),
        ('ratio', 550.0, 0.0),
        ('absorbance', 550.0, 0.0),
        ('difference', 550.0, 0.0),
        ('match', 550.0, 0.0),
        ('match', 550.0, 0.5),
        ('match', 550.0, 5.0),
        ('match', 550.0, 20.0),
        ('match', 900.0, 5.0),
        ('peak', 550.0, 0.0),
        ('area', 550.0, 0.0),
    ],
)
def test_transform_closed_form_1nm_matrix(  # pylint: disable=too-many-locals
    synthetic_ds, dark_cfg, ref_visible, mode_cfg,
):
    use_dark, subtract_dark, show_dark = dark_cfg
    mode, m_wl, m_delta = mode_cfg
    dark = synthetic_ds['dark'] if use_dark else None
    ref, smp = synthetic_ds['ref'], synthetic_ds['sample_filter']
    additional = [synthetic_ds['sample_spike'], synthetic_ds['sample_shifted']]
    if ref_visible:
        additional.append(ref)
    if show_dark and dark is not None:
        additional.append(dark)

    opts = {
        'display': {'raw_data': False, 'subtract_dark': subtract_dark, 'show_legend': True},
        'reference_scale': {'mode': mode, 'wavelength': m_wl, 'delta': m_delta},
    }
    graph = _make_overlay(_make_agg_canvas(), smp, additional, opts, ref=ref, dark=dark)
    try:
        smp_eff, ref_eff = smp.spectrum.series(raw=False), ref.spectrum.series(raw=False)
        if dark is not None and subtract_dark:
            dk_s = dark.spectrum.series(raw=False)
            smp_eff = subtract_dark_series(smp_eff, dk_s)
            ref_eff = subtract_dark_series(ref_eff, dk_s)

        _assert_transform_math(graph, mode_cfg, (smp_eff, ref_eff), smp.uid)

        if show_dark and graph._legend is not None:
            assert any('[dark]' in t.get_text() for t in graph._legend.get_texts())
        if mode == 'absorbance' and ref_visible:
            ref_od = graph._plotted_series[ref.uid].values
            assert np.allclose(ref_od, 0.0, atol=1e-12)
            assert all(not math.copysign(1.0, float(v)) < 0 for v in ref_od)
        if mode == 'absorbance' and dark is not None and subtract_dark:
            i725 = int(np.searchsorted(graph._plotted_series[smp.uid].wavelengths, 725.0))
            assert math.isnan(graph._plotted_series[smp.uid].values[i725])
    finally:
        graph.destroy()


def test_transform_raw_grid_ratio_and_area_accuracy(synthetic_ds):
    dark, ref, smp = synthetic_ds['dark'], synthetic_ds['ref'], synthetic_ds['sample_filter']
    opts = {
        'display': {'raw_data': True, 'subtract_dark': True},
        'reference_scale': {'mode': 'ratio', 'wavelength': 550.0, 'delta': 0.0},
    }
    graph = _make_overlay(_make_agg_canvas(), smp, [ref], opts, ref=ref, dark=dark)
    try:
        ps = graph._plotted_series[smp.uid]
        for lo, hi, expected in ((451.0, 459.0, 0.01), (541.0, 559.0, 0.50), (641.0, 659.0, 2.00)):
            mask = (ps.wavelengths >= lo) & (ps.wavelengths <= hi)
            assert np.allclose(ps.values[mask], expected, atol=5e-3)

        graph.apply_options('reference_scale', {'mode': 'area', 'wavelength': 550.0, 'delta': 0.0})
        pa = graph._plotted_series[smp.uid]
        finite = np.isfinite(pa.values)
        assert _trapezoid(pa.values[finite], pa.wavelengths[finite]) == pytest.approx(
            1.0, abs=1e-12
        )
    finally:
        graph.destroy()


def test_transform_match_window_suppresses_spike(synthetic_ds):
    canvas = _make_agg_canvas()
    dark, ref, spike = synthetic_ds['dark'], synthetic_ds['ref'], synthetic_ds['sample_spike']
    ref_500 = 1000.0 * math.exp(-((500.0 - 550.0) / 150.0) ** 2) + 200.0
    errors = {}
    for delta in (0.0, 20.0):
        opts = {
            'display': {'raw_data': False, 'subtract_dark': True},
            'reference_scale': {'mode': 'match', 'wavelength': 550.0, 'delta': delta},
        }
        graph = _make_overlay(canvas, spike, [ref], opts, ref=ref, dark=dark)
        try:
            sp = graph._plotted_series[spike.uid]
            errors[delta] = abs(float(np.interp(500.0, sp.wavelengths, sp.values)) - ref_500) / (
                ref_500
            )
        finally:
            graph.destroy()
    assert errors[0.0] > 0.5
    assert errors[20.0] < 0.15


def test_transform_adversarial_dark_and_reference_edge_cases(synthetic_ds):
    canvas = _make_agg_canvas()
    cases = [
        (synthetic_ds['dark'], synthetic_ds['ref'], synthetic_ds['dark']),
        (synthetic_ds['sample_filter'], synthetic_ds['ref_zero_trough'], synthetic_ds['dark']),
        (synthetic_ds['sample_filter'], synthetic_ds['ref_equals_dark'], synthetic_ds['dark']),
        (synthetic_ds['sample_filter'], synthetic_ds['ref'], synthetic_ds['dark_spd_only']),
        (synthetic_ds['sample_filter'], synthetic_ds['ref'], synthetic_ds['dark_partial']),
        (synthetic_ds['sample_all_neg'], synthetic_ds['ref'], synthetic_ds['dark']),
    ]
    for (cur, ref, dark), use_raw, mode, y_scale in product(
        cases, (False, True), VALID_REFERENCE_MODES, ('linear', 'log')
    ):
        opts = {
            'display': {'raw_data': use_raw, 'subtract_dark': True, 'show_legend': True},
            'reference_scale': {'mode': mode, 'wavelength': 550.0, 'delta': 5.0},
            'y_axis': {'mode': 'auto', 'scale': y_scale, 'include_ref': True},
        }
        g = _make_overlay(
            canvas, cur, [synthetic_ds['sample_filter'], ref],
            opts, ref=ref, dark=dark,
        )
        try:
            xl, yl = g._axis.get_xlim(), g._axis.get_ylim()
            assert all(math.isfinite(v) for v in (*xl, *yl))
            assert xl[0] < xl[1] and yl[0] < yl[1]
            if y_scale == 'log':
                assert g._axis.get_yscale() == 'symlog'
        finally:
            g.destroy()


def test_transform_axes_overlays_and_canvas_draw(synthetic_ds):
    canvas = _make_agg_canvas()
    for mode, y_scale in product(VALID_REFERENCE_MODES, ('linear', 'log')):
        opts = {
            'display': {'raw_data': False, 'subtract_dark': True, 'show_legend': True},
            'reference_scale': {'mode': mode, 'wavelength': 550.0, 'delta': 5.0},
            'x_axis': {'mode': 'auto', 'include_ref': True},
            'y_axis': {'mode': 'global', 'scale': y_scale, 'include_ref': True},
            'overlays': {
                'blackbody': True,
                'blackbody_temp': 5000,
                'photopic': True,
                'spectrum_bands': True,
            },
        }
        g = _make_overlay(
            canvas,
            synthetic_ds['sample_filter'],
            [synthetic_ds['sample_spike'], synthetic_ds['sample_all_neg']],
            opts,
            ref=synthetic_ds['ref'],
            dark=synthetic_ds['dark'],
        )
        try:
            canvas.draw()
            assert all(math.isfinite(v) for v in (*g._axis.get_xlim(), *g._axis.get_ylim()))
            for pkey in g._overlay_layer._pool.keys():
                if 'blackbody' in str(pkey):
                    bby = g._overlay_layer._pool.get(pkey).artist.get_ydata()
                    assert len(bby) == 0 or np.all(np.isfinite(bby))
        finally:
            g.destroy()


def test_transform_cursor_readouts_and_blocked_band_visibility(synthetic_ds):
    canvas = _make_agg_canvas()
    ref, smp, dark = synthetic_ds['ref'], synthetic_ds['sample_filter'], synthetic_ds['dark']
    for mode, ref_vis in product(('absorbance', 'difference'), (False, True)):
        opts = {
            'display': {'raw_data': False, 'subtract_dark': True},
            'reference_scale': {'mode': mode, 'wavelength': 550.0, 'delta': 5.0},
        }
        g = _make_overlay(canvas, smp, [ref] if ref_vis else [], opts, ref=ref, dark=dark)
        try:
            g.on_motion(_hover_event(g._axis, 450.0))
            t450 = g._cursor._annot.get_text()
            g.on_motion(_hover_event(g._axis, 550.0))
            t550 = g._cursor._annot.get_text()
            g.on_motion(_hover_event(g._axis, 650.0))
            t650 = g._cursor._annot.get_text()
            g.on_motion(_hover_event(g._axis, 725.0))
            if mode == 'absorbance':
                assert '1.0%T' in t450 and '50.0%T' in t550 and '200.0%T' in t650
                assert g._cursor.visible is ref_vis
                if ref_vis:
                    assert 'n/a' in g._cursor._annot.get_text()
            else:
                assert '-99.0%' in t450 and '-50.0%' in t550 and '+100.0%' in t650
                assert '-100.7%' in g._cursor._annot.get_text()
        finally:
            g.destroy()


def _setup_live_tk_gui(root, synthetic_ds, tmp_path):
    settings_store = AppSettingsStore(path=str(tmp_path / 'settings.json'))
    opts_path = str(tmp_path / 'graph_options.json')
    store = GraphOptionsStore(path=opts_path)
    gui = PlotGUI(root, None, settings_store=settings_store, graph_options_store=store)
    gui._state.add_loaded_many([
        ('json:dark.json', synthetic_ds['dark'].spectrum),
        ('json:ref.json', synthetic_ds['ref'].spectrum),
        ('json:sample_filter.json', synthetic_ds['sample_filter'].spectrum),
        ('json:sample_spike.json', synthetic_ds['sample_spike'].spectrum),
    ])
    dark_e, ref_e, smp_e, spk_e = gui._state.history
    gui.action_dark_change([dark_e.uid], 'set')
    gui.action_reference_change([ref_e.uid], 'set')
    gui.action_select([smp_e.uid])
    for entry in (ref_e, smp_e, spk_e):
        gui.action_visibility_change([entry.uid], 'set')
    gui.action_set_graph_type(GraphType.OVERLAY)
    root.update_idletasks()
    gui._redraw_graph()
    return gui, store, opts_path, dark_e


def _assert_transform_persisted(gui, store, opts_path, root):
    rs_panel = gui._graph_options._controls['reference_scale']
    rs_panel._mode.set('match')
    rs_panel._wavelength_spinbox.set(550)
    rs_panel._delta_spinbox.set(7.5)
    rs_panel._change_cb()
    root.update_idletasks()
    store.save()

    rs_spec = next(
        spec for spec in GraphOverlay.OPTION_PANELS if spec.key == 'reference_scale'
    )
    reloaded = GraphOptionsStore(path=opts_path)
    reloaded.load()
    assert reloaded.get(GraphType.OVERLAY, rs_spec) == {
        'mode': 'match',
        'wavelength': 550,
        'delta': 7.5,
    }


def test_transform_live_tk_plot_gui_sweep(synthetic_ds, tmp_path):
    root = tk.Tk()
    root.withdraw()
    try:
        gui, store, opts_path, dark_e = _setup_live_tk_gui(root, synthetic_ds, tmp_path)
        controls = gui._graph_options._controls
        rs_panel = controls['reference_scale']

        for mode in VALID_REFERENCE_MODES:
            rs_panel._mode.set(mode)
            if mode == 'match':
                rs_panel._wavelength_spinbox.set(550)
                rs_panel._delta_spinbox.set(5.0)
                rs_panel._change_cb()
            root.update_idletasks()
            assert gui._graph._ref_mode == mode
            gui._graph._canvas.draw()

        disp_panel = controls['display']
        for sd_val, raw_val in product((False, True), (True, False)):
            disp_panel._subtract_dark.set(sd_val)
            disp_panel._raw_data.set(raw_val)
            disp_panel._change_cb()
            root.update_idletasks()
            gui._graph._canvas.draw()

        controls['y_axis']._log_scale.set(True)
        controls['y_axis']._on_log_toggle()
        root.update_idletasks()
        assert gui._graph._axis.get_yscale() == 'symlog'
        gui._graph._canvas.draw()

        assert disp_panel._subtract_dark_cbox.instate(['!disabled'])
        gui.action_dark_change([dark_e.uid], 'unset')
        root.update_idletasks()
        assert disp_panel._subtract_dark_cbox.instate(['disabled'])
        gui.action_dark_change([dark_e.uid], 'set')
        root.update_idletasks()
        assert disp_panel._subtract_dark_cbox.instate(['!disabled'])

        for gt in GraphType:
            gui.action_set_graph_type(gt)
            root.update_idletasks()
            gui._graph._canvas.draw()

        _assert_transform_persisted(gui, store, opts_path, root)
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass
