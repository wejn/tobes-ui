"""Common GUI class, taking away commonalities."""

from abc import ABC, abstractmethod
import atexit
from collections import deque
import pprint # pylint: disable=unused-import
import threading
from tkinter import font as tkfont, ttk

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


class CommonGUI(ABC):  # pylint: disable=too-few-public-methods,too-many-instance-attributes
    """Common GUI window with a spectrometer instance."""

    DEFAULT_GEOMETRY = "1024x680"
    DEFAULT_MINSIZE = (800, 520)

    def __init__(
        self,
        root,
        spectrometer,
        title="Untitled UI window",
        *,
        refresh_type: RefreshType | None = None,
        shutdown_timeout: float = 2.0,
    ):
        self._root = root
        self._root.title(title)
        self._root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._root.geometry(self.DEFAULT_GEOMETRY)
        self._root.minsize(*self.DEFAULT_MINSIZE)

        self._spectrometer = spectrometer
        if spectrometer is None:
            initial_rt = RefreshType.DISABLED
        elif refresh_type is None:
            initial_rt = RefreshType.NONE
        else:
            initial_rt = refresh_type
        self._refresh_type = initial_rt
        self._refresh_cond = threading.Condition()
        self._pending_properties: dict = {}
        self._pending_reset_agg = False
        self._property_names: frozenset[str] | None = None

        self._spectrum_agg = SpectrumAggregator(1)
        self._spectrum_sm = SpectrumSmoother(0, "boxcar")
        self._spectrum_agg_sm = SpectrumAggregatorSmoother(self._spectrum_agg, self._spectrum_sm)
        self._last_agg_exposure_time = None
        self._spectrum = None  # Spectrum captured by spectrometer (last)

        self._event_lock = threading.Lock()
        self._events: deque = deque()  # TK events & coalesced spectrum frames from worker thread
        self._worker_thread = None
        self._after_id = None
        self._closed = False
        self._shutdown_timeout = shutdown_timeout

        self._ui_elements = AttrDict()  # all the different UI elements we need access to

    def _build_ui(self):
        """Run UI pre-setup and setup hooks."""
        self._pre_setup_ui()
        self._setup_ui()
        self._update_status('Ready.')

    def _start_loop(self):
        """Start the background acquisition thread (if enabled) and event queue loop."""
        if self._closed:
            return

        self._get_property_names()

        with self._refresh_cond:
            if (
                self._worker_thread is None
                and self._spectrometer is not None
                and self._refresh_type != RefreshType.DISABLED
            ):
                self._worker_thread = threading.Thread(
                    target=self._data_refresh_loop, daemon=True
                )
                self._worker_thread.start()

        # Kick off event Q processing only when polling or draining queued events
        with self._event_lock:
            has_events = bool(self._events)
        if (
            self._after_id is None
            and not self._closed
            and (has_events or self._needs_event_polling())
        ):
            self._after_id = self._root.after(0, self._process_event_queue)

    def _start(self):
        """Convenience lifecycle hook: build UI, then start worker and event loops."""
        self._build_ui()
        self._start_loop()

    def _pre_setup_ui(self):
        """Method that runs prior UI setup, to setup styles, etc.

        Feel free to override, but consider calling super() if you do.
        """
        font = tkfont.nametofont('TkDefaultFont')
        metrics = font.metrics()
        if 'linespace' in metrics:
            style = ttk.Style(self._root)
            style.configure('Treeview', font=font, rowheight=int(metrics['linespace']))

    @abstractmethod
    def _setup_ui(self):
        """Setup UI, inserting elements into self._ui_elements as needed."""

    def _reset_spectrum_agg_sm(self):
        """Reset spectrum aggregator/smoother state on the main thread."""
        self._last_agg_exposure_time = None
        self._spectrum_agg_sm.clear()

    def _process_spectrum(self, spectrum, usable):
        """Processes captured spectrum, runs in main thread.

        Extend (subclass) this to process retrieved spectrum, in any way you see fit.
        But be mindful that it blocks GUI updates, so being fast is a plus.
        """
        if 'integration_control' in self._ui_elements:
            self._ui_elements.integration_control.integration_time = spectrum.time
        if usable:
            if (
                self._last_agg_exposure_time is not None
                and spectrum.time != self._last_agg_exposure_time
            ):
                self._spectrum_agg_sm.clear()
            self._last_agg_exposure_time = spectrum.time
            self._spectrum = self._spectrum_agg_sm.add(spectrum)

    @abstractmethod
    def _on_capture_stop(self):
        """Event that runs when capture is stopped in refresh loop."""

    @property
    def refresh_type(self) -> RefreshType:
        """Current refresh type."""
        with self._refresh_cond:
            return self._refresh_type

    def _stop_spectrometer_stream(self, spectrometer=None):
        """Invoke optional spectrometer.stop_stream() hook safely."""
        target = self._spectrometer if spectrometer is None else spectrometer
        stop_stream = getattr(target, 'stop_stream', None)
        if callable(stop_stream):
            try:
                stop_stream()
            except Exception:  # pylint: disable=broad-exception-caught
                LOGGER.debug("Spectrometer stop_stream failed", exc_info=True)

    def _get_property_names(self) -> frozenset[str]:
        """Return cached spectrometer property names without racing stream_data."""
        if self._property_names is None:
            if self._spectrometer is None or not hasattr(self._spectrometer, 'properties'):
                return frozenset()
            self._property_names = frozenset(self._spectrometer.properties())
        return self._property_names

    def _set_spectrometer_properties(self, updates: dict, *, reset_agg: bool = False):
        """Queue spectrometer property updates to apply safely on the worker thread.

        If the worker thread is not running (e.g. pre-start or headless unit tests),
        updates are applied directly unless shutdown has begun.
        """
        if not updates or self._spectrometer is None or self._closed:
            return

        with self._refresh_cond:
            worker = self._worker_thread
            if worker is not None and worker.is_alive():
                self._pending_properties.update(updates)
                if reset_agg:
                    self._pending_reset_agg = True
                self._refresh_cond.notify_all()
                return

        self._spectrometer.properties_set_many(dict(updates))
        if reset_agg:
            self._reset_spectrum_agg_sm()

    def _apply_pending_properties(self):
        """Pop and apply queued spectrometer property updates on the worker thread."""
        with self._refresh_cond:
            if not self._pending_properties and not self._pending_reset_agg:
                return
            pending = self._pending_properties
            self._pending_properties = {}
            reset_agg = self._pending_reset_agg
            self._pending_reset_agg = False

        spectrometer = self._spectrometer
        if spectrometer is None:
            return

        try:
            if pending:
                spectrometer.properties_set_many(pending)
        except Exception as ex:  # pylint: disable=broad-exception-caught
            LOGGER.debug("Failed to apply spectrometer properties %s", pending, exc_info=True)
            self._push_event(
                lambda ex=ex: self._update_status(f'Property update error: {ex}')
            )
            return

        if reset_agg:
            self._push_event(self._reset_spectrum_agg_sm)

    def _pop_next_event(self, *, allow_spectrum: bool):
        with self._event_lock:
            if not self._events:
                return None
            if self._events[0][0] == 'spectrum' and not allow_spectrum:
                return None
            return self._events.popleft()

    def _needs_event_polling(self) -> bool:
        return not (self._spectrometer is None and self.refresh_type == RefreshType.DISABLED)

    def _process_event_queue(self):
        self._after_id = None
        if self._closed:
            return

        spectrum_processed = False
        while not self._closed:
            item = self._pop_next_event(allow_spectrum=not spectrum_processed)
            if item is None:
                break
            if item[0] == 'spectrum':
                _, value, usable = item
                self._process_spectrum(value, usable)
                spectrum_processed = True
            else:
                item[1]()

        if self._closed:
            return

        with self._event_lock:
            has_more = bool(self._events)
        if not has_more and not self._needs_event_polling():
            return
        delay = (
            20 if has_more or self.refresh_type in (RefreshType.ONESHOT, RefreshType.CONTINUOUS)
            else 100
        )
        self._after_id = self._root.after(delay, self._process_event_queue)

    def _push_event(self, event):
        if not callable(event):
            raise ValueError(f"Event {event} is not callable")
        with self._event_lock:
            self._events.append(('control', event))

    def _push_spectrum(self, value, usable):
        """Enqueue a spectrum frame without letting unusable frames overwrite usable ones."""
        with self._event_lock:
            if usable:
                while self._events and self._events[-1][0] == 'spectrum':
                    self._events.pop()
                self._events.append(('spectrum', value, True))
                return

            if self._events and self._events[-1][0] == 'spectrum' and not self._events[-1][2]:
                self._events[-1] = ('spectrum', value, False)
                return
            self._events.append(('spectrum', value, False))

    def _set_refresh_type(self, rt):
        with self._refresh_cond:
            old_rt = self._refresh_type
            if rt == old_rt:
                LOGGER.debug("already at %s", rt)
                return
            if old_rt == RefreshType.DISABLED:
                LOGGER.debug("disabled→%s is not happening", rt)
                return

        match rt:
            case RefreshType.CONTINUOUS:
                self._reset_spectrum_agg_sm()
                self._update_status('Starting capture...')
            case RefreshType.NONE:
                self._update_status('Stopping capture...')
            case RefreshType.ONESHOT:
                if old_rt == RefreshType.CONTINUOUS:
                    self._update_status('Switching to single capture...')
                else:
                    self._reset_spectrum_agg_sm()
                    self._update_status('Starting single capture...')
            case RefreshType.DISABLED:
                self._update_status('Disabling capture...')
            case _:
                pass

        with self._refresh_cond:
            if self._refresh_type == RefreshType.DISABLED:
                return
            self._refresh_type = rt
            self._refresh_cond.notify_all()

        if rt in (RefreshType.NONE, RefreshType.DISABLED):
            self._stop_spectrometer_stream()

    def _data_refresh_loop(self):
        # WARNING: Does NOT run in main thread; do not run any Tkinter code here!
        while True:
            with self._refresh_cond:
                while (
                    self._refresh_type == RefreshType.NONE
                    and not self._pending_properties
                ):
                    self._refresh_cond.wait()
                rt = self._refresh_type

            if rt == RefreshType.DISABLED:
                return

            self._apply_pending_properties()

            with self._refresh_cond:
                rt = self._refresh_type
            if rt == RefreshType.DISABLED:
                return
            if rt == RefreshType.NONE:
                continue

            # rt is ONESHOT or CONTINUOUS
            stop_notified = False

            def notify_stop(*, announce_stop: bool = True):
                nonlocal stop_notified
                if not stop_notified:
                    stop_notified = True
                    if announce_stop:
                        self._push_event(lambda: self._update_status('Capture stopped.'))
                    self._push_event(self._on_capture_stop)

            def handle_spectrum(value, usable):
                with self._refresh_cond:
                    if self._refresh_type not in (RefreshType.ONESHOT, RefreshType.CONTINUOUS):
                        if self._refresh_type == RefreshType.NONE:
                            notify_stop()
                        return False
                    oneshot_completed = usable and self._refresh_type == RefreshType.ONESHOT
                    if oneshot_completed:
                        self._refresh_type = RefreshType.NONE
                        self._refresh_cond.notify_all()

                if oneshot_completed:
                    self._push_event(lambda v=value, u=usable: self._process_spectrum(v, u))
                    notify_stop(announce_stop=False)
                    return False

                self._push_spectrum(value, usable)
                self._apply_pending_properties()
                with self._refresh_cond:
                    if self._refresh_type == RefreshType.NONE:
                        notify_stop()
                        return False
                    return self._refresh_type != RefreshType.DISABLED

            self._push_event(lambda: self._update_status('Capture running...'))
            try:
                self._spectrometer.stream_data(handle_spectrum)
            except CaptureError as ex:
                LOGGER.debug("exception", exc_info=True)
                with self._refresh_cond:
                    if self._refresh_type != RefreshType.DISABLED:
                        self._refresh_type = RefreshType.NONE
                        self._refresh_cond.notify_all()
                self._push_event(self._on_capture_stop)
                self._push_event(lambda ex=ex: self._update_status(f'Capture error: {ex}'))
                continue

            if self.refresh_type == RefreshType.NONE:
                notify_stop()

    def _update_status(self, message):
        LOGGER.debug(message)
        if 'status_label' in self._ui_elements:
            self._ui_elements.status_label.config(text=message)
        else:
            print('Status:', message)

    def close(self):
        """Public idempotent shutdown entry point."""
        self._on_close()

    def _on_close(self):
        if self._closed:
            return
        self._closed = True

        if self._after_id is not None:
            after_id = self._after_id
            self._after_id = None
            try:
                self._root.after_cancel(after_id)
            except Exception:  # pylint: disable=broad-exception-caught
                LOGGER.debug("after_cancel(%s) failed", after_id, exc_info=True)

        self._update_status('Terminating capture...')
        with self._refresh_cond:
            self._refresh_type = RefreshType.DISABLED
            self._pending_properties.clear()
            self._pending_reset_agg = False
            self._refresh_cond.notify_all()
            worker = self._worker_thread
            self._worker_thread = None

        spectrometer = self._spectrometer
        self._stop_spectrometer_stream(spectrometer)

        worker_stopped = True
        if worker is not None:
            worker.join(timeout=self._shutdown_timeout)
            if worker.is_alive():
                worker_stopped = False
                LOGGER.warning(
                    "Worker thread did not terminate within %.2fs; "
                    "skipping spectrometer cleanup",
                    self._shutdown_timeout,
                )

        self._update_status('Terminating spectrometer...')
        self._spectrometer = None
        if spectrometer is not None:
            cleanup = getattr(spectrometer, 'cleanup', None)
            if cleanup is not None:
                atexit.unregister(cleanup)
            if worker_stopped and cleanup is not None:
                try:
                    cleanup()
                except Exception:  # pylint: disable=broad-exception-caught
                    LOGGER.debug("Spectrometer cleanup failed", exc_info=True)

        self._update_status('Bye!')

        # Workaround https://github.com/colour-science/colour/issues/1426 (and similar):
        # Explicitly close _all_ matplot windows (if any).
        try:
            plt.close('all')
        except Exception:  # pylint: disable=broad-exception-caught
            pass

        self._root.destroy()

    _DEFAULT_EXPOSURE_LIMITS_MS = (0.1, 65535.0)

    def _exposure_limits_ms(self) -> tuple[float, float]:
        """Return (min_ms, max_ms) bounds for exposure_time from spectrometer metadata."""
        default_min, default_max = self._DEFAULT_EXPOSURE_LIMITS_MS
        sm = self._spectrometer
        if sm is None or not hasattr(sm, 'property_info'):
            return self._DEFAULT_EXPOSURE_LIMITS_MS

        info = sm.property_info('exposure_time')
        if not info:
            return self._DEFAULT_EXPOSURE_LIMITS_MS

        raw_min = info.get('min')
        raw_max = info.get('max')
        min_ms = raw_min / 1000 if raw_min is not None and raw_min > 0 else default_min
        max_ms = raw_max / 1000 if raw_max is not None and raw_max > 0 else default_max
        if min_ms > max_ms:
            return self._DEFAULT_EXPOSURE_LIMITS_MS
        return (float(min_ms), float(max_ms))

    def _initial_integration_config(self) -> tuple[dict, bool]:
        """Build initial IntegrationControl data and disabled_minmax flag from spectrometer."""
        sm = self._spectrometer
        min_ms, max_ms = self._exposure_limits_ms()

        def _clamp_ms(raw_us: float) -> float:
            return max(min_ms, min(max_ms, float(raw_us) / 1000))

        if sm.property_get('exposure_mode') == ExposureMode.MANUAL:
            initial_ic = {
                'mode': 'manual',
                'value': _clamp_ms(sm.property_get('exposure_time')),
            }
        else:
            initial_ic = {'mode': 'auto'}
        smp = sm.properties()
        disabled_minmax = True
        if 'auto_max_exposure_time' in smp and 'auto_min_exposure_time' in smp:
            disabled_minmax = False
            if smp['auto_min_exposure_time'] is not None:
                initial_ic['min'] = _clamp_ms(smp['auto_min_exposure_time'])
            if smp['auto_max_exposure_time'] is not None:
                initial_ic['max'] = _clamp_ms(smp['auto_max_exposure_time'])
        return initial_ic, disabled_minmax

    def _apply_integration_ctrl(self, data):
        """Applies integration control data to spectrometer."""
        LOGGER.debug(data)
        if self._spectrometer is None:
            return
        prop_names = self._get_property_names()
        updates = {}
        match data['mode']:
            case 'auto':
                if 'auto_min_exposure_time' in prop_names:
                    updates['auto_min_exposure_time'] = round(data['min'] * 1000)  # ms -> µs
                if 'auto_max_exposure_time' in prop_names:
                    updates['auto_max_exposure_time'] = round(data['max'] * 1000)  # ms -> µs
                updates['exposure_mode'] = ExposureMode.AUTOMATIC
            case 'manual':
                updates['exposure_mode'] = ExposureMode.MANUAL
                updates['exposure_time'] = round(data['value'] * 1000)  # ms -> µs

        self._set_spectrometer_properties(updates, reset_agg=True)

    def _apply_sampling_ctrl(self, data):
        """Applies Sampling Control data."""
        LOGGER.debug(data)
        self._spectrum_agg.func = data['mode'] or 'avg'
        self._spectrum_agg.window_size = data['samples'] or 1
        self._spectrum = self._spectrum_agg_sm.last()

    def _apply_smoothing_ctrl(self, data):
        """Applies Smoothing Control data."""
        LOGGER.debug(data)
        self._spectrum_sm.func = data['mode'] or 'boxcar'
        self._spectrum_sm.window_size = data['width'] or 0
        self._spectrum = self._spectrum_agg_sm.last()
