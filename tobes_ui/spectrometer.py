"""Class to talk to Spectrometers"""

# pylint: disable=too-many-instance-attributes

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
import json
from typing import Any, Callable

import colour
import numpy as np

from tobes_ui.logger import LOGGER
from tobes_ui.properties import EnumProperty, IntProperty, PropertyContainer


@dataclass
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

    wls.setflags(write=False)
    vals.setflags(write=False)

    pos = vals[vals > 0]
    bounds = SpectrumBounds(
        x_min=float(wls[0]),
        x_max=float(wls[-1]),
        y_min=float(vals.min()),
        y_min_pos=float(pos.min()) if pos.size else None,
        y_max=float(vals.max()),
    )
    return SpectrumSeries(wls, vals, bounds)


@dataclass
class Spectrum:
    """Wraps measured spectrum.

    Note: the `series` and `bounds` caches don't refresh when you manipulate
    `spd`, `wavelengths_raw`, or `spd_raw`. Don't mutate them in place.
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
    _spd_cache: tuple[dict, SpectrumSeries] | None = field(
        default=None, init=False, repr=False, compare=False
    )
    _raw_cache: tuple[tuple[Any, Any], SpectrumSeries] | None = field(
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
            cache = self._spd_cache
            if cache is not None and cache[0] is self.spd:
                return cache[1]
            if not self.spd:
                result = _build_series(None, None)
            else:
                result = _build_series(list(self.spd.keys()), list(self.spd.values()))
            self._spd_cache = (self.spd, result)
            return result

        cache = self._raw_cache
        if (
            cache is not None
            and cache[0][0] is self.wavelengths_raw
            and cache[0][1] is self.spd_raw
        ):
            return cache[1]
        result = _build_series(self.wavelengths_raw, self.spd_raw)
        self._raw_cache = ((self.wavelengths_raw, self.spd_raw), result)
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

    @classmethod
    def from_json(cls, json_str: str) -> "Spectrum":
        """Convert json string to Spectrum"""
        data = json.loads(json_str)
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

    @property
    @abstractmethod
    def basic_info(self) -> BasicInfo:
        """Get basic info about the device"""

    @abstractmethod
    def stream_data(self, where_to: Callable[[Spectrum, bool], bool]):
        """Stream spectral data to the where_to callback, until told to stop.

        Raises CaptureError in case things go pear shaped.
        """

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

        if ':' in input_device:
            type_, spec_id = input_device.split(':', 1)

            if type_ in Spectrometer._spectrometer_types:
                LOGGER.debug("Trying spectrometer type=%s with id=%s", type_, spec_id)
                try:
                    spec = Spectrometer._spectrometer_types[type_](spec_id)
                    LOGGER.debug("Success: %s", spec)
                    return spec
                except Exception as ex:  # pylint: disable=broad-exception-caught
                    LOGGER.debug("Spectrometer type=%s doesn't work: %s", type_, ex)
                    raise ValueError(f"Couldn't initialize spectrometer {type_}: {ex})") from ex

            raise ValueError(f'No such spectrometer type: {type_}')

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

    @abstractmethod
    def properties_list(self):
        """Return list of configurable properties.

        You MUST use subclass of SpectrometerProperties for your properties,
        and this method should call properties() on its instance.
        """

    @abstractmethod
    def property_has(self, name):
        """Inspect if it has property with given name.

        You MUST use subclass of SpectrometerProperties for your properties,
        and this method should call has() on its instance.
        """

    @abstractmethod
    def property_get(self, name):
        """Get value of property with given name.

        You MUST use subclass of SpectrometerProperties for your properties,
        and this method should call get() on its instance.
        """

    @abstractmethod
    def property_set(self, name, value):
        """Set property of given name to value.

        You MUST use subclass of SpectrometerProperties for your properties,
        and this method should call set() on its instance.
        """

    def properties(self):
        """Return list of properties with their values"""
        return {item['name']: self.property_get(item['name']) for item in self.properties_list()}

    def property_info(self, name):
        """Return info about given property.

        Similar to properties() but returns a single one.
        """
        return next(
                (p for p in self.properties_list() if p['name'] == name),
                None)

    def properties_set_many(self, props):
        """Set many properties in a single call using name:value hash"""
        for name, value in props.items():
            self.property_set(name, value)

    def property_getdef(self, name, default):
        """Get value of property with given name, with a default if it doesn't exist."""
        if self.property_has(name):
            return self.property_get(name)
        return default

    def constants(self):
        """Return list of spectrometer-related constants with their values. Optional.

        This is useful to return integration limits and various other internals.
        It is not expected that these are truly constants (they can change between calls),
        but they are not expected to be modified by the user -- the way properties are.
        """
        return {}  # By default: no constants
