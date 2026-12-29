"""Tests for Spectrum.series()/bounds() caching and NumPy JSON serialization."""

# pylint: disable=missing-function-docstring

import copy
from dataclasses import FrozenInstanceError, replace
from datetime import datetime
import json

import numpy as np
import pytest

from tobes_ui.common import SpectrumAggregator, SpectrumSmoother
from tobes_ui.history_treeview import HistoryColumn
from tobes_ui.spectrometer import (
    BasicInfo,
    ExposureMode,
    ExposureStatus,
    Spectrum,
    SpectrumBounds,
)


def _make_spectrum(
    spd=None,
    wavelengths_raw=None,
    spd_raw=None,
    meta=None,
) -> Spectrum:
    if spd is None:
        spd = {400: 10.0, 500: 50.0, 600: 25.0}
    if wavelengths_raw is None:
        wavelengths_raw = list(spd.keys())
    if spd_raw is None:
        spd_raw = list(spd.values())
    wl_range = range(min(spd), max(spd)) if spd else range(380, 780)
    return Spectrum(
        status=ExposureStatus.NORMAL,
        exposure=ExposureMode.MANUAL,
        time=12.5,
        spd=spd,
        wavelength_range=wl_range,
        wavelengths_raw=wavelengths_raw,
        spd_raw=spd_raw,
        ts=datetime(2026, 1, 2, 3, 4, 5),
        name='sample',
        y_axis='Counts',
        device='fake',
        meta=meta if meta is not None else {},
    )


def test_spd_series_sorts_caches_and_is_read_only():
    spec = _make_spectrum(spd={700: 20.0, 400: 0.0, 550: 80.0})

    s1 = spec.series()
    s2 = spec.series()
    assert s1 is s2
    assert not s1.empty
    np.testing.assert_array_equal(s1.wavelengths, [400.0, 550.0, 700.0])
    np.testing.assert_array_equal(s1.values, [0.0, 80.0, 20.0])
    assert s1.bounds == SpectrumBounds(
        x_min=400.0, x_max=700.0, y_min=0.0, y_min_pos=20.0, y_max=80.0
    )
    assert spec.bounds() == s1.bounds

    with pytest.raises(ValueError):
        s1.wavelengths[0] = 999.0
    with pytest.raises(ValueError):
        s1.values[0] = 999.0


def test_spd_series_empty_and_non_positive_y_min_pos():
    empty = _make_spectrum(spd={})
    s_empty = empty.series()
    assert s_empty.empty is True
    assert s_empty.bounds is None
    assert empty.bounds() is None
    assert len(s_empty.wavelengths) == 0
    assert len(s_empty.values) == 0

    non_pos = _make_spectrum(spd={400: -5.0, 500: 0.0})
    b = non_pos.bounds()
    assert b == SpectrumBounds(
        x_min=400.0, x_max=500.0, y_min=-5.0, y_min_pos=None, y_max=0.0
    )


def test_raw_series_handles_ndarrays_strings_unsorted_and_mismatched_lengths():
    spec = _make_spectrum(
        wavelengths_raw=['600.5', '400.25', '500.75'],
        spd_raw=np.array([30.0, 10.0, 90.0], dtype=np.float32),
    )

    r1 = spec.series(raw=True)
    r2 = spec.series(raw=True)
    assert r1 is r2
    np.testing.assert_array_almost_equal(r1.wavelengths, [400.25, 500.75, 600.5])
    np.testing.assert_array_almost_equal(r1.values, [10.0, 90.0, 30.0])
    assert r1.bounds == SpectrumBounds(
        x_min=400.25, x_max=600.5, y_min=10.0, y_min_pos=10.0, y_max=90.0
    )
    assert spec.bounds(raw=True) == r1.bounds

    # Empty ndarray does not raise array-truthiness ValueError
    empty_raw = _make_spectrum(
        wavelengths_raw=np.array([]),
        spd_raw=np.array([]),
    )
    assert empty_raw.series(raw=True).empty is True
    assert empty_raw.bounds(raw=True) is None

    # Mismatched lengths truncate safely
    mismatched = _make_spectrum(
        wavelengths_raw=[400.0, 500.0, 600.0],
        spd_raw=[1.0, 2.0],
    )
    sm = mismatched.series(raw=True)
    np.testing.assert_array_equal(sm.wavelengths, [400.0, 500.0])
    np.testing.assert_array_equal(sm.values, [1.0, 2.0])


def test_frozen_spectrum_cache_across_copy_and_replace():
    orig = _make_spectrum(
        spd={400: 10.0, 600: 20.0},
        wavelengths_raw=[400.1, 600.1],
        spd_raw=[10.0, 20.0],
    )
    orig_spd = orig.series(raw=False)
    orig_raw = orig.series(raw=True)

    # Direct attribute assignment is rejected
    with pytest.raises(FrozenInstanceError):
        orig.name = 'nope'  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        orig.spd = {400: 1.0}  # type: ignore[misc]

    # Passthrough shallow copy and deepcopy work on frozen cached instances
    cloned = copy.copy(orig)
    assert cloned.series(raw=False) is orig_spd
    assert cloned.series(raw=True) is orig_raw

    deep = copy.deepcopy(orig)
    assert deep == orig
    assert deep.bounds(raw=False).y_max == 20.0

    # Deriving a modified Spectrum via replace() starts with fresh caches
    updated = replace(
        orig,
        spd={400: 100.0, 600: 200.0},
        spd_raw=np.array([100.0, 200.0]),
    )
    assert updated.bounds(raw=False).y_max == 200.0
    assert updated.bounds(raw=True).y_max == 200.0
    assert orig.bounds(raw=False).y_max == 20.0
    assert orig.bounds(raw=True).y_max == 20.0

    # Replacing wavelengths_raw alone recomputes raw bounds cleanly
    shifted = replace(updated, wavelengths_raw=[350.0, 750.0])
    assert shifted.bounds(raw=True).x_min == 350.0
    assert shifted.bounds(raw=True).x_max == 750.0


def test_basic_info_and_history_column_are_frozen():
    info = BasicInfo(
        device_type=None,
        device_id='dev1',
        wavelength_range=range(380, 780),
        exposure_mode=ExposureMode.MANUAL,
        time=10.0,
    )
    with pytest.raises(FrozenInstanceError):
        info.device_id = 'dev2'  # type: ignore[misc]

    col = HistoryColumn(
        text='V', anchor='center', width=24, stretch=False, reader=lambda _e: ''
    )
    with pytest.raises(FrozenInstanceError):
        col.width = 30  # type: ignore[misc]


def test_to_spectral_distribution_raw_mode():
    spec = _make_spectrum(
        spd={400: 1.0, 500: 2.0, 600: 3.0},
        wavelengths_raw=[405.5, 505.5, 605.5],
        spd_raw=[10.0, 20.0, 30.0],
    )
    sd_raw = spec.to_spectral_distribution(raw=True)
    np.testing.assert_array_almost_equal(sd_raw.wavelengths, [405.5, 505.5, 605.5])
    np.testing.assert_array_almost_equal(sd_raw.values, [10.0, 20.0, 30.0])


def test_to_json_roundtrip_after_aggregator_and_smoother_and_legacy_wavelengths_raw():
    s1 = _make_spectrum(
        spd={400: 10.0, 500: 20.0, 600: 30.0},
        wavelengths_raw=[400.0, 500.0, 600.0],
        spd_raw=[10.0, 20.0, 30.0],
        meta={'count': np.int64(3), 'scale': np.float32(1.5)},
    )
    s2 = _make_spectrum(
        spd={400: 30.0, 500: 40.0, 600: 50.0},
        wavelengths_raw=[400.0, 500.0, 600.0],
        spd_raw=[30.0, 40.0, 50.0],
    )

    agg = SpectrumAggregator(2, 'avg')
    agg.add(s1)
    aggregated = agg.add(s2)

    sm = SpectrumSmoother(1, 'boxcar')
    smoothed = sm.add(aggregated)
    assert isinstance(smoothed.spd_raw, np.ndarray)

    # Must serialize cleanly even with ndarray spd_raw and numpy scalars
    raw_json = smoothed.to_json()
    reloaded = Spectrum.from_json(raw_json)
    assert reloaded.spd_raw == pytest.approx(smoothed.spd_raw.tolist())
    assert reloaded.spd == pytest.approx(smoothed.spd)

    # Legacy JSON without wavelengths_raw populates ints (not strings)
    legacy = json.loads(s1.to_json())
    del legacy['wavelengths_raw']
    del legacy['spd_raw']
    from_legacy = Spectrum.from_json(json.dumps(legacy))
    assert from_legacy.wavelengths_raw == [400, 500, 600]
    assert all(isinstance(w, int) for w in from_legacy.wavelengths_raw)


def test_series_finite_only_bounds_and_non_finite_json():
    gapped = _make_spectrum(
        wavelengths_raw=[400.0, 450.0, 500.0, 550.0, 600.0],
        spd_raw=[float('nan'), -5.0, float('inf'), 25.0, float('-inf')],
    )
    sg = gapped.series(raw=True)
    assert not sg.empty
    assert sg.bounds == SpectrumBounds(
        x_min=450.0, x_max=550.0, y_min=-5.0, y_min_pos=25.0, y_max=25.0
    )

    all_bad = _make_spectrum(
        wavelengths_raw=[400.0, 500.0],
        spd_raw=[float('nan'), float('inf')],
    )
    sb = all_bad.series(raw=True)
    assert sb.empty is True
    assert sb.bounds is None
    assert len(sb.wavelengths) == 0 and len(sb.values) == 0

    raw_json = _make_spectrum().to_json().replace('50.0', 'NaN', 1)
    with pytest.raises(ValueError, match='non-finite JSON constant'):
        Spectrum.from_json(raw_json)
    inf_json = _make_spectrum().to_json().replace('50.0', 'Infinity', 1)
    with pytest.raises(ValueError, match='non-finite JSON constant'):
        Spectrum.from_json(inf_json)
