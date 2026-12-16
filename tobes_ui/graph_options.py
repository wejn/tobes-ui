"""Declarative option specs, persistence store, and UI panel for graphs."""

from collections.abc import Callable, Mapping, Sequence
import copy
from dataclasses import dataclass, field
import tkinter as tk
from tkinter import ttk
from typing import Any, Literal


from tobes_ui.controls.axis_control import AxisControl
from tobes_ui.controls.display import DisplayControl
from tobes_ui.controls.overlays import OverlaysControl
from tobes_ui.wrap_frame import WrapFrame


@dataclass(frozen=True)
class OptionSpec:  # pylint: disable=too-many-instance-attributes
    """Declarative specification for a single graph option control panel."""

    key: str
    control_cls: type[Any]
    title: str
    kwargs: Mapping[str, Any] = field(default_factory=dict)
    lim_fetcher: Literal['xlim', 'ylim'] | None = None
    shared: bool = True
    managed_keys: frozenset[str] | None = None
    default: Mapping[str, Any] | None = None

    @property
    def default_data(self) -> dict[str, Any]:
        """Return a deep-copied default option dictionary for this spec."""
        base = self.default if self.default is not None else self.control_cls.DEFAULT_DATA
        return copy.deepcopy(dict(base))


def build_y_axis_option_spec(*, show_log: bool = False) -> OptionSpec:
    """Build a shared Y-Axis OptionSpec with optional logarithmic scale toggle."""
    kwargs: dict[str, object] = {
        'absolute_limits': (-1e6, 1e9),
        'spinbox_width': 7,
    }
    managed = {'mode', 'min', 'max'}
    default: dict[str, object] = {
        'mode': AxisControl.DEFAULT_MODE,
        'min': 0.0,
        'max': 65535.0,
    }
    if show_log:
        kwargs['show_log'] = True
        managed.add('scale')
        default['scale'] = AxisControl.DEFAULT_SCALE
    return OptionSpec(
        key='y_axis',
        control_cls=AxisControl,
        title='Y-Axis',
        kwargs=kwargs,
        lim_fetcher='ylim',
        shared=True,
        managed_keys=frozenset(managed),
        default=default,
    )


def build_display_option_spec(
    *,
    show_raw_data_toggle: bool = True,
    show_legend_toggle: bool = False,
    show_shadows_toggle: bool = False,
) -> OptionSpec:
    """Build a shared DisplayControl OptionSpec with scoped managed_keys."""
    kwargs: dict[str, bool] = {}
    managed: set[str] = set()
    default: dict[str, bool] = {}
    if show_raw_data_toggle:
        managed.add('raw_data')
        default['raw_data'] = DisplayControl.INITIAL_RAW_DATA
    else:
        kwargs['show_raw_data_toggle'] = False
    if show_legend_toggle:
        kwargs['show_legend_toggle'] = True
        managed.add('show_legend')
        default['show_legend'] = DisplayControl.INITIAL_SHOW_LEGEND
    if show_shadows_toggle:
        kwargs['show_shadows_toggle'] = True
        managed.add('show_shadows')
        default['show_shadows'] = DisplayControl.INITIAL_SHOW_SHADOWS
    return OptionSpec(
        key='display',
        control_cls=DisplayControl,
        title='Display',
        kwargs=kwargs,
        shared=True,
        managed_keys=frozenset(managed),
        default=default,
    )


def build_overlays_option_spec(*, show_bands_toggle: bool = True) -> OptionSpec:
    """Build a shared OverlaysControl OptionSpec with scoped managed_keys."""
    kwargs: dict[str, bool] = {}
    managed = {'photopic', 'scotopic', 'melanopic', 'blackbody', 'blackbody_temp'}
    default = {
        'photopic': False,
        'scotopic': False,
        'melanopic': False,
        'blackbody': False,
        'blackbody_temp': OverlaysControl.DEFAULT_BLACKBODY_TEMP,
    }
    if show_bands_toggle:
        managed.add('spectrum_bands')
        default['spectrum_bands'] = False
    else:
        kwargs['show_bands_toggle'] = False
    return OptionSpec(
        key='overlays',
        control_cls=OverlaysControl,
        title='Overlays',
        kwargs=kwargs,
        shared=True,
        managed_keys=frozenset(managed),
        default=default,
    )


class GraphOptionsStore:
    """In-memory store of graph options supporting shared and per-type specs."""

    def __init__(self) -> None:
        self._data: dict[Any, dict[str, Any]] = {}

    @staticmethod
    def _store_key(graph_type: Any, spec: OptionSpec) -> Any:
        return spec.key if spec.shared else (graph_type, spec.key)

    @staticmethod
    def _effective_for(spec: OptionSpec, stored: Mapping[str, Any] | None) -> dict[str, Any]:
        defaults = spec.default_data
        if stored is None:
            return defaults
        if spec.managed_keys is not None:
            projected = {k: v for k, v in stored.items() if k in spec.managed_keys}
            return copy.deepcopy(defaults | projected)
        return copy.deepcopy(defaults | dict(stored))

    def get(self, graph_type: Any, spec: OptionSpec) -> dict[str, Any]:
        """Return the effective deep-copied option dict for (graph_type, spec)."""
        stored = self._data.get(self._store_key(graph_type, spec))
        return self._effective_for(spec, stored)

    def options_for(
        self, graph_type: Any, specs: Sequence[OptionSpec]
    ) -> dict[str, dict[str, Any]]:
        """Return effective option dicts keyed by spec.key for all specs."""
        return {spec.key: self.get(graph_type, spec) for spec in specs}

    def set(
        self, graph_type: Any, spec: OptionSpec, value: Mapping[str, Any]
    ) -> tuple[bool, dict[str, Any]]:
        """Persist value for (graph_type, spec), preserving unmanaged sub-keys.

        Returns ``(changed, effective_value_for_graph)``.
        """
        skey = self._store_key(graph_type, spec)
        prev_effective = self.get(graph_type, spec)
        existing = self._data.get(skey, {})

        if spec.managed_keys is not None:
            unmanaged = {
                k: v for k, v in existing.items() if k not in spec.managed_keys
            }
            managed = {
                k: v for k, v in value.items() if k in spec.managed_keys
            }
            new_stored = unmanaged | managed
        else:
            new_stored = dict(value)

        new_effective = self._effective_for(spec, new_stored)
        changed = new_effective != prev_effective
        if changed:
            self._data[skey] = copy.deepcopy(new_stored)

        return changed, new_effective


class GraphOptionsPanel:  # pylint: disable=too-few-public-methods
    """Composition wrapper rendering wrapping option control panels from specs."""

    def __init__(  # pylint: disable=too-many-arguments
        self,
        parent: Any,
        specs: Sequence[OptionSpec],
        initial_options: Mapping[str, Mapping[str, Any]],
        on_change: Callable[[str, dict[str, Any]], None] | None,
        *,
        lim_fetchers: Mapping[str, Callable[[], Any]] | None = None,
        empty_text: str = "No options for this graph.",
        on_height_change: Callable[[int], None] | None = None,
    ) -> None:
        self._on_change = on_change
        self._controls: dict[str, Any] = {}

        fetchers = lim_fetchers or {}
        if not specs:
            self._frame: Any = tk.Frame(parent)
            self._frame.grid(row=0, column=0, sticky='nsew')
            self._frame.grid_columnconfigure(0, weight=1)
            self._frame.grid_rowconfigure(0, weight=1)
            ttk.Label(self._frame, text=empty_text).grid(
                row=0, column=0, sticky='ew', padx=2
            )
        else:
            self._frame = WrapFrame(
                parent, padx=5, pady=5, on_height_change=on_height_change
            )
            self._frame.grid(row=0, column=0, sticky='nsew')
            for spec in specs:
                ctrl_kwargs = dict(spec.kwargs)
                if spec.lim_fetcher is not None and spec.lim_fetcher in fetchers:
                    ctrl_kwargs['lim_fetcher'] = fetchers[spec.lim_fetcher]
                data = copy.deepcopy(
                    dict(initial_options.get(spec.key, spec.default_data))
                )
                control = spec.control_cls(
                    parent=self._frame,
                    text=spec.title,
                    data=data,
                    on_change=self._make_handler(spec.key),
                    **ctrl_kwargs,
                )
                self._controls[spec.key] = control
            self._frame.add_many(self._controls.values())

    def _make_handler(self, key: str) -> Callable[[dict[str, Any]], None]:
        def _handle(value: dict[str, Any]) -> None:
            if self._on_change is not None:
                self._on_change(key, value)
        return _handle

    def destroy(self) -> None:
        """Destroy the option panel frame and its child controls."""
        self._frame.destroy()
