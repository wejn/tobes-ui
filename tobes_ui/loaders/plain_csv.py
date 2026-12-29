"""Loads plain two-column delimited text/CSV spectrum files as Spectrum.

Supports comma (``,``), semicolon (``;``), tab (``\\t``), and whitespace
(``\\s+``) delimiters, optional European decimal commas (when the column
delimiter is not ``,``), ``#`` full-line and inline comments, and arbitrary
leading header and trailing trailer sections.
"""

import csv
from dataclasses import dataclass
from datetime import datetime
import math
from pathlib import Path
import re

import numpy as np

from tobes_ui.loader import Loader
from tobes_ui.logger import LOGGER
from tobes_ui.spectrometer import ExposureMode, ExposureStatus, Spectrum

_DECIMAL_COMMA_RE = re.compile(r'^[+-]?(?:\d+(?:,\d+)?|,\d+)(?:[eE][+-]?\d+)?$')
_MULTI_SPACE_RE = re.compile(r'\s{2,}')

_CANDIDATES: tuple[tuple[str | None, bool], ...] = (
    (',', False),
    (';', False),
    (';', True),
    ('\t', False),
    ('\t', True),
    (None, False),
    (None, True),
)


@dataclass(frozen=True)
class _ParsedDelimited:
    """Parsed two-column delimited spectrum payload and preserved metadata."""

    header: tuple[str, str] | None
    header_lines: list[str]
    trailer_lines: list[str]
    comments: list[str]
    pairs: list[tuple[float, float]]


def _strip_comment(line: str) -> tuple[str, str | None]:
    """Strip the first ``#`` comment outside double quotes on a single line."""
    in_quotes = False
    idx = 0
    length = len(line)
    while idx < length:
        char = line[idx]
        if char == '"':
            if in_quotes and idx + 1 < length and line[idx + 1] == '"':
                idx += 2
                continue
            in_quotes = not in_quotes
        elif char == '#' and not in_quotes:
            return line[:idx], line[idx:].strip()
        idx += 1
    return line, None


def _parse_float(text: str, decimal_comma: bool) -> float | None:
    """Parse a finite float string, optionally using comma as decimal point."""
    if decimal_comma:
        if not _DECIMAL_COMMA_RE.match(text):
            return None
        normalized = text.replace(',', '.')
    else:
        normalized = text
    try:
        value = float(normalized)
    except ValueError:
        return None
    if not math.isfinite(value):
        return None
    return value


def _parse_numeric_pair(cells: list[str], decimal_comma: bool) -> tuple[float, float] | None:
    """Parse two stripped strings as finite ``(wavelength > 0, value)`` or ``None``."""
    if len(cells) != 2:
        return None
    wavelength = _parse_float(cells[0], decimal_comma)
    value = _parse_float(cells[1], decimal_comma)
    if wavelength is None or value is None or wavelength <= 0:
        return None
    return wavelength, value


def _split_row(line: str, delimiter: str | None) -> list[str] | None:
    """Split a single line using ``delimiter`` (or arbitrary whitespace if ``None``)."""
    if delimiter is None:
        return line.split()
    try:
        row = next(csv.reader([line], delimiter=delimiter))
    except (csv.Error, StopIteration):
        return None
    return [cell.strip() for cell in row]


def _extract_column_header(line: str, delimiter: str | None) -> tuple[str, str] | None:
    """Extract a 2-column header label pair from the line immediately before data."""
    if delimiter is None:
        stripped = line.strip()
        cells = [part.strip() for part in _MULTI_SPACE_RE.split(stripped)]
        if len(cells) == 2 and all(cells):
            return cells[0], cells[1]
        words = stripped.split()
        if len(words) == 2 and not words[0].endswith(':'):
            return words[0], words[1]
        return None
    cells = _split_row(line, delimiter)
    if cells is not None and len(cells) == 2 and all(cells):
        return cells[0], cells[1]
    return None


def _parse_line_pair(
    content: str,
    delimiter: str | None,
    decimal_comma: bool,
) -> tuple[float, float] | None:
    """Parse a non-empty comment-stripped line as ``(wl, value)`` or return ``None``."""
    split_input = content.strip() if delimiter is None else content.strip('\r\n')
    cells = _split_row(split_input, delimiter)
    return _parse_numeric_pair(cells, decimal_comma) if cells is not None else None


def _finalize_parsed(
    delimiter: str | None,
    header_lines: list[str],
    trailer_lines: list[str],
    comments: list[str],
    pairs: list[tuple[float, float]],
) -> _ParsedDelimited | None:
    """Validate parsed pairs and split out the trailing column header if present."""
    if len(pairs) < 2 or min(wl for wl, _ in pairs) >= max(wl for wl, _ in pairs):
        return None

    col_header = _extract_column_header(header_lines[-1], delimiter) if header_lines else None
    if col_header is not None:
        header_lines.pop()

    return _ParsedDelimited(
        header=col_header,
        header_lines=header_lines,
        trailer_lines=trailer_lines,
        comments=comments,
        pairs=pairs,
    )


def _parse_with_candidate(
    lines: list[str],
    delimiter: str | None,
    decimal_comma: bool,
) -> _ParsedDelimited | None:
    """Parse lines using a single ``(delimiter, decimal_comma)`` candidate."""
    state = 'header'
    header_lines: list[str] = []
    trailer_lines: list[str] = []
    comments: list[str] = []
    pairs: list[tuple[float, float]] = []

    for raw_line in lines:
        content, comment = _strip_comment(raw_line)
        if comment is not None:
            comments.append(comment)
        stripped = content.strip()
        if not stripped:
            continue

        pair = _parse_line_pair(content, delimiter, decimal_comma)
        if pair is not None:
            if state == 'trailer':
                return None
            state = 'data'
            pairs.append(pair)
        elif state == 'header':
            header_lines.append(stripped)
        else:
            state = 'trailer'
            trailer_lines.append(stripped)

    return _finalize_parsed(delimiter, header_lines, trailer_lines, comments, pairs)


def _read_delimited_text(path: Path, file: str) -> _ParsedDelimited:
    """Read strict UTF-8 delimited text and probe candidate delimiter formats."""
    try:
        text = path.read_text(encoding='utf-8-sig')
    except (OSError, UnicodeDecodeError) as exc:
        LOGGER.debug("Error: Couldn't read input CSV: %s", exc)
        raise ValueError(f"Can't read {file}: {exc}") from exc

    if '\x00' in text:
        raise ValueError(f"Can't read {file}: binary file contains NUL bytes")

    lines = text.splitlines()
    for delimiter, decimal_comma in _CANDIDATES:
        parsed = _parse_with_candidate(lines, delimiter, decimal_comma)
        if parsed is not None:
            return parsed

    raise ValueError(f"Can't read {file}: no valid two-column spectrum data found")


def _build_spd(
    pairs: list[tuple[float, float]],
) -> tuple[dict[int, float], list[int] | list[float], list[float]]:
    """Build integer-nm ``spd`` and raw arrays from parsed ``(wavelength, value)`` pairs."""
    ordered = sorted(pairs, key=lambda item: item[0])
    if all(wl.is_integer() for wl, _ in ordered):
        spd = {int(wl): val for wl, val in ordered}
        return spd, [int(wl) for wl, _ in ordered], [val for _, val in ordered]

    wavelengths_raw = [wl for wl, _ in ordered]
    spd_raw = [val for _, val in ordered]
    wls_arr = np.asarray(wavelengths_raw, dtype=np.float64)
    vals_arr = np.asarray(spd_raw, dtype=np.float64)
    grid = np.arange(math.floor(wls_arr[0]), math.ceil(wls_arr[-1]) + 1, dtype=np.float64)
    interp_vals = np.interp(grid, wls_arr, vals_arr)
    spd = {int(wl): float(val) for wl, val in zip(grid, interp_vals)}
    return spd, wavelengths_raw, spd_raw


def _build_meta(parsed: _ParsedDelimited) -> dict[str, list[str]]:
    """Collect optional header, trailer, and comment metadata from a parsed file."""
    meta: dict[str, list[str]] = {}
    if parsed.header is not None:
        meta['header'] = list(parsed.header)
    if parsed.header_lines:
        meta['header_lines'] = parsed.header_lines
    if parsed.trailer_lines:
        meta['trailer_lines'] = parsed.trailer_lines
    if parsed.comments:
        meta['comments'] = parsed.comments
    return meta


class CsvLoader(Loader, registered_types=['csv', 'tsv', 'txt'], priority=100):
    """Plain two-column delimited text/CSV loader (fallback after specialized loaders)."""

    @classmethod
    def from_file(cls, file: str) -> Spectrum:
        path = Path(file).expanduser()
        if not path.is_file():
            raise ValueError(f"Can't read {file}: not a file")

        parsed = _read_delimited_text(path, file)
        spd, wavelengths_raw, spd_raw = _build_spd(parsed.pairs)
        y_axis = parsed.header[1] if parsed.header is not None else 'counts'

        return Spectrum(
            status=ExposureStatus.NORMAL,
            exposure=ExposureMode.MANUAL,
            time=None,
            spd=spd,
            wavelength_range=range(min(spd), max(spd)),
            wavelengths_raw=wavelengths_raw,
            spd_raw=spd_raw,
            ts=datetime.fromtimestamp(path.stat().st_mtime),
            name=path.stem,
            device=None,
            y_axis=y_axis,
            meta=_build_meta(parsed),
        )
