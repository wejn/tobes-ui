"""Typed Tk view layer for PlotGUI layout, widget access, and UI presentation."""

from collections.abc import Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
import tkinter as tk
from tkinter import ttk
from typing import Any, Callable

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from tobes_ui.common_gui import (
    attach_tk_canvas_size_sync,
    attach_window_dpi_awareness,
    configure_default_styles,
    set_status_label,
    sync_tk_canvas_size,
)
from tobes_ui.controls.capture import CaptureControl
from tobes_ui.controls.integration import IntegrationControl
from tobes_ui.controls.sampling import SamplingControl
from tobes_ui.controls.smoothing import SmoothingControl
from tobes_ui.controls.x_axis_zoom import XAxisZoomControl
from tobes_ui.graph_options import GraphOptionsPanel
from tobes_ui.history_treeview import HistoryCallbacks, HistoryTreeview
from tobes_ui.plot_state import StateChange
from tobes_ui.tooltip import ToolTip
from tobes_ui.types import GraphType, RefreshType
from tobes_ui.ui_elements import (
    ActionSpec,
    Button,
    CollapsibleFrame,
    CollapsiblePanedWindow,
    GRAPH_TYPE_SPECS,
    Separator,
    ShortcutRegistry,
    ToggleButton,
    create_action_widget,
)
from tobes_ui.wrap_frame import WrapFrame


@dataclass
class ToolbarWidgets:
    """Typed references to main toolbar widgets."""

    refresh_toggle_button: ToggleButton | None = None
    auto_capture_button: ToggleButton | None = None
    snap_button: Button | None = None
    graph_type_buttons: dict[GraphType, ToggleButton] = field(default_factory=dict)
    capture_options_toggle_button: ToggleButton | None = None
    graph_options_toggle_button: ToggleButton | None = None
    buttons: dict[str, tk.Widget] = field(default_factory=dict)


@dataclass
class HistoryWidgets:  # pylint: disable=too-many-instance-attributes
    """Typed references to history panel widgets."""

    frame: tk.Frame | None = None
    inner_frame: tk.Frame | None = None
    buttons_frame: WrapFrame | None = None
    button_groups: list[tk.Frame] = field(default_factory=list)
    table: HistoryTreeview | None = None
    scrollbar: ttk.Scrollbar | None = None
    last_spectrum_button: Button | None = None
    buttons: dict[str, tk.Widget] = field(default_factory=dict)


@dataclass
class CaptureWidgets:
    """Typed references to capture options widgets."""

    frame: tk.Frame | None = None
    integration_control: IntegrationControl | None = None
    sampling_control: SamplingControl | None = None
    smoothing_control: SmoothingControl | None = None
    capture_control: CaptureControl | None = None


@dataclass
class PlotAreaWidgets:
    """Typed references to main paned containers, plot canvas, zoom bar, and graph options."""

    main_frame: CollapsiblePanedWindow | None = None
    plot_and_opt_frame: CollapsibleFrame | None = None
    plot_frame: tk.Frame | None = None
    plot_canvas: FigureCanvasTkAgg | None = None
    xaxis_zoom: XAxisZoomControl | None = None
    graph_options_frame: tk.Frame | None = None
    graph_options_inner_frame: tk.Frame | None = None


@dataclass
class StatusBarWidgets:
    """Typed references to bottom status bar labels."""

    status_label: ttk.Label | None = None
    acquisition_label: ttk.Label | None = None
    integration_label: ttk.Label | None = None
    history_label: ttk.Label | None = None
    last_window_title: str | None = None


@dataclass(frozen=True)
class PlotCanvasCallbacks:
    """Canvas Matplotlib interaction callbacks wired by PlotView."""

    on_scroll: Callable[[Any], None]
    on_motion: Callable[[Any], None]
    on_leave: Callable[[Any], None]
    on_button_press: Callable[[Any], None] | None = None
    on_button_release: Callable[[Any], None] | None = None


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

    # Native themes where TButton ignores relief and (on Windows vista/xpnative)
    # lacks a selected state; Toolbutton renders native toolbar states including
    # pressed/checked/hot. Padding matches Tk's Toolbutton defaults (4 on Windows
    # where Toolbutton.border has NOPAD, 2 on macOS aqua).
    _TOOLBUTTON_THEME_PADDING = {
        'aqua': 2,
        'vista': 4,
        'xpnative': 4,
    }

    def __init__(self, root, *, initial_title: str | None = None):
        self.root = root
        self.shortcuts = ShortcutRegistry()
        self.toolbar = ToolbarWidgets()
        self.history = HistoryWidgets()
        self.capture = CaptureWidgets()
        self.plot_area = PlotAreaWidgets()
        self.status_bar = StatusBarWidgets(last_window_title=initial_title)

    def configure_styles(self) -> None:
        """Configure shared Treeview and flat toolbar button styles."""
        configure_default_styles(self.root)

        # FIXME: I hate you, ttk  # pylint: disable=fixme
        style = ttk.Style(self.root)
        theme_use = getattr(style, 'theme_use', None)
        theme = theme_use() if callable(theme_use) else None
        if theme in self._TOOLBUTTON_THEME_PADDING:
            toolbutton_layout = style.layout('Toolbutton')
            padding = self._TOOLBUTTON_THEME_PADDING[theme]
            style.layout('Flat.TButton', toolbutton_layout)
            style.layout('Flat.TCheckbutton', toolbutton_layout)
            style.configure('Flat.TButton', padding=padding, width=0, anchor='center')
            style.configure('Flat.TCheckbutton', padding=padding, width=0, anchor='center')
            return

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
        attach_window_dpi_awareness(self.root, self.on_dpi_change)

    def reload_icons(self) -> None:
        """Reload all toolbar and history icons and refresh wrapping history bounds."""
        for widget in (*self.toolbar.buttons.values(), *self.history.buttons.values()):
            reload_icon = getattr(widget, 'reload_icon', None)
            if callable(reload_icon):
                reload_icon()
        try:
            self.root.update_idletasks()
        except tk.TclError:
            pass
        self._sync_history_button_layout()
        if (
            self.plot_area.main_frame is not None
            and self.history.frame is not None
        ):
            self.plot_area.main_frame.refresh_collapsible_bounds(self.history.frame)

    def on_dpi_change(self) -> None:
        """Refresh Matplotlib canvas, history columns, and icons after DPI change."""
        canvas = self.plot_area.plot_canvas
        if canvas is not None:
            update_dpr = getattr(canvas, '_update_device_pixel_ratio', None)
            if callable(update_dpr):
                update_dpr()
            sync_tk_canvas_size(canvas)
        if self.history.table is not None:
            refresh_columns = getattr(self.history.table, 'refresh_columns', None)
            if callable(refresh_columns):
                refresh_columns()
        self.reload_icons()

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
        self.toolbar.graph_type_buttons = {
            spec.graph_key: widgets[spec.button_name]
            for spec in GRAPH_TYPE_SPECS
            if spec.button_name in widgets
        }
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

    def create_wrapping_button_groups(
        self, wrap_frame: WrapFrame, tool_groups
    ) -> tuple[dict[str, Any], list[tk.Frame]]:
        """Create grouped button subframes managed by ``wrap_frame``."""
        non_empty_groups = [group for group in tool_groups if group]
        created: dict[str, Any] = {}
        group_frames: list[tk.Frame] = []

        for group in non_empty_groups:
            group_frame = tk.Frame(wrap_frame)
            for col, tool in enumerate(group):
                if isinstance(tool, ActionSpec):
                    widget = create_action_widget(
                        group_frame, tool, root=self.root, registry=self.shortcuts
                    )
                    created[tool.name] = widget
                else:
                    ui_element, factory = tool
                    widget = factory(group_frame)
                    if ui_element:
                        created[ui_element] = widget
                widget.grid(row=0, column=col, padx=1, pady=1)
            group_frames.append(group_frame)

        wrap_frame.add_many(group_frames)
        return created, group_frames

    def _sync_history_button_layout(self) -> None:
        """Keep history column wide enough for its largest button group and reflow."""
        if self.history.buttons_frame is None:
            return
        try:
            min_group_w = max(
                (g.winfo_reqwidth() for g in self.history.button_groups), default=0
            )
            if self.history.inner_frame is not None and min_group_w > 0:
                self.history.inner_frame.grid_columnconfigure(0, minsize=min_group_w + 12)
            self.history.buttons_frame.reflow()
        except tk.TclError:
            pass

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

        buttons = WrapFrame(frame, padx=6, pady=2)
        buttons.grid(row=1, column=0, sticky="ew")

        created, group_frames = self.create_wrapping_button_groups(
            buttons, history_action_groups
        )
        self.history.inner_frame = frame
        self.history.buttons_frame = buttons
        self.history.button_groups = group_frames
        self.history.buttons.update(created)
        self.history.last_spectrum_button = created.get('last_spectrum_button')
        self._sync_history_button_layout()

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
        if canvas_callbacks.on_button_press is not None:
            canvas.mpl_connect('button_press_event', canvas_callbacks.on_button_press)
        if canvas_callbacks.on_button_release is not None:
            canvas.mpl_connect('button_release_event', canvas_callbacks.on_button_release)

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
        self.status_bar.history_label.config(text=history_label)
        self.status_bar.acquisition_label.config(
            text=spectrum.status if spectrum and spectrum.status is not None else 'n/a'
        )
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
        self.history.last_spectrum_button.disabled = not has_live

    def set_integration_time(self, integration_time) -> None:
        """Update IntegrationControl readout when mounted."""
        if self.capture.integration_control is not None:
            self.capture.integration_control.integration_time = integration_time

    def set_active_graph_type(self, graph_type: GraphType) -> None:
        """Select active button among the graph type radio toggle buttons."""
        buttons = self.toolbar.graph_type_buttons
        if buttons and graph_type not in buttons:
            raise ValueError(f"graph type: {graph_type} not known")
        for gt, btn in buttons.items():
            btn.set_state(gt == graph_type)

    def sync_history_delta(
        self, delta: StateChange, live_item, has_live: bool
    ) -> None:
        """Apply a PlotState delta to HistoryTreeview rows, bounds, and live button."""
        table = self.history.table
        if delta.live_added:
            table.add_item(live_item, position=0, select=False)
        for item in delta.removed:
            table.delete_item(item)
        for item in delta.added:
            table.add_item(item, select=False)
        for item in delta.updated:
            table.update_item(item)

        if any((delta.live_added, delta.added, delta.removed, delta.updated)):
            self.plot_area.main_frame.refresh_collapsible_bounds(self.history.frame)

        self.set_has_live(has_live)

    def select_history_item(self, item) -> None:
        """Select ``item`` in HistoryTreeview."""
        self.history.table.select_item(item)

    def see_current_history_item(self) -> None:
        """Scroll HistoryTreeview so the currently active item is visible."""
        self.history.table.see_current()

    def update_history_item(self, item) -> None:
        """Update ``item`` row in HistoryTreeview."""
        self.history.table.update_item(item)

    def set_history_item_colors(self, colors: dict[int, str] | None) -> None:
        """Update optional overlay curve color swatches in HistoryTreeview."""
        width_changed = self.history.table.set_item_colors(colors)
        if (
            width_changed
            and self.plot_area.main_frame is not None
            and self.history.frame is not None
        ):
            self.plot_area.main_frame.refresh_collapsible_bounds(self.history.frame)

    def history_natural_width(self) -> int:
        """Return width needed to show full history entry names without truncation."""
        base = self.history.frame.winfo_reqwidth()
        sb_w = self.history.scrollbar.winfo_reqwidth()
        return max(base, self.history.table.natural_width() + sb_w + 4)

    def _sync_toggle_button(self, name: str, active: bool) -> None:
        btn = self.toolbar.buttons.get(name)
        if btn is not None and hasattr(btn, 'set_state'):
            btn.set_state(bool(active))

    def show_history_panel(self, show: bool) -> None:
        """Show or hide the collapsible history panel."""
        main_frame = self.plot_area.main_frame
        if main_frame is None or (show and self.history.frame is None):
            return
        if show:
            main_frame.set_collapsible(
                self.history.frame, max_size=self.history_natural_width
            )
        else:
            main_frame.set_collapsible(None)
        self._sync_toggle_button('history_toggle_button', show)

    def show_capture_options_panel(self, show: bool) -> None:
        """Show or hide the capture options panel independently of graph options."""
        frame = self.plot_area.plot_and_opt_frame
        if frame is None or self.capture.frame is None:
            return
        frame.show_collapsible(self.capture.frame, bool(show))
        self._sync_toggle_button('capture_options_toggle_button', show)

    def show_graph_options_panel(self, show: bool) -> None:
        """Show or hide the graph options panel independently of capture options."""
        frame = self.plot_area.plot_and_opt_frame
        if frame is None or self.plot_area.graph_options_frame is None:
            return
        frame.show_collapsible(self.plot_area.graph_options_frame, bool(show))
        self._sync_toggle_button('graph_options_toggle_button', show)

    def history_panel_visible(self) -> bool:
        """Return whether the history panel is currently visible."""
        main_frame = self.plot_area.main_frame
        if main_frame is None or self.history.frame is None:
            return False
        return bool(main_frame.is_collapsible_visible(self.history.frame))

    def capture_options_panel_visible(self) -> bool:
        """Return whether the capture options panel is currently visible."""
        frame = self.plot_area.plot_and_opt_frame
        if frame is None or self.capture.frame is None:
            return False
        return bool(frame.is_collapsible_visible(self.capture.frame))

    def graph_options_panel_visible(self) -> bool:
        """Return whether the graph options panel is currently visible."""
        frame = self.plot_area.plot_and_opt_frame
        if frame is None or self.plot_area.graph_options_frame is None:
            return False
        return bool(frame.is_collapsible_visible(self.plot_area.graph_options_frame))

    def get_history_sash(self) -> int | None:
        """Return the current or last-remembered history panel sash position."""
        main_frame = self.plot_area.main_frame
        if main_frame is None or self.history.frame is None:
            return None
        return main_frame.get_collapsible_sash(self.history.frame)

    def set_history_sash(self, pos: int) -> None:
        """Set or pre-seed the history panel sash position."""
        main_frame = self.plot_area.main_frame
        if main_frame is None or self.history.frame is None:
            return
        main_frame.set_collapsible_sash(self.history.frame, pos)

    def update_graph_options_height(self, _height: int = 0) -> None:
        """Update collapsible pane size when graph options height changes."""
        self.plot_area.plot_and_opt_frame.update_collapsible_size(
            self.plot_area.graph_options_frame
        )

    @contextmanager
    def _suppress_canvas_draw_idle(self):
        """Cancel stale idle draws and suppress draw_idle during atomic layout swaps."""
        canvas = self.plot_area.plot_canvas
        if canvas is None:
            yield
            return
        idle_id = getattr(canvas, '_idle_draw_id', None)
        if idle_id is not None and hasattr(canvas, 'get_tk_widget'):
            try:
                canvas.get_tk_widget().after_cancel(idle_id)
            except (AttributeError, tk.TclError):
                pass
            try:
                canvas._idle_draw_id = None  # pylint: disable=protected-access
            except (AttributeError, TypeError):
                pass
        had_instance_attr = 'draw_idle' in getattr(canvas, '__dict__', {})
        orig_draw_idle = getattr(canvas, 'draw_idle', None)
        if not callable(orig_draw_idle):
            yield
            return
        canvas.draw_idle = lambda: None
        try:
            yield
        finally:
            if had_instance_attr:
                canvas.draw_idle = orig_draw_idle
            else:
                try:
                    delattr(canvas, 'draw_idle')
                except AttributeError:
                    pass

    def mount_graph_options(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, specs, initial_options, on_change, lim_fetchers, *, replace=None,
        dark_available: bool = False, blackbody_available: bool = True,
    ) -> GraphOptionsPanel:
        """Mount a GraphOptionsPanel atomically, replacing ``replace`` without extra redraws."""
        with self._suppress_canvas_draw_idle():
            panel = GraphOptionsPanel(
                parent=self.plot_area.graph_options_inner_frame,
                specs=specs,
                initial_options=initial_options,
                on_change=on_change,
                lim_fetchers=lim_fetchers,
                on_height_change=self.update_graph_options_height,
                defer_mount=True,
                dark_available=dark_available,
                blackbody_available=blackbody_available,
            )
            if replace is not None:
                replace.destroy()
            panel.mount()
            self.update_graph_options_height()
        return panel

    def set_zoom_disabled(self, disabled: bool) -> None:
        """Enable or disable X-axis zoom control."""
        zoom = self.plot_area.xaxis_zoom
        was_panning = bool(getattr(zoom, 'is_panning', False))
        zoom.disabled = disabled
        if disabled and was_panning:
            self.set_plot_cursor('')

    def sync_zoom_limits(self, xlim, *, reset_zoom: bool) -> None:
        """Synchronize zoom controller limits."""
        self.plot_area.xaxis_zoom.update_limits(xlim=xlim, reset_zoom=reset_zoom)

    def zoom_showing_all(self) -> bool:
        """Whether zoom controller is currently showing full X-axis range."""
        return bool(self.plot_area.xaxis_zoom.showing_all)

    def set_plot_cursor(self, cursor: str) -> None:
        """Set the Tk cursor on the plot canvas widget when available."""
        canvas = self.plot_area.plot_canvas
        if canvas is None or not hasattr(canvas, 'get_tk_widget'):
            return
        try:
            canvas.get_tk_widget().configure(cursor=cursor)
        except (AttributeError, tk.TclError):
            pass

    def handle_plot_scroll(self, event) -> None:
        """Delegate Matplotlib canvas scroll event to X-axis zoom control."""
        self.plot_area.xaxis_zoom.scroll_handler(event)

    def handle_plot_button_press(self, event) -> bool:
        """Delegate Matplotlib button press to pan control; return True if pan started."""
        zoom = self.plot_area.xaxis_zoom
        if zoom is not None and zoom.button_press_handler(event):
            self.set_plot_cursor('sb_h_double_arrow')
            return True
        return False

    def handle_plot_pan_motion(self, event) -> bool:
        """Delegate Matplotlib motion to active pan drag; return True if consumed."""
        zoom = self.plot_area.xaxis_zoom
        if zoom is None:
            return False
        was_panning = bool(zoom.is_panning)
        consumed = bool(zoom.motion_handler(event))
        if was_panning and not zoom.is_panning:
            self.set_plot_cursor('')
        return consumed

    def handle_plot_button_release(self, event) -> bool:
        """Delegate Matplotlib button release to pan control; return True if pan ended."""
        zoom = self.plot_area.xaxis_zoom
        if zoom is not None and zoom.button_release_handler(event):
            self.set_plot_cursor('')
            return True
        return False
