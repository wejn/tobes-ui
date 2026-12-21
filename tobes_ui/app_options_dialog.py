"""Modal Tkinter dialog for editing persisted Application Options."""

from dataclasses import dataclass
from pathlib import Path
import tkinter as tk
from tkinter import colorchooser, filedialog, ttk

from tobes_ui.app_settings import (
    AppSettings,
    DEFAULT_INITIAL_GRAPH_TYPE,
    DEFAULT_LINE_SHADOW_STYLE,
    DEFAULT_LINE_STYLE,
    DEFAULT_OPEN_FILE_TYPE,
    ICON_SIZES,
    INITIAL_GRAPH_TYPES,
    LINE_STYLES,
    LOG_LEVELS,
    MAX_EXPORT_DIM,
    MAX_EXPORT_DPI,
    MAX_HISTORY_SIZE,
    MAX_LINE_ALPHA,
    MIN_EXPORT_DIM,
    MIN_EXPORT_DPI,
    MIN_HISTORY_SIZE,
    MIN_LINE_ALPHA,
    OPEN_FILE_TYPE_MODES,
    TEMPLATE_PLACEHOLDERS,
    WINDOW_GEOMETRY_MODES,
    normalize_color,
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
        self._line_color_var = tk.StringVar(value=settings.line_color)
        self._line_style_label_var = tk.StringVar(
            value=_LINE_STYLE_TO_LABEL.get(
                settings.line_style, _LINE_STYLE_TO_LABEL[DEFAULT_LINE_STYLE]
            )
        )
        self._line_alpha_var = tk.StringVar(value=f'{settings.line_alpha:.2f}')
        self._line_shadow_color_var = tk.StringVar(value=settings.line_shadow_color)
        self._line_shadow_style_label_var = tk.StringVar(
            value=_LINE_STYLE_TO_LABEL.get(
                settings.line_shadow_style,
                _LINE_STYLE_TO_LABEL[DEFAULT_LINE_SHADOW_STYLE],
            )
        )
        self._line_shadow_alpha_var = tk.StringVar(value=f'{settings.line_shadow_alpha:.2f}')
        self._error_var = tk.StringVar(value='')

        self._export_dim_widgets: list[ttk.Widget] = []
        self._rainbow_custom_widgets: list[ttk.Widget] = []
        self._first_focus: tk.Widget | None = None
        self._build_ui(settings_path)
        self._sync_export_dim_state()
        self._sync_rainbow_state()

        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.bind('<Escape>', self._on_cancel)
        self.bind('<Return>', self._on_apply_save)

    @staticmethod
    def _add_radio_row(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        section: ttk.LabelFrame,
        row: int,
        label: str,
        options: tuple[tuple[str, str], ...],
        variable: tk.StringVar,
        tooltip: str,
    ) -> None:
        ttk.Label(section, text=label).grid(
            row=row, column=0, sticky='w', padx=(0, 8), pady=3
        )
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

        ttk.Label(section, text="History size:").grid(
            row=0, column=0, sticky='w', padx=(0, 8), pady=3
        )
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

        ttk.Label(section, text="Auto-capture:").grid(
            row=1, column=0, sticky='w', padx=(0, 8), pady=3
        )
        auto_cbox = ttk.Checkbutton(
            section,
            text="Capture newly acquired spectra automatically",
            variable=self._auto_capture_var,
        )
        ToolTip(auto_cbox, "Automatically append incoming live captures into history on startup")
        auto_cbox.grid(row=1, column=1, sticky='w', pady=3)

        ttk.Label(section, text="Unsaved changes:").grid(
            row=2, column=0, sticky='w', padx=(0, 8), pady=3
        )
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

        ttk.Label(section, text="Log level:").grid(
            row=3, column=0, sticky='w', padx=(0, 8), pady=3
        )
        log_combo = ttk.Combobox(
            section,
            textvariable=self._log_level_var,
            values=[lvl.upper() for lvl in LOG_LEVELS],
            state='readonly',
            width=12,
        )
        ToolTip(log_combo, "Logging verbosity for tobes-ui (takes effect immediately)")
        log_combo.grid(row=3, column=1, sticky='w', pady=3)

        ttk.Label(section, text="Initial graph type:").grid(
            row=4, column=0, sticky='w', padx=(0, 8), pady=3
        )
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

        ttk.Label(section, text="Graph options:").grid(
            row=5, column=0, sticky='w', padx=(0, 8), pady=3
        )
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

        ttk.Label(section, text="UI state:").grid(
            row=8, column=0, sticky='w', padx=(0, 8), pady=3
        )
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

        ttk.Label(section, text="Load file type:").grid(
            row=0, column=0, sticky='w', padx=(0, 8), pady=3
        )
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

        ttk.Label(section, text="File template:").grid(
            row=1, column=0, sticky='w', padx=(0, 8), pady=3
        )
        tpl_entry = ttk.Entry(section, textvariable=self._file_template_var, width=42)
        ToolTip(tpl_entry, "Filename template (without extension) for saved JSON and PNG exports")
        tpl_entry.grid(row=1, column=1, sticky='ew', pady=3)

        placeholders = ', '.join(f'{{{key}}}' for key in TEMPLATE_PLACEHOLDERS)
        ttk.Label(
            section,
            text=f"Placeholders: {placeholders}",
            foreground='#555555',
        ).grid(row=2, column=1, sticky='w', pady=(0, 3))

        ttk.Label(section, text="Quick save:").grid(
            row=3, column=0, sticky='w', padx=(0, 8), pady=3
        )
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

        ttk.Label(section, text="PNG export DPI:").grid(
            row=4, column=0, sticky='w', padx=(0, 8), pady=3
        )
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

        ttk.Label(section, text="PNG dimensions:").grid(
            row=5, column=0, sticky='nw', padx=(0, 8), pady=3
        )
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

        ttk.Label(section, text="Color strip:").grid(
            row=0, column=0, sticky='w', padx=(0, 8), pady=3
        )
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

        ttk.Label(section, text="Custom Nx1 image:").grid(
            row=1, column=0, sticky='w', padx=(0, 8), pady=3
        )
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

    def _add_line_style_row(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        section: ttk.LabelFrame,
        row: int,
        label: str,
        color_var: tk.StringVar,
        style_var: tk.StringVar,
        alpha_var: tk.StringVar,
        picker_title: str,
    ) -> None:
        ttk.Label(section, text=label).grid(
            row=row, column=0, sticky='w', padx=(0, 8), pady=3
        )
        controls = ttk.Frame(section)
        controls.grid(row=row, column=1, sticky='w', pady=3)

        swatch = tk.Label(controls, width=2, relief='solid', borderwidth=1)
        swatch.grid(row=0, column=0, sticky='w', padx=(0, 4))
        self._sync_color_swatch(swatch, color_var)
        color_var.trace_add(
            'write', lambda *_args, s=swatch, v=color_var: self._sync_color_swatch(s, v)
        )

        color_entry = ttk.Entry(controls, textvariable=color_var, width=9)
        color_entry.grid(row=0, column=1, sticky='w', padx=(0, 4))
        ToolTip(color_entry, f"{picker_title} (hex #rrggbb or Matplotlib color name)")

        pick_btn = ttk.Button(
            controls,
            text="Pick...",
            command=lambda v=color_var, t=picker_title: self._pick_color(v, t),
        )
        pick_btn.grid(row=0, column=2, sticky='w', padx=(0, 10))
        ToolTip(pick_btn, f"Open color picker for {label.rstrip(':').lower()}")

        ttk.Label(controls, text="Style:").grid(row=0, column=3, sticky='w', padx=(0, 4))
        style_combo = ttk.Combobox(
            controls,
            textvariable=style_var,
            values=[opt_label for _style, opt_label in LINE_STYLES],
            state='readonly',
            width=10,
        )
        style_combo.grid(row=0, column=4, sticky='w', padx=(0, 10))
        ToolTip(style_combo, f"Line style for {label.rstrip(':').lower()}")

        ttk.Label(controls, text="Alpha:").grid(row=0, column=5, sticky='w', padx=(0, 4))
        alpha_spin = ttk.Spinbox(
            controls,
            from_=MIN_LINE_ALPHA,
            to=MAX_LINE_ALPHA,
            increment=0.05,
            textvariable=alpha_var,
            width=5,
        )
        alpha_spin.grid(row=0, column=6, sticky='w')
        ToolTip(
            alpha_spin,
            f"Opacity ({MIN_LINE_ALPHA}..{MAX_LINE_ALPHA})",
        )

    def _build_line_graph_section(self, parent: ttk.Frame) -> ttk.LabelFrame:
        section = ttk.LabelFrame(parent, text="Line Graph", padding=8)
        section.grid_columnconfigure(1, weight=1)
        self._add_line_style_row(
            section,
            0,
            "Line:",
            self._line_color_var,
            self._line_style_label_var,
            self._line_alpha_var,
            "Select line color",
        )
        self._add_line_style_row(
            section,
            1,
            "Shadow:",
            self._line_shadow_color_var,
            self._line_shadow_style_label_var,
            self._line_shadow_alpha_var,
            "Select shadow color",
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

        row = 0
        self._build_general_section(frame).grid(row=row, column=0, sticky='ew', pady=(0, 8))
        row += 1
        self._build_saving_section(frame).grid(row=row, column=0, sticky='ew', pady=(0, 8))
        row += 1
        self._build_rainbow_section(frame).grid(row=row, column=0, sticky='ew', pady=(0, 8))
        row += 1
        self._build_line_graph_section(frame).grid(row=row, column=0, sticky='ew', pady=(0, 4))
        row += 1

        if settings_path is not None:
            ttk.Label(
                frame,
                text=f"Settings file: {settings_path}",
                foreground='#555555',
            ).grid(row=row, column=0, sticky='w', pady=(4, 0))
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

    def build_settings(self) -> AppSettings:
        """Parse widget values into a validated :class:`AppSettings` instance."""
        rainbow_mode = self._selected_rainbow_mode()
        rainbow_path = self._rainbow_image_var.get().strip()
        if rainbow_mode == 'custom':
            rainbow_path = validate_custom_rainbow_image(rainbow_path)

        return AppSettings(
            history_size=self._parse_int(self._history_size_var.get(), 'History size'),
            file_template=self._file_template_var.get().strip(),
            export_dpi=self._parse_int(self._export_dpi_var.get(), 'Export DPI'),
            auto_capture=bool(self._auto_capture_var.get()),
            confirm_unsaved=bool(self._confirm_unsaved_var.get()),
            skip_save_dialog=bool(self._skip_save_dialog_var.get()),
            export_size_mode=self._export_size_mode_var.get(),
            export_width=self._parse_int(self._export_width_var.get(), 'Export width'),
            export_height=self._parse_int(self._export_height_var.get(), 'Export height'),
            rainbow_mode=rainbow_mode,
            rainbow_image_path=rainbow_path,
            log_level=self._log_level_var.get().strip().lower(),
            open_file_type=self._selected_open_file_type(),
            save_graph_options=bool(self._save_graph_options_var.get()),
            icon_size=self._icon_size_var.get(),
            window_geometry_mode=self._window_geometry_mode_var.get(),
            remember_ui_state=bool(self._remember_ui_state_var.get()),
            initial_graph_type=self._selected_initial_graph_type(),
            line_color=normalize_color(self._line_color_var.get(), 'Line color'),
            line_style=_LABEL_TO_LINE_STYLE.get(
                self._line_style_label_var.get(), DEFAULT_LINE_STYLE
            ),
            line_alpha=self._parse_float(self._line_alpha_var.get(), 'Line alpha'),
            line_shadow_color=normalize_color(
                self._line_shadow_color_var.get(), 'Shadow color'
            ),
            line_shadow_style=_LABEL_TO_LINE_STYLE.get(
                self._line_shadow_style_label_var.get(), DEFAULT_LINE_SHADOW_STYLE
            ),
            line_shadow_alpha=self._parse_float(
                self._line_shadow_alpha_var.get(), 'Shadow alpha'
            ),
        )

    def validate(self) -> bool:
        """Validate form fields and update the inline error label."""
        try:
            self._validated = self.build_settings()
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
        self._rainbow_label_var.set(_MODE_TO_LABEL[defaults.rainbow_mode])
        self._rainbow_image_var.set(defaults.rainbow_image_path)
        self._line_color_var.set(defaults.line_color)
        self._line_style_label_var.set(_LINE_STYLE_TO_LABEL[defaults.line_style])
        self._line_alpha_var.set(f'{defaults.line_alpha:.2f}')
        self._line_shadow_color_var.set(defaults.line_shadow_color)
        self._line_shadow_style_label_var.set(
            _LINE_STYLE_TO_LABEL[defaults.line_shadow_style]
        )
        self._line_shadow_alpha_var.set(f'{defaults.line_shadow_alpha:.2f}')
        self._sync_export_dim_state()
        self._sync_rainbow_state()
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
