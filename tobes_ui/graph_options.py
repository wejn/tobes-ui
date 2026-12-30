"""Declarative option specs, persistence store, and UI panel for graphs."""

from collections.abc import Callable, Mapping, Sequence
import copy
from dataclasses import dataclass, field
import json
from pathlib import Path
import tkinter as tk
from tkinter import ttk
from typing import Any, Literal

from tobes_ui.app_settings import atomic_write_json
from tobes_ui.controls.axis_control import AxisControl
from tobes_ui.controls.ces import CESControl, CESReferenceControl
from tobes_ui.controls.display import DisplayControl
from tobes_ui.controls.gamut import GamutControl
from tobes_ui.controls.illuminants import IlluminantsControl
from tobes_ui.controls.overlays import OverlaysControl
from tobes_ui.logger import LOGGER
from tobes_ui.types import GraphType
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


def build_x_axis_option_spec(*, show_include_ref: bool = False) -> OptionSpec:
    """Build a shared X-Axis OptionSpec with optional +Ref auto-range toggle."""
    kwargs: dict[str, object] = {
        'show_vis': True,
        'allow_float': False,
        'absolute_limits': (0, 10000),
    }
    managed = {'mode', 'min', 'max'}
    default: dict[str, object] = {
        'mode': AxisControl.DEFAULT_MODE,
        'min': 0,
        'max': 10000,
    }
    if show_include_ref:
        kwargs['show_include_ref'] = True
        managed.add('include_ref')
        default['include_ref'] = False
    return OptionSpec(
        key='x_axis',
        control_cls=AxisControl,
        title='X-Axis',
        kwargs=kwargs,
        lim_fetcher='xlim',
        shared=True,
        managed_keys=frozenset(managed),
        default=default,
    )


def build_y_axis_option_spec(
    *,
    show_log: bool = False,
    show_include_ref: bool = False,
    shared: bool = True,
) -> OptionSpec:
    """Build a Y-Axis OptionSpec with optional log scale, +Ref toggle, and sharing."""
    kwargs: dict[str, object] = {
        'absolute_limits': (-1e6, 1e9),
        'spinbox_width': 8,
    }
    managed = {'mode', 'min', 'max'}
    default: dict[str, object] = {
        'mode': AxisControl.DEFAULT_MODE,
        'min': 0.0,
        'max': 65535.0,
    }
    if show_include_ref:
        kwargs['show_include_ref'] = True
        managed.add('include_ref')
        default['include_ref'] = False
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
        shared=shared,
        managed_keys=frozenset(managed),
        default=default,
    )


def build_display_option_spec(  # pylint: disable=too-many-arguments
    *,
    show_raw_data_toggle: bool = True,
    show_subtract_dark_toggle: bool = True,
    show_legend_toggle: bool = False,
    show_shadows_toggle: bool = False,
    show_bb_locus_toggle: bool = False,
    show_isotherms_toggle: bool = False,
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
    if show_subtract_dark_toggle:
        managed.add('subtract_dark')
        default['subtract_dark'] = DisplayControl.INITIAL_SUBTRACT_DARK
    else:
        kwargs['show_subtract_dark_toggle'] = False
    if show_legend_toggle:
        kwargs['show_legend_toggle'] = True
        managed.add('show_legend')
        default['show_legend'] = DisplayControl.INITIAL_SHOW_LEGEND
    if show_shadows_toggle:
        kwargs['show_shadows_toggle'] = True
        managed.add('show_shadows')
        default['show_shadows'] = DisplayControl.INITIAL_SHOW_SHADOWS
    if show_bb_locus_toggle:
        kwargs['show_bb_locus_toggle'] = True
        managed.add('show_bb_locus')
        default['show_bb_locus'] = DisplayControl.INITIAL_SHOW_BB_LOCUS
    if show_isotherms_toggle:
        kwargs['show_isotherms_toggle'] = True
        managed.add('show_isotherms')
        default['show_isotherms'] = DisplayControl.INITIAL_SHOW_ISOTHERMS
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


def build_gamut_option_spec() -> OptionSpec:
    """Build a shared GamutControl OptionSpec for chromaticity diagrams."""
    return OptionSpec(
        key='gamut',
        control_cls=GamutControl,
        title='Gamut',
        shared=True,
        managed_keys=frozenset(GamutControl.DEFAULT_DATA),
        default=dict(GamutControl.DEFAULT_DATA),
    )


def build_illuminants_option_spec() -> OptionSpec:
    """Build a shared IlluminantsControl OptionSpec for chromaticity diagrams."""
    return OptionSpec(
        key='illuminants',
        control_cls=IlluminantsControl,
        title='Illuminants',
        shared=True,
        managed_keys=frozenset(IlluminantsControl.DEFAULT_DATA),
        default=dict(IlluminantsControl.DEFAULT_DATA),
    )


def build_ces_option_spec() -> OptionSpec:
    """Build a per-graph CESControl OptionSpec for CES color chart views."""
    return OptionSpec(
        key='ces',
        control_cls=CESControl,
        title='CES View',
        shared=False,
        managed_keys=frozenset(CESControl.DEFAULT_DATA),
        default=dict(CESControl.DEFAULT_DATA),
    )


def build_tm30_reference_option_spec(*, show_adapt_toggle: bool = True) -> OptionSpec:
    """Build a shared CESReferenceControl OptionSpec for TM-30 and CES graphs."""
    managed = {'ref_mode', 'illuminant', 'blackbody_temp'}
    default = {
        'ref_mode': CESReferenceControl.DEFAULT_REF_MODE,
        'illuminant': CESReferenceControl.DEFAULT_ILLUMINANT,
        'blackbody_temp': CESReferenceControl.DEFAULT_BLACKBODY_TEMP,
    }
    kwargs: dict[str, bool] = {}
    if show_adapt_toggle:
        managed.add('adapt')
        default['adapt'] = CESReferenceControl.DEFAULT_ADAPT
    else:
        kwargs['show_adapt_toggle'] = False
    return OptionSpec(
        key='tm30_reference',
        control_cls=CESReferenceControl,
        title='Reference',
        kwargs=kwargs,
        shared=True,
        managed_keys=frozenset(managed),
        default=default,
    )


class GraphOptionsStore:
    """Store of graph options supporting shared, per-type, and JSON persistence."""

    def __init__(self, path: Path | str | None = None) -> None:
        self._path = Path(path) if path is not None else None
        self._data: dict[Any, dict[str, Any]] = {}

    @property
    def path(self) -> Path | None:
        """Filesystem path where graph options JSON is persisted, if any."""
        return self._path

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

    def to_dict(self) -> dict[str, Any]:
        """Serialize stored shared and per-graph option dictionaries to JSON-friendly dicts."""
        shared: dict[str, Any] = {}
        per_graph: dict[str, dict[str, Any]] = {}
        for skey, val in self._data.items():
            if isinstance(skey, str):
                shared[skey] = copy.deepcopy(val)
            elif isinstance(skey, tuple) and len(skey) == 2:
                graph_type, opt_key = skey
                type_name = (
                    graph_type.name
                    if isinstance(graph_type, GraphType)
                    else str(graph_type)
                )
                per_graph.setdefault(type_name, {})[str(opt_key)] = copy.deepcopy(val)
        return {'shared': shared, 'per_graph': per_graph}

    @staticmethod
    def _parse_shared(
        raw_shared: Any, target: dict[Any, dict[str, Any]]
    ) -> None:
        if raw_shared is None:
            return
        if not isinstance(raw_shared, Mapping):
            LOGGER.warning(
                "Ignoring non-object 'shared' section in graph options (%s)",
                type(raw_shared).__name__,
            )
            return
        for key, val in raw_shared.items():
            if isinstance(key, str) and isinstance(val, Mapping):
                target[key] = copy.deepcopy(dict(val))
            else:
                LOGGER.warning("Ignoring malformed shared graph option %r", key)

    @staticmethod
    def _parse_per_graph(
        raw_per_graph: Any, target: dict[Any, dict[str, Any]]
    ) -> None:
        if raw_per_graph is None:
            return
        if not isinstance(raw_per_graph, Mapping):
            LOGGER.warning(
                "Ignoring non-object 'per_graph' section in graph options (%s)",
                type(raw_per_graph).__name__,
            )
            return
        for type_name, opts_map in raw_per_graph.items():
            if not isinstance(type_name, str):
                LOGGER.warning("Ignoring non-string graph type key %r", type_name)
                continue
            try:
                graph_type = GraphType[type_name]
            except KeyError:
                LOGGER.warning(
                    "Ignoring unknown graph type %r in graph options", type_name
                )
                continue
            if not isinstance(opts_map, Mapping):
                LOGGER.warning(
                    "Ignoring non-object options map for graph type %s", type_name
                )
                continue
            for opt_key, val in opts_map.items():
                if isinstance(opt_key, str) and isinstance(val, Mapping):
                    target[(graph_type, opt_key)] = copy.deepcopy(dict(val))
                else:
                    LOGGER.warning(
                        "Ignoring malformed graph option %r for %s",
                        opt_key,
                        type_name,
                    )

    def load_dict(self, raw: Any) -> None:
        """Replace store state from a parsed dictionary, ignoring invalid entries."""
        if not isinstance(raw, Mapping):
            LOGGER.warning(
                "Ignoring non-object graph options payload (%s)", type(raw).__name__
            )
            self._data = {}
            return
        loaded: dict[Any, dict[str, Any]] = {}
        self._parse_shared(raw.get('shared'), loaded)
        self._parse_per_graph(raw.get('per_graph'), loaded)
        self._data = loaded

    def load(self) -> None:
        """Load persisted graph options from ``path``, falling back cleanly on error."""
        if self._path is None or not self._path.exists():
            return
        try:
            raw_text = self._path.read_text(encoding='utf-8')
            data = json.loads(raw_text)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            LOGGER.warning("Failed to read graph options from %s: %s", self._path, exc)
            self._data = {}
            return
        if not isinstance(data, Mapping):
            LOGGER.warning(
                "Ignoring non-object graph options payload in %s (%s)",
                self._path,
                type(data).__name__,
            )
            self._data = {}
            return
        self.load_dict(data)

    def save(self) -> None:
        """Atomically persist graph options to ``path`` when file-backed."""
        if self._path is None:
            return
        atomic_write_json(self._path, self.to_dict(), prefix='.graph_options-')

    def remove(self) -> bool:
        """Remove persisted graph options file from disk if present.

        Returns ``True`` if a file was removed, ``False`` if unbacked or absent.
        """
        if self._path is None:
            return False
        try:
            self._path.unlink()
        except FileNotFoundError:
            return False
        return True


class GraphOptionsPanel:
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
        defer_mount: bool = False,
        dark_available: bool = False,
        blackbody_available: bool = True,
    ) -> None:
        self._on_change = on_change
        self._controls: dict[str, Any] = {}

        fetchers = lim_fetchers or {}
        if not specs:
            self._frame: Any = tk.Frame(parent)
            self._frame.grid_columnconfigure(0, weight=1)
            self._frame.grid_rowconfigure(0, weight=1)
            ttk.Label(self._frame, text=empty_text).grid(
                row=0, column=0, sticky='ew', padx=2
            )
        else:
            self._frame = WrapFrame(
                parent, padx=5, pady=5, on_height_change=on_height_change
            )
            for spec in specs:
                ctrl_kwargs = dict(spec.kwargs)
                if spec.lim_fetcher is not None and spec.lim_fetcher in fetchers:
                    ctrl_kwargs['lim_fetcher'] = fetchers[spec.lim_fetcher]
                if spec.control_cls is DisplayControl:
                    ctrl_kwargs['dark_available'] = dark_available
                elif spec.control_cls is OverlaysControl:
                    ctrl_kwargs['blackbody_available'] = blackbody_available
                self._controls[spec.key] = spec.control_cls(
                    parent=self._frame,
                    text=spec.title,
                    data=copy.deepcopy(dict(initial_options.get(spec.key, spec.default_data))),
                    on_change=self._make_handler(spec.key),
                    **ctrl_kwargs,
                )
            if getattr(self._frame, 'tk', None) is not None:
                try:
                    self._frame.update_idletasks()
                except tk.TclError:
                    pass
            self._frame.add_many(self._controls.values())
        if not defer_mount:
            self.mount()

    def set_dark_available(self, available: bool) -> None:
        """Forward dark-spectrum availability to the mounted DisplayControl, if present."""
        display_ctrl = self._controls.get('display')
        if display_ctrl is not None and hasattr(display_ctrl, 'set_dark_available'):
            display_ctrl.set_dark_available(available)

    def set_blackbody_available(self, available: bool) -> None:
        """Forward blackbody availability to the mounted OverlaysControl, if present."""
        overlays_ctrl = self._controls.get('overlays')
        if overlays_ctrl is not None and hasattr(overlays_ctrl, 'set_blackbody_available'):
            overlays_ctrl.set_blackbody_available(available)

    def mount(self) -> None:
        """Grid the constructed options panel into its parent container."""
        self._frame.grid(row=0, column=0, sticky='nsew')

    def _make_handler(self, key: str) -> Callable[[dict[str, Any]], None]:
        def _handle(value: dict[str, Any]) -> None:
            if self._on_change is not None:
                self._on_change(key, value)
        return _handle

    def destroy(self) -> None:
        """Destroy the option panel frame and its child controls."""
        self._frame.destroy()
