"""CapturedSpectrum entries for history panel."""

from dataclasses import dataclass, field
import itertools

from .spectrometer import Spectrum

_UID_COUNTER = itertools.count(1)


def _next_uid() -> int:
    """Return the next monotonic positive integer UID."""
    return next(_UID_COUNTER)


@dataclass
class CapturedSpectrum:
    """Holds data about a single Spectrum captured, be it from a file or spectrometer."""
    spectrum: Spectrum = None
    file_name: str = None  # file_name on disk (it was loaded from / saved to)
    dirty: bool = False  # has unsaved changes to the spectrum (e.g. name change)
    visible: bool = False  # visible on a graph
    locked: bool = False  # locked in history (not auto-deleted)
    reference: bool = False  # designated as reference spectrum
    uid: int = field(default_factory=_next_uid, init=False)

    @property
    def live(self):
        """Is this live spectrum? (not from a file)"""
        return False

class LiveCapturedSpectrum(CapturedSpectrum):
    """Holds data about a live captured spectrum, the spectrum property is a reference."""

    def __init__(self, *args, **kwargs):
        spectrum_callable = kwargs.pop('spectrum_callable')
        super().__init__(*args, **kwargs)
        self._spectrum_callable = spectrum_callable

    @property
    def spectrum(self):
        """Returns live spectrum"""
        return self._spectrum_callable()

    @spectrum.setter
    def spectrum(self, _value):
        """Setter -- ignored"""

    @property
    def live(self):
        """Is this live spectrum? (not from a file)"""
        return True
