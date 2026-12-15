"""Graphs plotted for the new plot."""

import math
import warnings

import colour
from colour.colorimetry import sd_to_XYZ
from colour.models import XYZ_to_xy, xy_to_Luv_uv, xy_to_UCS_uv
from colour.plotting import (
    plot_planckian_locus_in_chromaticity_diagram_CIE1931,
    plot_planckian_locus_in_chromaticity_diagram_CIE1960UCS,
    plot_planckian_locus_in_chromaticity_diagram_CIE1976UCS,
)
from colour.plotting.tm3018.components import plot_colour_vector_graphic
from colour.quality import colour_fidelity_index_ANSIIESTM3018
from colour.utilities import ColourRuntimeWarning
from matplotlib.path import Path
from matplotlib.patches import PathPatch
import numpy as np

from .artist_pool import ArtistPool
from .common import ColourBug1426Workaround
from .graph_base import (
    Graph,
    OptionApplyResult,
    XYGraph,
    build_display_option_spec,
    extract_spectrum,
    item_key,
)
from .graph_overlay import GraphOverlay
from .rainbow import get_rainbow_for_range
from .types import GraphType

__all__ = [
    'OptionApplyResult',
    'Graph',
    'XYGraph',
    'GraphLine',
    'GraphSpectrum',
    'GraphOverlay',
    'LocusGraph',
    'GraphCIE1931',
    'GraphCIE1960UCS',
    'GraphCIE1976UCS',
    'GraphTM3018',
    'graph_class_for_type',
]


class GraphLine(XYGraph):
    """Line graph, the most basic of them all."""

    SHADOW_COLOR = '#808080'
    SHADOW_ALPHA = 0.4
    SHADOW_REF_COLOR = '#444444'
    SHADOW_REF_ALPHA = 0.55
    SHADOW_LINESTYLE = '--'
    SHADOW_LINEWIDTH = 1.0

    SUPPORTS_LOG_Y = True

    OPTION_PANELS = XYGraph.make_option_panels(
        show_log_y=True,
        show_shadows_toggle=True,
    )

    def __init__(self, canvas, spectrum=None, additional_items=None, options=None):
        super().__init__(canvas, spectrum, additional_items, options=options)

        self._line, = self._axis.plot([], [], 'b-', linewidth=1, zorder=5)
        self._shadow_pool = ArtistPool()

        self.update(spectrum, additional_items)

    @property
    def _show_shadows(self) -> bool:
        return bool(self._options.get('display', {}).get('show_shadows', False))

    def _create_shadow(self, _key, payload):
        spec, _use_raw, _is_ref = payload
        line, = self._axis.plot(
            [],
            [],
            color=self.SHADOW_COLOR,
            linestyle=self.SHADOW_LINESTYLE,
            linewidth=self.SHADOW_LINEWIDTH,
            alpha=self.SHADOW_ALPHA,
            zorder=2,
        )
        return line, {'spec': spec}

    @staticmethod
    def _update_shadow_data(entry, payload):
        spec, use_raw, _is_ref = payload
        series = spec.series(raw=use_raw)
        if series.empty:
            entry.artist.set_data([], [])
        else:
            entry.artist.set_data(series.wavelengths, series.values)
        entry.meta['spec'] = spec

    @classmethod
    def _update_shadow_style(cls, entry, payload):
        _spec, _use_raw, is_ref = payload
        if is_ref:
            entry.artist.set_color(cls.SHADOW_REF_COLOR)
            entry.artist.set_alpha(cls.SHADOW_REF_ALPHA)
            entry.artist.set_zorder(3)
        else:
            entry.artist.set_color(cls.SHADOW_COLOR)
            entry.artist.set_alpha(cls.SHADOW_ALPHA)
            entry.artist.set_zorder(2)

    def _sync_shadows(self, spectrum, additional_items):
        """Synchronize optional dashed shadow lines for additional_items."""
        use_raw = self._use_raw
        if not self._show_shadows or spectrum is None or spectrum.series(raw=use_raw).empty:
            self._shadow_pool.clear()
            return

        primary_key = self._primary_key(spectrum)
        ref_key = item_key(self._reference) if self._reference is not None else None

        shadow_entries = []
        for item in additional_items:
            spec = extract_spectrum(item)
            if spec is None or spec.series(raw=use_raw).empty:
                continue
            key = item_key(item)
            if key == primary_key:
                continue
            is_ref = ref_key is not None and key == ref_key
            shadow_entries.append(
                (key, (id(spec), use_raw), (is_ref,), (spec, use_raw, is_ref))
            )

        self._shadow_pool.sync(
            shadow_entries,
            create_fn=self._create_shadow,
            update_data_fn=self._update_shadow_data,
            update_style_fn=self._update_shadow_style,
        )

    def _clear(self):
        """Clear plotted line, shadow lines, and restore default labels/limits."""
        self._line.set_data([], [])
        self._shadow_pool.clear()
        self._reset_xy_state()

    def destroy(self):
        """Clear shadow lines and destroy line graph."""
        self._shadow_pool.clear()
        super().destroy()

    def _update(self, spectrum, additional_items):
        """Update the graph, but do not redraw."""
        series = spectrum.series(raw=self._use_raw)
        if series.empty:
            self._clear()
            return

        self._line.set_data(series.wavelengths, series.values)
        self._sync_shadows(spectrum, additional_items)
        self._axis.set_ylabel(spectrum.y_axis)
        self._axis.set_title(spectrum.graph_title())

        self._compute_axis_limits()
        self._apply_limits()

    def apply_options(self, key: str, options: dict) -> OptionApplyResult:
        """Apply axis or display (raw data / shadows) options."""
        if key == 'display':
            prev_shadows = self._show_shadows
            result = super().apply_options(key, options)
            if result.redraw:
                return result
            if self._show_shadows != prev_shadows:
                spectrum, additional_items = self._last_data
                self._sync_shadows(spectrum, additional_items)
                return OptionApplyResult(redraw=True)
            return result
        return super().apply_options(key, options)


class GraphSpectrum(XYGraph):
    """Spectrum graph, the pretty rainbow."""

    SUPPORTS_SPECTRUM_BANDS = False
    OPTION_PANELS = XYGraph.make_option_panels(show_bands_toggle=False)

    def __init__(self, canvas, spectrum=None, additional_items=None, options=None):
        super().__init__(canvas, spectrum, additional_items, options=options)

        self._range = None

        self._im = self._axis.imshow(
                [[0, 0, 0], [0, 0, 0]],
                aspect='auto',
                extent=[
                    *self._xlim,
                    *self._ylim,
                ],
                origin='lower',
                zorder=0,
                visible=False)

        self._patch = PathPatch(
                Path([(0, 0), (0, 0)]),
                transform=self._axis.transData,
                facecolor='none',
                edgecolor='none')

        self._axis.add_patch(self._patch)
        self._im.set_clip_path(self._patch)

        self._line, = self._axis.plot([], [], 'k-', linewidth=1)

        self.update(spectrum, additional_items)

    def _clear(self):
        """Hide rainbow image, clear line/clip path, and restore defaults."""
        self._line.set_data([], [])
        self._im.set_visible(False)
        self._patch.set_path(Path([(0, 0), (0, 0)]))
        self._reset_xy_state()

    def _update(self, spectrum, additional_items):
        """Update the graph, but do not redraw."""
        series = spectrum.series(raw=self._use_raw)
        if series.empty:
            self._clear()
            return

        if self._use_raw:
            lo_wl = math.floor(series.bounds.x_min)
            hi_wl = math.ceil(series.bounds.x_max)
            wl_range = range(lo_wl, max(lo_wl + 1, hi_wl))
        else:
            wl_range = spectrum.wavelength_range

        if self._range is None or self._range != wl_range:
            self._range = wl_range
            rainbow = get_rainbow_for_range(self._range.start, self._range.stop)
            self._im.set_data(rainbow)

        self._line.set_data(series.wavelengths, series.values)

        verts = np.vstack((
            [series.wavelengths[0], 0.0],
            np.column_stack((series.wavelengths, series.values)),
            [series.wavelengths[-1], 0.0],
            [series.wavelengths[0], 0.0],
        ))

        self._patch.set_path(Path(verts))
        self._im.set_visible(True)

        self._axis.set_ylabel(spectrum.y_axis)
        self._axis.set_title(spectrum.graph_title())

        self._compute_axis_limits()
        self._apply_limits()

    def _apply_y_limit(self):
        """Sync rainbow image extent to effective Y limits before applying Y axis limits."""
        if self._range is not None:
            x0, x1 = self._range.start, self._range.stop
        else:
            x0, x1 = self._xlim
        self._im.set_extent([x0, x1, self._ylim[0], self._ylim[1]])
        super()._apply_y_limit()


class LocusGraph(Graph):
    """Generic locus graph, needs subclassing with a few constants to be useful."""

    OPTION_PANELS = (
        build_display_option_spec(
            show_raw_data_toggle=False,
            show_shadows_toggle=True,
        ),
    )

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

    def __init__(self, canvas, spectrum=None, additional_items=None, options=None):
        super().__init__(canvas, spectrum, additional_items, options=options)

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
        self._shadow_pool = ArtistPool()
        self._xlim = self._axis.get_xlim()
        self._ylim = self._axis.get_ylim()

        self.update(spectrum, additional_items)

    @property
    def _show_shadows(self) -> bool:
        return bool(self._options.get('display', {}).get('show_shadows', False))

    def _compute_locus_point(self, spectrum):
        """Compute target chromaticity coordinates for spectrum, or None if empty."""
        if spectrum is None or spectrum.series().empty:
            return None
        spd = spectrum.to_spectral_distribution()
        with warnings.catch_warnings():
            warnings.filterwarnings('ignore', category=ColourRuntimeWarning)
            xy_point = XYZ_to_xy(sd_to_XYZ(spd))
        return type(self).XY_TO_TGT(xy_point)  # pylint: disable=no-member

    def _create_shadow(self, _key, payload):
        spec, _is_ref = payload
        coll = self._axis.scatter(
            [], [],
            s=42,
            facecolors='none',
            edgecolors='#555555',
            linestyles='-',
            linewidths=1.0,
            alpha=0.5,
            zorder=8,
        )
        return coll, {'spec': spec}

    def _update_shadow_data(self, entry, payload):
        spec, _is_ref = payload
        point = self._compute_locus_point(spec)
        if point is None:
            entry.artist.set_offsets(np.empty((0, 2)))
        else:
            entry.artist.set_offsets([[point[0], point[1]]])
        entry.meta['spec'] = spec

    @staticmethod
    def _update_shadow_style(entry, payload):
        _spec, is_ref = payload
        if is_ref:
            entry.artist.set_edgecolors('#111111')
            entry.artist.set_linewidths(1.2)
            entry.artist.set_zorder(9)
        else:
            entry.artist.set_edgecolors('#555555')
            entry.artist.set_linewidths(1.0)
            entry.artist.set_zorder(8)

    def _sync_shadows(self, spectrum, additional_items):
        """Synchronize optional solid shadow outlines for additional_items."""
        if not self._show_shadows or spectrum is None or spectrum.series().empty:
            self._shadow_pool.clear()
            return

        primary_key = self._primary_key(spectrum)
        ref_key = item_key(self._reference) if self._reference is not None else None

        shadow_entries = []
        for item in additional_items:
            spec = extract_spectrum(item)
            if spec is None or spec.series().empty:
                continue
            key = item_key(item)
            if key == primary_key:
                continue
            is_ref = ref_key is not None and key == ref_key
            shadow_entries.append((key, (id(spec),), (is_ref,), (spec, is_ref)))

        self._shadow_pool.sync(
            shadow_entries,
            create_fn=self._create_shadow,
            update_data_fn=self._update_shadow_data,
            update_style_fn=self._update_shadow_style,
        )

    def _clear(self):
        """Hide plotted chromaticity point, clear shadow dots, and restore title."""
        if self._point is not None:
            self._point.set_data([], [])
            self._point.set_visible(False)
        self._shadow_pool.clear()
        self._axis.set_title(self.DEFAULT_TITLE)  # pylint: disable=no-member

    def destroy(self):
        """Clear shadow dots and destroy locus graph."""
        self._shadow_pool.clear()
        super().destroy()

    def _update(self, spectrum, additional_items):
        """Update the graph, but do not redraw."""
        point = self._compute_locus_point(spectrum)
        if point is None:
            self._clear()
            return

        if self._point is not None:
            self._point.set_data([point[0]], [point[1]])
            self._point.set_visible(True)
        else:
            self._point, = self._axis.plot(
                    [point[0]], [point[1]],
                    marker="o",
                    color="#F5F5F5",
                    markeredgecolor="#333333",
                    markeredgewidth=1.2,
                    markersize=6.75,
                    zorder=10)

        self._sync_shadows(spectrum, additional_items)

        self._axis.set_title(spectrum.graph_title())

        self._xlim = self._axis.get_xlim()
        self._ylim = self._axis.get_ylim()

    def apply_options(self, key: str, options: dict) -> OptionApplyResult:
        """Toggle locus shadows on display option changes."""
        prev_shadows = self._show_shadows
        super().apply_options(key, options)
        if key == 'display' and self._show_shadows != prev_shadows:
            spectrum, additional_items = self._last_data
            self._sync_shadows(spectrum, additional_items)
            return OptionApplyResult(redraw=True)
        return OptionApplyResult()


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

    DEFAULT_TITLE = 'TM-30-18'

    def __init__(self, canvas, spectrum=None, additional_items=None, options=None):
        super().__init__(canvas, spectrum, additional_items, options=options)

        self._kwargs = {
                'annotate_kwargs': {'annotate':False},
                'transparent_background': False,
                'show': False,
                'axes': self._axis,
                'figure': self._fig,
                'tight_layout': False,
        }

        self._xlim = (-1.5, 1.5)
        self._ylim = (-1.5, 1.5)

        self.update(spectrum, additional_items)

    def _clear(self):
        """Clear TM30 graphic and show an empty-state placeholder."""
        self._axis.clear()
        self._axis.axis('off')
        self._axis.set_aspect('auto')
        self._axis.set_title(self.DEFAULT_TITLE)
        self._axis.text(
                0.5, 0.5,
                'No data',
                ha='center', va='center', fontsize=16, color='gray',
                transform=self._axis.transAxes,
                bbox={"facecolor": 'white', "alpha": 0.9, "pad": 20})
        self._axis.set_xlim(*self._xlim)
        self._axis.set_ylim(*self._ylim)

    def _update(self, spectrum, additional_items):
        """Update the graph, but do not redraw."""
        if spectrum.series().empty:
            self._clear()
            return

        spd = spectrum.to_spectral_distribution()

        # pylint: disable-next=fixme
        # FIXME: Can we do all this without full redraw (expensive)?

        with warnings.catch_warnings(), ColourBug1426Workaround():
            # TM30 on a crappy spectrum...
            warnings.filterwarnings('ignore', category=ColourRuntimeWarning)
            warnings.filterwarnings('ignore', 'Mean of empty slice .*')
            warnings.filterwarnings('ignore', 'Correlated colour temperature must be in domain.*')

            xy_point = XYZ_to_xy(sd_to_XYZ(spd))
            cct = colour.temperature.xy_to_CCT(xy_point, method='daylight')
            spec = colour_fidelity_index_ANSIIESTM3018(spd)

            self._axis.clear()
            if cct < 1000 or cct > 10000 or spec < 50:
                self._axis.axis('off')
                self._axis.text(
                        0.5, 0.5,
                        f'$R_f$={spec:.2f} (need $\\geq 50$), CCT={cct:.0f} (need 1-10K)',
                        ha='center', va='center', fontsize=16, color='red',
                        transform=self._axis.transAxes,
                        bbox={"facecolor": 'white', "alpha": 0.9, "pad": 20})
            else:
                self._axis.set_title(spectrum.graph_title())
                spec_full = colour_fidelity_index_ANSIIESTM3018(spd, True)
                plot_colour_vector_graphic(spec_full, **self._kwargs)

        self._axis.set_xlim(*self._xlim)
        self._axis.set_ylim(*self._ylim)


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
        case GraphType.OVERLAY:
            return GraphOverlay
        case _:
            raise ValueError(f"Unsupported graph type: {t!r}")
