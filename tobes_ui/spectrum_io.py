"""Spectrum file loading, template path resolution, JSON export, and PNG plot saving."""

from collections.abc import Callable, Iterable, Sequence
from datetime import datetime
import json
from pathlib import Path
import re
import tkinter as tk
from tkinter import filedialog
from typing import Any

from tobes_ui.app_settings import DEFAULT_OPEN_FILE_TYPE, VALID_OPEN_FILE_TYPES
from tobes_ui.captured_spectrum import CapturedSpectrum
from tobes_ui.loader import Loader
from tobes_ui.logger import LOGGER
from tobes_ui.spectrometer import Spectrum
from tobes_ui.types import format_typed_target, split_typed_name

TIMESTAMP_HUMAN_FORMAT = '%Y-%m-%d_%H-%M-%S'
_INVALID_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED_NAMES = frozenset({
    'CON',
    'PRN',
    'AUX',
    'NUL',
    *(f'COM{idx}' for idx in range(1, 10)),
    *(f'LPT{idx}' for idx in range(1, 10)),
})


def sanitize_filename_component(value: str, *, replacement: str = '_') -> str:
    """Sanitize a single interpolated placeholder so it cannot introduce bad chars or paths."""
    cleaned = _INVALID_FILENAME_CHARS_RE.sub(replacement, value).rstrip('. ')
    if not cleaned or cleaned in ('.', '..'):
        return ''
    return cleaned


def _sanitize_segment(segment: str, *, fallback: str, is_filename: bool) -> str:
    cleaned = _INVALID_FILENAME_CHARS_RE.sub('_', segment)
    if not is_filename:
        stripped = cleaned.rstrip('. ')
        if not stripped:
            return fallback
        if stripped.split('.', 1)[0].upper() in _WINDOWS_RESERVED_NAMES:
            return f'_{stripped}'
        return stripped

    dot_pos = cleaned.rfind('.')
    if dot_pos > 0:
        stem, ext = cleaned[:dot_pos], cleaned[dot_pos:]
    else:
        stem, ext = cleaned, ''

    stem = stem.rstrip('. ')
    if not stem:
        stem = fallback
    if stem.split('.', 1)[0].upper() in _WINDOWS_RESERVED_NAMES:
        stem = f'_{stem}'

    if ext:
        ext_body = ext[1:].rstrip('. ')
        ext = f'.{ext_body}' if ext_body else ''
    return f'{stem}{ext}'


def sanitize_output_path(rendered: str, *, fallback_stem: str = 'spectrum') -> Path:
    """Sanitize path segments so template output stays valid on POSIX and Windows."""
    raw_path = Path(rendered)
    parts = raw_path.parts
    if not parts:
        return Path(fallback_stem)

    anchor = raw_path.anchor
    head_idx = 1 if anchor else 0
    sanitized_parts: list[str] = []
    for idx in range(head_idx, len(parts)):
        part = parts[idx]
        is_last = idx == len(parts) - 1
        if not is_last and part in ('.', '..'):
            sanitized_parts.append(part)
        else:
            sanitized_parts.append(
                _sanitize_segment(
                    part,
                    fallback=fallback_stem if is_last else '_',
                    is_filename=is_last,
                )
            )

    if anchor:
        return Path(anchor).joinpath(*sanitized_parts) if sanitized_parts else Path(anchor)
    return Path(*sanitized_parts) if sanitized_parts else Path(fallback_stem)


def _unique_path(path: Path) -> Path:
    """Return ``path`` or the first non-existent ``stem-N.ext`` variant if it exists."""
    if not path.exists():
        return path
    idx = 1
    while True:
        candidate = path.with_name(f'{path.stem}-{idx}{path.suffix}')
        if not candidate.exists():
            return candidate
        idx += 1


OPEN_FILETYPE_MAP: tuple[tuple[str, tuple[str, str]], ...] = (
    ('json', ('JSON files', '*.json')),
    ('csv', ('CSV / Text files', '*.csv *.tsv *.txt')),
    ('ohs', ('OHS files', '*.ohs')),
    ('supported', ('Supported files', '*.json *.csv *.tsv *.txt *.ohs')),
    ('all', ('All files', '*.*')),
)
OPEN_FILETYPES = [entry for _key, entry in OPEN_FILETYPE_MAP]
_OPEN_LABEL_TO_KEY = {label: key for key, (label, _pat) in OPEN_FILETYPE_MAP}
_OPEN_EXT_TO_KEY = {
    '.json': 'json',
    '.csv': 'csv',
    '.tsv': 'csv',
    '.txt': 'csv',
    '.ohs': 'ohs',
}


def ordered_open_filetypes(preferred: str = 'json') -> list[tuple[str, str]]:
    """Return ``OPEN_FILETYPES`` with ``preferred`` placed first when recognized."""
    head = [entry for key, entry in OPEN_FILETYPE_MAP if key == preferred]
    tail = [entry for key, entry in OPEN_FILETYPE_MAP if key != preferred]
    return head + tail


def _infer_open_file_type(paths: Sequence[str], selected_label: str = '') -> str:
    """Determine the open-file filter key from dialog ``typevariable`` or chosen paths."""
    if selected_label in _OPEN_LABEL_TO_KEY:
        return _OPEN_LABEL_TO_KEY[selected_label]
    if not paths:
        return 'json'
    keys: set[str] = set()
    for path in paths:
        ext = Path(path).suffix.lower()
        key = _OPEN_EXT_TO_KEY.get(ext)
        if key is None:
            return 'all'
        keys.add(key)
    if len(keys) == 1:
        return next(iter(keys))
    return 'supported'


JSON_SAVE_FILETYPES = [
    ('JSON files', '*.json'),
    ('All files', '*.*'),
]
PNG_SAVE_FILETYPES = [
    ('PNG Images', '*.png'),
    ('All files', '*.*'),
]


class SpectrumIO:  # pylint: disable=too-many-instance-attributes
    """Testable coordinator for spectrum file I/O and plot export."""

    def __init__(  # pylint: disable=too-many-arguments
        self,
        file_template: str | None = None,
        *,
        ask_open_paths: Callable[..., Sequence[str]] | None = None,
        ask_save_path: Callable[..., str] | None = None,
        loader: Callable[[str], tuple[Spectrum, str]] | None = None,
        dpi: int = 300,
        skip_save_dialog: bool = False,
        export_size_mode: str = 'current',
        export_width: int = 1920,
        export_height: int = 1080,
        open_file_type: str = DEFAULT_OPEN_FILE_TYPE,
    ) -> None:
        self.file_template = file_template
        self._ask_open_paths = ask_open_paths
        self._ask_save_path = ask_save_path
        self._loader = loader
        self._dpi = dpi
        self._skip_save_dialog = bool(skip_save_dialog)
        self._export_size_mode = 'current'
        self._export_width = 1920
        self._export_height = 1080
        self._open_file_type = DEFAULT_OPEN_FILE_TYPE
        self._last_open_file_type = 'json'
        self.export_size_mode = export_size_mode
        self.export_width = export_width
        self.export_height = export_height
        self.open_file_type = open_file_type

    @property
    def open_file_type(self) -> str:
        """Configured open-file filter mode (``'last'`` or a fixed filter key)."""
        return self._open_file_type

    @open_file_type.setter
    def open_file_type(self, value: str) -> None:
        if not isinstance(value, str) or value not in VALID_OPEN_FILE_TYPES:
            raise ValueError(
                f'open_file_type must be one of {tuple(sorted(VALID_OPEN_FILE_TYPES))},'
                f' got {value!r}'
            )
        self._open_file_type = value

    @property
    def last_open_file_type(self) -> str:
        """Most recently used open-file filter key when opening spectrum files."""
        return self._last_open_file_type

    @property
    def dpi(self) -> int:
        """Export DPI used when saving plot figures."""
        return self._dpi

    @dpi.setter
    def dpi(self, value: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f'dpi must be a positive integer, got {value!r}')
        self._dpi = value

    @property
    def skip_save_dialog(self) -> bool:
        """Whether automatic template-based paths bypass Save As dialogs."""
        return self._skip_save_dialog

    @skip_save_dialog.setter
    def skip_save_dialog(self, value: bool) -> None:
        self._skip_save_dialog = bool(value)

    @property
    def export_size_mode(self) -> str:
        """PNG dimension mode: ``'current'`` or ``'fixed'``."""
        return self._export_size_mode

    @export_size_mode.setter
    def export_size_mode(self, value: str) -> None:
        if value not in ('current', 'fixed'):
            raise ValueError(f"export_size_mode must be 'current' or 'fixed', got {value!r}")
        self._export_size_mode = value

    @property
    def export_width(self) -> int:
        """Target PNG width in pixels when ``export_size_mode == 'fixed'``."""
        return self._export_width

    @export_width.setter
    def export_width(self, value: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f'export_width must be a positive integer, got {value!r}')
        self._export_width = value

    @property
    def export_height(self) -> int:
        """Target PNG height in pixels when ``export_size_mode == 'fixed'``."""
        return self._export_height

    @export_height.setter
    def export_height(self, value: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f'export_height must be a positive integer, got {value!r}')
        self._export_height = value

    def _open_dialog(self, **kwargs: Any) -> Sequence[str]:
        fn = filedialog.askopenfilenames if self._ask_open_paths is None else self._ask_open_paths
        return fn(**kwargs)

    def _save_dialog(self, **kwargs: Any) -> str:
        fn = filedialog.asksaveasfilename if self._ask_save_path is None else self._ask_save_path
        return fn(**kwargs)

    def path_from_template(
        self,
        filetype: str,
        item: CapturedSpectrum | None,
        *,
        graph_type: Any = None,
        with_graph_type: bool = True,
        now: datetime | None = None,
    ) -> Path:
        """Resolve a platform-safe output ``Path`` from ``file_template`` and metadata."""
        current_time = datetime.now() if now is None else now
        spectrum = item.spectrum if item is not None else None
        snap_time = (
            spectrum.ts if spectrum is not None and spectrum.ts is not None else current_time
        )
        if not filetype.startswith('.'):
            filetype = '.' + filetype

        if self.file_template is None:
            return sanitize_output_path(f'spectrum-{current_time.timestamp()}{filetype}')

        raw_name = (
            str(spectrum.name)
            if spectrum is not None and spectrum.name is not None
            else 'spectrum'
        )
        safe_name = sanitize_filename_component(raw_name) or 'spectrum'
        safe_graph = (
            f'-{sanitize_filename_component(str(graph_type))}'
            if with_graph_type and graph_type is not None
            else ''
        )
        template_values = {
            'name': safe_name,
            'graph_type': safe_graph,
            'timestamp': str(int(snap_time.timestamp())),
            'timestamp_full': str(snap_time.timestamp()),
            'timestamp_human': snap_time.strftime(TIMESTAMP_HUMAN_FORMAT),
        }
        rendered = self.file_template.format(**template_values) + filetype
        return sanitize_output_path(rendered)

    def load_files(self, paths: Iterable[str]) -> tuple[dict[str, Spectrum], str]:
        """Load spectrum files and return ``(loaded_dict, status_message)``."""
        load_fn = Loader.load if self._loader is None else self._loader
        loaded: dict[str, Spectrum] = {}
        success = 0
        invalid = 0

        for path in paths:
            try:
                spectrum, canonical_name = load_fn(path)
                loaded[canonical_name] = spectrum
                success += 1
            except (OSError, ValueError, json.decoder.JSONDecodeError) as exc:
                LOGGER.debug("File '%s' couldn't be parsed, skipping: %s", path, exc)
                invalid += 1

        return loaded, f'File load: success={success}, invalid={invalid}'

    def prompt_and_load_files(self) -> tuple[dict[str, Spectrum], str] | None:
        """Open a file chooser and load selected files, or ``None`` if cancelled."""
        preferred = (
            self._last_open_file_type
            if self._open_file_type == 'last'
            else self._open_file_type
        )
        dialog_kwargs: dict[str, Any] = {
            'title': 'Load more saved files',
            'filetypes': ordered_open_filetypes(preferred),
        }
        type_var: tk.StringVar | None = None
        if self._ask_open_paths is None and getattr(tk, '_default_root', None) is not None:
            try:
                type_var = tk.StringVar()
            except (RuntimeError, tk.TclError):
                type_var = None
            else:
                dialog_kwargs['typevariable'] = type_var

        file_paths = self._open_dialog(**dialog_kwargs)
        if not file_paths:
            return None
        selected_label = type_var.get() if type_var is not None else ''
        self._last_open_file_type = _infer_open_file_type(file_paths, selected_label)
        return self.load_files(file_paths)

    def _save_one(
        self,
        item: CapturedSpectrum | None,
        *,
        now: datetime | None = None,
        only_dirty: bool = False,
    ) -> tuple[str, str | None, str | None]:
        """Save one item to JSON (dirty, or clean non-native file unless ``only_dirty``).

        Returns ``(outcome, file_name, error)``.
        """
        if item is None or item.spectrum is None:
            return 'invalid', None, None

        file_name = item.file_name
        type_, file_id = split_typed_name(file_name) if file_name else (None, '')
        is_non_native_file = bool(file_name) and not item.live and type_ != 'json'
        if not item.dirty and (only_dirty or not is_non_native_file):
            return 'not_dirty', None, None

        if type_ != 'json':
            if not file_name:
                path = self.path_from_template('json', item, with_graph_type=False, now=now)
            else:
                base_name = file_id if type_ is not None else file_name
                path = Path(base_name + '.json')

            if self._skip_save_dialog:
                filename = str(_unique_path(path))
            else:
                name = f'"{item.spectrum.name}"' if item.spectrum.name else 'spectrum'
                filename = self._save_dialog(
                    title=f'Save {name} as...',
                    defaultextension='.json',
                    filetypes=JSON_SAVE_FILETYPES,
                    initialfile=path.name,
                    initialdir=path.parent,
                    confirmoverwrite=True,
                )
                if not filename:
                    return 'no_filename', None, None
            file_name = format_typed_target('json', filename)
            type_, file_id = split_typed_name(file_name)

        if type_ != 'json':
            LOGGER.debug('invalid filetype to save: %s', file_name)
            return 'invalid', None, None

        try:
            with open(file_id, 'w', encoding='utf-8') as file:
                file.write(item.spectrum.to_json())
        except OSError as exc:
            LOGGER.error("Failed to save spectrum to '%s': %s", file_id, exc)
            return 'error', file_name, str(exc)

        return 'saved', file_name, None

    def save_items(
        self,
        entries: Sequence[tuple[int, CapturedSpectrum | None]],
        *,
        on_saved: Callable[[int, str], None] | None = None,
        now: datetime | None = None,
        only_dirty: bool = False,
    ) -> str:
        """Save ``(uid, item)`` entries to JSON, aborting immediately if a dialog is cancelled."""
        if not entries:
            return 'Nothing to save.'

        counts = {
            'saved': 0,
            'not_dirty': 0,
            'no_filename': 0,
            'invalid': 0,
            'error': 0,
            'skipped': 0,
        }
        last_saved_name: str | None = None
        last_error: str | None = None

        for uid, item in entries:
            outcome, file_name, error = self._save_one(item, now=now, only_dirty=only_dirty)
            counts[outcome] += 1
            if outcome == 'saved' and file_name is not None:
                last_saved_name = file_name
                if on_saved is not None:
                    on_saved(uid, file_name)
            elif outcome == 'error' and error is not None:
                last_error = error
            elif outcome == 'no_filename':
                counts['skipped'] = len(entries) - sum(counts.values())
                break

        if len(entries) == 1:
            return next(
                (
                    msg
                    for key, msg in (
                        ('saved', f'Saved as: {last_saved_name}'),
                        ('error', f'Save failed: {last_error}'),
                        ('invalid', 'Not saved: invalid item.'),
                        ('no_filename', 'Not saved.'),
                        ('not_dirty', 'Not saved: not dirty.'),
                    )
                    if counts[key] > 0
                ),
                'Not saved: dunno why.',
            )

        reasons = [
            f'{label}={counts[key]}'
            for key, label in (
                ('saved', 'ok'),
                ('not_dirty', 'not dirty'),
                ('no_filename', 'no filename'),
                ('invalid', 'invalid'),
                ('error', 'error'),
                ('skipped', 'skipped'),
            )
            if counts[key] > 0
        ]
        return (
            f'Multi-save {counts["saved"]}/{len(entries)}'
            f'{" (aborted)" if counts["no_filename"] else ""}: {", ".join(reasons)}'
        )

    def save_plot(
        self,
        figure: Any,
        item: CapturedSpectrum | None,
        *,
        graph_type: Any = None,
        now: datetime | None = None,
    ) -> str | None:
        """Prompt for a PNG path and save ``figure``, returning status or ``None`` if silent."""
        if item is None:
            return 'Nothing to save (yet).'
        if figure is None:
            LOGGER.debug('no figure')
            return None

        path = self.path_from_template(
            'png', item, graph_type=graph_type, with_graph_type=True, now=now
        )
        if self._skip_save_dialog:
            filename = str(_unique_path(path))
        else:
            spectrum = item.spectrum
            name = f'"{spectrum.name}"' if spectrum is not None and spectrum.name else 'plot'
            filename = self._save_dialog(
                title=f'Save {name} as...',
                defaultextension='.png',
                filetypes=PNG_SAVE_FILETYPES,
                initialfile=path.name,
                initialdir=path.parent,
                confirmoverwrite=True,
            )
            if not filename:
                LOGGER.debug('no filename, skip')
                return None

        restore_size: tuple[float, float] | None = None
        if (
            self._export_size_mode == 'fixed'
            and hasattr(figure, 'get_size_inches')
            and hasattr(figure, 'set_size_inches')
        ):
            restore_size = tuple(figure.get_size_inches())
            figure.set_size_inches(
                self._export_width / self._dpi,
                self._export_height / self._dpi,
                forward=False,
            )

        try:
            figure.savefig(filename, format='png', dpi=self._dpi)
        except OSError as exc:
            LOGGER.error("Failed to save plot to '%s': %s", filename, exc)
            return f'Save plot failed: {exc}'
        finally:
            if restore_size is not None:
                figure.set_size_inches(restore_size[0], restore_size[1], forward=False)

        return f'Saved as {filename}'
