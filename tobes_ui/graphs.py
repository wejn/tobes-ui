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

from matplotlib.path import Path
from matplotlib.patches import PathPatch

from .rainbow import get_rainbow_for_range
from .types import GraphType

class Graph(ABC):
    """Common ancestor for graphs."""

    @abstractmethod
    def update(self, spectrum):
        """Update the graph & redraw."""

    @abstractmethod
    def redraw(self):
        """Redraw the graph."""

    @abstractmethod
    def destroy(self):
        """Clean-up on the way out."""

    def _graph_title(self, spectrum, spd):
        """Return title for the graph given spectrum and spd."""
        if spectrum is not None and spectrum.name:
            return f'{spectrum.name} ({spd.name})'
        return spd.name


class GraphLine(Graph):
    """Line graph, the most basic of them all."""
    def __init__(self, canvas, axis, spectrum=None):
        self._canvas = canvas
        self._fig = canvas.figure
        self._axis = axis if axis is not None else self._fig.axes[0]

        self._line, = self._axis.plot([380, 780], [0, 0], 'b-', linewidth=1)
        self._axis.set_ylim(bottom=0, top=1000*1.02)
        self._axis.set_xlabel('Wavelength $\\lambda$ (nm)')
        self._axis.set_ylabel('Counts')
        self._axis.set_title('Spectral Data')
        self._axis.grid(True, alpha=0.3)
        self._axis.set_aspect('auto')

        self.update(spectrum)

    def update(self, spectrum):
        """Update the graph & redraw."""
        if spectrum is None:
            return

        spd = spectrum.to_spectral_distribution()

        self._line.set_data(list(spd.wavelengths), list(spd.values))
        self._axis.set_ylabel(spectrum.y_axis)
        self._axis.set_title(self._graph_title(spectrum, spd))

        # FIXME: update X / Y limits
        self._axis.set_xlim(spd.wavelengths[0], spd.wavelengths[-1])  # FIXME
        self._axis.set_ylim(bottom=0, top=max(spd.values)*1.02)  # FIXME

        self.redraw()

    def redraw(self):
        """Redraw the graph."""
        self._canvas.draw_idle()

    def destroy(self):
        """Clean-up on the way out."""

class GraphSpectrum(Graph):
    """Spectrum graph, the pretty rainbow."""

    Y_MARGIN = 1.05 # 5% above ymax

    def __init__(self, canvas, axis, spectrum=None):
        self._canvas = canvas
        self._fig = canvas.figure
        self._axis = axis if axis is not None else self._fig.axes[0]

        self._range = None
        self._y_max = 1000 # YOLO

        self._im = self._axis.imshow(
                [[0,0,0],[0,0,0]],
                aspect='auto',
                extent=[
                    380, 780,
                    0, self._y_max * self.Y_MARGIN],
                origin='lower',
                zorder=0)

        self._patch = PathPatch(
                Path([(380,0), (780,0)]),
                transform=self._axis.transData,
                facecolor='none',
                edgecolor='none')

        self._axis.add_patch(self._patch)
        self._im.set_clip_path(self._patch)

        self._line, = self._axis.plot([380, 780], [0, 0], 'k-', linewidth=1)

        self._axis.set_ylim(bottom=0, top=self._y_max*self.Y_MARGIN)
        self._axis.set_xlabel('Wavelength $\\lambda$ (nm)')
        self._axis.set_ylabel('Counts')
        self._axis.set_title('Spectral Data')
        self._axis.grid(True, alpha=0.3)

        self.update(spectrum)

    def update(self, spectrum):
        """Update the graph & redraw."""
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
            y_max * 1.05])

        self._axis.set_ylabel(spectrum.y_axis)
        self._axis.set_title(self._graph_title(spectrum, spd))

        # FIXME: update X / Y limits
        self._axis.set_xlim(spd.wavelengths[0], spd.wavelengths[-1])  # FIXME
        self._axis.set_ylim(bottom=0, top=max(spd.values)*1.02)  # FIXME

        self.redraw()

    def redraw(self):
        """Redraw the graph."""
        self._canvas.draw_idle()

    def destroy(self):
        """Clean-up on the way out."""

def graph_class_for_type(t : GraphType) -> type[Graph]:
    """Return the Graph implementation for the given graph type.

    Raises:
      ValueError when given type isn't implemented.
    """
    match t:
        case GraphType.LINE:
            return GraphLine
        case GraphType.SPECTRUM:
            return GraphSpectrum
        case _:
            # FIXME: throw error when fully implemented
            #raise ValueError(f"Unsupported graph type: {t!r}")
            return GraphLine
