"""Graphs plotted for the new plot.

V1:

It's actually a combination of a graph and graph options frame contents.

Lifecycle:
- On graph activation both graph and options frame is created.
  - If there was already spectrum, it is passed in. Otherwise None.
  - If there were already options, they're passed in. Otherwise none.
- On graph deactivation both graph and options frame are destroyed.
  - Graph children are simply removed from the canvas
  - Options frame is prior deactivation forgotten, and it's responsibility of this class to destroy.
  - Options should be serialized and returned.

- Q: transmission of signals from Options pane to the graph?
- Q: coordination with cursor, zoom control, X/Y limits, etc?

------------------------

V2:

Just a graph class that configures given Canvas.

Options come later.

Deactivation just purges the elements (self.axes.clear()) and is done by new plot.

"""

from abc import ABC, abstractmethod
import warnings

import colour
from colour.colorimetry import sd_to_XYZ
from colour.models import (XYZ_to_xy, xy_to_Luv_uv, xy_to_UCS_uv)
from colour.plotting import (
    plot_planckian_locus_in_chromaticity_diagram_CIE1931,
    plot_planckian_locus_in_chromaticity_diagram_CIE1960UCS,
    plot_planckian_locus_in_chromaticity_diagram_CIE1976UCS,
)
from colour.plotting.tm3018.components import (
    plot_colour_vector_graphic
)
from colour.quality import colour_fidelity_index_ANSIIESTM3018
from matplotlib.path import Path
from matplotlib.patches import PathPatch

from .common import ColourBug1426Workaround
from .rainbow import get_rainbow_for_range
from .types import GraphType

class Graph(ABC):
    """Common ancestor for graphs."""

    def __init__(self, canvas, spectrum=None, additional_items=None):
        self._canvas = canvas
        self._fig = canvas.figure
        self._axis = self._fig.axes[0]
        self._zoomable = True  # Default
        self._xlim = None  # Default (boom)
        self._ylim = None  # Default (boom)

    @abstractmethod
    def update(self, spectrum, additional_items):
        """Update the graph, but do not redraw."""

    def redraw(self):
        """Redraw the graph."""
        if self._canvas is not None:
            self._canvas.draw_idle()

    @abstractmethod
    def destroy(self):
        """Clean-up on the way out."""

    @property
    def zoomable(self):
        """Is the graph zoomable?"""
        return self._zoomable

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


class GraphLine(Graph):
    """Line graph, the most basic of them all."""

    Y_MARGIN = 1.05 # 5% above ymax

    def __init__(self, canvas, spectrum=None, additional_items=None):
        super().__init__(canvas, spectrum, additional_items)

        self._xlim = (380, 780)
        self._ylim = (0, 1020)

        self._line, = self._axis.plot([380, 780], [0, 0], 'b-', linewidth=1)
        self._axis.set_xlim(*self._xlim)
        self._axis.set_ylim(*self._ylim)
        self._axis.set_xlabel('Wavelength $\\lambda$ (nm)')
        self._axis.set_ylabel('Counts')
        self._axis.set_title('Spectral Data')
        self._axis.grid(True, alpha=0.3)
        self._axis.set_aspect('auto')

        self.update(spectrum, additional_items)

    def update(self, spectrum, additional_items):
        """Update the graph, but do not redraw."""
        if spectrum is None:
            return

        spd = spectrum.to_spectral_distribution()

        self._line.set_data(list(spd.wavelengths), list(spd.values))
        self._axis.set_ylabel(spectrum.y_axis)
        self._axis.set_title(spectrum.graph_title())

        self._xlim = (spd.wavelengths[0], spd.wavelengths[-1])
        self._ylim = (0, spd.values.max() * self.Y_MARGIN)

    def destroy(self):
        """Clean-up on the way out."""


class GraphSpectrum(Graph):
    """Spectrum graph, the pretty rainbow."""

    Y_MARGIN = 1.05 # 5% above ymax

    def __init__(self, canvas, spectrum=None, additional_items=None):
        super().__init__(canvas, spectrum, additional_items)

        self._range = None
        self._y_max = 1000 # YOLO

        self._xlim = (380, 780)
        self._ylim = (0, self._y_max * self.Y_MARGIN)

        self._im = self._axis.imshow(
                [[0,0,0],[0,0,0]],
                aspect='auto',
                extent=[
                    *self._xlim,
                    *self._ylim,
                ],
                origin='lower',
                zorder=0)

        self._patch = PathPatch(
                Path([(self._xlim[0], 0), (self._xlim[1], 0)]),
                transform=self._axis.transData,
                facecolor='none',
                edgecolor='none')

        self._axis.add_patch(self._patch)
        self._im.set_clip_path(self._patch)

        self._line, = self._axis.plot(self._xlim, [0, 0], 'k-', linewidth=1)

        self._axis.set_xlim(*self._xlim)
        self._axis.set_ylim(*self._ylim)
        self._axis.set_xlabel('Wavelength $\\lambda$ (nm)')
        self._axis.set_ylabel('Counts')
        self._axis.set_title('Spectral Data')
        self._axis.grid(True, alpha=0.3)

        self.update(spectrum, additional_items)

    def update(self, spectrum, additional_items):
        """Update the graph, but do not redraw."""
        if spectrum is None:
            return

        spd = spectrum.to_spectral_distribution()

        if self._range is None or self._range != spectrum.wavelength_range:
            self._range = spectrum.wavelength_range
            rainbow = get_rainbow_for_range(self._range.start, self._range.stop)
            self._im.set_data(rainbow)

        self._line.set_data(list(spd.wavelengths), list(spd.values))

        verts = [(spd.wavelengths[0], 0)]
        verts.extend(zip(spd.wavelengths, spd.values))
        verts.append((spd.wavelengths[-1], 0))
        verts.append((spd.wavelengths[0], 0))

        self._patch.set_path(Path(verts))

        y_max = spd.values.max()
        self._im.set_extent([
            self._range.start,
            self._range.stop,
            0,
            y_max * self.Y_MARGIN])

        self._axis.set_ylabel(spectrum.y_axis)
        self._axis.set_title(spectrum.graph_title())

        self._xlim = (spd.wavelengths[0], spd.wavelengths[-1])
        self._ylim = (0, y_max * self.Y_MARGIN)

    def destroy(self):
        """Clean-up on the way out."""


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

    def __init__(self, canvas, spectrum=None, additional_items=None):
        super().__init__(canvas, spectrum, additional_items)
        self._zoomable = False  # NOT zoomable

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


    def update(self, spectrum, additional_items):
        """Update the graph, but do not redraw."""

        if spectrum is not None:
            spd = spectrum.to_spectral_distribution()
            xy_point = XYZ_to_xy(sd_to_XYZ(spd))
            point = type(self).XY_TO_TGT(xy_point)  # pylint: disable=no-member

            if self._point is not None:
                self._point.set_data([point[0]], [point[1]])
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

    def destroy(self):
        """Clean-up on the way out."""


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

    def __init__(self, canvas, spectrum=None, additional_items=None):
        super().__init__(canvas, spectrum, additional_items)
        self._zoomable = False

        self._kwargs = {
                'annotate_kwargs': {'annotate':False},
                'transparent_background': False,
                'show': False,
                'axes': self._axis,
                'figure': self._fig,
                'tight_layout': False,
        }

        # TM30 on a crappy spectrum...
        warnings.filterwarnings('ignore', 'Mean of empty slice .*')
        warnings.filterwarnings('ignore', 'Correlated colour temperature must be in domain.*')

        self._axis.axis('off')
        self._axis.set_aspect('auto')

        self._xlim = (-1.5, 1.5)
        self._ylim = (-1.5, 1.5)

        self.update(spectrum, additional_items)

    def update(self, spectrum, additional_items):
        """Update the graph, but do not redraw."""
        if spectrum is None:
            return

        spd = spectrum.to_spectral_distribution()
        xy_point = XYZ_to_xy(sd_to_XYZ(spd))

        # FIXME: Can we do all this without full redraw (expensive)?

        with ColourBug1426Workaround():
            cct = colour.temperature.xy_to_CCT(xy_point, method='daylight')
            spec = colour_fidelity_index_ANSIIESTM3018(spd)

            self._axis.clear()
            if cct < 1000 or cct > 10000 or spec < 50:
                self._axis.axis('off')
                self._axis.text(
                        0.5, 0.5,
                        f'$R_f$={spec:.2f} (need $\\geq 50$), CCT={cct:.0f} (need 1-10K)',
                        ha='center', va='center', fontsize=16, color='red',
                        bbox={"facecolor": 'white', "alpha": 0.9, "pad": 20})
            else:
                self._axis.set_title(spectrum.graph_title())
                spec_full = colour_fidelity_index_ANSIIESTM3018(spd, True)
                plot_colour_vector_graphic(spec_full, **self._kwargs)

    def destroy(self):
        """Clean-up on the way out."""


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
