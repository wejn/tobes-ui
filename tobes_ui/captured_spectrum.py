"""CapturedSpectrum entries for history panel."""

from dataclasses import dataclass

from .spectrometer import Spectrum

@dataclass
class CapturedSpectrum:
    """Holds data about a single Spectrum captured, be it from a file or spectrometer."""
    spectrum: Spectrum
    file_name: str  # file_name on disk (it was loaded from / saved to)
    dirty: bool # has unsaved changes to the spectrum (e.g. name change)
    visible: bool  # visible on a graph
    locked: bool  # locked in history (not auto-deleted)
