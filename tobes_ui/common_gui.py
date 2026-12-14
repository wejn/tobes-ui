"""Common GUI class, taking away commonalities."""

from abc import ABC, abstractmethod
import queue
import pprint # pylint: disable=unused-import
import threading
import time
import tkinter as tk
from tkinter import ttk

import matplotlib.pyplot as plt

from tobes_ui.common import (
        AttrDict,
        SpectrumAggregator,
        SpectrumSmoother,
        SpectrumAggregatorSmoother,
)
from tobes_ui.logger import LOGGER # pylint: disable=unused-import
from tobes_ui.spectrometer import CaptureError, ExposureMode
from tobes_ui.types import RefreshType


class CommonGUI(ABC):  # pylint: disable=too-few-public-methods
    """Common GUI window with a spectrometer instance."""

    def __init__(self, root, spectrometer, title="Untitled UI window"):
        self._root = root
        self._root.title(title)
        self._root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._root.geometry("1200x800")
        self._root.minsize(1200, 800)

        self._spectrometer = spectrometer
        self._refresh_type = RefreshType.NONE if spectrometer else RefreshType.DISABLED

        self._spectrum_agg = SpectrumAggregator(1)
        self._spectrum_sm = SpectrumSmoother(0, "boxcar")
        self._spectrum_agg_sm = SpectrumAggregatorSmoother(self._spectrum_agg, self._spectrum_sm)
        self._spectrum = None  # Spectrum captured by spectrometer (last)

        self._event_queue = queue.Queue()  # TK events submitted from non-main thread
        self._worker_thread = threading.Thread(target=self._data_refresh_loop, daemon=True)
        self._worker_thread.start()

        self._ui_elements = AttrDict()  # all the different UI elements we need access to

        self._pre_setup_ui()

        self._setup_ui()

        # Kick off event Q processing...
        self._root.after(0, self._process_event_queue)

        self._update_status('Ready.')


    def _pre_setup_ui(self):
        """Method that runs prior UI setup, to setup styles, etc.

        Feel free to override, but consider calling super() if you do.
        """

        # tweak rowheight of Treeviews
        font = tk.font.nametofont('TkDefaultFont')
        metrics = font.metrics()
        if 'linespace' in metrics:
            style = ttk.Style(self._root)
            style.configure('Treeview', font=font, rowheight=int(metrics['linespace']))

    @abstractmethod
    def _setup_ui(self):
        """Setup UI, inserting elements into self._ui_elements as needed."""
        # Use self._root, insert addressable elements into self._ui_elements

    def _process_spectrum(self, spectrum, usable):
        """Processes captured spectrum, runs in main thread.

        Extend (subclass) this to process retrieved spectrum, in any way you see fit.
        But be mindful that it blocks GUI updates, so being fast is a plus.
        """
        if 'integration_control' in self._ui_elements:
            self._ui_elements.integration_control.integration_time = spectrum.time
        if usable:
            self._spectrum = self._spectrum_agg_sm.add(spectrum)

    @abstractmethod
    def _on_capture_stop(self):
        """Event that runs when capture is stopped in refresh loop."""
        # Useful if you only want to post-process something when the spectra
        # stops changing.

    @property
    def refresh_type(self) -> RefreshType:
        """Current refresh type."""
        return self._refresh_type

    def _process_event_queue(self):
        while not self._event_queue.empty():
            event = self._event_queue.get_nowait()
            event()
        if self._refresh_type in [RefreshType.ONESHOT, RefreshType.CONTINUOUS]:
            # Make queue processing more snappy when capturing...
            self._root.after(20, self._process_event_queue)
        else:
            self._root.after(100, self._process_event_queue)

    def _push_event(self, event):
        if callable(event):
            self._event_queue.put(event)
        else:
            raise ValueError(f"Event {event} is not callable")

    def _set_refresh_type(self, rt):
        if rt == self._refresh_type:
            LOGGER.debug("already at %s", rt)
            return

        if self._refresh_type == RefreshType.DISABLED:
            LOGGER.debug("disabled→%s is not happening", rt)
            return

        match rt:
            case RefreshType.CONTINUOUS:
                self._spectrum_agg_sm.clear()
                self._update_status('Starting capture...')

            case RefreshType.NONE:
                self._update_status('Stopping capture...')

            case RefreshType.ONESHOT:
                if self._refresh_type == RefreshType.CONTINUOUS:
                    self._update_status('Switching to single capture...')
                else:
                    self._spectrum_agg_sm.clear()
                    self._update_status('Starting single capture...')

            case RefreshType.DISABLED:
                self._update_status('Disabling capture...')

            case _:
                pass # Ignore

        self._refresh_type = rt

    def _data_refresh_loop(self):
        # WARNING: Does NOT run in main thread; do not run any Tkinter code here!
        while True:
            match self._refresh_type:
                case RefreshType.DISABLED:
                    return

                case RefreshType.NONE:
                    time.sleep(0.1)

                case RefreshType.ONESHOT | RefreshType.CONTINUOUS:
                    def handle_spectrum(value, usable):
                        #LOGGER.debug("Got spectrum data with %s status and %.2f integration",
                        #             value.status, value.time)
                        self._push_event(lambda: self._process_spectrum(value, usable))
                        if usable and self._refresh_type == RefreshType.ONESHOT:
                            self._refresh_type = RefreshType.NONE
                        if self._refresh_type == RefreshType.NONE:
                            self._push_event(lambda: self._update_status('Capture stopped.'))
                            self._push_event(self._on_capture_stop)
                        return self._refresh_type not in [RefreshType.NONE, RefreshType.DISABLED]
                    self._push_event(lambda: self._update_status('Capture running...'))
                    try:
                        self._spectrometer.stream_data(handle_spectrum)
                    except CaptureError as ex:
                        LOGGER.debug("exception", exc_info=True)
                        self._push_event(self._on_capture_stop)
                        self._push_event(lambda ex=ex: self._update_status(f'Capture error: {ex}'))
                        if self._refresh_type != RefreshType.DISABLED:
                            self._refresh_type = RefreshType.NONE

    def _update_status(self, message):
        LOGGER.debug(message)
        if 'status_label' in self._ui_elements:
            self._ui_elements.status_label.config(text=message)
        else:
            print('Status:', message)

    def _on_close(self):
        self._update_status('Terminating capture...')
        self._refresh_type = RefreshType.DISABLED
        if self._worker_thread:
            self._worker_thread.join()
            self._worker_thread = None

        self._update_status('Terminating spectrometer...')
        if self._spectrometer:
            self._spectrometer.cleanup()
            self._spectrometer = None

        self._update_status('Bye!')

        # Workaround https://github.com/colour-science/colour/issues/1426 (and similar):
        # Explicitly close _all_ matplot windows (if any).
        try:
            plt.close('all')
        except Exception:  # pylint: disable=broad-exception-caught
            pass

        self._root.destroy()


    def _initial_integration_config(self) -> tuple[dict, bool]:
        """Build initial IntegrationControl data and disabled_minmax flag from spectrometer."""
        sm = self._spectrometer
        if sm.property_get('exposure_mode') == ExposureMode.MANUAL:
            initial_ic = {
                'mode': 'manual',
                'value': sm.property_get('exposure_time') / 1000,
            }
        else:
            initial_ic = {
                'mode': 'auto',
            }
        smp = sm.properties()
        disabled_minmax = True
        if 'auto_max_exposure_time' in smp and 'auto_min_exposure_time' in smp:
            disabled_minmax = False
            if smp['auto_min_exposure_time'] is not None:
                initial_ic['min'] = min(
                    65535, max(1, round(smp['auto_min_exposure_time'] / 1000))
                )
            if smp['auto_max_exposure_time'] is not None:
                initial_ic['max'] = min(
                    65535, max(1, round(smp['auto_max_exposure_time'] / 1000))
                )
        return initial_ic, disabled_minmax

    def _apply_integration_ctrl(self, data):
        """Applies integration control data to spectrometer"""
        LOGGER.debug(data)
        if self._spectrometer is None:
            return
        props = self._spectrometer.properties()
        updates = {}
        match data['mode']:
            case 'auto':
                if 'auto_min_exposure_time' in props:
                    updates['auto_min_exposure_time'] = data['min'] * 1000 # input in ms, set in µs
                if 'auto_max_exposure_time' in props:
                    updates['auto_max_exposure_time'] = data['max'] * 1000 # input in ms, set in µs
                updates['exposure_mode'] = ExposureMode.AUTOMATIC
            case 'manual':
                updates['exposure_mode'] = ExposureMode.MANUAL
                updates['exposure_time'] = data['value'] * 1000 # input in ms, set in µs

        self._spectrometer.properties_set_many(updates)

    def _apply_sampling_ctrl(self, data):
        """Applies Sampling Control data"""
        LOGGER.debug(data)
        self._spectrum_agg.func = data['mode'] or 'avg'
        self._spectrum_agg.window_size = data['samples'] or 1
        self._spectrum = self._spectrum_agg_sm.last()

    def _apply_smoothing_ctrl(self, data):
        """Applies Smoothing Control data"""
        LOGGER.debug(data)
        self._spectrum_sm.func = data['mode'] or 'boxcar'
        self._spectrum_sm.window_size = data['width'] or 0
        self._spectrum = self._spectrum_agg_sm.last()
