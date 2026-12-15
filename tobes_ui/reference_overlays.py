"""Artist-managed reference color bands and photosensitivity overlay layer."""

from functools import lru_cache

import colour
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
import numpy as np

from .artist_pool import ArtistPool

SPECTRUM_COLOR_BANDS: tuple[tuple[str, float, float, str], ...] = (
    # https://en.wikipedia.org/wiki/Visible_spectrum
    ('violet', 380.0, 450.0, '#7f00ff'),
    ('blue', 450.0, 485.0, '#0000ff'),
    ('cyan', 485.0, 500.0, '#00ffff'),
    ('green', 500.0, 565.0, '#00ff00'),
    ('yellow', 565.0, 590.0, '#ffff00'),
    ('orange', 590.0, 625.0, '#ffa500'),
    ('red', 625.0, 750.0, '#ff0000'),
)

PHOTOSENSITIVITY_STYLES: dict[str, tuple[str, str]] = {
    'photopic': ('black', ':'),
    'scotopic': ('black', '-.'),
    'melanopic': ('black', '--'),
}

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


def _noop(_entry, _payload) -> None:
    pass


class ReferenceOverlayLayer:
    """Manages reusable blended-transform spectral and photosensitivity overlays."""

    def __init__(self, axis) -> None:
        self._axis = axis
        self._pool = ArtistPool()

    def _create_artist(self, _key, payload):
        kind = payload[0]
        trans = self._axis.get_xaxis_transform()
        if kind == 'band':
            _, start, stop, color = payload
            rect = Rectangle(
                (start, 0.0),
                stop - start,
                1.0,
                facecolor=color,
                edgecolor='none',
                alpha=BAND_ALPHA,
                zorder=0.5,
                transform=trans,
                clip_on=True,
                label='_nolegend_',
            )
            self._axis.add_patch(rect)
            return rect

        _, name = payload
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
            transform=trans,
            clip_on=True,
            label='_nolegend_',
        )
        self._axis.add_line(line)
        return line

    def sync(
        self,
        *,
        spectrum_bands: bool = False,
        photopic: bool = False,
        scotopic: bool = False,
        melanopic: bool = False,
    ) -> bool:
        """Synchronize active reference overlay artists; return True if axis changed."""
        entries = []
        if spectrum_bands:
            for name, start, stop, color in SPECTRUM_COLOR_BANDS:
                key = ('band', name)
                entries.append((key, key, key, ('band', start, stop, color)))
        enabled_curves = (
            ('photopic', photopic),
            ('scotopic', scotopic),
            ('melanopic', melanopic),
        )
        for name, enabled in enabled_curves:
            if enabled:
                key = ('curve', name)
                entries.append((key, key, key, ('curve', name)))

        result = self._pool.sync(
            entries,
            create_fn=self._create_artist,
            update_data_fn=_noop,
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
