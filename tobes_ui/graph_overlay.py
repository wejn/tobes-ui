"""Overlay graph supporting multi-spectrum rendering and reference scaling."""

# pylint: disable=too-many-lines

import math

import matplotlib.colors as mcolors
from matplotlib.font_manager import FontProperties
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
import numpy as np

from .app_settings import (
    DEFAULT_GUIDE_SPEC,
    DEFAULT_INACTIVE_SPEC,
    DEFAULT_LINE_SPEC,
    DEFAULT_REF_LINE_SPEC,
    apply_line_style,
)
from .artist_pool import (
    ArtistPool,
    ColorAllocator,
    DEFAULT_OVERLAY_PALETTE,
    overlay_palette_colors,
)
from .controls.reference_scale import ReferenceScaleControl
from .graph_base import (
    CursorReadout,
    CursorRow,
    Graph,
    OptionApplyResult,
    XYGraph,
    extract_spectrum,
    format_cursor_value,
    format_cursor_wavelength,
    item_key,
    nearest_series_point,
)
from .graph_options import (
    OptionSpec, build_display_option_spec, build_overlays_option_spec,
    build_x_axis_option_spec, build_y_axis_option_spec,
)
from .reference_overlays import blackbody_area_scale, blackbody_normalized_at
from .reference_scaling import (
    REFERENCE_FREE_MODES,
    VALID_REFERENCE_MODES,
    eval_window_at_wavelength,
    scale_series_against_reference,
)
from .spectrometer import SpectrumSeries


class GraphOverlay(XYGraph):  # pylint: disable=too-many-instance-attributes
    """Overlay graph plotting multiple visible spectra with optional reference scaling."""

    DEFAULT_TITLE = 'Overlay'
    MIXED_YLABEL = 'mixed'
    MAX_LEGEND_ITEMS = 10
    MAX_LABEL_LEN = 32
    MAX_CURSOR_LABEL_LEN = 20
    HOVER_HIT_RADIUS_PT = 12.0
    LINE_WIDTH = 1.0
    DIMMED_ALPHA = 0.5
    REFERENCE_COLOR = '#111111'
    LEGEND_FONT_SIZE = 'small'
    LEGEND_LABEL_SPACING = 0.3
    LEGEND_BORDER_PAD = 0.35
    LEGEND_HANDLE_TEXT_PAD = 0.5
    _LEGEND_MAX_HEIGHT_FRACTION = 0.85
    _LEGEND_OVERHEAD_EM = 1.6
    _LEGEND_ROW_EM = 1.45
    _AXES_MARGIN_EM = 6.5
    SUPPORTS_LOG_Y = True
    SUPPORTS_INCLUDE_REF = True
    BLACKBODY_MODES: frozenset[str] = frozenset({'none', 'peak', 'area', 'match'})
    OPTION_PANELS = (
        build_x_axis_option_spec(show_include_ref=True),
        build_y_axis_option_spec(show_log=True, show_include_ref=True, shared=False),
        OptionSpec(
            key='reference_scale',
            control_cls=ReferenceScaleControl,
            title='Transform',
            shared=True,
            managed_keys=frozenset({'mode', 'wavelength', 'delta'}),
            default={'mode': 'none', 'wavelength': 550, 'delta': 0.0},
        ),
        build_display_option_spec(show_legend_toggle=True),
        build_overlays_option_spec(show_bands_toggle=True),
    )

    def __init__(  # pylint: disable=too-many-arguments
        self, canvas, spectrum=None, additional_items=None, options=None,
        *, current_item=None, reference=None, dark=None, app_settings=None,
    ):
        super().__init__(
            canvas, spectrum, additional_items, options=options,
            current_item=current_item, reference=reference, dark=dark,
            app_settings=app_settings)
        self._line_pool = ArtistPool()
        self._palette_name = (
            app_settings.overlay_palette
            if app_settings is not None
            else DEFAULT_OVERLAY_PALETTE
        )
        self._color_allocator = ColorAllocator(overlay_palette_colors(self._palette_name))
        s = app_settings
        self._current_spec = s.line_spec if s is not None else DEFAULT_LINE_SPEC
        self._ref_spec = s.ref_line_spec if s is not None else DEFAULT_REF_LINE_SPEC
        self._inactive_spec = s.overlay_inactive_spec if s is not None else DEFAULT_INACTIVE_SPEC
        self._guide_spec = s.guide_spec if s is not None else DEFAULT_GUIDE_SPEC
        self._plotted_series: dict[object, SpectrumSeries] = {}
        self._ref_series: SpectrumSeries | None = None
        self._scale_ref_series: SpectrumSeries | None = None
        self._scale_ref_base_series: SpectrumSeries | None = None
        self._scale_ref_key = None
        self._ref_bounds = None
        self._scaling_active: bool = False
        self._using_current_ref: bool = False
        self._inspecting_dark: bool = False
        self._omitted_count: int = 0
        self._legend = None
        self._legend_signature = None
        self._ratio_guide = self._axis.axhline(1.0, zorder=1, visible=False)
        self._match_guide = self._axis.axvline(550.0, zorder=1, visible=False)
        self._match_band = Rectangle(
            (550.0, 0.0), 0.0, 1.0, transform=self._axis.get_xaxis_transform(),
            linewidth=0.0, zorder=0, visible=False,
        )
        self._axis.add_patch(self._match_band)
        self._apply_guide_style()
        self.update(
            spectrum, additional_items, current_item=current_item, reference=reference, dark=dark
        )

    def _apply_guide_style(self) -> None:
        for guide in (self._ratio_guide, self._match_guide):
            apply_line_style(guide, self._guide_spec)
        self._match_band.set_facecolor(self._guide_spec.color)
        self._match_band.set_alpha(min(0.25, self._guide_spec.alpha * 0.3))

    def apply_app_settings(self, settings) -> bool:
        """Apply updated grid, blackbody, palette, line, reference, inactive, and guide styles."""
        changed = super().apply_app_settings(settings)
        if settings.guide_spec != self._guide_spec:
            self._guide_spec = settings.guide_spec
            self._apply_guide_style()
            changed = True

        palette_changed = settings.overlay_palette != self._palette_name
        if palette_changed:
            self._palette_name = settings.overlay_palette
            self._color_allocator.set_palette(overlay_palette_colors(self._palette_name))
            for entry in self._line_pool.values():
                slot, color = self._color_allocator.acquire()
                entry.meta['color_slot'] = slot
                entry.meta['color'] = color

        new_specs = (settings.line_spec, settings.ref_line_spec, settings.overlay_inactive_spec)
        styles_changed = new_specs != (self._current_spec, self._ref_spec, self._inactive_spec)
        if styles_changed:
            self._current_spec, self._ref_spec, self._inactive_spec = new_specs

        if palette_changed or styles_changed:
            for entry in self._line_pool.values():
                payload = {
                    'item': entry.meta['item'],
                    'is_current': entry.meta['is_current'],
                    'is_ref': entry.meta['is_ref'],
                    'is_dark': entry.meta.get('is_dark', False),
                }
                self._update_line_style(entry, payload)
                entry.style_token = self._style_token_for(payload['is_current'], payload['is_ref'])
            self._sync_legend()
            changed = True
        return changed

    def item_colors(self) -> dict[int, str]:
        """Return rendered hex colors keyed by item UID for plotted overlay curves."""
        return {
            key: mcolors.to_hex(entry.artist.get_color())
            for key, entry in self._line_pool.items()
            if isinstance(key, int)
            and (series := self._plotted_series.get(key)) is not None
            and not series.empty
        }

    def _style_token_for(self, is_current: bool, is_ref: bool) -> tuple:
        if is_ref:
            return (is_current, True, self._ref_spec, self._palette_name)
        spec = self._current_spec if is_current else self._inactive_spec
        return (is_current, False, spec.linestyle, spec.alpha, spec.linewidth, self._palette_name)

    @property
    def _show_legend(self) -> bool:
        return bool(self._options.get('display', {}).get('show_legend', True))

    @property
    def _ref_mode(self) -> str:
        mode = str(self._options.get('reference_scale', {}).get('mode', 'none'))
        return mode if mode in VALID_REFERENCE_MODES else 'none'

    @property
    def _effective_ref_mode(self) -> str:
        return self._ref_mode if getattr(self, '_scaling_active', False) else 'none'

    @property
    def _match_wavelength(self) -> float:
        raw = self._options.get('reference_scale', {}).get('wavelength', 550)
        try:
            val = float(raw)
        except (TypeError, ValueError):
            return 550.0
        return val if math.isfinite(val) else 550.0

    @property
    def _match_delta(self) -> float:
        raw = self._options.get('reference_scale', {}).get('delta', 0.0)
        try:
            val = float(raw)
        except (TypeError, ValueError):
            return 0.0
        return max(0.0, val) if math.isfinite(val) else 0.0

    @property
    def _ref_option_sig(self) -> tuple[str, float | None, float | None]:
        mode = self._ref_mode
        if mode == 'match':
            return (mode, self._match_wavelength, self._match_delta)
        return (mode, None, None)

    def _reset_overlay_artists(self):
        self._line_pool.clear(remove_fn=self._remove_line)
        self._plotted_series.clear()
        self._ref_series = None
        self._scale_ref_series = None
        self._scale_ref_base_series = None
        self._scale_ref_key = None
        self._ref_bounds = None
        self._scaling_active = False
        self._using_current_ref = False
        self._inspecting_dark = False
        self._omitted_count = 0
        self._title_candidates = ()
        self._title_extra_lines = ()
        if self._legend is not None:
            self._legend.remove()
            self._legend = None
        self._legend_signature = None
        self._ratio_guide.set_visible(False)
        self._match_guide.set_visible(False)
        self._match_band.set_visible(False)

    def _clear(self):
        """Clear overlay curves, legend, and reference guide lines."""
        self._reset_overlay_artists()
        self._reset_xy_state()

    def destroy(self):
        """Release pool resources and destroy overlay graph."""
        self._reset_overlay_artists()
        super().destroy()

    def _on_resize(self, _event=None) -> None:
        self._sync_legend()
        super()._on_resize(_event)
        self._overlay_layer.refresh_band_labels()

    def _small_font_px(self) -> float:
        dpi = float(getattr(self._fig, 'dpi', 0.0) or 0.0)
        return FontProperties(size=self.LEGEND_FONT_SIZE).get_size_in_points() * dpi / 72.0

    def _available_axes_height_px(self) -> float | None:
        dpi = float(getattr(self._fig, 'dpi', 0.0) or 0.0)
        fig_bbox = getattr(self._fig, 'bbox', None)
        fig_h = float(fig_bbox.height) if fig_bbox is not None else 0.0
        if not (math.isfinite(dpi) and dpi > 0.0 and math.isfinite(fig_h) and fig_h > 0.0):
            return None
        if self._fig.get_layout_engine() is not None:
            return max(0.0, fig_h - self._AXES_MARGIN_EM * self._small_font_px())
        ax_bbox = getattr(self._axis, 'bbox', None)
        ax_h = float(ax_bbox.height) if ax_bbox is not None else 0.0
        return ax_h if (math.isfinite(ax_h) and ax_h > 0.0) else None

    def _max_visible_rows(self, total_items: int, *, extra_rows: int = 0) -> int:
        if total_items <= 0:
            return 0
        avail_h = self._available_axes_height_px()
        if avail_h is None:
            return min(total_items, self.MAX_LEGEND_ITEMS)
        font_px = self._small_font_px()
        budget_h = avail_h * self._LEGEND_MAX_HEIGHT_FRACTION
        overhead_px = self._LEGEND_OVERHEAD_EM * font_px
        row_px = self._LEGEND_ROW_EM * font_px
        max_lines = max(0, int((budget_h - overhead_px) // row_px))
        usable_lines = max_lines - extra_rows
        if usable_lines <= 0:
            return 0
        if total_items <= usable_lines and total_items <= self.MAX_LEGEND_ITEMS:
            return total_items
        if usable_lines < 2:
            return 0
        return min(self.MAX_LEGEND_ITEMS, usable_lines - 1)

    def _create_line(self, _key, payload):
        slot, color = self._color_allocator.acquire()
        line, = self._axis.plot(
            [], [], color=color, linewidth=self.LINE_WIDTH, linestyle='-'
        )
        return line, {
            'color_slot': slot,
            'color': color,
            'item': payload['item'],
            'spec': payload['spec'],
            'ref_spec': payload['ref_spec'],
            'scaling_applied': False,
            'is_current': payload['is_current'],
            'is_ref': payload['is_ref'],
            'is_dark': payload['is_dark'],
        }

    def _remove_line(self, entry):
        entry.artist.remove()
        self._color_allocator.release(entry.meta['color_slot'])
        self._plotted_series.pop(entry.key, None)

    def _update_line_data(self, entry, payload):
        spec = payload['spec']
        scaled, applied = scale_series_against_reference(
            spec.series(raw=payload['use_raw']),
            payload['ref_series'],
            mode=payload['ref_mode'],
            match_wavelength=payload['match_wl'],
            match_delta=payload['match_delta'],
        )
        self._plotted_series[entry.key] = scaled
        if scaled.empty:
            entry.artist.set_data([], [])
        else:
            entry.artist.set_data(scaled.wavelengths, scaled.values)
        entry.meta['item'] = payload['item']
        entry.meta['spec'] = spec
        entry.meta['ref_spec'] = payload['ref_spec']
        entry.meta['scaling_applied'] = applied

    def _update_line_style(self, entry, payload):
        is_current = payload['is_current']
        is_ref = payload['is_ref']
        if is_ref:
            apply_line_style(entry.artist, self._ref_spec, apply_color=True)
            zorder = 5 if is_current else 4
        elif is_current:
            entry.artist.set_color(entry.meta['color'])
            apply_line_style(entry.artist, self._current_spec, apply_color=False)
            zorder = 5
        else:
            entry.artist.set_color(entry.meta['color'])
            apply_line_style(entry.artist, self._inactive_spec, apply_color=False)
            zorder = 3
        entry.artist.set_zorder(zorder)
        entry.meta['item'] = payload['item']
        entry.meta['is_current'] = is_current
        entry.meta['is_ref'] = is_ref
        entry.meta['is_dark'] = payload['is_dark']

    def _collect_visible_items(self, spectrum, additional_items, use_raw):
        candidates = [(self._primary_key(spectrum), self._current_item, spectrum, True)]
        for item in additional_items:
            spec = extract_spectrum(item)
            if spec is not None:
                candidates.append((item_key(item), item, spec, False))

        omit_dark = self._subtract_dark and self._dark is not None
        visible = []
        seen = set()
        for key, item, spec, is_current in candidates:
            if key in seen:
                continue
            seen.add(key)
            if omit_dark and not is_current and self._is_dark_entry(spec, key):
                continue
            if not spec.series(raw=use_raw).empty:
                visible.append((key, item, spec, is_current))
        return visible

    @classmethod
    def _resolve_base_ylabel(cls, visible_items) -> str:
        units = {
            spec.y_axis or cls.DEFAULT_YLABEL
            for _key, _item, spec, _is_current in visible_items
        }
        if len(units) == 1:
            return next(iter(units))
        return cls.MIXED_YLABEL

    def _format_match_wl(self) -> str:
        delta = self._match_delta
        if delta > 0.0:
            return f'{self._match_wavelength:g}±{delta:g}'
        return f'{self._match_wavelength:g}'

    def _inactive_ylabel(
        self, base_ylabel: str, ref_mode: str, ref_spec, ref_base_empty: bool
    ) -> str:
        if ref_mode in REFERENCE_FREE_MODES:
            return base_ylabel
        if ref_spec is None or ref_base_empty:
            return f'{base_ylabel} (no reference)'
        if ref_mode == 'match':
            return f'{base_ylabel} (no ref @ {self._format_match_wl()} nm)'
        return f'{base_ylabel} (invalid reference)'

    def _resolve_active_ylabel(self, base_ylabel: str, ref_mode: str, ref_spec) -> str:
        fixed_labels = {
            'peak': 'Normalized intensity (peak = 1)',
            'area': 'Normalized intensity (area = 1, nm⁻¹)',
        }
        if ref_mode in fixed_labels:
            return fixed_labels[ref_mode]
        ref_unit = ref_spec.y_axis or self.DEFAULT_YLABEL if ref_spec is not None else base_ylabel
        mixed = (base_ylabel == self.MIXED_YLABEL) or (base_ylabel != ref_unit)
        using_cur = self._using_current_ref
        if ref_mode == 'ratio':
            parts = ['current = 1.0' if using_cur else 'ref = 1.0']
            if mixed:
                parts.append('mixed units')
            return f"Relative intensity ({', '.join(parts)})"
        if ref_mode == 'absorbance':
            parts = ['OD', *(['ref = current'] if using_cur else []),
                     *(['mixed units'] if mixed else [])]
            return f"Absorbance ({', '.join(parts)})"
        unit = self.MIXED_YLABEL if mixed else base_ylabel
        if ref_mode == 'difference':
            return f"{unit} (I − {'current' if using_cur else 'ref'})"
        target = ' to current' if using_cur else ''
        return f'{unit} (matched{target} @ {self._format_match_wl()} nm)'

    def _resolve_ylabel(
        self, visible_items, ref_spec, scaling_active, *, ref_base_empty: bool = False
    ) -> str:
        base_ylabel = self._resolve_base_ylabel(visible_items)
        ref_mode = self._ref_mode
        if self._inspecting_dark:
            return f'{base_ylabel} (inspecting dark)'
        if ref_mode == 'none':
            return base_ylabel
        if not scaling_active:
            return self._inactive_ylabel(base_ylabel, ref_mode, ref_spec, ref_base_empty)
        return self._resolve_active_ylabel(base_ylabel, ref_mode, ref_spec)

    def _compute_ref_series(
        self, ref_key, ref_base_series, ref_series, *, mode: str | None = None
    ) -> SpectrumSeries | None:
        if ref_key is not None and ref_key in self._plotted_series:
            series = self._plotted_series[ref_key]
            return None if series.empty else series
        if ref_base_series is not None and not ref_base_series.empty:
            ref_scaled, _ = scale_series_against_reference(
                ref_base_series,
                ref_series,
                mode=self._ref_mode if mode is None else mode,
                match_wavelength=self._match_wavelength,
                match_delta=self._match_delta,
            )
            return None if ref_scaled.empty else ref_scaled
        return None

    @staticmethod
    def _format_exposure_ms(time_ms: float) -> str:
        t = float(time_ms)
        if t >= 0.1 and abs(t - round(t, 1)) <= 1e-4:
            return f'{t:.1f} ms'
        return f'{t:.6g} ms'

    def _current_no_dark_overlap(self, spectrum, use_raw: bool) -> bool:
        raw_spectrum = self._raw_last_data[0]
        return bool(
            self._subtract_dark
            and self._dark is not None
            and raw_spectrum is not None
            and not raw_spectrum.series(raw=use_raw).empty
            and spectrum.series(raw=use_raw).empty
        )

    @classmethod
    def _title_exposure_parts(cls, visible_items) -> tuple[str, str]:
        raw_times = [spec.time for _k, _item, spec, _cur in visible_items]
        if all(t is None for t in raw_times):
            return '', ''
        if any(t is None for t in raw_times):
            return ', mixed exposures', ', mixed exp.'
        times = [float(t) for t in raw_times]
        if any(not math.isfinite(t) for t in times) or (max(times) - min(times)) > 1e-4:
            return ', mixed exposures', ', mixed exp.'
        exp_str = f', {cls._format_exposure_ms(times[0])}'
        return exp_str, exp_str

    def _build_title_candidates(
        self,
        visible_items,
        *,
        n_plotted: int,
        dark_active: bool,
        current_no_dark_overlap: bool = False,
    ) -> tuple[str, ...]:
        n_visible = len(visible_items)
        omitted = max(0, n_visible - n_plotted)
        if n_visible == 1 and any(is_cur for _k, _item, _spec, is_cur in visible_items):
            if omitted == 0:
                return self._spectrum_title_candidates(visible_items[0][2], dark_active=dark_active)
            base = visible_items[0][2].graph_title()
            tag = '0/1, −dark' if dark_active else '0/1 plotted'
            return (f'{base} ({tag})', f'{self.DEFAULT_TITLE} ({tag})')

        count_txt = (
            f'{n_plotted}/{n_visible} spectra'
            if omitted > 0
            else f"{n_visible} {'spectrum' if n_visible == 1 else 'spectra'}"
        )
        count_short = f'{n_plotted}/{n_visible}' if omitted > 0 else str(n_visible)
        exp_full, exp_short = self._title_exposure_parts(visible_items)
        dark_tag = ', −dark' if dark_active else ''
        disj = (
            ('; current has no dark overlap', '; no dark overlap')
            if current_no_dark_overlap else ('', '')
        )
        return tuple(dict.fromkeys((
            f'{self.DEFAULT_TITLE} ({count_txt}{exp_full}{dark_tag}{disj[0]})',
            f'{self.DEFAULT_TITLE} ({count_txt}{exp_short}{dark_tag}{disj[1]})',
            f'{self.DEFAULT_TITLE} ({count_txt}{dark_tag}{disj[1]})',
            f'{self.DEFAULT_TITLE} ({count_short}{dark_tag}{disj[1]})',
        )))

    def _update_guides(self, ref_mode: str, scaling_active: bool, match_wl: float, delta: float):
        if scaling_active and ref_mode in ('ratio', 'peak'):
            self._ratio_guide.set_ydata([1.0, 1.0])
            self._ratio_guide.set_visible(True)
        elif scaling_active and ref_mode in ('absorbance', 'difference'):
            self._ratio_guide.set_ydata([0.0, 0.0])
            self._ratio_guide.set_visible(True)
        else:
            self._ratio_guide.set_visible(False)

        if ref_mode == 'match' and scaling_active:
            self._match_guide.set_xdata([match_wl, match_wl])
            self._match_guide.set_visible(True)
            if delta > 0.0:
                self._match_band.set_x(match_wl - delta)
                self._match_band.set_width(2.0 * delta)
                self._match_band.set_visible(True)
            else:
                self._match_band.set_visible(False)
        else:
            self._match_guide.set_visible(False)
            self._match_band.set_visible(False)

    def _resolve_scale_ref(
        self, spectrum, visible_items, explicit_ref_key, explicit_ref_spec, needs_ref: bool
    ):
        if explicit_ref_spec is not None:
            return explicit_ref_key, explicit_ref_spec, False
        if len(visible_items) > 1:
            return self._primary_key(spectrum), spectrum, needs_ref
        return None, None, False

    def _resolve_plot_inputs(self, spectrum, additional_items):
        inspecting_dark = bool(
            self._subtract_dark and self._is_dark_entry(spectrum, self._primary_key(spectrum))
        )
        self._inspecting_dark = inspecting_dark
        if inspecting_dark:
            raw_spec, raw_items = self._raw_last_data
            return (raw_spec if raw_spec is not None else spectrum), raw_items, self._raw_reference
        return spectrum, additional_items, self._reference

    def _update(self, spectrum, additional_items, *, update_x_limit: bool = True):  # pylint: disable=arguments-differ,too-many-locals
        """Update visible overlay lines, scaling guides, limits, and legend."""
        use_raw = self._use_raw
        plot_spectrum, plot_items, explicit_ref = self._resolve_plot_inputs(
            spectrum, additional_items
        )
        inspecting_dark = self._inspecting_dark
        current_no_dark_overlap = self._current_no_dark_overlap(plot_spectrum, use_raw)
        visible_items = self._collect_visible_items(plot_spectrum, plot_items, use_raw)
        if not visible_items:
            self._clear()
            if current_no_dark_overlap:
                raw_spec = self._raw_last_data[0]
                self._set_title_candidates((
                    f'{raw_spec.graph_title()} (no dark overlap)',
                    f'{self.DEFAULT_TITLE} (no dark overlap)',
                ))
                self._axis.set_ylabel(f'{raw_spec.y_axis or self.DEFAULT_YLABEL} (no dark overlap)')
            return

        explicit_ref_key = item_key(explicit_ref) if explicit_ref is not None else None
        explicit_ref_spec = extract_spectrum(explicit_ref) if explicit_ref is not None else None
        dark_key = item_key(self._dark) if self._dark is not None else None
        effective_mode = 'none' if inspecting_dark else self._ref_mode
        needs_ref = effective_mode not in REFERENCE_FREE_MODES
        scale_ref_key, scale_ref_spec, self._using_current_ref = self._resolve_scale_ref(
            plot_spectrum, visible_items, explicit_ref_key, explicit_ref_spec, needs_ref
        )
        self._scale_ref_key = scale_ref_key
        match_wl = self._match_wavelength
        match_delta = self._match_delta
        explicit_ref_base = (
            explicit_ref_spec.series(raw=use_raw) if explicit_ref_spec is not None else None
        )
        scale_ref_base = (
            scale_ref_spec.series(raw=use_raw) if scale_ref_spec is not None else None
        )
        self._scale_ref_base_series = scale_ref_base
        ref_series = scale_ref_base if needs_ref else None
        ref_id = id(scale_ref_spec) if ref_series is not None else None

        entries = []
        for key, item, spec, is_current in visible_items:
            is_ref = explicit_ref_key is not None and key == explicit_ref_key
            is_dark = dark_key is not None and key == dark_key
            data_token = (
                id(spec),
                use_raw,
                effective_mode,
                ref_id,
                match_wl if effective_mode == 'match' else None,
                match_delta if effective_mode == 'match' else None,
            )
            payload = {
                'item': item,
                'spec': spec,
                'use_raw': use_raw,
                'ref_spec': scale_ref_spec,
                'ref_series': ref_series,
                'ref_mode': effective_mode,
                'match_wl': match_wl,
                'match_delta': match_delta,
                'is_current': is_current,
                'is_ref': is_ref,
                'is_dark': is_dark,
            }
            entries.append((
                key,
                data_token,
                (*self._style_token_for(is_current, is_ref), is_dark),
                payload,
            ))

        self._line_pool.sync(
            entries,
            create_fn=self._create_line,
            update_data_fn=self._update_line_data,
            update_style_fn=self._update_line_style,
            remove_fn=self._remove_line,
        )

        self._ref_series = self._compute_ref_series(
            explicit_ref_key, explicit_ref_base, ref_series, mode=effective_mode
        )
        self._scale_ref_series = self._compute_ref_series(
            scale_ref_key, scale_ref_base, ref_series, mode=effective_mode
        )
        self._ref_bounds = self._ref_series.bounds if self._ref_series is not None else None
        scaling_active = any(e.meta.get('scaling_applied') for e in self._line_pool.values())
        self._scaling_active = scaling_active
        self._update_guides(effective_mode, scaling_active, match_wl, match_delta)

        self._axis.set_ylabel(
            self._resolve_ylabel(
                visible_items,
                scale_ref_spec,
                scaling_active,
                ref_base_empty=(scale_ref_base is None or scale_ref_base.empty),
            )
        )
        self._sync_title_and_omitted(visible_items, inspecting_dark, current_no_dark_overlap)
        self._apply_updated_limits(update_x_limit)
        self._sync_legend()
        self._refresh_title()

    def _apply_updated_limits(self, update_x_limit: bool) -> None:
        if update_x_limit:
            self._compute_axis_limits()
            self._apply_limits()
            return
        eff_spec, eff_items = self._last_data
        self._ylim = self._resolve_limit(
            self._options.get('y_axis', {}), 'y', eff_spec, eff_items
        )
        self._apply_y_limit()

    def _sync_title_and_omitted(
        self, visible_items, inspecting_dark: bool, current_no_dark_overlap: bool
    ) -> None:
        n_plotted = sum(
            1 for e in self._line_pool.values()
            if (s := self._plotted_series.get(e.key)) is not None and not s.empty
        )
        self._omitted_count = max(0, len(visible_items) - n_plotted)
        dark_active = bool(self._subtract_dark and self._dark is not None and not inspecting_dark)
        self._set_title_candidates(self._build_title_candidates(
            visible_items,
            n_plotted=n_plotted,
            dark_active=dark_active,
            current_no_dark_overlap=current_no_dark_overlap,
        ))

    @property
    def blackbody_available(self) -> bool:
        """Blackbody overlay is enabled only in intensity-domain transform modes."""
        return self._effective_ref_mode in self.BLACKBODY_MODES

    def _overlay_blackbody_scale(self, blackbody_temp: float) -> float:
        """Anchor blackbody to Match @ λ±Δλ, unit area in Area mode, or current peak."""
        if not self.blackbody_available:
            return 0.0
        if self._effective_ref_mode == 'area':
            norm_xlim = self._xlim
            spectrum = self._last_data[0]
            if spectrum is not None:
                cur = self._plotted_series.get(self._primary_key(spectrum))
                if (
                    cur is not None
                    and cur.bounds is not None
                    and math.isfinite(cur.bounds.x_min)
                    and math.isfinite(cur.bounds.x_max)
                    and cur.bounds.x_max > cur.bounds.x_min
                ):
                    norm_xlim = (float(cur.bounds.x_min), float(cur.bounds.x_max))
            scale = blackbody_area_scale(
                blackbody_temp, self._xlim[0], self._xlim[1], norm_xlim=norm_xlim
            )
            return scale if (scale is not None and math.isfinite(scale) and scale > 0.0) else 0.0
        ref_series = getattr(self, '_scale_ref_series', None) or getattr(
            self, '_ref_series', None
        )
        if self._effective_ref_mode == 'match' and ref_series is not None:
            ref_val = eval_window_at_wavelength(
                ref_series, self._match_wavelength, self._match_delta
            )
            if ref_val is not None and math.isfinite(ref_val) and ref_val > 0.0:
                bb_norm = blackbody_normalized_at(
                    blackbody_temp, self._xlim[0], self._xlim[1], self._match_wavelength
                )
                if bb_norm is not None and bb_norm > 1e-300:
                    scale = float(ref_val) / bb_norm
                    if math.isfinite(scale) and scale > 0.0:
                        return scale
        spectrum = self._last_data[0]
        if spectrum is not None:
            cur = self._plotted_series.get(self._primary_key(spectrum))
            if (
                cur is not None
                and cur.bounds is not None
                and math.isfinite(cur.bounds.y_max)
                and cur.bounds.y_max > 0.0
            ):
                return float(cur.bounds.y_max)
        hi = float(self._ylim[1])
        return hi / self.Y_MARGIN if (math.isfinite(hi) and hi > 0.0) else 0.0

    def _x_limit_bounds(self, mode, spectrum):
        """Return pre-transform X bounds so Y-transform masking never shrinks or sticks X."""
        use_raw = self._use_raw
        if mode != 'global':
            result = []
            if spectrum is not None and (cur_bounds := spectrum.bounds(raw=use_raw)) is not None:
                result.append(cur_bounds)
            if self._include_ref('x') and self._reference is not None:
                ref_spec = extract_spectrum(self._reference)
                if (
                    ref_spec is not None
                    and (ref_bounds := ref_spec.bounds(raw=use_raw)) is not None
                ):
                    result.append(ref_bounds)
            if result:
                return result
        return [
            b for e in self._line_pool.values()
            if (b := e.meta['spec'].bounds(raw=use_raw)) is not None
        ]

    def _limit_bounds(self, axis, mode, spectrum, additional_items):
        """Resolve X over pre-transform curves and Y over post-transform curves."""
        del additional_items
        if axis == 'x':
            return self._x_limit_bounds(mode, spectrum)
        if mode != 'global':
            if (
                self._scaling_active
                and self._effective_ref_mode in ('ratio', 'absorbance', 'difference')
                and self._scale_ref_key is not None
                and spectrum is not None
                and self._primary_key(spectrum) == self._scale_ref_key
            ):
                all_bounds = [
                    s.bounds for s in self._plotted_series.values() if s.bounds is not None
                ]
                if len(all_bounds) > 1:
                    return all_bounds
            result = []
            cur = (
                self._plotted_series.get(self._primary_key(spectrum))
                if spectrum is not None
                else None
            )
            if cur is not None and cur.bounds is not None:
                result.append(cur.bounds)
            if self._include_ref('y') and self._ref_bounds is not None:
                result.append(self._ref_bounds)
            if result:
                return result
            if self._ref_bounds is not None:
                return [self._ref_bounds]
        return [s.bounds for s in self._plotted_series.values() if s.bounds is not None]

    @classmethod
    def _format_legend_label(
        cls, entry, max_len: int | None = None, *, show_baseline: bool = False
    ) -> str:
        item = entry.meta.get('item')
        spec = entry.meta['spec']
        is_live = bool(getattr(item, 'live', False))
        is_ref = bool(entry.meta.get('is_ref', False))
        is_dark = bool(entry.meta.get('is_dark', False))
        base = 'Live' if (is_live and not spec.name) else (spec.name or str(spec.ts))
        if is_ref:
            label = f'{base} [ref]'
        elif is_dark:
            label = f'{base} [dark]'
        elif show_baseline and entry.meta.get('is_current'):
            label = f'{base} [baseline]'
        else:
            label = base
        limit = cls.MAX_LABEL_LEN if max_len is None else max_len
        if len(label) > limit:
            return label[: limit - 1] + '…'
        return label

    def _prioritized_entries(self):
        plotted = [
            entry for entry in self._line_pool.values()
            if (series := self._plotted_series.get(entry.key)) is not None and not series.empty
        ]
        current_entry = next((e for e in plotted if e.meta.get('is_current')), None)
        ref_entry = next(
            (e for e in plotted if e.meta.get('is_ref') and e is not current_entry),
            None,
        )
        prioritized = [e for e in (current_entry, ref_entry) if e is not None]
        prioritized.extend(e for e in plotted if e not in (current_entry, ref_entry))
        return prioritized, current_entry

    @staticmethod
    def _eval_series_finite(
        series: SpectrumSeries | None, wavelength: float
    ) -> float | None:
        if series is None or series.empty or not math.isfinite(wavelength):
            return None
        wls = series.wavelengths
        vals = series.values
        idx = int(np.searchsorted(wls, wavelength))
        for cand in (idx - 1, idx):
            if 0 <= cand < wls.size and abs(float(wls[cand]) - wavelength) <= 1e-9:
                val = float(vals[cand])
                return val if math.isfinite(val) else None
        val = eval_window_at_wavelength(series, wavelength, 0.0)
        if val is None or not math.isfinite(val):
            return None
        return float(val)

    @staticmethod
    def _snap_entries_wavelength(entries, current_entry, x_pos: float, series_fn) -> float | None:
        if current_entry is not None:
            pt = nearest_series_point(series_fn(current_entry), x_pos)
            if pt is not None:
                return pt[0]
        candidates = []
        for entry in entries:
            pt = nearest_series_point(series_fn(entry), x_pos)
            if pt is not None:
                candidates.append((abs(pt[0] - x_pos), pt[0]))
        if not candidates:
            return None
        return min(candidates)[1]

    def _snap_overlay_wavelength(self, entries, current_entry, x_pos: float) -> float | None:
        return self._snap_entries_wavelength(
            entries, current_entry, x_pos, lambda e: self._plotted_series.get(e.key)
        )

    def _masked_cursor_readout(self, x_pos: float) -> CursorReadout | None:
        if not self._scaling_active or not self._line_pool:
            return None
        all_entries = list(self._line_pool.values())
        cur_entry = next((e for e in all_entries if e.meta.get('is_current')), None)
        use_raw = self._use_raw
        masked_wl = self._snap_entries_wavelength(
            all_entries, cur_entry, x_pos, lambda e: e.meta['spec'].series(raw=use_raw)
        )
        if masked_wl is None:
            return None
        return CursorReadout(
            x=masked_wl,
            y=None,
            text=f'λ: {format_cursor_wavelength(masked_wl, raw=use_raw)}\n(masked)',
            show_dot=False,
            show_vline=True,
            monospace=False,
        )

    @staticmethod
    def _format_transmittance_suffix(od_val: float) -> str:
        if od_val < -10.0:
            return '(>999.9%T)'
        if od_val > 10.0:
            return '(<  0.1%T)'
        t_pct = (10.0 ** (-od_val)) * 100.0
        if t_pct > 999.9:
            return '(>999.9%T)'
        if t_pct < 0.1:
            return '(<  0.1%T)'
        return f'({t_pct:>6.1f}%T)'

    @classmethod
    def _format_diff_suffix(
        cls,
        val: float | None,
        base_val: float | None,
        *,
        is_base: bool,
        has_ref: bool = True,
        ref_mode: str = 'none',
    ) -> str:
        if is_base:
            return '(   ref   )' if has_ref else '(baseline )'
        if val is None:
            return '(   n/a   )'
        if ref_mode == 'absorbance':
            return cls._format_transmittance_suffix(val)
        if base_val is None or base_val <= 0.0:
            return '(   n/a   )'
        perc = (val / base_val - 1.0) * 100.0
        fmt = f'{perc:>+8.1f}%' if -1000.0 < perc < 1000.0 else f'{perc:>+8.1e}%'
        return f'({fmt})'

    @staticmethod
    def _point_to_polyline_dist_px(pts: np.ndarray, px: float, py: float) -> float | None:
        """Return minimum 2D display-pixel distance from (px, py) to finite segments of pts."""
        if pts.shape[0] == 0:
            return None
        finite = np.isfinite(pts[:, 0]) & np.isfinite(pts[:, 1])
        if not np.any(finite):
            return None
        target = np.array([px, py], dtype=float)
        diff_pts = pts[finite] - target
        best_sq = float(np.min(np.sum(diff_pts * diff_pts, axis=1)))
        if pts.shape[0] >= 2:
            seg_valid = finite[:-1] & finite[1:]
            if np.any(seg_valid):
                seg_a = pts[:-1][seg_valid]
                seg_ab = pts[1:][seg_valid] - seg_a
                len_sq = np.sum(seg_ab * seg_ab, axis=1)
                t = np.clip(
                    np.sum((target - seg_a) * seg_ab, axis=1) / np.where(len_sq > 0.0, len_sq, 1.0),
                    0.0,
                    1.0,
                )
                delta = (seg_a + seg_ab * t[:, np.newaxis]) - target
                best_sq = min(best_sq, float(np.min(np.sum(delta * delta, axis=1))))
        return math.sqrt(best_sq) if math.isfinite(best_sq) else None

    def _hover_x_window(
        self, x_pos: float, y_pos: float | None
    ) -> tuple[float, float, float, float, float] | None:
        if y_pos is None or not math.isfinite(y_pos):
            return None
        dpi = float(getattr(self._fig, 'dpi', 0.0) or 0.0)
        if not (math.isfinite(dpi) and dpi > 0.0):
            return None
        radius_px = self.HOVER_HIT_RADIUS_PT * (dpi / 72.0)
        px, py = self._axis.transData.transform((x_pos, y_pos))
        if not (math.isfinite(px) and math.isfinite(py)):
            return None
        try:
            inv = self._axis.transData.inverted()
            x_lo = float(inv.transform((px - radius_px, py))[0])
            x_hi = float(inv.transform((px + radius_px, py))[0])
        except (ValueError, np.linalg.LinAlgError):
            return None
        if not (math.isfinite(x_lo) and math.isfinite(x_hi)):
            return None
        return (min(x_lo, x_hi), max(x_lo, x_hi), float(px), float(py), radius_px)

    def _entry_hover_dist_px(
        self, entry, window: tuple[float, float, float, float, float]
    ) -> float | None:
        series = self._plotted_series.get(entry.key)
        if series is None or series.empty:
            return None
        x_lo, x_hi, px, py, _radius_px = window
        wls = series.wavelengths
        lo_idx = max(0, int(np.searchsorted(wls, x_lo, side='left')) - 1)
        hi_idx = min(wls.size, int(np.searchsorted(wls, x_hi, side='right')) + 1)
        if lo_idx >= hi_idx:
            return None
        xy = np.column_stack((wls[lo_idx:hi_idx], series.values[lo_idx:hi_idx]))
        return self._point_to_polyline_dist_px(self._axis.transData.transform(xy), px, py)

    def _nearest_hovered_entry(self, entries, x_pos: float, y_pos: float | None):
        """Return the prioritized entry closest to (x_pos, y_pos) within HOVER_HIT_RADIUS_PT."""
        window = self._hover_x_window(x_pos, y_pos) if entries else None
        if window is None:
            return None
        radius_px = window[4]
        best_entry = None
        best_dist = radius_px
        for entry in entries:
            dist = self._entry_hover_dist_px(entry, window)
            if dist is not None and dist <= radius_px and (best_entry is None or dist < best_dist):
                best_dist = dist
                best_entry = entry
        return best_entry

    def pick_item_uid(self, event) -> int | None:
        """Return the History item UID of the nearest plotted curve under event, or None."""
        if (
            event is None
            or getattr(event, 'inaxes', None) is not self._axis
            or getattr(event, 'xdata', None) is None
            or getattr(event, 'ydata', None) is None
        ):
            return None
        x_pos = float(event.xdata)
        y_pos = float(event.ydata)
        if not (math.isfinite(x_pos) and math.isfinite(y_pos)):
            return None
        prioritized, _ = self._prioritized_entries()
        entry = self._nearest_hovered_entry(prioritized, x_pos, y_pos)
        if entry is None or not isinstance(entry.key, int) or isinstance(entry.key, bool):
            return None
        return entry.key

    def _format_diff_table(  # pylint: disable=too-many-arguments,too-many-locals
        self,
        snap_wl: float,
        prioritized,
        values_by_key: dict[object, float | None],
        base_key,
        base_val: float | None,
        *,
        has_ref: bool = True,
        diff_source: tuple[dict[object, float | None], float | None] | None = None,
        highlighted_key=None,
    ) -> tuple[str, str, tuple[CursorRow, ...], str | None]:
        header = f'λ: {format_cursor_wavelength(snap_wl, raw=self._use_raw)}'
        max_items = self._max_visible_rows(len(prioritized), extra_rows=1)
        if max_items == 0:
            footer = f'({len(prioritized)} spectra)'
            return f'{header}\n{footer}', header, (), footer
        src = diff_source if diff_source is not None else (values_by_key, base_val)
        shown = list(prioritized[:max_items])
        if highlighted_key is not None and all(e.key != highlighted_key for e in shown):
            promoted = next(
                (e for e in prioritized[max_items:] if e.key == highlighted_key), None
            )
            if promoted is not None:
                shown[-1] = promoted
        formatted = [
            (
                entry,
                self._format_legend_label(entry, max_len=self.MAX_CURSOR_LABEL_LEN),
                'n/a'
                if (val := values_by_key.get(entry.key)) is None
                else format_cursor_value(val),
                self._format_diff_suffix(
                    src[0].get(entry.key),
                    src[1],
                    is_base=entry.key == base_key,
                    has_ref=has_ref,
                    ref_mode=self._effective_ref_mode,
                ),
            )
            for entry in shown
        ]
        max_label = max(len(lbl) for _e, lbl, _v, _s in formatted)
        max_val = max(len(vstr) for _e, _l, vstr, _s in formatted)

        cursor_rows = tuple(
            CursorRow(
                text=f'{lbl:<{max_label}}  {vstr:>{max_val}} {sfx}',
                color=mcolors.to_hex(entry.artist.get_color()),
                linestyle=entry.artist.get_linestyle(),
                highlighted=(highlighted_key is not None and entry.key == highlighted_key),
            )
            for entry, lbl, vstr, sfx in formatted
        )
        footer = f'+ {len(prioritized) - max_items} more' if len(prioritized) > max_items else None
        lines = [header, *(row.text for row in cursor_rows)]
        if footer is not None:
            lines.append(footer)
        return '\n'.join(lines), header, cursor_rows, footer

    def _difference_diff_source(
        self, prioritized, snap_wl: float, base_key, has_ref: bool
    ) -> tuple[dict[object, float | None], float | None]:
        raw_vals = {
            entry.key: self._eval_series_finite(
                entry.meta['spec'].series(raw=self._use_raw), snap_wl
            )
            for entry in prioritized
        }
        raw_base = (
            self._eval_series_finite(self._scale_ref_base_series, snap_wl)
            if has_ref
            else raw_vals.get(base_key)
        )
        return raw_vals, raw_base

    def _cursor_readout(  # pylint: disable=arguments-differ,too-many-locals
        self, x_pos: float, y_pos: float | None = None
    ) -> CursorReadout | None:
        """Build multi-curve CursorReadout snapped to visible wavelength."""
        prioritized, current_entry = self._prioritized_entries()
        if not prioritized:
            return self._masked_cursor_readout(x_pos)
        snap_wl = self._snap_overlay_wavelength(prioritized, current_entry, x_pos)
        if snap_wl is None:
            return self._masked_cursor_readout(x_pos)

        values_by_key = {
            entry.key: self._eval_series_finite(self._plotted_series.get(entry.key), snap_wl)
            for entry in prioritized
        }
        has_ref = self._reference is not None
        if has_ref:
            base_key = item_key(self._reference)
            base_val = self._eval_series_finite(self._ref_series, snap_wl)
        else:
            base_key = (current_entry if current_entry is not None else prioritized[0]).key
            base_val = values_by_key.get(base_key)
        if self._effective_ref_mode == 'ratio':
            base_val = 1.0

        if len(prioritized) == 1 and not has_ref:
            dot_y = values_by_key.get(prioritized[0].key)
            text = (
                f'λ: {format_cursor_wavelength(snap_wl, raw=self._use_raw)}\n'
                f"Value: {format_cursor_value(dot_y) if dot_y is not None else 'n/a'}"
            )
            return CursorReadout(x=snap_wl, y=dot_y, text=text, show_vline=True, monospace=False)

        eff_y = self._cursor.hover_y if y_pos is None else y_pos
        hovered_entry = self._nearest_hovered_entry(prioritized, x_pos, eff_y)
        highlighted_key = hovered_entry.key if hovered_entry is not None else None
        diff_source = (
            self._difference_diff_source(prioritized, snap_wl, base_key, has_ref)
            if self._effective_ref_mode == 'difference'
            else None
        )
        text, header, rows, footer = self._format_diff_table(
            snap_wl,
            prioritized,
            values_by_key,
            base_key,
            base_val,
            has_ref=has_ref,
            diff_source=diff_source,
            highlighted_key=highlighted_key,
        )
        if hovered_entry is not None and values_by_key.get(hovered_entry.key) is not None:
            dot_entry = hovered_entry
        else:
            dot_entry = current_entry
        return CursorReadout(
            x=snap_wl,
            y=values_by_key.get(dot_entry.key) if dot_entry is not None else None,
            text=text,
            show_vline=True,
            monospace=True,
            dot_color=(
                mcolors.to_hex(dot_entry.artist.get_color()) if dot_entry is not None else 'black'
            ),
            rows=rows,
            header=header,
            footer=footer,
        )

    def _sync_legend(self):
        prioritized, _ = self._prioritized_entries()
        omitted_count = self._omitted_count

        max_items = self._max_visible_rows(
            len(prioritized), extra_rows=1 if omitted_count > 0 else 0
        )
        shown = prioritized[:max_items]
        hidden_count = max(0, len(prioritized) - max_items) if shown else 0

        show_baseline = bool(self._using_current_ref and self._scaling_active)
        if not self._show_legend or not shown:
            legend_sig = (False, (), 0, omitted_count)
        else:
            legend_sig = (
                True,
                tuple(
                    (
                        e.key,
                        id(e.artist),
                        e.artist.get_color(),
                        e.artist.get_linestyle(),
                        e.artist.get_linewidth(),
                        e.artist.get_alpha(),
                        self._format_legend_label(e, show_baseline=show_baseline),
                        bool(e.meta.get('is_current', False)),
                        bool(e.meta.get('is_ref', False)),
                    )
                    for e in shown
                ),
                hidden_count,
                omitted_count,
            )

        if legend_sig == self._legend_signature:
            return

        if self._legend is not None:
            self._legend.remove()
            self._legend = None
        self._legend_signature = legend_sig
        if not self._show_legend or not shown:
            self._overlay_layer.refresh_band_labels()
            return

        handles = [e.artist for e in shown]
        labels = [self._format_legend_label(e, show_baseline=show_baseline) for e in shown]
        footer = None
        if hidden_count > 0 and omitted_count > 0:
            footer = f'+ {hidden_count} more, {omitted_count} omitted'
        elif hidden_count > 0:
            footer = f'+ {hidden_count} more'
        elif omitted_count > 0:
            footer = f'({omitted_count} omitted)'
        if footer is not None:
            handles.append(Line2D([], [], linestyle='none'))
            labels.append(footer)

        self._legend = self._axis.legend(
            handles,
            labels,
            loc='upper right',
            framealpha=0.8,
            fontsize=self.LEGEND_FONT_SIZE,
            labelspacing=self.LEGEND_LABEL_SPACING,
            borderpad=self.LEGEND_BORDER_PAD,
            handletextpad=self.LEGEND_HANDLE_TEXT_PAD,
        )
        self._legend.set_in_layout(False)
        texts = self._legend.get_texts()
        for idx, entry in enumerate(shown):
            if entry.meta.get('is_current'):
                texts[idx].set_fontweight('bold')
        if footer is not None:
            texts[-1].set_fontstyle('italic')
        self._overlay_layer.refresh_band_labels()

    def apply_options(self, key: str, options: dict) -> OptionApplyResult:
        """Apply display, reference scaling, or axis options."""
        if key == 'display':
            prev_legend = self._show_legend
            result = self._apply_display_options(options)
            if result.redraw:
                return result
            if self._show_legend != prev_legend:
                self._sync_legend()
                return OptionApplyResult(redraw=True)
            return OptionApplyResult()

        if key == 'reference_scale':
            prev_sig = self._ref_option_sig
            Graph.apply_options(self, key, options)
            if self._ref_option_sig == prev_sig:
                return OptionApplyResult()
            spectrum, additional_items = self._last_data
            if spectrum is None:
                self._clear()
            else:
                self._update(spectrum, additional_items, update_x_limit=False)
            return OptionApplyResult(redraw=True)

        return super().apply_options(key, options)
