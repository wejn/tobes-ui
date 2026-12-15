"""Declarative option specs, persistence store, and UI panel for graphs."""

from collections.abc import Callable, Mapping, Sequence
import copy
from dataclasses import dataclass, field
import tkinter as tk
from tkinter import ttk
from typing import Any, Literal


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
        base = self.default if self.default is not None else self.control_cls.default_data
        return copy.deepcopy(dict(base))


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
