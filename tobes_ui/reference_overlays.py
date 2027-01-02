"""Artist-managed reference color bands and photosensitivity overlay layer."""

from dataclasses import dataclass
from functools import lru_cache
import math

import colour
from matplotlib.colors import to_rgba
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.text import Text
import numpy as np

from .artist_pool import ArtistPool
from .cursor_layout import get_canvas_renderer, visible_legend_rects


@dataclass(frozen=True)
class SpectralGuideBand:  # pylint: disable=too-many-instance-attributes
    """Style and wavelength range definition for a non-visible spectral guide band."""

    key: str
    label: str
    start: float
    stop: float
    color: str
    fill_alpha: float


SPECTRUM_COLOR_BANDS: tuple[tuple[str, float, float, str], ...] = (
    # ISO 20473 visible range (380..780 nm) with distinct far-red (750..780 nm)
    ('violet', 380.0, 450.0, '#7f00ff'),
    ('blue', 450.0, 485.0, '#0000ff'),
    ('cyan', 485.0, 500.0, '#00ffff'),
    ('green', 500.0, 565.0, '#00ff00'),
    ('yellow', 565.0, 590.0, '#ffff00'),
    ('orange', 590.0, 625.0, '#ffa500'),
    ('red', 625.0, 750.0, '#ff0000'),
    ('far_red', 750.0, 780.0, '#b30000'),
)

NON_VISIBLE_BAND_COLOR = '#000000'

SPECTRUM_NON_VISIBLE_BANDS: tuple[SpectralGuideBand, ...] = (
    # ISO 20473 UV bands (UVC 100..280, UVB 280..315, UVA 315..380 nm)
    SpectralGuideBand('uvc', 'UVC', 100.0, 280.0, '#342352', 0.15),
    SpectralGuideBand('uvb', 'UVB', 280.0, 315.0, '#4f3878', 0.10),
    SpectralGuideBand('uva', 'UVA', 315.0, 380.0, '#6b4c9a', 0.05),
    # ISO 20473 IR-A / IR-B + optical MWIR (780..1400, 1400..3000, 3000..8000 nm)
    SpectralGuideBand('nir', 'NIR', 780.0, 1400.0, '#8c3b3b', 0.05),
    SpectralGuideBand('swir', 'SWIR', 1400.0, 3000.0, '#6e382e', 0.10),
    SpectralGuideBand('mwir', 'MWIR', 3000.0, 8000.0, '#4f3028', 0.15),
)

PHOTOSENSITIVITY_STYLES: dict[str, tuple[str, str]] = {
    'photopic': ('black', ':'),
    'scotopic': ('black', '-.'),
    'melanopic': ('black', '--'),
}

DEFAULT_BLACKBODY_TEMP = 5500
BLACKBODY_TEMP_LIMITS: tuple[int, int] = (500, 50000)
BLACKBODY_STYLE: tuple[str, str] = ('#cc4400', '--')
BLACKBODY_ALPHA = 0.45
BLACKBODY_LINEWIDTH = 1.25
DEFAULT_BLACKBODY_XLIM: tuple[float, float] = (380.0, 780.0)
_PLANCK_C2 = 0.014388  # ITS-90 radiation constant c2 (m * K), matching colour.planck_law

BAND_ALPHA = 0.1
BAND_LABEL_ALPHA = 0.75
BAND_LABEL_Y = 0.985
BAND_LABEL_BOTTOM_Y = 0.015
MIN_LABEL_AXIS_FRAC = 0.035
CURVE_ALPHA = 0.25
CURVE_TOP_FRAC = 0.98


@lru_cache(maxsize=None)
def photosensitivity_curve(name: str) -> tuple[np.ndarray, np.ndarray]:
    """Return cached read-only (wavelengths, normalized_values) in [0, 1.0]."""
    if name == 'photopic':
        sd = colour.colorimetry.SDS_LEFS_PHOTOPIC['CIE 1924 Photopic Standard Observer']
        wls = np.asarray(sd.wavelengths, dtype=np.float64).copy()
        vals = np.asarray(sd.values, dtype=np.float64).copy()
    elif name == 'scotopic':
        sd = colour.colorimetry.SDS_LEFS_SCOTOPIC['CIE 1951 Scotopic Standard Observer']
        wls = np.asarray(sd.wavelengths, dtype=np.float64).copy()
        vals = np.asarray(sd.values, dtype=np.float64).copy()
    elif name == 'melanopic':
        wls = np.arange(360.0, 831.0, 1.0, dtype=np.float64)
        vals = np.exp(-0.5 * ((wls - 480.0) / 40.0) ** 2)
    else:
        raise ValueError(f'Unknown photosensitivity curve: {name!r}')

    vals = vals / float(np.max(vals))
    wls.setflags(write=False)
    vals.setflags(write=False)
    return (wls, vals)


def _planck_safe(wl_nm: np.ndarray, temp: float) -> np.ndarray:
    """Evaluate Planck spectral radiance at wl_nm (nm) without exp overflow warnings."""
    wl_m = wl_nm * 1e-9
    exponent = _PLANCK_C2 / (wl_m * temp)
    safe = exponent < 700.0
    vals = np.zeros_like(wl_nm, dtype=np.float64)
    if np.any(safe):
        vals[safe] = colour.colorimetry.planck_law(wl_m[safe], temp)
    return vals


@lru_cache(maxsize=64)
def _cached_blackbody_curve(
    temp: float, lo: float, hi: float
) -> tuple[np.ndarray, np.ndarray]:
    n_pts = max(200, min(2000, int(math.ceil(hi - lo)) + 1))
    wls = np.linspace(lo, hi, n_pts, dtype=np.float64)
    vals = _planck_safe(wls, temp)
    max_val = float(np.max(vals))
    if max_val > 0.0 and math.isfinite(max_val):
        vals = vals / max_val
    else:
        vals.fill(0.0)
    wls.setflags(write=False)
    vals.setflags(write=False)
    return (wls, vals)


def blackbody_curve(
    temperature: float, x_min: float, x_max: float
) -> tuple[np.ndarray, np.ndarray]:
    """Return cached read-only (wavelengths, normalized_values) for Planck blackbody."""
    temp = float(temperature)
    if not math.isfinite(temp) or temp <= 0.0:
        raise ValueError(f'Blackbody temperature must be positive, got {temperature!r}')

    lo = max(1.0, float(x_min))
    hi = float(x_max)
    if not (math.isfinite(lo) and math.isfinite(hi) and hi > lo):
        empty = np.empty(0, dtype=np.float64)
        empty.setflags(write=False)
        return (empty, empty)

    return _cached_blackbody_curve(round(temp, 3), round(lo, 3), round(hi, 3))


def blackbody_normalized_at(
    temperature: float, x_min: float, x_max: float, wavelength: float
) -> float | None:
    """Evaluate blackbody_curve(temperature, x_min, x_max) normalized value at wavelength."""
    wls, vals = blackbody_curve(temperature, x_min, x_max)
    if wls.size == 0 or not math.isfinite(wavelength) or wavelength <= 0.0:
        return None
    wl = float(wavelength)
    if wls[0] <= wl <= wls[-1]:
        val = float(np.interp(wl, wls, vals))
        return val if (math.isfinite(val) and val > 0.0) else None
    peak_wl = float(wls[int(np.argmax(vals))])
    pair = _planck_safe(np.array([peak_wl, wl], dtype=np.float64), float(temperature))
    if pair[0] <= 0.0 or pair[1] <= 0.0:
        return None
    ratio = float(pair[1] / pair[0])
    return ratio if (math.isfinite(ratio) and ratio > 0.0) else None


def _blackbody_peak_ratio(
    temperature: float,
    plot_wls: np.ndarray,
    plot_vals: np.ndarray,
    norm_wls: np.ndarray,
    norm_vals: np.ndarray,
) -> float | None:
    """Return Planck(plot_peak) / Planck(norm_peak), or None if non-positive."""
    plot_peak_wl = float(plot_wls[int(np.argmax(plot_vals))])
    norm_peak_wl = float(norm_wls[int(np.argmax(norm_vals))])
    if abs(plot_peak_wl - norm_peak_wl) <= 1e-9:
        return 1.0
    pair = _planck_safe(
        np.array([plot_peak_wl, norm_peak_wl], dtype=np.float64),
        float(temperature),
    )
    if pair[0] <= 0.0 or pair[1] <= 0.0:
        return None
    return float(pair[0] / pair[1])


def blackbody_area_scale(
    temperature: float,
    x_min: float,
    x_max: float,
    *,
    norm_xlim: tuple[float, float] | None = None,
) -> float | None:
    """Return scale factor so blackbody_curve on [x_min, x_max] has unit area on norm_xlim."""
    plot_wls, plot_vals = blackbody_curve(temperature, x_min, x_max)
    if plot_wls.size < 2 or float(np.max(plot_vals)) <= 0.0:
        return None
    if norm_xlim is None:
        norm_wls, norm_vals = plot_wls, plot_vals
        peak_ratio = 1.0
    else:
        norm_wls, norm_vals = blackbody_curve(temperature, norm_xlim[0], norm_xlim[1])
        if norm_wls.size < 2 or float(np.max(norm_vals)) <= 0.0:
            return None
        peak_ratio = _blackbody_peak_ratio(
            temperature, plot_wls, plot_vals, norm_wls, norm_vals
        )
        if peak_ratio is None:
            return None
    if hasattr(np, 'trapezoid'):
        area = float(np.trapezoid(norm_vals, norm_wls))
    else:
        area = float(np.trapz(norm_vals, norm_wls))  # type: ignore[attr-defined]  # pylint: disable=no-member
    if not math.isfinite(area) or area <= 1e-300:
        return None
    scale = peak_ratio / area
    return scale if (math.isfinite(scale) and scale > 0.0) else None


class ReferenceOverlayLayer:
    """Manages reusable blended-transform spectral and photosensitivity overlays."""

    def __init__(self, axis) -> None:
        self._axis = axis
        self._pool = ArtistPool()
        self._xlim_cid: int | None = None

    def _create_band(self, start: float, stop: float, color: str) -> Rectangle:
        rect = Rectangle(
            (start, 0.0),
            stop - start,
            1.0,
            facecolor=color,
            edgecolor='none',
            alpha=BAND_ALPHA,
            zorder=-0.5,
            transform=self._axis.get_xaxis_transform(),
            clip_on=True,
            label='_nolegend_',
        )
        self._axis.add_patch(rect)
        return rect

    def _create_guide_band(self, band: SpectralGuideBand) -> Rectangle:
        rect = Rectangle(
            (band.start, 0.0),
            band.stop - band.start,
            1.0,
            facecolor=to_rgba(NON_VISIBLE_BAND_COLOR, band.fill_alpha),
            edgecolor='none',
            linewidth=0.0,
            zorder=-0.45,
            transform=self._axis.get_xaxis_transform(),
            clip_on=True,
            label='_nolegend_',
        )
        self._axis.add_patch(rect)
        return rect

    def _create_band_label(self, band: SpectralGuideBand) -> Text:
        text = self._axis.text(
            0.5 * (band.start + band.stop),
            BAND_LABEL_Y,
            band.label,
            transform=self._axis.get_xaxis_transform(),
            ha='center',
            va='top',
            fontsize=8,
            fontweight='bold',
            color=band.color,
            alpha=BAND_LABEL_ALPHA,
            zorder=1.4,
            clip_on=True,
        )
        text.set_visible(False)
        return text

    @staticmethod
    def _scaled_xy(
        wls: np.ndarray, vals: np.ndarray, scale: float
    ) -> tuple[np.ndarray, np.ndarray]:
        if not math.isfinite(scale) or scale <= 0.0:
            empty = np.empty(0, dtype=np.float64)
            return (empty, empty)
        return (wls, vals * float(scale))

    def _create_blackbody(  # pylint: disable=too-many-arguments
        self,
        temp: float,
        x0: float,
        x1: float,
        scale: float,
        style: tuple[str, str, float, float],
    ) -> Line2D:
        wls, vals = blackbody_curve(temp, x0, x1)
        plot_wls, plot_vals = self._scaled_xy(wls, vals, scale)
        color, linestyle, alpha, linewidth = style
        line = Line2D(
            plot_wls,
            plot_vals,
            color=color,
            linestyle=linestyle,
            linewidth=linewidth,
            alpha=alpha,
            zorder=1.6,
            transform=self._axis.transData,
            clip_on=True,
            label='_nolegend_',
        )
        self._axis.add_line(line)
        return line

    def _create_artist(self, _key, payload):
        kind = payload[0]
        if kind == 'band':
            return self._create_band(*payload[1:])
        if kind == 'guide_band':
            return self._create_guide_band(payload[1])
        if kind == 'band_label':
            return self._create_band_label(payload[1])
        if kind == 'blackbody':
            return self._create_blackbody(*payload[1:])

        name, scale = payload[1], payload[2]
        wls, vals = photosensitivity_curve(name)
        plot_wls, plot_vals = self._scaled_xy(wls, vals, scale)
        color, linestyle = PHOTOSENSITIVITY_STYLES[name]
        line = Line2D(
            plot_wls,
            plot_vals,
            color=color,
            linestyle=linestyle,
            linewidth=1.0,
            alpha=CURVE_ALPHA,
            zorder=1.5,
            transform=self._axis.transData,
            clip_on=True,
            label='_nolegend_',
        )
        self._axis.add_line(line)
        return line

    @classmethod
    def _update_data(cls, entry, payload) -> None:
        kind = payload[0]
        if kind == 'blackbody':
            _, temp, x0, x1, scale, _style = payload
            wls, vals = blackbody_curve(temp, x0, x1)
            entry.artist.set_data(*cls._scaled_xy(wls, vals, scale))
        elif kind == 'curve':
            _, name, scale = payload
            wls, vals = photosensitivity_curve(name)
            entry.artist.set_data(*cls._scaled_xy(wls, vals, scale))

    @staticmethod
    def _update_style(entry, payload) -> None:
        if payload[0] == 'blackbody':
            color, linestyle, alpha, linewidth = payload[5]
            entry.artist.set_color(color)
            entry.artist.set_linestyle(linestyle)
            entry.artist.set_alpha(alpha)
            entry.artist.set_linewidth(linewidth)

    def _connect_xlim_callback(self) -> None:
        if self._xlim_cid is not None:
            return
        callbacks = getattr(self._axis, 'callbacks', None)
        if callbacks is not None and hasattr(callbacks, 'connect'):
            self._xlim_cid = callbacks.connect('xlim_changed', self._on_xlim_changed)

    def _disconnect_xlim_callback(self) -> None:
        if self._xlim_cid is None:
            return
        callbacks = getattr(self._axis, 'callbacks', None)
        if callbacks is not None and hasattr(callbacks, 'disconnect'):
            callbacks.disconnect(self._xlim_cid)
        self._xlim_cid = None

    def _on_xlim_changed(self, _axis=None) -> None:
        self._refresh_band_labels()

    def _top_legend_x_span(self, lo: float, hi: float) -> tuple[float, float] | None:
        renderer = get_canvas_renderer(self._axis)
        if renderer is None:
            return None
        rects = visible_legend_rects(self._axis, renderer)
        if not rects:
            return None
        ax_bb = self._axis.get_window_extent(renderer)
        if ax_bb.width <= 0.0 or ax_bb.height <= 0.0:
            return None
        lx0, _ly0, lx1, ly1 = rects[0]
        if ly1 < ax_bb.y0 + 0.85 * ax_bb.height:
            return None
        span = hi - lo
        f0 = (lx0 - 4.0 - ax_bb.x0) / ax_bb.width
        f1 = (lx1 + 4.0 - ax_bb.x0) / ax_bb.width
        return (lo + f0 * span, lo + f1 * span)

    @staticmethod
    def _band_label_target(
        vis_lo: float, vis_hi: float, span: float, leg_span: tuple[float, float] | None
    ) -> tuple[float, float, str]:
        new_x = 0.5 * (vis_lo + vis_hi)
        if leg_span is not None and leg_span[0] <= new_x <= leg_span[1]:
            left_hi = min(vis_hi, leg_span[0])
            if (left_hi - vis_lo) >= MIN_LABEL_AXIS_FRAC * span:
                return (0.5 * (vis_lo + left_hi), BAND_LABEL_Y, 'top')
            return (new_x, BAND_LABEL_BOTTOM_Y, 'bottom')
        return (new_x, BAND_LABEL_Y, 'top')

    def _sync_single_band_label(
        self, band: SpectralGuideBand, x_bounds: tuple[float, float, float],
        leg_span: tuple[float, float] | None,
    ) -> bool:
        entry = self._pool.get(('band_label', band.key))
        if entry is None:
            return False
        text = entry.artist
        lo, hi, span = x_bounds
        vis_lo, vis_hi = max(lo, band.start), min(hi, band.stop)
        if (
            span <= 0.0
            or vis_hi <= vis_lo
            or ((vis_hi - vis_lo) / span) < MIN_LABEL_AXIS_FRAC
        ):
            if text.get_visible():
                text.set_visible(False)
                return True
            return False
        new_x, new_y, new_va = self._band_label_target(vis_lo, vis_hi, span, leg_span)
        old_pos = text.get_position()
        if (
            not text.get_visible()
            or abs(float(old_pos[0]) - new_x) > 1e-6
            or abs(float(old_pos[1]) - new_y) > 1e-6
            or text.get_va() != new_va
        ):
            text.set_position((new_x, new_y))
            text.set_va(new_va)
            text.set_visible(True)
            return True
        return False

    def _refresh_band_labels(self) -> bool:
        x0, x1 = self._axis.get_xlim()
        lo, hi = min(float(x0), float(x1)), max(float(x0), float(x1))
        span = hi - lo
        leg_span = self._top_legend_x_span(lo, hi) if span > 0.0 else None
        changed = False
        for band in SPECTRUM_NON_VISIBLE_BANDS:
            if self._sync_single_band_label(band, (lo, hi, span), leg_span):
                changed = True
        return changed

    def refresh_band_labels(self) -> bool:
        """Reposition non-visible spectral band labels to match xlim and legend."""
        return self._refresh_band_labels()

    @staticmethod
    def _band_sync_entries(include_visible_bands: bool) -> list[tuple]:
        entries: list[tuple] = []
        if include_visible_bands:
            for name, start, stop, color in SPECTRUM_COLOR_BANDS:
                key = ('band', name)
                entries.append((key, key, key, ('band', start, stop, color)))
        for band in SPECTRUM_NON_VISIBLE_BANDS:
            key = ('band', band.key)
            entries.append((key, key, key, ('guide_band', band)))
            label_key = ('band_label', band.key)
            entries.append((label_key, label_key, label_key, ('band_label', band)))
        return entries

    @staticmethod
    def _blackbody_sync_entry(
        blackbody_temp: float,
        blackbody_style: tuple[str, str, float, float] | None,
        xlim: tuple[float, float] | None,
        blackbody_scale: float,
    ) -> tuple:
        style = (
            (BLACKBODY_STYLE[0], BLACKBODY_STYLE[1], BLACKBODY_ALPHA, BLACKBODY_LINEWIDTH)
            if blackbody_style is None
            else (
                str(blackbody_style[0]),
                str(blackbody_style[1]),
                float(blackbody_style[2]),
                float(blackbody_style[3]),
            )
        )
        x0, x1 = (
            DEFAULT_BLACKBODY_XLIM
            if xlim is None
            else (float(xlim[0]), float(xlim[1]))
        )
        data_token = ('blackbody', float(blackbody_temp), x0, x1, float(blackbody_scale))
        return (('curve', 'blackbody'), data_token, ('blackbody', style), (*data_token, style))

    @classmethod
    def _build_sync_entries(  # pylint: disable=too-many-arguments
        cls,
        *,
        spectrum_bands: bool,
        include_visible_bands: bool,
        curves: tuple[tuple[str, bool], ...],
        blackbody_entry: tuple | None,
        observer_scale: float,
    ) -> list[tuple]:
        entries = cls._band_sync_entries(include_visible_bands) if spectrum_bands else []
        for name, enabled in curves:
            if enabled:
                token = ('curve', name, float(observer_scale))
                entries.append((('curve', name), token, ('curve', name), token))
        if blackbody_entry is not None:
            entries.append(blackbody_entry)
        return entries

    def sync(  # pylint: disable=too-many-arguments
        self,
        *,
        spectrum_bands: bool = False,
        include_visible_bands: bool = True,
        photopic: bool = False,
        scotopic: bool = False,
        melanopic: bool = False,
        blackbody: bool = False,
        blackbody_temp: float = DEFAULT_BLACKBODY_TEMP,
        blackbody_style: tuple[str, str, float, float] | None = None,
        xlim: tuple[float, float] | None = None,
        observer_scale: float = 1.0,
        blackbody_scale: float = 1.0,
    ) -> bool:
        """Synchronize active reference overlay artists; return True if axis changed."""
        entries = self._build_sync_entries(
            spectrum_bands=spectrum_bands,
            include_visible_bands=include_visible_bands,
            curves=(
                ('photopic', photopic),
                ('scotopic', scotopic),
                ('melanopic', melanopic),
            ),
            blackbody_entry=(
                self._blackbody_sync_entry(
                    blackbody_temp, blackbody_style, xlim, blackbody_scale
                )
                if blackbody
                else None
            ),
            observer_scale=observer_scale,
        )

        result = self._pool.sync(
            entries,
            create_fn=self._create_artist,
            update_data_fn=self._update_data,
            update_style_fn=self._update_style,
        )
        labels_changed = False
        if spectrum_bands:
            self._connect_xlim_callback()
            labels_changed = self._refresh_band_labels()
        else:
            self._disconnect_xlim_callback()
        return bool(
            result.created
            or result.data_updated
            or result.style_updated
            or result.removed
            or labels_changed
        )

    def clear(self) -> bool:
        """Remove all active overlay artists from the axis; return True if any removed."""
        self._disconnect_xlim_callback()
        if len(self._pool) == 0:
            return False
        self._pool.clear()
        return True

    def __len__(self) -> int:
        return len(self._pool)

    def keys(self):
        """Return view of active overlay keys."""
        return self._pool.keys()

    def get(self, key, default=None):
        """Return tracked overlay entry for key, or default if absent."""
        return self._pool.get(key, default)
