"""Tests for DPI- and font-metric sizing in WavelengthCalibrationGUI."""

import os
from pathlib import Path
import tkinter as tk
from tkinter import font as tkfont

import pytest

from tobes_ui.spectrometers.fake import FakeSpectrometer
from tobes_ui.wavelength_calibration import (
    WavelengthCalibrationGUI,
    _measure_column_width,
)
from tobes_ui.window_state import WindowStateStore

REPO_ROOT = Path(__file__).resolve().parent.parent
CALI_SAMPLE = REPO_ROOT / 'examples' / 'cali-sample.json'


def _make_root() -> tk.Tk:
    root = tk.Tk()
    root.overrideredirect(True)
    root.geometry('1280x960+0+0')
    return root


@pytest.mark.skipif(not os.environ.get('DISPLAY'), reason='Requires X11 DISPLAY (xvfb-run)')
def test_measure_column_width_covers_heading_and_sample() -> None:
    """Measured width exceeds both heading and sample strings and grows with font size."""
    root = _make_root()
    try:
        small_font = tkfont.Font(root=root, family='DejaVu Sans', size=9)
        large_font = tkfont.Font(root=root, family='DejaVu Sans', size=16)

        w_sample = _measure_column_width(small_font, small_font, 'Init', '-9.999999e-09')
        assert w_sample > small_font.measure('-9.999999e-09')

        w_heading = _measure_column_width(small_font, small_font, 'Long Heading', '1')
        assert w_heading > small_font.measure('Long Heading')

        w_large = _measure_column_width(large_font, large_font, 'Init', '-9.999999e-09')
        assert w_large > w_sample
    finally:
        root.destroy()


@pytest.mark.skipif(not os.environ.get('DISPLAY'), reason='Requires X11 DISPLAY (xvfb-run)')
def test_wlc_gui_scales_tables_and_status_with_font_metrics() -> None:
    """WLC Treeview columns and status frame fit sample values and scale with font size."""
    root = _make_root()
    body_font = tkfont.nametofont('TkDefaultFont')
    orig_size = int(body_font.cget('size'))
    spec = FakeSpectrometer(str(CALI_SAMPLE))
    spec.property_set('randomize_by', 0.0)
    gui = WavelengthCalibrationGUI(
        root,
        spec,
        window_geometry_mode='off',
        window_state_store=WindowStateStore(),
    )
    try:
        root.update_idletasks()
        root.update()

        ui = gui._ui_elements  # pylint: disable=protected-access
        cal_tree = ui.calibration_points_table
        poly_tree = ui.polyfit_table
        status_frame = ui.status_frame

        linespace = max(12, int(body_font.metrics('linespace')))
        assert int(cal_tree.column('wl', 'width')) >= body_font.measure('1000.000000')
        assert int(cal_tree.column('new_wl', 'width')) >= body_font.measure('1000.000000')
        assert int(poly_tree.column('initial', 'width')) >= body_font.measure('-9.999999e-09')
        assert int(poly_tree.column('current', 'width')) >= body_font.measure('-9.999999e-09')
        assert int(status_frame.cget('height')) >= 4 * linespace

        poly_total = sum(
            int(poly_tree.column(col, 'width'))
            for col in ('parameter', 'initial', 'current')
        )
        left_frame = status_frame.master
        assert left_frame.winfo_width() >= poly_total

        base_poly_w = int(poly_tree.column('initial', 'width'))
        base_status_h = int(status_frame.cget('height'))

        bigger = orig_size + 5 if orig_size > 0 else orig_size - 7
        body_font.configure(size=bigger)
        gui._apply_font_metrics()  # pylint: disable=protected-access
        root.update_idletasks()

        assert int(poly_tree.column('initial', 'width')) > base_poly_w
        assert int(status_frame.cget('height')) > base_status_h
    finally:
        body_font.configure(size=orig_size)
        gui.close()
