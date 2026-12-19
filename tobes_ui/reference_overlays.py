"""Artist-managed reference color bands and photosensitivity overlay layer."""

from functools import lru_cache
import math

import colour
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
import numpy as np

from .artist_pool import ArtistPool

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
CURVE_ALPHA = 0.25
CURVE_TOP_FRAC = 0.98


@lru_cache(maxsize=None)
def photosensitivity_curve(name: str) -> tuple[np.ndarray, np.ndarray]:
    """Return cached read-only (wavelengths, normalized_values) in [0, 0.98]."""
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

    vals = (vals / float(np.max(vals))) * CURVE_TOP_FRAC
    wls.setflags(write=False)
    vals.setflags(write=False)
    return (wls, vals)


@lru_cache(maxsize=64)
def _cached_blackbody_curve(
    temp: float, lo: float, hi: float
) -> tuple[np.ndarray, np.ndarray]:
    n_pts = max(200, min(2000, int(math.ceil(hi - lo)) + 1))
    wls = np.linspace(lo, hi, n_pts, dtype=np.float64)
    wl_m = wls * 1e-9
    exponent = _PLANCK_C2 / (wl_m * temp)
    safe = exponent < 700.0
    vals = np.zeros_like(wls, dtype=np.float64)
    if np.any(safe):
        vals[safe] = colour.colorimetry.planck_law(wl_m[safe], temp)
    max_val = float(np.max(vals))
    if max_val > 0.0 and math.isfinite(max_val):
        vals = (vals / max_val) * CURVE_TOP_FRAC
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


def _noop(_entry, _payload) -> None:
    pass


class ReferenceOverlayLayer:
    """Manages reusable blended-transform spectral and photosensitivity overlays."""

    def __init__(self, axis) -> None:
        self._axis = axis
        self._pool = ArtistPool()

    def _create_band(self, start: float, stop: float, color: str) -> Rectangle:
        rect = Rectangle(
            (start, 0.0),
            stop - start,
            1.0,
            facecolor=color,
            edgecolor='none',
            alpha=BAND_ALPHA,
            zorder=0.5,
            transform=self._axis.get_xaxis_transform(),
            clip_on=True,
            label='_nolegend_',
        )
        self._axis.add_patch(rect)
        return rect

    def _create_blackbody(self, temp: float, x0: float, x1: float) -> Line2D:
        wls, vals = blackbody_curve(temp, x0, x1)
        line = Line2D(
            wls,
            vals,
            color=BLACKBODY_STYLE[0],
            linestyle=BLACKBODY_STYLE[1],
            linewidth=BLACKBODY_LINEWIDTH,
            alpha=BLACKBODY_ALPHA,
            zorder=1.6,
            transform=self._axis.get_xaxis_transform(),
            clip_on=True,
            label='_nolegend_',
        )
        self._axis.add_line(line)
        return line

    def _create_artist(self, _key, payload):
        kind = payload[0]
        if kind == 'band':
            return self._create_band(*payload[1:])
        if kind == 'blackbody':
            return self._create_blackbody(*payload[1:])

        name = payload[1]
        wls, vals = photosensitivity_curve(name)
        color, linestyle = PHOTOSENSITIVITY_STYLES[name]
        line = Line2D(
            wls,
            vals,
            color=color,
            linestyle=linestyle,
            linewidth=1.0,
            alpha=CURVE_ALPHA,
            zorder=1.5,
            transform=self._axis.get_xaxis_transform(),
            clip_on=True,
            label='_nolegend_',
        )
        self._axis.add_line(line)
        return line

    @staticmethod
    def _update_data(entry, payload) -> None:
        if payload[0] == 'blackbody':
            _, temp, x0, x1 = payload
            wls, vals = blackbody_curve(temp, x0, x1)
            entry.artist.set_data(wls, vals)

    @staticmethod
    def _build_sync_entries(
        *,
        spectrum_bands: bool,
        curves: tuple[tuple[str, bool], ...],
        blackbody: bool,
        blackbody_temp: float,
        xlim: tuple[float, float] | None,
    ) -> list[tuple]:
        entries = []
        if spectrum_bands:
            for name, start, stop, color in SPECTRUM_COLOR_BANDS:
                key = ('band', name)
                entries.append((key, key, key, ('band', start, stop, color)))
        for name, enabled in curves:
            if enabled:
                key = ('curve', name)
                entries.append((key, key, key, ('curve', name)))
        if blackbody:
            x0, x1 = (
                DEFAULT_BLACKBODY_XLIM
                if xlim is None
                else (float(xlim[0]), float(xlim[1]))
            )
            key = ('curve', 'blackbody')
            data_token = ('blackbody', float(blackbody_temp), x0, x1)
            entries.append((key, data_token, key, data_token))
        return entries

    def sync(  # pylint: disable=too-many-arguments
        self,
        *,
        spectrum_bands: bool = False,
        photopic: bool = False,
        scotopic: bool = False,
        melanopic: bool = False,
        blackbody: bool = False,
        blackbody_temp: float = DEFAULT_BLACKBODY_TEMP,
        xlim: tuple[float, float] | None = None,
    ) -> bool:
        """Synchronize active reference overlay artists; return True if axis changed."""
        entries = self._build_sync_entries(
            spectrum_bands=spectrum_bands,
            curves=(
                ('photopic', photopic),
                ('scotopic', scotopic),
                ('melanopic', melanopic),
            ),
            blackbody=blackbody,
            blackbody_temp=blackbody_temp,
            xlim=xlim,
        )

        result = self._pool.sync(
            entries,
            create_fn=self._create_artist,
            update_data_fn=self._update_data,
            update_style_fn=_noop,
        )
        return bool(
            result.created or result.data_updated or result.style_updated or result.removed
        )

    def clear(self) -> bool:
        """Remove all active overlay artists from the axis; return True if any removed."""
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
