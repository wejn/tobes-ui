"""Class to talk to Spectrometers"""

# pylint: disable=too-many-instance-attributes

from abc import ABC, abstractmethod
import copy
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
import json
import pprint
import threading
from typing import Any, Callable

import colour
import numpy as np

from tobes_ui.logger import LOGGER
from tobes_ui.properties import EnumProperty, IntProperty, PropertyContainer


@dataclass(frozen=True)
class BasicInfo:
    """Basic spectrometer info"""
    device_type: 'Spectrometer'
    device_id: str
    wavelength_range: range
    exposure_mode: 'ExposureMode'
    time: float


class ExposureMode(Enum):
    """Type of exposure mode"""
    MANUAL = 0x00
    AUTOMATIC = 0x01

    def __str__(self):
        """Convert to readable string"""
        return str(self.name).lower()


class ExposureStatus(Enum):
    """Status of exposure"""
    NORMAL = 0x00
    OVER = 0x01
    UNDER = 0x02
    MIXED = 0x03

    def __str__(self):
        """Convert to readable string"""
        return str(self.name).lower()


class SpectrumEncoder(json.JSONEncoder):
    """Custom encoder to serialize various classes in meta and processed spectra"""
    def default(self, o):
        if isinstance(o, np.poly1d):
            result = o.coefficients.tolist()
        elif isinstance(o, np.ndarray):
            result = o.tolist()
        elif isinstance(o, np.floating):
            result = float(o)
        elif isinstance(o, np.integer):
            result = int(o)
        elif isinstance(o, range):
            result = (o.start, o.stop)
        elif isinstance(o, (ExposureMode, ExposureStatus)):
            result = str(o)
        else:
            return super().default(o)
        return result


@dataclass(frozen=True)
class SpectrumBounds:
    """Precomputed wavelength and intensity bounds for a spectral series."""
    x_min: float
    x_max: float
    y_min: float
    y_min_pos: float | None
    y_max: float


@dataclass(frozen=True)
class SpectrumSeries:
    """Immutable, wavelength-sorted (wavelengths, values) arrays with bounds."""
    wavelengths: np.ndarray
    values: np.ndarray
    bounds: SpectrumBounds | None

    @property
    def empty(self) -> bool:
        """Return True if the series contains no points."""
        return self.bounds is None


def finalize_finite_series(
    wls: np.ndarray, vals: np.ndarray, *, mask_nonfinite: bool = False
) -> SpectrumSeries:
    """Freeze (wls, vals) into a read-only SpectrumSeries with finite-only bounds."""
    finite = np.isfinite(wls) & np.isfinite(vals)
    if not np.any(finite):
        empty = np.empty(0, dtype=np.float64)
        empty.setflags(write=False)
        return SpectrumSeries(empty, empty, None)

    if mask_nonfinite:
        vals[~finite] = np.nan
    wls.setflags(write=False)
    vals.setflags(write=False)

    finite_wls = wls[finite]
    finite_vals = vals[finite]
    pos = finite_vals[finite_vals > 0]
    bounds = SpectrumBounds(
        x_min=float(finite_wls[0]),
        x_max=float(finite_wls[-1]),
        y_min=float(finite_vals.min()),
        y_min_pos=float(pos.min()) if pos.size else None,
        y_max=float(finite_vals.max()),
    )
    return SpectrumSeries(wls, vals, bounds)


def _build_series(wavelengths, values) -> SpectrumSeries:
    """Build a read-only, sorted SpectrumSeries from raw or dict-backed iterables."""
    if wavelengths is None or values is None or len(wavelengths) == 0 or len(values) == 0:
        empty = np.empty(0, dtype=np.float64)
        empty.setflags(write=False)
        return SpectrumSeries(empty, empty, None)

    wls = np.asarray(wavelengths, dtype=np.float64)
    vals = np.asarray(values, dtype=np.float64)
    if wls.size != vals.size:
        n = min(wls.size, vals.size)
        wls, vals = wls[:n], vals[:n]

    if wls.size > 1 and np.any(wls[1:] < wls[:-1]):
        order = np.argsort(wls)
        wls, vals = wls[order], vals[order]
    else:
        wls, vals = wls.copy(), vals.copy()

    return finalize_finite_series(wls, vals, mask_nonfinite=False)


@dataclass(frozen=True)
class Spectrum:
    """Wraps measured spectrum.

    Note: the `series` and `bounds` caches don't refresh if you mutate the
    underlying `spd`, `wavelengths_raw`, or `spd_raw` containers in place.
    Use `dataclasses.replace()` to derive a modified Spectrum.
    """
    status: ExposureStatus
    exposure: ExposureMode
    time: float
    spd: dict[int, float]
    wavelength_range: range
    wavelengths_raw: list[float]
    spd_raw: list[float]
    ts: datetime # pylint: disable=invalid-name
    name: str
    y_axis: str
    device: str
    meta: dict[str, Any]
    _spd_cache: SpectrumSeries | None = field(
        default=None, init=False, repr=False, compare=False
    )
    _raw_cache: SpectrumSeries | None = field(
        default=None, init=False, repr=False, compare=False
    )

    REQUIRED_KEYS = [
            'status',
            'exposure',
            'time',
            'spd',
            'ts',
    ]

    def series(self, *, raw: bool = False) -> SpectrumSeries:
        """Return cached sorted (wavelengths, values) and bounds for spd or raw data."""
        if not raw:
            if self._spd_cache is not None:
                return self._spd_cache
            if not self.spd:
                result = _build_series(None, None)
            else:
                result = _build_series(list(self.spd.keys()), list(self.spd.values()))
            object.__setattr__(self, '_spd_cache', result)
            return result

        if self._raw_cache is not None:
            return self._raw_cache
        result = _build_series(self.wavelengths_raw, self.spd_raw)
        object.__setattr__(self, '_raw_cache', result)
        return result

    def bounds(self, *, raw: bool = False) -> SpectrumBounds | None:
        """Return cached SpectrumBounds for spd or raw data, or None if empty."""
        return self.series(raw=raw).bounds

    def to_json(self) -> str:
        """Convert Spectrum to json"""
        return json.dumps({
            "status": str(self.status),
            "exposure": str(self.exposure),
            "time": self.time,
            "spd": self.spd,
            "wavelength_range": [
                self.wavelength_range.start,
                self.wavelength_range.stop
            ],
            "wavelengths_raw": self.wavelengths_raw,
            "spd_raw": self.spd_raw,
            "ts": self.ts.timestamp(),
            "name": self.name,
            "y_axis": self.y_axis,
            "device": self.device,
            "meta": self.meta,
        }, indent=4, cls=SpectrumEncoder)

    def to_spectral_distribution(self, *, raw: bool = False):
        """Convert Spectrum to colour.SpectralDistribution"""
        if not raw:
            return colour.SpectralDistribution(self.spd, name=str(self.ts))
        raw_series = self.series(raw=True)
        return colour.SpectralDistribution(
            raw_series.values, raw_series.wavelengths, name=str(self.ts)
        )

    def graph_title(self):
        """Convert spectrum to graph title."""
        spd_name = str(self.ts)
        if self.name is not None and self.name:
            return f'{self.name} ({spd_name})'
        return spd_name

    @staticmethod
    def _reject_non_finite_json(token: str):
        raise ValueError(f'non-finite JSON constant: {token!r}')

    @classmethod
    def from_json(cls, json_str: str) -> "Spectrum":
        """Convert json string to Spectrum"""
        data = json.loads(json_str, parse_constant=cls._reject_non_finite_json)
        if not set(cls.REQUIRED_KEYS).issubset(set(data.keys())):
            raise ValueError('missing some required keys,' +
                             f' want: {set(cls.REQUIRED_KEYS)},' +
                             f' have: {set(data.keys())}')
        if "wavelength_range" not in data:
            wls = {int(k) for k,v in data["spd"].items()}
            data["wavelength_range"] = [min(wls), max(wls)]
        if "wavelengths_raw" not in data:
            data["wavelengths_raw"] = [int(k) for k, v in data["spd"].items()]
        if "spd_raw" not in data:
            data["spd_raw"] = [v for k, v in data["spd"].items()]
        if "name" not in data:
            data["name"] = None
        if "y_axis" not in data:
            data["y_axis"] = 'counts'
        if "device" not in data:
            data["device"] = None
        if "meta" not in data:
            data["meta"] = {}
        return cls(
            status=ExposureStatus[data["status"].upper()],
            exposure=ExposureMode[data["exposure"].upper()],
            time=data["time"],
            spd={ int(k): v for k,v in data["spd"].items()},
            wavelength_range=range(
                data["wavelength_range"][0],
                data["wavelength_range"][1]
            ),
            wavelengths_raw=data["wavelengths_raw"],
            spd_raw=data["spd_raw"],
            ts=datetime.fromtimestamp(data["ts"]),
            name=data["name"],
            y_axis=data["y_axis"],
            device=data["device"],
            meta=data["meta"],
        )

    @classmethod
    def from_file(cls, name: str) -> "Spectrum":
        """Load Spectrum from given file"""
        with open(name, 'r', encoding='utf-8') as file:
            return cls.from_json(file.read())


class SpectrometerError(Exception):
    """Common subclass for exception thrown by Spectrometer instances."""


class CaptureError(SpectrometerError):
    """Capture error from stream_data()."""


class SpectrometerProperties(PropertyContainer):
    """Properties common to all spectrometers."""
    exposure_mode = EnumProperty(ExposureMode)
    exposure_time = IntProperty(min_value=1, max_value=5000000) # needs adj @ runtime


class Spectrometer(ABC):
    """Abstract base class for spectrometers."""
    _registry = []
    _spectrometer_types = {}
    _props: SpectrometerProperties
    _props_lock: Any = None
    _stop_event: Any = None
    _LOCK_INIT = threading.Lock()

    def _get_props_lock(self) -> Any:
        lock = self._props_lock
        if lock is None:
            with self._LOCK_INIT:
                lock = self._props_lock
                if lock is None:
                    lock = threading.RLock()
                    self._props_lock = lock
        return lock

    def _configure_exposure_limits(self, exp_lim) -> None:
        """Configure exposure bounds, log property state, and init stream/lock state."""
        for prop_name in (
            "exposure_time",
            "auto_min_exposure_time",
            "auto_max_exposure_time",
        ):
            self._props.configure(
                prop_name,
                min_value=exp_lim[0],
                max_value=exp_lim[1],
            )
        LOGGER.debug("Properties list: %s", self.properties_list())
        LOGGER.debug("Properties: %s", self.properties())
        LOGGER.debug("Constants: %s", self.constants())

        self._stop_event = threading.Event()
        self._props_lock = threading.RLock()

    def _build_basic_info(self, *, device_id, wavelength_range: range) -> BasicInfo:
        """Build thread-safe BasicInfo snapshot from current exposure properties."""
        with self._get_props_lock():
            exp_mode = self._props.exposure_mode
            exp_time = self._props.exposure_time
        return BasicInfo(
            device_type=self.__class__,
            device_id=device_id,
            wavelength_range=wavelength_range,
            exposure_mode=exp_mode,
            time=exp_time,
        )

    @staticmethod
    def _emit_spectrum(
        where_to: Callable[[Spectrum, bool], bool] | None,
        spectrum: Spectrum,
        usable: bool = True,
    ) -> bool:
        """Deliver captured spectrum to ``where_to`` or pprint when unset."""
        if where_to:
            cont = bool(where_to(spectrum, usable))
            LOGGER.debug("callback says: %s", "continue" if cont else "stop")
            return cont
        print('Data (no where_to):')
        pprint.pprint(spectrum)
        return True

    @property
    @abstractmethod
    def basic_info(self) -> BasicInfo:
        """Get basic info about the device"""

    @abstractmethod
    def stream_data(self, where_to: Callable[[Spectrum, bool], bool]):
        """Stream spectral data to the where_to callback, until told to stop.

        Raises CaptureError in case things go pear shaped.
        """

    def stop_stream(self):
        """Optional hook to interrupt an in-flight stream_data() from another thread."""
        stop_event = getattr(self, '_stop_event', None)
        if stop_event is not None:
            stop_event.set()

    @abstractmethod
    def cleanup(self):
        """Cleanup function to ensure proper shutdown"""

    def __init_subclass__(cls, registered_types: list[str] = None, **kwargs):
        super().__init_subclass__(**kwargs)
        Spectrometer._registry.append(cls)
        for type_ in registered_types or []:
            Spectrometer._spectrometer_types[type_] = cls

    @classmethod
    def spectrometer_types(cls):
        """Return registered spectrometer types"""
        return list(cls._spectrometer_types.keys())

    @classmethod
    def create(cls, input_device: str) -> 'Spectrometer':
        """Factory method for Spectrometers"""
        import tobes_ui.spectrometers  # pylint: disable=import-outside-toplevel, unused-import
        from tobes_ui.types import parse_typed_target  # pylint: disable=import-outside-toplevel

        type_, spec_id = parse_typed_target(
            input_device,
            Spectrometer._spectrometer_types,
            kind='spectrometer',
            check_path_exists=True,
        )
        if type_ is not None:
            LOGGER.debug("Trying spectrometer type=%s with id=%s", type_, spec_id)
            try:
                spec = Spectrometer._spectrometer_types[type_](spec_id)
                LOGGER.debug("Success: %s", spec)
                return spec
            except Exception as ex:  # pylint: disable=broad-exception-caught
                LOGGER.debug("Spectrometer type=%s doesn't work: %s", type_, ex)
                raise ValueError(f"Couldn't initialize spectrometer {type_}: {ex})") from ex

        LOGGER.debug("Brute-forcing spectrometers for %s", input_device)
        # Brute force
        for spec_cls in Spectrometer._registry:
            LOGGER.debug("Trying spectrometer class: %s", spec_cls)
            try:
                spec = spec_cls(input_device)
                LOGGER.debug("Success: %s", spec)
                return spec
            except Exception as ex:  # pylint: disable=broad-exception-caught
                LOGGER.debug("Spectrometer type=%s doesn't work: %s", spec_cls, ex)

        raise ValueError(f'No spectrometer implementation can take {input_device} as input')

    def supports_wavelength_calibration(self):
        """Introspection method to check whether the spectrometer supports WL calibration."""
        return False

    def read_wavelength_calibration(self):
        """Optional hook method for reading WL calibration (if supported)."""
        raise NotImplementedError("This is by default not supported; override if needed")

    def write_wavelength_calibration(self, calibration):
        """Optional hook method for writing WL calibration (if supported)."""
        raise NotImplementedError("This is by default not supported; override if needed")

    def properties_list(self):
        """Return list of configurable properties.

        Subclasses using the default implementation must populate ``self._props``
        with a ``SpectrometerProperties`` instance.
        """
        with self._get_props_lock():
            return self._props.properties()

    def property_has(self, name):
        """Inspect if it has property with given name."""
        with self._get_props_lock():
            return self._props.has(name)

    def property_get(self, name):
        """Get value of property with given name."""
        with self._get_props_lock():
            return self._props.get(name)

    def property_set(self, name, value):
        """Set property of given name to value.

        Calls may arrive directly from the GUI thread while ``stream_data()``
        is active on a worker thread. Implementations must be thread-safe and
        must not perform blocking device I/O during streaming (either update
        in-memory ``_props`` under ``_get_props_lock()`` or stage pending changes
        for worker-thread application).
        """
        with self._get_props_lock():
            LOGGER.debug("%s -> %s", name, value)
            self._props.set(name, value)

    def properties(self):
        """Return list of properties with their values"""
        with self._get_props_lock():
            return {
                item['name']: self._props.get(item['name'])
                for item in self._props.properties()
            }

    def property_info(self, name):
        """Return info about given property.

        Similar to properties() but returns a single one.
        """
        return next(
                (p for p in self.properties_list() if p['name'] == name),
                None)

    def properties_set_many(self, props):
        """Set many properties atomically in a single call using name:value hash.

        Threading & latency contract: calls may arrive directly from the GUI
        thread while ``stream_data()`` is active on the acquisition worker.
        Implementations must be thread-safe and non-blocking while streaming
        (e.g., mutate ``_props`` under ``_get_props_lock()`` or enqueue pending
        updates for the worker loop rather than blocking the UI on device I/O).
        """
        if not props:
            return
        with self._get_props_lock():
            validated = {
                name: self._props.validate(name, value)
                for name, value in props.items()
            }
            for name, value in validated.items():
                LOGGER.debug("%s -> %s", name, value)
                self._props.set(name, value)

    def property_getdef(self, name, default):
        """Get value of property with given name, with a default if it doesn't exist."""
        with self._get_props_lock():
            if self._props.has(name):
                return self._props.get(name)
            return default

    def constants(self):
        """Return list of spectrometer-related constants with their values. Optional.

        This is useful to return integration limits and various other internals.
        It is not expected that these are truly constants (they can change between calls),
        but they are not expected to be modified by the user -- the way properties are.
        """
        consts = getattr(self, '_consts', None)
        if consts is not None:
            return copy.deepcopy(consts)
        return {}  # By default: no constants
