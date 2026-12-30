"""CRI R1-R15 bar graph implementation."""

from dataclasses import dataclass
import math

from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.text import Text

from .cri import CRI_BAR_COLORS, CRI_LABELS, CRI_NAMES, CRIEval, CRIMetrics, evaluate_cri
from .graph_base import CursorReadout, Graph, GraphCursor, build_display_option_spec


@dataclass
class _CRIArtists:
    """Reusable Matplotlib artists owned by :class:`GraphCRI`."""

    bars: list[Rectangle]
    value_labels: list[Text]
    zero_line: Line2D
    ref_100_line: Line2D
    split_line: Line2D
    placeholder_text: Text

    def set_chart_visible(self, visible: bool) -> None:
        """Show or hide all chart bars, labels, and guide lines."""
        for patch in self.bars:
            patch.set_visible(visible)
        for label in self.value_labels:
            label.set_visible(visible)
        self.zero_line.set_visible(visible)
        self.ref_100_line.set_visible(visible)
        self.split_line.set_visible(visible)


class GraphCRI(Graph):
    """CIE CRI R1-R15 bar chart with CCT, Ra, and Re summary header."""

    DEFAULT_TITLE = 'CRI'
    ZOOMABLE = False
    OPTION_PANELS = (build_display_option_spec(show_raw_data_toggle=False),)
    _XLIM = (-0.6, 14.6)
    _DEFAULT_YLIM = (0.0, 112.0)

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
        self._artists: _CRIArtists | None = None
        self._cri_cache: tuple[tuple[bytes, bytes], CRIEval] | None = None
        self._last_metrics: CRIMetrics | None = None

        self._configure_axes()
        self._ensure_artists()
        self.update(
            spectrum, additional_items, current_item=current_item, reference=reference, dark=dark
        )

    def _configure_axes(self) -> None:
        self._axis.set_axis_on()
        self._axis.set_aspect('auto')
        self._axis.set_xticks(range(len(CRI_LABELS)))
        self._axis.set_xticklabels(CRI_LABELS)
        self._axis.set_ylabel('CRI ($R_i$)')
        self._axis.grid(axis='y', linestyle='--', linewidth=0.6, alpha=0.35)
        self._xlim = self._XLIM
        self._ylim = self._DEFAULT_YLIM
        self._axis.set_xlim(*self._xlim)
        self._axis.set_ylim(*self._ylim)

    def _ensure_artists(self) -> _CRIArtists:
        if (
            self._artists is not None
            and self._artists.zero_line.axes is self._axis
        ):
            return self._artists

        container = self._axis.bar(
            range(len(CRI_LABELS)),
            [0.0] * len(CRI_LABELS),
            width=0.72,
            color=CRI_BAR_COLORS,
            edgecolor='#333333',
            linewidth=0.6,
            zorder=3,
        )
        value_labels = [
            self._axis.text(
                idx,
                0.0,
                '',
                ha='center',
                va='bottom',
                fontsize=8,
                color='#222222',
                zorder=5,
                visible=False,
            )
            for idx in range(len(CRI_LABELS))
        ]
        zero_line = self._axis.axhline(0.0, color='#444444', linewidth=0.9, zorder=2)
        ref_100_line = self._axis.axhline(
            100.0, color='#888888', linestyle=':', linewidth=0.8, zorder=1
        )
        split_line = self._axis.axvline(
            7.5, color='#999999', linestyle='--', linewidth=0.9, alpha=0.7, zorder=1
        )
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
        self._artists = _CRIArtists(
            bars=list(container.patches),
            value_labels=value_labels,
            zero_line=zero_line,
            ref_100_line=ref_100_line,
            split_line=split_line,
            placeholder_text=placeholder_text,
        )
        return self._artists

    def _show_placeholder(self, text: str, *, color: str, title: str | tuple[str, ...]) -> None:
        self._cursor.hide()
        artists = self._ensure_artists()
        artists.set_chart_visible(False)
        artists.placeholder_text.set_text(text)
        artists.placeholder_text.set_color(color)
        artists.placeholder_text.set_visible(True)
        self._last_metrics = None
        self._xlim = self._XLIM
        self._ylim = self._DEFAULT_YLIM
        self._axis.set_xlim(*self._xlim)
        self._axis.set_ylim(*self._ylim)
        self._set_title_candidates((title,) if isinstance(title, str) else title)

    def _clear(self):
        """Hide CRI bars and show empty-state placeholder."""
        self._show_placeholder('No data', color='gray', title=self.DEFAULT_TITLE)

    def _compute_cri(self, spectrum) -> CRIEval:
        series = spectrum.series()
        dark_active = self._dark_active
        sig = (series.wavelengths.tobytes(), series.values.tobytes(), dark_active)
        if self._cri_cache is not None and self._cri_cache[0] == sig:
            return self._cri_cache[1]
        result = evaluate_cri(spectrum, dark_active=dark_active)
        self._cri_cache = (sig, result)
        return result

    def _render_metrics(self, metrics: CRIMetrics, title_candidates: tuple[str, ...]) -> None:
        self._cursor.hide()
        artists = self._ensure_artists()
        artists.placeholder_text.set_visible(False)
        artists.set_chart_visible(True)

        min_r = min(metrics.r_values)
        max_r = max(metrics.r_values)
        y_min = 0.0 if min_r >= 0.0 else min(-20.0, math.floor((min_r - 14.0) / 10.0) * 10.0)
        y_max = max(112.0, math.ceil((max_r + 12.0) / 10.0) * 10.0)
        label_offset = 0.015 * (y_max - y_min)

        for idx, (patch, label, val) in enumerate(
            zip(artists.bars, artists.value_labels, metrics.r_values)
        ):
            patch.set_y(0.0)
            patch.set_height(val)
            if val >= 0.0:
                label.set_position((idx, val + label_offset))
                label.set_va('bottom')
            else:
                label.set_position((idx, val - label_offset))
                label.set_va('top')
            label.set_text(f'{val:.1f}')

        self._xlim = self._XLIM
        self._ylim = (y_min, y_max)
        self._axis.set_xlim(*self._xlim)
        self._axis.set_ylim(*self._ylim)
        self._set_title_candidates(
            title_candidates,
            extra_lines=(
                f'CCT: {metrics.cct:.0f} K  |  Ra: {metrics.ra:.1f}  |  Re: {metrics.re:.1f}',
            ),
        )

    def _update(self, spectrum, additional_items):
        """Update CRI bar heights, labels, Y-axis bounds, and summary header."""
        del additional_items
        if spectrum.series().empty:
            raw_spec = self._raw_last_data[0]
            if self._dark_active and raw_spec is not None and not raw_spec.series().empty:
                self._show_placeholder(
                    'CRI unavailable\n(no wavelength overlap with dark)',
                    color='red',
                    title=self._spectrum_title_candidates(raw_spec, dark_active=True),
                )
                return
            self._clear()
            return

        title_candidates = self._spectrum_title_candidates(spectrum)
        eval_res = self._compute_cri(spectrum)
        if eval_res.error is not None or eval_res.metrics is None:
            self._show_placeholder(
                eval_res.error or 'CRI unavailable for this spectrum',
                color='red',
                title=title_candidates,
            )
            return

        self._last_metrics = eval_res.metrics
        self._render_metrics(eval_res.metrics, title_candidates)

    def on_motion(self, event) -> bool:
        """Display hovered R1-R15 sample value and description."""
        if (
            self._last_metrics is None
            or event is None
            or event.inaxes is not self._axis
            or event.xdata is None
        ):
            return self._cursor.hide()
        x_val = float(event.xdata)
        if not math.isfinite(x_val) or x_val < -0.5 or x_val > len(CRI_LABELS) - 0.5:
            return self._cursor.hide()
        idx = max(0, min(len(CRI_LABELS) - 1, int(round(x_val))))
        val = self._last_metrics.r_values[idx]
        readout = CursorReadout(
            x=float(idx),
            y=val,
            text=f'{CRI_LABELS[idx]}: {val:.1f}\n{CRI_NAMES[idx]}',
            show_dot=True,
            show_vline=False,
            show_hline=False,
        )
        return self._cursor.show(readout)

    def on_leave(self, event=None) -> bool:
        """Hide CRI hover readout when pointer leaves axes."""
        del event
        return self._cursor.hide()

    def destroy(self):
        """Destroy hover cursor, drop artist/cache refs, and clear figure axes."""
        self._cursor.destroy()
        self._artists = None
        self._cri_cache = None
        self._last_metrics = None
        super().destroy()
