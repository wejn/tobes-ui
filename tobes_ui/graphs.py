"""Graphs plotted for the new plot."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
import copy
from dataclasses import dataclass
import math
import warnings

import colour
from colour.colorimetry import sd_to_XYZ
from colour.models import XYZ_to_xy, xy_to_Luv_uv, xy_to_UCS_uv
from colour.plotting import (
    plot_planckian_locus_in_chromaticity_diagram_CIE1931,
    plot_planckian_locus_in_chromaticity_diagram_CIE1960UCS,
    plot_planckian_locus_in_chromaticity_diagram_CIE1976UCS,
)
from colour.plotting.tm3018.components import plot_colour_vector_graphic
from colour.quality import colour_fidelity_index_ANSIIESTM3018
from colour.utilities import ColourRuntimeWarning
from matplotlib.path import Path
from matplotlib.patches import PathPatch
import numpy as np

from .common import ColourBug1426Workaround
from .controls.axis_control import AxisControl
from .controls.display import DisplayControl
from .graph_options import OptionSpec
from .rainbow import get_rainbow_for_range
from .types import GraphType


@dataclass(frozen=True)
class OptionApplyResult:
    """Structured result returned by Graph.apply_options describing UI side effects."""

    redraw: bool = False
    xlim_changed: bool = False
    reset_zoom: bool = False


def _extract_spectrum(item):
    """Return the underlying Spectrum from a CapturedSpectrum or raw Spectrum."""
    return getattr(item, 'spectrum', item)


def _spectrum_bounds(spectrum, *, raw: bool = False):
    """Return cached SpectrumBounds for spectrum, or None if empty."""
    if spectrum is None:
        return None
    return spectrum.bounds(raw=raw)


class Graph(ABC):
    """Common ancestor for graphs."""

    OPTION_PANELS: tuple[OptionSpec, ...] = ()
    ZOOMABLE: bool = False

    def __init__(  # pylint: disable=unused-argument
        self, canvas, spectrum=None, additional_items=None, options=None
    ):
        self._canvas = canvas
        self._fig = canvas.figure
        self._axis = self._fig.axes[0]
        self._xlim = None  # Default (boom)
        self._ylim = None  # Default (boom)
        self._last_data = (None, [])
        self._options = self._init_options(options)

    @classmethod
    def default_options(cls) -> dict[str, dict]:
        """Return deep-copied default options for all declared OPTION_PANELS."""
        return {spec.key: spec.default_data for spec in cls.OPTION_PANELS}

    def _init_options(self, options: Mapping[str, dict] | None) -> dict[str, dict]:
        resolved = self.default_options()
        if options is not None:
            for key, value in options.items():
                resolved[key] = copy.deepcopy(dict(value))
        return resolved

    def update(self, spectrum, additional_items=None):
        """Cache latest data and update the graph without redrawing."""
        items = list(additional_items) if additional_items else []
        self._last_data = (spectrum, items)
        if spectrum is None:
            self._clear()
        else:
            self._update(spectrum, items)

    @abstractmethod
    def _clear(self):
        """Reset data-dependent artists to the empty (no-spectrum) state."""

    @abstractmethod
    def _update(self, spectrum, additional_items):
        """Update the graph artists for a non-None spectrum and additional items."""

    def apply_options(self, key: str, options: dict) -> OptionApplyResult:
        """Store updated option values for key and describe required UI updates."""
        self._options[key] = copy.deepcopy(dict(options))
        return OptionApplyResult()

    def redraw(self):
        """Redraw the graph."""
        if self._canvas is not None:
            self._canvas.draw_idle()

    def destroy(self):
        """Clean-up on the way out."""
        for extra_ax in list(self._fig.axes[1:]):
            extra_ax.remove()
        self._axis.clear()
        self._axis.set_aspect('auto')

    @property
    def zoomable(self):
        """Is the graph zoomable?"""
        return self.ZOOMABLE

    @property
    def xlim(self):
        """Intended X axis limits (min, max)."""
        if self._xlim is None:
            raise RuntimeError("BUG: self._xlim not set")
        return self._xlim

    @property
    def ylim(self):
        """Intended Y axis limits (min, max)."""
        if self._ylim is None:
            raise RuntimeError("BUG: self._ylim not set")
        return self._ylim


class XYGraph(Graph, ABC):
    """Base class for wavelength vs. intensity X/Y spectral graphs."""

    ZOOMABLE = True
    Y_MARGIN = 1.05  # 5% margin past Y extremes
    DEFAULT_XLIM = (380, 780)
    DEFAULT_YLIM = (0.0, 1020.0)
    DEFAULT_YLABEL = 'Counts'
    DEFAULT_TITLE = 'Spectral Data'

    OPTION_PANELS = (
        OptionSpec(
            key='x_axis',
            control_cls=AxisControl,
            title='X-Axis',
            kwargs={
                'show_vis': True,
                'allow_float': False,
                'absolute_limits': (0, 10000),
            },
            lim_fetcher='xlim',
            shared=True,
            managed_keys=frozenset({'mode', 'min', 'max'}),
            default={'mode': AxisControl.DEFAULT_MODE, 'min': 0, 'max': 10000},
        ),
        OptionSpec(
            key='y_axis',
            control_cls=AxisControl,
            title='Y-Axis',
            kwargs={
                'absolute_limits': (-1e6, 1e9),
                'spinbox_width': 7,
            },
            lim_fetcher='ylim',
            shared=True,
            managed_keys=frozenset({'mode', 'min', 'max'}),
            default={'mode': AxisControl.DEFAULT_MODE, 'min': 0.0, 'max': 65535.0},
        ),
        OptionSpec(
            key='display',
            control_cls=DisplayControl,
            title='Display',
            shared=True,
            managed_keys=frozenset({'raw_data'}),
            default={'raw_data': False},
        ),
    )

    def __init__(self, canvas, spectrum=None, additional_items=None, options=None):
        super().__init__(canvas, spectrum, additional_items, options=options)
        self._xlim = self.DEFAULT_XLIM
        self._ylim = self.DEFAULT_YLIM
        self._axis.set_xlabel('Wavelength $\\lambda$ (nm)')
        self._axis.set_ylabel(self.DEFAULT_YLABEL)
        self._axis.set_title(self.DEFAULT_TITLE)
        self._axis.grid(True, alpha=0.3)
        self._axis.set_aspect('auto')

    @property
    def _use_raw(self) -> bool:
        """Whether this graph should render raw (uninterpolated) spectrum data."""
        return bool(self._options.get('display', {}).get('raw_data', False))

    def _reset_xy_state(self):
        """Restore default labels and recompute/apply axis limits."""
        self._axis.set_ylabel(self.DEFAULT_YLABEL)
        self._axis.set_title(self.DEFAULT_TITLE)
        self._compute_axis_limits()
        self._apply_limits()

    def _compute_axis_limits(self):
        """Compute intended X and Y axis limits from options and cached data."""
        spectrum, additional_items = self._last_data
        self._xlim = self._resolve_limit(
            self._options.get('x_axis', {}), 'x', spectrum, additional_items
        )
        self._ylim = self._resolve_limit(
            self._options.get('y_axis', {}), 'y', spectrum, additional_items
        )

    def _resolve_limit(self, opt, axis, spectrum, additional_items):
        """Resolve (min, max) for 'x' or 'y' from option dict and spectra."""
        default_lim = self.DEFAULT_XLIM if axis == 'x' else self.DEFAULT_YLIM
        mode = opt.get('mode', 'auto')

        if mode == 'fixed':
            lo, hi = opt.get('min'), opt.get('max')
            if lo is not None and hi is not None and lo < hi:
                return (lo, hi)
            return default_lim

        if mode == 'vis' and axis == 'x':
            return AxisControl.VISIBLE_SPECTRUM

        if mode == 'global':
            spectra = [spectrum, *(_extract_spectrum(item) for item in additional_items)]
        else:
            spectra = [spectrum]

        raw = self._use_raw
        bounds = [b for s in spectra if (b := _spectrum_bounds(s, raw=raw)) is not None]
        if not bounds:
            return default_lim

        if axis == 'x':
            lo = min(b.x_min for b in bounds)
            hi = max(b.x_max for b in bounds)
            return (lo, hi) if lo < hi else (lo - 1, hi + 1)

        return self._y_limits_from_bounds(bounds)

    @classmethod
    def _y_limits_from_bounds(cls, bounds):
        """Compute (min, max) Y limits from a non-empty list of SpectrumBounds."""
        lo = min(b.y_min for b in bounds)
        hi = max(b.y_max for b in bounds)
        if lo >= 0:
            return (0.0, hi * cls.Y_MARGIN) if hi > 0 else (0.0, 1.0)
        if hi <= 0:
            return (lo * cls.Y_MARGIN, 0.0)
        return (lo * cls.Y_MARGIN, hi * cls.Y_MARGIN)

    def _apply_x_limit(self):
        """Apply current X limits to the matplotlib axis."""
        self._axis.set_xlim(*self._xlim)

    def _apply_y_limit(self):
        """Apply current Y limits to the matplotlib axis."""
        self._axis.set_ylim(*self._ylim)

    def _apply_limits(self):
        """Apply current X and Y limits to the matplotlib axis."""
        self._apply_x_limit()
        self._apply_y_limit()

    def apply_options(self, key: str, options: dict) -> OptionApplyResult:
        """Apply updated options; fast-path X/Y limits or re-render on display changes."""
        prev_raw = self._use_raw
        super().apply_options(key, options)
        if key == 'x_axis':
            self._compute_axis_limits()
            self._apply_x_limit()
            return OptionApplyResult(redraw=True, xlim_changed=True, reset_zoom=True)
        if key == 'y_axis':
            self._compute_axis_limits()
            self._apply_y_limit()
            return OptionApplyResult(redraw=True)
        if key == 'display' and self._use_raw != prev_raw:
            spectrum, additional_items = self._last_data
            if spectrum is None:
                self._clear()
            else:
                self._update(spectrum, additional_items)
            return OptionApplyResult(redraw=True, xlim_changed=True)
        return OptionApplyResult()


class GraphLine(XYGraph):
    """Line graph, the most basic of them all."""

    def __init__(self, canvas, spectrum=None, additional_items=None, options=None):
        super().__init__(canvas, spectrum, additional_items, options=options)

        self._line, = self._axis.plot([], [], 'b-', linewidth=1)

        self.update(spectrum, additional_items)

    def _clear(self):
        """Clear plotted line and restore default labels/limits."""
        self._line.set_data([], [])
        self._reset_xy_state()

    def _update(self, spectrum, additional_items):
        """Update the graph, but do not redraw."""
        series = spectrum.series(raw=self._use_raw)
        if series.empty:
            self._clear()
            return

        self._line.set_data(series.wavelengths, series.values)
        self._axis.set_ylabel(spectrum.y_axis)
        self._axis.set_title(spectrum.graph_title())

        self._compute_axis_limits()
        self._apply_limits()


class GraphSpectrum(XYGraph):
    """Spectrum graph, the pretty rainbow."""

    def __init__(self, canvas, spectrum=None, additional_items=None, options=None):
        super().__init__(canvas, spectrum, additional_items, options=options)

        self._range = None

        self._im = self._axis.imshow(
                [[0, 0, 0], [0, 0, 0]],
                aspect='auto',
                extent=[
                    *self._xlim,
                    *self._ylim,
                ],
                origin='lower',
                zorder=0,
                visible=False)

        self._patch = PathPatch(
                Path([(0, 0), (0, 0)]),
                transform=self._axis.transData,
                facecolor='none',
                edgecolor='none')

        self._axis.add_patch(self._patch)
        self._im.set_clip_path(self._patch)

        self._line, = self._axis.plot([], [], 'k-', linewidth=1)

        self.update(spectrum, additional_items)

    def _clear(self):
        """Hide rainbow image, clear line/clip path, and restore defaults."""
        self._line.set_data([], [])
        self._im.set_visible(False)
        self._patch.set_path(Path([(0, 0), (0, 0)]))
        self._reset_xy_state()

    def _update(self, spectrum, additional_items):
        """Update the graph, but do not redraw."""
        series = spectrum.series(raw=self._use_raw)
        if series.empty:
            self._clear()
            return

        if self._use_raw:
            lo_wl = math.floor(series.bounds.x_min)
            hi_wl = math.ceil(series.bounds.x_max)
            wl_range = range(lo_wl, max(lo_wl + 1, hi_wl))
        else:
            wl_range = spectrum.wavelength_range

        if self._range is None or self._range != wl_range:
            self._range = wl_range
            rainbow = get_rainbow_for_range(self._range.start, self._range.stop)
            self._im.set_data(rainbow)

        self._line.set_data(series.wavelengths, series.values)

        verts = np.vstack((
            [series.wavelengths[0], 0.0],
            np.column_stack((series.wavelengths, series.values)),
            [series.wavelengths[-1], 0.0],
            [series.wavelengths[0], 0.0],
        ))

        self._patch.set_path(Path(verts))
        self._im.set_visible(True)

        self._axis.set_ylabel(spectrum.y_axis)
        self._axis.set_title(spectrum.graph_title())

        self._compute_axis_limits()
        self._apply_limits()

    def _apply_y_limit(self):
        """Sync rainbow image extent to effective Y limits before applying Y axis limits."""
        if self._range is not None:
            x0, x1 = self._range.start, self._range.stop
        else:
            x0, x1 = self._xlim
        self._im.set_extent([x0, x1, self._ylim[0], self._ylim[1]])
        super()._apply_y_limit()


class LocusGraph(Graph):
    """Generic locus graph, needs subclassing with a few constants to be useful."""

    REQUIRED_CONSTANTS = ('PLOT_CALLABLE', # ~plot_planckian_locus_in_chromaticity_diagram_CIE1931
                          'XY_TO_TGT', # some xy -> target coords callable
                          'DEFAULT_TITLE', # str
                          )

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)

        for name in LocusGraph.REQUIRED_CONSTANTS:
            if name not in cls.__dict__:
                raise TypeError(
                    f"{cls.__name__} must define {name}"
                )

    def __init__(self, canvas, spectrum=None, additional_items=None, options=None):
        super().__init__(canvas, spectrum, additional_items, options=options)

        self._kwargs = {
                'annotate_kwargs': {'annotate':False},
                'transparent_background': False,
                'show': False,
                'axes': self._axis,
                'figure': self._fig, # Sigh (also colour issue #1426)
                'tight_layout': False,
        }

        with ColourBug1426Workaround():
            type(self).PLOT_CALLABLE(  # pylint: disable=no-member
                    illuminants=[],
                    title=self.DEFAULT_TITLE,  # pylint: disable=no-member
                    **self._kwargs)

        self._point = None  # no point (yet)
        self._xlim = self._axis.get_xlim()
        self._ylim = self._axis.get_ylim()

        self.update(spectrum, additional_items)

    def _clear(self):
        """Hide plotted chromaticity point and restore default title."""
        if self._point is not None:
            self._point.set_data([], [])
            self._point.set_visible(False)
        self._axis.set_title(self.DEFAULT_TITLE)  # pylint: disable=no-member

    def _update(self, spectrum, additional_items):
        """Update the graph, but do not redraw."""
        if spectrum.series().empty:
            self._clear()
            return

        spd = spectrum.to_spectral_distribution()
        with warnings.catch_warnings():
            warnings.filterwarnings('ignore', category=ColourRuntimeWarning)
            xy_point = XYZ_to_xy(sd_to_XYZ(spd))
        point = type(self).XY_TO_TGT(xy_point)  # pylint: disable=no-member

        if self._point is not None:
            self._point.set_data([point[0]], [point[1]])
            self._point.set_visible(True)
        else:
            self._point, = self._axis.plot(
                    [point[0]], [point[1]],
                    marker="o",
                    color="#F5F5F5",
                    markeredgecolor="#333333",
                    markeredgewidth=0.75,
                    markersize=6.75)

        self._axis.set_title(spectrum.graph_title())

        self._xlim = self._axis.get_xlim()
        self._ylim = self._axis.get_ylim()


def _xy_to_xy(xy):
    """Identity function."""
    return xy


class GraphCIE1931(LocusGraph):
    """CIE1931 locus graph."""

    PLOT_CALLABLE = plot_planckian_locus_in_chromaticity_diagram_CIE1931
    XY_TO_TGT = _xy_to_xy
    DEFAULT_TITLE = 'CIE1931'


class GraphCIE1960UCS(LocusGraph):
    """CIE1960UCS locus graph."""

    PLOT_CALLABLE = plot_planckian_locus_in_chromaticity_diagram_CIE1960UCS
    XY_TO_TGT = xy_to_UCS_uv
    DEFAULT_TITLE = 'CIE1960UCS'


class GraphCIE1976UCS(LocusGraph):
    """CIE1976UCS locus graph."""

    PLOT_CALLABLE = plot_planckian_locus_in_chromaticity_diagram_CIE1976UCS
    XY_TO_TGT = xy_to_Luv_uv
    DEFAULT_TITLE = 'CIE1976UCS'


class GraphTM3018(Graph):
    """TM3018 graph."""

    DEFAULT_TITLE = 'TM-30-18'

    def __init__(self, canvas, spectrum=None, additional_items=None, options=None):
        super().__init__(canvas, spectrum, additional_items, options=options)

        self._kwargs = {
                'annotate_kwargs': {'annotate':False},
                'transparent_background': False,
                'show': False,
                'axes': self._axis,
                'figure': self._fig,
                'tight_layout': False,
        }

        self._xlim = (-1.5, 1.5)
        self._ylim = (-1.5, 1.5)

        self.update(spectrum, additional_items)

    def _clear(self):
        """Clear TM30 graphic and show an empty-state placeholder."""
        self._axis.clear()
        self._axis.axis('off')
        self._axis.set_aspect('auto')
        self._axis.set_title(self.DEFAULT_TITLE)
        self._axis.text(
                0.5, 0.5,
                'No data',
                ha='center', va='center', fontsize=16, color='gray',
                transform=self._axis.transAxes,
                bbox={"facecolor": 'white', "alpha": 0.9, "pad": 20})
        self._axis.set_xlim(*self._xlim)
        self._axis.set_ylim(*self._ylim)

    def _update(self, spectrum, additional_items):
        """Update the graph, but do not redraw."""
        if spectrum.series().empty:
            self._clear()
            return

        spd = spectrum.to_spectral_distribution()

        # FIXME: Can we do all this without full redraw (expensive)?

        with warnings.catch_warnings(), ColourBug1426Workaround():
            # TM30 on a crappy spectrum...
            warnings.filterwarnings('ignore', category=ColourRuntimeWarning)
            warnings.filterwarnings('ignore', 'Mean of empty slice .*')
            warnings.filterwarnings('ignore', 'Correlated colour temperature must be in domain.*')

            xy_point = XYZ_to_xy(sd_to_XYZ(spd))
            cct = colour.temperature.xy_to_CCT(xy_point, method='daylight')
            spec = colour_fidelity_index_ANSIIESTM3018(spd)

            self._axis.clear()
            if cct < 1000 or cct > 10000 or spec < 50:
                self._axis.axis('off')
                self._axis.text(
                        0.5, 0.5,
                        f'$R_f$={spec:.2f} (need $\\geq 50$), CCT={cct:.0f} (need 1-10K)',
                        ha='center', va='center', fontsize=16, color='red',
                        transform=self._axis.transAxes,
                        bbox={"facecolor": 'white', "alpha": 0.9, "pad": 20})
            else:
                self._axis.set_title(spectrum.graph_title())
                spec_full = colour_fidelity_index_ANSIIESTM3018(spd, True)
                plot_colour_vector_graphic(spec_full, **self._kwargs)

        self._axis.set_xlim(*self._xlim)
        self._axis.set_ylim(*self._ylim)


def graph_class_for_type(t : GraphType) -> type[Graph]:  # pylint: disable=too-many-return-statements
    """Return the Graph implementation for the given graph type.

    Raises:
      ValueError when given type isn't implemented.
    """
    match t:
        case GraphType.LINE:
            return GraphLine
        case GraphType.SPECTRUM:
            return GraphSpectrum
        case GraphType.CIE1931:
            return GraphCIE1931
        case GraphType.CIE1960UCS:
            return GraphCIE1960UCS
        case GraphType.CIE1976UCS:
            return GraphCIE1976UCS
        case GraphType.TM30:
            return GraphTM3018
        #case GraphType.OVERLAY:  # FIXME: Missing
        case _:
            # FIXME: throw error when fully implemented
            #raise ValueError(f"Unsupported graph type: {t!r}")
            return GraphLine
