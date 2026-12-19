"""Unit tests for TM-30-18 CES01-CES99 colorimetry calculations."""

from pathlib import Path
import warnings

import colour
import numpy as np
import pytest

from tobes_ui.ces import CES_BAR_COLORS, CES_COUNT, CES_LABELS, evaluate_ces
from tobes_ui.loader import Loader

from tests.test_graph_options import make_spectrum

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
