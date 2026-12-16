"""Typed Tk view layer for PlotGUI layout, widget access, and UI presentation."""

from collections.abc import Sequence
from dataclasses import dataclass, field
import tkinter as tk
from tkinter import ttk
from typing import Any, Callable

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from tobes_ui.common_gui import (
    attach_tk_canvas_size_sync,
    configure_default_styles,
    set_status_label,
)
from tobes_ui.controls.capture import CaptureControl
from tobes_ui.controls.integration import IntegrationControl
from tobes_ui.controls.sampling import SamplingControl
from tobes_ui.controls.smoothing import SmoothingControl
from tobes_ui.controls.x_axis_zoom import XAxisZoomControl
from tobes_ui.graph_options import GraphOptionsPanel
from tobes_ui.history_treeview import HistoryCallbacks, HistoryTreeview
from tobes_ui.logger import LOGGER
from tobes_ui.plot_state import StateChange
from tobes_ui.tooltip import ToolTip
from tobes_ui.types import GraphType, RefreshType
from tobes_ui.ui_elements import (
    ActionSpec,
    CollapsibleFrame,
    CollapsiblePanedWindow,
    Separator,
    ShortcutRegistry,
    create_action_widget,
)
from tobes_ui.wrap_frame import WrapFrame


@dataclass
class ToolbarWidgets:
    """Typed references to main toolbar widgets."""

    refresh_toggle_button: Any = None
    auto_capture_button: Any = None
    snap_button: Any = None
    graph_type_dropdown: Any = None
    capture_options_toggle_button: Any = None
    graph_options_toggle_button: Any = None
    buttons: dict[str, Any] = field(default_factory=dict)


@dataclass
class HistoryWidgets:
    """Typed references to history panel widgets."""

    frame: Any = None
    table: Any = None
    scrollbar: Any = None
    last_spectrum_button: Any = None
    buttons: dict[str, Any] = field(default_factory=dict)


@dataclass
class CaptureWidgets:
    """Typed references to capture options widgets."""

    frame: Any = None
    integration_control: Any = None
    sampling_control: Any = None
    smoothing_control: Any = None
    capture_control: Any = None


@dataclass
class PlotAreaWidgets:
    """Typed references to main paned containers, plot canvas, zoom bar, and graph options."""

    main_frame: Any = None
    plot_and_opt_frame: Any = None
    plot_frame: Any = None
    plot_canvas: Any = None
    xaxis_zoom: Any = None
    graph_options_frame: Any = None
    graph_options_inner_frame: Any = None


@dataclass
class StatusBarWidgets:
    """Typed references to bottom status bar labels."""

    status_label: Any = None
    acquisition_label: Any = None
    integration_label: Any = None
    history_label: Any = None
    last_window_title: str | None = None


@dataclass(frozen=True)
class PlotCanvasCallbacks:
    """Canvas Matplotlib interaction callbacks wired by PlotView."""

    on_scroll: Callable[[Any], None]
    on_motion: Callable[[Any], None]
    on_leave: Callable[[Any], None]


@dataclass(frozen=True)
class CapturePanelConfig:  # pylint: disable=too-many-instance-attributes
    """Static capability and initial-value snapshot needed to build capture controls."""

    refresh_type: RefreshType
    has_spectrometer: bool = False
    integration_data: dict[str, Any] = field(default_factory=dict)
    disabled_minmax: bool = False
    exposure_limits_ms: tuple[float, float] = (1.0, 65535.0)
    capture_data: dict[str, Any] | None = None
    show_dark_corr: bool = False
    show_nl_corr: bool = False
    show_max_fps: bool = False
    max_fps_limits: tuple[float, float] = (0.0, 999.0)


@dataclass(frozen=True)
class CaptureControlCallbacks:
    """Capture-panel control callbacks wired by PlotView."""

    on_integration: Callable[[dict], None]
    on_sampling: Callable[[dict], None]
    on_smoothing: Callable[[dict], None]
    on_capture: Callable[[dict], None]


@dataclass(frozen=True)
class PlotViewConfig:
    """Complete configuration needed by PlotView.build()."""

    toolbar_action_groups: list[list[Any]]
    history_action_groups: list[list[Any]]
    capture_config: CapturePanelConfig
    canvas_callbacks: PlotCanvasCallbacks
    capture_callbacks: CaptureControlCallbacks
    navigation_action_specs: list[ActionSpec]
    history_callbacks: HistoryCallbacks


class PlotView:  # pylint: disable=too-many-public-methods
    """Owns all Tk widgets, geometry, and styling for the main plot window."""

    def __init__(self, root, *, initial_title: str | None = None):
        self.root = root
        self.shortcuts = ShortcutRegistry()
        self.toolbar = ToolbarWidgets()
        self.history = HistoryWidgets()
        self.capture = CaptureWidgets()
        self.plot_area = PlotAreaWidgets()
        self.status_bar = StatusBarWidgets(last_window_title=initial_title)

    @classmethod
    def headless(
        cls,
        root,
        *,
        toolbar: ToolbarWidgets | None = None,
        history: HistoryWidgets | None = None,
        capture: CaptureWidgets | None = None,
        plot_area: PlotAreaWidgets | None = None,
        status_bar: StatusBarWidgets | None = None,
        initial_title: str | None = None,
    ) -> 'PlotView':
        """Create a pre-wired PlotView for headless tests without building Tk widgets."""
        # pylint: disable=too-many-arguments
        view = cls(root, initial_title=initial_title)
        if toolbar is not None:
            view.toolbar = toolbar
        if history is not None:
            view.history = history
        if capture is not None:
            view.capture = capture
        if plot_area is not None:
            view.plot_area = plot_area
        if status_bar is not None:
            view.status_bar = status_bar
            if view.status_bar.last_window_title is None:
                view.status_bar.last_window_title = initial_title
        return view

    def configure_styles(self) -> None:
        """Configure shared Treeview and flat toolbar button styles."""
        configure_default_styles(self.root)

        # FIXME: I hate you, ttk  # pylint: disable=fixme
        style = ttk.Style(self.root)
        style.configure('Flat.TButton', relief="flat", borderwidth=0)
        style.configure('Flat.TCheckbutton', relief="flat", padding=3)
        style.map("Flat.TCheckbutton", relief=[
            ("!selected", "flat"),
            ("selected", "sunken"),
        ])
        style.layout('Flat.TCheckbutton', style.layout('TButton'))

    def build(self, config: PlotViewConfig) -> None:
        """Build the full Tk layout hierarchy and attach callbacks."""
        self.configure_styles()

        self.root.grid_rowconfigure(0, weight=0)
        self.root.grid_rowconfigure(1, weight=1)
        self.root.grid_rowconfigure(2, weight=0)
        self.root.grid_columnconfigure(0, weight=1)

        icon_frame = self.build_icon_frame(
            self.root, config.toolbar_action_groups, config.navigation_action_specs
        )
        icon_frame.grid(row=0, column=0, sticky="ew")

        main_frame = self.build_main_frame(self.root, config)
        main_frame.grid(row=1, column=0, sticky="nsew")

        bottom_frame = self.build_bottom_frame(self.root)
        bottom_frame.grid(row=2, column=0, sticky="ew")
        self.set_status('Ready.')

    def build_icon_frame(
        self,
        parent,
        toolbar_groups: list[list[Any]],
        navigation_action_specs: Sequence[ActionSpec] = (),
    ):
        """Build the top icon bar and graph-switching shortcuts."""
        frame = tk.Frame(parent)

        widgets = self.create_button_groups(frame, toolbar_groups)
        self.toolbar.buttons.update(widgets)
        self.toolbar.refresh_toggle_button = widgets.get('refresh_toggle_button')
        self.toolbar.auto_capture_button = widgets.get('auto_capture_button')
        self.toolbar.snap_button = widgets.get('snap_button')
        self.toolbar.graph_type_dropdown = widgets.get('graph_type_dropdown')
        self.toolbar.capture_options_toggle_button = widgets.get(
            'capture_options_toggle_button'
        )
        self.toolbar.graph_options_toggle_button = widgets.get(
            'graph_options_toggle_button'
        )

        # Extra key bindings (non-button graph-switching shortcuts).
        self.shortcuts.register_many(self.root, navigation_action_specs)

        return frame

    def create_button_groups(
        self, frame, tool_groups, *, stretch_sep_last: bool = True
    ) -> dict[str, Any]:
        """Populate grouped buttons/dropdowns inside ``frame`` and return them by name."""
        col = 0
        non_empty_groups = [group for group in tool_groups if group]
        created: dict[str, Any] = {}

        for gi, group in enumerate(non_empty_groups):
            if gi != 0:
                if stretch_sep_last and gi == len(non_empty_groups) - 1:
                    stretch_sep = tk.Frame(frame)
                    stretch_sep.grid(row=0, column=col, sticky='nsew')
                    frame.grid_columnconfigure(col, weight=1)
                    col += 1
                else:
                    sep = Separator(frame)
                    sep.grid(row=0, column=col, sticky='ns', padx=3, pady=2)
                    col += 1

            for tool in group:
                if isinstance(tool, ActionSpec):
                    widget = create_action_widget(
                        frame, tool, root=self.root, registry=self.shortcuts
                    )
                    created[tool.name] = widget
                else:
                    ui_element, factory = tool
                    widget = factory(frame)
                    if ui_element:
                        created[ui_element] = widget

                widget.grid(row=0, column=col, padx=1, pady=1)
                col += 1

        return created

    def build_main_frame(self, parent, config: PlotViewConfig):
        """Build horizontal paned main frame with collapsible history and plot/options."""
        main_frame = CollapsiblePanedWindow(
            parent, orient="horizontal", max_collapsible_fraction=0.5
        )
        main_frame.grid(row=0, column=0, sticky="nsew")
        self.plot_area.main_frame = main_frame

        self.history.frame = self.build_history_frame(
            main_frame, config.history_action_groups, config.history_callbacks
        )

        plot_and_opt_frame = CollapsibleFrame(main_frame, orient="vertical")
        self.plot_area.plot_and_opt_frame = plot_and_opt_frame

        self.plot_area.graph_options_frame = self.build_graph_options_frame(
            plot_and_opt_frame
        )
        self.capture.frame = self.build_capture_options_frame(
            plot_and_opt_frame, config.capture_config, config.capture_callbacks
        )
        self.plot_area.plot_frame = self.build_plot_frame(
            plot_and_opt_frame, config.canvas_callbacks
        )

        plot_and_opt_frame.register_collapsible(self.capture.frame)
        plot_and_opt_frame.register_collapsible(self.plot_area.graph_options_frame)
        plot_and_opt_frame.set_main(self.plot_area.plot_frame)
        main_frame.set_main(plot_and_opt_frame)

        return main_frame

    def build_history_frame(
        self,
        parent,
        history_action_groups: list[list[Any]],
        history_callbacks: HistoryCallbacks,
    ):
        """Build collapsible history panel with toolbar and Treeview."""
        outer_frame = tk.Frame(parent)
        # do NOT call grid(), this is managed by CollapsiblePanedWindow

        outer_frame.grid_columnconfigure(0, weight=1)
        outer_frame.grid_rowconfigure(1, weight=1)

        top_vsep = Separator(outer_frame, orient="horizontal")
        top_vsep.grid(row=0, column=0, sticky='ew')

        frame = tk.Frame(outer_frame)
        frame.grid(row=1, column=0, sticky='nsew')
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(2, weight=1)

        label = ttk.Label(frame, text="History")
        label.grid(row=0, column=0, sticky="n", pady=5)

        buttons = tk.Frame(frame)
        buttons.grid(row=1, column=0, sticky="n")
        buttons.grid_columnconfigure(0, weight=1)

        created = self.create_button_groups(
            buttons, history_action_groups, stretch_sep_last=False
        )
        self.history.buttons.update(created)
        self.history.last_spectrum_button = created.get('last_spectrum_button')

        tree_frame = tk.Frame(frame)
        tree_frame.grid(row=2, column=0, sticky='nsew')
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)

        tree = HistoryTreeview(
            tree_frame,
            callbacks=history_callbacks,
            shortcut_registry=self.shortcuts,
        )
        scrollbar = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)

        self.history.table = tree
        self.history.scrollbar = scrollbar

        tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

        bot_vsep = Separator(outer_frame, orient="horizontal")
        bot_vsep.grid(row=3, column=0, sticky='ew')

        return outer_frame

    def build_plot_frame(self, parent, canvas_callbacks: PlotCanvasCallbacks):
        """Build plot container holding the Matplotlib Tk canvas and X-axis zoom slider."""
        plot_frame = tk.Frame(parent)
        # do NOT call grid(), this is managed by CollapsiblePanedWindow

        plot_widget = self.build_plot(plot_frame, canvas_callbacks)
        plot_widget.grid(row=1, column=0, sticky='nsew')

        # When mouse over, set focus...
        plot_widget.bind('<Enter>', lambda _event: plot_widget.focus_set())

        canvas = self.plot_area.plot_canvas
        axis = canvas.figure.axes[0]
        self.plot_area.xaxis_zoom = XAxisZoomControl(plot_frame, canvas, axis)
        self.plot_area.xaxis_zoom.grid(row=2, column=0, sticky='nsew', padx=0, pady=0)

        plot_frame.grid_columnconfigure(0, weight=1)
        plot_frame.grid_rowconfigure(1, weight=1)

        return plot_frame

    def build_plot(self, parent, canvas_callbacks: PlotCanvasCallbacks):
        """Create Figure, Matplotlib Tk canvas, and attach canvas event handlers."""
        fig = Figure()
        fig.add_subplot(111)

        canvas = FigureCanvasTkAgg(fig, parent)
        fig.set_layout_engine('compressed')
        attach_tk_canvas_size_sync(canvas)

        canvas.mpl_connect('scroll_event', canvas_callbacks.on_scroll)
        canvas.mpl_connect('motion_notify_event', canvas_callbacks.on_motion)
        canvas.mpl_connect('axes_leave_event', canvas_callbacks.on_leave)

        self.plot_area.plot_canvas = canvas
        return canvas.get_tk_widget()

    def build_graph_options_frame(self, parent):
        """Build collapsible container for GraphOptionsPanel."""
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
        self.plot_area.graph_options_inner_frame = inner

        return outer

    @staticmethod
    def _populate_disabled_capture_frame(cof_outer, has_spectrometer: bool) -> None:
        cof = tk.Frame(cof_outer)
        cof.grid(row=1, column=0, sticky='nsew', padx=5, pady=5)
        cof.grid_columnconfigure(0, weight=1)
        cof.grid_rowconfigure(1, weight=1)
        msg = (
            "No spectrometer, no options."
            if not has_spectrometer
            else "Capture disabled, no options."
        )
        ttk.Label(cof, text=msg, justify=tk.CENTER, anchor='center').grid(
            row=0, column=0, sticky='nsew'
        )

    def build_capture_options_frame(
        self,
        parent,
        capture_config: CapturePanelConfig,
        callbacks: CaptureControlCallbacks,
    ):
        """Build collapsible capture options panel for integration, sampling, smoothing, etc."""
        cof_outer = tk.Frame(parent)
        # do NOT call grid(), this is managed by CollapsiblePanedWindow
        cof_outer.grid_columnconfigure(0, weight=1)
        cof_outer.grid_rowconfigure(1, weight=1)

        Separator(cof_outer, orient="horizontal").grid(row=0, column=0, sticky='ew')

        if capture_config.refresh_type == RefreshType.DISABLED:
            self._populate_disabled_capture_frame(
                cof_outer, capture_config.has_spectrometer
            )
            return cof_outer

        cof = WrapFrame(
            cof_outer,
            padx=5,
            pady=5,
            on_height_change=lambda _h: (
                parent.update_collapsible_size(cof_outer)
                if hasattr(parent, 'update_collapsible_size')
                else None
            ),
        )
        cof.grid(row=1, column=0, sticky='nsew', padx=5, pady=5)

        self.capture.integration_control = IntegrationControl(
            cof,
            data=capture_config.integration_data,
            disabled_minmax=capture_config.disabled_minmax,
            exposure_limits=capture_config.exposure_limits_ms,
            on_change=callbacks.on_integration,
        )
        self.capture.sampling_control = SamplingControl(
            cof, on_change=callbacks.on_sampling
        )
        self.capture.smoothing_control = SmoothingControl(
            cof, on_change=callbacks.on_smoothing
        )
        controls = [
            self.capture.integration_control,
            self.capture.sampling_control,
            self.capture.smoothing_control,
        ]

        if capture_config.capture_data is not None:
            self.capture.capture_control = CaptureControl(
                cof,
                data=capture_config.capture_data,
                show_dark_corr=capture_config.show_dark_corr,
                show_nl_corr=capture_config.show_nl_corr,
                show_max_fps=capture_config.show_max_fps,
                max_fps_limits=capture_config.max_fps_limits,
                on_change=callbacks.on_capture,
            )
            controls.append(self.capture.capture_control)

        cof.add_many(controls)
        return cof_outer

    def build_bottom_frame(self, parent):
        """Build bottom status bar labels and tooltips."""
        frame = tk.Frame(parent)
        frame.grid_columnconfigure(0, weight=1)

        status_label = ttk.Label(frame, text="", justify=tk.LEFT, anchor='nw')
        status_label.grid(row=0, column=0, sticky="nsew", padx=5)
        self.status_bar.status_label = status_label
        self.set_status('Initializing...')
        ToolTip(
            status_label,
            text=lambda: 'Status: ' + status_label.cget('text'),
            above=True,
        )

        acq_label = ttk.Label(frame, text="n/a", justify=tk.LEFT, anchor='nw')
        acq_label.grid(row=0, column=1, sticky="nsew", padx=5)
        self.status_bar.acquisition_label = acq_label
        ToolTip(
            acq_label,
            text=lambda: 'Acquisition status: ' + acq_label.cget('text'),
            above=True,
        )

        int_label = ttk.Label(frame, text="n/a", justify=tk.LEFT, anchor='nw')
        int_label.grid(row=0, column=2, sticky="nsew", padx=5)
        self.status_bar.integration_label = int_label
        ToolTip(
            int_label,
            text=lambda: 'Integration time: ' + int_label.cget('text'),
            above=True,
        )

        hist_label = ttk.Label(frame, text="0/0", justify=tk.LEFT, anchor='nw')
        hist_label.grid(row=0, column=3, sticky="nsew", padx=5)
        self.status_bar.history_label = hist_label
        ToolTip(
            hist_label,
            text=lambda: 'Acquisition history: ' + hist_label.cget('text'),
            above=True,
        )

        return frame

    def set_status(self, message: str) -> None:
        """Update bottom status bar text and emit debug log."""
        set_status_label(self.status_bar.status_label, message)

    def set_window_title(self, title: str) -> None:
        """Update root window title if it changed."""
        if title != self.status_bar.last_window_title:
            self.root.title(title)
            self.status_bar.last_window_title = title

    def set_bottom_labels(self, history_label: str, spectrum) -> None:
        """Synchronize bottom bar history/acquisition/integration labels."""
        if self.status_bar.history_label is None:
            return
        self.status_bar.history_label.config(text=history_label)

        if self.status_bar.acquisition_label is not None:
            self.status_bar.acquisition_label.config(
                text=spectrum.status if spectrum and spectrum.status is not None else 'n/a'
            )
        if self.status_bar.integration_label is not None:
            self.status_bar.integration_label.config(
                text=f'{spectrum.time} ms' if spectrum and spectrum.time is not None else 'n/a'
            )

    def set_auto_capture_state(self, enabled: bool) -> None:
        """Sync auto-capture toggle button and snapshot button availability."""
        if self.toolbar.auto_capture_button is not None:
            self.toolbar.auto_capture_button.set_state(enabled)
        if self.toolbar.snap_button is not None:
            self.toolbar.snap_button.disabled = enabled

    def set_refresh_state(self, active: bool) -> None:
        """Sync refresh toggle button state."""
        if self.toolbar.refresh_toggle_button is not None:
            self.toolbar.refresh_toggle_button.set_state(active)

    def set_has_live(self, has_live: bool) -> None:
        """Enable or disable go-to-live button based on live-spectrum presence."""
        if self.history.last_spectrum_button is not None:
            self.history.last_spectrum_button.disabled = not has_live

    def set_integration_time(self, integration_time) -> None:
        """Update IntegrationControl readout when mounted."""
        if self.capture.integration_control is not None:
            self.capture.integration_control.integration_time = integration_time

    def set_active_graph_type(self, graph_type: GraphType) -> None:
        """Select active entry in the graph type dropdown."""
        if self.toolbar.graph_type_dropdown is not None:
            self.toolbar.graph_type_dropdown.set_active(graph_type)

    def sync_history_delta(
        self, delta: StateChange, live_item, has_live: bool
    ) -> None:
        """Apply a PlotState delta to HistoryTreeview rows, bounds, and live button."""
        table = self.history.table
        if table is not None:
            if delta.live_added:
                table.add_item(live_item, position=0, select=False)
            for item in delta.removed:
                table.delete_item(item)
            for item in delta.added:
                table.add_item(item, select=False)
            for item in delta.updated:
                table.update_item(item)

        history_changed = any(
            (delta.live_added, delta.added, delta.removed, delta.updated)
        )
        main_frame = self.plot_area.main_frame
        if (
            history_changed
            and main_frame is not None
            and self.history.frame is not None
            and hasattr(main_frame, 'refresh_collapsible_bounds')
        ):
            main_frame.refresh_collapsible_bounds(self.history.frame)

        self.set_has_live(has_live)

    def select_history_item(self, item) -> None:
        """Select ``item`` in HistoryTreeview when mounted."""
        if self.history.table is not None:
            self.history.table.select_item(item)

    def update_history_item(self, item) -> None:
        """Update ``item`` row in HistoryTreeview when mounted."""
        if self.history.table is not None:
            self.history.table.update_item(item)

    def history_natural_width(self) -> int:
        """Return width needed to show full history entry names without truncation."""
        hf = self.history.frame
        ht = self.history.table
        sb = self.history.scrollbar
        base = hf.winfo_reqwidth() if hf is not None else 0
        if ht is None:
            return base
        sb_w = sb.winfo_reqwidth() if sb is not None else 0
        return max(base, ht.natural_width() + sb_w + 4)

    def show_history_panel(self, show: bool) -> None:
        """Show or hide the collapsible history panel."""
        main_frame = self.plot_area.main_frame
        if main_frame is None or self.history.frame is None:
            LOGGER.debug("no main frame / history frame")
            return
        if show:
            main_frame.set_collapsible(
                self.history.frame, max_size=self.history_natural_width
            )
        else:
            main_frame.set_collapsible(None)

    def show_capture_options_panel(self, show: bool) -> None:
        """Show or hide the capture options panel independently of graph options."""
        paned = self.plot_area.plot_and_opt_frame
        panel = self.capture.frame
        if paned is None or panel is None:
            LOGGER.debug("no plot+opt frame / capture options frame")
            return
        paned.show_collapsible(panel, bool(show))

    def show_graph_options_panel(self, show: bool) -> None:
        """Show or hide the graph options panel independently of capture options."""
        paned = self.plot_area.plot_and_opt_frame
        panel = self.plot_area.graph_options_frame
        if paned is None or panel is None:
            LOGGER.debug("no plot+opt frame / graph options frame")
            return
        paned.show_collapsible(panel, bool(show))

    def update_graph_options_height(self, _height: int = 0) -> None:
        """Update collapsible pane size when graph options height changes."""
        paned = self.plot_area.plot_and_opt_frame
        panel = self.plot_area.graph_options_frame
        if paned is not None and panel is not None and hasattr(paned, 'update_collapsible_size'):
            paned.update_collapsible_size(panel)

    def mount_graph_options(
        self, specs, initial_options, on_change, lim_fetchers
    ) -> GraphOptionsPanel | None:
        """Mount a GraphOptionsPanel inside the graph-options inner container if present."""
        inner = self.plot_area.graph_options_inner_frame
        if inner is None:
            return None
        panel = GraphOptionsPanel(
            parent=inner,
            specs=specs,
            initial_options=initial_options,
            on_change=on_change,
            lim_fetchers=lim_fetchers,
            on_height_change=self.update_graph_options_height,
        )
        self.update_graph_options_height()
        return panel

    def set_zoom_disabled(self, disabled: bool) -> None:
        """Enable or disable X-axis zoom control if mounted."""
        if self.plot_area.xaxis_zoom is not None:
            self.plot_area.xaxis_zoom.disabled = disabled

    def sync_zoom_limits(self, xlim, *, reset_zoom: bool) -> None:
        """Synchronize zoom controller limits when zoom control is mounted."""
        xaz = self.plot_area.xaxis_zoom
        if xaz is not None:
            xaz.update_limits(xlim=xlim, reset_zoom=reset_zoom)

    def zoom_showing_all(self) -> bool:
        """Whether zoom controller is currently showing full X-axis range."""
        xaz = self.plot_area.xaxis_zoom
        return bool(xaz.showing_all) if xaz is not None else False

    def handle_plot_scroll(self, event) -> None:
        """Delegate Matplotlib canvas scroll event to X-axis zoom control."""
        if self.plot_area.xaxis_zoom is not None:
            self.plot_area.xaxis_zoom.scroll_handler(event)
