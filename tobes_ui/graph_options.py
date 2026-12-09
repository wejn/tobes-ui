"""Option panes for the graphs plotted by the new plot."""

import tkinter as tk
from tkinter import ttk

from .common import AttrDict
from .types import GraphType

class Options:
    """Common ancestor for all graphs."""

    def __init__(self, parent, options : AttrDict):
        self._parent = tk.Frame(parent)
        self._parent.grid(row=0, column=0, sticky='nsew')
        self._options = options

    def destroy(self):
        """Clean-up on the way out."""
        self._parent.destroy()


class OptionsLine(Options):
    """Line graph options."""

    def __init__(self, parent, options : AttrDict):
        super().__init__(parent, options)
        self._parent.grid_columnconfigure(0, weight=1)
        self._parent.grid_rowconfigure(0, weight=1)
        ttk.Label(self._parent, text="Line options").grid(row=0, column=0, sticky="ew", padx=2)


class OptionsSpectrum(Options):
    """Spectrum graph (the pretty rainbow) options."""

    def __init__(self, parent, options : AttrDict):
        super().__init__(parent, options)
        self._parent.grid_columnconfigure(0, weight=1)
        self._parent.grid_rowconfigure(0, weight=1)
        ttk.Label(self._parent, text="Spectrum options").grid(row=0, column=0, sticky="ew", padx=2)


class LocusOptions(Options):
    """Generic locus graph opts."""

    def __init__(self, parent, options : AttrDict):
        super().__init__(parent, options)
        #self._parent.grid_columnconfigure(0, weight=1)
        self._parent.grid_rowconfigure(0, weight=1)
        ttk.Label(self._parent, text="Locus options").grid(row=0, column=0, sticky="ew", padx=2)


class OptionsCIE1931(LocusOptions):
    """CIE1931 locus graph."""


class OptionsCIE1960UCS(LocusOptions):
    """CIE1960UCS locus graph."""


class OptionsCIE1976UCS(LocusOptions):
    """CIE1976UCS locus graph."""


class OptionsTM3018(Options):
    """TM3018 graph."""

    def __init__(self, parent, options : AttrDict):
        super().__init__(parent, options)
        self._parent.grid_columnconfigure(0, weight=1)
        self._parent.grid_rowconfigure(0, weight=1)
        ttk.Label(self._parent, text="TM3018 options").grid(row=0, column=0, sticky="ew", padx=2)


def options_class_for_type(t : GraphType) -> type[Options]:  # pylint: disable=too-many-return-statements
    """Return the Options implementation for the given graph type.

    Raises:
      ValueError when given type isn't implemented.
    """
    match t:
        case GraphType.LINE:
            return OptionsLine
        case GraphType.SPECTRUM:
            return OptionsSpectrum
        case GraphType.CIE1931:
            return OptionsCIE1931
        case GraphType.CIE1960UCS:
            return OptionsCIE1960UCS
        case GraphType.CIE1976UCS:
            return OptionsCIE1976UCS
        case GraphType.TM30:
            return OptionsTM3018
        #case GraphType.OVERLAY:  # FIXME: Missing
        case _:
            # FIXME: throw error when fully implemented
            #raise ValueError(f"Unsupported graph type: {t!r}")
            return OptionsLine
