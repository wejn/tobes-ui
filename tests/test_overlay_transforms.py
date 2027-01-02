"""Comprehensive synthetic-data verification suite for Overlay Transform modes."""

from dataclasses import replace
import json
import math
from pathlib import Path
import tkinter as tk
from types import SimpleNamespace
import warnings

from matplotlib.backends.backend_agg import FigureCanvasAgg
import numpy as np
import pytest

from tests.test_graph_options import make_canvas, make_spectrum
from tobes_ui.captured_spectrum import CapturedSpectrum
from tobes_ui.controls.reference_scale import ReferenceScaleControl
from tobes_ui.graph_options import GraphOptionsStore
from tobes_ui.graph_overlay import GraphOverlay
from tobes_ui.new_plot import PlotGUI
from tobes_ui.plot_state import PlotState
from tobes_ui.reference_scaling import (
    VALID_REFERENCE_MODES,
    build_scaled_series,
    eval_window_at_wavelength,
)
from tobes_ui.types import GraphType

# pylint: disable=missing-function-docstring,protected-access


def _motion(axis, xdata, ydata=0.0):
    return SimpleNamespace(inaxes=axis, xdata=xdata, ydata=ydata)


def _dark_baseline(wl: float) -> float:
    return 15.0 + 0.02 * (wl - 380.0)


def _ref_signal(wl: float) -> float:
    return 800.0 * math.exp(-0.5 * ((wl - 560.0) / 100.0) ** 2) + 100.0


def _sample_od(wl: float) -> float:
    # Absorption peak (OD=1.5 @ 500 nm) plus gain/fluorescence feature (OD=-0.3 @ 650 nm).
    return (
        1.5 * math.exp(-0.5 * ((wl - 500.0) / 20.0) ** 2)
        - 0.3 * math.exp(-0.5 * ((wl - 650.0) / 25.0) ** 2)
    )


def _sample_signal(wl: float) -> float:
    return _ref_signal(wl) * (10.0 ** (-_sample_od(wl)))


def _make_optical_trio():
    wls = list(range(380, 781))
    dark_item = CapturedSpectrum(
        spectrum=make_spectrum({w: _dark_baseline(w) for w in wls}, name='Dark'),
        visible=False,
    )
    ref_item = CapturedSpectrum(
        spectrum=make_spectrum(
            {w: _ref_signal(w) + _dark_baseline(w) for w in wls}, name='Ref'
        ),
        visible=True,
    )
    sig_item = CapturedSpectrum(
        spectrum=make_spectrum(
            {w: _sample_signal(w) + _dark_baseline(w) for w in wls}, name='Sample'
        ),
        visible=True,
    )
    return wls, dark_item, ref_item, sig_item


def _make_raw_spec(spd: dict[int, float], name: str, raw_wls, raw_vals):
    return replace(
        make_spectrum(spd, name=name),
        wavelengths_raw=list(raw_wls),
        spd_raw=list(raw_vals),
    )


def _check_ref_dependent_modes(ovl, canvas, wls, ref_uid, sig_uid):
    exp_sig = np.array([_sample_signal(w) for w in wls])
    exp_ref = np.array([_ref_signal(w) for w in wls])
    assert np.allclose(ovl._line_pool.get(sig_uid).artist.get_ydata(), exp_sig, rtol=1e-12)
    assert ovl._ratio_guide.get_visible() is False
    assert ovl._match_guide.get_visible() is False
    assert ovl._match_band.get_visible() is False
    assert canvas.axis.get_ylabel() == 'Counts'

    ovl.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550, 'delta': 0})
    assert np.allclose(
        ovl._line_pool.get(sig_uid).artist.get_ydata(),
        [10.0 ** (-_sample_od(w)) for w in wls],
        rtol=1e-12,
    )
    assert np.allclose(ovl._line_pool.get(ref_uid).artist.get_ydata(), 1.0, rtol=1e-12)
    assert ovl._ratio_guide.get_visible() is True
    assert list(ovl._ratio_guide.get_ydata()) == pytest.approx([1.0, 1.0])
    assert canvas.axis.get_ylabel() == 'Relative intensity (ref = 1.0)'

    ovl.apply_options('reference_scale', {'mode': 'absorbance', 'wavelength': 550, 'delta': 0})
    y_od_ref = np.asarray(ovl._line_pool.get(ref_uid).artist.get_ydata())
    assert np.allclose(
        ovl._line_pool.get(sig_uid).artist.get_ydata(), [_sample_od(w) for w in wls], rtol=1e-12
    )
    assert np.allclose(y_od_ref, 0.0, atol=1e-12)
    assert not np.any(np.signbit(y_od_ref))
    assert list(ovl._ratio_guide.get_ydata()) == pytest.approx([0.0, 0.0])
    assert canvas.axis.get_ylabel() == 'Absorbance (OD)'

    # Difference -> dark cancels identically for both subtract_dark=True and False
    ovl.apply_options('reference_scale', {'mode': 'difference', 'wavelength': 550, 'delta': 0})
    exp_diff = exp_sig - exp_ref
    assert np.allclose(ovl._line_pool.get(sig_uid).artist.get_ydata(), exp_diff, rtol=1e-12)
    assert list(ovl._ratio_guide.get_ydata()) == pytest.approx([0.0, 0.0])
    assert canvas.axis.get_ylabel() == 'Counts (I − ref)'
    ovl.apply_options('display', {'raw_data': False, 'subtract_dark': False, 'show_legend': True})
    assert np.allclose(ovl._line_pool.get(sig_uid).artist.get_ydata(), exp_diff, rtol=1e-12)

    # Ratio changes when dark is not subtracted
    ovl.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550, 'delta': 0})
    y_rat = np.asarray(ovl._line_pool.get(sig_uid).artist.get_ydata())
    raw_ratio_500 = (
        (_sample_signal(500) + _dark_baseline(500))
        / (_ref_signal(500) + _dark_baseline(500))
    )
    assert y_rat[500 - 380] == pytest.approx(raw_ratio_500, rel=1e-12)


def _check_norm_and_match_modes(ovl, canvas, wls, ref_uid, sig_uid):
    exp_sig = np.array([_sample_signal(w) for w in wls])
    ovl.apply_options('display', {'raw_data': False, 'subtract_dark': True, 'show_legend': True})

    ovl.apply_options('reference_scale', {'mode': 'peak', 'wavelength': 550, 'delta': 0})
    y_pk = np.asarray(ovl._line_pool.get(sig_uid).artist.get_ydata())
    assert np.allclose(y_pk, exp_sig / np.max(exp_sig), rtol=1e-12)
    assert list(ovl._ratio_guide.get_ydata()) == pytest.approx([1.0, 1.0])
    assert canvas.axis.get_ylabel() == 'Normalized intensity (peak = 1)'

    ovl.apply_options('reference_scale', {'mode': 'area', 'wavelength': 550, 'delta': 0})
    y_ar = np.asarray(ovl._line_pool.get(sig_uid).artist.get_ydata())
    assert np.trapezoid(y_ar, wls) == pytest.approx(1.0, rel=1e-12)
    assert ovl._ratio_guide.get_visible() is False
    assert canvas.axis.get_ylabel() == 'Normalized intensity (area = 1, nm⁻¹)'

    for delta in (0.0, 0.25, 15.0):
        ovl.apply_options('reference_scale', {'mode': 'match', 'wavelength': 550, 'delta': delta})
        s_m = build_scaled_series(
            np.asarray(wls, dtype=float),
            np.asarray(ovl._line_pool.get(sig_uid).artist.get_ydata()),
        )
        s_r = build_scaled_series(
            np.asarray(wls, dtype=float),
            np.asarray(ovl._line_pool.get(ref_uid).artist.get_ydata()),
        )
        assert eval_window_at_wavelength(s_m, 550.0, delta) == pytest.approx(
            eval_window_at_wavelength(s_r, 550.0, delta), rel=1e-12
        )
        assert ovl._match_guide.get_visible() is True
        assert ovl._match_band.get_visible() is (delta > 0.0)
        if delta > 0.0:
            assert ovl._match_band.get_x() == pytest.approx(550.0 - delta)
            assert ovl._match_band.get_width() == pytest.approx(2.0 * delta)

    ovl.apply_options('reference_scale', {'mode': 'match', 'wavelength': 900, 'delta': 5.0})
    assert ovl._scaling_active is False
    assert ovl._match_guide.get_visible() is False
    assert ovl._match_band.get_visible() is False


def test_exact_math_guides_labels_all_modes_with_and_without_dark():
    wls, dark_i, ref_i, sig_i = _make_optical_trio()
    canvas = make_canvas()
    ovl = GraphOverlay(
        canvas, sig_i.spectrum, [ref_i], current_item=sig_i, reference=ref_i, dark=dark_i
    )
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            _check_ref_dependent_modes(ovl, canvas, wls, ref_i.uid, sig_i.uid)
            _check_norm_and_match_modes(ovl, canvas, wls, ref_i.uid, sig_i.uid)
            # Non-current Dark is omitted when subtract_dark=True and tagged [dark] when off
            ovl.update(
                sig_i.spectrum, [ref_i, dark_i],
                current_item=sig_i, reference=ref_i, dark=dark_i,
            )
            assert ovl._line_pool.get(dark_i.uid) is None
            ovl.apply_options(
                'display', {'raw_data': False, 'subtract_dark': False, 'show_legend': True}
            )
            assert ovl._legend is not None
            assert any('[dark]' in t.get_text() for t in ovl._legend.get_texts())
    finally:
        ovl.destroy()


def test_match_window_suppresses_single_point_spike():
    wls, dark_i, ref_i, _sig_i = _make_optical_trio()
    spike_spd = {
        w: 2.0 * _ref_signal(w) + _dark_baseline(w) + (5000.0 if w == 550 else 0.0)
        for w in wls
    }
    spike_i = CapturedSpectrum(spectrum=make_spectrum(spike_spd, name='Spike'), visible=True)
    canvas = make_canvas()
    ovl = GraphOverlay(
        canvas, spike_i.spectrum, [ref_i], current_item=spike_i, reference=ref_i, dark=dark_i
    )
    try:
        ref_500 = _ref_signal(500.0)
        errors = {}
        for delta in (0.0, 20.0):
            ovl.apply_options(
                'reference_scale', {'mode': 'match', 'wavelength': 550, 'delta': delta}
            )
            y_sp = np.asarray(ovl._line_pool.get(spike_i.uid).artist.get_ydata())
            errors[delta] = abs(float(y_sp[500 - 380]) - ref_500) / ref_500
        assert errors[0.0] > 0.5
        assert errors[20.0] < 0.15
    finally:
        ovl.destroy()


def _make_shifted_raw_trio():
    def dark_fn(wl: float) -> float:
        return 20.0 + 0.05 * (wl - 360.0)

    def ref_fn(wl: float) -> float:
        return 500.0 + 0.5 * (wl - 380.0)

    w_dark = np.linspace(360.0, 840.0, 97)
    w_ref = np.linspace(380.3, 799.7, 141)
    w_sig = np.linspace(370.1, 819.9, 181)
    specs = (
        ('Dark', range(360, 841), w_dark, dark_fn, False),
        ('Ref', range(380, 801), w_ref, lambda w: ref_fn(w) + dark_fn(w), True),
        ('Sig', range(370, 821), w_sig, lambda w: 0.25 * ref_fn(w) + dark_fn(w), True),
    )
    items = [
        CapturedSpectrum(
            spectrum=_make_raw_spec(
                {w: fn(w) for w in r}, name, rw, [fn(w) for w in rw]
            ),
            visible=vis,
        )
        for name, r, rw, fn, vis in specs
    ]
    return items, ref_fn, w_ref


def test_shifted_nonuniform_raw_grids_all_modes():
    (dark_i, ref_i, sig_i), ref_fn, w_ref = _make_shifted_raw_trio()
    canvas = make_canvas()
    ovl = GraphOverlay(
        canvas, sig_i.spectrum, [ref_i], current_item=sig_i, reference=ref_i, dark=dark_i
    )
    try:
        ovl.apply_options(
            'display', {'raw_data': True, 'subtract_dark': True, 'show_legend': True}
        )
        line = ovl._line_pool.get(sig_i.uid).artist
        xs = np.asarray(line.get_xdata())
        assert np.allclose(line.get_ydata(), [0.25 * ref_fn(w) for w in xs], rtol=1e-11)

        inside = (xs >= w_ref[0]) & (xs <= w_ref[-1])
        expected_by_mode = {
            'ratio': np.full(int(np.sum(inside)), 0.25),
            'absorbance': np.full(int(np.sum(inside)), math.log10(4.0)),
            'difference': np.array([-0.75 * ref_fn(w) for w in xs[inside]]),
        }
        for mode, exp_in in expected_by_mode.items():
            ovl.apply_options('reference_scale', {'mode': mode, 'wavelength': 550, 'delta': 0.0})
            ys = np.asarray(line.get_ydata())
            assert np.allclose(ys[inside], exp_in, rtol=1e-11)
            assert np.all(np.isnan(ys[~inside]))

        ovl.apply_options('reference_scale', {'mode': 'match', 'wavelength': 550, 'delta': 12.5})
        assert np.allclose(line.get_ydata(), [ref_fn(w) for w in xs], rtol=1e-11)
        ovl.apply_options('reference_scale', {'mode': 'peak', 'wavelength': 550, 'delta': 0.0})
        assert float(np.max(line.get_ydata())) == pytest.approx(1.0)
        ovl.apply_options('reference_scale', {'mode': 'area', 'wavelength': 550, 'delta': 0.0})
        assert float(np.trapezoid(line.get_ydata(), line.get_xdata())) == pytest.approx(
            1.0, rel=1e-11
        )
        _check_raw_dark_variants(ovl, sig_i, ref_i)
    finally:
        ovl.destroy()


def _check_raw_dark_variants(ovl, sig_i, ref_i):
    dark_spd_only = CapturedSpectrum(
        spectrum=make_spectrum(
            {w: 20.0 + 0.05 * (w - 360.0) for w in range(360, 841)}, name='DarkSpdOnly'
        ),
        visible=False,
    )
    w_part = np.linspace(420.0, 740.0, 65)
    dark_partial = CapturedSpectrum(
        spectrum=_make_raw_spec(
            {w: 20.0 + 0.05 * (w - 360.0) for w in range(420, 741)},
            'DarkPartial', w_part, [20.0 + 0.05 * (w - 360.0) for w in w_part],
        ),
        visible=False,
    )
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        for dk in (dark_spd_only, dark_partial):
            ovl.update(sig_i.spectrum, [ref_i], current_item=sig_i, reference=ref_i, dark=dk)
            for mode in VALID_REFERENCE_MODES:
                ovl.apply_options(
                    'reference_scale', {'mode': mode, 'wavelength': 550, 'delta': 5.0}
                )
                assert all(math.isfinite(v) for v in (*ovl.xlim, *ovl.ylim))


def _select_role_combo(ref_cfg, dark_cfg, trio, sig2):
    dark_i, ref_i, sig_i = trio
    cur = dark_i if dark_cfg == 'current' else (ref_i if ref_cfg == 'current' else sig_i)
    ref = None if ref_cfg == 'none' else ref_i
    dark = None if dark_cfg == 'none' else dark_i
    extras = [sig2]
    if ref_cfg == 'vis' and cur is not ref_i:
        extras.append(ref_i)
    if dark_cfg == 'vis' and cur is not dark_i:
        extras.append(dark_i)
    if cur is not sig_i:
        extras.append(sig_i)
    return cur, extras, ref, dark


def _assert_dark_combo_invariants(ovl, canvas, dark_cfg, dark_uid, mode):
    if dark_cfg == 'vis':
        assert ovl._line_pool.get(dark_uid) is None
    elif dark_cfg == 'current':
        assert ovl._scaling_active is False
        assert ovl._ratio_guide.get_visible() is False
        assert ovl._match_guide.get_visible() is False
        assert canvas.axis.get_ylabel() == 'Counts (inspecting dark)'


def test_role_axis_scale_overlay_matrix_and_blackbody_xlim_sync():
    trio = _make_optical_trio()[1:]
    sig2 = CapturedSpectrum(
        spectrum=make_spectrum({w: 20.0 + (w % 13) for w in range(420, 721, 5)}, name='Neg'),
        visible=True,
    )
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    ovl = GraphOverlay(canvas)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            for ref_cfg in ('vis', 'hidden', 'current', 'none'):
                for dark_cfg in ('hidden', 'vis', 'current', 'none'):
                    cur, extras, ref, dark = _select_role_combo(ref_cfg, dark_cfg, trio, sig2)
                    ovl.update(cur.spectrum, extras, current_item=cur, reference=ref, dark=dark)
                    for y_scale in ('linear', 'log'):
                        ovl.apply_options(
                            'y_axis',
                            {'mode': 'auto', 'min': -10.0, 'max': 10.0, 'scale': y_scale},
                        )
                        for mode in VALID_REFERENCE_MODES:
                            ovl.apply_options(
                                'reference_scale', {'mode': mode, 'wavelength': 550, 'delta': 5.0}
                            )
                            _assert_dark_combo_invariants(ovl, canvas, dark_cfg, trio[0].uid, mode)
                            ovl.on_motion(_motion(canvas.axis, 500.0))
                            ovl.on_leave()
            agg.draw()
            _verify_blackbody_xlim_sync(ovl, canvas)
            agg.draw()
    finally:
        ovl.destroy()


def _verify_blackbody_xlim_sync(ovl, canvas):
    wide = CapturedSpectrum(
        spectrum=make_spectrum({w: 100.0 for w in range(300, 901, 10)}, name='Wide'),
        visible=True,
    )
    narrow_ref = CapturedSpectrum(
        spectrum=make_spectrum({w: 50.0 for w in range(400, 701, 10)}, name='NarrowRef'),
        visible=True,
    )
    ovl.update(wide.spectrum, [narrow_ref], current_item=wide, reference=narrow_ref)
    ovl.apply_options(
        'overlays', {'blackbody': True, 'blackbody_temp': 5500, 'spectrum_bands': True}
    )
    for x_opt in (
        {'mode': 'auto', 'min': 0, 'max': 1000, 'include_ref': False},
        {'mode': 'auto', 'min': 0, 'max': 1000, 'include_ref': True},
        {'mode': 'global', 'min': 0, 'max': 1000, 'include_ref': False},
        {'mode': 'vis', 'min': 0, 'max': 1000, 'include_ref': False},
        {'mode': 'fixed', 'min': 350, 'max': 850, 'include_ref': False},
    ):
        ovl.apply_options('x_axis', x_opt)
        ovl.apply_options(
            'reference_scale', {'mode': 'ratio', 'wavelength': 550, 'delta': 0.0}
        )
        assert ovl._overlay_layer.get(('curve', 'blackbody')) is None
        ovl.apply_options(
            'reference_scale', {'mode': 'match', 'wavelength': 550, 'delta': 0.0}
        )
        ax_xlim = canvas.axis.get_xlim()
        assert ovl.xlim == pytest.approx(ax_xlim)
        bb_x = ovl._overlay_layer.get(('curve', 'blackbody')).artist.get_xdata()
        assert bb_x[0] <= ax_xlim[0] + 1.0
        assert bb_x[-1] >= ax_xlim[1] - 1.0


def test_cursor_readout_matrix_inactive_absorbance_difference_and_omitted_current():
    _wls, dark_i, ref_i, sig_i = _make_optical_trio()
    canvas = make_canvas()
    ovl = GraphOverlay(
        canvas, sig_i.spectrum, [ref_i], current_item=sig_i, reference=ref_i, dark=dark_i
    )
    try:
        # 1. Difference cursor reflects subtract_dark toggle
        ovl.apply_options('reference_scale', {'mode': 'difference', 'wavelength': 550, 'delta': 0})
        assert ovl.on_motion(_motion(canvas.axis, 500.0)) is True
        pct_sd = (_sample_signal(500) / _ref_signal(500) - 1.0) * 100.0
        assert f'{pct_sd:+.1f}%' in ovl._cursor.tooltip_text()

        ovl.apply_options(
            'display', {'raw_data': False, 'subtract_dark': False, 'show_legend': True}
        )
        pct_nosd = (
            (_sample_signal(500) + _dark_baseline(500))
            / (_ref_signal(500) + _dark_baseline(500))
            - 1.0
        ) * 100.0
        assert f'{pct_nosd:+.1f}%' in ovl._cursor.tooltip_text()

        # 2. Inactive absorbance (non-positive ref) must NOT show %T
        neg_ref = CapturedSpectrum(
            spectrum=make_spectrum({400: 0.0, 500: -10.0, 600: 0.0}, name='NegRef'),
            visible=True,
        )
        pos_sig = CapturedSpectrum(
            spectrum=make_spectrum({400: 500.0, 500: 500.0, 600: 500.0}, name='PosSig'),
            visible=True,
        )
        ovl.apply_options(
            'display', {'raw_data': False, 'subtract_dark': True, 'show_legend': True}
        )
        ovl.update(pos_sig.spectrum, [neg_ref], current_item=pos_sig, reference=neg_ref)
        ovl.apply_options('reference_scale', {'mode': 'absorbance', 'wavelength': 550, 'delta': 0})
        ovl.on_motion(_motion(canvas.axis, 500.0))
        assert '%T' not in ovl._cursor.tooltip_text()

        # 3. Single visible curve when current is omitted by peak/area shows its value & dot
        neg_cur = CapturedSpectrum(
            spectrum=make_spectrum({400: -5.0, 500: -2.0, 600: -1.0}, name='NegCur'),
            visible=True,
        )
        pos_oth = CapturedSpectrum(
            spectrum=make_spectrum({400: 50.0, 500: 100.0, 600: 50.0}, name='PosOth'),
            visible=True,
        )
        ovl.update(neg_cur.spectrum, [pos_oth], current_item=neg_cur, reference=None)
        ovl.apply_options('reference_scale', {'mode': 'peak', 'wavelength': 550, 'delta': 0})
        ovl.on_motion(_motion(canvas.axis, 500.0))
        assert 'Value: 1.0000' in ovl._cursor.tooltip_text()
        assert ovl._cursor._dot is not None and ovl._cursor._dot.get_visible() is True

        # 4. NaN gap inside active ratio shows compact (masked) readout; outside hides cleanly
        gapped_ref = CapturedSpectrum(
            spectrum=make_spectrum({400: 100.0, 500: 0.0, 600: 100.0}, name='GapRef'),
            visible=True,
        )
        ovl.update(pos_sig.spectrum, [gapped_ref], current_item=pos_sig, reference=gapped_ref)
        ovl.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550, 'delta': 0})
        ovl.on_motion(_motion(canvas.axis, 500.0))
        assert ovl._cursor.visible is True
        assert '500.0 nm' in ovl._cursor.tooltip_text()
        assert '(masked)' in ovl._cursor.tooltip_text()
        assert ovl._cursor._dot.get_visible() is False
        assert ovl._cursor._vline.get_visible() is True
        ovl.on_motion(_motion(canvas.axis, 200.0))
        assert ovl._cursor.visible is False
        ovl.on_motion(_motion(canvas.axis, 400.0))
        assert ovl._cursor.visible is True
        assert '5.0000' in ovl._cursor.tooltip_text()

        # 5 & 6. Blocked negative-after-dark band and ref_equals_dark fallback
        _check_blocked_band_and_dark_ref_cursor(ovl, canvas, dark_i, ref_i)
    finally:
        ovl.destroy()


def _check_blocked_band_and_dark_ref_cursor(ovl, canvas, dark_i, ref_i):
    wls = list(range(380, 781))
    blocked_spd = {
        w: (-3.0 if 720 <= w <= 730 else _sample_signal(w)) + _dark_baseline(w) for w in wls
    }
    blocked_i = CapturedSpectrum(spectrum=make_spectrum(blocked_spd, name='Blocked'), visible=True)

    # Absorbance shows compact (masked) readout on single-curve NaN gap; n/a when ref is visible
    for ref_vis in (False, True):
        extras = [ref_i] if ref_vis else []
        ovl.update(blocked_i.spectrum, extras, current_item=blocked_i, reference=ref_i, dark=dark_i)
        ovl.apply_options('reference_scale', {'mode': 'absorbance', 'wavelength': 550, 'delta': 0})
        ys = np.asarray(ovl._line_pool.get(blocked_i.uid).artist.get_ydata())
        assert math.isnan(ys[725 - 380])
        ovl.on_motion(_motion(canvas.axis, 725.0))
        assert ovl._cursor.visible is True
        if ref_vis:
            assert 'n/a' in ovl._cursor.tooltip_text()
        else:
            assert '(masked)' in ovl._cursor.tooltip_text()
            assert '%T' not in ovl._cursor.tooltip_text()
            assert ovl._cursor._dot.get_visible() is False
            assert ovl._cursor._vline.get_visible() is True

    # Difference reports > 100% drop on negative dark-subtracted sample vs positive ref
    ovl.update(blocked_i.spectrum, [ref_i], current_item=blocked_i, reference=ref_i, dark=dark_i)
    ovl.apply_options('reference_scale', {'mode': 'difference', 'wavelength': 550, 'delta': 0})
    ovl.on_motion(_motion(canvas.axis, 725.0))
    exp_pct = (-3.0 / _ref_signal(725.0) - 1.0) * 100.0
    assert exp_pct < -100.0
    assert f'{exp_pct:+.1f}%' in ovl._cursor.tooltip_text()

    # ref == dark (R - D == 0) keeps absorbance inactive and suppresses %T
    ref_eq_dark = CapturedSpectrum(
        spectrum=make_spectrum({w: _dark_baseline(w) for w in wls}, name='RefEqDark'),
        visible=True,
    )
    ovl.update(
        blocked_i.spectrum, [ref_eq_dark],
        current_item=blocked_i, reference=ref_eq_dark, dark=dark_i,
    )
    ovl.apply_options('reference_scale', {'mode': 'absorbance', 'wavelength': 550, 'delta': 0})
    assert ovl._scaling_active is False
    ovl.on_motion(_motion(canvas.axis, 550.0))
    text = ovl._cursor.tooltip_text()
    assert '%T' not in text
    assert '(   n/a   )' in text


def _make_adversarial_items() -> dict[str, CapturedSpectrum]:
    raw_map = {
        'empty': make_spectrum({}, name='Empty'),
        'single': make_spectrum({550: 100.0}, name='Single'),
        'zero': make_spectrum({400: 0.0, 550: 0.0, 700: 0.0}, name='Zero'),
        'neg': make_spectrum({400: -10.0, 550: -20.0, 700: -5.0}, name='Neg'),
        'cross': make_spectrum({400: -50.0, 550: 0.0, 700: 50.0}, name='Cross'),
        'has_nan': make_spectrum({400: 100.0, 550: float('nan'), 700: 200.0}, name='NaN'),
        'has_inf': make_spectrum({400: 100.0, 550: float('inf'), 700: 200.0}, name='Inf'),
        'uv': make_spectrum({200: 50.0, 250: 100.0, 300: 50.0}, name='UV'),
        'ir': make_spectrum({900: 50.0, 950: 100.0, 1000: 50.0}, name='IR'),
        'dup_raw': _make_raw_spec(
            {400: 10.0, 500: 20.0}, 'Dup', [500.0, 500.0], [10.0, 20.0]
        ),
        'osc_zero': make_spectrum({400: 100.0, 500: 0.0, 600: -100.0}, name='Osc'),
    }
    return {k: CapturedSpectrum(spectrum=v, visible=True) for k, v in raw_map.items()}


def _check_adversarial_dark_refs(ovl, canvas):
    _wls, dark_i, _ref_i, sig_i = _make_optical_trio()
    ref_zero_trough = CapturedSpectrum(
        spectrum=make_spectrum(
            {
                w: (0.0 if 400 <= w <= 410 else _ref_signal(w)) + _dark_baseline(w)
                for w in range(380, 781)
            },
            name='ZeroTroughRef',
        ),
        visible=True,
    )
    ref_eq_dark = CapturedSpectrum(
        spectrum=make_spectrum({w: _dark_baseline(w) for w in range(380, 781)}, name='RefEqDark'),
        visible=True,
    )
    for ref in (ref_zero_trough, ref_eq_dark):
        for y_scale in ('linear', 'log'):
            ovl.apply_options(
                'y_axis', {'mode': 'auto', 'min': 0.0, 'max': 100.0, 'scale': y_scale}
            )
            for mode in VALID_REFERENCE_MODES:
                ovl.apply_options(
                    'reference_scale', {'mode': mode, 'wavelength': 550, 'delta': 5.0}
                )
                ovl.update(sig_i.spectrum, [ref], current_item=sig_i, reference=ref, dark=dark_i)
                assert all(math.isfinite(v) for v in (*ovl.xlim, *ovl.ylim))
                if y_scale == 'log':
                    assert canvas.axis.get_yscale() == 'symlog'


def test_adversarial_spectra_and_corrupt_options():
    adv_items = _make_adversarial_items()
    clean_ref = CapturedSpectrum(
        spectrum=make_spectrum({400: 100.0, 550: 200.0, 700: 100.0}, name='CleanRef'),
        visible=True,
    )
    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    ovl = GraphOverlay(canvas)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            for cur in adv_items.values():
                for ref in (None, clean_ref, adv_items['has_inf']):
                    extras = [ref] if ref is not None else []
                    for y_scale in ('linear', 'log'):
                        ovl.apply_options(
                            'y_axis',
                            {'mode': 'auto', 'min': 0.0, 'max': 100.0, 'scale': y_scale},
                        )
                        for mode in VALID_REFERENCE_MODES:
                            ovl.apply_options(
                                'reference_scale',
                                {'mode': mode, 'wavelength': 550, 'delta': 5.0},
                            )
                            ovl.update(cur.spectrum, extras, current_item=cur, reference=ref)
                            ovl.on_motion(_motion(canvas.axis, 550.0))
                            ovl.on_leave()
                agg.draw()

            _check_adversarial_dark_refs(ovl, canvas)
            agg.draw()

            for bad_opt in (
                {'mode': 'match', 'wavelength': None, 'delta': 0.0},
                {'mode': 'match', 'wavelength': 'abc', 'delta': 0.0},
                {'mode': 'match', 'wavelength': float('nan'), 'delta': float('inf')},
                {'mode': 'match', 'wavelength': 550, 'delta': -5.0},
                {'mode': 'bogus', 'wavelength': 550, 'delta': 0.0},
            ):
                ovl.apply_options('reference_scale', bad_opt)
                assert math.isfinite(ovl._match_wavelength)
                assert math.isfinite(ovl._match_delta) and ovl._match_delta >= 0.0
    finally:
        ovl.destroy()


def _make_tk_root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(str(exc))
    root.withdraw()
    return root


def test_reference_scale_control_coerces_and_clamps_corrupt_data():
    root = _make_tk_root()
    try:
        for bad_data, expected in (
            ({'mode': 'match', 'wavelength': None, 'delta': None}, (550, 0.0)),
            ({'mode': 'match', 'wavelength': 'abc', 'delta': 'def'}, (550, 0.0)),
            ({'mode': 'match', 'wavelength': float('nan'), 'delta': float('inf')}, (550, 0.0)),
            ({'mode': 'match', 'wavelength': 50, 'delta': -10.0}, (100.0, 0.0)),
            ({'mode': 'match', 'wavelength': 99999, 'delta': 999.0}, (10000.0, 100.0)),
            ({'mode': 'match', 'wavelength': 632.8, 'delta': 0.5}, (632.8, 0.5)),
        ):
            ctrl = ReferenceScaleControl(root, data=bad_data)
            try:
                state = ctrl.controls_state
                assert state['wavelength'] == pytest.approx(expected[0])
                assert state['delta'] == pytest.approx(expected[1])
            finally:
                ctrl.destroy()
    finally:
        root.destroy()


def test_live_tk_plot_gui_transform_lifecycle(tmp_path: Path):
    _wls, dark_i, ref_i, sig_i = _make_optical_trio()
    opts_path = tmp_path / 'graph_options.json'
    opts_path.write_text(
        json.dumps(
            {
                'shared': {'reference_scale': {'mode': 'match', 'wavelength': 525}},
                'per_graph': {},
            }
        ),
        encoding='utf-8',
    )
    store = GraphOptionsStore(path=opts_path)
    store.load()

    root = _make_tk_root()
    gui = None
    try:
        gui = PlotGUI(
            root,
            spectrometer=None,
            initial_data={'dark': dark_i.spectrum, 'ref': ref_i.spectrum, 'sig': sig_i.spectrum},
            graph_type=GraphType.OVERLAY,
            graph_options_store=store,
        )
        root.update_idletasks()
        gui.action_show_graph_options_panel(True)
        root.update_idletasks()

        ref_ctrl = gui._graph_options._controls['reference_scale']
        assert ref_ctrl.controls_state == {'mode': 'match', 'wavelength': 525, 'delta': 0.0}

        entries = list(gui._state.history.entries())
        gui.action_dark_change(entries[0].uid, 'set')
        gui.action_reference_change(entries[1].uid, 'set')
        gui.action_select(entries[2].uid)
        root.update_idletasks()

        disp_ctrl = gui._graph_options._controls['display']
        assert str(disp_ctrl._subtract_dark_cbox.cget('state')) == 'normal'

        for mode in VALID_REFERENCE_MODES:
            ref_ctrl._mode.set(mode)
            root.update_idletasks()
            assert gui._graph._ref_mode == mode

        ref_ctrl._mode.set('match')
        ref_ctrl._wavelength_spinbox.set(500)
        ref_ctrl._delta_spinbox.set(0.0)
        ref_ctrl._delta_spinbox._perform_step(1)
        root.update_idletasks()
        assert ref_ctrl.controls_state == {'mode': 'match', 'wavelength': 500, 'delta': 0.5}
        ref_ctrl._delta_spinbox.set(5.5)
        root.update_idletasks()

        _sweep_gui_display_log_and_graph_types(gui, root, disp_ctrl)

        assert gui._graph_options._controls['reference_scale'].controls_state == {
            'mode': 'match', 'wavelength': 500, 'delta': 5.5
        }
        store.save()
        rs_spec = next(s for s in GraphOverlay.OPTION_PANELS if s.key == 'reference_scale')
        reloaded = GraphOptionsStore(path=opts_path)
        reloaded.load()
        assert reloaded.get(GraphType.OVERLAY, rs_spec) == {
            'mode': 'match', 'wavelength': 500, 'delta': 5.5
        }

        gui.action_dark_change(entries[0].uid, 'unset')
        root.update_idletasks()
        assert str(gui._graph_options._controls['display']._subtract_dark_cbox.cget('state')) == (
            'disabled'
        )
    finally:
        if gui is not None:
            gui.close()
        else:
            root.destroy()


def _sweep_gui_display_log_and_graph_types(gui, root, disp_ctrl):
    for sd_val in (False, True):
        for raw_val in (True, False):
            disp_ctrl._subtract_dark.set(sd_val)
            disp_ctrl._raw_data.set(raw_val)
            disp_ctrl._change_cb()
            root.update_idletasks()
            gui._graph._canvas.draw()

    y_ctrl = gui._graph_options._controls['y_axis']
    y_ctrl._log_scale.set(True)
    y_ctrl._on_log_toggle()
    root.update_idletasks()
    assert gui._graph._axis.get_yscale() == 'symlog'
    gui._graph._canvas.draw()

    for gt in GraphType:
        gui.action_set_graph_type(gt)
        root.update_idletasks()
        gui._graph._canvas.draw()
    gui.action_set_graph_type(GraphType.OVERLAY)
    root.update_idletasks()


def test_cursor_ratio_baseline_negative_diff_and_inactive_ylabels():
    canvas = make_canvas()
    # Coarser ref with masked zero endpoint [0, 1000] at [500, 510]
    ref_coarse = CapturedSpectrum(
        spectrum=make_spectrum({500: 0.0, 510: 1000.0}, name='CoarseRef'), visible=True
    )
    sample_mid = CapturedSpectrum(
        spectrum=make_spectrum({500: 100.0, 505: 250.0, 510: 500.0}, name='Sample'), visible=True
    )
    ovl = GraphOverlay(
        canvas,
        sample_mid.spectrum,
        [ref_coarse],
        options={'reference_scale': {'mode': 'ratio', 'wavelength': 550, 'delta': 0.0}},
        current_item=sample_mid,
        reference=ref_coarse,
    )
    try:
        assert ovl.on_motion(_motion(canvas.axis, 505.0)) is True
        txt = ovl._cursor.tooltip_text()
        assert '0.5000' in txt and '-50.0%' in txt

        # Negative baseline reports n/a instead of sign-flipped percentage
        neg_ref = CapturedSpectrum(
            spectrum=make_spectrum({500: -100.0, 550: -100.0}, name='NegRef'), visible=True
        )
        neg_sig = CapturedSpectrum(
            spectrum=make_spectrum({500: -50.0, 550: -150.0}, name='NegSig'), visible=True
        )
        ovl.apply_options('reference_scale', {'mode': 'none', 'wavelength': 550, 'delta': 0.0})
        ovl.update(neg_sig.spectrum, [neg_ref], current_item=neg_sig, reference=neg_ref)
        ovl.on_motion(_motion(canvas.axis, 500.0))
        assert ovl._cursor.visible is True
        assert '(   n/a   )' in ovl._cursor.tooltip_text()

        # Inactive Y-labels distinguish missing, out-of-range match, and invalid reference
        ovl.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550, 'delta': 0.0})
        assert canvas.axis.get_ylabel() == 'Counts (invalid reference)'
        ovl.apply_options('reference_scale', {'mode': 'match', 'wavelength': 900, 'delta': 5.0})
        assert canvas.axis.get_ylabel() == 'Counts (no ref @ 900±5 nm)'
        empty_ref = CapturedSpectrum(spectrum=make_spectrum({}, name='Empty'), visible=False)
        ovl.update(sample_mid.spectrum, [], current_item=sample_mid, reference=empty_ref)
        assert canvas.axis.get_ylabel() == 'Counts (no reference)'
    finally:
        ovl.destroy()


def test_overlay_xlim_modes_invariant_under_transform_masking():
    # Wide sample (340..1000) with narrower ref (380..780) whose edges are zero/negative
    wide_sig = CapturedSpectrum(
        spectrum=make_spectrum({w: 100.0 for w in range(340, 1001, 20)}, name='Wide'),
        visible=True,
    )
    narrow_ref = CapturedSpectrum(
        spectrum=make_spectrum(
            {w: (0.0 if w in (380, 780) else 200.0) for w in range(380, 781, 20)},
            name='NarrowRef',
        ),
        visible=True,
    )
    # Wider hidden ref (250..1100) with masked edges to test Auto +Ref expansion
    wide_hid_ref = CapturedSpectrum(
        spectrum=make_spectrum(
            {w: (0.0 if w < 400 or w > 900 else 200.0) for w in range(250, 1101, 50)},
            name='WideHidRef',
        ),
        visible=False,
    )
    canvas = make_canvas()
    ovl = GraphOverlay(canvas)
    try:
        for x_opt, ref, expected in (
            ({'mode': 'global', 'include_ref': False}, narrow_ref, (340.0, 1000.0)),
            ({'mode': 'auto', 'include_ref': False}, narrow_ref, (340.0, 1000.0)),
            ({'mode': 'auto', 'include_ref': True}, wide_hid_ref, (250.0, 1100.0)),
            ({'mode': 'vis', 'include_ref': False}, narrow_ref, (380.0, 780.0)),
        ):
            ovl.apply_options('x_axis', x_opt)
            extras = [ref] if ref.visible else []
            for mode in VALID_REFERENCE_MODES:
                ovl.apply_options(
                    'reference_scale', {'mode': mode, 'wavelength': 550, 'delta': 0.0}
                )
                ovl.update(wide_sig.spectrum, extras, current_item=wide_sig, reference=ref)
                assert ovl.xlim == pytest.approx(expected)
                assert canvas.axis.get_xlim() == pytest.approx(expected)

        # All-masked curves (non-positive UV spectra in absorbance) keep real X span
        uv_a = CapturedSpectrum(
            spectrum=make_spectrum({200: -5.0, 350: -1.0}, name='UVa'), visible=True
        )
        uv_b = CapturedSpectrum(
            spectrum=make_spectrum({220: -2.0, 340: -1.0}, name='UVb'), visible=True
        )
        ovl.apply_options('reference_scale', {'mode': 'absorbance', 'wavelength': 550, 'delta': 0})
        for x_opt, expected in (
            ({'mode': 'global', 'include_ref': False}, (200.0, 350.0)),
            ({'mode': 'auto', 'include_ref': False}, (220.0, 340.0)),
            ({'mode': 'auto', 'include_ref': True}, (200.0, 350.0)),
        ):
            ovl.apply_options('x_axis', x_opt)
            ovl.update(uv_b.spectrum, [uv_a], current_item=uv_b, reference=uv_a)
            assert ovl.xlim == pytest.approx(expected)
            assert canvas.axis.get_xlim() == pytest.approx(expected)
    finally:
        ovl.destroy()


def test_reference_scale_control_clamps_uncommitted_edits_on_mode_switch():
    root = _make_tk_root()
    ctrl = None
    try:
        events = []
        ctrl = ReferenceScaleControl(
            root,
            data={'mode': 'match', 'wavelength': 550.0, 'delta': 5.0},
            on_change=events.append,
        )
        wl_sb = ctrl._wavelength_spinbox
        dl_sb = ctrl._delta_spinbox

        cases = (
            ('50', 'absorbance', 'wavelength', 100.0, '100'),
            ('99999', 'ratio', 'wavelength', 10000.0, '10000'),
            ('', 'absorbance', 'wavelength', 10000.0, '10000'),
            ('-', 'ratio', 'wavelength', 10000.0, '10000'),
        )
        for typed, next_mode, field, expected_val, expected_str in cases:
            ctrl._mode.set('match')
            wl_sb._value_var.set(typed)
            ctrl._mode.set(next_mode)
            assert ctrl.controls_state[field] == pytest.approx(expected_val)
            assert events[-1][field] == pytest.approx(expected_val)
            assert wl_sb._value_var.get() == expected_str

        ctrl._mode.set('match')
        dl_sb._value_var.set('999')
        ctrl._mode.set('ratio')
        assert ctrl.controls_state['delta'] == pytest.approx(100.0)
        assert events[-1]['delta'] == pytest.approx(100.0)
        assert dl_sb._value_var.get() == '100'
    finally:
        if ctrl is not None:
            ctrl.destroy()
        root.destroy()


def test_dark_alias_live_snapshot_and_raw_primary_suspend_transforms():
    _wls, dark_i, ref_i, sig_i = _make_optical_trio()
    state = PlotState(history_size=10, auto_capture=False)
    state.record_live(dark_i.spectrum)
    state.snapshot_live()
    hist_dark = state.history[0]
    state.set_dark(hist_dark.uid, mode='set')
    assert state.live_item.spectrum is hist_dark.spectrum

    canvas = make_canvas()
    ovl = GraphOverlay(
        canvas, options={'reference_scale': {'mode': 'ratio', 'wavelength': 550, 'delta': 0.0}}
    )
    try:
        # Viewing live alias of Dark suspends transforms instead of transforming raw Dark
        ovl.update(state.live_item.spectrum, [ref_i, hist_dark],
                   current_item=state.live_item, reference=ref_i, dark=hist_dark)
        assert ovl._inspecting_dark is True and ovl._scaling_active is False
        assert canvas.axis.get_ylabel() == 'Counts (inspecting dark)'
        live_series = ovl._plotted_series[state.live_item.uid]
        assert live_series.bounds.y_min > 0.0
        assert np.allclose(live_series.values, dark_i.spectrum.series(raw=False).values, atol=1e-12)
        assert np.allclose(
            ovl._plotted_series[ref_i.uid].values,
            ref_i.spectrum.series(raw=False).values,
            atol=1e-12,
        )
        assert ovl._line_pool.get(hist_dark.uid) is None

        # Non-current live alias of Dark is also omitted when viewing Sample
        ovl.update(sig_i.spectrum, [ref_i, state.live_item, hist_dark],
                   current_item=sig_i, reference=ref_i, dark=hist_dark)
        assert ovl._inspecting_dark is False and ovl._scaling_active is True
        assert ovl._line_pool.get(state.live_item.uid) is None
        assert ovl._line_pool.get(hist_dark.uid) is None

        # Fresh live Spectrum is subtracted & transformed normally
        state.record_live(sig_i.spectrum)
        ovl.update(state.live_item.spectrum, [ref_i, hist_dark],
                   current_item=state.live_item, reference=ref_i, dark=hist_dark)
        assert ovl._inspecting_dark is False and ovl._scaling_active is True
        assert canvas.axis.get_ylabel() == 'Relative intensity (ref = 1.0)'
        assert ovl._line_pool.get(state.live_item.uid) is not None

        # Raw dark Spectrum passed with current_item=None also suspends transforms
        ovl.update(dark_i.spectrum, [ref_i], current_item=None, reference=ref_i, dark=dark_i)
        assert ovl._inspecting_dark is True and ovl._scaling_active is False
        assert canvas.axis.get_ylabel() == 'Counts (inspecting dark)'
    finally:
        ovl.destroy()


def test_disjoint_current_dark_overlap_and_empty_current_title():
    _wls, dark_i, ref_i, _sig_i = _make_optical_trio()
    disjoint_spec = make_spectrum({w: 500.0 for w in range(860, 951, 10)}, name='Disjoint')
    disjoint_i = CapturedSpectrum(spectrum=disjoint_spec, visible=True)
    empty_i = CapturedSpectrum(spectrum=make_spectrum({}, name='Empty'), visible=True)
    canvas = make_canvas()
    ovl = GraphOverlay(canvas)
    try:
        # Disjoint current + Dark + visible Ref warns instead of adopting Ref's title
        ovl.update(disjoint_i.spectrum, [ref_i], current_item=disjoint_i,
                   reference=ref_i, dark=dark_i)
        title = canvas.axis.get_title()
        assert title.startswith('Overlay (1 spectrum') and '−dark' in title
        assert 'no dark overlap' in title and ref_i.spectrum.graph_title() not in title

        # Toggling subtract_dark off restores both curves cleanly
        sd_off = {'raw_data': False, 'subtract_dark': False, 'show_legend': True}
        ovl.apply_options('display', sd_off)
        assert ovl._line_pool.get(disjoint_i.uid) is not None
        assert ovl._line_pool.get(ref_i.uid) is not None
        assert 'no dark overlap' not in canvas.axis.get_title()

        # Disjoint current alone + Dark with subtract_dark=True shows explicit no-overlap state
        ovl.apply_options('display', {**sd_off, 'subtract_dark': True})
        ovl.update(disjoint_i.spectrum, [], current_item=disjoint_i, dark=dark_i)
        assert canvas.axis.get_title() == f'{disjoint_spec.graph_title()} (no dark overlap)'
        assert canvas.axis.get_ylabel() == 'Counts (no dark overlap)'

        # Empty current + 1 visible non-current spectrum (no dark) keeps Overlay title
        ovl.update(empty_i.spectrum, [ref_i], current_item=empty_i, reference=ref_i, dark=None)
        et = canvas.axis.get_title()
        assert et.startswith('Overlay (1 spectrum') and 'no dark overlap' not in et
        assert ref_i.spectrum.graph_title() not in et
    finally:
        ovl.destroy()


def test_overlay_option_panels_order():
    assert tuple(s.key for s in GraphOverlay.OPTION_PANELS) == (
        'x_axis', 'y_axis', 'reference_scale', 'display', 'overlays'
    )


def test_implicit_current_baseline_lone_curve_and_mixed_unit_labels():
    c1 = CapturedSpectrum(
        spectrum=make_spectrum({400: 100.0, 550: 200.0, 700: 150.0}, name='Lamp', y_axis='Counts'),
        visible=True,
    )
    c2 = CapturedSpectrum(
        spectrum=make_spectrum({400: 50.0, 550: 100.0, 700: 75.0}, name='Sample', y_axis='Counts'),
        visible=True,
    )
    irr = CapturedSpectrum(
        spectrum=make_spectrum({400: 1.0, 550: 2.0, 700: 1.5}, name='Irr', y_axis='W/m²/nm'),
        visible=True,
    )
    canvas = make_canvas()
    ovl = GraphOverlay(canvas)
    try:
        # Lone curve with no explicit ref is NOT self-transformed in reference-based modes
        for mode in ('ratio', 'absorbance', 'difference', 'match'):
            ovl.apply_options('reference_scale', {'mode': mode, 'wavelength': 550, 'delta': 0.0})
            ovl.update(c1.spectrum, [], current_item=c1, reference=None)
            assert ovl._scaling_active is False
            assert canvas.axis.get_ylabel() == 'Counts (no reference)'
            assert np.allclose(
                ovl._plotted_series[c1.uid].values, c1.spectrum.series(raw=False).values
            )

        # >= 2 curves with no explicit ref tag current as [baseline] in legend & label ylabel
        expected_labels = {
            'ratio': 'Relative intensity (current = 1.0)',
            'absorbance': 'Absorbance (OD, ref = current)',
            'difference': 'Counts (I − current)',
            'match': 'Counts (matched to current @ 550 nm)',
        }
        for mode, exp_ylabel in expected_labels.items():
            ovl.apply_options('reference_scale', {'mode': mode, 'wavelength': 550, 'delta': 0.0})
            ovl.update(c1.spectrum, [c2], current_item=c1, reference=None)
            assert ovl._scaling_active is True
            assert canvas.axis.get_ylabel() == exp_ylabel
            leg_labels = [t.get_text() for t in ovl._legend.get_texts()]
            assert leg_labels[0] == 'Lamp [baseline]'
            assert leg_labels[1] == 'Sample'
            ovl.on_motion(_motion(canvas.axis, 550.0))
            assert ovl._cursor.visible is True
            cursor_txt = ovl._cursor.tooltip_text()
            assert '[baseline]' not in cursor_txt
            assert '(baseline )' in cursor_txt

        # Mixed units flagged in ratio and absorbance modes
        ovl.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550, 'delta': 0.0})
        ovl.update(c1.spectrum, [irr], current_item=c1, reference=irr)
        assert canvas.axis.get_ylabel() == 'Relative intensity (ref = 1.0, mixed units)'
        ovl.apply_options('reference_scale', {'mode': 'absorbance', 'wavelength': 550, 'delta': 0.0})
        assert canvas.axis.get_ylabel() == 'Absorbance (OD, mixed units)'
        ovl.update(c1.spectrum, [irr], current_item=c1, reference=None)
        assert canvas.axis.get_ylabel() == 'Absorbance (OD, ref = current, mixed units)'
    finally:
        ovl.destroy()


def test_overlay_auto_ylim_expands_when_current_is_scaling_ref():
    ref = CapturedSpectrum(
        spectrum=make_spectrum({400: 100.0, 550: 1000.0, 700: 500.0}, name='Ref'),
        visible=True,
    )
    sample = CapturedSpectrum(
        spectrum=make_spectrum({400: 10.0, 550: 100.0, 700: 1000.0}, name='Sample'),
        visible=True,
    )
    quarter = CapturedSpectrum(
        spectrum=make_spectrum({400: 25.0, 550: 250.0, 700: 125.0}, name='Quarter'),
        visible=True,
    )
    canvas = make_canvas()
    ovl = GraphOverlay(canvas)
    try:
        # Difference + current==Ref + Auto (linear & symlog) expands to frame sample
        ovl.apply_options('reference_scale', {'mode': 'difference', 'wavelength': 550, 'delta': 0})
        ovl.update(ref.spectrum, [sample], current_item=ref, reference=ref)
        assert ovl.ylim[0] < -900.0 and ovl.ylim[1] > 500.0

        ovl.apply_options('y_axis', {'mode': 'auto', 'scale': 'log'})
        assert ovl.ylim[0] < -900.0 and ovl.ylim[1] > 500.0

        # Absorbance + current==Ref + Auto (linear) expands to frame sample (OD 1.0 & -0.301)
        ovl.apply_options('y_axis', {'mode': 'auto', 'scale': 'linear'})
        ovl.apply_options('reference_scale', {'mode': 'absorbance', 'wavelength': 550, 'delta': 0})
        ovl.update(ref.spectrum, [sample], current_item=ref, reference=ref)
        assert ovl.ylim[0] < -0.30 and ovl.ylim[1] > 1.0

        # Implicit current baseline (no explicit ref) also expands Auto Y
        ovl.update(ref.spectrum, [sample], current_item=ref, reference=None)
        assert ovl.ylim[0] < -0.30 and ovl.ylim[1] > 1.0

        # Non-ref flat ND filter (0.25x ref) keeps its own Auto Y bounds
        ovl.apply_options('reference_scale', {'mode': 'ratio', 'wavelength': 550, 'delta': 0})
        ovl.update(quarter.spectrum, [ref, sample], current_item=quarter, reference=ref)
        assert ovl.ylim == pytest.approx((0.0, 0.5))
    finally:
        ovl.destroy()


def test_overlay_dark_cue_omitted_footer_and_title_width_clamping():
    _wls, dark_i, ref_i, sig_i = _make_optical_trio()
    partial = CapturedSpectrum(
        spectrum=make_spectrum({w: 200.0 for w in range(420, 481, 10)}, name='Partial'),
        visible=True,
    )
    neg = CapturedSpectrum(
        spectrum=make_spectrum({w: -50.0 for w in range(400, 701, 10)}, name='NegOnly'),
        visible=True,
    )
    disjoint = CapturedSpectrum(
        spectrum=make_spectrum({w: 500.0 for w in range(860, 951, 10)}, name='Disjoint'),
        visible=True,
    )
    canvas = make_canvas()
    ovl = GraphOverlay(canvas)
    try:
        # Single-curve −dark cue present with SD on, absent with SD off or inspecting dark
        ovl.update(sig_i.spectrum, [], current_item=sig_i, dark=dark_i)
        assert '−dark' in canvas.axis.get_title()
        ovl.apply_options('display', {'raw_data': False, 'subtract_dark': False, 'show_legend': True})
        assert '−dark' not in canvas.axis.get_title()
        ovl.apply_options('display', {'raw_data': False, 'subtract_dark': True, 'show_legend': True})
        ovl.update(dark_i.spectrum, [sig_i], current_item=dark_i, dark=dark_i)
        assert '−dark' not in canvas.axis.get_title()

        # Transform-omitted count in title and italic footer in legend
        ovl.apply_options('reference_scale', {'mode': 'match', 'wavelength': 600, 'delta': 5.0})
        ovl.update(sig_i.spectrum, [ref_i, partial, neg],
                   current_item=sig_i, reference=ref_i, dark=dark_i)
        title = canvas.axis.get_title()
        assert '2/4' in title and '−dark' in title
        texts = ovl._legend.get_texts()
        assert texts[-1].get_text() == '(2 omitted)'
        assert texts[-1].get_fontstyle() == 'italic'

        # Single omitted curve shows 0/1 cue
        ovl.apply_options('reference_scale', {'mode': 'peak', 'wavelength': 550, 'delta': 0.0})
        ovl.update(neg.spectrum, [], current_item=neg, dark=None)
        assert '0/1 plotted' in canvas.axis.get_title()
    finally:
        ovl.destroy()

    # Narrow figure with long title (omitted + mixed exposures + −dark + disjoint) never clips
    from matplotlib.figure import Figure  # pylint: disable=import-outside-toplevel
    fig = Figure(figsize=(3.5, 2.5), dpi=100)
    fig.add_subplot(111)
    fig.set_layout_engine('compressed')
    agg = FigureCanvasAgg(fig)
    long_exp = CapturedSpectrum(
        spectrum=replace(ref_i.spectrum, time=100.0, name='LongExp'),
        visible=True,
    )
    ovl_narrow = GraphOverlay(
        agg,
        options={'reference_scale': {'mode': 'match', 'wavelength': 600, 'delta': 5.0}},
    )
    try:
        ovl_narrow.update(disjoint.spectrum, [ref_i, long_exp, partial, neg],
                          current_item=disjoint, reference=ref_i, dark=dark_i)
        agg.draw()
        ovl_narrow._on_resize()
        agg.draw()
        renderer = agg.get_renderer()
        tbb = fig.axes[0].title.get_window_extent(renderer)
        fbb = fig.bbox
        assert tbb.x0 >= fbb.x0 - 0.5 and tbb.x1 <= fbb.x1 + 0.5

        # Shrinking even narrower re-fits cleanly without clipping
        fig.set_size_inches(2.2, 2.2)
        agg.draw()
        ovl_narrow._on_resize()
        agg.draw()
        tbb2 = fig.axes[0].title.get_window_extent(agg.get_renderer())
        fbb2 = fig.bbox
        assert tbb2.x0 >= fbb2.x0 - 0.5 and tbb2.x1 <= fbb2.x1 + 0.5
        assert len(fig.axes[0].get_title()) < len(
            'Overlay (2/5 spectra, mixed exposures, −dark; current has no dark overlap)'
        )
    finally:
        ovl_narrow.destroy()


def test_masked_cursor_readout_raw_and_all_omitted():
    _wls, dark_i, ref_i, _sig_i = _make_optical_trio()
    raw_wls = [399.25, 499.75, 600.5]
    raw_ref_spec = replace(
        ref_i.spectrum,
        spd={400: 110.0, 500: 100.0, 600: 110.0},
        wavelengths_raw=raw_wls,
        spd_raw=[110.0, 100.0, 110.0],
        name='RawRef',
    )
    raw_dark_spec = replace(
        dark_i.spectrum,
        spd={400: 100.0, 500: 100.0, 600: 100.0},
        wavelengths_raw=raw_wls,
        spd_raw=[100.0, 100.0, 100.0],
        name='RawDark',
    )
    below_spec = replace(
        dark_i.spectrum,
        spd={400: 80.0, 500: 80.0, 600: 80.0},
        wavelengths_raw=raw_wls,
        spd_raw=[80.0, 80.0, 80.0],
        name='BelowDark',
    )
    raw_ref = CapturedSpectrum(spectrum=raw_ref_spec, visible=False)
    raw_dark = CapturedSpectrum(spectrum=raw_dark_spec, visible=False)
    below = CapturedSpectrum(spectrum=below_spec, visible=True)

    canvas = make_canvas()
    agg = FigureCanvasAgg(canvas.figure)
    ovl = GraphOverlay(
        canvas,
        below.spectrum,
        options={
            'reference_scale': {'mode': 'absorbance', 'wavelength': 550, 'delta': 0.0},
            'display': {'raw_data': True, 'subtract_dark': True, 'show_legend': True},
        },
        current_item=below,
        reference=raw_ref,
        dark=raw_dark,
    )
    try:
        agg.draw()
        # All-omitted current curve (below dark alone in absorbance) inside raw range
        ovl.on_motion(_motion(canvas.axis, 500.0))
        agg.draw()
        assert ovl._cursor.visible is True
        assert ovl._cursor.tooltip_text() == 'λ: 499.75 nm\n(masked)'
        assert ovl._cursor._dot is None or ovl._cursor._dot.get_visible() is False
        assert ovl._cursor._vline.get_visible() is True

        # Outside raw range -> hidden cleanly
        ovl.on_motion(_motion(canvas.axis, 200.0))
        agg.draw()
        assert ovl._cursor.visible is False
    finally:
        ovl.destroy()
