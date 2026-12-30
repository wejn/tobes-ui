"""Graphs plotted for the new plot."""

# pylint: disable=too-many-lines

from dataclasses import dataclass
import math

from colour.models import UCS_to_uv, XYZ_to_UCS, XYZ_to_xy, xy_to_Luv_uv, xy_to_UCS_uv
from colour.plotting import (
    plot_planckian_locus_in_chromaticity_diagram_CIE1931,
    plot_planckian_locus_in_chromaticity_diagram_CIE1960UCS,
    plot_planckian_locus_in_chromaticity_diagram_CIE1976UCS,
)
from colour.plotting.tm3018.components import plot_colour_vector_graphic
from colour.quality import colour_fidelity_index_ANSIIESTM3018
from colour.temperature import uv_to_CCT
from matplotlib.path import Path
from matplotlib.patches import PathPatch
import numpy as np

from .app_settings import (
    DEFAULT_LINE_SHADOW_ALPHA,
    DEFAULT_LINE_SHADOW_COLOR,
    DEFAULT_LINE_SHADOW_STYLE,
    DEFAULT_LINE_SHADOW_WIDTH,
    DEFAULT_LINE_SPEC,
    DEFAULT_LINE_WIDTH,
    DEFAULT_REF_LINE_ALPHA,
    DEFAULT_REF_LINE_COLOR,
    DEFAULT_REF_LINE_SPEC,
    DEFAULT_REF_LINE_STYLE,
    DEFAULT_SHADOW_SPEC,
    LineStyleSpec,
    apply_line_style,
)
from .artist_pool import ArtistPool
from .ces import (
    CES_DEFAULT_BLACKBODY_TEMP,
    CES_DEFAULT_ILLUMINANT,
    CES_DEFAULT_REF_MODE,
    CES_ILLUMINANTS,
    CES_REF_MODES,
    clamp_ces_blackbody_temp,
    evaluate_tm30_custom,
    format_tm30_reference_label,
)
from .common import (
    ColourBug1426Workaround,
    diagnose_colorimetry_failure,
    safe_colour_eval,
    spectrum_to_sd_and_xyz,
    validate_colorimetry_series,
)
from .gamut import D65_XY, DEFAULT_GAMUT_OPTIONS, LocusGamutOverlay
from .graph_base import (
    CursorReadout,
    Graph,
    GraphCursor,
    OptionApplyResult,
    XYGraph,
    build_display_option_spec,
    extract_spectrum,
    item_key,
)
from .graph_ces import GraphCES
from .graph_cri import GraphCRI
from .graph_options import (
    build_gamut_option_spec,
    build_illuminants_option_spec,
    build_tm30_reference_option_spec,
)
from .graph_overlay import GraphOverlay
from .illuminants import DEFAULT_ILLUMINANT_OPTIONS, LocusIlluminantsOverlay
from .rainbow_source import DEFAULT_RAINBOW_MODE, get_rainbow_strip
from .tm30_cvg import (
    discover_tm30_cvg_handles,
    extract_tm30_cvg_data,
    handles_attached,
    update_tm30_cvg_handles,
)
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
    'GraphCES',
    'GraphCRI',
    'graph_class_for_type',
]


class GraphLine(XYGraph):
    """Line graph, the most basic of them all."""

    SHADOW_COLOR = DEFAULT_LINE_SHADOW_COLOR
    SHADOW_ALPHA = DEFAULT_LINE_SHADOW_ALPHA
    SHADOW_REF_COLOR = DEFAULT_REF_LINE_COLOR
    SHADOW_REF_ALPHA = DEFAULT_REF_LINE_ALPHA
    SHADOW_REF_LINESTYLE = DEFAULT_REF_LINE_STYLE
    SHADOW_LINESTYLE = DEFAULT_LINE_SHADOW_STYLE
    SHADOW_LINEWIDTH = DEFAULT_LINE_SHADOW_WIDTH

    SUPPORTS_LOG_Y = True

    OPTION_PANELS = XYGraph.make_option_panels(
        show_log_y=True,
        show_shadows_toggle=True,
    )

    def __init__(  # pylint: disable=too-many-arguments
        self, canvas, spectrum=None, additional_items=None, options=None,
        *, current_item=None, reference=None, dark=None, app_settings=None,
    ):
        super().__init__(
            canvas, spectrum, additional_items, options=options,
            current_item=current_item, reference=reference, dark=dark,
            app_settings=app_settings)

        self._line_spec = app_settings.line_spec if app_settings is not None else DEFAULT_LINE_SPEC
        self._ref_spec = (
            app_settings.ref_line_spec if app_settings is not None else DEFAULT_REF_LINE_SPEC
        )
        self._shadow_spec = (
            app_settings.shadow_spec if app_settings is not None else DEFAULT_SHADOW_SPEC
        )

        self._line, = self._axis.plot([], [], zorder=5)
        apply_line_style(self._line, self._line_spec)
        self._shadow_pool = ArtistPool()

        self.update(
            spectrum, additional_items, current_item=current_item, reference=reference, dark=dark
        )

    @property
    def _show_shadows(self) -> bool:
        return bool(self._options.get('display', {}).get('show_shadows', False))

    def _shadow_spec_for(self, is_ref: bool) -> tuple[LineStyleSpec, int]:
        return (self._ref_spec, 3) if is_ref else (self._shadow_spec, 2)

    def _create_shadow(self, _key, payload):
        spec, _use_raw, is_ref = payload
        style_spec, zorder = self._shadow_spec_for(is_ref)
        line, = self._axis.plot([], [], zorder=zorder)
        apply_line_style(line, style_spec)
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

    def _update_shadow_style(self, entry, payload):
        _spec, _use_raw, is_ref = payload
        style_spec, zorder = self._shadow_spec_for(is_ref)
        apply_line_style(entry.artist, style_spec)
        entry.artist.set_zorder(zorder)

    def _sync_shadows(self, spectrum, additional_items):
        """Synchronize optional shadow lines for additional_items."""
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
            style_token = (is_ref, self._ref_spec if is_ref else self._shadow_spec)
            shadow_entries.append(
                (key, (id(spec), use_raw), style_token, (spec, use_raw, is_ref))
            )

        self._shadow_pool.sync(
            shadow_entries,
            create_fn=self._create_shadow,
            update_data_fn=self._update_shadow_data,
            update_style_fn=self._update_shadow_style,
        )

    def apply_app_settings(self, settings) -> bool:
        """Apply updated grid, blackbody, line, reference, and shadow styling settings."""
        changed = super().apply_app_settings(settings)
        new_specs = (settings.line_spec, settings.ref_line_spec, settings.shadow_spec)
        if new_specs == (self._line_spec, self._ref_spec, self._shadow_spec):
            return changed
        self._line_spec, self._ref_spec, self._shadow_spec = new_specs
        apply_line_style(self._line, self._line_spec)
        spectrum, additional_items = self._last_data
        self._sync_shadows(spectrum, additional_items)
        return True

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
        self._set_title_candidates(self._spectrum_title_candidates(spectrum))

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

    SUPPORTS_VISIBLE_BANDS = False
    OPTION_PANELS = XYGraph.make_option_panels()

    def __init__(  # pylint: disable=too-many-arguments
        self,
        canvas,
        spectrum=None,
        additional_items=None,
        options=None,
        *,
        current_item=None,
        reference=None,
        dark=None,
        rainbow_mode: str | None = None,
        rainbow_image_path: str | None = None,
        app_settings=None,
    ):
        super().__init__(
            canvas, spectrum, additional_items, options=options,
            current_item=current_item, reference=reference, dark=dark,
            app_settings=app_settings)

        self._range = None
        self._rainbow_mode = (
            rainbow_mode
            if rainbow_mode is not None
            else (app_settings.rainbow_mode if app_settings is not None else DEFAULT_RAINBOW_MODE)
        )
        raw_path = (
            rainbow_image_path
            if rainbow_image_path is not None
            else (app_settings.rainbow_image_path if app_settings is not None else '')
        )
        self._rainbow_image_path = str(raw_path)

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

        self._line_width = (
            float(app_settings.line_width)
            if app_settings is not None
            else DEFAULT_LINE_WIDTH
        )
        self._line, = self._axis.plot([], [], 'k-', linewidth=self._line_width)

        self.update(
            spectrum, additional_items, current_item=current_item, reference=reference, dark=dark
        )

    def apply_app_settings(self, settings) -> bool:
        """Apply updated grid, blackbody, line width, and rainbow source settings."""
        changed = super().apply_app_settings(settings)
        new_width = float(settings.line_width)
        if new_width != self._line_width:
            self._line_width = new_width
            self._line.set_linewidth(self._line_width)
            changed = True
        if self.set_rainbow_source(settings.rainbow_mode, settings.rainbow_image_path):
            changed = True
        return changed

    def set_rainbow_source(self, mode: str, image_path: str = '') -> bool:
        """Update rainbow strip preset/image and refresh active image data if changed."""
        clean_path = str(image_path)
        if mode == self._rainbow_mode and clean_path == self._rainbow_image_path:
            return False
        self._rainbow_mode = mode
        self._rainbow_image_path = clean_path
        if self._range is not None:
            rainbow = get_rainbow_strip(
                self._range.start,
                self._range.stop,
                mode=self._rainbow_mode,
                image_path=self._rainbow_image_path,
            )
            self._im.set_data(rainbow)
        return True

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
            rainbow = get_rainbow_strip(
                self._range.start,
                self._range.stop,
                mode=self._rainbow_mode,
                image_path=self._rainbow_image_path,
            )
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
        self._set_title_candidates(self._spectrum_title_candidates(spectrum))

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


class LocusGraph(Graph):  # pylint: disable=too-many-instance-attributes
    """Generic locus graph, needs subclassing with a few constants to be useful."""

    OPTION_PANELS = (
        build_display_option_spec(
            show_raw_data_toggle=False,
            show_legend_toggle=True,
            show_shadows_toggle=True,
            show_bb_locus_toggle=True,
            show_isotherms_toggle=True,
        ),
        build_gamut_option_spec(),
        build_illuminants_option_spec(),
    )

    HOVER_HIT_RADIUS_PT = 8.0
    HOVER_MAX_ITEMS = 3

    REQUIRED_CONSTANTS = (
        'PLOT_CALLABLE',  # ~plot_planckian_locus_in_chromaticity_diagram_CIE1931
        'XY_TO_TGT',  # some xy -> target coords callable
        'DEFAULT_TITLE',  # str
        'COORD_NAMES',  # (x_label, y_label) pair for point coordinates
    )

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)

        for name in LocusGraph.REQUIRED_CONSTANTS:
            if name not in cls.__dict__:
                raise TypeError(
                    f"{cls.__name__} must define {name}"
                )

    def __init__(  # pylint: disable=too-many-arguments
        self, canvas, spectrum=None, additional_items=None, options=None,
        *, current_item=None, reference=None, dark=None, app_settings=None,
    ):
        super().__init__(
            canvas, spectrum, additional_items, options=options,
            current_item=current_item, reference=reference, dark=dark,
            app_settings=app_settings)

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

        self._bb_locus_artists, self._isotherm_artists = self._discover_planckian_artists()
        self._sync_planckian_visibility()

        self._point = None  # no point (yet)
        self._notice_text = None
        self._current_point: tuple[float, float] | None = None
        self._current_label: str | None = None
        self._legend = None
        self._legend_handles: tuple[object, ...] = ()
        self._legend_labels: tuple[str, ...] = ()
        self._ref_edge_color = (
            app_settings.ref_line_color
            if app_settings is not None
            else DEFAULT_REF_LINE_COLOR
        )
        self._shadow_pool = ArtistPool()
        self._gamut_overlay = LocusGamutOverlay(
            self._axis, type(self).XY_TO_TGT  # pylint: disable=no-member
        )
        self._illuminants_overlay = LocusIlluminantsOverlay(
            self._axis, type(self).XY_TO_TGT  # pylint: disable=no-member
        )
        self._cursor = GraphCursor(self._axis, canvas=self._canvas)
        self._xlim = self._axis.get_xlim()
        self._ylim = self._axis.get_ylim()

        self.update(
            spectrum, additional_items, current_item=current_item, reference=reference, dark=dark
        )

    def _discover_planckian_artists(self) -> tuple[tuple[object, ...], tuple[object, ...]]:
        isotherm_texts = tuple(
            text for text in self._axis.texts if text.get_text().endswith(('K', 'M'))
        )
        n_iso = len(isotherm_texts)
        collections = list(self._axis.collections)
        if n_iso > 0 and len(collections) >= n_iso + 1:
            return ((collections[-n_iso - 1],), tuple(collections[-n_iso:]) + isotherm_texts)
        return ((), ())

    def _sync_planckian_visibility(self) -> None:
        show_bb = self._show_bb_locus
        for artist in self._bb_locus_artists:
            artist.set_visible(show_bb)
        show_iso = self._show_isotherms
        for artist in self._isotherm_artists:
            artist.set_visible(show_iso)

    @property
    def _show_legend(self) -> bool:
        return bool(self._options.get('display', {}).get('show_legend', True))

    @property
    def _show_shadows(self) -> bool:
        return bool(self._options.get('display', {}).get('show_shadows', False))

    @property
    def _show_bb_locus(self) -> bool:
        return bool(self._options.get('display', {}).get('show_bb_locus', True))

    @property
    def _show_isotherms(self) -> bool:
        return bool(self._options.get('display', {}).get('show_isotherms', True))

    def _gamut_options(self) -> dict[str, bool]:
        raw = self._options.get('gamut', {})
        return {k: bool(raw.get(k, v)) for k, v in DEFAULT_GAMUT_OPTIONS.items()}

    def _illuminants_options(self) -> dict[str, bool]:
        raw = self._options.get('illuminants', {})
        return {k: bool(raw.get(k, v)) for k, v in DEFAULT_ILLUMINANT_OPTIONS.items()}

    def _sync_illuminants_overlay(self) -> None:
        self._illuminants_overlay.sync(self._illuminants_options())

    def _compute_locus_xyz_and_point(self, spectrum):
        """Compute ``(XYZ, target_xy_or_uv, xy)`` for ``spectrum``, or ``None`` if invalid."""
        if spectrum is None or spectrum.series().empty:
            return None

        def _eval():
            sd_xyz = spectrum_to_sd_and_xyz(spectrum)
            if sd_xyz is None:
                return None
            _spd, xyz = sd_xyz
            xy_point = XYZ_to_xy(xyz)
            tgt = type(self).XY_TO_TGT(xy_point)  # pylint: disable=no-member
            if not (
                math.isfinite(tgt[0])
                and math.isfinite(tgt[1])
                and math.isfinite(xy_point[0])
                and math.isfinite(xy_point[1])
            ):
                return None
            return (
                xyz,
                (float(tgt[0]), float(tgt[1])),
                (float(xy_point[0]), float(xy_point[1])),
            )

        return safe_colour_eval(_eval)

    def _compute_locus_point(self, spectrum):
        """Compute target chromaticity coordinates for spectrum, or None if empty."""
        evaluated = self._compute_locus_xyz_and_point(spectrum)
        return None if evaluated is None else evaluated[1]

    def _create_shadow(self, _key, payload):
        spec, is_ref = payload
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
        return coll, {'spec': spec, 'is_ref': is_ref, 'point': None}

    def _update_shadow_data(self, entry, payload):
        spec, _is_ref = payload
        point = self._compute_locus_point(spec)
        if point is None:
            entry.artist.set_offsets(np.empty((0, 2)))
        else:
            entry.artist.set_offsets([[point[0], point[1]]])
        entry.meta['spec'] = spec
        entry.meta['point'] = point

    def _update_shadow_style(self, entry, payload):
        _spec, is_ref = payload
        entry.meta['is_ref'] = is_ref
        if is_ref:
            entry.artist.set_edgecolors(self._ref_edge_color)
            entry.artist.set_linewidths(1.2)
            entry.artist.set_zorder(9)
        else:
            entry.artist.set_edgecolors('#555555')
            entry.artist.set_linewidths(1.0)
            entry.artist.set_zorder(8)

    def _sync_shadows(self, spectrum, additional_items):
        """Synchronize optional solid shadow outlines for additional_items."""
        if not self._show_shadows or (spectrum is None and not additional_items):
            self._shadow_pool.clear()
            return

        primary_key = self._primary_key(spectrum) if spectrum is not None else None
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
            style_token = (is_ref, self._ref_edge_color if is_ref else '#555555')
            shadow_entries.append((key, (id(spec),), style_token, (spec, is_ref)))

        self._shadow_pool.sync(
            shadow_entries,
            create_fn=self._create_shadow,
            update_data_fn=self._update_shadow_data,
            update_style_fn=self._update_shadow_style,
        )

    def apply_app_settings(self, settings) -> bool:
        """Apply updated reference outline color to LocusGraph shadow markers."""
        if settings.ref_line_color == self._ref_edge_color:
            return False
        self._ref_edge_color = settings.ref_line_color
        spectrum, additional_items = self._last_data
        self._sync_shadows(spectrum, additional_items)
        return True

    def _resolve_target_white(self):
        if self._reference is None:
            return (None, ('D65', D65_XY))
        ref_spec = extract_spectrum(self._reference)
        ref_eval = self._compute_locus_xyz_and_point(ref_spec) if ref_spec is not None else None
        if ref_spec is None or ref_eval is None:
            return (None, ('D65', D65_XY))
        return (item_key(self._reference), (f'Ref ({ref_spec.name})', ref_eval[2]))

    def _sync_gamut_overlay(self, spectrum, additional_items) -> None:
        opts = self._gamut_options()
        if not (opts['show_hull'] or opts['white_mix']):
            self._gamut_overlay.sync(opts, [])
            return

        ref_key, target_white = self._resolve_target_white()
        hull_samples = []
        mix_samples = []
        invalid_count = 0
        seen: set[object] = set()
        items = ([] if spectrum is None else [(self._primary_key(spectrum), spectrum)]) + [
            (item_key(it), extract_spectrum(it)) for it in additional_items
        ]
        for key, spec in items:
            if key in seen or spec is None:
                continue
            seen.add(key)
            if spec.series().empty:
                invalid_count += 1
                continue
            evaluated = self._compute_locus_xyz_and_point(spec)
            if evaluated is None:
                invalid_count += 1
                continue
            sample = (spec.name or 'spectrum', evaluated[0], evaluated[1])
            hull_samples.append(sample)
            if ref_key is None or key != ref_key:
                mix_samples.append(sample)

        self._gamut_overlay.sync(
            opts,
            hull_samples,
            mix_samples=mix_samples,
            target_white=target_white,
            invalid_count=invalid_count,
        )

    def _remove_legend(self):
        if self._legend is not None:
            self._legend.remove()
            self._legend = None
        self._legend_handles = ()
        self._legend_labels = ()

    def _sync_legend(self):
        entries = []
        if self._current_point is not None and self._point is not None:
            x_name, y_name = type(self).COORD_NAMES  # pylint: disable=no-member
            entries.append((
                self._point,
                f'{x_name}={self._current_point[0]:.4f}, {y_name}={self._current_point[1]:.4f}',
            ))
        entries.extend(self._gamut_overlay.legend_entries)
        entries.extend(self._illuminants_overlay.legend_entries)
        if not self._show_legend or not entries:
            self._remove_legend()
            return

        handles = tuple(item[0] for item in entries)
        labels = tuple(item[1] for item in entries)
        if self._legend is not None and handles == self._legend_handles:
            if labels != self._legend_labels:
                for text, lbl in zip(self._legend.get_texts(), labels):
                    text.set_text(lbl)
                self._legend_labels = labels
            return

        self._remove_legend()
        self._legend = self._axis.legend(
            list(handles),
            list(labels),
            loc='upper right',
            framealpha=0.8,
            fontsize='small',
            numpoints=1,
        )
        self._legend.set_zorder(15)
        self._legend.set_in_layout(False)
        self._legend_handles = handles
        self._legend_labels = labels

    @staticmethod
    def _format_hover_name(name: str, max_len: int = 28) -> str:
        return name if len(name) <= max_len else name[: max_len - 3] + '...'

    def _hover_candidates(self) -> list[tuple[int, tuple[float, float], str]]:
        candidates: list[tuple[int, tuple[float, float], str]] = []
        if self._current_point is not None and self._current_label:
            candidates.append((0, self._current_point, self._current_label))
        for entry in self._shadow_pool.values():
            pt = entry.meta.get('point')
            spec = entry.meta.get('spec')
            if pt is None or spec is None:
                continue
            base = spec.name or 'spectrum'
            label = f'{base} [Ref]' if entry.meta.get('is_ref') else base
            candidates.append((1, pt, label))
        for label, pt in self._illuminants_overlay.points:
            candidates.append((2, pt, label))
        if self._gamut_overlay.mix_target is not None:
            t_label, pt = self._gamut_overlay.mix_target
            candidates.append((3, pt, f'Mix target: {t_label}'))
        return candidates

    def _hover_labels(self, x: float, y: float) -> list[str]:
        candidates = self._hover_candidates()
        if not candidates:
            return []
        px, py = self._axis.transData.transform((x, y))
        radius_px = self.HOVER_HIT_RADIUS_PT * (float(self._fig.dpi) / 72.0)
        hits: list[tuple[float, int, str]] = []
        for priority, pt, label in candidates:
            cx, cy = self._axis.transData.transform(pt)
            dist_px = math.hypot(float(cx - px), float(cy - py))
            if dist_px <= radius_px:
                hits.append((dist_px, priority, label))
        if not hits:
            return []
        hits.sort(key=lambda item: (item[0], item[1]))
        labels = [self._format_hover_name(h[2]) for h in hits[: self.HOVER_MAX_ITEMS]]
        if len(hits) > self.HOVER_MAX_ITEMS:
            labels.append(f'(+{len(hits) - self.HOVER_MAX_ITEMS} more)')
        return labels

    def _show_notice(self, message: str) -> None:
        if self._notice_text is not None and self._notice_text.axes is self._axis:
            self._notice_text.set_text(message)
            self._notice_text.set_visible(True)
            return
        self._notice_text = self._axis.text(
            0.5,
            0.5,
            message,
            transform=self._axis.transAxes,
            ha='center',
            va='center',
            fontsize=9.5,
            color='#b00020',
            zorder=20,
            bbox={
                'facecolor': 'white',
                'edgecolor': '#cc3333',
                'alpha': 0.92,
                'pad': 7,
            },
        )

    def _hide_notice(self) -> None:
        if self._notice_text is not None:
            self._notice_text.set_visible(False)

    def _clear(self):
        """Hide plotted chromaticity point, clear shadows, sync overlays, and restore title."""
        self._current_point = None
        self._current_label = None
        self._hide_notice()
        if self._point is not None:
            self._point.set_data([], [])
            self._point.set_visible(False)
        self._shadow_pool.clear()
        self._sync_gamut_overlay(None, [])
        self._sync_illuminants_overlay()
        self._sync_legend()
        self._set_title_candidates((self.DEFAULT_TITLE,))  # pylint: disable=no-member

    def on_motion(self, event) -> bool:
        """Show cross-style X/Y cursor, coordinates, and hovered point/shadow labels."""
        if (
            event is None
            or event.inaxes is not self._axis
            or event.xdata is None
            or event.ydata is None
        ):
            return self._cursor.hide()
        x = float(event.xdata)
        y = float(event.ydata)
        if not (math.isfinite(x) and math.isfinite(y)):
            return self._cursor.hide()
        x_name, y_name = type(self).COORD_NAMES  # pylint: disable=no-member
        lines = [f'{x_name}: {x:.4f}', f'{y_name}: {y:.4f}', *self._hover_labels(x, y)]
        readout = CursorReadout(
            x=x,
            y=y,
            text='\n'.join(lines),
            show_dot=False,
            show_vline=True,
            show_hline=True,
        )
        return self._cursor.show(readout)

    def on_leave(self, event=None) -> bool:
        """Hide locus crosshair cursor when pointer leaves the axes."""
        del event
        return self._cursor.hide()

    def destroy(self):
        """Clear cursor, legend, shadows, gamut, and illuminants and destroy locus graph."""
        self._cursor.destroy()
        self._remove_legend()
        self._shadow_pool.clear()
        self._gamut_overlay.destroy()
        self._illuminants_overlay.destroy()
        self._notice_text = None
        super().destroy()

    def _update(self, spectrum, additional_items):
        """Update the graph, but do not redraw."""
        point = self._compute_locus_point(spectrum)
        if point is None:
            self._current_point = None
            self._current_label = None
            if self._point is not None:
                self._point.set_data([], [])
                self._point.set_visible(False)
            raw_spec = self._raw_last_data[0]
            raw_non_empty = raw_spec is not None and not raw_spec.series().empty
            reason = diagnose_colorimetry_failure(
                spectrum,
                vis_min=380.0,
                strictly_positive=False,
                dark_active=self._dark_active,
                raw_non_empty=raw_non_empty,
            )
            self._show_notice(f'Chromaticity unavailable\n({reason})')
            self._sync_shadows(spectrum, additional_items)
            self._sync_gamut_overlay(spectrum, additional_items)
            self._sync_illuminants_overlay()
            self._sync_legend()
            title_spec = (
                raw_spec if (spectrum.series().empty and raw_spec is not None) else spectrum
            )
            self._set_title_candidates(self._spectrum_title_candidates(title_spec))
            self._xlim = self._axis.get_xlim()
            self._ylim = self._axis.get_ylim()
            return

        self._hide_notice()
        self._current_point = (float(point[0]), float(point[1]))
        base_name = spectrum.name or 'Current'
        is_ref = (
            self._reference is not None
            and self._primary_key(spectrum) == item_key(self._reference)
        )
        self._current_label = f'{base_name} [Ref]' if is_ref else base_name
        if self._point is not None:
            self._point.set_data([point[0]], [point[1]])
            self._point.set_visible(True)
        else:
            self._point, = self._axis.plot(
                    [point[0]], [point[1]],
                    marker="o",
                    linestyle="none",
                    color="#F5F5F5",
                    markeredgecolor="#333333",
                    markeredgewidth=1.2,
                    markersize=6.75,
                    zorder=10)

        self._sync_shadows(spectrum, additional_items)
        self._sync_gamut_overlay(spectrum, additional_items)
        self._sync_illuminants_overlay()
        self._sync_legend()

        self._set_title_candidates(self._spectrum_title_candidates(spectrum))

        self._xlim = self._axis.get_xlim()
        self._ylim = self._axis.get_ylim()

    def apply_options(self, key: str, options: dict) -> OptionApplyResult:
        """Toggle display, gamut, or illuminant overlays on option changes."""
        prev_shadows = self._show_shadows
        prev_legend = self._show_legend
        prev_bb = self._show_bb_locus
        prev_iso = self._show_isotherms
        prev_gamut = self._gamut_options()
        prev_illum = self._illuminants_options()
        base_res = super().apply_options(key, options)
        if key == 'display':
            redraw = base_res.redraw
            if not base_res.redraw and self._show_shadows != prev_shadows:
                spectrum, additional_items = self._last_data
                self._sync_shadows(spectrum, additional_items)
                redraw = True
            if not base_res.redraw and self._show_legend != prev_legend:
                self._sync_legend()
                redraw = True
            if self._show_bb_locus != prev_bb or self._show_isotherms != prev_iso:
                self._sync_planckian_visibility()
                redraw = True
            return OptionApplyResult(redraw=redraw)
        if key == 'gamut' and self._gamut_options() != prev_gamut:
            spectrum, additional_items = self._last_data
            self._sync_gamut_overlay(spectrum, additional_items)
            self._sync_legend()
            return OptionApplyResult(redraw=True)
        if key == 'illuminants' and self._illuminants_options() != prev_illum:
            self._sync_illuminants_overlay()
            self._sync_legend()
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
    COORD_NAMES = ('x', 'y')


class GraphCIE1960UCS(LocusGraph):
    """CIE1960UCS locus graph."""

    PLOT_CALLABLE = plot_planckian_locus_in_chromaticity_diagram_CIE1960UCS
    XY_TO_TGT = xy_to_UCS_uv
    DEFAULT_TITLE = 'CIE1960UCS'
    COORD_NAMES = ('u', 'v')


class GraphCIE1976UCS(LocusGraph):
    """CIE1976UCS locus graph."""

    PLOT_CALLABLE = plot_planckian_locus_in_chromaticity_diagram_CIE1976UCS
    XY_TO_TGT = xy_to_Luv_uv
    DEFAULT_TITLE = 'CIE1976UCS'
    COORD_NAMES = ("u'", "v'")


@dataclass(frozen=True)
class _TM30Eval:
    """Outcome of evaluating a spectrum for ANSI/IES TM-30-18 display."""

    spec_full: object | None
    error: str | None = None


class GraphTM3018(Graph):
    """TM3018 graph."""

    DEFAULT_TITLE = 'TM-30-18'
    OPTION_PANELS = (
        build_display_option_spec(show_raw_data_toggle=False),
        build_tm30_reference_option_spec(show_adapt_toggle=False),
    )
    _TM30_MIN_CCT = 1000.0
    _TM30_MAX_CCT = 10000.0
    _TM30_MIN_RF = 50.0
    _MAX_REF_LABEL_LEN = 28

    def __init__(  # pylint: disable=too-many-arguments
        self, canvas, spectrum=None, additional_items=None, options=None,
        *, current_item=None, reference=None, dark=None, app_settings=None,
    ):
        super().__init__(
            canvas, spectrum, additional_items, options=options,
            current_item=current_item, reference=reference, dark=dark,
            app_settings=app_settings)

        self._kwargs = {
                'annotate_kwargs': {'annotate': False},
                'transparent_background': False,
                'show': False,
                'axes': self._axis,
                'figure': self._fig,
                'tight_layout': False,
        }

        self._xlim = (-1.5, 1.5)
        self._ylim = (-1.5, 1.5)
        self._cvg_handles = None
        self._unmanaged_cvg = False
        self._placeholder_text = None
        self._tm30_cache = None

        self.update(
            spectrum, additional_items, current_item=current_item, reference=reference, dark=dark
        )

    @property
    def _ref_mode(self) -> str:
        raw_mode = self._options.get('tm30_reference', {}).get(
            'ref_mode', CES_DEFAULT_REF_MODE
        )
        return raw_mode if raw_mode in CES_REF_MODES else CES_DEFAULT_REF_MODE

    @property
    def _ref_illuminant(self) -> str:
        raw_illum = self._options.get('tm30_reference', {}).get(
            'illuminant', CES_DEFAULT_ILLUMINANT
        )
        return raw_illum if raw_illum in CES_ILLUMINANTS else CES_DEFAULT_ILLUMINANT

    @property
    def _ref_blackbody_temp(self) -> int:
        return clamp_ces_blackbody_temp(
            self._options.get('tm30_reference', {}).get(
                'blackbody_temp', CES_DEFAULT_BLACKBODY_TEMP
            )
        )

    @property
    def _ref_option_sig(self) -> tuple[str, str | None, int | None]:
        mode = self._ref_mode
        illum = self._ref_illuminant if mode == 'illuminant' else None
        bb_temp = self._ref_blackbody_temp if mode == 'blackbody' else None
        return (mode, illum, bb_temp)

    def _reference_spectrum(self):
        return extract_spectrum(self._reference) if self._reference is not None else None

    def _active_reference_label(self) -> str | None:
        return format_tm30_reference_label(
            self._ref_mode,
            illuminant=self._ref_illuminant,
            blackbody_temp=self._ref_blackbody_temp,
            ref_spectrum=self._reference_spectrum() if self._ref_mode == 'history' else None,
            adapt=True,
            max_len=self._MAX_REF_LABEL_LEN,
        )

    def _ensure_placeholder_text(self, text: str, color: str) -> None:
        if (
            self._placeholder_text is not None
            and self._placeholder_text.axes is self._axis
        ):
            self._placeholder_text.set_text(text)
            self._placeholder_text.set_color(color)
            self._placeholder_text.set_visible(True)
            return
        self._placeholder_text = self._axis.text(
            0.5,
            0.5,
            text,
            ha='center',
            va='center',
            fontsize=13,
            color=color,
            transform=self._axis.transAxes,
            bbox={'facecolor': 'white', 'alpha': 0.9, 'pad': 14},
            zorder=100,
        )

    def _show_placeholder(
        self, text: str, *, color: str, title: str | tuple[str, ...]
    ) -> None:
        if handles_attached(self._axis, self._cvg_handles):
            for artist in self._cvg_handles.all_artists:
                artist.set_visible(False)
        elif (
            self._unmanaged_cvg
            or self._placeholder_text is None
            or self._placeholder_text.axes is not self._axis
        ):
            self._axis.clear()
            self._cvg_handles = None
            self._unmanaged_cvg = False
            self._placeholder_text = None

        self._ensure_placeholder_text(text, color)
        self._axis.axis('off')
        self._axis.set_aspect('auto')
        self._set_title_candidates((title,) if isinstance(title, str) else title)
        self._axis.set_xlim(*self._xlim)
        self._axis.set_ylim(*self._ylim)

    def _clear(self):
        """Hide/clear TM30 graphic and show an empty-state placeholder."""
        self._show_placeholder('No data', color='gray', title=self.DEFAULT_TITLE)

    @staticmethod
    def _format_tm30_threshold_error(rf: float | None, cct: float | None) -> str:
        rf_str = f'{rf:.2f}' if rf is not None and math.isfinite(rf) else 'n/a'
        cct_str = f'{cct:.0f}' if cct is not None and math.isfinite(cct) else 'n/a'
        return f'$R_f$={rf_str} (need $\\geq 50$), CCT={cct_str} (need 1-10K)'

    @classmethod
    def _validate_tm30_series(cls, series, *, dark_active: bool = False) -> str | None:
        err = validate_colorimetry_series(series, vis_min=360.0, dark_active=dark_active)
        return f'TM-30 unavailable\n({err})' if err is not None else None

    @staticmethod
    def _spec_full_metrics_finite(spec_full) -> bool:
        for attr in ('R_g', 'D_uv'):
            if hasattr(spec_full, attr):
                try:
                    if not math.isfinite(float(getattr(spec_full, attr))):
                        return False
                except (TypeError, ValueError):
                    return False
        for attr in ('averages_test', 'averages_reference'):
            if hasattr(spec_full, attr):
                arr = np.asarray(getattr(spec_full, attr), dtype=np.float64)
                if not np.all(np.isfinite(arr)):
                    return False
        if hasattr(spec_full, 'average_norms'):
            norms = np.asarray(spec_full.average_norms, dtype=np.float64)
            if not (np.all(np.isfinite(norms)) and np.all(norms > 0.0)):
                return False
        return True

    @classmethod
    def _validate_spec_full(cls, spec_full, fallback_cct: float) -> _TM30Eval:
        try:
            rf = float(spec_full.R_f)
            spec_cct = float(getattr(spec_full, 'CCT', fallback_cct))
        except (AttributeError, TypeError, ValueError):
            return _TM30Eval(
                spec_full=None,
                error=cls._format_tm30_threshold_error(None, fallback_cct),
            )

        if not math.isfinite(spec_cct):
            spec_cct = fallback_cct
        if (
            not math.isfinite(rf)
            or rf < cls._TM30_MIN_RF
            or not math.isfinite(spec_cct)
            or spec_cct < cls._TM30_MIN_CCT
            or spec_cct > cls._TM30_MAX_CCT
        ):
            return _TM30Eval(
                spec_full=None,
                error=cls._format_tm30_threshold_error(rf, spec_cct),
            )

        if not cls._spec_full_metrics_finite(spec_full):
            return _TM30Eval(
                spec_full=None,
                error=cls._format_tm30_threshold_error(rf, spec_cct),
            )

        return _TM30Eval(spec_full=spec_full, error=None)

    def _evaluate_tm30_inner(self, spectrum, *, dark_active: bool = False) -> _TM30Eval:
        sd_xyz = spectrum_to_sd_and_xyz(spectrum, strictly_positive=True)
        if sd_xyz is None:
            reason = (
                'non-positive tristimulus XYZ — check dark'
                if dark_active
                else 'non-positive tristimulus XYZ'
            )
            return _TM30Eval(spec_full=None, error=f'TM-30 unavailable\n({reason})')
        spd, xyz = sd_xyz

        uv = UCS_to_uv(XYZ_to_UCS(xyz))
        cct_val, _duv = uv_to_CCT(
            uv, method='Ohno 2013', start=1000, end=25000
        )
        cct = float(cct_val)
        if (
            not math.isfinite(cct)
            or cct < self._TM30_MIN_CCT
            or cct > self._TM30_MAX_CCT
        ):
            return _TM30Eval(
                spec_full=None,
                error=self._format_tm30_threshold_error(None, cct),
            )

        spec_full = colour_fidelity_index_ANSIIESTM3018(spd, True)
        return self._validate_spec_full(spec_full, cct)

    def _evaluate_tm30(self, spectrum, *, dark_active: bool = False) -> _TM30Eval:
        result = safe_colour_eval(
            lambda: self._evaluate_tm30_inner(spectrum, dark_active=dark_active)
        )
        if result is None:
            return _TM30Eval(
                spec_full=None, error='TM-30 unavailable for this spectrum'
            )
        return result

    def _compute_tm30(self, spectrum) -> _TM30Eval:
        series = spectrum.series()
        dark_active = self._dark_active
        ref_mode, ref_illum, ref_bb = self._ref_option_sig
        ref_spec = self._reference_spectrum() if ref_mode == 'history' else None
        ref_series_sig = None
        if ref_spec is not None:
            ref_series = ref_spec.series()
            ref_series_sig = (ref_series.wavelengths.tobytes(), ref_series.values.tobytes())
        cache_key = (
            (series.wavelengths.tobytes(), series.values.tobytes()),
            ref_mode,
            ref_illum,
            ref_bb,
            ref_series_sig,
            dark_active,
        )
        if self._tm30_cache is not None and self._tm30_cache[0] == cache_key:
            return self._tm30_cache[1]

        if ref_mode == 'auto':
            series_err = self._validate_tm30_series(series, dark_active=dark_active)
            if series_err is not None:
                result = _TM30Eval(spec_full=None, error=series_err)
            else:
                result = self._evaluate_tm30(spectrum, dark_active=dark_active)
        else:
            spec_full, err = evaluate_tm30_custom(
                spectrum,
                ref_mode=ref_mode,
                ref_illuminant=self._ref_illuminant,
                ref_blackbody_temp=self._ref_blackbody_temp,
                ref_spectrum=ref_spec,
                dark_active=dark_active,
            )
            result = _TM30Eval(spec_full=spec_full, error=err)

        self._tm30_cache = (cache_key, result)
        return result

    def _update(self, spectrum, additional_items):
        """Update the graph incrementally when possible, without redrawing."""
        if spectrum.series().empty:
            raw_spec = self._raw_last_data[0]
            if self._dark_active and raw_spec is not None and not raw_spec.series().empty:
                self._show_placeholder(
                    'TM-30 unavailable\n(no wavelength overlap with dark)',
                    color='red',
                    title=self._spectrum_title_candidates(raw_spec, dark_active=True),
                )
                return
            self._clear()
            return

        title_candidates = self._spectrum_title_candidates(spectrum)
        if self._ref_mode == 'history':
            ref_spec = self._reference_spectrum()
            if ref_spec is None or ref_spec.series().empty:
                self._show_placeholder(
                    'No reference spectrum selected in History',
                    color='gray',
                    title=title_candidates,
                )
                return

        result = self._compute_tm30(spectrum)
        if result.error is not None or result.spec_full is None:
            self._show_placeholder(
                result.error or self._format_tm30_threshold_error(None, None),
                color='red',
                title=title_candidates,
            )
            return

        ref_label = self._active_reference_label()
        extra_lines = (f'Ref: {ref_label}',) if ref_label else ()
        spec_full = result.spec_full
        cvg_data = extract_tm30_cvg_data(spec_full)
        if cvg_data is not None and handles_attached(self._axis, self._cvg_handles):
            if (
                self._placeholder_text is not None
                and self._placeholder_text.axes is self._axis
            ):
                self._placeholder_text.set_visible(False)
            fitted = self._fit_title(title_candidates, extra_lines=extra_lines)
            if update_tm30_cvg_handles(
                self._axis,
                self._cvg_handles,
                cvg_data,
                title=fitted,
                xlim=self._xlim,
                ylim=self._ylim,
            ):
                self._set_title_candidates(title_candidates, extra_lines=extra_lines)
                return

        self._axis.clear()
        self._cvg_handles = None
        self._placeholder_text = None
        with ColourBug1426Workaround():
            plot_colour_vector_graphic(spec_full, **self._kwargs)
        self._axis.set_xlim(*self._xlim)
        self._axis.set_ylim(*self._ylim)
        self._set_title_candidates(title_candidates, extra_lines=extra_lines)

        self._cvg_handles = (
            discover_tm30_cvg_handles(self._axis, cvg_data)
            if cvg_data is not None
            else None
        )
        self._unmanaged_cvg = self._cvg_handles is None

    def apply_options(self, key: str, options: dict) -> OptionApplyResult:
        """Re-evaluate TM-30 graphic when shared reference or dark options change."""
        prev_sig = self._ref_option_sig
        base_res = super().apply_options(key, options)
        if base_res.redraw:
            return base_res
        if key == 'tm30_reference' and self._ref_option_sig != prev_sig:
            self._reupdate_from_last_data()
            return OptionApplyResult(redraw=True)
        return OptionApplyResult()

    def destroy(self):
        """Reset TM-30 artist handles and cache, then destroy graph."""
        self._cvg_handles = None
        self._unmanaged_cvg = False
        self._placeholder_text = None
        self._tm30_cache = None
        super().destroy()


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
        case GraphType.CES:
            return GraphCES
        case GraphType.CRI:
            return GraphCRI
        case GraphType.OVERLAY:
            return GraphOverlay
        case _:
            raise ValueError(f"Unsupported graph type: {t!r}")
