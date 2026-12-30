#!/usr/bin/env python3
"""Calibration for Ocean Optics spectrometer"""

# pylint: disable=fixme,too-many-instance-attributes,too-many-locals,too-many-branches,too-many-statements,too-many-lines

import pprint # pylint: disable=unused-import
import sys
import tkinter as tk
from tkinter import font as tkfont, ttk, messagebox


import numpy as np
import matplotlib
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
import matplotlib.patches as mpatches
from scipy.signal import find_peaks

from tobes_ui.tooltip import ToolTip
from tobes_ui.calibration.wavelength_editor import WavelengthEditor
from tobes_ui.calibration.wavelength_save_dialog import WavelengthCalibrationSaveDialog
from tobes_ui.calibration.x_axis_control import XAxisControl
from tobes_ui.controls.strong_lines import StrongLinesControl
from tobes_ui.controls.integration import IntegrationControl
from tobes_ui.controls.sampling import SamplingControl
from tobes_ui.controls.smoothing import SmoothingControl
from tobes_ui.controls.peak_detection import PeakDetectionControl
from tobes_ui.controls.reference_match import ReferenceMatchControl
from tobes_ui.controls.x_axis_zoom import XAxisZoomControl
from tobes_ui.app_settings import (
    DEFAULT_WINDOW_GEOMETRY_MODE,
    default_window_state_path,
)
from tobes_ui.common import AttrDict, SlidingMax
from tobes_ui.common_gui import (
    AcquisitionCallbacks,
    AcquisitionRunner,
    SpectrumPipeline,
    attach_tk_canvas_size_sync,
    attach_window_dpi_awareness,
    close_window,
    configure_default_styles,
    create_hidpi_root,
    set_status_label,
    sync_tk_canvas_size,
)
from tobes_ui.cursor_layout import place_annotation_in_axes
from tobes_ui.logger import LogLevel, configure_logging, LOGGER, set_level
from tobes_ui.spectrometer import Spectrometer
from tobes_ui.strong_lines_container import StrongLinesContainer
from tobes_ui.types import RefreshType
from tobes_ui.window_state import (
    WindowStateStore,
    apply_window_maximized,
    restore_window_geometry,
)
from tobes_ui.wrap_frame import WrapFrame


def _measure_column_width(
    body_font,
    heading_font,
    heading: str,
    sample: str,
) -> int:
    """Compute a DPI- and font-aware Treeview column width covering heading and sample."""
    linespace = max(12, int(body_font.metrics('linespace')))
    pad = max(12, int(round(linespace * 0.6)))
    return max(int(heading_font.measure(heading)), int(body_font.measure(sample))) + pad


class WavelengthCalibrationGUI: # pylint: disable=too-few-public-methods
    """GUI for Ocean spectrometer wavelength calibration."""

    WINDOW_TITLE = "Wavelength Calibration :: tobes-ui"

    def __init__(
        self,
        root,
        spectrometer,
        *,
        window_geometry_mode: str = DEFAULT_WINDOW_GEOMETRY_MODE,
        window_state_store: WindowStateStore | None = None,
    ):
        if not spectrometer.supports_wavelength_calibration():
            raise ValueError("Spectrometer doesn't support WL calibration.")

        initial_polyfit = spectrometer.read_wavelength_calibration()
        self._initial_polyfit = np.array(initial_polyfit)  # Current pixel -> wavelength polynomial
        self._new_polyfit = None  # New (calibrated) pixel -> wavelength polynomial
        self._new_polyfit_stats = None  # New polyfit stats
        self._x_axis_type = None  # Type of x axis coords (initial, fixed, new)
        self._x_axis_idx = None  # polyfit for the x axis (index for each pixel)

        self._y_axis_max = SlidingMax(5)
        self._strong_lines = StrongLinesContainer({})
        self._peak_detector = None  # callable to detect peaks in spectrum data
        self._peaks = []  # list of peaks detected, indexed against spd_raw, not phys pixels
        self._calibration_points = {} # dict of pixels with new wl assigned to them

        self._x_axis_limits = None  # current x axis limits (min, max)
        self._ref_match_delta = [3, 3]  # reference match delta (minus_nm, plus_nm)

        self._annot_lims = None  # (xlim, ylim) for which annot was set up
        self._annot_side: tuple[int, int] | None = None
        self._sash_initialized = False

        spectrometer.property_set('max_fps', 0)

        self._root = root
        self._ui_elements = AttrDict()
        self._spectrum = None
        self._pipeline = SpectrumPipeline(raw_only=True)
        callbacks = AcquisitionCallbacks(
            self._process_spectrum,
            self._on_capture_stop,
            self._update_status,
            self._pipeline.reset,
        )
        self._acquisition = AcquisitionRunner(root, spectrometer, callbacks)
        store = (
            window_state_store
            if window_state_store is not None
            else (
                WindowStateStore(path=default_window_state_path())
                if window_geometry_mode != 'off'
                else WindowStateStore()
            )
        )
        tracker, restore_maximized = restore_window_geometry(
            root,
            self.WINDOW_TITLE,
            self._on_close,
            window_key='calibration',
            mode=window_geometry_mode,
            store=store,
        )
        self._window_state = (window_geometry_mode, store, tracker)
        configure_default_styles(self._root)
        self._setup_ui()
        if restore_maximized:
            apply_window_maximized(self._root, True)
        self._update_status('Ready.')
        self._acquisition.start()

    @property
    def _spectrometer(self):
        return self._acquisition.spectrometer

    @property
    def refresh_type(self) -> RefreshType:
        """Current capture refresh mode."""
        return self._acquisition.refresh_type

    def _update_status(self, message):
        set_status_label(self._ui_elements.get('status_label'), message)

    def _save_window_state(self) -> None:
        mode, store, tracker = self._window_state
        if mode == 'off':
            return
        geom = tracker.capture(include_position=mode == 'size_and_position')
        if geom is None:
            return
        store.set('calibration', geom)
        try:
            store.save()
        except OSError as exc:
            LOGGER.warning("Failed to save calibration window state: %s", exc)

    def close(self):
        """Public idempotent shutdown entry point."""
        self._on_close()

    def _on_close(self):
        close_window(self._root, self._acquisition, before_close=self._save_window_state)

    def _apply_font_metrics(self) -> None:
        """Size Treeview columns and status frame from active Tk font metrics."""
        body_font = tkfont.nametofont('TkDefaultFont')
        try:
            heading_font = tkfont.nametofont('TkHeadingFont')
        except tk.TclError:
            heading_font = body_font
        linespace = max(12, int(body_font.metrics('linespace')))

        cal_tree = self._ui_elements.get('calibration_points_table')
        if cal_tree is not None:
            cal_specs = (
                ('pixel', 'pixel', '99999', False),
                ('wl', 'wl', '1000.000000', True),
                ('new_wl', 'new_wl', '1000.000000', True),
            )
            for col, heading, sample, stretch in cal_specs:
                width = _measure_column_width(body_font, heading_font, heading, sample)
                cal_tree.column(col, width=width, minwidth=width, stretch=stretch)

        poly_tree = self._ui_elements.get('polyfit_table')
        if poly_tree is not None:
            poly_specs = (
                ('parameter', 'Param', 'Serr', False),
                ('initial', 'Initial', '-9.999999e-09', True),
                ('current', 'Current', '-9.999999e-09', True),
            )
            for col, heading, sample, stretch in poly_specs:
                width = _measure_column_width(body_font, heading_font, heading, sample)
                poly_tree.column(col, width=width, minwidth=width, stretch=stretch)

        status_frame = self._ui_elements.get('status_frame')
        if status_frame is not None:
            status_frame.configure(height=max(72, int(round(linespace * 4.5))))

    def _setup_ui(self):
        self._root.grid_rowconfigure(0, weight=1)
        self._root.grid_columnconfigure(0, weight=1)

        paned_window = tk.PanedWindow(self._root, orient=tk.HORIZONTAL, sashrelief=tk.RAISED)
        paned_window.grid(row=0, column=0, sticky='nsew')

        left_frame = self._setup_left_frame(paned_window)
        right_frame = self._setup_right_frame(paned_window)

        paned_window.add(left_frame)
        paned_window.add(right_frame)

        self._sash_initialized = False

        def _pw_on_resize(_event):
            total_width = paned_window.winfo_width()
            if total_width <= 1:
                return
            left_req = left_frame.winfo_reqwidth()
            right_req = right_frame.winfo_reqwidth()
            left_min = min(left_req, max(1, int(total_width * 0.45)))
            right_min = min(right_req, max(1, total_width - left_min))
            paned_window.paneconfig(left_frame, minsize=left_min)
            paned_window.paneconfig(right_frame, minsize=right_min)
            if not self._sash_initialized:
                paned_window.sash_place(0, left_min, 0)
                self._sash_initialized = True
        paned_window.bind('<Configure>', _pw_on_resize)

    def _setup_calibration_points_table(self, parent):
        """Sets up the entire "Calibration Points" table (Treeview)."""
        table_frame = ttk.Frame(parent)
        table_frame.grid(row=0, column=0, sticky="nsew", padx=5, pady=5)
        table_frame.grid_columnconfigure(0, weight=1)
        table_frame.grid_rowconfigure(1, weight=1)

        poly_label = ttk.Label(table_frame, text="Calibration Points")
        poly_label.grid(row=0, column=0, columnspan=2, sticky="n")

        # Create treeview for table
        columns = ('pixel', 'wl', 'new_wl')
        tree = ttk.Treeview(table_frame, columns=columns, show='headings', height=4)

        # Define headings
        tree.heading('pixel', text='pixel')
        tree.heading('wl', text='wl')
        tree.heading('new_wl', text='new_wl')

        # Align columns (widths set by _apply_font_metrics)
        tree.column('pixel', anchor='e')
        tree.column('wl', anchor='e')
        tree.column('new_wl', anchor='e')

        # Scrollbar for table
        scrollbar = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)

        tree.grid(row=1, column=0, sticky="nsew")
        scrollbar.grid(row=1, column=1, sticky="ns")

        def _on_delete(_event):
            """Handler for deleting points from the table."""
            if not tree.selection():
                return

            for item_id in tree.selection():
                pixel, _wl, _new_wl = tree.item(item_id, 'values')
                self._calibration_points.pop(int(pixel), None)

            self._update_calibration_points_table()
            self._update_plot(peaks=True)
            self._update_polyfit_table_and_ui_state()

        def _on_double_click(event):
            """Handler for editing points from the table (or adding arbitrary new ones)."""
            row_id = tree.identify_row(event.y)
            if row_id:
                pixel, _wl, _new_wl = tree.item(row_id, 'values')
                self._add_or_edit_pixel_dialog(int(pixel))
            else:
                self._add_or_edit_pixel_dialog(None)

        tree.bind('<Double-1>', _on_double_click)
        tree.bind('<Delete>', _on_delete)
        tree.bind('<KeyPress-Delete>', _on_delete)

        return tree

    def _setup_polyfit_table(self, parent):
        """Sets up the entire "Polynomial Fit" table (Treeview)"""
        # Polynomial fit
        poly_frame = ttk.Frame(parent)
        poly_frame.grid(row=1, column=0, sticky="ew", padx=5, pady=5)
        poly_frame.grid_columnconfigure(0, weight=1)
        poly_frame.grid_rowconfigure(1, weight=1)

        poly_label = ttk.Label(poly_frame, text="Polynomial Fit")
        poly_label.grid(row=0, column=0, sticky="n")

        poly_table_frame = ttk.Frame(poly_frame)
        poly_table_frame.grid(row=1, column=0, sticky="nsew")
        poly_table_frame.grid_columnconfigure(0, weight=1)
        poly_table_frame.grid_rowconfigure(0, weight=1)

        poly_columns = ('parameter', 'initial', 'current')
        poly_tree = ttk.Treeview(poly_table_frame, columns=poly_columns, show='headings', height=6)

        poly_tree.heading('parameter', text='Param')
        poly_tree.heading('initial', text='Initial')
        poly_tree.heading('current', text='Current')

        # Align columns (widths set by _apply_font_metrics)
        poly_tree.column('parameter', anchor='w')
        poly_tree.column('initial', anchor='e')
        poly_tree.column('current', anchor='e')

        poly_tree.grid(row=0, column=0, sticky="nsew")

        parameters = [
            ('X⁰', f"{self._initial_polyfit[3]:e}"),
            ('X¹', f"{self._initial_polyfit[2]:e}"),
            ('X²', f"{self._initial_polyfit[1]:e}"),
            ('X³', f"{self._initial_polyfit[0]:e}"),
            ('R²',   "    n/a    "),
            ('Serr', "    n/a    ")
        ]
        for param, initial_val in parameters:
            poly_tree.insert('', 'end', values=(param, initial_val, '-'))

        return poly_tree

    def _setup_left_frame(self, parent):
        left_frame = ttk.Frame(parent)
        left_frame.grid_columnconfigure(0, weight=1)
        left_frame.grid_rowconfigure(0, weight=1)

        self._ui_elements.calibration_points_table = self._setup_calibration_points_table(
                left_frame)
        self._update_calibration_points_table()

        self._ui_elements.polyfit_table = self._setup_polyfit_table(left_frame)
        self._update_polyfit_table_and_ui_state()

        # Controls
        controls_frame = ttk.Frame(left_frame)
        controls_frame.grid(row=2, column=0, sticky="ew", padx=5, pady=5)
        controls_frame.columnconfigure(0, weight=0)
        controls_frame.columnconfigure(1, weight=0)
        controls_frame.columnconfigure(2, weight=1)  # spacer
        controls_frame.columnconfigure(3, weight=0)

        self._ui_elements.capture_button = ttk.Button(controls_frame, text="Capture",
                                                      command=self._capture_action)
        self._ui_elements.capture_button.grid(row=0, column=0, padx=5)
        ToolTip(self._ui_elements.capture_button, 'Capture/freeze spectrum from the spectrometer.')

        self._ui_elements.save_button = ttk.Button(controls_frame, text="Save Cali",
                                                   command=self._save_calibration_action,
                                                   state='disabled',
                                                   )
        self._ui_elements.save_button.grid(row=0, column=1, padx=5)
        ToolTip(self._ui_elements.save_button, 'Save the wavelength calibration.')

        self._ui_elements.quit_button = ttk.Button(controls_frame, text="Quit",
                                                   command=self._quit_action)
        self._ui_elements.quit_button.grid(row=0, column=3, padx=5)
        ToolTip(self._ui_elements.quit_button, 'Stop capture and quit the app.')

        # Strong lines
        slc = StrongLinesControl(left_frame)
        slc.on_change = self._apply_strong_line_ctrl
        slc.grid(row=3, column=0, sticky="ew", padx=5)

        status_frame = ttk.LabelFrame(left_frame, height=90, text='Status')
        status_frame.grid(row=4, column=0, sticky="ew", padx=5, pady=5)
        status_frame.grid_propagate(False)
        status_frame.grid_columnconfigure(0, weight=1)
        status_frame.grid_rowconfigure(0, weight=1)
        self._ui_elements.status_frame = status_frame

        self._ui_elements.status_label = ttk.Label(status_frame, text="", justify=tk.LEFT,
                                                   anchor='nw')
        self._ui_elements.status_label.grid(row=0, column=0, sticky="nsew", padx=5)
        self._update_status('Initializing...')
        ToolTip(self._ui_elements.status_label,
                text=lambda: 'Status:\n' + self._ui_elements.status_label.cget('text'), above=True)

        self._apply_font_metrics()
        return left_frame

    def _execute_calibration_save(self, polyfit):
        """Executes calibration coeffs save to the eeprom, then updates UI."""

        if polyfit is None:
            LOGGER.error("No polyfit to save, yet save requested!")
            return

        self._spectrometer.write_wavelength_calibration(polyfit)
        self._update_status('Calibration saved.')

        self._initial_polyfit = polyfit
        self._update_polyfit_table_and_ui_state()
        self._update_calibration_points_table()
        self._apply_x_axis_ctrl({'mode': self._x_axis_type})

    def _save_calibration_action(self):
        """Triggers calibration save dialog."""

        cur_polyfit = self._initial_polyfit
        new_polyfit = self._new_polyfit

        if new_polyfit is None:
            LOGGER.error("No polyfit to save, yet save requested!")
            return

        def do_save():
            LOGGER.info("Current polyfit: %s", cur_polyfit)
            LOGGER.info("New polyfit: %s", new_polyfit)
            self._execute_calibration_save(new_polyfit)

        WavelengthCalibrationSaveDialog(
                parent=self._root,
                current_polyfit=cur_polyfit,
                new_polyfit=new_polyfit,
                on_change=do_save)

    def _recalculate_polyfit_data(self):
        """Recalculates polyfit data based on current calibration points."""
        if len(self._calibration_points) < 5:
            self._new_polyfit = None
            self._new_polyfit_stats = None
            return

        pixels = np.array(list(self._calibration_points.keys()))
        values = np.array(list(self._calibration_points.values()))

        degree = 3
        coeffs = np.polyfit(pixels, values, degree)

        poly = np.poly1d(coeffs)
        values_pred = poly(pixels)
        residuals = values - values_pred

        ss_res = np.sum(residuals ** 2)
        ss_tot = np.sum((values - np.mean(values)) ** 2)
        r_squared = 1 - (ss_res / ss_tot)

        stderr = np.sqrt(ss_res / (len(values) - (degree + 1)))

        self._new_polyfit = coeffs
        self._new_polyfit_stats = [r_squared, stderr]

    def _update_polyfit_table_and_ui_state(self):
        """Updates polyfit table (and UI state) with current data."""
        self._recalculate_polyfit_data()

        tbl = self._ui_elements.polyfit_table
        row_to_id = tbl.get_children()

        if self._new_polyfit is None:
            if 'x_axis_control' in self._ui_elements:
                self._ui_elements.x_axis_control.new_enabled(False)
            if 'save_button' in self._ui_elements:
                self._ui_elements.save_button.config(state='disabled')
            for i in range(0, 6):
                tbl.set(row_to_id[i], column="current", value="-")
            return

        if 'x_axis_control' in self._ui_elements:
            self._ui_elements.x_axis_control.new_enabled(True)
        if 'save_button' in self._ui_elements:
            self._ui_elements.save_button.config(state='normal')
        # Poly
        for i in range(0, 4):
            tbl.set(row_to_id[i], column="initial", value=f"{self._initial_polyfit[3-i]:e}")
            tbl.set(row_to_id[i], column="current", value=f"{self._new_polyfit[3-i]:e}")
        # R^2
        tbl.set(row_to_id[4], column="current", value=f"{self._new_polyfit_stats[0]:e}")
        # Serr
        tbl.set(row_to_id[5], column="current", value=f"{self._new_polyfit_stats[1]:e}")

        if self._x_axis_type == 'new':
            self._apply_x_axis_ctrl({'mode': self._x_axis_type})

    def _update_calibration_points_table(self):
        """Updates calibration points table with current data."""
        tbl = self._ui_elements.calibration_points_table
        tbl.delete(*tbl.get_children())
        for pixel, new_wl in sorted(self._calibration_points.items()):
            cur_wl = np.polyval(self._initial_polyfit, pixel)
            tbl.insert('', 'end', values=(str(pixel), f'{cur_wl:.6f}', f'{new_wl:.6f}'))

    def _apply_strong_line_ctrl(self, data):
        LOGGER.debug("%s", {k: len(v) for k, v in data.items()})
        self._strong_lines = StrongLinesContainer(data)
        self._update_plot(references=True)
        num = len(self._strong_lines)
        if num > 500:
            self._update_status(f'Applied {num} references.\n(Super slow mode engaged.)')
        else:
            self._update_status(f'Applied {num} references.')

    def _quit_action(self):
        """Quit button action handler"""
        quitnow = len(self._calibration_points) < 2
        if quitnow or messagebox.askokcancel("Quit", "Are you sure you want to quit?"):
            LOGGER.debug("Quitting...")
            self._update_status('Quitting...')
            self._on_close()

    def _capture_action(self):
        """Capture button action handler"""
        match self.refresh_type:
            case RefreshType.CONTINUOUS:
                # Stop capture
                LOGGER.debug("Stopping capture...")
                self._acquisition.set_refresh_type(RefreshType.NONE)
                self._ui_elements.capture_button.config(text="Capture")

            case RefreshType.NONE:
                # Start capture
                LOGGER.debug("Starting capture...")
                self._clear_peaks()
                self._acquisition.set_refresh_type(RefreshType.CONTINUOUS)
                self._ui_elements.capture_button.config(text="Freeze")

            case _:
                # Ignore
                LOGGER.debug("unhandled state: %s", self.refresh_type)
                self._update_status(f'unhandled capture state: {self.refresh_type}')

    def _process_spectrum(self, spectrum, usable):
        """Processes captured spectrum"""
        if 'integration_control' in self._ui_elements:
            self._ui_elements.integration_control.integration_time = spectrum.time
        if usable:
            self._spectrum = self._pipeline.push(spectrum)
        self._update_plot(spectrum=True)

    PEAK_COLORS = AttrDict({
            'cali': '#89fe05',  # calibration point (lime green)
            'none': '#929591',  # no matches (grey)
            'single': '#fec615',  # unique match (golden yellow)
            'multi': '#d9544d',  # more than 1 match (pale red)
    })

    def _update_plot(self, spectrum=False, references=False, peaks=False):
        """Updates plot based on X-Axis config and data"""
        if 'plot_canvas' not in self._ui_elements:
            return

        canvas = self._ui_elements.plot_canvas
        fig = canvas.figure
        axis = fig.axes[0]

        xmargin = 5
        ymargin = 1.02

        if self._x_axis_idx is not None:
            idx = self._x_axis_idx
        else:
            idx = self._spectrum.wavelengths_raw

        if spectrum and self._spectrum:

            line = axis.get_lines()[0]

            spd = self._spectrum.spd_raw
            line.set_data(idx, spd)
            axis.set_ylabel(self._spectrum.y_axis)
            axis.set_title(f'Spectral Data ({self._spectrum.ts})')

            axis.set_ylim(bottom=0, top=self._y_axis_max.add(max(spd))*ymargin)

            # Set x axis limits (if need be)
            x_axis_limits = [self._x_axis_idx[0] - xmargin, self._x_axis_idx[-1] + 1 + xmargin]
            if self._x_axis_limits is None or self._x_axis_limits != x_axis_limits:
                axis.set_xlim(*x_axis_limits)
                if 'xaxis_zoom' in self._ui_elements:
                    self._ui_elements.xaxis_zoom.update_limits(xlim=x_axis_limits, reset_zoom=True)
                self._x_axis_limits = x_axis_limits
                references = True  # redraw references on xlimit change

        if (self._spectrum
            and (((spectrum or references) and self.refresh_type != RefreshType.CONTINUOUS)
                 or peaks)):
            # Update peaks (because they depend on spectrum and refs)
            constants = self._spectrometer.constants()
            first_pixel = constants.first_pixel if 'first_pixel' in constants else 0

            def peak_color(pxl):
                """Colors for peaks, from https://xkcd.com/color/rgb/."""
                if pxl+first_pixel in self._calibration_points:
                    return self.PEAK_COLORS.cali

                refs = self._strong_lines.find_in_range(idx[pxl] - self._ref_match_delta[0],
                                                        idx[pxl] + self._ref_match_delta[1])
                match len(refs):
                    case 0:
                        return self.PEAK_COLORS.none
                    case 1:
                        return self.PEAK_COLORS.single
                    case _:
                        return self.PEAK_COLORS.multi

            peak_i = self._peaks
            peak_x = [idx[i] for i in peak_i]
            peak_y = [self._spectrum.spd_raw[i] for i in peak_i]
            peak_c = [peak_color(i) for i in peak_i]
            self._ui_elements.plot_peaks.set_offsets(np.c_[peak_x, peak_y])
            self._ui_elements.plot_peaks.set_facecolor(peak_c)

            if 'plot_legend' in self._ui_elements and len(self._peaks) > 1:
                self._ui_elements.plot_legend.set_visible(True)
            else:
                self._ui_elements.plot_legend.set_visible(False)

        if references:
            ax2 = fig.axes[1]

            # Remove old
            for line in ax2.lines:
                line.remove()

            # Add new, if needed
            ymax = 1000 * ymargin
            xlim = axis.get_xlim()

            if self._x_axis_limits is None:
                valid_x_range = [xlim[0] - xmargin, xlim[1] + xmargin + 1]
            else:
                valid_x_range = [self._x_axis_limits[0] - xmargin,
                                 self._x_axis_limits[1] + xmargin + 1]

            for x_coord, y_coord in zip(*self._strong_lines.plot_data(*valid_x_range)):
                ax2.axvline(x=x_coord, color='gray', ymax=y_coord/ymax, linewidth=1, zorder=0)
            axis.set_xlim(*xlim)

        canvas.draw_idle()

    def _clear_peaks(self):
        LOGGER.debug('go')
        self._peaks = []
        self._update_plot(peaks=True)

    def _detect_peaks(self):
        if self._spectrum is None:
            return

        if self._peak_detector is None:
            LOGGER.warning("bug: no peak detector")
            return

        self._peaks = list(self._peak_detector(self._spectrum.spd_raw))
        LOGGER.debug("Detected %d peaks", len(self._peaks))
        self._update_plot(peaks=True)

    def _on_capture_stop(self):
        """Event that runs when capture ist stopped in refresh loop."""
        self._ui_elements.capture_button.config(text="Capture")  # Make sure the UI is consistent
        self._detect_peaks()

    def _apply_peak_detect_ctrl(self, data):
        """Applies peak detection control data (configures peak finder)"""
        LOGGER.debug(data)

        def peak_detector(where):
            prom_percent = (data['prominence'] / 100) * np.max(where)
            peaks, _ = find_peaks(where, prominence=prom_percent, distance=data['distance'],
                                  wlen=data['window_length'])
            return peaks

        self._peak_detector = peak_detector

        if self.refresh_type == RefreshType.NONE:
            self._detect_peaks()

    def _apply_refmatch_ctrl(self, data):
        """Applies reference match control data"""
        LOGGER.debug(data)
        self._ref_match_delta = [data['delta_minus'], data['delta_plus']]
        self._update_plot(peaks=True)

    def _setup_right_frame(self, parent):
        right_frame = ttk.Frame(parent)

        controls_frame = WrapFrame(right_frame, padx=5, pady=5)
        controls_frame.grid(row=0, column=0, sticky='nsew', padx=5, pady=5)

        initial_ic, disabled_minmax = self._acquisition.initial_integration_config()
        controls = {
            'integration_control': IntegrationControl(
                controls_frame,
                data=initial_ic,
                disabled_minmax=disabled_minmax,
                exposure_limits=self._acquisition.exposure_limits_ms(),
                on_change=self._acquisition.apply_integration_control,
            ),
            'sampling_control': SamplingControl(controls_frame,
                                                on_change=self._apply_sampling_ctrl),
            'reference_match_control': ReferenceMatchControl(controls_frame,
                                                             on_change=self._apply_refmatch_ctrl),
            'x_axis_control': XAxisControl(controls_frame, on_change=self._apply_x_axis_ctrl),
            'peak_detection_control': PeakDetectionControl(controls_frame,
                                                           on_change=self._apply_peak_detect_ctrl),
            'smoothing_control': SmoothingControl(controls_frame,
                                                  on_change=self._apply_smoothing_ctrl),
        }

        self._ui_elements.update(controls)
        controls_frame.add_many(controls.values())

        self._apply_x_axis_ctrl(controls['x_axis_control'].controls_state)
        self._apply_peak_detect_ctrl(controls['peak_detection_control'].controls_state)
        self._apply_refmatch_ctrl(controls['reference_match_control'].controls_state)

        self._ui_elements.plot = self._setup_plot(right_frame)
        self._ui_elements.plot.grid(row=1, column=0, sticky='nsew')

        # When mouse over, set focus...
        self._ui_elements.plot.bind('<Enter>', lambda _event: self._ui_elements.plot.focus_set())

        canvas = self._ui_elements.plot_canvas
        axis = canvas.figure.axes[0]
        self._ui_elements.xaxis_zoom = XAxisZoomControl(right_frame, canvas, axis)
        self._ui_elements.xaxis_zoom.grid(row=2, column=0, sticky='nsew', padx=5, pady=5)

        right_frame.grid_columnconfigure(0, weight=1)
        right_frame.grid_rowconfigure(1, weight=1)

        return right_frame

    def _apply_sampling_ctrl(self, data):
        """Applies Sampling Control data"""
        LOGGER.debug(data)
        self._spectrum = self._pipeline.apply_sampling(data)

        self._update_plot(spectrum=True)
        if self.refresh_type == RefreshType.NONE:
            self._detect_peaks()

    def _apply_smoothing_ctrl(self, data):
        """Applies Smoothing Control data"""
        LOGGER.debug(data)
        self._spectrum = self._pipeline.apply_smoothing(data)

        self._update_plot(spectrum=True)
        if self.refresh_type == RefreshType.NONE:
            self._detect_peaks()

    def _apply_x_axis_ctrl(self, data):
        """Applies X-Axis Control data"""
        LOGGER.debug(data)
        first_pixel = 0
        num_pixels = 1

        constants = self._spectrometer.constants()
        if 'first_pixel' in constants:
            first_pixel = constants['first_pixel']
        if 'num_pixels' in constants:
            num_pixels = constants['num_pixels']
        else:
            LOGGER.warning("Can't determine number of pixels, zeroing _x_axis_idx.")
            self._x_axis_idx = None
            self._x_axis_type = 'error'
            return

        pixels = np.array(range(first_pixel, num_pixels))
        match data['mode']:
            case 'init':
                self._x_axis_idx = np.polyval(self._initial_polyfit, pixels)
                self._x_axis_type = 'init'
            case 'fixed':
                self._x_axis_idx = np.linspace(data['min'], data['max'], num_pixels-first_pixel)

            case 'new':
                if self._new_polyfit is not None:
                    self._x_axis_idx = np.polyval(self._new_polyfit, pixels)
                    self._x_axis_type = 'new'
                else:
                    LOGGER.warning("_new_polyfit is None, using _initial_polyfit (and shouldn't)")
                    self._x_axis_idx = np.polyval(self._initial_polyfit, pixels)
                    self._x_axis_type = 'init'

            case _:
                LOGGER.warning("Unhandled x-axis mode %s, using pixels", data)
                self._x_axis_idx = pixels
                self._x_axis_type = 'pixels'

        self._update_plot(spectrum=True)

    def _add_or_edit_pixel_dialog(self, pixel, locked=True):
        """Triggers wavelength editor dialog for given pixel (already added or not)."""
        first_pixel = 0
        num_pixels = 1

        constants = self._spectrometer.constants()
        if 'first_pixel' in constants:
            first_pixel = constants['first_pixel']
        if 'num_pixels' in constants:
            num_pixels = constants['num_pixels']

        if locked and pixel is not None:
            valid_pixels = [pixel, pixel]
        else:
            valid_pixels = [first_pixel, num_pixels - 1]

        cur_wl = None
        if pixel:
            cur_wl = self._x_axis_idx[pixel - first_pixel]

        WavelengthEditor(parent=self._root,
                         pixel=pixel,
                         valid_pixels=valid_pixels,
                         pixel_to_wl=lambda pxl: self._x_axis_idx[pxl - first_pixel],
                         new_wl=self._calibration_points.get(pixel, cur_wl),
                         reference_lines_lookup=lambda cur_wl: self._strong_lines.find_in_range(
                             cur_wl - self._ref_match_delta[0],
                             cur_wl + self._ref_match_delta[1]),
                         on_change=self._add_calibration_point)

    def _add_calibration_point(self, pixel, wavelength):
        """Callback to add a pixel with given wavelength to calibration points."""
        LOGGER.debug("add pixel: %d: %f", pixel, wavelength)
        self._calibration_points[pixel] = wavelength
        self._update_calibration_points_table()
        self._update_plot(peaks=True)
        self._update_polyfit_table_and_ui_state()

    def _on_peak_pick(self, event):
        """Callback that gets called when a detected peaks gets picked."""
        if event.guiEvent.num in [1, 2, 3]:
            idx = event.ind[-1]
            if idx < len(self._peaks):
                constants = self._spectrometer.constants()
                first_pixel = constants.first_pixel if 'first_pixel' in constants else 0
                pixel = self._peaks[idx] + first_pixel
                if event.guiEvent.num == 1:
                    self._add_or_edit_pixel_dialog(pixel)
                elif event.guiEvent.num in [2, 3]:
                    if pixel in self._calibration_points:
                        self._calibration_points.pop(int(pixel), None)
                        self._update_calibration_points_table()
                        self._update_plot(peaks=True)
                        self._update_polyfit_table_and_ui_state()
            else:
                LOGGER.warning('peak %d not found (len(_peaks): %d)', idx, len(self._peaks))

    def _on_plot_scroll(self, event):
        """Callback on scroll events."""
        if self._ui_elements.xaxis_zoom is not None:
            self._ui_elements.xaxis_zoom.scroll_handler(event)
        self._on_motion(event=None)

    def _setup_plot(self, parent):
        matplotlib.pyplot.rcParams.update({'figure.autolayout': True})

        fig = Figure()
        axis = fig.add_subplot(111)

        axis.plot([380, 780], [0, 0], 'b-', linewidth=1)
        axis.set_ylim(bottom=0, top=1000*1.02)
        axis.set_xlabel('Wavelength (nm)')
        axis.set_ylabel('Counts')
        axis.set_title('Spectral Data')
        axis.grid(True, alpha=0.3)
        axis.set_aspect('auto')

        self._ui_elements.plot_peaks = axis.scatter([], [], c='gray',
                                                    marker='o', label='Peaks', zorder=3,
                                                    picker=0)

        cali = mpatches.Patch(color=self.PEAK_COLORS.cali, label='Cali point')
        none = mpatches.Patch(color=self.PEAK_COLORS.none, label='No ref')
        single = mpatches.Patch(color=self.PEAK_COLORS.single, label='Single ref')
        multi = mpatches.Patch(color=self.PEAK_COLORS.multi, label='Multi refs')
        self._ui_elements.plot_legend = axis.legend(handles=[cali, none, single, multi])
        self._ui_elements.plot_legend.set_in_layout(False)
        self._ui_elements.plot_legend.set_visible(False)

        ax2 = axis.twinx()
        ax2.set_visible(True)
        ax2.spines['right'].set_visible(True)
        ax2.tick_params(axis='y', which='both', length=0, labelleft=False, labelright=False)

        axis.set_zorder(ax2.get_zorder() + 1)
        axis.set_frame_on(False)

        canvas = FigureCanvasTkAgg(fig, parent)
        canvas.draw()

        fig.set_layout_engine('compressed')
        attach_tk_canvas_size_sync(canvas)

        def _on_dpi_change() -> None:
            self._apply_font_metrics()
            self._sash_initialized = False
            update_dpr = getattr(canvas, '_update_device_pixel_ratio', None)
            if callable(update_dpr):
                update_dpr()
            sync_tk_canvas_size(canvas)

        attach_window_dpi_awareness(self._root, _on_dpi_change)

        canvas.mpl_connect('pick_event', self._on_peak_pick)
        canvas.mpl_connect('scroll_event', self._on_plot_scroll)
        canvas.mpl_connect('motion_notify_event', self._on_motion)
        canvas.mpl_connect('key_press_event', self._on_keypress)

        self._ui_elements.pixel_annotation = axis.annotate(
                "",
                xy=(0, 0),
                xytext=(15, 15),
                textcoords='offset points',
                ha='left',
                va='bottom',
                multialignment='left',
                clip_on=True,
                bbox={'boxstyle': 'round,pad=0.5', 'fc': '#cafffb', 'alpha': 0.9},
                arrowprops={'arrowstyle': '->', 'connectionstyle': 'arc3,rad=0'})
        self._ui_elements.pixel_annotation.set_clip_box(axis.bbox)
        self._ui_elements.pixel_annotation.set_visible(False)


        self._ui_elements.plot_canvas = canvas

        return canvas.get_tk_widget()

    def _on_keypress(self, event):
        """Handler for key press events from the canvas."""
        xdata = None
        if 'plot_canvas' in self._ui_elements and event.x is not None:
            canvas = self._ui_elements.plot_canvas
            fig = canvas.figure
            axis = fig.axes[0]
            if event.inaxes == axis:
                xdata = axis.transData.inverted().transform((event.x, 0))[0]
        match event.key:
            case '+':
                if 'xaxis_zoom' in self._ui_elements:
                    self._ui_elements.xaxis_zoom.zoom_in(xdata)
            case '-':
                if 'xaxis_zoom' in self._ui_elements:
                    self._ui_elements.xaxis_zoom.zoom_out(xdata)
            case 'right':
                if 'xaxis_zoom' in self._ui_elements:
                    self._ui_elements.xaxis_zoom.scroll_by(1)
            case 'left':
                if 'xaxis_zoom' in self._ui_elements:
                    self._ui_elements.xaxis_zoom.scroll_by(-1)
            case 'enter':  # Trigger point add based on current annotation...
                if 'pixel_annotation' in self._ui_elements:
                    annot = self._ui_elements.pixel_annotation
                    constants = self._spectrometer.constants()
                    first_pixel = constants.first_pixel if 'first_pixel' in constants else 0
                    nearest_idx, _nearest_x = self._nearest_peak(annot.xy[0])
                    if nearest_idx:
                        pixel = nearest_idx + first_pixel
                        self._add_or_edit_pixel_dialog(int(pixel))
            case _:
                #print(f"Unhandled key: {event.key}")
                pass

    def _nearest_peak(self, x):
        """Given X, return the nearest index in self._x_axis_idx and nearest value."""
        if self._spectrum is None or x is None or self._x_axis_idx is None:
            return [None, None]

        if self._peaks is None or not self._peaks:
            return [None, None]

        idx = self._x_axis_idx
        peak_x = np.array([idx[i] for i in self._peaks])
        distances = np.sqrt((peak_x - x)**2)

        nearest = self._peaks[np.argmin(distances)]
        return [nearest, idx[nearest]]

    def _on_motion(self, event):
        if self.refresh_type != RefreshType.NONE or self._spectrum is None:
            return
        if 'pixel_annotation' not in self._ui_elements:
            return
        if 'plot_canvas' not in self._ui_elements:
            return

        annot = self._ui_elements.pixel_annotation
        canvas = self._ui_elements.plot_canvas
        fig = canvas.figure
        axis = fig.axes[0]

        if event:
            xdata = event.xdata
        elif annot.get_visible():
            xdata = annot.xy[0]
        else:
            xdata = None
        nearest_idx, nearest_x = self._nearest_peak(xdata)

        if nearest_idx is None:
            if annot.get_visible():
                annot.set_visible(False)
                self._annot_side = None
                canvas.draw_idle()
            return

        constants = self._spectrometer.constants()
        first_pixel = constants.first_pixel if 'first_pixel' in constants else 0
        pixel = nearest_idx + first_pixel

        redraw = False

        if not annot.get_visible():
            annot.set_visible(True)
            redraw = True

        if self._annot_lims is None or self._annot_lims != (axis.get_xlim(), axis.get_ylim()):
            redraw = True

        # Prep text
        text = f"Pixel: {pixel}\nCur WL: {nearest_x:.6f}"
        if pixel in self._calibration_points:
            text += f"\nSet WL: {self._calibration_points[pixel]:.6f}"
        if self._new_polyfit is not None:
            new_val = np.polyval(self._new_polyfit, pixel)
            text += f"\nNew WL: {new_val:.6f}"
        refs = self._strong_lines.find_in_range(nearest_x - self._ref_match_delta[0],
                                                nearest_x + self._ref_match_delta[1])
        if len(refs) > 0:
            text += f"\n{len(refs)} Refs:"
            for r in sorted(refs, key=lambda ref: abs(nearest_x - ref.wavelength))[:5]:
                text += f"\n  ({r.wavelength-nearest_x:+.2f}) {r}"
            if len(refs) > 5:
                text += "\n  (...)"

        if redraw or annot.get_text() != text:
            annot.set_text(text)
            redraw = True
            annot.set_visible(True)

        if redraw or annot.xy[0] != nearest_x:
            nearest_y = self._spectrum.spd_raw[nearest_idx]
            side = place_annotation_in_axes(
                axis,
                annot,
                (nearest_x, nearest_y),
                canvas=canvas,
                gap_pt=15.0,
                preferred_side=self._annot_side,
                update_arrow_relpos=True,
            )
            if side is not None:
                self._annot_side = side
            else:
                annot.xy = (nearest_x, nearest_y)
            self._annot_lims = (axis.get_xlim(), axis.get_ylim())
            redraw = True

        if redraw:
            #LOGGER.debug('redraw: %s', nearest_x)
            canvas.draw_idle()

if __name__ == "__main__": # pylint: disable=duplicate-code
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

        root = create_hidpi_root()
        WavelengthCalibrationGUI(root, spectrometer)
        root.mainloop()

    main()
