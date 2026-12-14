#!/usr/bin/env python3
"""New plot window for tobes, learning from wavelength_calibration"""

# pylint: disable=fixme,too-many-lines

from datetime import datetime
import json
from pathlib import Path
import pprint # pylint: disable=unused-import
import sys
import time
import tkinter as tk
from tkinter import filedialog, simpledialog, ttk
from typing import Literal

import matplotlib
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from tobes_ui.controls.capture import CaptureControl
from tobes_ui.controls.integration import IntegrationControl
from tobes_ui.controls.sampling import SamplingControl
from tobes_ui.controls.smoothing import SmoothingControl
from tobes_ui.controls.x_axis_zoom import XAxisZoomControl
from tobes_ui.captured_spectrum import CapturedSpectrum
from tobes_ui.common import Timer
from tobes_ui.common_gui import CommonGUI
from tobes_ui.graph_options import GraphOptionsPanel, GraphOptionsStore
from tobes_ui.graphs import graph_class_for_type
from tobes_ui.history_treeview import HistoryTreeview
from tobes_ui.loader import Loader
from tobes_ui.logger import LogLevel, configure_logging, LOGGER, set_level
from tobes_ui.plot_state import PlotState, StateChange
from tobes_ui.spectrometer import Spectrometer
from tobes_ui.tooltip import ToolTip
from tobes_ui.types import GraphType, RefreshType
from tobes_ui.ui_elements import (
        AppOptionsButton,
        AutoCaptureToggleButton,
        CaptureOptionsToggleButton,
        CollapsiblePanedWindow,
        ClearButton,
        GraphTypeDropdown,
        GraphOptionsToggleButton,
        HistoryBackButton,
        HistoryEndButton,
        HistoryForwardButton,
        HistoryLastSpectrumButton,
        HistoryStartButton,
        HistoryToggleButton,
        NameButton,
        OneShotButton,
        PlotSaveButton,
        PowerButton,
        RawSaveButton,
        RefreshToggleButton,
        RemoveButton,
        Separator,
        SnapshotButton,
)


class PlotGUI(CommonGUI):
    """New plot GUI."""

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        root,
        spectrometer,
        initial_data=None,
        graph_type=GraphType.SPECTRUM,
        refresh_type=RefreshType.DISABLED,
        file_template=None,
        history_size=50,
    ):
        if not initial_data:
            initial_data = {}

        super().__init__(root, spectrometer, "Plot window")

        self._state = PlotState(history_size=history_size, auto_capture=True)
        if 'auto_capture_button' in self._ui_elements:
            self._ui_elements.auto_capture_button.set_state(
                    self._state.auto_capture)
        if 'snap_button' in self._ui_elements:
            self._ui_elements.snap_button.disabled = self._state.auto_capture
        if 'last_spectrum_button' in self._ui_elements:
            self._ui_elements.last_spectrum_button.disabled = not self._state.has_live

        self._graph_type : GraphType = None  # current GraphType in use
        self._graph = None  # current tobes_ui.graphs.Graph in use
        self._graph_options = None  # current tobes_ui.graph_options.GraphOptionsPanel in use
        self._graph_options_store = GraphOptionsStore()
        self._graph_lim_fetchers = {
                'xlim': self._xlim,
                'ylim': self._ylim,
        }

        if initial_data:
            delta = self._state.add_loaded_many(initial_data.items())
            self._apply_state_change(delta, 'initial data')
            LOGGER.debug("Initial data: %s", self._state.history)

        if 'graph_type_dropdown' in self._ui_elements:
            self._ui_elements.graph_type_dropdown.set_active(graph_type)
        self.action_set_graph_type(graph_type)
        self._update_bottom_labels()

        self._file_template = file_template

        if 'refresh_toggle_button' in self._ui_elements:
            self._ui_elements.refresh_toggle_button.set_state(
                    refresh_type == RefreshType.CONTINUOUS)
        self._set_refresh_type(
                refresh_type if spectrometer else RefreshType.DISABLED)

    def _apply_state_change(self, delta: StateChange, descriptor: str = 'state change'):
        """Apply a PlotState delta to HistoryTreeview, controls, labels, and graph."""
        ht = self._ui_elements.get('history_table')
        if ht is not None:
            if delta.live_added:
                ht.add_item(self._state.live_item, position=0, select=False)
            for item in delta.removed:
                ht.delete_item(item)
            for item in delta.added:
                ht.add_item(item, select=False)
            for item in delta.updated:
                ht.update_item(item)

        if 'last_spectrum_button' in self._ui_elements:
            self._ui_elements.last_spectrum_button.disabled = not self._state.has_live

        if delta.redraw and self._graph is not None:
            self._redraw_graph(descriptor)
        else:
            if delta.current_changed and ht is not None:
                ht.select_item(self._state.current)
            if delta.live_added or delta.added or delta.removed or delta.current_changed:
                self._update_bottom_labels()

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
        history_group = []
        if self.refresh_type != RefreshType.DISABLED:
            capture_group = [
                    ('capture_options_toggle_button', CaptureOptionsToggleButton),
                    ('refresh_toggle_button', RefreshToggleButton),
                    OneShotButton,
            ]
            history_group = [
                    ('auto_capture_button', AutoCaptureToggleButton),
                    ('snap_button', SnapshotButton),
            ]
        tool_groups = [
                [NameButton, PlotSaveButton, RawSaveButton],
                [HistoryToggleButton] + history_group,
                capture_group,
                [
                    ('graph_type_dropdown', GraphTypeDropdown),
                    ('graph_options_toggle_button', GraphOptionsToggleButton),
                ],
                [AppOptionsButton, PowerButton],
        ]

        self._create_button_groups(frame, tool_groups)

        # Extra key bindings...
        self._root.bind('<F7>',
                        lambda _e: self.action_switch_graph_type(prev=True))  # prev graph type
        self._root.bind('<F8>',
                        lambda _e: self.action_switch_graph_type(prev=False))  # next graph type

        return frame

    def _create_button_groups(self, frame, tool_groups, stretch_sep_last=True):
        """Creates button groups within a given frame"""

        col = 0

        for gi, group in enumerate(tool_groups):
            if gi != 0:
                if stretch_sep_last and gi == len(tool_groups)-1:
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


    def _setup_main_frame(self, parent):
        main_frame = CollapsiblePanedWindow(parent, orient="horizontal")
        main_frame.grid(row=0, column=0, sticky="nsew")

        uie = self._ui_elements

        uie.main_frame = main_frame

        uie.history_frame = self._setup_history_frame(main_frame)

        plot_and_opt_frame = CollapsiblePanedWindow(main_frame, orient="vertical")
        plot_and_opt_frame.grid(row=0, column=0, sticky="nsew")
        uie.plot_and_opt_frame = plot_and_opt_frame

        uie.graph_options_frame = self._setup_graph_options_frame(plot_and_opt_frame)
        uie.capture_options_frame = self._setup_capture_options_frame(plot_and_opt_frame)
        uie.plot_frame = self._setup_plot_frame(plot_and_opt_frame)

        plot_and_opt_frame.set_main(uie.plot_frame)
        uie.plot_frame.update_idletasks() # rightsizing.
        main_frame.set_main(plot_and_opt_frame)

        return main_frame

    def _setup_history_frame(self, parent):
        outer_frame = tk.Frame(parent)
        # do NOT call grid(), this is managed by CollapsiblePanedWindow

        outer_frame.grid_columnconfigure(0, weight=1)  # everything
        outer_frame.grid_rowconfigure(1, weight=1)  # frame

        top_vsep = Separator(outer_frame, orient="horizontal")
        top_vsep.grid(row=0, column=0, sticky='ew')

        frame = tk.Frame(outer_frame)
        frame.grid(row=1, column=0, sticky='nsew')
        frame.grid_columnconfigure(0, weight=1)  # everything
        frame.grid_rowconfigure(2, weight=1)  # tree_frame

        label = ttk.Label(frame, text="History")
        label.grid(row=0, column=0, sticky="n", pady=5)

        buttons = tk.Frame(frame)
        buttons.grid(row=1, column=0, sticky="n")
        buttons.grid_columnconfigure(0, weight=1)  # everything

        tool_groups = [
            [('last_spectrum_button', HistoryLastSpectrumButton)],
            [
                HistoryStartButton,
                HistoryBackButton,
                HistoryForwardButton,
                HistoryEndButton,
            ],
            [RemoveButton, ClearButton],
        ]

        self._create_button_groups(buttons, tool_groups, stretch_sep_last=False)

        tree_frame = tk.Frame(frame)
        tree_frame.grid(row=2, column=0, sticky='nsew')
        tree_frame.grid_rowconfigure(0, weight=1)  # tree
        tree_frame.grid_columnconfigure(0, weight=1)  # tree

        tree = HistoryTreeview(tree_frame, plot_window=self)

        scrollbar = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)

        self._ui_elements.history_table = tree

        tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

        bot_vsep = Separator(outer_frame, orient="horizontal")
        bot_vsep.grid(row=3, column=0, sticky='ew')

        return outer_frame

    def _setup_plot_frame(self, parent):
        plot_frame = tk.Frame(parent)
        # do NOT call grid(), this is managed by CollapsiblePanedWindow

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
        fig.add_subplot(111)  # ax

        canvas = FigureCanvasTkAgg(fig, parent)

        fig.set_layout_engine('compressed')

        canvas.mpl_connect('scroll_event', self._on_plot_scroll)
        # FIXME: enable these when ready
        #canvas.mpl_connect('motion_notify_event', self._on_motion)
        #canvas.mpl_connect('key_press_event', self._on_keypress)

        self._ui_elements.plot_canvas = canvas

        return canvas.get_tk_widget()

    def _on_plot_scroll(self, event):
        if 'xaxis_zoom' in self._ui_elements:
            self._ui_elements.xaxis_zoom.scroll_handler(event)

    def _setup_graph_options_frame(self, parent):
        outer = tk.Frame(parent)
        # do NOT call grid(), this is managed by CollapsiblePanedWindow
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(1, weight=1)

        vsep = Separator(outer, orient="horizontal")
        vsep.grid(row=0, column=0, sticky='ew')

        inner = tk.Frame(outer)
        inner.grid_columnconfigure(0, weight=1)
        inner.grid_rowconfigure(0, weight=1)
        inner.grid(row=1, column=0, sticky='nsew')
        self._ui_elements.graph_options_inner_frame = inner

        return outer

    def _setup_capture_options_frame(self, parent):  # pylint: disable=too-many-locals
        cof_outer = tk.Frame(parent)
        # do NOT call grid(), this is managed by CollapsiblePanedWindow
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
        initial_ic, disabled_minmax = self._initial_integration_config()
        controls = {
            'integration_control': IntegrationControl(cof, data=initial_ic,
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
                'capture_control': CaptureControl(cof,
                                                  data=initial_cc,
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

        # Note: Don't use `spectrum` directly for graphing.
        # Use this._spectrum (that was passed through agg).

        now_str = str(datetime.now()).split(' ')[1]
        if not usable:
            self._update_status(
                    f"[@{now_str}] Got unusable {spectrum.status} spectrum (exp: {spectrum.time}),"
                    " skip.")
            return
        self._update_status(f"[@{now_str}] A new {spectrum.status} spectra appears.")
        delta = self._state.record_live(self._spectrum)
        descriptor = '-> live' if self._state.is_live_current else '-> cached'
        self._apply_state_change(delta, descriptor)

    def _redraw_graph(self, descriptor='generic update'):
        """Redraws graph (and history label), citing given descriptor"""
        current_item = self._state.current

        # Ensure visibility + selection
        if current_item is not None and not current_item.visible:
            current_item.visible = True
            if 'history_table' in self._ui_elements:
                self._ui_elements.history_table.update_item(current_item)
        if 'history_table' in self._ui_elements:
            self._ui_elements.history_table.select_item(current_item)

        additional_items = self._state.additional_visible_items()

        # Graph it
        with Timer(f"Graph update ({descriptor})"):
            if current_item is None:
                self._graph.update(spectrum=None,
                                   additional_items=[])  # No current item, no vegan powers!
            else:
                self._graph.update(spectrum=current_item.spectrum,
                                   additional_items=additional_items)

        # Update label
        self._update_bottom_labels()

        # Sync zoom controller with graph's X axis limits
        if 'xaxis_zoom' in self._ui_elements and self._graph.zoomable:
            xaz = self._ui_elements.xaxis_zoom
            xaz.update_limits(xlim=self._graph.xlim, reset_zoom=xaz.showing_all)

        # Redraw it
        with Timer(f"Graph redraw ({descriptor})"):
            self._graph.redraw()

    def _on_graph_option_change(self, key: str, value: dict):
        """Handle an option change emitted by GraphOptionsPanel."""
        if self._graph is None or self._graph_type is None:
            return
        spec = next((s for s in self._graph.OPTION_PANELS if s.key == key), None)
        if spec is None:
            return
        changed, effective = self._graph_options_store.set(self._graph_type, spec, value)
        if not changed:
            return
        LOGGER.debug("graph option %s -> %s", key, effective)
        result = self._graph.apply_options(key, effective)
        if result.xlim_changed and self._graph.zoomable and 'xaxis_zoom' in self._ui_elements:
            xaz = self._ui_elements.xaxis_zoom
            xaz.update_limits(
                xlim=self._graph.xlim,
                reset_zoom=result.reset_zoom or xaz.showing_all,
            )
        if result.redraw:
            self._graph.redraw()

    def _update_bottom_labels(self):
        if 'history_label' not in self._ui_elements:
            return

        self._ui_elements.history_label.config(text=self._state.history_label)

        spectrum = self._state.current_spectrum
        if 'acquisition_label' in self._ui_elements:
            self._ui_elements.acquisition_label.config(
                text=spectrum.status if spectrum else 'n/a'
            )
        if 'integration_label' in self._ui_elements:
            self._ui_elements.integration_label.config(
                text=f'{spectrum.time} ms' if spectrum else 'n/a'
            )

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
        delta = self._state.set_live_spectrum(self._spectrum)
        self._apply_state_change(delta, 'sampling ctrl')

    def _apply_smoothing_ctrl(self, data):
        """Applies Smoothing Control data"""
        LOGGER.debug(data)
        super()._apply_smoothing_ctrl(data)
        delta = self._state.set_live_spectrum(self._spectrum)
        self._apply_state_change(delta, 'smoothing ctrl')

    def _on_capture_stop(self):
        """Event that runs when capture ist stopped in refresh loop."""
        self.action_set_refresh(self._refresh_type)  # Make sure the UI is consistent.

    def _xlim(self):
        """X axis limits on current graph (min, max)"""
        if self._graph is not None:
            return self._graph.xlim
        return None

    def _ylim(self):
        """Y axis limits on current graph (min, max)"""
        if self._graph is not None:
            return self._graph.ylim
        return None

    def action_add_more_saved_files(self):
        """Add more saved files to the history."""

        file_paths = filedialog.askopenfilenames(
                title='Load more saved files',
                filetypes=[
                    ('JSON files', '*.json'),
                    ('CSV files', '*.csv'),
                    ('OHS files', '*.ohs'),
                    ('All files', '*.*'),
                ],
        )

        if not file_paths:
            return

        data = {}
        invalid = 0
        success = 0
        for path in file_paths:
            try:
                spectrum, fn = Loader.load(path)
                data[fn] = spectrum
                success += 1
            except (OSError, ValueError, json.decoder.JSONDecodeError) as exc:
                LOGGER.debug("File '%s' couldn't be parsed, skipping: %s", path, exc)
                invalid += 1

        delta = self._state.add_loaded_many(data.items())
        self._apply_state_change(delta, 'add saved files')
        self._update_status(f'File load: success={success}, invalid={invalid}')

    def action_show_live_capture(self):
        """Show live capture"""
        delta = self._state.show_live()
        if not delta.ok:
            self._update_status('No live capture (yet)')
            return
        self._apply_state_change(delta, '-> live')

    def action_history_move(self, relative=None, absolute=None):
        """Move in history by relative amount or to absolute idx."""
        if relative is not None and absolute is not None:
            LOGGER.debug('bug: history move by both: %s,%s', relative, absolute)

        delta = self._state.move_history(relative=relative, absolute=absolute)
        if not delta.ok:
            LOGGER.debug('neither relative, nor absolute; nothing to do')
            return
        self._apply_state_change(delta, 'history move')

    def action_snapshot_current_spectrum(self):
        """Snapshot current spectrum as an entry in history."""
        delta = self._state.snapshot_live()
        if not delta.ok:
            if delta.reason == 'auto_capture_on':
                self._update_status('Auto capture is on, ignoring snapshot')
            else:
                self._update_status('No spectrum to snapshot, ignoring')
            return
        self._apply_state_change(delta, 'snapshot')

    def action_auto_capture_into_history(self, capture):
        """Automatically capture newly acquired spectra into history."""

        self._state.auto_capture = capture
        if 'snap_button' in self._ui_elements:
            self._ui_elements.snap_button.disabled = capture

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

    def action_switch_graph_type(self, prev):
        """Switch graph to previous/next type"""
        LOGGER.debug("%s", prev)

        min_val = min(e.value for e in GraphType)
        max_val = max(e.value for e in GraphType)
        cur = self._graph_type.value

        graph_type = None
        if prev and min_val < cur:
            graph_type = GraphType(cur - 1)

        if not prev and cur < max_val:
            graph_type = GraphType(cur + 1)

        if not graph_type:
            return  # no-op: can't move either way

        if 'graph_type_dropdown' in self._ui_elements:
            self._ui_elements.graph_type_dropdown.set_active(graph_type)
        self.action_set_graph_type(graph_type)

    def action_set_graph_type(self, value : GraphType):
        """Set graph type"""
        LOGGER.debug("%s", value)
        if value == self._graph_type:
            return

        xaz = None
        if 'xaxis_zoom' in self._ui_elements:
            xaz = self._ui_elements.xaxis_zoom

        # Clean up old
        if self._graph is not None:
            self._graph.destroy()
            self._graph = None
        if self._graph_options is not None:
            self._graph_options.destroy()
            self._graph_options = None

        # Set up new
        graph_cls = graph_class_for_type(value)
        initial_opts = self._graph_options_store.options_for(value, graph_cls.OPTION_PANELS)
        self._graph = graph_cls(
                canvas=self._ui_elements.plot_canvas,
                spectrum=None,
                additional_items=None,
                options=initial_opts)
        if 'graph_options_inner_frame' in self._ui_elements:
            self._graph_options = GraphOptionsPanel(
                    parent=self._ui_elements.graph_options_inner_frame,
                    specs=graph_cls.OPTION_PANELS,
                    initial_options=initial_opts,
                    on_change=self._on_graph_option_change,
                    lim_fetchers=self._graph_lim_fetchers)
        self._graph_type = value
        if xaz is not None:
            xaz.disabled = not self._graph.zoomable

        self._redraw_graph('type switch')

    def action_visibility_change(self, uids : list[int],
                                 mode : Literal['set', 'toggle', 'unset'] = 'toggle'):
        """Change visible status for a list of uids, in given mode"""
        LOGGER.debug("%s, %s", mode, uids)
        try:
            delta = self._state.set_visibility(uids, mode=mode)
        except ValueError:
            LOGGER.debug('bug: unhandled mode %s', mode)
            return
        self._apply_state_change(delta, 'vis change')

    def action_locked_change(self, uids : list[int],
                             mode : Literal['set', 'toggle', 'unset'] = 'toggle'):
        """Change locked status for a list of uids, in given mode"""
        LOGGER.debug("%s, %s", mode, uids)
        try:
            delta = self._state.set_locked(uids, mode=mode)
        except ValueError:
            LOGGER.debug('bug: unhandled mode %s', mode)
            return
        self._apply_state_change(delta, 'lock change')

    def _path_from_template(self, filetype, item : CapturedSpectrum, with_graph_type = True):
        snap_time = item.spectrum.ts if item is not None else time.time()
        if not filetype.startswith('.'):
            filetype = '.' + filetype
        if self._file_template is None:
            filename = f'spectrum-{time.time()}' + filetype
        else:
            if item is not None and item.spectrum.name is not None:
                name = item.spectrum.name
            else:
                name = 'spectrum'
            template_values = {
                    'name': name,
                    'graph_type': f'-{self._graph_type}' if with_graph_type else '',
                    'timestamp': str(int(snap_time.timestamp())),
                    'timestamp_full': str(snap_time.timestamp()),
                    'timestamp_human': str(snap_time),
            }
            filename = self._file_template.format(**template_values) + filetype
        return Path(filename)

    def _save_single_item(self, uid: int) -> tuple[str, str | None]:
        """Save one item by uid. Returns (outcome, saved_file_name)."""
        item = self._state.get_item(uid)
        if item is None or item.spectrum is None:
            return ('invalid', None)
        if not item.dirty:
            return ('not_dirty', None)

        file_name = item.file_name
        if not file_name or not file_name.startswith('json:'):
            if not file_name:
                # No filename yet
                path = self._path_from_template('json', item, with_graph_type=False)
            else:
                # Non-native file type -> add json
                _type, file_id = file_name.split(':', 1)
                path = Path(file_id + '.json')

            name = f'"{item.spectrum.name}"' if item.spectrum.name else 'spectrum'
            filename = filedialog.asksaveasfilename(
                    title=f'Save {name} as...',
                    defaultextension='.json',
                    filetypes=[
                        ('JSON files', '*.json'),
                        ('All files', '*.*')
                    ],
                    initialfile=path.name,
                    initialdir=path.parent,
                    confirmoverwrite=True,  # FIXME: app-setting?
            )
            if not filename:
                return ('no_filename', None)
            file_name = 'json:' + filename

        type_, file_id = file_name.split(':', 1)
        if type_ != 'json':
            LOGGER.debug('invalid filetype to save: %s (uid %s)', file_name, uid)
            return ('invalid', None)

        with open(file_id, 'w', encoding='utf-8') as file:
            file.write(item.spectrum.to_json())
        delta = self._state.mark_saved(uid, file_name=file_name)
        self._apply_state_change(delta, 'save')
        return ('saved', file_name)

    def action_save(self, uids : list[int] | Literal['current']):
        """Save given uids as raw tobes json"""
        uids = self._state.resolve_uids(uids, allow_current_live=True)
        LOGGER.debug("%s", uids)

        if not uids:
            self._update_status('Nothing to save.')
            return

        counts = {'saved': 0, 'not_dirty': 0, 'no_filename': 0, 'invalid': 0}
        last_saved_name = None
        for uid in uids:
            outcome, saved_name = self._save_single_item(uid)
            counts[outcome] += 1
            if saved_name is not None:
                last_saved_name = saved_name

        if len(uids) == 1:
            if counts['saved'] > 0:
                self._update_status(f'Saved as: {last_saved_name}')
            elif counts['invalid'] > 0:
                self._update_status('Not saved: invalid item.')
            elif counts['no_filename'] > 0:
                self._update_status('Not saved.')
            elif counts['not_dirty'] > 0:
                self._update_status('Not saved: not dirty.')
            else:
                self._update_status('Not saved: dunno why.')
            return

        labels = (
            ('saved', 'ok'),
            ('not_dirty', 'not dirty'),
            ('no_filename', 'no filename'),
            ('invalid', 'invalid'),
        )
        reasons = [f'{label}={counts[key]}' for key, label in labels if counts[key] > 0]
        self._update_status(
            f'Multi-save {counts["saved"]}/{len(uids)}: {", ".join(reasons)}'
        )

    def action_plot_save(self):
        """Save current plot as png"""
        current_item = self._state.current
        if current_item is None:
            self._update_status('Nothing to save (yet).')
            return
        if 'plot_canvas' not in self._ui_elements:
            LOGGER.debug('no canvas')
            return

        path = self._path_from_template('png', current_item)
        if current_item.spectrum.name:
            name = f'"{current_item.spectrum.name}"'
        else:
            name = 'plot'
        filename = filedialog.asksaveasfilename(
                title=f'Save {name} as...',
                defaultextension='.png',
                filetypes=[
                    ('PNG Images', '*.png'),
                    ('All files', '*.*')
                    ],
                initialfile=path.name,
                initialdir=path.parent,
                confirmoverwrite=True,  # FIXME: app-setting?
        )

        if not filename:
            LOGGER.debug('no filename, skip')
            return

        canvas = self._ui_elements.plot_canvas
        fig = canvas.figure
        fig.savefig(filename, format='png', dpi=300)  # FIXME: app-setting?
        self._update_status(f'Saved as {filename}')

    def action_rename(self, uids : list[int] | Literal['current']):
        """Rename given uids"""
        uids = self._state.resolve_uids(uids, allow_current_live=True)
        if len(uids) != 1:
            self._update_status(f'Need exactly one item to rename, got {len(uids)}')
            return

        uid = uids[0]
        item = self._state.get_item(uid)
        if item is None or item.spectrum is None:
            return

        result = simpledialog.askstring("Plot name", "Plot name:",
                                        parent=self._root,
                                        initialvalue=item.spectrum.name)
        if result is not None:
            delta = self._state.rename(uid, result)
            self._apply_state_change(delta, 'name change')

    def action_select(self, uids : list[int]):
        """Select given uids"""
        uids = self._state.resolve_uids(uids, allow_current_live=True)
        if len(uids) != 1:
            self._update_status(f'Need exactly one item to select, got {len(uids)}')
            return

        delta = self._state.select_uid(uids[0])
        if not delta.ok:
            if delta.reason == 'no_live':
                self._update_status('No live capture (yet)')
            else:
                LOGGER.debug('no entry with uid %d', uids[0])
            return
        self._apply_state_change(delta, 'select')

    def action_delete(self, uids : list[int] | Literal['current', 'all']):
        """Delete given uids"""
        # FIXME: "unsaved" dialog? (especially for > 1)
        delta = self._state.delete(uids)
        if not delta.ok:
            self._update_status('Nothing to delete.')
            return
        self._apply_state_change(delta, 'deletes')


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
                initial_data={},
                graph_type=GraphType.LINE,
                refresh_type=RefreshType.ONESHOT)
        root.mainloop()

    main()
