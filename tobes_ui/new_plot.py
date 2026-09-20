#!/usr/bin/env python3
"""New plot window for tobes, learning from wavelength_calibration"""

import pprint # pylint: disable=unused-import
import sys
import tkinter as tk
from tkinter import ttk, messagebox


import numpy as np
import matplotlib
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
import matplotlib.patches as mpatches
from scipy.signal import find_peaks

from tobes_ui.calibration.common import ToolTip
from tobes_ui.calibration.strong_lines_control import StrongLinesControl
from tobes_ui.calibration.integration_control import IntegrationControl
from tobes_ui.calibration.sampling_control import SamplingControl
from tobes_ui.calibration.peak_detection_control import PeakDetectionControl
from tobes_ui.calibration.reference_match_control import ReferenceMatchControl
from tobes_ui.calibration.wavelength_editor import WavelengthEditor
from tobes_ui.calibration.wavelength_save_dialog import WavelengthCalibrationSaveDialog
from tobes_ui.calibration.x_axis_control import XAxisControl
from tobes_ui.calibration.x_axis_zoom_control import XAxisZoomControl
from tobes_ui.common import AttrDict, SlidingMax, SpectrumAggregator
from tobes_ui.common_gui import CommonGUI
from tobes_ui.logger import LogLevel, configure_logging, LOGGER, set_level
from tobes_ui.spectrometer import ExposureMode, Spectrometer
from tobes_ui.strong_lines_container import StrongLinesContainer
from tobes_ui.types import GraphType, RefreshType


class PlotGUI(CommonGUI):
    """New plot GUI."""

    def __init__(self, root, spectrometer, initial_data=None, graph_type=GraphType.SPECTRUM,
                 refresh_type=RefreshType.DISABLED, file_template=None, history_size=50):
        if not initial_data:
            initial_data = []

        super().__init__(root, spectrometer, "Plot window")

        self._graph_type = graph_type
        # FIXME: file_template, history_size
        # FIXME: more here.

        self._set_refresh_type(refresh_type if spectrometer else RefreshType.DISABLED)

    def _setup_ui(self):
        pass # FIXME

    def _process_spectrum(self, spectrum, usable):
        """Processes captured spectrum"""
        #if 'integration_control' in self._ui_elements:
        #    self._ui_elements.integration_control.integration_time = spectrum.time
        #spectrum.spd = {1: 1}  # Optimization to save some time, because we don't use `spd`
        #self._spectrum = self._spectrum_agg.add(spectrum)
        #self._update_plot(spectrum=True)
        print(f'Got spectrum with status: {spectrum.status}, usable: {usable}')  # FIXME: ehm...

    def _on_capture_stop(self):
        """Event that runs when capture ist stopped in refresh loop."""
        # FIXME: nothing here


if __name__ == "__main__":
    def main():
        """Zee main(), like in C"""
        matplotlib.use('TkAgg')

        configure_logging(LogLevel.DEBUG)
        set_level(LogLevel.INFO, 'oceanoptics')  # way less noisy, TY

        try:
            spectrometer = Spectrometer.create("oo:")
        except Exception as ex: # pylint: disable=broad-exception-caught
            print("No spectrometer available", ex)
            sys.exit(1)

        if not spectrometer.supports_wavelength_calibration():
            print("Spectrometer doesn't support WL calibration.")
            sys.exit(2)

        root = tk.Tk()
        PlotGUI(root,
                spectrometer=spectrometer,
                initial_data=[],
                graph_type=GraphType.LINE,
                refresh_type=RefreshType.ONESHOT)
        root.mainloop()

    main()
