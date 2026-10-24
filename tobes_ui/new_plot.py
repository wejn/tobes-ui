#!/usr/bin/env python3
"""New plot window for tobes, learning from wavelength_calibration"""

from datetime import datetime
import pprint # pylint: disable=unused-import
import sys
import time
import tkinter as tk
from tkinter import ttk

import matplotlib
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from tobes_ui.calibration.common import ToolTip
from tobes_ui.calibration.capture_control import CaptureControl
from tobes_ui.calibration.integration_control import IntegrationControl
from tobes_ui.calibration.sampling_control import SamplingControl
from tobes_ui.calibration.smoothing_control import SmoothingControl
from tobes_ui.calibration.x_axis_zoom_control import XAxisZoomControl
from tobes_ui.common_gui import CommonGUI
from tobes_ui.graphs import GraphLine, GraphSpectrum
from tobes_ui.logger import LogLevel, configure_logging, LOGGER, set_level
from tobes_ui.spectrometer import ExposureMode, Spectrometer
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

        self._graph_type = None
        self._graph = None
        if 'graph_type_dropdown' in self._ui_elements:
            self._ui_elements.graph_type_dropdown.set_active(graph_type)
        self.action_set_graph_type(graph_type)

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
        main_frame = self._setup_main_frame(self._root)
        main_frame.grid(row=1, column=0, sticky="nsew")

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
                [
                    ('graph_type_dropdown', GraphTypeDropdown),
                    ('graph_options_toggle_button', GraphOptionsToggleButton),
                ],
                [AppOptionsButton, PowerButton],
        ]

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

            for _ti, tool in enumerate(group):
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

        uie = self._ui_elements

        uie.main_frame = main_frame

        uie.history_frame = tk.Frame(main_frame, bg="lightblue", width=200)  # FIXME

        plot_and_opt_frame = CollapsiblePanedWindow(main_frame, orient="vertical")
        plot_and_opt_frame.grid(row=0, column=0, sticky="nsew")
        uie.plot_and_opt_frame = plot_and_opt_frame

        uie.graph_options_frame = tk.Frame(plot_and_opt_frame, bg="lightgreen", height=200)  # FIXME
        uie.capture_options_frame = self._setup_capture_options_frame(plot_and_opt_frame)
        uie.plot_frame = self._setup_plot_frame(plot_and_opt_frame)

        plot_and_opt_frame.set_main(uie.plot_frame)
        main_frame.set_main(plot_and_opt_frame)

        return main_frame

    def _setup_plot_frame(self, parent):
        plot_frame = tk.Frame(parent)
        plot_frame.grid(row=0, column=0, sticky='nsew')
        plot_frame.update_idletasks() # necessary for rightsizing of plot window

        uie = self._ui_elements

        uie.plot = self._setup_plot(plot_frame)
        uie.plot.grid(row=1, column=0, sticky='nsew')
        # Note: alt for rightsizing is to set padx=1,pady=1 on the plot, and then clear it after()

        # When mouse over, set focus...
        uie.plot.bind('<Enter>', lambda _event: self._ui_elements.plot.focus_set())

        canvas = self._ui_elements.plot_canvas
        axis = canvas.figure.axes[0]
        uie.xaxis_zoom = XAxisZoomControl(plot_frame, canvas, axis)
        uie.xaxis_zoom.grid(row=2, column=0, sticky='nsew', padx=0, pady=0)

        plot_frame.grid_columnconfigure(0, weight=1)
        plot_frame.grid_rowconfigure(1, weight=1)

        return plot_frame

    def _setup_plot(self, parent):
        matplotlib.pyplot.rcParams.update({'figure.autolayout': True})

        fig = Figure()
        axis = fig.add_subplot(111)

        # Placeholder
        axis.plot([380, 780], [0, 0], 'b-', linewidth=1)
        axis.set_ylim(bottom=0, top=1000*1.02)
        axis.set_xlabel('Wavelength (nm)')
        axis.set_ylabel('Counts')
        axis.set_title('Spectral Data')
        axis.grid(True, alpha=0.3)
        axis.set_aspect('auto')

        canvas = FigureCanvasTkAgg(fig, parent)
        canvas.draw()

        fig.set_layout_engine('compressed')

        # FIXME: enable these when ready
        #canvas.mpl_connect('scroll_event', self._on_plot_scroll)
        #canvas.mpl_connect('motion_notify_event', self._on_motion)
        #canvas.mpl_connect('key_press_event', self._on_keypress)

        self._ui_elements.plot_canvas = canvas

        return canvas.get_tk_widget()

    def _setup_capture_options_frame(self, parent):
        cof_outer = tk.Frame(parent)
        cof_outer.grid(row=0, column=0, sticky='nsew', padx=5, pady=5)
        cof_outer.grid_columnconfigure(0, weight=1)

        vsep = Separator(cof_outer, orient="horizontal")
        vsep.grid(row=0, column=0, sticky='ew')

        cof = tk.Frame(cof_outer)
        cof.grid(row=1, column=0, sticky='nsew', padx=5, pady=5)

        if self._refresh_type == RefreshType.DISABLED:
            cof.grid_columnconfigure(0, weight=1)
            cof.grid_rowconfigure(1, weight=1)

            l = ttk.Label(cof,
                          text="No spectrometer, no options.",
                          justify=tk.CENTER,
                          anchor='center')
            l.grid(row=0, column=0, sticky='nsew')
            return cof_outer

        sm = self._spectrometer
        if sm.property_get('exposure_mode') == ExposureMode.MANUAL:
            initial_ic = sm.property_get('exposure_time') / 1000
        else:
            initial_ic = None
        smp = sm.properties()
        disabled_minmax = True
        if 'auto_max_exposure_time' in smp and 'auto_min_exposure_time' in smp:
            disabled_minmax = False
        controls = {
            'integration_control': IntegrationControl(cof, initial_ic=initial_ic,
                                                      disabled_minmax=disabled_minmax,
                                                      on_change=self._apply_integration_ctrl),
            'sampling_control': SamplingControl(cof,
                                                on_change=self._apply_sampling_ctrl),
            'smoothing_control': SmoothingControl(cof,
                                                  on_change=self._apply_smoothing_ctrl),
        }

        # If the SM has at least one of the properties
        props = sm.properties()
        if 'max_fps' in props or 'correct_dark_counts' in props or 'correct_nonlinearity' in props:
            initial_cc = {
                    'correct_dark_counts': sm.property_getdef('correct_dark_counts', False),
                    'correct_nonlinearity': sm.property_getdef('correct_nonlinearity', False),
                    'max_fps': sm.property_getdef('max_fps', 1000),
            }
            controls.update({
                'capture_control': CaptureControl(cof, initial_data=initial_cc,
                                                  on_change=self._apply_capture_ctrl),
            })

        col = 0
        for _name, control in controls.items():
            control.grid(column=col, row=0, sticky="news", padx=5, pady=5)
            control.grid_columnconfigure(col, weight=1)
            col += 1

        self._ui_elements.update(controls)

        def _cf_on_resize(event):
            row = 0
            col = 0

            width = 0

            # TODO: issue with this is that when you start new row, the width can stretch
            # (because when the cell on the next row is wider, it ends up stretching the
            # cell in all rows -- preceding and following)

            for _name, control in controls.items():
                if width + control.winfo_reqwidth() + 10 > event.width:
                    row += 1
                    col = 0
                    width = 0
                control.grid(column=col, row=row, sticky="news", padx=5, pady=5)
                control.grid_columnconfigure(col, weight=1)
                col += 1
                width += control.winfo_reqwidth() + 10

            # FIXME: changing height doesn't change the sash position (and should)


        cof.bind('<Configure>', _cf_on_resize)

        # FIXME

        return cof_outer

    def _setup_bottom_frame(self, parent):
        frame = tk.Frame(parent)

        frame.grid_columnconfigure(0, weight=1)

        uie = self._ui_elements

        uie.status_label = ttk.Label(frame, text="", justify=tk.LEFT,
                                                   anchor='nw')
        uie.status_label.grid(row=0, column=0, sticky="nsew", padx=5)
        self._update_status('Initializing...')
        ToolTip(uie.status_label,
                text=lambda: 'Status: ' + uie.status_label.cget('text'), above=True)

        uie.acquisition_label = ttk.Label(frame, text="n/a", justify=tk.LEFT,
                                                          anchor='nw')
        uie.acquisition_label.grid(row=0, column=1, sticky="nsew", padx=5)
        ToolTip(uie.acquisition_label,
                text=lambda: 'Acquisition status: ' + uie.acquisition_label.cget('text'),
                above=True)

        uie.integration_label = ttk.Label(frame, text="n/a", justify=tk.LEFT,
                                                          anchor='nw')
        uie.integration_label.grid(row=0, column=2, sticky="nsew", padx=5)
        ToolTip(uie.integration_label,
                text=lambda: 'Integration time: ' + uie.integration_label.cget('text'),
                above=True)

        uie.history_label = ttk.Label(frame, text="0/0", justify=tk.LEFT,
                                                          anchor='nw')
        uie.history_label.grid(row=0, column=3, sticky="nsew", padx=5)
        ToolTip(uie.history_label,
                text=lambda: 'Acquisition history: ' + uie.history_label.cget('text'),
                above=True)

        return frame

    def _process_spectrum(self, spectrum, usable):
        """Processes captured spectrum"""
        super()._process_spectrum(spectrum, usable)

        now_str = str(datetime.now()).split(' ')[1]
        if not usable:
            self._update_status(
                    f"[@{now_str}] Got unusable {spectrum.status} spectrum (exp: {spectrum.time}),"
                    " skip.")
            return
        self._update_status(f"[@{now_str}] A new {spectrum.status} spectra appears.")
        if 'acquisition_label' in self._ui_elements:
            self._ui_elements.acquisition_label.config(text=spectrum.status)
        if 'integration_label' in self._ui_elements:
            self._ui_elements.integration_label.config(text=f'{spectrum.time} ms')
        # FIXME: if auto-snap enabled, add to history here.
        if 'history_label' in self._ui_elements:
            self._ui_elements.history_label.config(text='0/0+m')  # FIXME
        #self._update_plot(spectrum=True)  # FIXME

        b4 = time.monotonic()
        self._graph.update(self._spectrum)  # FIXME: temp
        LOGGER.debug('Graph update took: %.4fs', time.monotonic()-b4)

        # Note: if we mark plot dirty and fire after_idle() event here, to earmark we should
        # update spectrum, we just might work around slow redraw: as long as the update plot
        # atomically clears the flag (could even be counter). Which would then help us not
        # plot for each spectra (if there's backlog).

    def _apply_capture_ctrl(self, data):
        """Applies capture control data to spectrometer"""
        LOGGER.debug(data)
        props = self._spectrometer.properties()
        updates = {}
        trash_agg_sm = False
        for k, v in data.items():
            if k in props:
                if props[k] != v and k != 'max_fps':
                    trash_agg_sm = True
                updates[k] = v
        self._spectrometer.properties_set_many(updates)
        if trash_agg_sm:
            self._spectrum_agg_sm.clear()  # trash the aggregator / smoother

    def _apply_sampling_ctrl(self, data):
        """Applies Sampling Control data"""
        LOGGER.debug(data)
        super()._apply_sampling_ctrl(data)

        #self._update_plot(spectrum=True) # FIXME

    def _apply_smoothing_ctrl(self, data):
        """Applies Smoothing Control data"""
        LOGGER.debug(data)
        super()._apply_smoothing_ctrl(data)

        #self._update_plot(spectrum=True) # FIXME

    def _on_capture_stop(self):
        """Event that runs when capture ist stopped in refresh loop."""
        self.action_set_refresh(self._refresh_type)  # Make sure the UI is consistent.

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
        if ('plot_and_opt_frame' not in self._ui_elements or
            'capture_options_frame' not in self._ui_elements):
            LOGGER.debug("no plot+opt frame / capture options frame")
            return

        if show:
            self._ui_elements.plot_and_opt_frame.set_collapsible(
                    self._ui_elements.capture_options_frame)
            # Poor man's radio button
            if 'graph_options_toggle_button' in self._ui_elements:
                self._ui_elements.graph_options_toggle_button.set_state(False)
        else:
            self._ui_elements.plot_and_opt_frame.set_collapsible(None)

    def action_show_graph_options_panel(self, show):
        """Show/hide graph options panel."""
        if ('plot_and_opt_frame' not in self._ui_elements or
            'graph_options_frame' not in self._ui_elements):
            LOGGER.debug("no plot+opt frame / graph options frame")
            return

        if show:
            self._ui_elements.plot_and_opt_frame.set_collapsible(
                    self._ui_elements.graph_options_frame)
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

    def action_set_graph_type(self, value : GraphType):
        """Set graph type"""
        LOGGER.debug("%s", value)
        if value == self._graph_type:
            return

        # FIXME: proper implementation
        if self._graph is not None:
            self._graph.destroy()
            self._graph = None
        self._ui_elements.plot_canvas.figure.axes[0].clear() # FIXME: maybe clear all axes etc?
        self._ui_elements.plot_canvas.figure.axes[0].set_aspect('auto')
        match value:
            case GraphType.LINE:
                self._graph = GraphLine(
                        canvas=self._ui_elements.plot_canvas,
                        axis=None,
                        spectrum=self._spectrum)
                # FIXME: more?

            case GraphType.SPECTRUM:
                self._graph = GraphSpectrum(
                        canvas=self._ui_elements.plot_canvas,
                        axis=None,
                        spectrum=self._spectrum)
                # FIXME: more?

            case _:  # default case... (FIXME)
                self._graph = GraphLine(
                        canvas=self._ui_elements.plot_canvas,
                        axis=None,
                        spectrum=self._spectrum) # FIXME: temp
        self._graph_type = value


if __name__ == "__main__":
    # pylint: disable=duplicate-code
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

        root = tk.Tk()
        PlotGUI(root,
                spectrometer=spectrometer,
                initial_data=[],
                graph_type=GraphType.LINE,
                refresh_type=RefreshType.ONESHOT)
        root.mainloop()

    main()
