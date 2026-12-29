"""Interactive Matplotlib cursor, readout formatting, and blit management."""

from dataclasses import dataclass
import math

from matplotlib.lines import Line2D
import numpy as np

from .cursor_layout import place_annotation_in_axes
from .spectrometer import SpectrumSeries


@dataclass(frozen=True)
class CursorReadout:
    """Data-coordinate readout rendered by an interactive graph cursor."""

    x: float
    y: float | None
    text: str
    show_dot: bool = True
    show_vline: bool = False
    show_hline: bool = False
    monospace: bool = False


def format_cursor_value(val: float) -> str:
    """Format a finite spectral intensity value for interactive cursor readouts."""
    return f'{val:.4f}' if val == 0.0 or abs(val) >= 1e-3 else f'{val:.3e}'


def format_cursor_wavelength(wl: float, *, raw: bool = False) -> str:
    """Format a wavelength in nm (two decimals in raw mode, one decimal otherwise)."""
    return f'{wl:.2f} nm' if raw else f'{wl:.1f} nm'


def nearest_series_point(
    series: SpectrumSeries | None, x_pos: float
) -> tuple[float, float] | None:
    """Snap x_pos to the nearest finite point in series, returning (wl, val) or None."""
    if series is None or series.empty or not math.isfinite(x_pos):
        return None
    wls = series.wavelengths
    vals = series.values
    if x_pos < wls[0] or x_pos > wls[-1]:
        return None
    idx = int(np.searchsorted(wls, x_pos))
    if idx <= 0:
        best = 0
    elif idx >= wls.size:
        best = wls.size - 1
    elif x_pos - wls[idx - 1] <= wls[idx] - x_pos:
        best = idx - 1
    else:
        best = idx
    val = float(vals[best])
    if not math.isfinite(val):
        return None
    return (float(wls[best]), val)


def _canvas_supports_blit(canvas) -> bool:
    """Return True if canvas exposes Matplotlib blitting and event hooks."""
    return canvas is not None and all(
        hasattr(canvas, attr)
        for attr in (
            'mpl_connect',
            'mpl_disconnect',
            'copy_from_bbox',
            'restore_region',
            'blit',
            'get_width_height',
        )
    )


def _canvas_physical_size(canvas) -> tuple[int, int]:
    """Return canvas size in physical pixels when supported by Matplotlib."""
    try:
        return canvas.get_width_height(physical=True)
    except TypeError:
        return canvas.get_width_height()


class GraphCursor:  # pylint: disable=too-many-instance-attributes
    """Lazy Matplotlib artist manager for interactive cursor dot, crosshair, and annotation."""

    def __init__(self, axis, canvas=None):
        self._axis = axis
        self._canvas = (
            canvas if canvas is not None else getattr(axis.figure, 'canvas', None)
        )
        self._blit_enabled = _canvas_supports_blit(self._canvas)
        self._bg = None
        self._bg_size: tuple[int, int] | None = None
        self._canvas_cids: list[int] = []
        self._axis_cids: list[int] = []
        self._dot = None
        self._vline = None
        self._hline = None
        self._annot = None
        self._last_readout: CursorReadout | None = None
        self._last_log_y: bool = False
        self._preferred_side: tuple[int, int] | None = None
        self.visible = False
        self.hover_x: float | None = None
        self.state_token = None
        if self._blit_enabled:
            self._canvas_cids.append(
                self._canvas.mpl_connect('draw_event', self._on_draw)
            )
            self._canvas_cids.append(
                self._canvas.mpl_connect('resize_event', self._on_invalidate)
            )
            self._axis_cids.append(
                self._axis.callbacks.connect('xlim_changed', self._on_invalidate)
            )
            self._axis_cids.append(
                self._axis.callbacks.connect('ylim_changed', self._on_invalidate)
            )

    def invalidate_background(self) -> None:
        """Drop any cached clean-background snapshot."""
        self._bg = None
        self._bg_size = None

    def _on_invalidate(self, _event=None) -> None:
        self.invalidate_background()

    def _draw_artists(self) -> None:
        for artist in (self._vline, self._hline, self._dot, self._annot):
            if artist is not None and artist.get_visible():
                self._axis.draw_artist(artist)

    def _on_draw(self, event) -> None:
        renderer = getattr(event, 'renderer', None)
        if renderer is None or not hasattr(renderer, 'width'):
            self.invalidate_background()
            return
        size = (int(renderer.width), int(renderer.height))
        tkphoto = getattr(self._canvas, '_tkphoto', None)
        if tkphoto is not None and (
            abs(tkphoto.width() - size[0]) > 1 or abs(tkphoto.height() - size[1]) > 1
        ):
            return
        self._bg = self._canvas.copy_from_bbox(self._axis.figure.bbox)
        self._bg_size = size
        if self.visible:
            if self._last_readout is not None and self._annot is not None:
                y0, y1 = self._axis.get_ylim()
                anchor_y = (
                    self._last_readout.y
                    if self._last_readout.y is not None
                    else min(y0, y1)
                )
                self._position_annotation(
                    self._last_readout,
                    anchor_y,
                    log_y=self._last_log_y,
                    renderer=renderer,
                )
            self._draw_artists()

    def blit(self) -> bool:
        """Blit cursor artists over the cached background; return False to fall back."""
        if not self._blit_enabled or self._bg is None:
            return False
        if getattr(self._canvas, '_idle_draw_id', None) is not None:
            return False
        renderer = getattr(self._canvas, 'renderer', None)
        if renderer is None or not hasattr(renderer, 'width'):
            self.invalidate_background()
            return False
        size = (int(renderer.width), int(renderer.height))
        if size != self._bg_size or _canvas_physical_size(self._canvas) != self._bg_size:
            self.invalidate_background()
            return False
        self._canvas.restore_region(self._bg)
        if self.visible:
            self._draw_artists()
        self._canvas.blit(self._axis.figure.bbox)
        return True

    def _ensure_artists(
        self, *, need_dot: bool, need_vline: bool, need_hline: bool
    ) -> None:
        animated = self._blit_enabled
        if need_dot and self._dot is None:
            dot = Line2D(
                [], [],
                marker='o',
                markersize=6,
                markerfacecolor='black',
                markeredgecolor='white',
                markeredgewidth=1.5,
                linestyle='none',
                zorder=19,
                visible=False,
                animated=animated,
                label='_nolegend_',
            )
            self._axis.add_line(dot)
            self._dot = dot
        if self._annot is None:
            self._annot = self._axis.annotate(
                '',
                xy=(0, 0),
                xytext=(12, 12),
                textcoords='offset points',
                ha='left',
                va='bottom',
                multialignment='left',
                zorder=20,
                clip_on=True,
                bbox={'boxstyle': 'round', 'fc': 'white', 'alpha': 0.92},
                visible=False,
                animated=animated,
            )
            self._annot.set_clip_box(self._axis.bbox)
        if need_vline and self._vline is None:
            self._vline = self._axis.axvline(
                0.0,
                color='k',
                linestyle='--',
                linewidth=0.8,
                alpha=0.5,
                zorder=18,
                visible=False,
                animated=animated,
                label='_nolegend_',
            )
        if need_hline and self._hline is None:
            self._hline = self._axis.axhline(
                0.0,
                color='k',
                linestyle='--',
                linewidth=0.8,
                alpha=0.5,
                zorder=18,
                visible=False,
                animated=animated,
                label='_nolegend_',
            )

    def _is_above_midpoint(self, y: float, y0: float, y1: float, *, log_y: bool) -> bool:
        if log_y:
            y_tr = self._axis.yaxis.get_transform()
            s0, s1, sy = (float(y_tr.transform(v)) for v in (y0, y1, y))
            if math.isfinite(s0) and math.isfinite(s1) and math.isfinite(sy):
                return sy > 0.5 * (s0 + s1)
            if y0 > 0 and y1 > 0:
                return y > math.sqrt(y0 * y1)
        return y > 0.5 * (y0 + y1)

    def _quadrant(self, x: float, y: float, *, log_y: bool) -> tuple[int, int, str, str]:
        x0, x1 = self._axis.get_xlim()
        y0, y1 = self._axis.get_ylim()
        ha, dx = ('right', -12) if x > 0.5 * (x0 + x1) else ('left', 12)
        va, dy = ('top', -12) if self._is_above_midpoint(y, y0, y1, log_y=log_y) else ('bottom', 12)
        return dx, dy, ha, va

    def _position_annotation(
        self,
        readout: CursorReadout,
        anchor_y: float,
        *,
        log_y: bool,
        renderer=None,
    ) -> None:
        side = place_annotation_in_axes(
            self._axis,
            self._annot,
            (readout.x, anchor_y),
            canvas=self._canvas,
            renderer=renderer,
            avoid_vline=readout.show_vline,
            avoid_hline=readout.show_hline,
            preferred_side=self._preferred_side,
        )
        if side is not None:
            self._preferred_side = side
            return

        dx, dy, ha, va = self._quadrant(readout.x, anchor_y, log_y=log_y)
        self._annot.xy = (readout.x, anchor_y)
        self._annot.set_position((dx, dy))
        self._annot.set_ha(ha)
        self._annot.set_va(va)
        self._annot.set_multialignment('left')

    def show(self, readout: CursorReadout, *, log_y: bool = False) -> bool:
        """Show/update cursor artists for readout; return True if anything changed."""
        y0, y1 = self._axis.get_ylim()
        anchor_y = readout.y if readout.y is not None else min(y0, y1)
        ax_bounds = tuple(round(v, 1) for v in self._axis.bbox.bounds)
        y_scale = (
            self._axis.get_yscale(),
            getattr(self._axis.yaxis.get_transform(), 'linthresh', None),
        )
        state = (readout, anchor_y, self._axis.get_xlim(), (y0, y1), y_scale, ax_bounds)
        if self.visible and state == self.state_token:
            return False

        self._ensure_artists(
            need_dot=readout.show_dot,
            need_vline=readout.show_vline,
            need_hline=readout.show_hline,
        )
        if self._dot is not None:
            if readout.show_dot and readout.y is not None:
                self._dot.set_data([readout.x], [readout.y])
                self._dot.set_visible(True)
            else:
                self._dot.set_data([], [])
                self._dot.set_visible(False)

        if self._vline is not None:
            if readout.show_vline:
                self._vline.set_xdata([readout.x, readout.x])
                self._vline.set_visible(True)
            else:
                self._vline.set_visible(False)

        if self._hline is not None:
            if readout.show_hline and readout.y is not None:
                self._hline.set_ydata([readout.y, readout.y])
                self._hline.set_visible(True)
            else:
                self._hline.set_visible(False)

        self._annot.set_text(readout.text)
        self._annot.set_fontfamily('monospace' if readout.monospace else 'sans-serif')
        self._position_annotation(readout, anchor_y, log_y=log_y)
        self._annot.set_visible(True)

        self._last_readout = readout
        self._last_log_y = log_y
        self.visible = True
        self.state_token = state
        return True

    def hide(self, *, clear_hover: bool = True) -> bool:
        """Hide cursor artists; return True if cursor was previously visible."""
        if clear_hover:
            self.hover_x = None
        self.state_token = None
        self._last_readout = None
        self._preferred_side = None
        if not self.visible:
            return False
        for artist in (self._dot, self._vline, self._hline, self._annot):
            if artist is not None:
                artist.set_visible(False)
        self.visible = False
        return True

    def destroy(self) -> None:
        """Disconnect listeners, remove created cursor artists, and reset state."""
        for cid in self._canvas_cids:
            try:
                self._canvas.mpl_disconnect(cid)
            except (ValueError, RuntimeError):
                pass
        self._canvas_cids.clear()
        for cid in self._axis_cids:
            try:
                self._axis.callbacks.disconnect(cid)
            except (ValueError, KeyError, RuntimeError):
                pass
        self._axis_cids.clear()
        self.invalidate_background()
        for attr in ('_dot', '_vline', '_hline', '_annot'):
            artist = getattr(self, attr)
            if artist is not None:
                try:
                    artist.remove()
                except (ValueError, NotImplementedError):
                    pass
                setattr(self, attr, None)
        self.visible = False
        self.hover_x = None
        self.state_token = None
        self._last_readout = None
        self._last_log_y = False
        self._preferred_side = None
