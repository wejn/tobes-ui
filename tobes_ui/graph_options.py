"""Option panes for the graphs plotted by the new plot."""

from abc import abstractmethod
from dataclasses import dataclass
import tkinter as tk
from tkinter import ttk
from typing import Callable

from .common import AttrDict, classproperty
from .types import GraphType
from .controls.axis_control import AxisControl


@dataclass
class OptionsCallbacks:
    """Callbacks for Options classes."""
    xlim: Callable[[], tuple[int, int]]
    ylim: Callable[[], tuple[int, int]]
    on_change: Callable[[AttrDict], None]


class Options:
    """Common ancestor for all graphs."""

    def __init__(self, parent, options : AttrDict, callbacks : OptionsCallbacks):
        self._parent = tk.Frame(parent)
        self._parent.grid(row=0, column=0, sticky='nsew')
        self._options = options
        self._callbacks = callbacks

    def destroy(self):
        """Clean-up on the way out."""
        self._parent.destroy()

    @classproperty
    @abstractmethod
    def default_options(cls):  # pylint: disable=no-self-argument
        """Default otions for this graph type."""

    def _x_axis_control(self):
        def on_change(val):
            if 'x_axis' in self._options and self._options.x_axis == val:
                return  # no-op
            self._options.x_axis = val
            self._callbacks.on_change(self._options)
        return AxisControl(text='X-Axis',
                           parent=self._parent,
                           on_change=on_change,
                           lim_fetcher=self._callbacks.xlim,
                           data=self._options.get('x_axis', {}),
                           show_vis=True,
                           allow_float=False,
                           absolute_limits=(0, 10000))

    def _y_axis_control(self):
        def on_change(val):
            if 'y_axis' in self._options and self._options.y_axis == val:
                return  # no-op
            self._options.y_axis = val
            self._callbacks.on_change(self._options)
        return AxisControl(text='Y-Axis',
                           parent=self._parent,
                           on_change=on_change,
                           lim_fetcher=self._callbacks.ylim,
                           data=self._options.get('y_axis', {}),
                           absolute_limits=(0.0, 65535.0))


class OptionsLine(Options):
    """Line graph options."""

    def __init__(self, parent, options : AttrDict, callbacks):
        super().__init__(parent, options, callbacks)
        #self._parent.grid_columnconfigure(0, weight=1)
        #self._parent.grid_rowconfigure(0, weight=1)
        #ttk.Label(self._parent, text="Line options").grid(row=0, column=0, sticky="ew", padx=2)
        self._x_axis_control().grid(row=0, column=0)  # FIXME: positioning
        self._y_axis_control().grid(row=0, column=1)  # FIXME: positioning

    @classproperty
    def default_options(cls):  # pylint: disable=no-self-argument
        """Default otions for line graph type."""
        return {
                'x_axis': AxisControl.default_data,
                'y_axis': AxisControl.default_data,
        }


class OptionsSpectrum(Options):
    """Spectrum graph (the pretty rainbow) options."""

    def __init__(self, parent, options : AttrDict, callbacks):
        super().__init__(parent, options, callbacks)
        #self._parent.grid_columnconfigure(0, weight=1)
        #self._parent.grid_rowconfigure(0, weight=1)
        #ttk.Label(self._parent, text="Spectrum options").grid(row=0, column=0, sticky="ew", padx=2)
        self._x_axis_control().grid(row=0, column=0)  # FIXME: positioning
        self._y_axis_control().grid(row=0, column=1)  # FIXME: positioning

    @classproperty
    def default_options(cls):  # pylint: disable=no-self-argument
        """Default otions for line graph type."""
        return {
                'x_axis': AxisControl.default_data,
                'y_axis': AxisControl.default_data,
        }


class LocusOptions(Options):
    """Generic locus graph opts."""

    def __init__(self, parent, options : AttrDict, callbacks):
        super().__init__(parent, options, callbacks)
        #self._parent.grid_columnconfigure(0, weight=1)
        self._parent.grid_rowconfigure(0, weight=1)
        ttk.Label(self._parent, text="Locus options").grid(row=0, column=0, sticky="ew", padx=2)

    @classproperty
    def default_options(cls):  # pylint: disable=no-self-argument
        """Default otions for line graph type."""
        return {}


class OptionsCIE1931(LocusOptions):
    """CIE1931 locus graph."""


class OptionsCIE1960UCS(LocusOptions):
    """CIE1960UCS locus graph."""


class OptionsCIE1976UCS(LocusOptions):
    """CIE1976UCS locus graph."""


class OptionsTM3018(Options):
    """TM3018 graph."""

    def __init__(self, parent, options : AttrDict, callbacks):
        super().__init__(parent, options, callbacks)
        self._parent.grid_columnconfigure(0, weight=1)
        self._parent.grid_rowconfigure(0, weight=1)
        ttk.Label(self._parent, text="TM3018 options").grid(row=0, column=0, sticky="ew", padx=2)

    @classproperty
    def default_options(cls):  # pylint: disable=no-self-argument
        """Default otions for line graph type."""
        return {
                'x_axis': AxisControl.default_data,
                'y_axis': AxisControl.default_data,
        }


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
