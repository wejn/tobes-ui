"""Modal Tkinter dialog for editing persisted Application Options."""

from dataclasses import dataclass
from pathlib import Path
import tkinter as tk
from tkinter import colorchooser, filedialog, ttk

from tobes_ui.app_settings import (
    AppSettings,
    DEFAULT_BLACKBODY_STYLE,
    DEFAULT_GUIDE_STYLE,
    DEFAULT_INITIAL_GRAPH_TYPE,
    DEFAULT_LINE_SHADOW_STYLE,
    DEFAULT_LINE_STYLE,
    DEFAULT_OPEN_FILE_TYPE,
    DEFAULT_OVERLAY_INACTIVE_STYLE,
    DEFAULT_REF_LINE_STYLE,
    ICON_SIZES,
    INITIAL_GRAPH_TYPES,
    LINE_STYLES,
    LOG_LEVELS,
    MAX_EXPORT_DIM,
    MAX_EXPORT_DPI,
    MAX_GRID_ALPHA,
    MAX_HISTORY_SIZE,
    MAX_LINE_ALPHA,
    MAX_LINE_WIDTH,
    MIN_EXPORT_DIM,
    MIN_EXPORT_DPI,
    MIN_GRID_ALPHA,
    MIN_HISTORY_SIZE,
    MIN_LINE_ALPHA,
    MIN_LINE_WIDTH,
    OPEN_FILE_TYPE_MODES,
    TEMPLATE_PLACEHOLDERS,
    WINDOW_GEOMETRY_MODES,
    normalize_color,
)
from tobes_ui.artist_pool import (
    DEFAULT_OVERLAY_PALETTE,
    OVERLAY_PALETTE_CHOICES,
    overlay_palette_colors,
)
from tobes_ui.rainbow_source import (
    DEFAULT_RAINBOW_MODE,
    RAINBOW_MODES,
    validate_custom_rainbow_image,
)
from tobes_ui.tooltip import ToolTip

_MODE_TO_LABEL = dict(RAINBOW_MODES)
_LABEL_TO_MODE = {label: mode for mode, label in RAINBOW_MODES}
_OPEN_TYPE_TO_LABEL = dict(OPEN_FILE_TYPE_MODES)
_LABEL_TO_OPEN_TYPE = {label: mode for mode, label in OPEN_FILE_TYPE_MODES}
_GRAPH_TYPE_TO_LABEL = dict(INITIAL_GRAPH_TYPES)
_LABEL_TO_GRAPH_TYPE = {label: mode for mode, label in INITIAL_GRAPH_TYPES}
_LINE_STYLE_TO_LABEL = dict(LINE_STYLES)
_LABEL_TO_LINE_STYLE = {label: style for style, label in LINE_STYLES}
_PALETTE_TO_LABEL = dict(OVERLAY_PALETTE_CHOICES)
_LABEL_TO_PALETTE = {label: key for key, label in OVERLAY_PALETTE_CHOICES}
_PALETTE_SWATCH_COUNT = 8


class _TabValidationError(ValueError):
    """Validation error tied to a specific notebook tab widget."""

    def __init__(self, message: str, tab: ttk.Frame) -> None:
        super().__init__(message)
        self.tab = tab


@dataclass(frozen=True)
class _StyleGroupSpec:
    """Metadata describing a configurable line-style row in AppOptionsDialog."""

    prefix: str
    label: str
    default_style: str
    has_color: bool = True
    has_width: bool = True
    picker_title: str = ''


_STYLE_GROUPS: tuple[_StyleGroupSpec, ...] = (
    _StyleGroupSpec('line', 'Line', DEFAULT_LINE_STYLE, True, True, 'Select line color'),
    _StyleGroupSpec(
        'ref_line', 'Reference', DEFAULT_REF_LINE_STYLE, True, True, 'Select reference color'
    ),
    _StyleGroupSpec(
        'line_shadow', 'Shadow', DEFAULT_LINE_SHADOW_STYLE, True, True, 'Select shadow color'
    ),
    _StyleGroupSpec(
        'blackbody',
        'Blackbody',
        DEFAULT_BLACKBODY_STYLE,
        True,
        True,
        'Select blackbody curve color',
    ),
    _StyleGroupSpec(
        'overlay_inactive', 'Inactive overlay', DEFAULT_OVERLAY_INACTIVE_STYLE, False, True
    ),
    _StyleGroupSpec(
        'guide', 'Guide', DEFAULT_GUIDE_STYLE, True, False, 'Select overlay guide color'
    ),
)


@dataclass(frozen=True)
class AppOptionsResult:
    """Outcome of confirming :class:`AppOptionsDialog`."""

    settings: AppSettings
    persist: bool


class AppOptionsDialog(tk.Toplevel):  # pylint: disable=too-many-ancestors,too-many-instance-attributes
    """Popup form for viewing and editing :class:`AppSettings`."""

    def __init__(
        self,
        parent,
        settings: AppSettings,
        *,
        settings_path: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self.title("Application Options")
        self.resizable(False, False)

        self._parent = parent
        self.result: AppOptionsResult | None = None
        self._validated: AppSettings | None = None

        self._history_size_var = tk.StringVar(value=str(settings.history_size))
        self._auto_capture_var = tk.BooleanVar(value=settings.auto_capture)
        self._confirm_unsaved_var = tk.BooleanVar(value=settings.confirm_unsaved)
        self._log_level_var = tk.StringVar(value=settings.log_level.upper())
        self._initial_graph_type_label_var = tk.StringVar(
            value=_GRAPH_TYPE_TO_LABEL.get(
                settings.initial_graph_type,
                _GRAPH_TYPE_TO_LABEL[DEFAULT_INITIAL_GRAPH_TYPE],
            )
        )
        self._save_graph_options_var = tk.BooleanVar(value=settings.save_graph_options)
        self._icon_size_var = tk.StringVar(value=settings.icon_size)
        self._window_geometry_mode_var = tk.StringVar(value=settings.window_geometry_mode)
        self._remember_ui_state_var = tk.BooleanVar(value=settings.remember_ui_state)
        self._open_file_type_label_var = tk.StringVar(
            value=_OPEN_TYPE_TO_LABEL.get(
                settings.open_file_type, _OPEN_TYPE_TO_LABEL[DEFAULT_OPEN_FILE_TYPE]
            )
        )
        self._file_template_var = tk.StringVar(value=settings.file_template)
        self._skip_save_dialog_var = tk.BooleanVar(value=settings.skip_save_dialog)
        self._export_dpi_var = tk.StringVar(value=str(settings.export_dpi))
        self._export_size_mode_var = tk.StringVar(value=settings.export_size_mode)
        self._export_width_var = tk.StringVar(value=str(settings.export_width))
        self._export_height_var = tk.StringVar(value=str(settings.export_height))
        self._rainbow_label_var = tk.StringVar(
            value=_MODE_TO_LABEL.get(settings.rainbow_mode, _MODE_TO_LABEL[DEFAULT_RAINBOW_MODE])
        )
        self._rainbow_image_var = tk.StringVar(value=settings.rainbow_image_path)
        self._init_appearance_vars(settings)
        self._error_var = tk.StringVar(value='')

        self._notebook: ttk.Notebook | None = None
        self._general_tab: ttk.Frame | None = None
        self._files_tab: ttk.Frame | None = None
        self._appearance_tab: ttk.Frame | None = None
        self._palette_swatches: list[tk.Label] = []
        self._export_dim_widgets: list[ttk.Widget] = []
        self._rainbow_custom_widgets: list[ttk.Widget] = []
        self._first_focus: tk.Widget | None = None
        self._build_ui(settings_path)
        self._sync_export_dim_state()
        self._sync_rainbow_state()
        self._sync_palette_swatches()

        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.bind('<Escape>', self._on_cancel)
        self.bind('<Return>', self._on_apply_save)

    def _init_appearance_vars(self, settings: AppSettings) -> None:
        for spec in _STYLE_GROUPS:
            if spec.has_color:
                setattr(
                    self,
                    f'_{spec.prefix}_color_var',
                    tk.StringVar(value=getattr(settings, f'{spec.prefix}_color')),
                )
            style = getattr(settings, f'{spec.prefix}_style')
            setattr(
                self,
                f'_{spec.prefix}_style_label_var',
                tk.StringVar(
                    value=_LINE_STYLE_TO_LABEL.get(
                        style, _LINE_STYLE_TO_LABEL[spec.default_style]
                    )
                ),
            )
            alpha = getattr(settings, f'{spec.prefix}_alpha')
            setattr(self, f'_{spec.prefix}_alpha_var', tk.StringVar(value=f'{alpha:.2f}'))
            if spec.has_width:
                width = getattr(settings, f'{spec.prefix}_width')
                setattr(self, f'_{spec.prefix}_width_var', tk.StringVar(value=f'{width:.2f}'))
        self._overlay_palette_label_var = tk.StringVar(
            value=_PALETTE_TO_LABEL.get(
                settings.overlay_palette, _PALETTE_TO_LABEL[DEFAULT_OVERLAY_PALETTE]
            )
        )
        self._grid_alpha_var = tk.StringVar(value=f'{settings.grid_alpha:.2f}')

    @staticmethod
    def _row_label(
        section: ttk.LabelFrame, row: int, text: str, sticky: str = 'w'
    ) -> None:
        ttk.Label(section, text=text).grid(
            row=row, column=0, sticky=sticky, padx=(0, 8), pady=3
        )

    @staticmethod
    def _add_radio_row(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        section: ttk.LabelFrame,
        row: int,
        label: str,
        options: tuple[tuple[str, str], ...],
        variable: tk.StringVar,
        tooltip: str,
    ) -> None:
        AppOptionsDialog._row_label(section, row, label)
        box = ttk.Frame(section)
        box.grid(row=row, column=1, sticky='w', pady=3)
        for col, (value, opt_label) in enumerate(options):
            radio = ttk.Radiobutton(
                box,
                text=opt_label,
                variable=variable,
                value=value,
            )
            ToolTip(radio, tooltip)
            radio.grid(
                row=0,
                column=col,
                sticky='w',
                padx=(0, 10) if col < len(options) - 1 else 0,
            )

    def _build_general_section(self, parent: ttk.Frame) -> ttk.LabelFrame:
        section = ttk.LabelFrame(parent, text="General & History", padding=8)
        section.grid_columnconfigure(1, weight=1)

        self._row_label(section, 0, "History size:")
        hist_spin = ttk.Spinbox(
            section,
            from_=MIN_HISTORY_SIZE,
            to=MAX_HISTORY_SIZE,
            textvariable=self._history_size_var,
            width=10,
        )
        ToolTip(
            hist_spin,
            f"Max unlocked entries retained in history ({MIN_HISTORY_SIZE}..{MAX_HISTORY_SIZE})",
        )
        hist_spin.grid(row=0, column=1, sticky='w', pady=3)
        self._first_focus = hist_spin

        self._row_label(section, 1, "Auto-capture:")
        auto_cbox = ttk.Checkbutton(
            section,
            text="Capture newly acquired spectra automatically",
            variable=self._auto_capture_var,
        )
        ToolTip(auto_cbox, "Automatically append incoming live captures into history on startup")
        auto_cbox.grid(row=1, column=1, sticky='w', pady=3)

        self._row_label(section, 2, "Unsaved changes:")
        confirm_cbox = ttk.Checkbutton(
            section,
            text="Confirm before clearing all or quitting with unsaved spectra",
            variable=self._confirm_unsaved_var,
        )
        ToolTip(
            confirm_cbox,
            "Prompt when clearing all spectra or closing the app if history has unsaved changes",
        )
        confirm_cbox.grid(row=2, column=1, sticky='w', pady=3)

        self._row_label(section, 3, "Log level:")
        log_combo = ttk.Combobox(
            section,
            textvariable=self._log_level_var,
            values=[lvl.upper() for lvl in LOG_LEVELS],
            state='readonly',
            width=12,
        )
        ToolTip(log_combo, "Logging verbosity for tobes-ui (takes effect immediately)")
        log_combo.grid(row=3, column=1, sticky='w', pady=3)

        self._row_label(section, 4, "Initial graph type:")
        graph_type_combo = ttk.Combobox(
            section,
            textvariable=self._initial_graph_type_label_var,
            values=[label for _mode, label in INITIAL_GRAPH_TYPES],
            state='readonly',
            width=16,
        )
        ToolTip(
            graph_type_combo,
            "Default graph type opened at startup.\n"
            "Can be overridden via -t/--graph_type or -q/--quick-graph.",
        )
        graph_type_combo.grid(row=4, column=1, sticky='w', pady=3)

        self._row_label(section, 5, "Graph options:")
        save_graph_cbox = ttk.Checkbutton(
            section,
            text="Save graph options across sessions",
            variable=self._save_graph_options_var,
        )
        ToolTip(
            save_graph_cbox,
            "Persist per-graph axis, display, and overlay options to graph_options.json.\n"
            "When disabled, any existing graph_options.json file is removed.",
        )
        save_graph_cbox.grid(row=5, column=1, sticky='w', pady=3)

        self._add_radio_row(
            section,
            6,
            "Icon size:",
            ICON_SIZES,
            self._icon_size_var,
            "Toolbar and history icon size (takes effect immediately)",
        )
        self._add_radio_row(
            section,
            7,
            "Window geometry:",
            WINDOW_GEOMETRY_MODES,
            self._window_geometry_mode_var,
            "Restore window size or size & position across sessions "
            "(saved to window_state.json).\n"
            "Default leaves placement to the window manager and removes window_state.json.",
        )

        self._row_label(section, 8, "UI state:")
        ui_state_cbox = ttk.Checkbutton(
            section,
            text="Remember UI state (open panels and history width)",
            variable=self._remember_ui_state_var,
        )
        ToolTip(
            ui_state_cbox,
            "Remember which panels (history, capture options, graph options) are open\n"
            "and the history panel sash position across sessions (saved to ui_state.json).\n"
            "When disabled, any existing ui_state.json file is removed.",
        )
        ui_state_cbox.grid(row=8, column=1, sticky='w', pady=3)
        return section

    def _build_saving_section(self, parent: ttk.Frame) -> ttk.LabelFrame:
        section = ttk.LabelFrame(parent, text="Files & Export", padding=8)
        section.grid_columnconfigure(1, weight=1)

        self._row_label(section, 0, "Load file type:")
        open_type_combo = ttk.Combobox(
            section,
            textvariable=self._open_file_type_label_var,
            values=[label for _mode, label in OPEN_FILE_TYPE_MODES],
            state='readonly',
            width=32,
        )
        ToolTip(
            open_type_combo,
            "Default file filter in the 'Load spectrum files' dialog",
        )
        open_type_combo.grid(row=0, column=1, sticky='w', pady=3)

        self._row_label(section, 1, "File template:")
        tpl_entry = ttk.Entry(section, textvariable=self._file_template_var, width=42)
        ToolTip(tpl_entry, "Filename template (without extension) for saved JSON and PNG exports")
        tpl_entry.grid(row=1, column=1, sticky='ew', pady=3)

        placeholders = ', '.join(f'{{{key}}}' for key in TEMPLATE_PLACEHOLDERS)
        ttk.Label(
            section,
            text=f"Placeholders: {placeholders}",
            foreground='#555555',
        ).grid(row=2, column=1, sticky='w', pady=(0, 3))

        self._row_label(section, 3, "Quick save:")
        skip_cbox = ttk.Checkbutton(
            section,
            text="Skip file save dialog (use file template automatically)",
            variable=self._skip_save_dialog_var,
        )
        ToolTip(
            skip_cbox,
            "Save JSON/PNG directly from file template without opening a Save As dialog",
        )
        skip_cbox.grid(row=3, column=1, sticky='w', pady=3)

        self._row_label(section, 4, "PNG export DPI:")
        dpi_spin = ttk.Spinbox(
            section,
            from_=MIN_EXPORT_DPI,
            to=MAX_EXPORT_DPI,
            increment=25,
            textvariable=self._export_dpi_var,
            width=10,
        )
        ToolTip(
            dpi_spin,
            f"Resolution in DPI for saved PNG plots ({MIN_EXPORT_DPI}..{MAX_EXPORT_DPI})",
        )
        dpi_spin.grid(row=4, column=1, sticky='w', pady=3)

        self._row_label(section, 5, "PNG dimensions:", sticky='nw')
        dim_box = ttk.Frame(section)
        dim_box.grid(row=5, column=1, sticky='w', pady=3)

        ttk.Radiobutton(
            dim_box,
            text="Current window size (at DPI)",
            variable=self._export_size_mode_var,
            value='current',
            command=self._sync_export_dim_state,
        ).grid(row=0, column=0, columnspan=4, sticky='w')

        ttk.Radiobutton(
            dim_box,
            text="Fixed dimensions (px):",
            variable=self._export_size_mode_var,
            value='fixed',
            command=self._sync_export_dim_state,
        ).grid(row=1, column=0, sticky='w', pady=(2, 0))

        width_spin = ttk.Spinbox(
            dim_box,
            from_=MIN_EXPORT_DIM,
            to=MAX_EXPORT_DIM,
            increment=10,
            textvariable=self._export_width_var,
            width=6,
        )
        width_spin.grid(row=1, column=1, sticky='w', padx=(6, 4), pady=(2, 0))
        x_label = ttk.Label(dim_box, text="×")
        x_label.grid(row=1, column=2, sticky='w', pady=(2, 0))
        height_spin = ttk.Spinbox(
            dim_box,
            from_=MIN_EXPORT_DIM,
            to=MAX_EXPORT_DIM,
            increment=10,
            textvariable=self._export_height_var,
            width=6,
        )
        height_spin.grid(row=1, column=3, sticky='w', padx=(4, 0), pady=(2, 0))
        ToolTip(width_spin, f"Target PNG width in pixels ({MIN_EXPORT_DIM}..{MAX_EXPORT_DIM})")
        ToolTip(height_spin, f"Target PNG height in pixels ({MIN_EXPORT_DIM}..{MAX_EXPORT_DIM})")
        self._export_dim_widgets = [width_spin, height_spin]
        return section

    def _build_rainbow_section(self, parent: ttk.Frame) -> ttk.LabelFrame:
        section = ttk.LabelFrame(parent, text="Spectrum Rainbow", padding=8)
        section.grid_columnconfigure(1, weight=1)

        self._row_label(section, 0, "Color strip:")
        combo = ttk.Combobox(
            section,
            textvariable=self._rainbow_label_var,
            values=[label for _mode, label in RAINBOW_MODES],
            state='readonly',
            width=36,
        )
        combo.grid(row=0, column=1, columnspan=2, sticky='ew', pady=3)
        combo.bind('<<ComboboxSelected>>', self._sync_rainbow_state)
        ToolTip(combo, "Spectral color source for the Spectrum graph fill")

        self._row_label(section, 1, "Custom Nx1 image:")
        img_entry = ttk.Entry(section, textvariable=self._rainbow_image_var, width=32)
        img_entry.grid(row=1, column=1, sticky='ew', pady=3)
        browse_btn = ttk.Button(
            section, text="Browse...", command=self._on_browse_rainbow_image
        )
        browse_btn.grid(row=1, column=2, sticky='e', padx=(6, 0), pady=3)
        ToolTip(img_entry, "Path to an N×1 pixel image mapped across 380–780 nm")
        ToolTip(browse_btn, "Choose an N×1 PNG/image file")
        self._rainbow_custom_widgets = [img_entry, browse_btn]
        return section

    @staticmethod
    def _sync_color_swatch(swatch: tk.Label, var: tk.StringVar) -> None:
        try:
            color = normalize_color(var.get())
        except ValueError:
            return
        swatch.configure(background=color)

    def _pick_color(self, var: tk.StringVar, title: str) -> None:
        try:
            initial = normalize_color(var.get())
        except ValueError:
            initial = '#000000'
        chosen = colorchooser.askcolor(color=initial, parent=self, title=title)
        if chosen and chosen[1]:
            var.set(chosen[1].lower())

    def _add_color_controls(
        self,
        controls: ttk.Frame,
        col: int,
        color_var: tk.StringVar,
        picker_title: str,
        target: str,
    ) -> int:
        swatch = tk.Label(controls, width=2, relief='solid', borderwidth=1)
        swatch.grid(row=0, column=col, sticky='w', padx=(0, 4))
        self._sync_color_swatch(swatch, color_var)
        color_var.trace_add(
            'write', lambda *_args, s=swatch, v=color_var: self._sync_color_swatch(s, v)
        )
        color_entry = ttk.Entry(controls, textvariable=color_var, width=9)
        color_entry.grid(row=0, column=col + 1, sticky='w', padx=(0, 4))
        ToolTip(color_entry, f"{picker_title} (hex #rrggbb or Matplotlib color name)")

        pick_btn = ttk.Button(
            controls,
            text="Pick...",
            command=lambda v=color_var, t=picker_title: self._pick_color(v, t),
        )
        pick_btn.grid(row=0, column=col + 2, sticky='w', padx=(0, 10))
        ToolTip(pick_btn, f"Open color picker for {target}")
        return col + 3

    def _add_line_style_row(
        self,
        section: ttk.LabelFrame,
        row: int,
        spec: _StyleGroupSpec,
        *,
        row_label: str | None = None,
    ) -> None:
        label = row_label or f"{spec.label}:"
        self._row_label(section, row, label)
        controls = ttk.Frame(section)
        controls.grid(row=row, column=1, sticky='w', pady=3)
        target = label.rstrip(':').lower()
        col = 0
        if spec.has_color:
            color_var = getattr(self, f'_{spec.prefix}_color_var')
            col = self._add_color_controls(
                controls, col, color_var, spec.picker_title, target
            )

        ttk.Label(controls, text="Style:").grid(row=0, column=col, sticky='w', padx=(0, 4))
        style_combo = ttk.Combobox(
            controls,
            textvariable=getattr(self, f'_{spec.prefix}_style_label_var'),
            values=[opt_label for _style, opt_label in LINE_STYLES],
            state='readonly',
            width=10,
        )
        style_combo.grid(row=0, column=col + 1, sticky='w', padx=(0, 10))
        ToolTip(style_combo, f"Line style for {target}")

        ttk.Label(controls, text="Alpha:").grid(row=0, column=col + 2, sticky='w', padx=(0, 4))
        alpha_spin = ttk.Spinbox(
            controls,
            from_=MIN_LINE_ALPHA,
            to=MAX_LINE_ALPHA,
            increment=0.05,
            textvariable=getattr(self, f'_{spec.prefix}_alpha_var'),
            width=5,
        )
        alpha_spin.grid(row=0, column=col + 3, sticky='w', padx=(0, 10) if spec.has_width else 0)
        ToolTip(alpha_spin, f"Opacity ({MIN_LINE_ALPHA}..{MAX_LINE_ALPHA})")

        if spec.has_width:
            ttk.Label(controls, text="Width:").grid(
                row=0, column=col + 4, sticky='w', padx=(0, 4)
            )
            width_spin = ttk.Spinbox(
                controls,
                from_=MIN_LINE_WIDTH,
                to=MAX_LINE_WIDTH,
                increment=0.25,
                textvariable=getattr(self, f'_{spec.prefix}_width_var'),
                width=5,
            )
            width_spin.grid(row=0, column=col + 5, sticky='w')
            ToolTip(width_spin, f"Line width ({MIN_LINE_WIDTH}..{MAX_LINE_WIDTH})")

    def _build_graph_lines_section(self, parent: ttk.Frame) -> ttk.LabelFrame:
        section = ttk.LabelFrame(parent, text="Graph Lines", padding=8)
        section.grid_columnconfigure(1, weight=1)
        for row_idx, spec in enumerate(_STYLE_GROUPS[:4]):
            self._add_line_style_row(section, row_idx, spec)
        return section

    def _build_overlay_guides_section(self, parent: ttk.Frame) -> ttk.LabelFrame:
        section = ttk.LabelFrame(parent, text="Overlay & Guides", padding=8)
        section.grid_columnconfigure(1, weight=1)

        self._row_label(section, 0, "Palette:")
        pal_frame = ttk.Frame(section)
        pal_frame.grid(row=0, column=1, sticky='w', pady=3)
        pal_combo = ttk.Combobox(
            pal_frame,
            textvariable=self._overlay_palette_label_var,
            values=[label for _key, label in OVERLAY_PALETTE_CHOICES],
            state='readonly',
            width=26,
        )
        pal_combo.grid(row=0, column=0, sticky='w', padx=(0, 8))
        pal_combo.bind('<<ComboboxSelected>>', self._sync_palette_swatches)
        self._overlay_palette_label_var.trace_add(
            'write', lambda *_args: self._sync_palette_swatches()
        )
        ToolTip(pal_combo, "Color palette used for Overlay curves")

        self._palette_swatches = []
        swatch_strip = ttk.Frame(pal_frame)
        swatch_strip.grid(row=0, column=1, sticky='w')
        for idx in range(_PALETTE_SWATCH_COUNT):
            cell = tk.Label(swatch_strip, width=2, relief='solid', borderwidth=1)
            cell.grid(row=0, column=idx, padx=(0, 1))
            self._palette_swatches.append(cell)

        self._add_line_style_row(section, 1, _STYLE_GROUPS[4], row_label="Inactive:")
        self._add_line_style_row(section, 2, _STYLE_GROUPS[5], row_label="Guides:")

        self._row_label(section, 3, "Grid alpha:")
        grid_spin = ttk.Spinbox(
            section,
            from_=MIN_GRID_ALPHA,
            to=MAX_GRID_ALPHA,
            increment=0.05,
            textvariable=self._grid_alpha_var,
            width=6,
        )
        grid_spin.grid(row=3, column=1, sticky='w', pady=3)
        ToolTip(
            grid_spin,
            f"XY chart grid opacity ({MIN_GRID_ALPHA}..{MAX_GRID_ALPHA}; 0 hides gridlines)",
        )
        return section

    def _selected_initial_graph_type(self) -> str:
        return _LABEL_TO_GRAPH_TYPE.get(
            self._initial_graph_type_label_var.get(), DEFAULT_INITIAL_GRAPH_TYPE
        )

    def _selected_open_file_type(self) -> str:
        return _LABEL_TO_OPEN_TYPE.get(
            self._open_file_type_label_var.get(), DEFAULT_OPEN_FILE_TYPE
        )

    def _selected_rainbow_mode(self) -> str:
        return _LABEL_TO_MODE.get(self._rainbow_label_var.get(), DEFAULT_RAINBOW_MODE)

    def _selected_overlay_palette(self) -> str:
        return _LABEL_TO_PALETTE.get(
            self._overlay_palette_label_var.get(), DEFAULT_OVERLAY_PALETTE
        )

    def _sync_palette_swatches(self, _event=None) -> None:
        if not self._palette_swatches:
            return
        colors = overlay_palette_colors(self._selected_overlay_palette())
        for idx, swatch in enumerate(self._palette_swatches):
            swatch.configure(background=colors[idx % len(colors)])

    def _sync_export_dim_state(self) -> None:
        state = 'normal' if self._export_size_mode_var.get() == 'fixed' else 'disabled'
        for widget in self._export_dim_widgets:
            widget.configure(state=state)

    def _sync_rainbow_state(self, _event=None) -> None:
        state = 'normal' if self._selected_rainbow_mode() == 'custom' else 'disabled'
        for widget in self._rainbow_custom_widgets:
            widget.configure(state=state)

    def _on_browse_rainbow_image(self) -> None:
        chosen = filedialog.askopenfilename(
            parent=self,
            title="Select N×1 rainbow image",
            filetypes=[
                ('PNG images', '*.png'),
                ('Image files', '*.png *.bmp *.gif *.tif *.tiff'),
                ('All files', '*.*'),
            ],
        )
        if chosen:
            self._rainbow_image_var.set(chosen)

    def _build_ui(self, settings_path: Path | None) -> None:
        frame = ttk.Frame(self, padding=12)
        frame.grid(row=0, column=0, sticky='nsew')
        frame.grid_columnconfigure(0, weight=1)

        notebook = ttk.Notebook(frame)
        notebook.grid(row=0, column=0, sticky='nsew')
        self._notebook = notebook

        self._general_tab = ttk.Frame(notebook, padding=8)
        self._general_tab.grid_columnconfigure(0, weight=1)
        self._build_general_section(self._general_tab).grid(row=0, column=0, sticky='ew')
        notebook.add(self._general_tab, text="General")

        self._files_tab = ttk.Frame(notebook, padding=8)
        self._files_tab.grid_columnconfigure(0, weight=1)
        self._build_saving_section(self._files_tab).grid(row=0, column=0, sticky='ew')
        notebook.add(self._files_tab, text="Files & Export")

        self._appearance_tab = ttk.Frame(notebook, padding=8)
        self._appearance_tab.grid_columnconfigure(0, weight=1)
        self._build_rainbow_section(self._appearance_tab).grid(
            row=0, column=0, sticky='ew', pady=(0, 8)
        )
        self._build_graph_lines_section(self._appearance_tab).grid(
            row=1, column=0, sticky='ew', pady=(0, 8)
        )
        self._build_overlay_guides_section(self._appearance_tab).grid(
            row=2, column=0, sticky='ew'
        )
        notebook.add(self._appearance_tab, text="Appearance")

        row = 1
        if settings_path is not None:
            ttk.Label(
                frame,
                text=f"Settings file: {settings_path}",
                foreground='#555555',
            ).grid(row=row, column=0, sticky='w', pady=(6, 0))
            row += 1

        ttk.Label(
            frame,
            textvariable=self._error_var,
            foreground='red',
        ).grid(row=row, column=0, sticky='w', pady=(6, 0))
        row += 1

        ttk.Separator(frame, orient='horizontal').grid(
            row=row, column=0, sticky='ew', pady=8
        )
        row += 1

        self._add_buttons(frame, row)

    def _add_buttons(self, frame: ttk.Frame, row: int) -> None:
        btn_frame = ttk.Frame(frame)
        btn_frame.grid(row=row, column=0, sticky='ew')
        ttk.Button(
            btn_frame, text="Reset defaults", command=self._on_reset_defaults
        ).pack(side='left')
        apply_save_btn = ttk.Button(
            btn_frame, text="Apply & Save", command=self._on_apply_save
        )
        ToolTip(apply_save_btn, "Apply options and save them to disk")
        apply_save_btn.pack(side='right', padx=(6, 0))
        apply_btn = ttk.Button(btn_frame, text="Apply", command=self._on_apply)
        ToolTip(
            apply_btn,
            "Apply options for the current session only (do not write to disk)",
        )
        apply_btn.pack(side='right', padx=(6, 0))
        cancel_btn = ttk.Button(btn_frame, text="Cancel", command=self._on_cancel)
        ToolTip(cancel_btn, "Discard changes and close")
        cancel_btn.pack(side='right')

    @staticmethod
    def _parse_int(raw: str, label: str) -> int:
        try:
            return int(raw.strip())
        except ValueError as exc:
            raise ValueError(f'{label} must be an integer') from exc

    @staticmethod
    def _parse_float(raw: str, label: str) -> float:
        try:
            return float(raw.strip())
        except ValueError as exc:
            raise ValueError(f'{label} must be a number') from exc

    def _validate_tab_fields(self, tab: ttk.Frame | None, fields: dict) -> dict:
        try:
            AppSettings(**fields)
        except ValueError as exc:
            if tab is not None:
                raise _TabValidationError(str(exc), tab) from exc
            raise
        return fields

    def _parse_general_fields(self) -> dict:
        try:
            history_size = self._parse_int(self._history_size_var.get(), 'History size')
        except ValueError as exc:
            raise _TabValidationError(str(exc), self._general_tab) from exc
        return self._validate_tab_fields(
            self._general_tab,
            {
                'history_size': history_size,
                'auto_capture': bool(self._auto_capture_var.get()),
                'confirm_unsaved': bool(self._confirm_unsaved_var.get()),
                'log_level': self._log_level_var.get().strip().lower(),
                'initial_graph_type': self._selected_initial_graph_type(),
                'save_graph_options': bool(self._save_graph_options_var.get()),
                'icon_size': self._icon_size_var.get(),
                'window_geometry_mode': self._window_geometry_mode_var.get(),
                'remember_ui_state': bool(self._remember_ui_state_var.get()),
            },
        )

    def _parse_files_fields(self) -> dict:
        try:
            export_dpi = self._parse_int(self._export_dpi_var.get(), 'Export DPI')
            export_width = self._parse_int(self._export_width_var.get(), 'Export width')
            export_height = self._parse_int(self._export_height_var.get(), 'Export height')
        except ValueError as exc:
            raise _TabValidationError(str(exc), self._files_tab) from exc
        return self._validate_tab_fields(
            self._files_tab,
            {
                'open_file_type': self._selected_open_file_type(),
                'file_template': self._file_template_var.get().strip(),
                'skip_save_dialog': bool(self._skip_save_dialog_var.get()),
                'export_dpi': export_dpi,
                'export_size_mode': self._export_size_mode_var.get(),
                'export_width': export_width,
                'export_height': export_height,
            },
        )

    def _parse_style_group(self, spec: _StyleGroupSpec) -> dict:
        style_var = getattr(self, f'_{spec.prefix}_style_label_var')
        alpha_var = getattr(self, f'_{spec.prefix}_alpha_var')
        result: dict = {
            f'{spec.prefix}_style': _LABEL_TO_LINE_STYLE.get(
                style_var.get(), spec.default_style
            ),
            f'{spec.prefix}_alpha': self._parse_float(
                alpha_var.get(), f'{spec.label} alpha'
            ),
        }
        if spec.has_color:
            color_var = getattr(self, f'_{spec.prefix}_color_var')
            result[f'{spec.prefix}_color'] = normalize_color(
                color_var.get(), f'{spec.label} color'
            )
        if spec.has_width:
            width_var = getattr(self, f'_{spec.prefix}_width_var')
            result[f'{spec.prefix}_width'] = self._parse_float(
                width_var.get(), f'{spec.label} width'
            )
        return result

    def _parse_appearance_fields(self) -> dict:
        try:
            rainbow_mode = self._selected_rainbow_mode()
            rainbow_path = self._rainbow_image_var.get().strip()
            if rainbow_mode == 'custom':
                rainbow_path = validate_custom_rainbow_image(rainbow_path)
            fields: dict = {
                'rainbow_mode': rainbow_mode,
                'rainbow_image_path': rainbow_path,
                'overlay_palette': self._selected_overlay_palette(),
            }
            for spec in _STYLE_GROUPS:
                fields.update(self._parse_style_group(spec))
            fields['grid_alpha'] = self._parse_float(
                self._grid_alpha_var.get(), 'Grid alpha'
            )
        except ValueError as exc:
            raise _TabValidationError(str(exc), self._appearance_tab) from exc
        return self._validate_tab_fields(self._appearance_tab, fields)

    def build_settings(self) -> AppSettings:
        """Parse widget values into a validated :class:`AppSettings` instance."""
        general = self._parse_general_fields()
        files = self._parse_files_fields()
        appearance = self._parse_appearance_fields()
        return AppSettings(**general, **files, **appearance)

    def validate(self) -> bool:
        """Validate form fields, switch to any offending tab, and update error label."""
        try:
            self._validated = self.build_settings()
        except _TabValidationError as exc:
            self._validated = None
            if self._notebook is not None and exc.tab is not None:
                self._notebook.select(exc.tab)
            self._error_var.set(str(exc))
            return False
        except ValueError as exc:
            self._validated = None
            self._error_var.set(str(exc))
            return False
        self._error_var.set('')
        return True

    def _confirm(self, *, persist: bool) -> None:
        if not self.validate():
            return
        self.result = AppOptionsResult(settings=self._validated, persist=persist)
        self.destroy()

    def _on_apply(self, _event=None) -> None:
        self._confirm(persist=False)

    def _on_apply_save(self, _event=None) -> None:
        self._confirm(persist=True)

    def _on_cancel(self, _event=None) -> None:
        self.result = None
        self.destroy()

    def _reset_appearance_vars(self, defaults: AppSettings) -> None:
        self._rainbow_label_var.set(_MODE_TO_LABEL[defaults.rainbow_mode])
        self._rainbow_image_var.set(defaults.rainbow_image_path)
        for spec in _STYLE_GROUPS:
            if spec.has_color:
                getattr(self, f'_{spec.prefix}_color_var').set(
                    getattr(defaults, f'{spec.prefix}_color')
                )
            getattr(self, f'_{spec.prefix}_style_label_var').set(
                _LINE_STYLE_TO_LABEL[getattr(defaults, f'{spec.prefix}_style')]
            )
            getattr(self, f'_{spec.prefix}_alpha_var').set(
                f'{getattr(defaults, f"{spec.prefix}_alpha"):.2f}'
            )
            if spec.has_width:
                getattr(self, f'_{spec.prefix}_width_var').set(
                    f'{getattr(defaults, f"{spec.prefix}_width"):.2f}'
                )
        self._overlay_palette_label_var.set(_PALETTE_TO_LABEL[defaults.overlay_palette])
        self._grid_alpha_var.set(f'{defaults.grid_alpha:.2f}')

    def _on_reset_defaults(self) -> None:
        defaults = AppSettings()
        self._history_size_var.set(str(defaults.history_size))
        self._auto_capture_var.set(defaults.auto_capture)
        self._confirm_unsaved_var.set(defaults.confirm_unsaved)
        self._log_level_var.set(defaults.log_level.upper())
        self._initial_graph_type_label_var.set(
            _GRAPH_TYPE_TO_LABEL[defaults.initial_graph_type]
        )
        self._save_graph_options_var.set(defaults.save_graph_options)
        self._icon_size_var.set(defaults.icon_size)
        self._window_geometry_mode_var.set(defaults.window_geometry_mode)
        self._remember_ui_state_var.set(defaults.remember_ui_state)
        self._open_file_type_label_var.set(_OPEN_TYPE_TO_LABEL[defaults.open_file_type])
        self._file_template_var.set(defaults.file_template)
        self._skip_save_dialog_var.set(defaults.skip_save_dialog)
        self._export_dpi_var.set(str(defaults.export_dpi))
        self._export_size_mode_var.set(defaults.export_size_mode)
        self._export_width_var.set(str(defaults.export_width))
        self._export_height_var.set(str(defaults.export_height))
        self._reset_appearance_vars(defaults)
        self._sync_export_dim_state()
        self._sync_rainbow_state()
        self._sync_palette_swatches()
        self._error_var.set('')

    def show_modal(self) -> AppOptionsResult | None:
        """Display the dialog modally, block until closed, and return result."""
        if self._parent is not None and self._parent.winfo_viewable():
            self.transient(self._parent)
        self.wait_visibility()
        self.grab_set()
        self._first_focus.focus_set()
        self.wait_window(self)
        return self.result


def show_app_options_dialog(
    parent,
    settings: AppSettings,
    *,
    settings_path: Path | None = None,
) -> AppOptionsResult | None:
    """Open :class:`AppOptionsDialog` modally and return confirmed result or ``None``."""
    dialog = AppOptionsDialog(parent, settings, settings_path=settings_path)
    return dialog.show_modal()
