"""Unit tests for OceanOpticsSpectrometer dark-count and nonlinearity corrections."""

# pylint: disable=missing-function-docstring,missing-class-docstring,protected-access

import sys
import threading
import types

import numpy as np
import pytest

from tobes_ui.common import AttrDict
from tobes_ui.spectrometer import ExposureMode


def _import_oceanoptics(monkeypatch):
    fake_sb = types.ModuleType('seabreeze')
    fake_sb_spec = types.ModuleType('seabreeze.spectrometers')
    fake_sb.spectrometers = fake_sb_spec
    monkeypatch.setitem(sys.modules, 'seabreeze', fake_sb)
    monkeypatch.setitem(sys.modules, 'seabreeze.spectrometers', fake_sb_spec)

    from tobes_ui.spectrometers.oceanoptics import (  # pylint: disable=import-outside-toplevel
        OceanOpticsProperties,
        OceanOpticsSpectrometer,
    )
    return OceanOpticsProperties, OceanOpticsSpectrometer


def _capture_one_frame(  # pylint: disable=too-many-arguments
    monkeypatch,
    wavelengths,
    intensities,
    *,
    dark_pixels,
    first_pixel,
    correct_dark_counts,
    correct_nonlinearity,
    nonlinearity_coeffs=None,
    max_intensity=65535.0,
):
    properties_cls, spec_cls = _import_oceanoptics(monkeypatch)

    class _RawDevice:
        model = 'FLMS'
        serial_number = 'FLMS00001'
        integration_time_micros_limits = (1000, 5000000)

        def integration_time_micros(self, _it):
            pass

        def spectrum(self):
            return np.asarray(wavelengths, dtype=float), np.asarray(intensities, dtype=float)

    oo = object.__new__(spec_cls)
    oo._props_lock = threading.RLock()
    oo._stop_event = threading.Event()
    oo._integration_time_set = 10000
    oo._consts = AttrDict({
        'dark_pixels': list(dark_pixels),
        'first_pixel': first_pixel,
        'max_intensity': max_intensity,
        'nonlinearity_coeffs': nonlinearity_coeffs,
        'wavelength_range': range(400, 405),
    })
    oo._props = properties_cls(
        exposure_mode=ExposureMode.MANUAL,
        exposure_time=10000,
        auto_max_iterations=4,
        correct_dark_counts=correct_dark_counts,
        correct_nonlinearity=correct_nonlinearity,
        max_fps=0.0,
        auto_max_threshold=0.8,
    )
    oo._spectrometer = _RawDevice()

    emitted = []

    def _collect(spectrum, _usable):
        emitted.append(spectrum)
        return False

    oo.stream_data(_collect)
    assert len(emitted) == 1
    return emitted[0]


def test_oceanoptics_stream_no_correction_preserves_raw(monkeypatch):
    wls = [390.0, 395.0, 400.0, 401.0, 402.0, 403.0]
    raw = [100.0, 100.0, 90.0, 100.0, 110.0, 200.0]
    spec = _capture_one_frame(
        monkeypatch,
        wls,
        raw,
        dark_pixels=[0, 1],
        first_pixel=2,
        correct_dark_counts=False,
        correct_nonlinearity=False,
    )
    assert spec.spd_raw == pytest.approx([90.0, 100.0, 110.0, 200.0])
    assert [spec.spd[wl] for wl in (400, 401, 402, 403)] == pytest.approx(
        [90.0, 100.0, 110.0, 200.0]
    )


def test_oceanoptics_dark_subtraction_preserves_negatives_and_is_unbiased(monkeypatch):
    wls = [390.0, 395.0, 400.0, 401.0, 402.0, 403.0]
    # Dark mean is 100.0; active noise is symmetric around 100.0
    raw = [98.0, 102.0, 90.0, 95.0, 105.0, 110.0]
    spec = _capture_one_frame(
        monkeypatch,
        wls,
        raw,
        dark_pixels=[0, 1],
        first_pixel=2,
        correct_dark_counts=True,
        correct_nonlinearity=False,
    )
    assert spec.spd_raw == pytest.approx([-10.0, -5.0, 5.0, 10.0])
    assert [spec.spd[wl] for wl in (400, 401, 402, 403)] == pytest.approx(
        [-10.0, -5.0, 5.0, 10.0]
    )
    assert np.mean(spec.spd_raw) == pytest.approx(0.0)
    assert np.mean(list(spec.spd.values())) == pytest.approx(0.0)


def test_oceanoptics_dark_and_nonlinearity_preserves_negatives(monkeypatch):
    wls = [390.0, 395.0, 400.0, 401.0, 402.0, 403.0]
    raw = [100.0, 100.0, 80.0, 90.0, 110.0, 200.0]
    coeffs = np.poly1d([1e-6, 1.0])
    spec = _capture_one_frame(
        monkeypatch,
        wls,
        raw,
        dark_pixels=[0, 1],
        first_pixel=2,
        correct_dark_counts=True,
        correct_nonlinearity=True,
        nonlinearity_coeffs=coeffs,
    )
    shifted = np.array([-20.0, -10.0, 10.0, 100.0])
    expected = shifted / np.polyval(coeffs, shifted)
    assert spec.spd_raw == pytest.approx(expected)
    assert spec.spd_raw[0] < 0.0
    assert spec.spd_raw[1] < 0.0


def test_oceanoptics_dark_and_nonlinearity_none_and_order_zero(monkeypatch):
    wls = [390.0, 395.0, 400.0, 401.0, 402.0]
    raw = [100.0, 100.0, 85.0, 100.0, 115.0]

    spec_none = _capture_one_frame(
        monkeypatch,
        wls,
        raw,
        dark_pixels=[0, 1],
        first_pixel=2,
        correct_dark_counts=True,
        correct_nonlinearity=True,
        nonlinearity_coeffs=None,
    )
    assert spec_none.spd_raw == pytest.approx([-15.0, 0.0, 15.0])

    spec_order0 = _capture_one_frame(
        monkeypatch,
        wls,
        raw,
        dark_pixels=[0, 1],
        first_pixel=2,
        correct_dark_counts=True,
        correct_nonlinearity=True,
        nonlinearity_coeffs=np.poly1d([2.0]),
    )
    assert spec_order0.spd_raw == pytest.approx([-7.5, 0.0, 7.5])


def test_oceanoptics_nonlinearity_only_matches_dark_referenced_formula(monkeypatch):
    wls = [390.0, 395.0, 400.0, 401.0, 402.0, 403.0]
    raw = [100.0, 100.0, 80.0, 100.0, 150.0, 500.0]
    coeffs = np.poly1d([1e-6, 1.0])
    spec = _capture_one_frame(
        monkeypatch,
        wls,
        raw,
        dark_pixels=[0, 1],
        first_pixel=2,
        correct_dark_counts=False,
        correct_nonlinearity=True,
        nonlinearity_coeffs=coeffs,
    )
    shifted = np.array([80.0, 100.0, 150.0, 500.0]) - 100.0
    expected = shifted / np.polyval(coeffs, shifted) + 100.0
    assert spec.spd_raw == pytest.approx(expected)
