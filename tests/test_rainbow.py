"""Unit tests for configurable rainbow strips, CIE observers, and custom Nx1 images."""

import logging

import numpy as np
from PIL import Image
import pytest

from tobes_ui.app_settings import AppSettings
from tobes_ui.graphs import GraphSpectrum
from tobes_ui.logger import LOGGER
from tobes_ui.rainbow import get_rainbow_for_range
from tobes_ui.rainbow_source import (
    RAINBOW_MODES,
    get_rainbow_strip,
    load_custom_rainbow_image,
    validate_custom_rainbow_image,
)
from tobes_ui.plot_view import PlotAreaWidgets
from tobes_ui.types import GraphType

from tests.gui_helpers import make_headless_plot_gui
from tests.test_graph_options import make_canvas, make_spectrum

# pylint: disable=missing-function-docstring,protected-access


def _make_nx1_png(path, width: int = 8) -> None:
    """Create a horizontal N×1 RGB gradient PNG from blue to red."""
    row = np.zeros((1, width, 3), dtype=np.uint8)
    row[0, :, 0] = np.linspace(0, 255, width, dtype=np.uint8)
    row[0, :, 2] = np.linspace(255, 0, width, dtype=np.uint8)
    Image.fromarray(row, mode='RGB').save(path)


def test_rainbow_strip_default_and_cie_observers():
    default = get_rainbow_strip(350, 810, mode='default')
    expected = get_rainbow_for_range(350, 810)
    assert np.array_equal(default, expected)

    cie_modes = [mode for mode, _label in RAINBOW_MODES if mode.startswith('cie_')]
    assert set(cie_modes) == {'cie_1931_2', 'cie_1964_10', 'cie_2015_2', 'cie_2015_10'}

    strips = {}
    for mode in cie_modes:
        strip = get_rainbow_strip(350, 810, mode=mode)
        assert strip.ndim == 3 and strip.shape[0] == 1 and strip.shape[2] == 3
        assert strip.shape[1] == expected.shape[1]
        assert not np.isnan(strip).any()
        assert strip.min() >= 0.0 and strip.max() <= 1.0
        # Outside 380..780 nm padded black
        assert np.all(strip[0, :50] == 0.0)
        assert np.all(strip[0, -50:] == 0.0)
        strips[mode] = strip

    # CIE 1931 2° and CIE 2015 2° visibly differ, whereas CIE 2015 2° tracks built-in closely
    assert not np.allclose(strips['cie_1931_2'], strips['cie_2015_2'], atol=1e-2)
    assert np.allclose(strips['cie_2015_2'], expected, atol=2e-2)


def test_custom_rainbow_image_validation_loading_and_fallback(tmp_path, caplog):
    valid_path = tmp_path / 'gradient.png'
    _make_nx1_png(valid_path, width=11)

    loaded = load_custom_rainbow_image(valid_path)
    assert loaded.shape == (1, 11, 3)
    assert loaded[0, 0].tolist() == pytest.approx([0.0, 0.0, 1.0])
    assert loaded[0, -1].tolist() == pytest.approx([1.0, 0.0, 0.0])
    assert validate_custom_rainbow_image(f'  {valid_path}  ') == str(valid_path)

    resampled = get_rainbow_strip(360, 800, mode='custom', image_path=str(valid_path))
    assert resampled.shape == get_rainbow_for_range(360, 800).shape
    # At 380 nm -> blue edge, at 780 nm -> red edge, outside padded black
    idx_380 = (380 - 360) * 5
    idx_780 = (780 - 360) * 5
    assert resampled[0, 0].tolist() == [0.0, 0.0, 0.0]
    assert resampled[0, -1].tolist() == [0.0, 0.0, 0.0]
    assert resampled[0, idx_380].tolist() == pytest.approx([0.0, 0.0, 1.0], abs=0.05)
    assert resampled[0, idx_780].tolist() == pytest.approx([1.0, 0.0, 0.0], abs=0.05)

    # Reject non-Nx1 dimensions, 1x1, empty path, and missing/corrupt files
    tall = tmp_path / 'tall.png'
    Image.new('RGB', (16, 4)).save(tall)
    tiny = tmp_path / 'tiny.png'
    Image.new('RGB', (1, 1)).save(tiny)
    corrupt = tmp_path / 'bad.png'
    corrupt.write_bytes(b'not an image')

    for bad_input, msg_part in (
        ('', 'must not be empty'),
        (tmp_path / 'missing.png', 'Cannot read'),
        (tall, 'Nx1'),
        (tiny, 'Nx1'),
        (corrupt, 'Cannot read'),
    ):
        with pytest.raises(ValueError, match=msg_part):
            validate_custom_rainbow_image(bad_input)

    # Runtime fallback logs a warning and returns default strip
    with caplog.at_level(logging.WARNING, logger=LOGGER.name):
        fallback = get_rainbow_strip(380, 780, mode='custom', image_path=str(tall))
        assert np.array_equal(fallback, get_rainbow_for_range(380, 780))
    assert any('Falling back to default rainbow' in r.message for r in caplog.records)


def test_graph_spectrum_and_plot_gui_apply_rainbow_source_live(tmp_path):
    custom_png = tmp_path / 'custom.png'
    _make_nx1_png(custom_png, width=5)

    canvas = make_canvas()
    spec = make_spectrum({wl: 100.0 for wl in range(380, 781, 10)}, name='rainbow-test')
    gui = make_headless_plot_gui(
        graph=None,
        graph_type=None,
        plot_area=PlotAreaWidgets(plot_canvas=canvas),
    )
    gui._state.add_loaded(None, spec, dirty=False)

    # Start with CIE 1931 2° configured before switching to GraphType.SPECTRUM
    gui.apply_app_settings(AppSettings(rainbow_mode='cie_1931_2'), persist=False)
    gui.action_set_graph_type(GraphType.SPECTRUM)
    assert isinstance(gui._graph, GraphSpectrum)
    arr_cie = np.array(gui._graph._im.get_array(), copy=True)
    assert np.allclose(arr_cie, get_rainbow_strip(380, 780, mode='cie_1931_2'))

    # No-op set_rainbow_source returns False
    assert gui._graph.set_rainbow_source('cie_1931_2', '') is False

    # Updating to custom image via apply_app_settings updates _im and triggers redraw
    canvas.draw_idle_calls = 0
    gui.apply_app_settings(
        AppSettings(rainbow_mode='custom', rainbow_image_path=str(custom_png)),
        persist=False,
    )
    arr_custom = np.array(gui._graph._im.get_array(), copy=True)
    assert np.allclose(
        arr_custom,
        get_rainbow_strip(380, 780, mode='custom', image_path=str(custom_png)),
    )
    assert canvas.draw_idle_calls == 1


def test_graph_apply_app_settings_hook_and_spectrum_constructor(tmp_path):
    from tobes_ui.graphs import GraphLine  # pylint: disable=import-outside-toplevel

    line = GraphLine(make_canvas())
    assert line.apply_app_settings(AppSettings(rainbow_mode='cie_1964_10')) is False

    custom_png = tmp_path / 'init_custom.png'
    _make_nx1_png(custom_png, width=6)
    spec = make_spectrum({wl: 50.0 for wl in range(380, 781, 10)}, name='direct-settings')
    settings = AppSettings(rainbow_mode='custom', rainbow_image_path=str(custom_png))
    sg = GraphSpectrum(make_canvas(), spectrum=spec, app_settings=settings)
    arr = np.array(sg._im.get_array(), copy=True)
    assert np.allclose(
        arr, get_rainbow_strip(380, 780, mode='custom', image_path=str(custom_png))
    )
    assert sg.apply_app_settings(settings) is False
    assert sg.apply_app_settings(AppSettings(rainbow_mode='cie_1931_2')) is True


def test_rainbow_exact_sample_grid_and_endpoints():
    from tobes_ui.rainbow import (  # pylint: disable=import-outside-toplevel
        DATA,
        END,
        OVERSAMPLE,
        START,
    )

    expected_width = (END - START) * OVERSAMPLE + 1
    assert DATA.shape == (1, expected_width, 3)

    default = get_rainbow_for_range(START, END)
    assert default.shape == (1, expected_width, 3)
    assert np.array_equal(default, DATA)
    assert np.any(default[0, -1] > 0.0)

    # No floating-point np.arange overshoot on problem ranges
    for lo, hi, expected_len in (
        (380, 780, 2001),
        (380, 781, 2006),
        (340, 1010, 3351),
    ):
        assert get_rainbow_for_range(lo, hi).shape == (1, expected_len, 3)
        assert get_rainbow_strip(lo, hi, mode='cie_2015_2').shape == (1, expected_len, 3)

    # Inverted ranges return empty strips
    assert get_rainbow_for_range(400, 380).shape == (1, 0, 3)
    assert get_rainbow_strip(400, 380, mode='cie_2015_2').shape == (1, 0, 3)

    cie_2015_2 = get_rainbow_strip(START, END, mode='cie_2015_2')
    assert cie_2015_2.shape == (1, expected_width, 3)
    assert np.allclose(cie_2015_2, DATA, atol=1e-6)
