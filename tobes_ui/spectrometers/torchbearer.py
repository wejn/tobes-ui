"""Class to talk to the Torch Bearer Spectrometer

Threading model
---------------
A background reader thread owns every read from the serial port. It splits the
byte stream into frames (resynchronising on garbage) and hands them over: data
frames go into a bounded queue consumed by `stream_data`, every other frame is
stored as the latest response of its type for whoever is waiting for it.

Wire quirk (observed on a Y2 device): the type byte of a spectrum frame is
the type of the *last command the device received*, not "GET_DATA". After a
GET_EXPOSURE_MODE the next spectrum is labelled GET_EXPOSURE_MODE, and the
spectrum that comes after a STOP is labelled STOP -- that one is the "ack" of
STOP (the exposure in flight finishes and is flushed). So frames are told
apart by payload size, never by type byte.

STOP is only reliable in manual exposure mode. In automatic mode, from captures:
 * status NORMAL in and out: the flush frame comes (about one frame later) and
   the next command works at once;
 * status under/over while the device is still hunting for an exposure (the
   exposure value keeps changing): STOP aborts the hunt and there is NO flush
   frame, ever; the device ignores commands for about the exposure in flight plus
   ~0.5 s (a command 2.1 s after STOP was ignored with a 2 s exposure in flight,
   the vendor's 2 s is not enough), then takes them again;
 * steady under-exposure at the exposure cap (nothing left to adjust): behaves
   like NORMAL, flush frame included.
I also checked that a flush frame whose status differs from the last data
frame's may make the next command get ignored. So: the flush frame is waited for
only when it can come, the next command goes out at once only after a clean
flush, otherwise after a settling time, and unanswered commands are repeated.

Settings are never sent while streaming: the device keeps one "last command"
register and copies it into the spectra it sends (see above), which is not
something to build on even though GET/SET sent mid-stream were answered.

Command sequences are serialised by `_cmd_lock`, property changes by
`_set_lock`. While idle, a property change is sent to the device right away.
While streaming, it is only recorded (the setter never blocks); the stream
thread then applies everything recorded in one go after a short debounce, so
any number of property changes cost one pause -- or none: in manual exposure
mode the device takes SET mid-stream, so nothing is stopped; otherwise it is
STOP, wait for the flush frame, all SETs, restart. Lock order is always
_set_lock -> _cmd_lock -> _cond. The `where_to` callback of `stream_data` is
never invoked with any lock held.

------------------------------------------------------------------------------

Note: This was slopped up by Claude based on my observations and extensive
testing of the buggy auto-ranging functionality. I trimmed it down somewhat
but still think it is over-engineered AF. On the other hand, it seems to work.
I might clean this up at a later time (as time permits).
"""

# pylint: disable=too-many-instance-attributes,too-many-public-methods,too-many-lines

import copy
from collections import deque
from datetime import datetime
from enum import Enum
import pprint
import struct
import threading
import time
from typing import Callable

from serial import Serial

from tobes_ui.common import AttrDict
from tobes_ui.logger import SUB_LOGGER
from tobes_ui.spectrometer import (BasicInfo, CaptureError, ExposureMode, ExposureStatus,
                                   Spectrometer, SpectrometerError, SpectrometerProperties,
                                   Spectrum)
from tobes_ui.properties import EnumProperty, IntProperty

LOGGER = SUB_LOGGER('torchbearer')

class TBExposureMode(Enum):
    """Type of exposure mode (TorchBearer specific)"""
    MANUAL = 0x00
    AUTOMATIC = 0x01

    def __str__(self):
        """Convert to readable string"""
        return str(self.name)

    @classmethod
    def from_generic(cls, value):
        """Convert from generic ExposureMode"""
        return cls[str(value).upper()]

    def to_generic(self):
        """Convert to generic ExposureMode"""
        return ExposureMode[str(self)]


class TBExposureStatus(Enum):
    """Status of exposure (TorchBearer specific)"""
    NORMAL = 0x00
    OVER = 0x01
    UNDER = 0x02

    def __str__(self):
        """Convert to readable string"""
        return str(self.name)

    @classmethod
    def from_generic(cls, value):
        """Convert from generic ExposureStatus"""
        return cls[str(value).upper()]

    def to_generic(self):
        """Convert to generic ExposureStatus"""
        return ExposureStatus[str(self)]


class MessageType(Enum):
    """Type of message (command) sent or received"""
    STOP = 0x04
    GET_DEVICE_ID = 0x08
    SET_EXPOSURE_MODE = 0x0A
    GET_EXPOSURE_MODE = 0x0B
    SET_EXPOSURE_VALUE = 0x0C
    GET_EXPOSURE_VALUE = 0x0D
    GET_RANGE = 0x0F
    GET_DATA = 0x33

    def __str__(self):
        """Convert to readable string"""
        return str(self.name).lower()


class SettingError(SpectrometerError):
    """The device didn't take (or didn't answer) a setting"""


class TorchBearerProperties(SpectrometerProperties):
    """Properties of the TorchBearer spectrometer (tweakable)."""
    # Nothing else (for now).


class TorchBearerSpectrometer(Spectrometer, registered_types = ['tb', 'torchbearer']):
    """Handles the Torch Bearer Spectrometer (thread-safe)"""

    _RX_HEADER = b"\xCC\x81"
    # The vendor app discards any frame longer than this.
    _MAX_FRAME_LENGTH = 8000
    # Plain request/response round trip.
    _RESPONSE_TIMEOUT = 2.0
    # Settling time after STOP when no flush frame (the spectrum labelled STOP)
    # was seen: vendor app uses 500 ms, and 2 s before GET_DATA on "Y2*" models.
    _QUIET_AFTER_STOP = 0.5
    _QUIET_BEFORE_GET_DATA = 2.0
    # No settling needed after a STOP that ended cleanly (see module doc).
    _QUIET_AFTER_CLEAN_STOP = 0.0
    # Tries for a request the device may ignore (all requests are idempotent).
    _REQUEST_ATTEMPTS = 3
    # Frames at most this long are never spectra (until the range is known).
    _MIN_SPECTRUM_PAYLOAD = 64
    # Data frames queued for the consumer; the oldest are dropped beyond this.
    _MAX_QUEUED_FRAMES = 64
    # Consecutive restarts of a stalled stream before giving up.
    _MAX_STALL_RESTARTS = 3
    # Property changes made while streaming are applied once no new change came
    # for _SETTINGS_DEBOUNCE seconds, but at the latest _SETTINGS_MAX_DELAY
    # seconds after the first one.
    _SETTINGS_DEBOUNCE = 0.15
    _SETTINGS_MAX_DELAY = 1.0
    # Order in which pending settings are sent.
    _SETTINGS_ORDER = ('exposure_mode', 'exposure_time')
    # Stop the device while changing settings (as the vendor app does)? Yes. SET
    # sent mid-stream was accepted in probes (unchanged values), but the device
    # copies the command into the label of the spectra then, and its owner doesn't
    # trust that. The knobs stay in case that changes; a change of mode always
    # uses the AUTO one.
    _PAUSE_SETTINGS_MANUAL = True
    _PAUSE_SETTINGS_AUTO = True
    # Automatic exposure goes up to 2s; frames were seen up to 3.07 s apart
    # while it was hunting.
    _AUTO_FRAME_PERIOD = 3.2
    # Exposure limits
    _MIN_EXPOSURE_US = 100
    _MAX_EXPOSURE_US = 2000000
    # Busy time after an aborted exposure: in-flight exposure + this overhead
    # (a manual frame takes ~0.48 s with a 12.8 ms exposure).
    _BUSY_OVERHEAD = 0.5
    # Frames come at most this fast whatever the exposure: ~0.48 s per frame was
    # measured with a 12.8 ms exposure at 115200 baud (the spectrum is 1.3 kB).
    _MIN_FRAME_PERIOD = 0.6

    def __init__(self, path):
        try:
            self.port = Serial(path, 115200, timeout=0.1, write_timeout=2.0)
        except Exception as ex:
            LOGGER.debug("exception", exc_info=True)
            raise ValueError(f"Couldn't open serial: {ex}") from ex

        self._cmd_lock = threading.RLock()  # serialises command sequences
        self._set_lock = threading.RLock()  # serialises property changes
        self._cond = threading.Condition()  # guards the state below
        self._closing = threading.Event()
        self._failure = None  # set when the port dies under us
        self._responses = {}  # MessageType -> payload of the latest such frame
        self._frames = deque(maxlen=self._MAX_QUEUED_FRAMES)
        self._dropped_frames = 0
        self._device_streaming = False  # we told the device GET_DATA, not STOP
        self._stream_active = False  # a stream_data() call is in progress
        self._pending = {}  # property name -> value, to apply from the stream thread
        self._pending_first = 0.0
        self._pending_last = 0.0
        self._restart_needed = False
        self._flushed_clean = False  # last STOP ended cleanly, next command won't be lost
        self._late_flush_until = 0.0  # a flush frame we didn't wait for may still arrive
        self._last_status = None  # status byte of the last data frame
        self._got_frame = False  # a data frame arrived since the stream (re)started
        self._device_auto = False  # exposure mode the device is in
        self._extra_quiet = 0.0  # settling time beyond the vendor's, after an aborted exposure
        self._last_exposure_us = None  # exposure of the last data frame
        self._spectrum_length = None  # payload size of a spectrum, once known
        self._last_activity = time.monotonic()
        self._quiet_since = time.monotonic()
        self._props = None
        self._consts = AttrDict()

        self._reader = threading.Thread(target=self._reader_loop,
                                        name="torchbearer-reader", daemon=True)

        try:
            self._reader.start()
            with self._cmd_lock:
                # The device may still be streaming from a previous session.
                self._write_frame(MessageType.STOP)
                self._quiet_since = time.monotonic()

                self._props = TorchBearerProperties(
                        exposure_mode=self._fetch_exposure_mode(),
                        exposure_time=self._fetch_exposure_time(),
                )
                self._consts.wavelength_range = self._fetch_wavelength_range()
                self._consts.device_id = self._fetch_device_id()

            # Only now: constructing the properties above must not call back.
            self._props.configure("exposure_mode", on_change=self._set_exposure_mode)
            self._props.configure("exposure_time",
                                  min_value=100,
                                  max_value=5000000,
                                  on_change=self._set_exposure_time)
        except Exception as ex:
            LOGGER.debug("exception", exc_info=True)
            self._shutdown()
            raise ValueError(f"Couldn't init torchbearer: {ex}") from ex

    # ------------------------------------------------------------------ state

    def _check_open(self):
        """Raise unless the device is usable"""
        if self._closing.is_set():
            raise ValueError("Already closed")
        if self._failure is not None:
            raise ConnectionError(f"Serial port failed: {self._failure}") from self._failure

    def _set_failure(self, ex):
        """Remember that the port died and wake everybody up"""
        with self._cond:
            if self._failure is None:
                self._failure = ex
            self._cond.notify_all()

    def _frame_period(self):
        """Upper estimate of how long the device takes to produce one frame, seconds"""
        if self._props is None:
            return max(self._AUTO_FRAME_PERIOD, self._MIN_FRAME_PERIOD)
        period = max(self._props.exposure_time / 1e6, self._MIN_FRAME_PERIOD)
        if self._device_auto:
            # The device picks the exposure; the property can be stale.
            period = max(period, self._AUTO_FRAME_PERIOD)
        return period

    def _ack_timeout(self):
        """How long to wait for the flush frame: it came ~1.01 frame periods after STOP"""
        return 1.25 * self._frame_period() + 0.3

    def _stall_timeout(self):
        return 2.0 + 3 * self._frame_period()

    def _start_timeout(self):
        """How long the first frame of a (re)started stream may take"""
        return 1.5 * self._frame_period() + 1.0

    def _current_timeout(self):
        return self._stall_timeout() if self._got_frame else self._start_timeout()

    def _setting_timeout(self):
        """A reply may have to wait for the exposure in flight"""
        return max(self._RESPONSE_TIMEOUT, 2 * self._frame_period() + 0.5)

    def _wait_quiet(self, next_type):
        """Sleep out the settling time after the last STOP, if still running"""
        quiet = self._QUIET_AFTER_STOP
        if self._flushed_clean:
            quiet = self._QUIET_AFTER_CLEAN_STOP
        else:
            if next_type == MessageType.GET_DATA:
                quiet = self._QUIET_BEFORE_GET_DATA
            quiet = max(quiet, self._extra_quiet)
        remaining = self._quiet_since + quiet - time.monotonic()
        if remaining > 0 and self._closing.wait(remaining):
            raise ValueError("Already closed")

    # ---------------------------------------------------------------- shutdown

    def cleanup(self):
        """Cleanup function to ensure proper shutdown (idempotent, thread-safe)"""
        with self._cond:
            if self._closing.is_set():
                return
            self._closing.set()  # aborts running transactions and streams
            self._cond.notify_all()

        try:
            with self._cmd_lock:
                if self._failure is None:
                    try:
                        self._write_frame(MessageType.STOP)
                        self.port.flush()
                    except Exception: # pylint: disable=broad-exception-caught
                        LOGGER.debug("exception", exc_info=True)
        finally:
            self._shutdown()
            self._consts = AttrDict()

    def _shutdown(self):
        """Stop the reader and close the port; never raises"""
        self._closing.set()
        with self._cond:
            self._cond.notify_all()
        if self._reader.is_alive() and self._reader is not threading.current_thread():
            self._reader.join(timeout=2.0)
        try:
            self.port.close()
        except Exception: # pylint: disable=broad-exception-caught
            LOGGER.debug("exception", exc_info=True)
        with self._cond:
            self._frames.clear()
            self._responses.clear()
            self._device_streaming = False
            self._cond.notify_all()

    # ------------------------------------------------------------ wire level

    def _write_frame(self, message_type, data=b""):
        """Write one frame to the port right away"""
        LOGGER.debug("sending %s %s", message_type, data)
        try:
            self.port.write(self._build_message(message_type, data))
        except OSError as ex:
            self._set_failure(ex)
            raise ConnectionError(f"Serial write failed: {ex}") from ex

    def _send_message(self, message_type, data=b""):
        """Send message of given type and payload, once the device is ready for it"""
        self._check_open()
        self._wait_quiet(message_type)
        self._write_frame(message_type, data)

    def _reader_loop(self):
        """Reader thread: the only place that reads from the port"""
        buffer = bytearray()
        while not self._closing.is_set():
            try:
                chunk = self.port.read(max(1, self.port.in_waiting))
            except Exception as ex: # pylint: disable=broad-exception-caught
                if not self._closing.is_set():
                    LOGGER.warning("serial read failed: %s", ex)
                    self._set_failure(ex)
                return
            if not chunk:
                continue

            buffer += chunk
            try:
                for type_code, payload in self._extract_frames(buffer):
                    self._dispatch(type_code, payload)
            except Exception: # pylint: disable=broad-exception-caught
                LOGGER.warning("reader error", exc_info=True)

    def _extract_frames(self, buffer):
        """Cut complete valid frames off the front of the bytearray `buffer`.

        Returns list of (type_code, payload). Garbage and broken frames are
        skipped by resynchronising on the next header.
        """
        frames = []
        while True:
            start = buffer.find(self._RX_HEADER)
            if start < 0:
                # A trailing 0xCC may be the first half of a header.
                keep = 1 if buffer.endswith(b"\xCC") else 0
                if len(buffer) > keep:
                    LOGGER.debug("resync: dropping %d bytes", len(buffer) - keep)
                    del buffer[:len(buffer) - keep]
                return frames

            if start:
                LOGGER.debug("resync: dropping %d bytes", start)
                del buffer[:start]

            if len(buffer) < 5:
                return frames

            length = int.from_bytes(buffer[2:5], "little")
            if length < 9 or length > self._MAX_FRAME_LENGTH:
                LOGGER.debug("resync: bogus length %d", length)
                del buffer[:2]
                continue

            if len(buffer) < length:
                return frames

            frame = bytes(buffer[:length])
            if (self._calculate_checksum(frame[:length - 3]) != frame[length - 3]
                    or frame[length - 2:] != b"\x0D\x0A"):
                LOGGER.debug("resync: bad checksum or end bytes")
                del buffer[:2]
                continue

            del buffer[:length]
            frames.append((frame[5], frame[6:length - 3]))

    def _is_spectrum(self, payload):
        """Tell spectra from short replies; the type byte can't (see module doc)"""
        if self._spectrum_length is not None:
            return len(payload) == self._spectrum_length
        return len(payload) > self._MIN_SPECTRUM_PAYLOAD

    def _dispatch(self, type_code, payload):
        """Route a received frame (reader thread)"""
        try:
            code = MessageType(type_code)
        except ValueError:
            code = f"unknown({type_code})"
        LOGGER.debug("packet with %s", code)

        if self._is_spectrum(payload):
            with self._cond:
                if type_code == MessageType.STOP.value:
                    # The exposure in flight, flushed by STOP: this is STOP's answer.
                    if self._device_streaming and time.monotonic() > self._late_flush_until:
                        # We never sent that STOP (the stall the old code used to
                        # quickfix): the device is going idle under us.
                        LOGGER.info("STOP-labelled frame while streaming, will restart")
                        self._restart_needed = True
                    self._responses[MessageType.STOP] = payload[:1]  # keep the status
                elif not self._device_streaming:
                    LOGGER.debug("dropping data frame (not streaming)")
                    return
                else:
                    self._last_activity = time.monotonic()
                    self._got_frame = True
                    self._last_status = payload[0]
                    self._last_exposure_us = struct.unpack_from("<I", payload, 1)[0]
                    if len(self._frames) == self._frames.maxlen:
                        self._dropped_frames += 1
                        if self._dropped_frames % 100 == 1:
                            LOGGER.warning("consumer too slow, dropping data frames (%d so far)",
                                           self._dropped_frames)
                    self._frames.append(payload)
                self._cond.notify_all()
            return

        try:
            message_type = MessageType(type_code)
        except ValueError:
            LOGGER.debug("ignoring unknown message type 0x%02x", type_code)
            return

        with self._cond:
            if message_type == MessageType.STOP and self._device_streaming:
                LOGGER.info("STOP reply while streaming, will restart")
                self._restart_needed = True
            self._responses[message_type] = payload
            self._cond.notify_all()

    def _wait_response(self, message_type, timeout=None):
        """Wait for the latest frame of given type and parse it"""
        if timeout is None:
            timeout = self._RESPONSE_TIMEOUT
        deadline = time.monotonic() + timeout
        with self._cond:
            while message_type not in self._responses:
                self._check_open()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"No {message_type} response from device")
                self._cond.wait(remaining)
            payload = self._responses.pop(message_type)
        return self._parse_message(message_type, payload)

    def _request(self, message_type, data=b"", timeout=None, attempts=None):
        """Send a message and return the parsed response of the same type.

        The device sometimes ignores a command (see module doc), so an unanswered
        request is repeated. Caller holds _cmd_lock and the device is not streaming
        (or is known to answer mid-stream).
        """
        attempts = attempts or self._REQUEST_ATTEMPTS
        for attempt in range(1, attempts + 1):
            with self._cond:
                self._responses.pop(message_type, None)
            self._send_message(message_type, data)
            try:
                response = self._wait_response(message_type, timeout)
                break
            except TimeoutError:
                if attempt == attempts:
                    raise
                LOGGER.info("no %s reply, repeating (%d/%d)", message_type, attempt, attempts)
        LOGGER.debug("response: %s", response)
        return response

    # ------------------------------------------------------- stream control

    def _start_device_stream(self):
        """Ask the device for data. Caller holds _cmd_lock."""
        self._wait_quiet(MessageType.GET_DATA)
        with self._cond:
            self._check_open()
            self._frames.clear()
            self._restart_needed = False
            self._device_streaming = True
            self._got_frame = False
            self._last_status = None
            self._last_exposure_us = None
            self._last_activity = time.monotonic()
        try:
            self._write_frame(MessageType.GET_DATA)
        except Exception:
            with self._cond:
                self._device_streaming = False
            raise

    def _flush_is_clean(self, flush, last_status):
        """Is the next command safe after this flush frame (its status byte)?

        Manual: always. Automatic: when the status didn't change.
        """
        if not self._device_auto:
            return True
        if not flush:
            return False
        normal = TBExposureStatus.NORMAL.value
        return flush[0] == (normal if last_status is None else last_status)

    def _is_hunting(self, status, exposure_us):
        """Is automatic exposure still looking for an exposure (so STOP won't flush)?"""
        if not self._device_auto or status in (None, TBExposureStatus.NORMAL.value):
            return False
        if exposure_us is None:
            return True
        if status == TBExposureStatus.UNDER.value:
            return exposure_us < self._MAX_EXPOSURE_US   # at the cap: nothing left to adjust
        return exposure_us > self._MIN_EXPOSURE_US

    def _stop_device_stream(self, send_stop=True):
        """Tell the device to stop sending data. Caller holds _cmd_lock.

        The device finishes the exposure in flight and sends it as a spectrum
        labelled STOP; commands sent before that frame are lost, so it is waited
        for (bounded: in automatic mode it may not come). The next command may go
        out at once only after a clean flush (see _flush_is_clean); otherwise the
        fixed settling time applies. With send_stop=False the device has already
        told us it stopped. Returns whether it was streaming.
        """
        with self._cond:
            was_streaming = self._device_streaming
            self._device_streaming = False  # from now on data frames are dropped
            self._frames.clear()
            self._restart_needed = False
            self._flushed_clean = False
            self._extra_quiet = 0.0
            flush = self._responses.pop(MessageType.STOP, None)
            last_status = self._last_status
            hunting = self._is_hunting(last_status, self._last_exposure_us)
        if not was_streaming:
            return False

        if not send_stop:
            self._flushed_clean = self._flush_is_clean(flush, last_status)
        else:
            self._write_frame(MessageType.STOP)
            if hunting:
                # Aborted exposure: no flush frame will come, and the device
                # ignores commands until the exposure in flight is over.
                LOGGER.debug("STOP while hunting for an exposure, not waiting for a flush frame")
                self._extra_quiet = self._frame_period() + self._BUSY_OVERHEAD
                self._late_flush_until = time.monotonic() + self._extra_quiet
            else:
                try:
                    reply = self._wait_response(MessageType.STOP, self._ack_timeout())
                    self._flushed_clean = self._flush_is_clean(reply['flush_status'], last_status)
                except TimeoutError:
                    LOGGER.debug("no flush frame after STOP")
                    self._extra_quiet = self._frame_period() + self._BUSY_OVERHEAD
                    # It may still come, later; don't take it for a stall.
                    self._late_flush_until = time.monotonic() + self._ack_timeout()
        self._quiet_since = time.monotonic()
        return True

    def _schedule(self, name, value):
        """Get a property change to the device (called from on_change).

        Streaming: just record it, the stream thread applies it. Never blocks.
        Idle: send it now; raises SettingError if the device doesn't take it.
        """
        self._check_open()
        while True:
            with self._cond:
                if self._stream_active:
                    now = time.monotonic()
                    if not self._pending:
                        self._pending_first = now
                    self._pending_last = now
                    self._pending[name] = value  # newest value wins
                    self._cond.notify_all()
                    return
            with self._cmd_lock:
                with self._cond:
                    started = self._stream_active
                if started:  # a stream began while we waited for the lock
                    continue
                self._write_settings({name: value})
                return

    def _write_settings(self, settings):
        """Send SET commands for {property name: value}. Caller holds _cmd_lock."""
        errors = []
        # As the device's owner sets them: for automatic, the exposure first (it
        # is where the search starts) and then the mode; for manual, the mode first.
        order = self._SETTINGS_ORDER
        if settings.get('exposure_mode') == ExposureMode.AUTOMATIC:
            order = tuple(reversed(order))
        for name in order:
            if name not in settings:
                continue
            if name == 'exposure_mode':
                message_type = MessageType.SET_EXPOSURE_MODE
                data = struct.pack("<B", TBExposureMode.from_generic(settings[name]).value)
            else:
                message_type = MessageType.SET_EXPOSURE_VALUE
                data = struct.pack("<I", settings[name])

            try:
                # Idle device: it answers within milliseconds or ignores us.
                timeout = self._setting_timeout() if self._device_streaming else None
                response = self._request(message_type, data, timeout)
            except TimeoutError as ex:
                errors.append(f"{name}: {ex}")
                continue
            if not response['success']:
                errors.append(f"{name}: rejected by device")
            elif name == 'exposure_mode':
                self._device_auto = settings[name] == ExposureMode.AUTOMATIC

        if errors:
            raise SettingError("Failed to set " + "; ".join(errors))

    def _apply_pending(self):
        """Stream thread: apply recorded property changes in a single pause."""
        with self._cmd_lock:
            if self._closing.is_set():
                return
            with self._cond:
                settings, self._pending = self._pending, {}
            if not settings:
                return

            LOGGER.debug("applying %s (with a pause)", settings)
            self._stop_device_stream()
            try:
                self._write_settings(settings)
            except SettingError as ex:
                # The property already holds the new value; nobody to raise to.
                LOGGER.warning("%s", ex)
            finally:
                if not self._closing.is_set():
                    self._start_device_stream()

    def stream_data(self, where_to: Callable[[Spectrum, bool], bool]):
        """Stream spectral data to the where_to callback, until told to stop.

        Returns when where_to returns false or the spectrometer is cleaned up.

        Raises CaptureError when something goes wrong.
        """
        LOGGER.debug("enter")
        try:
            spec_range = self.wavelength_range
            device = self.device_id.split('-')[0]
        except Exception as ex:
            raise CaptureError(ex) from ex

        with self._cmd_lock:
            self._check_open()
            with self._cond:
                if self._stream_active:
                    raise CaptureError("Already streaming")
                self._stream_active = True
            try:
                LOGGER.debug("requesting data")
                self._start_device_stream()
            except BaseException:
                with self._cond:
                    self._stream_active = False
                raise

        try:
            self._stream_loop(where_to, spec_range, device)
        except CaptureError:
            raise
        except Exception as ex:
            raise CaptureError(ex) from ex
        finally:
            with self._cmd_lock:
                with self._cond:
                    self._stream_active = False
                    leftover, self._pending = self._pending, {}
                if not self._closing.is_set():
                    LOGGER.debug("about to stop")
                    try:
                        self._stop_device_stream()
                        if leftover:  # changes made just before the stream ended
                            self._write_settings(leftover)
                    except CaptureError:
                        LOGGER.warning("failed to stop device or apply settings",
                                       exc_info=True)
                    except Exception:
                        LOGGER.warning("nested exception", exc_info=True)

        LOGGER.debug("done")
        return self

    def _wait_for_frame(self):
        """Block for next event of the stream: (kind, payload).

        kind is 'settings', 'restart', 'frame', 'stalled' or 'closed'. Control
        events come before frames: a consumer slower than the device always has
        frames queued and would otherwise never get to them.
        """
        with self._cond:
            while True:
                if self._closing.is_set():
                    return 'closed', None
                if self._failure is not None:
                    raise ConnectionError(
                            f"Serial port failed: {self._failure}") from self._failure

                now = time.monotonic()
                remaining = self._last_activity + self._current_timeout() - now
                if self._pending:
                    due = min(self._pending_last + self._SETTINGS_DEBOUNCE,
                              self._pending_first + self._SETTINGS_MAX_DELAY)
                    if due <= now:
                        return 'settings', None
                    remaining = min(remaining, due - now) if remaining > 0 else remaining
                if self._restart_needed:
                    return 'restart', None
                if self._frames:
                    return 'frame', self._frames.popleft()
                if remaining <= 0:
                    return 'stalled', None
                self._cond.wait(min(remaining, 0.5))

    def _recover_stream(self, kind):
        """Restart a stalled stream. Returns False if the stream was closed meanwhile."""
        with self._cmd_lock:
            if self._closing.is_set():
                return False
            # A property change may have restarted the stream while we waited
            # for the lock.
            if kind == 'stalled' and (time.monotonic() - self._last_activity
                                      < self._current_timeout()):
                return True
            if kind == 'restart' and not self._restart_needed:
                return True

            LOGGER.info("restarting stream (%s)", kind)
            if kind == 'restart':
                # The device already told us it stopped; another STOP would
                # only produce an ack that arrives after the restart.
                self._stop_device_stream(send_stop=False)
            else:
                self._stop_device_stream()
            self._start_device_stream()
        return True

    def _stream_loop(self, where_to, spec_range, device):
        restarts = 0
        while True:
            kind, payload = self._wait_for_frame()
            if kind == 'closed':
                return

            if kind == 'settings':
                self._apply_pending()
                continue

            if kind != 'frame':
                restarts += 1
                if restarts > self._MAX_STALL_RESTARTS:
                    raise TimeoutError("Device stopped sending data")
                if not self._recover_stream(kind):
                    return
                continue

            try:
                response = self._parse_message(MessageType.GET_DATA, payload)
            except (ValueError, struct.error, IndexError):
                LOGGER.warning("dropping malformed data frame", exc_info=True)
                continue

            restarts = 0
            last_ok = response['exposure_status'] == TBExposureStatus.NORMAL

            spectrum=Spectrum(
                    status=response['exposure_status'].to_generic(),
                    exposure=self.exposure_mode,
                    time=response["exposure_time"],
                    spd={
                        spec_range.start + index: value
                        for index, value in enumerate(response["spectrum"])
                    },
                    wavelength_range=spec_range,
                    wavelengths_raw=list(range(spec_range.start, spec_range.stop + 1)),
                    spd_raw=response["spectrum"],
                    ts=datetime.now(),
                    name=None,
                    device=device,
                    y_axis="$W\\cdot{}m^{-2}\\cdot{}nm^{-1}$",
                    meta={}
            )

            if where_to:
                cont = where_to(spectrum, last_ok)
                LOGGER.debug("callback says: %s", "continue" if cont else "stop")
                if not cont:
                    return
            else:
                print('Data (no where_to):')
                pprint.pprint(spectrum)

    # ------------------------------------------------------------ properties

    def constants(self):
        """Return list of spectrometer-related constants with their values"""
        return copy.deepcopy(self._consts)

    @property
    def device_id(self):
        """Get device identifier (serial)"""
        self._check_open()
        return self._consts.device_id

    def _fetch_device_id(self):
        return self._request(MessageType.GET_DEVICE_ID, b"\x18")['device_id']

    def _fetch_wavelength_range(self) -> range:
        response = self._request(MessageType.GET_RANGE)
        # The device sends end - start + 1 points (both ends included).
        points = response["end_wavelength"] - response["start_wavelength"] + 1
        self._spectrum_length = 19 + 2 * points
        return range(response["start_wavelength"], response["end_wavelength"])

    def _fetch_exposure_mode(self):
        mode = self._request(MessageType.GET_EXPOSURE_MODE)['exposure_mode'].to_generic()
        self._device_auto = mode == ExposureMode.AUTOMATIC
        return mode

    def _fetch_exposure_time(self):
        return self._request(MessageType.GET_EXPOSURE_VALUE)['exposure_time_us']

    @property
    def wavelength_range(self) -> range:
        """Get device spectral range (min, max) in nm"""
        self._check_open()
        return self._consts.wavelength_range

    @property
    def exposure_mode(self):
        """Get device exposure mode"""
        self._check_open()
        return self._props.exposure_mode

    @exposure_mode.setter
    def exposure_mode(self, mode: ExposureMode):
        """Set device exposure mode"""
        self._check_open()
        with self._set_lock:
            self._props.exposure_mode = mode

    def _set_exposure_mode(self, mode):
        """on_change handler: get exposure mode to the device."""
        LOGGER.debug("mode: %s", mode)
        self._schedule('exposure_mode', mode)

    @property
    def exposure_time(self):
        """Get device exposure time in microseconds"""
        self._check_open()
        return self._props.exposure_time

    @exposure_time.setter
    def exposure_time(self, exposure_time_us: int):
        """Set device exposure time in microseconds"""
        self._check_open()
        with self._set_lock:
            self._props.exposure_time = exposure_time_us

    def _set_exposure_time(self, exposure_time_us):
        """on_change handler: get exposure time to the device."""
        LOGGER.debug("exposure time: %s", exposure_time_us)
        self._schedule('exposure_time', exposure_time_us)

    @property
    def basic_info(self) -> BasicInfo:
        """Get basic info about the device"""
        self._check_open()
        return BasicInfo(
                device_type=self.__class__,
                device_id=self._consts.device_id,
                wavelength_range=self._consts.wavelength_range,
                exposure_mode=self._props.exposure_mode,
                time=self._props.exposure_time)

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
        # The lock makes "store value, push it to the device" atomic, so that
        # concurrent setters can't leave the device with a stale value.
        with self._set_lock:
            self._props.set(name, value)

    # ----------------------------------------------------------- protocol

    def _decode_spectrum(self, encoded_spectrum, encoded_exponent, exposure_time, serial, ex_info):
        # pylint: disable=too-many-positional-arguments,too-many-arguments
        exposure_time_bytes = struct.pack("<f", exposure_time)
        exposure_time = int.from_bytes(exposure_time_bytes, "little")

        common = int.from_bytes(exposure_time_bytes, "big") ^ ex_info >> 16
        key_a = (common ^ (exposure_time ^ serial) >> 16 ^ serial ^ ex_info) & 0xFFFF
        key_b = (common >> 16 ^ exposure_time ^ serial) & 0xFFFF

        exponent = struct.unpack(">H", struct.pack("<H", encoded_exponent))[0] ^ 8848
        scale = pow(10, exponent)

        midpoint = len(encoded_spectrum) // 2

        return [
            (item ^ (key_a if index < midpoint else key_b)) / scale
            for index, item in enumerate(encoded_spectrum)
        ]

    def _calculate_checksum(self, message):
        return sum(message) & 0xFF


    def _build_message(self, message_type, data):
        """Build message of given type with data as payload"""
        LOGGER.debug('%s %s', message_type, data)
        message = b"\xCC\x01"
        message += int.to_bytes(9 + len(data), 3, "little")
        message += int.to_bytes(message_type.value, 1, "little")
        message += data
        message += int.to_bytes(self._calculate_checksum(message), 1, "little")
        message += b"\x0D\x0A"

        return message


    def _parse_message(self, message_type, data):
        message = {"message_type": message_type}

        match message_type:
            case MessageType.STOP:
                message["flush_status"] = data[:1]

            case MessageType.GET_DEVICE_ID:
                message["device_id"] = data.decode("ascii")

            case MessageType.SET_EXPOSURE_MODE:
                if len(data) == 1:
                    message["success"] = data[0] == 0x00
                else:
                    message["exposure_mode"] = TBExposureMode(data[0])

            case MessageType.GET_EXPOSURE_MODE:
                message["exposure_mode"] = TBExposureMode(data[0])

            case MessageType.SET_EXPOSURE_VALUE:
                message["success"] = data[0] == 0x00

            case MessageType.GET_EXPOSURE_VALUE:
                message["exposure_time_us"] = struct.unpack("<I", data)[0]

            case MessageType.GET_RANGE:
                message["start_wavelength"], message["end_wavelength"] = struct.unpack(
                    "<HH", data
                )

            case MessageType.GET_DATA:
                (
                    exposure_status_code,
                    exposure_time_microseconds,
                    encoded_exponent,
                    serial_number,
                    ex_info,
                ) = struct.unpack_from("<BIHIQ", data)

                encoded_spectrum = [item[0] for item in struct.iter_unpack("<H", data[19:])]

                message["exposure_status"] = TBExposureStatus(exposure_status_code)
                message["exposure_time"] = exposure_time_microseconds / 1000
                message["spectrum"] = self._decode_spectrum(
                    encoded_spectrum,
                    encoded_exponent,
                    message["exposure_time"],
                    serial_number,
                    ex_info,
                )

        return message
