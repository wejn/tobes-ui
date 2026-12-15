"""Class to pretend being a spectrometer, based on a JSON file"""

# pylint: disable=too-many-instance-attributes,too-many-locals,broad-exception-caught

import copy
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import pprint
import random
import threading
from typing import Callable

from tobes_ui.common import AttrDict
from tobes_ui.loader import Loader
from tobes_ui.logger import SUB_LOGGER
from tobes_ui.spectrometer import BasicInfo, Spectrometer, SpectrometerProperties, Spectrum
from tobes_ui.properties import FloatProperty, IntProperty

LOGGER = SUB_LOGGER('fakespectrometer')


class FakeProperties(SpectrometerProperties):
    """Properties of the fake spectrometer (tweakable)"""
    auto_max_exposure_time = IntProperty(min_value=1, max_value=5000000) # ditto
    auto_min_exposure_time = IntProperty(min_value=1, max_value=5000000) # ditto

    max_fps = FloatProperty(min_value=0, max_value=1000) # 0.5 is fine

    randomize_by = FloatProperty(min_value=0, max_value=1) # percent


class FakeSpectrometer(Spectrometer, registered_types = ['fake', 'fake-spectrometer']):
    """Pretends to be a spectrometer, using a single JSON as data source"""

    def __init__(self, path):
        if not path:
            raise ValueError("Need a path to json file to function")

        expanded_path = Path(path).expanduser()

        if not expanded_path.is_file():
            raise ValueError("Non-file entities are not a good json source")
        try:
            self._data, _fn = Loader.load('json:' + str(expanded_path))
        except (OSError, ValueError, json.decoder.JSONDecodeError) as exc:
            raise ValueError(f"Couldn't load json: {exc}") from exc

        self._consts = AttrDict()

        if 'constants' in self._data.meta:
            for k, v in self._data.meta['constants'].items():
                self._consts[k] = v

        if 'exposure_limits' in self._consts:
            exp_lim = self._consts.exposure_limits
        else:
            exp_lim = (1, 5000000)
        self._props = FakeProperties(
            exposure_mode=self._data.exposure,
            exposure_time=int(self._data.time),
            # auto_min_exposure_time, auto_max_exposure_time not set on purpose
            max_fps=0.5,
            randomize_by=0.05,
        )
        self._props.configure("exposure_time",
                              min_value=exp_lim[0],
                              max_value=exp_lim[1])
        self._props.configure("auto_min_exposure_time",
                              min_value=exp_lim[0],
                              max_value=exp_lim[1])
        self._props.configure("auto_max_exposure_time",
                              min_value=exp_lim[0],
                              max_value=exp_lim[1])

        LOGGER.debug("Properties list: %s", self.properties_list())
        LOGGER.debug("Properties: %s", self.properties())
        LOGGER.debug("Constants: %s", self.constants())

        self._integration_time_set = None  # See _set_integration_time()
        self._stop_event = threading.Event()

    def constants(self):
        """Return list of spectrometer-related constants with their values"""
        return copy.deepcopy(self._consts)

    def properties_list(self):
        """Return list of configurable properties"""
        return self._props.properties()

    def property_has(self, name):
        """Inspect if it has property with given name."""
        return self._props.has(name)

    def property_get(self, name):
        """Get value of property with given name"""
        return self._props.get(name)

    def property_set(self, name, value):
        """Set property of given name to value"""
        LOGGER.debug("%s -> %s", name, value)
        self._props.set(name, value)

    def stop_stream(self):
        """Interrupt an in-flight stream_data() sleep promptly."""
        self._stop_event.set()

    def cleanup(self):
        """Cleanup function to ensure proper shutdown"""
        self._stop_event.set()

    @property
    def device_id(self):
        """Get device identifier (serial)"""
        return self._data.device

    @property
    def wavelength_range(self) -> range:
        """Get device spectral range (min, max) in nm"""
        return self._data.wavelength_range or self._consts.wavelength_range

    @property
    def basic_info(self) -> BasicInfo:
        """Get basic info about the device"""
        return BasicInfo(
                device_type=self.__class__,
                device_id=self.device_id,
                wavelength_range=self.wavelength_range,
                exposure_mode=self._props.exposure_mode,
                time=self._props.exposure_time)

    def stream_data(self, where_to: Callable[[Spectrum, bool], bool]):
        """Stream spectral data to the where_to callback, until told to stop"""
        self._stop_event.clear()
        while not self._stop_event.is_set():
            rp = max(0.0, min(1.0, self._props.randomize_by))
            spectrum = replace(
                self._data,
                name=None,
                ts=datetime.now(),
                wavelengths_raw=list(self._data.wavelengths_raw),
                spd_raw=[
                    x * random.uniform(1 - rp, 1 + rp)
                    for x in self._data.spd_raw
                ],
                spd={
                    k: v * random.uniform(1 - rp, 1 + rp)
                    for k, v in self._data.spd.items()
                },
                meta=copy.deepcopy(self._data.meta),
            )

            if where_to:
                cont = where_to(spectrum, True)
                LOGGER.debug("callback says: %s", "continue" if cont else "stop")
                if not cont:
                    break
            else:
                print('Data (no where_to):')
                pprint.pprint(spectrum)

            max_fps = self._props.max_fps
            if max_fps <= 0:
                LOGGER.debug("freerun mode, overriding max_fps = 5")
                max_fps = 5
            sleepy_time = max(0, 1/max_fps)
            LOGGER.debug("thanks to max fps %.3f, sleeping for %.3fs", max_fps, sleepy_time)
            if self._stop_event.wait(sleepy_time):
                break

        LOGGER.debug("done")
        return self


    def supports_wavelength_calibration(self):
        """Introspection method to check whether the spectrometer supports WL calibration."""
        needed_constants = ['wavelength_calibration', 'dark_pixels', 'first_pixel', 'num_pixels']
        return all(c in self._consts for c in needed_constants)

    def read_wavelength_calibration(self):
        """Read WL calibration: [a3, a2, a1, a0] for polynomial a3*x^3 + a2*x^2 + a1*x + a0."""
        return self._consts.wavelength_calibration

    def write_wavelength_calibration(self, calibration):
        """Write WL calibration to eeprom."""
        LOGGER.info("Asked to write calibration: %s", calibration)
        return True
