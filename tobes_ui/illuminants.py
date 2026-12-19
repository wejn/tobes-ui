"""Reference CIE illuminant definitions, coordinate lookup, and locus overlay helper."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from colour import CCS_ILLUMINANTS

OBSERVER_NAME = 'CIE 1931 2 Degree Standard Observer'


@dataclass(frozen=True)
class ReferenceIlluminantSpec:
    """Descriptor for a standard CIE reference illuminant marker."""

    key: str
    label: str
    illuminant_name: str
    marker: str
    color: str
    markersize: float
    tooltip: str


REFERENCE_ILLUMINANTS: tuple[ReferenceIlluminantSpec, ...] = (
    ReferenceIlluminantSpec(
        'a',
        'A',
        'A',
        'D',
        '#e67e22',
        6.5,
        'CIE Illuminant A (tungsten, ~2856 K)',
    ),
    ReferenceIlluminantSpec(
        'd50',
        'D50',
        'D50',
        '^',
        '#d4ac0d',
        7.0,
        'CIE Illuminant D50 (horizon/print daylight, ~5003 K)',
    ),
    ReferenceIlluminantSpec(
        'd55',
        'D55',
        'D55',
        's',
        '#16a085',
        6.2,
        'CIE Illuminant D55 (mid-morning daylight, ~5503 K)',
    ),
    ReferenceIlluminantSpec(
        'd65',
        'D65',
        'D65',
        '*',
        '#2980b9',
        8.5,
        'CIE Illuminant D65 (noon daylight, ~6504 K)',
    ),
    ReferenceIlluminantSpec(
        'd75',
        'D75',
        'D75',
        'v',
        '#3f51b5',
        7.0,
        'CIE Illuminant D75 (north sky daylight, ~7504 K)',
    ),
    ReferenceIlluminantSpec(
        'e',
        'E',
        'E',
        'p',
        '#8e44ad',
        7.0,
        'CIE Illuminant E (equal-energy radiator, ~5454 K)',
    ),
    ReferenceIlluminantSpec(
        'fl2',
        'FL2',
        'FL2',
        'h',
        '#27ae60',
        7.0,
        'CIE Illuminant FL2 (cool white fluorescent, ~4230 K)',
    ),
    ReferenceIlluminantSpec(
        'fl11',
        'FL11',
        'FL11',
        '>',
        '#c0392b',
        7.0,
        'CIE Illuminant FL11 (narrow tri-band fluorescent, ~4000 K)',
    ),
)

REFERENCE_ILLUMINANT_BY_KEY: dict[str, ReferenceIlluminantSpec] = {
    spec.key: spec for spec in REFERENCE_ILLUMINANTS
}
DEFAULT_ILLUMINANT_OPTIONS: dict[str, bool] = {
    spec.key: False for spec in REFERENCE_ILLUMINANTS
}


def reference_illuminant_point(
    key: str, xy_to_tgt: Callable[[Any], Any]
) -> tuple[float, float]:
    """Return chromaticity coordinates of illuminant ``key`` in target diagram space."""
    spec = REFERENCE_ILLUMINANT_BY_KEY[key]
    xy = CCS_ILLUMINANTS[OBSERVER_NAME][spec.illuminant_name]
    tgt = xy_to_tgt(xy)
    return (float(tgt[0]), float(tgt[1]))


class LocusIlluminantsOverlay:
    """Manages lazy matplotlib markers for CIE reference illuminants on locus graphs."""

    def __init__(self, axis, xy_to_tgt: Callable[[Any], Any]) -> None:
        self._axis = axis
        self._xy_to_tgt = xy_to_tgt
        self._markers: dict[str, Any] = {}
        self._legend_entries: list[tuple[Any, str]] = []
        self._active_points: list[tuple[str, tuple[float, float]]] = []

    @property
    def legend_entries(self) -> list[tuple[Any, str]]:
        """Return ``(artist, label)`` entries for active reference illuminant markers."""
        return list(self._legend_entries)

    @property
    def points(self) -> list[tuple[str, tuple[float, float]]]:
        """Return ``(display_label, target_coords)`` pairs for active illuminants."""
        return list(self._active_points)

    @staticmethod
    def _remove_artist(artist) -> None:
        if artist is not None:
            try:
                artist.remove()
            except ValueError:
                pass

    def sync(self, options: Mapping[str, Any]) -> None:
        """Synchronize illuminant marker artists, legend entries, and hover points."""
        entries: list[tuple[Any, str]] = []
        active_points: list[tuple[str, tuple[float, float]]] = []
        for spec in REFERENCE_ILLUMINANTS:
            if not bool(options.get(spec.key, False)):
                self._remove_artist(self._markers.pop(spec.key, None))
                continue
            pt = reference_illuminant_point(spec.key, self._xy_to_tgt)
            line = self._markers.get(spec.key)
            if line is None:
                (line,) = self._axis.plot(
                    [pt[0]],
                    [pt[1]],
                    marker=spec.marker,
                    linestyle='none',
                    markerfacecolor=spec.color,
                    markeredgecolor='#1b1b1b',
                    markeredgewidth=0.9,
                    markersize=spec.markersize,
                    zorder=9.5,
                )
                self._markers[spec.key] = line
            else:
                line.set_data([pt[0]], [pt[1]])
            entries.append((line, spec.label))
            active_points.append((f'Illuminant {spec.label}', pt))
        self._legend_entries = entries
        self._active_points = active_points

    def destroy(self) -> None:
        """Remove all illuminant marker artists from the axes."""
        for line in self._markers.values():
            self._remove_artist(line)
        self._markers.clear()
        self._legend_entries = []
        self._active_points = []
