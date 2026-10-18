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

class GraphLine:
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

    def _graph_title(self, spectrum, spd):
        if spectrum is not None and spectrum.name:
            return f'{spectrum.name} ({spd.name})'
        return spd.name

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
