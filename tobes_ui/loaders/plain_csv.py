"""Loads plain two-column <wavelength>,<counts> CSV files as Spectrum."""

import csv
from datetime import datetime
import math
from pathlib import Path

import numpy as np

from tobes_ui.loader import Loader
from tobes_ui.logger import LOGGER
from tobes_ui.spectrometer import ExposureMode, ExposureStatus, Spectrum


def _parse_numeric_pair(cells: list[str]) -> tuple[float, float] | None:
    """Parse two stripped strings as finite ``(wavelength, value)`` or return ``None``."""
    try:
        wavelength = float(cells[0])
        value = float(cells[1])
    except ValueError:
        return None
    if not (math.isfinite(wavelength) and math.isfinite(value)):
        return None
    return wavelength, value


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


def _read_csv_rows(
    path: Path, file: str
) -> tuple[tuple[str, str] | None, list[tuple[float, float]]]:
    """Read strict 2-column ``(wl, value)`` rows with at most one leading header row."""
    header: tuple[str, str] | None = None
    pairs: list[tuple[float, float]] = []
    seen_non_empty = False

    try:
        with open(path, newline='', encoding='utf-8-sig') as csvfile:
            reader = csv.reader(csvfile)
            for row in reader:
                cells = [cell.strip() for cell in row]
                if not any(cells):
                    continue
                if len(cells) != 2:
                    raise ValueError(
                        f"Can't read {file}: expected 2 columns at line {reader.line_num}"
                    )

                pair = _parse_numeric_pair(cells)
                if pair is None:
                    if not seen_non_empty and header is None:
                        header = (cells[0], cells[1])
                        seen_non_empty = True
                        continue
                    raise ValueError(
                        f"Can't read {file}: invalid numeric row at line {reader.line_num}: {row!r}"
                    )
                seen_non_empty = True
                pairs.append(pair)
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        LOGGER.debug("Error: Couldn't read input CSV: %s", exc)
        raise ValueError(f"Can't read {file}: {exc}") from exc

    return header, pairs


class CsvLoader(Loader, registered_types=['csv']):
    """Plain two-column CSV loader (``<wl>,<counts>`` with optional header)."""

    @classmethod
    def from_file(cls, file: str) -> Spectrum:
        path = Path(file).expanduser()
        if not path.is_file():
            raise ValueError(f"Can't read {file}: not a file")

        header, pairs = _read_csv_rows(path, file)
        if len(pairs) < 2 or min(wl for wl, _ in pairs) >= max(wl for wl, _ in pairs):
            raise ValueError(f"Can't read {file}: need at least 2 distinct wavelengths")

        spd, wavelengths_raw, spd_raw = _build_spd(pairs)
        y_axis = header[1] if header is not None and header[1] else 'counts'
        meta = {'header': list(header)} if header is not None else {}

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
            meta=meta,
        )
