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
from tobes_ui.ui_elements import (
        AppOptionsButton,
        CaptureOptionsToggleButton,
        CollapsiblePanedWindow,
        ClearButton,
        GraphTypeDropdown,
        GraphOptionsToggleButton,
        HistoryToggleButton,
        NameButton,
        OneShotButton,
        PlotSaveButton,
        PowerButton,
        RawSaveButton,
        RefreshToggleButton,
        RemoveButton,
        Separator,
)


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

        if 'refresh_toggle_button' in self._ui_elements:
            self._ui_elements.refresh_toggle_button.set_state(
                    refresh_type == RefreshType.CONTINUOUS)
        self._set_refresh_type(
                refresh_type if spectrometer else RefreshType.DISABLED)

    def _setup_ui(self):
        self._root.grid_rowconfigure(0, weight=0)
        self._root.grid_rowconfigure(1, weight=1)
        self._root.grid_rowconfigure(2, weight=0)

        self._root.grid_columnconfigure(0, weight=1)

        # Icon frame...
        icon_frame = self._setup_icon_frame(self._root)
        icon_frame.grid(row=0, column=0, sticky="ew")

        # Main frame ...
        main = self._setup_main_frame(self._root)
        main.grid(row=1, column=0, sticky="nsew")

        bottom_frame = self._setup_bottom_frame(self._root)
        bottom_frame.grid(row=2, column=0, sticky="ew")

    def _setup_icon_frame(self, parent):
        frame = tk.Frame(parent)

        capture_group = []
        if self.refresh_type != RefreshType.DISABLED:
            capture_group = [
                    ('capture_options_toggle_button', CaptureOptionsToggleButton),
                    ('refresh_toggle_button', RefreshToggleButton),
                    OneShotButton,
            ]
        tool_groups = [
                [NameButton, PlotSaveButton, RawSaveButton],
                [HistoryToggleButton],
                capture_group + [RemoveButton, ClearButton],
                [GraphTypeDropdown, ('graph_options_toggle_button', GraphOptionsToggleButton)],
                [AppOptionsButton, PowerButton],
        ]
        # FIXME: CaptureOptionsButton, GraphOptionsButton should be radio toggles instead

        col = 0

        for gi, group in enumerate(tool_groups):
            if gi != 0:
                if gi == len(tool_groups)-1:
                    stretch_sep = tk.Frame(frame)
                    stretch_sep.grid(row=0, column=col, sticky='nsew')
                    frame.grid_columnconfigure(col, weight=1)
                    col += 1
                else:
                    sep = Separator(frame)
                    sep.grid(row=0, column=col, sticky='ns', padx=3, pady=2)
                    col += 1

            for ti, tool in enumerate(group):
                ui_element = None
                if isinstance(tool, tuple):
                    ui_element, tool = tool

                t = tool(frame, plot_window=self)

                if ui_element:
                    self._ui_elements[ui_element] = t

                t.grid(row=0, column=col, padx=1, pady=1)
                col += 1

        return frame

    def _setup_main_frame(self, parent):
        main_frame = CollapsiblePanedWindow(parent, orient="horizontal")
        main_frame.grid(row=0, column=0, sticky="nsew")
        self._ui_elements.main_frame = main_frame

        self._ui_elements.history_frame = tk.Frame(main_frame, bg="lightblue", width=200)  # FIXME
        plot_and_opt_frame = CollapsiblePanedWindow(main_frame, orient="vertical")
        plot_and_opt_frame.grid(row=0, column=0, sticky="nsew")
        self._ui_elements.plot_and_opt_frame = plot_and_opt_frame

        self._ui_elements.graph_options_frame = tk.Frame(plot_and_opt_frame, bg="lightgreen", height=200)  # FIXME
        self._ui_elements.capture_options_frame = tk.Frame(plot_and_opt_frame, bg="#ffaaaa", height=180)  # FIXME
        self._ui_elements.plot_frame = tk.Frame(plot_and_opt_frame, bg="white")

        plot_and_opt_frame.set_main(self._ui_elements.plot_frame)
        main_frame.set_main(plot_and_opt_frame)

        return main_frame

    def _setup_bottom_frame(self, parent):
        frame = tk.Frame(parent)

        frame.grid_columnconfigure(0, weight=1)

        self._ui_elements.status_label = ttk.Label(frame, text="", justify=tk.LEFT,
                                                   anchor='nw')
        self._ui_elements.status_label.grid(row=0, column=0, sticky="nsew", padx=5)
        self._update_status('Initializing...')
        ToolTip(self._ui_elements.status_label,
                text=lambda: 'Status: ' + self._ui_elements.status_label.cget('text'), above=True)

        self._ui_elements.acquisition_label = ttk.Label(frame, text="n/a", justify=tk.LEFT,
                                                          anchor='nw')
        self._ui_elements.acquisition_label.grid(row=0, column=1, sticky="nsew", padx=5)
        ToolTip(self._ui_elements.acquisition_label,
                text=lambda: 'Acquisition status: ' + self._ui_elements.acquisition_label.cget('text'), above=True)

        self._ui_elements.integration_label = ttk.Label(frame, text="n/a", justify=tk.LEFT,
                                                          anchor='nw')
        self._ui_elements.integration_label.grid(row=0, column=2, sticky="nsew", padx=5)
        ToolTip(self._ui_elements.integration_label,
                text=lambda: 'Integration time: ' + self._ui_elements.integration_label.cget('text'), above=True)

        self._ui_elements.history_label = ttk.Label(frame, text="0/0", justify=tk.LEFT,
                                                          anchor='nw')
        self._ui_elements.history_label.grid(row=0, column=3, sticky="nsew", padx=5)
        ToolTip(self._ui_elements.history_label,
                text=lambda: 'Acquisition history: ' + self._ui_elements.history_label.cget('text'), above=True)

        return frame

    def _process_spectrum(self, spectrum, usable):
        """Processes captured spectrum"""
        #if 'integration_control' in self._ui_elements:
        #    self._ui_elements.integration_control.integration_time = spectrum.time
        #spectrum.spd = {1: 1}  # Optimization to save some time, because we don't use `spd`
        #self._spectrum = self._spectrum_agg.add(spectrum)
        #self._update_plot(spectrum=True)
        print(f'Got spectrum with status: {spectrum.status}, usable: {usable}')  # FIXME: ehm...
        if 'acquisition_label' in self._ui_elements:
            self._ui_elements.acquisition_label.config(text=spectrum.status)
        if 'integration_label' in self._ui_elements:
            self._ui_elements.integration_label.config(text=f'{spectrum.time} ms')
        #if 'history_label' in self._ui_elements:
        #    self._ui_elements.history_label.config(text='...')

    def _on_capture_stop(self):
        """Event that runs when capture ist stopped in refresh loop."""
        # nothing here (for now?)

    def action_show_history_panel(self, show):
        """Show/hide history panel."""
        if 'main_frame' not in self._ui_elements or 'history_frame' not in self._ui_elements:
            LOGGER.debug("no main frame / history frame")
            return

        if show:
            self._ui_elements.main_frame.set_collapsible(self._ui_elements.history_frame)
        else:
            self._ui_elements.main_frame.set_collapsible(None)

    def action_show_capture_options_panel(self, show):
        """Show/hide capture options panel."""
        if 'plot_and_opt_frame' not in self._ui_elements or 'capture_options_frame' not in self._ui_elements:
            LOGGER.debug("no plot+opt frame / capture options frame")
            return

        if show:
            self._ui_elements.plot_and_opt_frame.set_collapsible(self._ui_elements.capture_options_frame)
            # Poor man's radio button
            if 'graph_options_toggle_button' in self._ui_elements:
                self._ui_elements.graph_options_toggle_button.set_state(False)
        else:
            self._ui_elements.plot_and_opt_frame.set_collapsible(None)

    def action_show_graph_options_panel(self, show):
        """Show/hide graph options panel."""
        if 'plot_and_opt_frame' not in self._ui_elements or 'graph_options_frame' not in self._ui_elements:
            LOGGER.debug("no plot+opt frame / graph options frame")
            return

        if show:
            self._ui_elements.plot_and_opt_frame.set_collapsible(self._ui_elements.graph_options_frame)
            # Poor man's radio button
            if 'capture_options_toggle_button' in self._ui_elements:
                self._ui_elements.capture_options_toggle_button.set_state(False)
        else:
            self._ui_elements.plot_and_opt_frame.set_collapsible(None)

    def action_quit(self):
        """Quit button action handler"""
        # FIXME: Maybe conditional (on unsaved spectra)?
        LOGGER.debug("Quitting...")
        self._update_status('Quitting...')
        self._on_close()

    def action_set_refresh(self, value : RefreshType):
        """Set refresh to value."""
        if 'refresh_toggle_button' in self._ui_elements:
            self._ui_elements.refresh_toggle_button.set_state(
                    value == RefreshType.CONTINUOUS)
        self._set_refresh_type(value)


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
