"""Base classes and shared utilities for spectral and colorimetry graphs."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
import copy
from dataclasses import dataclass
import math

from matplotlib.lines import Line2D
import numpy as np

from .controls.axis_control import AxisControl
from .controls.display import DisplayControl
from .controls.overlays import OverlaysControl
from .cursor_layout import place_annotation_in_axes
from .graph_options import OptionSpec
from .reference_overlays import ReferenceOverlayLayer
from .spectrometer import SpectrumSeries


@dataclass(frozen=True)
class OptionApplyResult:
    """Structured result returned by Graph.apply_options describing UI side effects."""

    redraw: bool = False
    xlim_changed: bool = False
    reset_zoom: bool = False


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
        if tkphoto is not None and (tkphoto.width(), tkphoto.height()) != size:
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
        if size != self._bg_size or self._canvas.get_width_height() != self._bg_size:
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

    def _quadrant(self, x: float, y: float, *, log_y: bool) -> tuple[int, int, str, str]:
        x0, x1 = self._axis.get_xlim()
        y0, y1 = self._axis.get_ylim()
        x_mid = 0.5 * (x0 + x1)
        ha, dx = ('right', -12) if x > x_mid else ('left', 12)
        y_mid = (
            math.sqrt(y0 * y1) if (log_y and y0 > 0 and y1 > 0) else 0.5 * (y0 + y1)
        )
        va, dy = ('top', -12) if y > y_mid else ('bottom', 12)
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
        state = (readout, anchor_y, self._axis.get_xlim(), (y0, y1), ax_bounds)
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


def extract_spectrum(item):
    """Return the underlying Spectrum from a CapturedSpectrum or raw Spectrum."""
    return getattr(item, 'spectrum', item)


def item_key(item):
    """Return a stable key for a CapturedSpectrum or raw Spectrum."""
    return item.uid if hasattr(item, 'uid') else ('raw', id(item))


def _spectrum_bounds(spectrum, *, raw: bool = False):
    """Return cached SpectrumBounds for spectrum, or None if empty."""
    if spectrum is None:
        return None
    return spectrum.bounds(raw=raw)


class Graph(ABC):  # pylint: disable=too-many-instance-attributes
    """Common ancestor for graphs."""

    OPTION_PANELS: tuple[OptionSpec, ...] = ()
    ZOOMABLE: bool = False

    def __init__(  # pylint: disable=too-many-arguments,unused-argument
        self,
        canvas,
        spectrum=None,
        additional_items=None,
        options=None,
        *,
        current_item=None,
        reference=None,
        app_settings=None,
    ):
        self._canvas = canvas
        self._fig = canvas.figure
        self._axis = self._fig.axes[0]
        self._xlim = None  # Default (boom)
        self._ylim = None  # Default (boom)
        self._last_data = (None, [])
        self._current_item = None
        self._reference = None
        self._cursor: GraphCursor | None = None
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

    def _primary_key(self, spectrum):
        """Return pool key for current item or raw primary spectrum."""
        if self._current_item is not None:
            return item_key(self._current_item)
        return ('raw', id(spectrum))

    def update(
        self,
        spectrum,
        additional_items=None,
        *,
        current_item=None,
        reference=None,
    ):
        """Cache latest data, invalidate cursor background, and update without redrawing."""
        if self._cursor is not None:
            self._cursor.invalidate_background()
        if current_item is None and hasattr(spectrum, 'uid'):
            current_item = spectrum
            spectrum = spectrum.spectrum
        items = list(additional_items) if additional_items else []
        self._last_data = (spectrum, items)
        self._current_item = current_item
        self._reference = reference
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

    def on_motion(self, event) -> bool:
        """Handle pointer motion event; return True if canvas needs redraw."""
        del event
        return False

    def on_leave(self, event=None) -> bool:
        """Handle pointer axes-leave event; return True if canvas needs redraw."""
        del event
        return False

    def apply_options(self, key: str, options: dict) -> OptionApplyResult:
        """Store updated option values for key and describe required UI updates."""
        self._options[key] = copy.deepcopy(dict(options))
        return OptionApplyResult()

    def apply_app_settings(self, settings) -> bool:  # pylint: disable=unused-argument
        """Apply relevant AppSettings changes; return True if graph needs redraw."""
        return False

    def redraw(self):
        """Invalidate cached cursor background and queue a full canvas redraw."""
        if self._cursor is not None:
            self._cursor.invalidate_background()
        if self._canvas is not None:
            self._canvas.draw_idle()

    def redraw_cursor(self):
        """Blit interactive cursor over cached background, falling back to full redraw."""
        if self._cursor is not None and self._cursor.blit():
            return
        self.redraw()

    def destroy(self):
        """Clean-up on the way out."""
        for extra_ax in list(self._fig.axes[1:]):
            extra_ax.remove()
        self._axis.clear()
        self._axis.set_yscale('linear')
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


def build_y_axis_option_spec(*, show_log: bool = False) -> OptionSpec:
    """Build a shared Y-Axis OptionSpec with optional logarithmic scale toggle."""
    kwargs: dict[str, object] = {
        'absolute_limits': (-1e6, 1e9),
        'spinbox_width': 7,
    }
    managed = {'mode', 'min', 'max'}
    default: dict[str, object] = {
        'mode': AxisControl.DEFAULT_MODE,
        'min': 0.0,
        'max': 65535.0,
    }
    if show_log:
        kwargs['show_log'] = True
        managed.add('scale')
        default['scale'] = AxisControl.DEFAULT_SCALE
    return OptionSpec(
        key='y_axis',
        control_cls=AxisControl,
        title='Y-Axis',
        kwargs=kwargs,
        lim_fetcher='ylim',
        shared=True,
        managed_keys=frozenset(managed),
        default=default,
    )


def build_display_option_spec(
    *,
    show_raw_data_toggle: bool = True,
    show_legend_toggle: bool = False,
    show_shadows_toggle: bool = False,
) -> OptionSpec:
    """Build a shared DisplayControl OptionSpec with scoped managed_keys."""
    kwargs: dict[str, bool] = {}
    managed: set[str] = set()
    default: dict[str, bool] = {}
    if show_raw_data_toggle:
        managed.add('raw_data')
        default['raw_data'] = DisplayControl.INITIAL_RAW_DATA
    else:
        kwargs['show_raw_data_toggle'] = False
    if show_legend_toggle:
        kwargs['show_legend_toggle'] = True
        managed.add('show_legend')
        default['show_legend'] = DisplayControl.INITIAL_SHOW_LEGEND
    if show_shadows_toggle:
        kwargs['show_shadows_toggle'] = True
        managed.add('show_shadows')
        default['show_shadows'] = DisplayControl.INITIAL_SHOW_SHADOWS
    return OptionSpec(
        key='display',
        control_cls=DisplayControl,
        title='Display',
        kwargs=kwargs,
        shared=True,
        managed_keys=frozenset(managed),
        default=default,
    )


def build_overlays_option_spec(*, show_bands_toggle: bool = True) -> OptionSpec:
    """Build a shared OverlaysControl OptionSpec with scoped managed_keys."""
    kwargs: dict[str, bool] = {}
    managed = {'photopic', 'scotopic', 'melanopic', 'blackbody', 'blackbody_temp'}
    default = {
        'photopic': False,
        'scotopic': False,
        'melanopic': False,
        'blackbody': False,
        'blackbody_temp': OverlaysControl.DEFAULT_BLACKBODY_TEMP,
    }
    if show_bands_toggle:
        managed.add('spectrum_bands')
        default['spectrum_bands'] = False
    else:
        kwargs['show_bands_toggle'] = False
    return OptionSpec(
        key='overlays',
        control_cls=OverlaysControl,
        title='Overlays',
        kwargs=kwargs,
        shared=True,
        managed_keys=frozenset(managed),
        default=default,
    )


class XYGraph(Graph, ABC):
    """Base class for wavelength vs. intensity X/Y spectral graphs."""

    ZOOMABLE = True
    SUPPORTS_LOG_Y: bool = False
    SUPPORTS_SPECTRUM_BANDS: bool = True
    Y_MARGIN = 1.05  # 5% margin past Y extremes
    DEFAULT_XLIM = (380, 780)
    DEFAULT_YLIM = (0.0, 1020.0)
    DEFAULT_LOG_YLIM = (1.0, 1020.0)
    LOG_EMPTY_YLIM = (1e-3, 1.0)
    LOG_MIN_FALLBACK = 1e-3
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
        build_y_axis_option_spec(show_log=False),
        build_display_option_spec(),
        build_overlays_option_spec(),
    )

    @classmethod
    def make_option_panels(  # pylint: disable=too-many-arguments
        cls,
        *extra_specs: OptionSpec,
        show_log_y: bool = False,
        show_legend_toggle: bool = False,
        show_shadows_toggle: bool = False,
        show_bands_toggle: bool = True,
    ) -> tuple[OptionSpec, ...]:
        """Return (x_axis, y_axis, display, overlays, *extra_specs) OptionSpecs."""
        return (
            cls.OPTION_PANELS[0],
            build_y_axis_option_spec(show_log=show_log_y),
            build_display_option_spec(
                show_legend_toggle=show_legend_toggle,
                show_shadows_toggle=show_shadows_toggle,
            ),
            build_overlays_option_spec(show_bands_toggle=show_bands_toggle),
            *extra_specs,
        )

    def __init__(  # pylint: disable=too-many-arguments
        self, canvas, spectrum=None, additional_items=None, options=None,
        *, current_item=None, reference=None, app_settings=None,
    ):
        super().__init__(
            canvas, spectrum, additional_items, options=options,
            current_item=current_item, reference=reference, app_settings=app_settings)
        self._xlim = self.DEFAULT_XLIM
        self._ylim = self.DEFAULT_YLIM
        self._axis.set_xlabel('Wavelength $\\lambda$ (nm)')
        self._axis.set_ylabel(self.DEFAULT_YLABEL)
        self._axis.set_title(self.DEFAULT_TITLE)
        self._axis.grid(True, alpha=0.3)
        self._axis.set_aspect('auto')
        self._cursor = GraphCursor(self._axis, canvas=self._canvas)
        self._overlay_layer = ReferenceOverlayLayer(self._axis)
        self._sync_reference_overlays()

    @property
    def _use_raw(self) -> bool:
        """Whether this graph should render raw (uninterpolated) spectrum data."""
        return bool(self._options.get('display', {}).get('raw_data', False))

    @property
    def _log_y(self) -> bool:
        """Whether this graph currently renders with a logarithmic Y axis."""
        return (
            self.SUPPORTS_LOG_Y
            and self._options.get('y_axis', {}).get('scale') == 'log'
        )

    def on_motion(self, event) -> bool:
        """Snap cursor to nearest visible data point on hover; return True to redraw."""
        if event is None or event.inaxes is not self._axis or event.xdata is None:
            return self.on_leave(event)
        self._cursor.hover_x = float(event.xdata)
        return self._refresh_cursor()

    def on_leave(self, event=None) -> bool:
        """Hide cursor when pointer leaves axes; return True if visibility changed."""
        del event
        return self._cursor.hide(clear_hover=True)

    def _cursor_readout(self, x_pos: float) -> CursorReadout | None:
        """Build CursorReadout at x_pos for primary spectrum, or None if unavailable."""
        spectrum = self._last_data[0]
        if spectrum is None:
            return None
        pt = nearest_series_point(spectrum.series(raw=self._use_raw), x_pos)
        if pt is None:
            return None
        wl, val = pt
        dot_y = None if (self._log_y and val <= 0) else val
        return CursorReadout(
            x=wl,
            y=dot_y,
            text=f'λ: {wl:.1f} nm\nValue: {format_cursor_value(val)}',
        )

    def _refresh_cursor(self) -> bool:
        """Refresh active cursor readout if hovering; return True if canvas dirty."""
        if self._cursor.hover_x is None:
            return False
        readout = self._cursor_readout(self._cursor.hover_x)
        if readout is None:
            return self._cursor.hide(clear_hover=False)
        return self._cursor.show(readout, log_y=self._log_y)

    def _reset_xy_state(self):
        """Restore default labels, hide cursor, and recompute/apply axis limits."""
        self._cursor.hide(clear_hover=True)
        self._axis.set_ylabel(self.DEFAULT_YLABEL)
        self._axis.set_title(self.DEFAULT_TITLE)
        self._compute_axis_limits()
        self._apply_limits()

    def _reupdate_from_last_data(self):
        """Refresh artists from cached _last_data."""
        spectrum, additional_items = self._last_data
        if spectrum is None:
            self._clear()
        else:
            self._update(spectrum, additional_items)

    def _compute_axis_limits(self):
        """Compute intended X and Y axis limits from options and cached data."""
        spectrum, additional_items = self._last_data
        self._xlim = self._resolve_limit(
            self._options.get('x_axis', {}), 'x', spectrum, additional_items
        )
        self._ylim = self._resolve_limit(
            self._options.get('y_axis', {}), 'y', spectrum, additional_items
        )

    def _limit_bounds(self, axis, mode, spectrum, additional_items):
        """Return SpectrumBounds list used for automatic/global limit calculation."""
        del axis
        if mode == 'global':
            spectra = [spectrum, *(extract_spectrum(item) for item in additional_items)]
        else:
            spectra = [spectrum]
        raw = self._use_raw
        return [b for s in spectra if (b := _spectrum_bounds(s, raw=raw)) is not None]

    @classmethod
    def _resolve_fixed_limit(cls, lo, hi, default_lim, *, log_y: bool):
        if lo is None or hi is None or lo >= hi:
            return default_lim
        if log_y:
            if hi <= 0:
                return default_lim
            if lo <= 0:
                lo = max(1e-9, min(cls.LOG_MIN_FALLBACK, hi * 1e-3))
        return (lo, hi)

    def _resolve_limit(self, opt, axis, spectrum, additional_items):
        """Resolve (min, max) for 'x' or 'y' from option dict and spectra."""
        log_y = axis == 'y' and self._log_y
        default_lim = (
            self.DEFAULT_XLIM
            if axis == 'x'
            else (self.DEFAULT_LOG_YLIM if log_y else self.DEFAULT_YLIM)
        )
        mode = opt.get('mode', 'auto')

        if mode == 'fixed':
            return self._resolve_fixed_limit(
                opt.get('min'), opt.get('max'), default_lim, log_y=log_y
            )

        if mode == 'vis' and axis == 'x':
            return AxisControl.VISIBLE_SPECTRUM

        bounds = self._limit_bounds(axis, mode, spectrum, additional_items)
        if not bounds:
            return default_lim

        if axis == 'x':
            lo = min(b.x_min for b in bounds)
            hi = max(b.x_max for b in bounds)
            return (lo, hi) if lo < hi else (lo - 1, hi + 1)

        return self._y_limits_from_bounds(bounds, log_scale=log_y)

    @classmethod
    def _y_limits_from_bounds(cls, bounds, *, log_scale: bool = False):
        """Compute (min, max) Y limits from a non-empty list of SpectrumBounds."""
        if log_scale:
            pos_mins = [
                b.y_min_pos for b in bounds
                if b.y_min_pos is not None and b.y_min_pos > 0
            ]
            hi = max(b.y_max for b in bounds)
            if not pos_mins or hi <= 0:
                return cls.LOG_EMPTY_YLIM
            lo = min(pos_mins)
            if lo >= hi:
                return (lo / 10.0, hi * cls.Y_MARGIN)
            return (lo, hi * cls.Y_MARGIN)

        lo = min(b.y_min for b in bounds)
        hi = max(b.y_max for b in bounds)
        if lo >= 0:
            return (0.0, hi * cls.Y_MARGIN) if hi > 0 else (0.0, 1.0)
        if hi <= 0:
            return (lo * cls.Y_MARGIN, 0.0)
        return (lo * cls.Y_MARGIN, hi * cls.Y_MARGIN)

    def _apply_x_limit(self):
        """Apply current X limits to the matplotlib axis and refresh hover cursor."""
        self._axis.set_xlim(*self._xlim)
        self._sync_reference_overlays()
        self._refresh_cursor()

    def _apply_y_limit(self):
        """Apply current Y scale and limits to the matplotlib axis without warnings."""
        target_scale = 'log' if self._log_y else 'linear'
        current_scale = self._axis.get_yscale()
        if target_scale == 'log':
            if current_scale != 'log':
                self._axis.set_ylim(*self._ylim)
                self._axis.set_yscale('log', nonpositive='mask')
            self._axis.set_ylim(*self._ylim)
        else:
            if current_scale != 'linear':
                self._axis.set_yscale('linear')
            self._axis.set_ylim(*self._ylim)
        self._refresh_cursor()

    def _apply_limits(self):
        """Apply current X and Y limits to the matplotlib axis."""
        self._apply_x_limit()
        self._apply_y_limit()

    def _sync_reference_overlays(self) -> bool:
        """Synchronize artist-managed reference spectrum/photosensitivity overlays."""
        opts = self._options.get('overlays', {})
        raw_temp = opts.get('blackbody_temp', OverlaysControl.DEFAULT_BLACKBODY_TEMP)
        try:
            blackbody_temp = float(raw_temp)
        except (TypeError, ValueError):
            blackbody_temp = float(OverlaysControl.DEFAULT_BLACKBODY_TEMP)
        if not math.isfinite(blackbody_temp) or blackbody_temp <= 0.0:
            blackbody_temp = float(OverlaysControl.DEFAULT_BLACKBODY_TEMP)
        return self._overlay_layer.sync(
            spectrum_bands=(
                self.SUPPORTS_SPECTRUM_BANDS and bool(opts.get('spectrum_bands'))
            ),
            photopic=bool(opts.get('photopic')),
            scotopic=bool(opts.get('scotopic')),
            melanopic=bool(opts.get('melanopic')),
            blackbody=bool(opts.get('blackbody')),
            blackbody_temp=blackbody_temp,
            xlim=self._xlim,
        )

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
            self._reupdate_from_last_data()
            return OptionApplyResult(redraw=True, xlim_changed=True)
        if key == 'overlays':
            return OptionApplyResult(redraw=self._sync_reference_overlays())
        return OptionApplyResult()

    def destroy(self):
        """Remove overlay/cursor artists and destroy XY graph."""
        self._overlay_layer.clear()
        self._cursor.destroy()
        super().destroy()
