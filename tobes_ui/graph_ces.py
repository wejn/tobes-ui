"""TM-30-18 CES01-CES99 color swatch grid and fidelity bar graph."""

from dataclasses import dataclass
import math

from matplotlib import rcParams
from matplotlib.collections import PolyCollection
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.text import Text
from matplotlib.transforms import ScaledTranslation, offset_copy
import numpy as np

from .ces import (
    CES_BAR_COLORS,
    CES_COUNT,
    CES_DEFAULT_BLACKBODY_TEMP,
    CES_DEFAULT_ILLUMINANT,
    CES_DEFAULT_REF_MODE,
    CES_ILLUMINANTS,
    CES_LABELS,
    CES_REF_MODES,
    CESEval,
    CESMetrics,
    clamp_ces_blackbody_temp,
    evaluate_ces,
    format_tm30_reference_label,
)
from .controls.ces import CESControl, CESReferenceControl
from .graph_base import (
    CursorReadout,
    Graph,
    GraphCursor,
    OptionApplyResult,
    extract_spectrum,
)
from .graph_options import (
    build_ces_option_spec,
    build_display_option_spec,
    build_tm30_reference_option_spec,
)


def _contrast_color(rgb: np.ndarray) -> str:
    """Return high-contrast dark or light ink hex color for an sRGB triple."""
    lum = 0.2126 * float(rgb[0]) + 0.7152 * float(rgb[1]) + 0.0722 * float(rgb[2])
    return '#111111' if lum >= 0.45 else '#ffffff'


def _fit_text_width(  # pylint: disable=too-many-arguments
    text: Text,
    renderer,
    fig,
    *,
    max_pt: float,
    min_pt: float = 4.0,
    margin_pt: float = 6.0,
) -> None:
    """Shrink *text* font size (down to *min_pt*) so it fits inside *fig* width."""
    if not text.get_text() or not text.get_visible():
        text.set_fontsize(max_pt)
        return
    margin_px = margin_pt * fig.dpi / 72.0
    fb = fig.bbox
    if fb.width <= 2.0 * margin_px:
        text.set_fontsize(min_pt)
        return
    anchor_x = text.get_transform().transform(text.get_position())[0]
    avail_half = min(anchor_x - (fb.x0 + margin_px), (fb.x1 - margin_px) - anchor_x)
    avail_w = max(1.0, 2.0 * avail_half)

    text.set_fontsize(max_pt)
    if Text.get_window_extent(text, renderer).width <= avail_w:
        return
    text.set_fontsize(min_pt)
    if Text.get_window_extent(text, renderer).width >= avail_w:
        return
    lo, hi = min_pt, max_pt
    for _ in range(8):
        mid = 0.5 * (lo + hi)
        text.set_fontsize(mid)
        if Text.get_window_extent(text, renderer).width <= avail_w:
            lo = mid
        else:
            hi = mid
    text.set_fontsize(lo)


class _AutoFitText(Text):
    """Text artist that dynamically shrinks to stay within the figure width."""

    def __init__(
        self,
        x: float = 0.0,
        y: float = 0.0,
        text: str = '',
        *,
        base_pt: float = 12.0,
        min_pt: float = 4.0,
        **kwargs,
    ):
        self._base_pt = base_pt
        self._min_pt = min_pt
        super().__init__(x, y, text, fontsize=base_pt, **kwargs)

    def _refit(self, renderer) -> None:
        fig = self.get_figure(root=True)
        if fig is not None and renderer is not None:
            _fit_text_width(
                self, renderer, fig, max_pt=self._base_pt, min_pt=self._min_pt
            )

    def get_window_extent(self, renderer=None, dpi=None):
        if renderer is not None:
            self._refit(renderer)
        return super().get_window_extent(renderer=renderer, dpi=dpi)

    def draw(self, renderer):
        self._refit(renderer)
        super().draw(renderer)


class _AutoFitCaptionSubtitle(_AutoFitText):
    """Second caption line that auto-fits itself and the axes title independently."""

    def __init__(  # pylint: disable=too-many-arguments
        self,
        ax,
        *,
        base_pt: float = 12.0,
        min_pt: float = 4.0,
        base_pad: float = 6.0,
        line_gap: float = 3.5,
        **kwargs,
    ):
        self._owner_ax = ax
        self._base_pad = base_pad
        self._line_gap = line_gap
        super().__init__(
            0.5,
            1.0,
            '',
            base_pt=base_pt,
            min_pt=min_pt,
            ha='center',
            va='bottom',
            clip_on=False,
            in_layout=True,
            zorder=2.9,
            **kwargs,
        )

    def initial_title_pad(self, has_subtitle: bool) -> float:
        """Return initial axes title pad in points before the first draw refits it."""
        if not has_subtitle:
            return self._base_pad
        return self._base_pad + self._base_pt * 1.35

    def _refit(self, renderer) -> None:
        fig = self.get_figure(root=True)
        if fig is None or renderer is None:
            return
        _fit_text_width(
            self, renderer, fig, max_pt=self._base_pt, min_pt=self._min_pt
        )
        title_txt = self._owner_ax.title
        _fit_text_width(
            title_txt, renderer, fig, max_pt=self._base_pt, min_pt=self._min_pt
        )
        if self.get_visible() and self.get_text():
            sb = Text.get_window_extent(self, renderer)
            h_pt = sb.height * 72.0 / fig.dpi
            tb1 = Text.get_window_extent(title_txt, renderer)
            anchor_y1 = title_txt.get_transform().transform(title_txt.get_position())[1]
            descent_pt = max(0.0, (anchor_y1 - tb1.y0) * 72.0 / fig.dpi)
            pad_pt = self._base_pad + h_pt + self._line_gap + descent_pt
        else:
            pad_pt = self._base_pad
        title_txt.set_transform(
            self._owner_ax.transAxes
            + ScaledTranslation(0.0, pad_pt / 72.0, fig.dpi_scale_trans)
        )


@dataclass
class _SwatchArtists:
    """Reusable artists for the 9x11 Reference-vs-Test CES swatch grid."""

    ref_polys: PolyCollection
    test_polys: PolyCollection
    borders: PolyCollection
    num_labels: list[Text]
    score_labels: list[Text]
    legend_text: Text

    def set_visible(self, visible: bool) -> None:
        """Show or hide all swatch grid polygons and labels."""
        self.ref_polys.set_visible(visible)
        self.test_polys.set_visible(visible)
        self.borders.set_visible(visible)
        for lbl in self.num_labels:
            lbl.set_visible(visible)
        for lbl in self.score_labels:
            lbl.set_visible(visible)
        self.legend_text.set_visible(visible)


@dataclass
class _BarArtists:
    """Reusable artists for the 99-sample CES fidelity bar chart."""

    bars: list[Rectangle]
    zero_line: Line2D
    ref_100_line: Line2D
    rf_mean_line: Line2D

    def set_visible(self, visible: bool) -> None:
        """Show or hide all fidelity bars and guide lines."""
        for patch in self.bars:
            patch.set_visible(visible)
        self.zero_line.set_visible(visible)
        self.ref_100_line.set_visible(visible)
        self.rf_mean_line.set_visible(visible)


@dataclass
class _CESArtists:
    """Reusable Matplotlib artists owned by :class:`GraphCES`."""

    swatches: _SwatchArtists
    bars: _BarArtists
    placeholder_text: Text
    subtitle_text: _AutoFitCaptionSubtitle


class GraphCES(Graph):
    """TM-30-18 CES01-CES99 chart with switchable swatch grid and fidelity bars."""

    DEFAULT_TITLE = 'TM-30 CES'
    ZOOMABLE = False
    OPTION_PANELS = (
        build_display_option_spec(show_raw_data_toggle=False),
        build_ces_option_spec(),
        build_tm30_reference_option_spec(show_adapt_toggle=True),
    )
    _GRID_ROWS = 9
    _GRID_COLS = 11
    _CELL_PAD = 0.06
    _MAX_REF_LABEL_LEN = 28
    _SWATCH_XLIM = (-0.15, 11.15)
    _SWATCH_YLIM = (-0.45, 9.15)
    _BAR_XLIM = (0.2, 99.8)
    _BAR_DEFAULT_YLIM = (0.0, 108.0)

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
        app_settings=None,
    ):
        super().__init__(
            canvas,
            spectrum,
            additional_items,
            options=options,
            current_item=current_item,
            reference=reference,
            dark=dark,
            app_settings=app_settings,
        )
        self._cursor = GraphCursor(self._axis, canvas)
        self._artists: _CESArtists | None = None
        self._ces_cache: tuple[tuple, CESEval] | None = None
        self._last_metrics: CESMetrics | None = None
        self._last_title_candidates: tuple[str, ...] = (self.DEFAULT_TITLE,)

        self._ensure_artists()
        self.update(
            spectrum, additional_items, current_item=current_item, reference=reference, dark=dark
        )

    @property
    def _view_mode(self) -> str:
        raw_mode = self._options.get('ces', {}).get('mode', CESControl.DEFAULT_MODE)
        return raw_mode if raw_mode in CESControl.VALID_MODES else CESControl.DEFAULT_MODE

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
    def _adapt(self) -> bool:
        return bool(
            self._options.get('tm30_reference', {}).get(
                'adapt', CESReferenceControl.DEFAULT_ADAPT
            )
        )

    @property
    def _ref_option_sig(self) -> tuple[str, str | None, int | None, bool]:
        mode = self._ref_mode
        illum = self._ref_illuminant if mode == 'illuminant' else None
        bb_temp = self._ref_blackbody_temp if mode == 'blackbody' else None
        adapt = True if mode == 'auto' else self._adapt
        return (mode, illum, bb_temp, adapt)

    def _reference_spectrum(self):
        return extract_spectrum(self._reference) if self._reference is not None else None

    def _active_reference_label(self) -> str | None:
        return format_tm30_reference_label(
            self._ref_mode,
            illuminant=self._ref_illuminant,
            blackbody_temp=self._ref_blackbody_temp,
            ref_spectrum=self._reference_spectrum() if self._ref_mode == 'history' else None,
            adapt=self._adapt,
            max_len=self._MAX_REF_LABEL_LEN,
        )

    def _swatch_tile_geometry(self):
        pad = self._CELL_PAD
        tile_verts = []
        test_verts = []
        num_labels: list[Text] = []
        score_labels: list[Text] = []

        for idx in range(CES_COUNT):
            row, col = divmod(idx, self._GRID_COLS)
            x0, x1 = col + pad, col + 1.0 - pad
            y0 = (self._GRID_ROWS - 1 - row) + pad
            y1 = (self._GRID_ROWS - 1 - row) + 1.0 - pad
            tile_verts.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
            test_verts.append([(x0, y0), (x1, y1), (x1, y0)])
            num_labels.append(
                self._axis.text(
                    x0 + 0.06,
                    y1 - 0.06,
                    f'{idx + 1:02d}',
                    ha='left',
                    va='top',
                    fontsize=6.5,
                    fontweight='bold',
                    color='#111111',
                    zorder=5,
                    visible=False,
                )
            )
            score_labels.append(
                self._axis.text(
                    x1 - 0.06,
                    y0 + 0.06,
                    '',
                    ha='right',
                    va='bottom',
                    fontsize=6.5,
                    color='#111111',
                    zorder=5,
                    visible=False,
                )
            )
        return tile_verts, test_verts, num_labels, score_labels

    def _build_swatch_artists(self) -> _SwatchArtists:
        tile_verts, test_verts, num_labels, score_labels = (
            self._swatch_tile_geometry()
        )

        # Fill the full tile with the Reference color underneath the Test triangle
        # and snap all three collections to pixel edges so Agg cannot leak a white
        # antialiasing hairline along the shared diagonal.
        ref_polys = PolyCollection(
            tile_verts,
            facecolors=['#cccccc'] * CES_COUNT,
            edgecolors='none',
            snap=True,
            zorder=2,
            visible=False,
        )
        test_polys = PolyCollection(
            test_verts,
            facecolors=['#cccccc'] * CES_COUNT,
            edgecolors='none',
            snap=True,
            zorder=2.1,
            visible=False,
        )
        borders = PolyCollection(
            tile_verts,
            facecolors='none',
            edgecolors='#333333',
            linewidths=0.6,
            snap=True,
            zorder=3,
            visible=False,
        )
        self._axis.add_collection(ref_polys)
        self._axis.add_collection(test_polys)
        self._axis.add_collection(borders)
        legend_text = _AutoFitText(
            0.5 * self._GRID_COLS,
            -0.22,
            'Top-left: Reference   |   Bottom-right: Test',
            base_pt=8.5,
            min_pt=4.0,
            ha='center',
            va='center',
            color='#444444',
            clip_on=False,
            zorder=5,
            visible=False,
        )
        legend_text.set_transform(self._axis.transData)
        self._axis.add_artist(legend_text)
        return _SwatchArtists(
            ref_polys=ref_polys,
            test_polys=test_polys,
            borders=borders,
            num_labels=num_labels,
            score_labels=score_labels,
            legend_text=legend_text,
        )

    def _build_bar_artists(self) -> _BarArtists:
        container = self._axis.bar(
            range(1, CES_COUNT + 1),
            [0.0] * CES_COUNT,
            width=0.92,
            color=CES_BAR_COLORS,
            edgecolor='#333333',
            linewidth=0.35,
            zorder=3,
        )
        bars = list(container.patches)
        for patch in bars:
            patch.set_visible(False)
        zero_line = self._axis.axhline(
            0.0, color='#444444', linewidth=0.9, zorder=2, visible=False
        )
        ref_100_line = self._axis.axhline(
            100.0, color='#888888', linestyle=':', linewidth=0.8, zorder=1, visible=False
        )
        rf_mean_line = self._axis.axhline(
            0.0, color='#222222', linestyle='--', linewidth=1.0, zorder=4, visible=False
        )
        return _BarArtists(
            bars=bars,
            zero_line=zero_line,
            ref_100_line=ref_100_line,
            rf_mean_line=rf_mean_line,
        )

    def _ensure_artists(self) -> _CESArtists:
        if (
            self._artists is not None
            and self._artists.bars.zero_line.axes is self._axis
        ):
            return self._artists

        swatches = self._build_swatch_artists()
        bars = self._build_bar_artists()
        placeholder_text = self._axis.text(
            0.5,
            0.5,
            '',
            ha='center',
            va='center',
            fontsize=15,
            color='gray',
            transform=self._axis.transAxes,
            bbox={'facecolor': 'white', 'alpha': 0.9, 'pad': 16},
            zorder=100,
            visible=False,
        )
        base_pt = float(self._axis.title.get_fontsize())
        base_pad = float(rcParams['axes.titlepad'])
        subtitle_text = _AutoFitCaptionSubtitle(
            self._axis,
            base_pt=base_pt,
            min_pt=4.0,
            base_pad=base_pad,
            transform=offset_copy(
                self._axis.transAxes, fig=self._fig, y=base_pad, units='points'
            ),
        )
        self._axis.add_artist(subtitle_text)
        self._artists = _CESArtists(
            swatches=swatches,
            bars=bars,
            placeholder_text=placeholder_text,
            subtitle_text=subtitle_text,
        )
        return self._artists

    @staticmethod
    def _format_subtitle(
        metrics: CESMetrics, ref_label: str | None = None
    ) -> str:
        cct_str = f'{metrics.cct:.0f} K' if math.isfinite(metrics.cct) else 'n/a'
        duv_str = f'{metrics.duv:+.4f}' if math.isfinite(metrics.duv) else 'n/a'
        prefix = f'Ref: {ref_label}  |  ' if ref_label else ''
        return (
            f'{prefix}CCT: {cct_str}  |  Duv: {duv_str}  |  '
            f'Rf: {metrics.rf:.1f}  |  Rg: {metrics.rg:.1f}'
        )

    def _set_caption(
        self, title_candidates: tuple[str, ...], subtitle: str | None = None
    ) -> None:
        artists = self._ensure_artists()
        artists.subtitle_text.set_text(subtitle or '')
        self._set_title_candidates(
            title_candidates,
            pad=artists.subtitle_text.initial_title_pad(bool(subtitle)),
        )

    def _render_swatches(
        self,
        metrics: CESMetrics,
        title_candidates: tuple[str, ...],
        ref_label: str | None,
    ) -> None:
        artists = self._ensure_artists()
        artists.placeholder_text.set_visible(False)
        artists.bars.set_visible(False)
        artists.swatches.set_visible(True)

        artists.swatches.ref_polys.set_facecolor(metrics.ref_srgb)
        artists.swatches.test_polys.set_facecolor(metrics.test_srgb)
        for idx, (num_lbl, score_lbl, val) in enumerate(
            zip(artists.swatches.num_labels, artists.swatches.score_labels, metrics.r_values)
        ):
            num_lbl.set_color(_contrast_color(metrics.ref_srgb[idx]))
            score_lbl.set_text(f'{val:.0f}')
            score_lbl.set_color(_contrast_color(metrics.test_srgb[idx]))

        legend = (
            f'Top-left: Reference ({ref_label})   |   Bottom-right: Test'
            if ref_label
            else 'Top-left: Reference   |   Bottom-right: Test'
        )
        artists.swatches.legend_text.set_text(legend)

        self._axis.set_axis_off()
        self._axis.set_aspect('equal')
        self._xlim = self._SWATCH_XLIM
        self._ylim = self._SWATCH_YLIM
        self._axis.set_xlim(*self._xlim)
        self._axis.set_ylim(*self._ylim)
        self._set_caption(title_candidates, self._format_subtitle(metrics, ref_label))

    def _render_bars(
        self,
        metrics: CESMetrics,
        title_candidates: tuple[str, ...],
        ref_label: str | None,
    ) -> None:
        artists = self._ensure_artists()
        artists.placeholder_text.set_visible(False)
        artists.swatches.set_visible(False)
        artists.bars.set_visible(True)

        ticks = list(range(1, CES_COUNT + 1, 3))
        self._axis.set_axis_on()
        self._axis.set_aspect('auto')
        self._axis.set_xticks(ticks)
        self._axis.set_xticklabels([f'CES{i:02d}' for i in ticks], rotation=90, fontsize=7)
        self._axis.set_ylabel('Color Sample Fidelity ($R_{f,\\mathrm{CES}i}$)')
        self._axis.grid(axis='y', linestyle='--', linewidth=0.6, alpha=0.35)

        min_r = min(metrics.r_values)
        max_r = max(metrics.r_values)
        y_min = 0.0 if min_r >= 0.0 else min(-10.0, math.floor((min_r - 8.0) / 10.0) * 10.0)
        y_max = max(108.0, math.ceil((max_r + 8.0) / 10.0) * 10.0)

        for patch, val in zip(artists.bars.bars, metrics.r_values):
            patch.set_y(0.0)
            patch.set_height(val)
        artists.bars.rf_mean_line.set_ydata([metrics.rf, metrics.rf])

        self._xlim = self._BAR_XLIM
        self._ylim = (y_min, y_max)
        self._axis.set_xlim(*self._xlim)
        self._axis.set_ylim(*self._ylim)
        self._set_caption(title_candidates, self._format_subtitle(metrics, ref_label))

    def _render_active_view(
        self,
        metrics: CESMetrics,
        title_candidates: tuple[str, ...],
        ref_label: str | None = None,
    ) -> None:
        self._cursor.hide()
        if self._view_mode == 'bars':
            self._render_bars(metrics, title_candidates, ref_label)
        else:
            self._render_swatches(metrics, title_candidates, ref_label)

    def _show_placeholder(
        self, text: str, *, color: str, title: str | tuple[str, ...]
    ) -> None:
        self._cursor.hide()
        artists = self._ensure_artists()
        artists.swatches.set_visible(False)
        artists.bars.set_visible(False)
        artists.placeholder_text.set_text(text)
        artists.placeholder_text.set_color(color)
        artists.placeholder_text.set_visible(True)
        title_candidates = (title,) if isinstance(title, str) else tuple(title)
        self._last_metrics = None
        self._last_title_candidates = title_candidates
        self._axis.set_axis_off()
        self._axis.set_aspect('auto')
        self._xlim = self._SWATCH_XLIM if self._view_mode == 'swatches' else self._BAR_XLIM
        self._ylim = self._SWATCH_YLIM if self._view_mode == 'swatches' else self._BAR_DEFAULT_YLIM
        self._axis.set_xlim(*self._xlim)
        self._axis.set_ylim(*self._ylim)
        self._set_caption(title_candidates)

    def _clear(self):
        """Hide CES chart artists and show empty-state placeholder."""
        self._show_placeholder('No data', color='gray', title=self.DEFAULT_TITLE)

    def _compute_ces(self, spectrum) -> CESEval:
        series = spectrum.series()
        dark_active = self._dark_active
        ref_mode, ref_illum, ref_bb, adapt = self._ref_option_sig
        ref_spec = self._reference_spectrum() if ref_mode == 'history' else None
        ref_series_sig = None
        if ref_spec is not None:
            ref_series = ref_spec.series()
            ref_series_sig = (ref_series.wavelengths.tobytes(), ref_series.values.tobytes())
        sig = (
            (series.wavelengths.tobytes(), series.values.tobytes()),
            ref_mode,
            ref_illum,
            ref_bb,
            adapt,
            ref_series_sig,
            dark_active,
        )
        if self._ces_cache is not None and self._ces_cache[0] == sig:
            return self._ces_cache[1]
        if ref_mode == 'auto':
            result = evaluate_ces(spectrum, dark_active=dark_active)
        else:
            result = evaluate_ces(
                spectrum,
                ref_mode=ref_mode,
                ref_illuminant=self._ref_illuminant,
                ref_blackbody_temp=self._ref_blackbody_temp,
                ref_spectrum=ref_spec,
                adapt=adapt,
                dark_active=dark_active,
            )
        self._ces_cache = (sig, result)
        return result

    def _update(self, spectrum, additional_items):
        """Update CES swatch colors or fidelity bars from the current spectrum."""
        del additional_items
        if spectrum.series().empty:
            raw_spec = self._raw_last_data[0]
            if self._dark_active and raw_spec is not None and not raw_spec.series().empty:
                self._show_placeholder(
                    'CES unavailable\n(no wavelength overlap with dark)',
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

        eval_res = self._compute_ces(spectrum)
        if eval_res.error is not None or eval_res.metrics is None:
            self._show_placeholder(
                eval_res.error or 'CES unavailable for this spectrum',
                color='red',
                title=title_candidates,
            )
            return

        self._last_metrics = eval_res.metrics
        self._last_title_candidates = title_candidates
        self._render_active_view(
            eval_res.metrics, title_candidates, self._active_reference_label()
        )

    def apply_options(self, key: str, options: dict) -> OptionApplyResult:
        """Switch view mode without recomputing, or re-evaluate on reference/dark changes."""
        prev_mode = self._view_mode
        prev_ref_sig = self._ref_option_sig
        base_res = super().apply_options(key, options)
        if base_res.redraw:
            return base_res
        if key == 'ces' and self._view_mode != prev_mode:
            self._cursor.hide()
            if self._last_metrics is not None:
                self._render_active_view(
                    self._last_metrics,
                    self._last_title_candidates,
                    self._active_reference_label(),
                )
            return OptionApplyResult(redraw=True)
        if key == 'tm30_reference' and self._ref_option_sig != prev_ref_sig:
            spectrum, additional_items = self._last_data
            if spectrum is None:
                self._clear()
            else:
                self._update(spectrum, additional_items)
            return OptionApplyResult(redraw=True)
        return OptionApplyResult()

    def on_motion(self, event) -> bool:
        """Display hovered CES sample label, hue bin, fidelity, and delta-E."""
        if (
            self._last_metrics is None
            or event is None
            or event.inaxes is not self._axis
            or event.xdata is None
        ):
            return self._cursor.hide()

        x_val = float(event.xdata)
        if not math.isfinite(x_val):
            return self._cursor.hide()

        if self._view_mode == 'bars':
            if x_val < 0.5 or x_val > CES_COUNT + 0.5:
                return self._cursor.hide()
            idx = max(0, min(CES_COUNT - 1, int(round(x_val)) - 1))
            val = self._last_metrics.r_values[idx]
            anchor = (float(idx + 1), val)
            show_dot = True
        else:
            if event.ydata is None:
                return self._cursor.hide()
            y_val = float(event.ydata)
            if (
                not math.isfinite(y_val)
                or not (0.0 <= x_val < self._GRID_COLS)
                or not (0.0 <= y_val < self._GRID_ROWS)
            ):
                return self._cursor.hide()
            col = int(math.floor(x_val))
            row = (self._GRID_ROWS - 1) - int(math.floor(y_val))
            idx = row * self._GRID_COLS + col
            val = self._last_metrics.r_values[idx]
            anchor = (col + 0.5, (self._GRID_ROWS - 1 - row) + 0.5)
            show_dot = False

        bin_num = self._last_metrics.hue_bins[idx]
        delta_e = self._last_metrics.delta_e[idx]
        readout = CursorReadout(
            x=anchor[0],
            y=anchor[1],
            text=f'{CES_LABELS[idx]} (Hue bin {bin_num})\nRf: {val:.1f}  |  ΔE: {delta_e:.2f}',
            show_dot=show_dot,
            show_vline=False,
            show_hline=False,
        )
        return self._cursor.show(readout)

    def on_leave(self, event=None) -> bool:
        """Hide CES hover readout when pointer leaves axes."""
        del event
        return self._cursor.hide()

    def destroy(self):
        """Destroy hover cursor, drop artist/cache refs, and clear figure axes."""
        self._cursor.destroy()
        self._artists = None
        self._ces_cache = None
        self._last_metrics = None
        super().destroy()
