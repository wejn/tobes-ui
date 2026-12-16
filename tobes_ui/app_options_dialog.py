"""Modal Tkinter dialog for editing persisted Application Options."""

from pathlib import Path
import tkinter as tk
from tkinter import ttk

from tobes_ui.app_settings import (
    AppSettings,
    MAX_EXPORT_DPI,
    MAX_HISTORY_SIZE,
    MIN_EXPORT_DPI,
    MIN_HISTORY_SIZE,
    TEMPLATE_PLACEHOLDERS,
)
from tobes_ui.tooltip import ToolTip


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
        self.result: AppSettings | None = None
        self._validated: AppSettings | None = None

        self._history_size_var = tk.StringVar(value=str(settings.history_size))
        self._auto_capture_var = tk.BooleanVar(value=settings.auto_capture)
        self._confirm_unsaved_var = tk.BooleanVar(value=settings.confirm_unsaved)
        self._file_template_var = tk.StringVar(value=settings.file_template)
        self._skip_save_dialog_var = tk.BooleanVar(value=settings.skip_save_dialog)
        self._export_dpi_var = tk.StringVar(value=str(settings.export_dpi))
        self._error_var = tk.StringVar(value='')

        self._build_ui(settings_path)
        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.bind('<Escape>', self._on_cancel)
        self.bind('<Return>', self._on_ok)

    def _build_ui(self, settings_path: Path | None) -> None:
        frame = ttk.Frame(self, padding=12)
        frame.grid(row=0, column=0, sticky='nsew')
        frame.grid_columnconfigure(1, weight=1)

        row = 0
        ttk.Label(frame, text="History size:").grid(
            row=row, column=0, sticky='w', padx=(0, 8), pady=4
        )
        hist_spin = ttk.Spinbox(
            frame,
            from_=MIN_HISTORY_SIZE,
            to=MAX_HISTORY_SIZE,
            textvariable=self._history_size_var,
            width=10,
        )
        ToolTip(
            hist_spin,
            f"Max unlocked entries retained in history ({MIN_HISTORY_SIZE}..{MAX_HISTORY_SIZE})",
        )
        hist_spin.grid(row=row, column=1, sticky='w', pady=4)
        self._first_focus = hist_spin
        row += 1

        ttk.Label(frame, text="Auto-capture:").grid(
            row=row, column=0, sticky='w', padx=(0, 8), pady=4
        )
        auto_cbox = ttk.Checkbutton(
            frame,
            text="Capture newly acquired spectra automatically",
            variable=self._auto_capture_var,
        )
        ToolTip(auto_cbox, "Automatically append incoming live captures into history on startup")
        auto_cbox.grid(row=row, column=1, sticky='w', pady=4)
        row += 1

        ttk.Label(frame, text="Unsaved changes:").grid(
            row=row, column=0, sticky='w', padx=(0, 8), pady=4
        )
        confirm_cbox = ttk.Checkbutton(
            frame,
            text="Confirm before clearing all or quitting with unsaved spectra",
            variable=self._confirm_unsaved_var,
        )
        ToolTip(
            confirm_cbox,
            "Prompt when clearing all spectra or closing the app if history has unsaved changes",
        )
        confirm_cbox.grid(row=row, column=1, sticky='w', pady=4)
        row += 1

        ttk.Label(frame, text="File template:").grid(
            row=row, column=0, sticky='w', padx=(0, 8), pady=4
        )
        tpl_entry = ttk.Entry(frame, textvariable=self._file_template_var, width=42)
        ToolTip(tpl_entry, "Filename template (without extension) for saved JSON and PNG exports")
        tpl_entry.grid(row=row, column=1, sticky='ew', pady=4)
        row += 1

        placeholders = ', '.join(f'{{{key}}}' for key in TEMPLATE_PLACEHOLDERS)
        ttk.Label(
            frame,
            text=f"Placeholders: {placeholders}",
            foreground='#555555',
        ).grid(row=row, column=1, sticky='w', pady=(0, 4))
        row += 1

        ttk.Label(frame, text="Quick save:").grid(
            row=row, column=0, sticky='w', padx=(0, 8), pady=4
        )
        skip_cbox = ttk.Checkbutton(
            frame,
            text="Skip file save dialog (use file template automatically)",
            variable=self._skip_save_dialog_var,
        )
        ToolTip(
            skip_cbox,
            "Save JSON/PNG directly from file template without opening a Save As dialog",
        )
        skip_cbox.grid(row=row, column=1, sticky='w', pady=4)
        row += 1

        ttk.Label(frame, text="PNG export DPI:").grid(
            row=row, column=0, sticky='w', padx=(0, 8), pady=4
        )
        dpi_spin = ttk.Spinbox(
            frame,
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
        dpi_spin.grid(row=row, column=1, sticky='w', pady=4)
        row += 1

        if settings_path is not None:
            ttk.Label(
                frame,
                text=f"Settings file: {settings_path}",
                foreground='#555555',
            ).grid(row=row, column=0, columnspan=2, sticky='w', pady=(6, 0))
            row += 1

        ttk.Label(
            frame,
            textvariable=self._error_var,
            foreground='red',
        ).grid(row=row, column=0, columnspan=2, sticky='w', pady=(6, 0))
        row += 1

        ttk.Separator(frame, orient='horizontal').grid(
            row=row, column=0, columnspan=2, sticky='ew', pady=8
        )
        row += 1

        self._add_buttons(frame, row)

    def _add_buttons(self, frame: ttk.Frame, row: int) -> None:
        btn_frame = ttk.Frame(frame)
        btn_frame.grid(row=row, column=0, columnspan=2, sticky='ew')
        ttk.Button(
            btn_frame, text="Reset defaults", command=self._on_reset_defaults
        ).pack(side='left')
        ttk.Button(btn_frame, text="OK", command=self._on_ok).pack(
            side='right', padx=(6, 0)
        )
        ttk.Button(btn_frame, text="Cancel", command=self._on_cancel).pack(side='right')

    def build_settings(self) -> AppSettings:
        """Parse widget values into a validated :class:`AppSettings` instance."""
        raw_hist = self._history_size_var.get().strip()
        try:
            history_size = int(raw_hist)
        except ValueError as exc:
            raise ValueError('History size must be an integer') from exc

        raw_dpi = self._export_dpi_var.get().strip()
        try:
            export_dpi = int(raw_dpi)
        except ValueError as exc:
            raise ValueError('Export DPI must be an integer') from exc

        return AppSettings(
            history_size=history_size,
            file_template=self._file_template_var.get().strip(),
            export_dpi=export_dpi,
            auto_capture=bool(self._auto_capture_var.get()),
            confirm_unsaved=bool(self._confirm_unsaved_var.get()),
            skip_save_dialog=bool(self._skip_save_dialog_var.get()),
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

    def _on_ok(self, _event=None) -> None:
        if not self.validate():
            return
        self.result = self._validated
        self.destroy()

    def _on_cancel(self, _event=None) -> None:
        self.result = None
        self.destroy()

    def _on_reset_defaults(self) -> None:
        defaults = AppSettings()
        self._history_size_var.set(str(defaults.history_size))
        self._auto_capture_var.set(defaults.auto_capture)
        self._confirm_unsaved_var.set(defaults.confirm_unsaved)
        self._file_template_var.set(defaults.file_template)
        self._skip_save_dialog_var.set(defaults.skip_save_dialog)
        self._export_dpi_var.set(str(defaults.export_dpi))
        self._error_var.set('')

    def show_modal(self) -> AppSettings | None:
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
) -> AppSettings | None:
    """Open :class:`AppOptionsDialog` modally and return confirmed settings or ``None``."""
    dialog = AppOptionsDialog(parent, settings, settings_path=settings_path)
    return dialog.show_modal()
