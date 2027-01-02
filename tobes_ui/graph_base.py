"""Base classes and shared utilities for spectral and colorimetry graphs."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
import copy
from dataclasses import dataclass
import math

import matplotlib as mpl
import matplotlib.scale as mscale
import numpy as np

from .app_settings import (
    DEFAULT_BLACKBODY_ALPHA,
    DEFAULT_BLACKBODY_COLOR,
    DEFAULT_BLACKBODY_STYLE,
    DEFAULT_BLACKBODY_WIDTH,
    DEFAULT_GRID_ALPHA,
    DEFAULT_GRID_COLOR,
    DEFAULT_GRID_STYLE,
    DEFAULT_GRID_WIDTH,
)
from .controls.axis_control import AxisControl
from .controls.display import DisplayControl
from .controls.overlays import OverlaysControl
from .cursor_layout import get_canvas_renderer
from .graph_cursor import (
    CursorReadout,
    CursorRow,
    GraphCursor,
    format_cursor_value,
    format_cursor_wavelength,
    nearest_series_point,
)
from .graph_options import (
    OptionSpec,
    build_display_option_spec,
    build_overlays_option_spec,
    build_x_axis_option_spec,
    build_y_axis_option_spec,
)
from .reference_overlays import CURVE_TOP_FRAC, ReferenceOverlayLayer
from .reference_scaling import subtract_dark_spectrum
from .spectrometer import Spectrum


__all__ = [
    'CursorReadout',
    'CursorRow',
    'Graph',
    'GraphCursor',
    'OptionApplyResult',
    'XYGraph',
    'build_display_option_spec',
    'build_overlays_option_spec',
    'build_x_axis_option_spec',
    'build_y_axis_option_spec',
    'extract_spectrum',
    'format_cursor_value',
    'format_cursor_wavelength',
    'item_key',
    'nearest_series_point',
]


@dataclass(frozen=True)
class OptionApplyResult:
    """Structured result returned by Graph.apply_options describing UI side effects."""

    redraw: bool = False
    xlim_changed: bool = False
    reset_zoom: bool = False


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


@dataclass(frozen=True)
class _EffectiveItem:
    """Duck-typed wrapper pairing an original item UID with a dark-subtracted Spectrum."""

    uid: int
    spectrum: Spectrum
    live: bool = False
    file_name: str | None = None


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
        dark=None,
        app_settings=None,
    ):
        self._canvas = canvas
        self._fig = canvas.figure
        self._axis = self._fig.axes[0]
        self._xlim = None  # Default (boom)
        self._ylim = None  # Default (boom)
        self._last_data = (None, [])
        self._raw_last_data = (None, [])
        self._current_item = None
        self._reference = None
        self._raw_reference = None
        self._dark = None
        self._dark_cache_spec: Spectrum | None = None
        self._dark_cache: dict[tuple[int, int], tuple[Spectrum, Spectrum]] = {}
        self._cursor: GraphCursor | None = None
        self._options = self._init_options(options)
        self._title_candidates: tuple[str, ...] = ()
        self._title_extra_lines: tuple[str, ...] = ()
        self._resize_cid = None
        if callable(getattr(canvas, 'mpl_connect', None)):
            self._resize_cid = canvas.mpl_connect('resize_event', self._on_resize)

    @property
    def _subtract_dark(self) -> bool:
        return bool(
            self._options.get('display', {}).get(
                'subtract_dark', DisplayControl.INITIAL_SUBTRACT_DARK
            )
        )

    @property
    def _dark_active(self) -> bool:
        """Whether dark subtraction is actively applied to the current spectrum."""
        raw_spec = self._raw_last_data[0]
        return bool(
            self._subtract_dark
            and self._dark is not None
            and raw_spec is not None
            and not self._is_dark_entry(raw_spec, self._primary_key(raw_spec))
        )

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

    def _is_dark_entry(self, spec: Spectrum | None, key) -> bool:
        """Return True if (spec, key) represents the designated Dark spectrum itself."""
        if self._dark is None:
            return False
        dark_spec = extract_spectrum(self._dark)
        dark_key = item_key(self._dark)
        return (spec is not None and spec is dark_spec) or key == dark_key

    def _apply_dark_to_spectrum(self, spec: Spectrum | None, key, dark_spec, dark_key):
        if spec is None or dark_spec is None or not self._subtract_dark:
            return spec
        if spec is dark_spec or (dark_key is not None and key == dark_key):
            return spec
        cache_key = (id(spec), id(dark_spec))
        cached = self._dark_cache.get(cache_key)
        if cached is not None and cached[0] is spec:
            return cached[1]
        subtracted = subtract_dark_spectrum(spec, dark_spec)
        self._dark_cache[cache_key] = (spec, subtracted)
        return subtracted

    def _apply_dark_to_item(self, item, dark_spec, dark_key):
        if item is None:
            return None
        if isinstance(item, Spectrum):
            return self._apply_dark_to_spectrum(item, ('raw', id(item)), dark_spec, dark_key)
        orig = extract_spectrum(item)
        eff = self._apply_dark_to_spectrum(orig, item_key(item), dark_spec, dark_key)
        if eff is orig:
            return item
        return _EffectiveItem(
            uid=item.uid,
            spectrum=eff,
            live=bool(getattr(item, 'live', False)),
            file_name=getattr(item, 'file_name', None),
        )

    def _refresh_effective_data(self) -> None:
        raw_spectrum, raw_items = self._raw_last_data
        dark_spec = extract_spectrum(self._dark) if self._dark is not None else None
        dark_key = item_key(self._dark) if self._dark is not None else None
        if dark_spec is not self._dark_cache_spec:
            self._dark_cache.clear()
            self._dark_cache_spec = dark_spec
        eff_spectrum = self._apply_dark_to_spectrum(
            raw_spectrum, self._primary_key(raw_spectrum), dark_spec, dark_key
        )
        eff_items = [
            self._apply_dark_to_item(item, dark_spec, dark_key) for item in raw_items
        ]
        self._last_data = (eff_spectrum, eff_items)
        self._reference = self._apply_dark_to_item(self._raw_reference, dark_spec, dark_key)

    def update(  # pylint: disable=too-many-arguments
        self,
        spectrum,
        additional_items=None,
        *,
        current_item=None,
        reference=None,
        dark=None,
    ):
        """Cache latest data, invalidate cursor background, and update without redrawing."""
        if self._cursor is not None:
            self._cursor.invalidate_background()
        if current_item is None and hasattr(spectrum, 'uid'):
            current_item = spectrum
            spectrum = spectrum.spectrum
        items = list(additional_items) if additional_items else []
        self._raw_last_data = (spectrum, items)
        self._current_item = current_item
        self._raw_reference = reference
        self._dark = dark
        self._refresh_effective_data()
        eff_spectrum, eff_items = self._last_data
        if eff_spectrum is None:
            self._clear()
        else:
            self._update(eff_spectrum, eff_items)

    def _reupdate_from_last_data(self):
        """Refresh artists from cached _last_data."""
        spectrum, additional_items = self._last_data
        if spectrum is None:
            self._clear()
        else:
            self._update(spectrum, additional_items)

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

    def pick_item_uid(self, event) -> int | None:  # pylint: disable=unused-argument
        """Return the History item UID under a canvas mouse event, or None."""
        return None

    def apply_options(self, key: str, options: dict) -> OptionApplyResult:
        """Store updated option values for key and describe required UI updates."""
        prev_sd = self._subtract_dark
        self._options[key] = copy.deepcopy(dict(options))
        if key == 'display' and self._subtract_dark != prev_sd and self._dark is not None:
            self._refresh_effective_data()
            self._reupdate_from_last_data()
            return OptionApplyResult(redraw=True)
        return OptionApplyResult()

    def apply_app_settings(self, settings) -> bool:  # pylint: disable=unused-argument
        """Apply relevant AppSettings changes; return True if graph needs redraw."""
        return False

    def item_colors(self) -> dict[int, str] | None:
        """Return rendered hex colors keyed by item UID, or None if not applicable."""
        return None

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

    def _spectrum_title_candidates(
        self, spectrum: Spectrum, *, dark_active: bool | None = None
    ) -> tuple[str, ...]:
        """Build ordered title candidates for a single spectrum, tagging (−dark) when active."""
        is_dark = self._dark_active if dark_active is None else dark_active
        base = spectrum.graph_title()
        name = str(spectrum.name) if spectrum.name else ''
        if is_dark:
            cands = (f'{base} (−dark)', f'{name} (−dark)') if name else (f'{base} (−dark)',)
        else:
            cands = (base, name) if name else (base,)
        return tuple(dict.fromkeys(cands))

    def _available_title_width_px(self) -> float | None:
        """Return symmetric pixel width available for a centered axes title inside the figure."""
        fig_bb = getattr(self._fig, 'bbox', None)
        if fig_bb is None or not (math.isfinite(fig_bb.width) and fig_bb.width > 0.0):
            return None
        pad = 6.0
        ax_bb = getattr(self._axis, 'bbox', None)
        if ax_bb is not None and math.isfinite(ax_bb.width) and ax_bb.width > 0.0:
            center_x = 0.5 * (float(ax_bb.x0) + float(ax_bb.x1))
            half_room = min(center_x - float(fig_bb.x0) - pad, float(fig_bb.x1) - center_x - pad)
            if half_room > 20.0:
                return 2.0 * half_room
        return max(40.0, float(fig_bb.width) - 2.0 * pad)

    def _measure_title_px(self, text: str) -> float:
        """Measure rendered pixel width of a single title line."""
        renderer = get_canvas_renderer(self._axis)
        font_props = self._axis.title.get_fontproperties()
        if renderer is not None:
            width, _h, _d = renderer.get_text_width_height_descent(
                text, font_props, ismath=False
            )
            return float(width)
        dpi = float(getattr(self._fig, 'dpi', 0.0) or 100.0)
        font_px = float(font_props.get_size_in_points()) * dpi / 72.0
        return len(text) * font_px * 0.62

    def _binary_truncate(self, core: str, suffix: str, max_w: float) -> str:
        lo, hi = 1, max(1, len(core) - 1)
        best = core[:1] + suffix
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = core[:mid].rstrip(' ,;(') + suffix
            if self._measure_title_px(cand) <= max_w:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        return best

    def _truncate_title_to_width(self, text: str, max_w: float) -> str:
        """Truncate a title line to fit max_w, preserving the trailing (−dark) tag if it fits."""
        dark_tag = ' (−dark)'
        if text.endswith(dark_tag):
            core = text[:-len(dark_tag)]
            dark_suffix = f'…{dark_tag}'
            if core and self._measure_title_px(core[:1] + dark_suffix) <= max_w:
                return self._binary_truncate(core, dark_suffix, max_w)
        suffix = '…)' if (text.endswith(')') and '(' in text) else '…'
        return self._binary_truncate(text, suffix, max_w)

    def _fit_single_line(self, candidates: tuple[str, ...], max_w: float | None) -> str:
        if not candidates:
            return str(getattr(self, 'DEFAULT_TITLE', ''))
        if max_w is None:
            return candidates[0]
        for cand in candidates:
            if self._measure_title_px(cand) <= max_w:
                return cand
        return self._truncate_title_to_width(min(candidates, key=len), max_w)

    def _fit_title(
        self, candidates: tuple[str, ...], *, extra_lines: tuple[str, ...] = ()
    ) -> str:
        """Choose the widest candidate title (plus any extra lines) that fits without clipping."""
        max_w = self._available_title_width_px()
        primary = self._fit_single_line(candidates, max_w)
        if not extra_lines:
            return primary
        fitted_extras = [
            self._truncate_title_to_width(line, max_w)
            if (max_w is not None and self._measure_title_px(line) > max_w)
            else line
            for line in extra_lines
        ]
        return '\n'.join((primary, *fitted_extras))

    def _set_title_candidates(
        self,
        candidates: tuple[str, ...],
        *,
        extra_lines: tuple[str, ...] = (),
        pad: float | None = None,
    ) -> str:
        """Store title candidates for resize refitting and apply the best-fitting title."""
        self._title_candidates = tuple(candidates)
        self._title_extra_lines = tuple(extra_lines)
        fitted = self._fit_title(self._title_candidates, extra_lines=self._title_extra_lines)
        if pad is not None:
            self._axis.set_title(fitted, pad=pad)
        elif self._axis.get_title() != fitted:
            self._axis.set_title(fitted)
        return fitted

    def _refresh_title(self) -> None:
        """Refit the stored title candidates on resize without disturbing custom title pad."""
        if not self._title_candidates:
            return
        fitted = self._fit_title(self._title_candidates, extra_lines=self._title_extra_lines)
        if self._axis.get_title() != fitted:
            self._axis.title.set_text(fitted)

    def _on_resize(self, _event=None) -> None:
        self._refresh_title()

    def destroy(self):
        """Clean-up on the way out."""
        if self._resize_cid is not None and callable(
            getattr(self._canvas, 'mpl_disconnect', None)
        ):
            self._canvas.mpl_disconnect(self._resize_cid)
        self._resize_cid = None
        self._title_candidates = ()
        self._title_extra_lines = ()
        self._dark_cache.clear()
        self._dark_cache_spec = None
        for extra_ax in list(self._fig.axes[1:]):
            extra_ax.remove()
        self._axis.clear()
        self._axis.grid(False)
        self._axis.tick_params(
            axis='both',
            which='both',
            grid_color=mpl.rcParams['grid.color'],
            grid_linestyle=mpl.rcParams['grid.linestyle'],
            grid_linewidth=mpl.rcParams['grid.linewidth'],
            grid_alpha=mpl.rcParams['grid.alpha'],
        )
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


class XYGraph(Graph, ABC):
    """Base class for wavelength vs. intensity X/Y spectral graphs."""

    ZOOMABLE = True
    SUPPORTS_LOG_Y: bool = False
    SUPPORTS_INCLUDE_REF: bool = False
    SUPPORTS_SPECTRUM_BANDS: bool = True
    SUPPORTS_VISIBLE_BANDS: bool = True
    Y_MARGIN = 1.05  # 5% margin past Y extremes
    LOG_MARGIN_FRAC = 0.05  # 5% symmetric margin in log/symlog space
    SYMLOG_DECADES = 3.0  # linear zone starts 3..4 decades below peak
    SYMLOG_LINSCALE = 0.5  # keep [-linthresh, +linthresh] compact (~1 decade total)
    SYMLOG_SUBS = tuple(range(2, 10))
    DEFAULT_XLIM = (380, 780)
    DEFAULT_YLIM = (0.0, 1020.0)
    DEFAULT_LOG_YLIM = (1.0, 1020.0)
    LOG_EMPTY_YLIM = (-1.0, 1.0)
    LOG_HARD_MIN = 1e-12
    DEFAULT_XLABEL = 'Wavelength $\\lambda$ (nm, 1 nm grid)'
    RAW_XLABEL = 'Wavelength $\\lambda$ (nm, raw)'
    DEFAULT_YLABEL = 'Counts'
    DEFAULT_TITLE = 'Spectral Data'

    OPTION_PANELS = (
        build_x_axis_option_spec(show_include_ref=False),
        build_y_axis_option_spec(show_log=False, show_include_ref=False),
        build_display_option_spec(),
        build_overlays_option_spec(),
    )

    @classmethod
    def make_option_panels(  # pylint: disable=too-many-arguments
        cls,
        *extra_specs: OptionSpec,
        show_log_y: bool = False,
        show_include_ref: bool = False,
        share_y_axis: bool = True,
        show_legend_toggle: bool = False,
        show_shadows_toggle: bool = False,
        show_bands_toggle: bool = True,
    ) -> tuple[OptionSpec, ...]:
        """Return (x_axis, y_axis, display, overlays, *extra_specs) OptionSpecs."""
        return (
            build_x_axis_option_spec(show_include_ref=show_include_ref),
            build_y_axis_option_spec(
                show_log=show_log_y,
                show_include_ref=show_include_ref,
                shared=share_y_axis,
            ),
            build_display_option_spec(
                show_legend_toggle=show_legend_toggle,
                show_shadows_toggle=show_shadows_toggle,
            ),
            build_overlays_option_spec(show_bands_toggle=show_bands_toggle),
            *extra_specs,
        )

    def __init__(  # pylint: disable=too-many-arguments
        self, canvas, spectrum=None, additional_items=None, options=None,
        *, current_item=None, reference=None, dark=None, app_settings=None,
    ):
        super().__init__(
            canvas, spectrum, additional_items, options=options,
            current_item=current_item, reference=reference, dark=dark,
            app_settings=app_settings)
        self._xlim = self.DEFAULT_XLIM
        self._ylim = self.DEFAULT_YLIM
        self._grid_style = (
            (
                app_settings.grid_color,
                app_settings.grid_style,
                float(app_settings.grid_alpha),
                float(app_settings.grid_width),
            )
            if app_settings is not None
            else (
                DEFAULT_GRID_COLOR,
                DEFAULT_GRID_STYLE,
                DEFAULT_GRID_ALPHA,
                DEFAULT_GRID_WIDTH,
            )
        )
        self._blackbody_style = (
            (
                app_settings.blackbody_color,
                app_settings.blackbody_style,
                app_settings.blackbody_alpha,
                app_settings.blackbody_width,
            )
            if app_settings is not None
            else (
                DEFAULT_BLACKBODY_COLOR,
                DEFAULT_BLACKBODY_STYLE,
                DEFAULT_BLACKBODY_ALPHA,
                DEFAULT_BLACKBODY_WIDTH,
            )
        )
        self._sync_xlabel()
        self._axis.set_ylabel(self.DEFAULT_YLABEL)
        self._set_title_candidates((self.DEFAULT_TITLE,))
        self._apply_grid_style()
        self._axis.set_aspect('auto')
        self._cursor = GraphCursor(self._axis, canvas=self._canvas)
        self._overlay_layer = ReferenceOverlayLayer(self._axis)
        self._sync_reference_overlays()

    def _apply_grid_style(self) -> None:
        color, linestyle, alpha, linewidth = self._grid_style
        if alpha <= 0.0:
            self._axis.grid(False)
        else:
            self._axis.grid(
                True,
                color=color,
                linestyle=linestyle,
                linewidth=linewidth,
                alpha=alpha,
            )

    def apply_app_settings(self, settings) -> bool:
        """Apply grid styling and blackbody curve styling; return True if redraw is needed."""
        new_grid_style = (
            settings.grid_color,
            settings.grid_style,
            float(settings.grid_alpha),
            float(settings.grid_width),
        )
        new_bb_style = (
            settings.blackbody_color,
            settings.blackbody_style,
            settings.blackbody_alpha,
            settings.blackbody_width,
        )
        changed = False
        if new_grid_style != self._grid_style:
            self._grid_style = new_grid_style
            self._apply_grid_style()
            changed = True
        if new_bb_style != self._blackbody_style:
            self._blackbody_style = new_bb_style
            if self._sync_reference_overlays():
                changed = True
        return changed

    @property
    def _use_raw(self) -> bool:
        """Whether this graph should render raw (uninterpolated) spectrum data."""
        return bool(self._options.get('display', {}).get('raw_data', False))

    def _sync_xlabel(self) -> None:
        """Update X-axis label to reflect 1 nm grid vs raw wavelength mode."""
        self._axis.set_xlabel(self.RAW_XLABEL if self._use_raw else self.DEFAULT_XLABEL)

    @property
    def _log_y(self) -> bool:
        """Whether this graph currently renders with a logarithmic Y axis."""
        return (
            self.SUPPORTS_LOG_Y
            and self._options.get('y_axis', {}).get('scale') == 'log'
        )

    def _include_ref(self, axis: str) -> bool:
        """Whether Auto bounds for axis ('x' or 'y') should also include reference."""
        return (
            self.SUPPORTS_INCLUDE_REF
            and bool(self._options.get(f'{axis}_axis', {}).get('include_ref', False))
        )

    def on_motion(self, event) -> bool:
        """Snap cursor to nearest visible data point on hover; return True to redraw."""
        if event is None or event.inaxes is not self._axis or event.xdata is None:
            return self.on_leave(event)
        self._cursor.hover_x = float(event.xdata)
        ydata = getattr(event, 'ydata', None)
        if ydata is not None:
            y_val = float(ydata)
            self._cursor.hover_y = y_val if math.isfinite(y_val) else None
        else:
            self._cursor.hover_y = None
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
        dot_y = val
        wl_str = format_cursor_wavelength(wl, raw=self._use_raw)
        return CursorReadout(
            x=wl,
            y=dot_y,
            text=f'λ: {wl_str}\nValue: {format_cursor_value(val)}',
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
        self._sync_xlabel()
        self._axis.set_ylabel(self.DEFAULT_YLABEL)
        self._set_title_candidates((self.DEFAULT_TITLE,))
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

    def _limit_bounds(self, axis, mode, spectrum, additional_items):
        """Return SpectrumBounds list used for automatic/global limit calculation."""
        if mode == 'global':
            spectra = [spectrum, *(extract_spectrum(item) for item in additional_items)]
        else:
            spectra = [spectrum]
            if self._include_ref(axis) and self._reference is not None:
                spectra.append(extract_spectrum(self._reference))
        raw = self._use_raw
        return [b for s in spectra if (b := _spectrum_bounds(s, raw=raw)) is not None]

    @classmethod
    def _resolve_fixed_limit(cls, lo, hi, default_lim):
        if (
            lo is None
            or hi is None
            or not (math.isfinite(lo) and math.isfinite(hi))
            or lo >= hi
        ):
            return default_lim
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
                opt.get('min'), opt.get('max'), default_lim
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
    def _symlog_linthresh(cls, lo: float, hi: float) -> float:
        """Choose adaptive symlog linear threshold for data/view bounds (lo, hi)."""
        if not (math.isfinite(lo) and math.isfinite(hi)):
            return 1.0
        if lo > 0.0 and hi > 0.0:
            return max(
                cls.LOG_HARD_MIN,
                10.0 ** math.floor(math.log10(max(lo, cls.LOG_HARD_MIN))),
            )
        if lo < 0.0 and hi < 0.0:
            return max(
                cls.LOG_HARD_MIN,
                10.0 ** math.floor(math.log10(max(abs(hi), cls.LOG_HARD_MIN))),
            )
        max_abs = max(abs(lo), abs(hi))
        if max_abs <= 0.0:
            return 1.0
        return max(
            cls.LOG_HARD_MIN,
            10.0 ** math.floor(math.log10(max_abs) - cls.SYMLOG_DECADES),
        )

    @classmethod
    def _symlog_limits(cls, lo: float, hi: float) -> tuple[float, float]:
        """Compute padded (min, max) Y limits in symmetric log space."""
        if not (math.isfinite(lo) and math.isfinite(hi)) or (lo == 0.0 and hi == 0.0):
            return cls.LOG_EMPTY_YLIM
        if lo > 0.0 or hi < 0.0:
            a, b = (lo, hi) if lo > 0.0 else (abs(hi), abs(lo))
            if a >= b:
                span = (a / 10.0, b * 10.0)
            else:
                pad = 10.0 ** (cls.LOG_MARGIN_FRAC * math.log10(b / a))
                span = (a / pad, b * pad)
            return span if lo > 0.0 else (-span[1], -span[0])

        tr = mscale.SymmetricalLogTransform(
            base=10,
            linthresh=cls._symlog_linthresh(lo, hi),
            linscale=cls.SYMLOG_LINSCALE,
        )
        s_lo, s_hi = map(float, tr.transform_non_affine(np.array([lo, hi], dtype=float)))
        margin = cls.LOG_MARGIN_FRAC * (s_hi - s_lo)
        out_lo, out_hi = map(
            float,
            tr.inverted().transform_non_affine(
                np.array(
                    [
                        s_lo if lo == 0.0 else s_lo - margin,
                        s_hi if hi == 0.0 else s_hi + margin,
                    ],
                    dtype=float,
                )
            ),
        )
        res = (0.0 if lo == 0.0 else out_lo, 0.0 if hi == 0.0 else out_hi)
        if math.isfinite(res[0]) and math.isfinite(res[1]) and res[0] < res[1]:
            return res
        return cls.LOG_EMPTY_YLIM

    @classmethod
    def _y_limits_from_bounds(cls, bounds, *, log_scale: bool = False):
        """Compute (min, max) Y limits from a non-empty list of SpectrumBounds."""
        lo = min(b.y_min for b in bounds)
        hi = max(b.y_max for b in bounds)
        if not (math.isfinite(lo) and math.isfinite(hi)):
            return cls.LOG_EMPTY_YLIM if log_scale else cls.DEFAULT_YLIM
        if log_scale:
            return cls._symlog_limits(lo, hi)
        if lo >= 0:
            return (0.0, 1.0) if hi <= 0 else (0.0, hi * (2.0 if lo == hi else cls.Y_MARGIN))
        if hi <= 0:
            return (lo * (2.0 if lo == hi else cls.Y_MARGIN), 0.0)
        return (lo * cls.Y_MARGIN, hi * cls.Y_MARGIN)

    def _apply_x_limit(self):
        """Apply current X limits to the matplotlib axis and refresh hover cursor."""
        self._axis.set_xlim(*self._xlim)
        self._sync_reference_overlays()
        self._refresh_cursor()

    def _apply_y_limit(self):
        """Apply current Y scale and limits to the matplotlib axis without warnings."""
        target_scale = 'symlog' if self._log_y else 'linear'
        current_scale = self._axis.get_yscale()
        if target_scale == 'symlog':
            linthresh = self._symlog_linthresh(*self._ylim)
            cur_lt = getattr(self._axis.yaxis.get_transform(), 'linthresh', None)
            if current_scale != 'symlog' or cur_lt != linthresh:
                self._axis.set_yscale(
                    'symlog',
                    linthresh=linthresh,
                    linscale=self.SYMLOG_LINSCALE,
                    subs=self.SYMLOG_SUBS,
                )
            self._axis.set_ylim(*self._ylim)
        else:
            if current_scale != 'linear':
                self._axis.set_yscale('linear')
            self._axis.set_ylim(*self._ylim)
        self._sync_reference_overlays()
        self._refresh_cursor()

    def _apply_limits(self):
        """Apply current X and Y limits to the matplotlib axis."""
        self._apply_x_limit()
        self._apply_y_limit()

    def _overlay_blackbody_scale(self, blackbody_temp: float) -> float:
        """Anchor blackbody peak to current spectrum peak (or ylim fallback)."""
        del blackbody_temp
        spectrum = self._last_data[0]
        bounds = _spectrum_bounds(spectrum, raw=self._use_raw)
        if bounds is not None and math.isfinite(bounds.y_max) and bounds.y_max > 0.0:
            return float(bounds.y_max)
        hi = float(self._ylim[1])
        return hi / self.Y_MARGIN if (math.isfinite(hi) and hi > 0.0) else 0.0

    def _overlay_observer_scale(self) -> float:
        """Anchor dimensionless observer curves to viewport top inside transData."""
        hi = float(self._ylim[1])
        return hi * CURVE_TOP_FRAC if (math.isfinite(hi) and hi > 0.0) else 0.0

    @property
    def blackbody_available(self) -> bool:
        """Whether the blackbody overlay is meaningful in the current graph/transform state."""
        return True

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
            include_visible_bands=self.SUPPORTS_VISIBLE_BANDS,
            photopic=bool(opts.get('photopic')),
            scotopic=bool(opts.get('scotopic')),
            melanopic=bool(opts.get('melanopic')),
            blackbody=self.blackbody_available and bool(opts.get('blackbody')),
            blackbody_temp=blackbody_temp,
            blackbody_style=self._blackbody_style,
            xlim=self._xlim,
            observer_scale=self._overlay_observer_scale(),
            blackbody_scale=self._overlay_blackbody_scale(blackbody_temp),
        )

    def _apply_display_options(self, options: dict) -> OptionApplyResult:
        prev_raw = self._use_raw
        prev_sd = self._subtract_dark
        self._options['display'] = copy.deepcopy(dict(options))
        raw_changed = self._use_raw != prev_raw
        sd_changed = self._subtract_dark != prev_sd and self._dark is not None
        if sd_changed:
            self._refresh_effective_data()
        if raw_changed:
            self._sync_xlabel()
        if raw_changed or sd_changed:
            self._reupdate_from_last_data()
            return OptionApplyResult(redraw=True, xlim_changed=True)
        return OptionApplyResult()

    def apply_options(self, key: str, options: dict) -> OptionApplyResult:
        """Apply updated options; fast-path X/Y limits or re-render on display changes."""
        if key == 'display':
            return self._apply_display_options(options)
        super().apply_options(key, options)
        if key == 'x_axis':
            self._compute_axis_limits()
            self._apply_x_limit()
            return OptionApplyResult(redraw=True, xlim_changed=True, reset_zoom=True)
        if key == 'y_axis':
            self._compute_axis_limits()
            self._apply_y_limit()
            return OptionApplyResult(redraw=True)
        if key == 'overlays':
            return OptionApplyResult(redraw=self._sync_reference_overlays())
        return OptionApplyResult()

    def destroy(self):
        """Remove overlay/cursor artists and destroy XY graph."""
        self._overlay_layer.clear()
        self._cursor.destroy()
        super().destroy()
