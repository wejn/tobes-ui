"""Class to talk to the Torch Bearer Spectrometer.

Threading & I/O model
---------------------
All serial I/O is synchronous and serialized by `_io_lock` (no background reader
thread). `_state_lock` guards only tiny in-memory fields (pending property
updates, active-stream flag, confirmed `_props`, `_consts`) and is never held
across I/O or user callbacks.

Wire quirk (observed on a Y2 device): the type byte of a spectrum frame is the
type of the *last command the device received*, not "GET_DATA". After a
GET_EXPOSURE_MODE the next spectrum is labelled GET_EXPOSURE_MODE, and the
spectrum that comes after a STOP is labelled STOP -- that one is the "ack" of
STOP (the exposure in flight finishes and is flushed). So frames are told apart
by payload size, never by type byte.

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
A flush frame whose status differs from the last data frame's may make the next
command get ignored. So: the flush frame is waited for only when it can come,
the next command goes out at once only after a clean flush, otherwise after a
settling deadline, and unanswered commands are repeated.

Settings are never sent while streaming. While idle, a property change is sent
to the device right away and committed to `_props` only once acknowledged. While
streaming, it is only recorded in `_pending` (the setter never blocks); the
stream loop coalesces rapid edits over a short debounce window and applies them
in a single STOP -> SET(s) -> GET_DATA pause.
"""

# pylint: disable=too-many-instance-attributes,too-many-public-methods,abstract-method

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

LOGGER = SUB_LOGGER('torchbearer')


class TBExposureMode(Enum):
    """Type of exposure mode (TorchBearer specific)."""
    MANUAL = 0x00
    AUTOMATIC = 0x01

    def __str__(self):
        """Convert to readable string."""
        return str(self.name)

    @classmethod
    def from_generic(cls, value):
        """Convert from generic ExposureMode."""
        return cls[str(value).upper()]

    def to_generic(self):
        """Convert to generic ExposureMode."""
        return ExposureMode[str(self)]


class TBExposureStatus(Enum):
    """Status of exposure (TorchBearer specific)."""
    NORMAL = 0x00
    OVER = 0x01
    UNDER = 0x02

    def __str__(self):
        """Convert to readable string."""
        return str(self.name)

    def to_generic(self):
        """Convert to generic ExposureStatus."""
        return ExposureStatus[str(self)]


class MessageType(Enum):
    """Type of message (command) sent or received."""
    STOP = 0x04
    GET_DEVICE_ID = 0x08
    SET_EXPOSURE_MODE = 0x0A
    GET_EXPOSURE_MODE = 0x0B
    SET_EXPOSURE_VALUE = 0x0C
    GET_EXPOSURE_VALUE = 0x0D
    GET_RANGE = 0x0F
    GET_DATA = 0x33

    def __str__(self):
        """Convert to readable string."""
        return str(self.name).lower()


class SettingError(SpectrometerError):
    """The device didn't take (or didn't answer) a setting."""


class _StreamStopped(Exception):
    """Internal signal that stop_stream() interrupted an in-flight stream_data()."""


class TorchBearerProperties(SpectrometerProperties):
    """Properties of the TorchBearer spectrometer (tweakable)."""


# ------------------------------------------------------------------ protocol

_RX_HEADER = b"\xCC\x81"
_TX_HEADER = b"\xCC\x01"
_MAX_FRAME_LENGTH = 8000
_MIN_SPECTRUM_PAYLOAD = 64


def _checksum(message: bytes) -> int:
    return sum(message) & 0xFF


def _build_message(message_type: MessageType, data: bytes = b"") -> bytes:
    """Build wire frame for given command type and payload."""
    LOGGER.debug('%s %s', message_type, data)
    message = (
        _TX_HEADER
        + int.to_bytes(9 + len(data), 3, "little")
        + int.to_bytes(message_type.value, 1, "little")
        + data
    )
    return message + int.to_bytes(_checksum(message), 1, "little") + b"\x0D\x0A"


def _decode_spectrum(encoded_spectrum, encoded_exponent, exposure_time, serial, ex_info):
    # pylint: disable=too-many-positional-arguments,too-many-arguments
    # Hardware sends 0x0000 (decoding to 0 ^ 8848 = 8848) for zero-signal /
    # uncalibrated (e.g. UNDER/OVER hunting) frames; originally pow(10, 8848)
    # underflowed every sample to 0.0.
    if encoded_exponent == 0:
        return [0.0] * len(encoded_spectrum)

    exposure_time_bytes = struct.pack("<f", exposure_time)
    exposure_time_int = int.from_bytes(exposure_time_bytes, "little")

    common = int.from_bytes(exposure_time_bytes, "big") ^ ex_info >> 16
    key_a = (common ^ (exposure_time_int ^ serial) >> 16 ^ serial ^ ex_info) & 0xFFFF
    key_b = (common >> 16 ^ exposure_time_int ^ serial) & 0xFFFF

    exponent = struct.unpack(">H", struct.pack("<H", encoded_exponent))[0] ^ 8848
    if exponent > 300:
        raise ValueError(f"Invalid spectrum exponent: {exponent}")
    scale = 10.0 ** exponent

    midpoint = len(encoded_spectrum) // 2
    return [
        (item ^ (key_a if index < midpoint else key_b)) / scale
        for index, item in enumerate(encoded_spectrum)
    ]


def _parse_message(message_type: MessageType, data: bytes) -> dict:
    # pylint: disable=too-many-branches
    message = {"message_type": message_type}

    match message_type:
        case MessageType.STOP:
            message["flush_status"] = data[:1]
        case MessageType.GET_DEVICE_ID:
            if not data:
                raise ValueError("Empty device ID")
            message["device_id"] = data.decode("ascii")
        case MessageType.SET_EXPOSURE_MODE:
            if len(data) == 1:
                message["success"] = data[0] == 0x00
            elif len(data) > 1:
                message["success"] = False
                message["exposure_mode"] = TBExposureMode(data[0])
            else:
                message["success"] = False
        case MessageType.GET_EXPOSURE_MODE:
            if not data:
                raise ValueError("Empty exposure mode reply")
            message["exposure_mode"] = TBExposureMode(data[0])
        case MessageType.SET_EXPOSURE_VALUE:
            message["success"] = len(data) >= 1 and data[0] == 0x00
        case MessageType.GET_EXPOSURE_VALUE:
            if len(data) != 4:
                raise ValueError(f"Expected 4 bytes for exposure value, got {len(data)}")
            message["exposure_time_us"] = struct.unpack("<I", data)[0]
        case MessageType.GET_RANGE:
            if len(data) != 4:
                raise ValueError(f"Expected 4 bytes for wavelength range, got {len(data)}")
            start_wl, end_wl = struct.unpack("<HH", data)
            if end_wl < start_wl:
                raise ValueError(f"Invalid wavelength range {start_wl}..{end_wl}")
            message["start_wavelength"], message["end_wavelength"] = start_wl, end_wl
        case MessageType.GET_DATA:
            if len(data) < 19 or (len(data) - 19) % 2 != 0:
                raise ValueError(f"Invalid spectrum payload length {len(data)}")
            status_code, exp_us, enc_exp, serial_num, ex_info = struct.unpack_from("<BIHIQ", data)
            enc_spec = [item[0] for item in struct.iter_unpack("<H", data[19:])]
            message["exposure_status"] = TBExposureStatus(status_code)
            message["exposure_time"] = exp_us / 1000
            message["spectrum"] = _decode_spectrum(
                enc_spec, enc_exp, message["exposure_time"], serial_num, ex_info
            )

    return message


class _FrameReader:
    """Stateful wire-frame extractor with garbage resync and stale-header recovery."""

    def __init__(self):
        self._buf = bytearray()
        self._last_rx = 0.0
        self.spectrum_length: int | None = None

    def is_spectrum(self, payload: bytes) -> bool:
        """Tell spectra from short replies; the type byte can't (see module doc)."""
        if self.spectrum_length is not None:
            return len(payload) == self.spectrum_length
        return len(payload) > _MIN_SPECTRUM_PAYLOAD

    def extract(self, chunk: bytes, now: float, stale_timeout: float) -> list[tuple[int, bytes]]:
        """Feed `chunk` (possibly empty on read timeout) and return complete frames."""
        if chunk:
            self._buf += chunk
            self._last_rx = now
            return self.extract_buffer(self._buf)
        if len(self._buf) >= 5 and now - self._last_rx >= stale_timeout:
            LOGGER.debug("resync: dropping stale incomplete frame (%d bytes)", len(self._buf))
            del self._buf[:2]
            self._last_rx = now
            return self.extract_buffer(self._buf)
        return []

    def extract_buffer(self, buf: bytearray) -> list[tuple[int, bytes]]:
        """Cut complete valid frames off the front of `buf`, resyncing on garbage."""
        frames = []
        while True:
            start = buf.find(_RX_HEADER)
            if start < 0:
                keep = 1 if buf.endswith(b"\xCC") else 0
                if len(buf) > keep:
                    LOGGER.debug("resync: dropping %d bytes", len(buf) - keep)
                    del buf[:len(buf) - keep]
                return frames

            if start:
                LOGGER.debug("resync: dropping %d bytes", start)
                del buf[:start]

            if len(buf) < 5:
                return frames

            length = int.from_bytes(buf[2:5], "little")
            if length < 9 or length > _MAX_FRAME_LENGTH:
                LOGGER.debug("resync: bogus length %d", length)
                del buf[:2]
                continue
            if (self.spectrum_length is not None
                    and length > 9 + _MIN_SPECTRUM_PAYLOAD
                    and length != 9 + self.spectrum_length):
                LOGGER.debug("resync: unexpected frame length %d", length)
                del buf[:2]
                continue

            if len(buf) < length:
                return frames

            frame = bytes(buf[:length])
            if (_checksum(frame[:length - 3]) != frame[length - 3]
                    or frame[length - 2:] != b"\x0D\x0A"):
                LOGGER.debug("resync: bad checksum or end bytes")
                del buf[:2]
                continue

            del buf[:length]
            frames.append((frame[5], frame[6:length - 3]))


# ------------------------------------------------------------------ driver


class TorchBearerSpectrometer(Spectrometer, registered_types=['tb', 'torchbearer']):
    """Handles the Torch Bearer Spectrometer (thread-safe)."""

    # Plain request/response round trip.
    _RESPONSE_TIMEOUT = 2.0
    # Settling time after STOP when no clean flush frame was seen.
    _QUIET_AFTER_STOP = 0.5
    _QUIET_BEFORE_GET_DATA = 2.0
    # Tries for a request the device may ignore (all requests are idempotent).
    _REQUEST_ATTEMPTS = 3
    # Data frames queued before dropping oldest when consumer is slower than device.
    _MAX_QUEUED_FRAMES = 64
    # Consecutive restarts of a stalled stream before giving up.
    _MAX_STALL_RESTARTS = 3
    # Coalescing debounce for property changes made while streaming.
    _SETTINGS_DEBOUNCE = 0.15
    _SETTINGS_MAX_DELAY = 1.0
    _SETTINGS_ORDER = ('exposure_mode', 'exposure_time')
    # Drop an incomplete buffered frame after this quiet gap so idle replies aren't wedged.
    _FRAME_STALE_TIMEOUT = 0.25
    # Max time cleanup() waits for _io_lock before cancelling I/O and closing.
    _CLEANUP_LOCK_TIMEOUT = 0.5
    # Automatic exposure goes up to 2 s; frames were seen up to 3.07 s apart while hunting.
    _AUTO_FRAME_PERIOD = 3.2
    _MIN_EXPOSURE_US = 100
    _MAX_EXPOSURE_US = 2000000
    # Busy time after an aborted exposure: in-flight exposure + this overhead.
    _BUSY_OVERHEAD = 0.5
    # Minimum observed frame interval (~0.48 s at 115200 baud for a 1.3 kB spectrum).
    _MIN_FRAME_PERIOD = 0.6

    def __init__(self, path):
        try:
            self.port = Serial(path, 115200, timeout=0.1, write_timeout=2.0)
        except Exception as ex:
            LOGGER.debug("exception", exc_info=True)
            raise ValueError(f"Couldn't open serial: {ex}") from ex

        self._io_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._closing = threading.Event()
        self._closed = threading.Event()
        self._stop_requested = threading.Event()

        self._framer = _FrameReader()
        self._rx_frames: deque[tuple[int, bytes]] = deque()
        self._dropped_frames = 0

        self._stream_active = False
        self._device_streaming = False
        self._pending: dict = {}
        self._pending_first = 0.0
        self._pending_last = 0.0
        self._applying: dict = {}

        self._cmd_ready_at = 0.0
        self._stream_ready_at = 0.0
        self._late_flush_until = 0.0
        self._last_status: int | None = None
        self._last_exposure_us: int | None = None
        self._last_activity = 0.0
        self._got_frame = False

        self._props: TorchBearerProperties | None = None
        self._consts = AttrDict()

        try:
            self._init_device()
        except Exception as ex:
            LOGGER.debug("exception", exc_info=True)
            self._closing.set()
            self._stop_requested.set()
            self._call_port("cancel_read")
            self._call_port("close")
            self._closed.set()
            raise ValueError(f"Couldn't init torchbearer: {ex}") from ex

        LOGGER.debug('Properties: %s', self.properties())
        LOGGER.debug("Properties list: %s", self.properties_list())
        LOGGER.debug('Constants: %s', self.constants())

    def _init_device(self):
        """Stop any leftover session and probe initial device properties/constants."""
        with self._io_lock:
            self._write_frame(MessageType.STOP)
            self._set_quiet_windows(time.monotonic())

            mode = self._request(MessageType.GET_EXPOSURE_MODE)['exposure_mode'].to_generic()
            exposure_us = self._request(MessageType.GET_EXPOSURE_VALUE)['exposure_time_us']
            props = TorchBearerProperties(exposure_mode=mode, exposure_time=exposure_us)
            props.configure("exposure_time", min_value=100, max_value=5000000)

            wl_resp = self._request(MessageType.GET_RANGE)
            points = wl_resp["end_wavelength"] - wl_resp["start_wavelength"] + 1
            self._framer.spectrum_length = 19 + 2 * points
            wl_range = range(wl_resp["start_wavelength"], wl_resp["end_wavelength"])
            device_id = self._request(MessageType.GET_DEVICE_ID, b"\x18")['device_id']

            with self._state_lock:
                self._props = props
                self._consts.wavelength_range = wl_range
                self._consts.device_id = device_id

    # ------------------------------------------------------------------ state

    def _check_open(self, *, allow_stop: bool = False):
        if allow_stop and (self._closing.is_set() or self._stop_requested.is_set()):
            raise _StreamStopped()
        if self._closing.is_set():
            raise ValueError("Already closed")

    def _is_device_auto(self) -> bool:
        with self._state_lock:
            return self._props is None or self._props.exposure_mode == ExposureMode.AUTOMATIC

    def _frame_period(self) -> float:
        """Upper estimate of how long the device takes to produce one frame, seconds."""
        with self._state_lock:
            if self._props is None or self._props.exposure_mode == ExposureMode.AUTOMATIC:
                return max(self._AUTO_FRAME_PERIOD, self._MIN_FRAME_PERIOD)
            return max(self._props.exposure_time / 1e6, self._MIN_FRAME_PERIOD)

    def _ack_timeout(self) -> float:
        return 1.25 * self._frame_period() + 0.3

    def _stall_timeout(self) -> float:
        return 2.0 + 3 * self._frame_period()

    def _start_timeout(self) -> float:
        return 1.5 * self._frame_period() + 1.0

    def _current_timeout(self) -> float:
        return self._stall_timeout() if self._got_frame else self._start_timeout()

    def _set_quiet_windows(self, since: float, busy: float = 0.0) -> None:
        self._cmd_ready_at = since + max(self._QUIET_AFTER_STOP, busy)
        self._stream_ready_at = since + max(self._QUIET_BEFORE_GET_DATA, busy)

    def _wait_quiet(self, next_type: MessageType, *, allow_stop: bool = False) -> None:
        """Sleep out the settling window after STOP, waking promptly on close/stop."""
        deadline = (
            self._stream_ready_at if next_type == MessageType.GET_DATA else self._cmd_ready_at
        )
        wake_event = self._stop_requested if allow_stop else self._closing
        while True:
            self._check_open(allow_stop=allow_stop)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            wake_event.wait(min(remaining, 0.05))

    def _pending_due(self) -> float | None:
        with self._state_lock:
            if not self._pending:
                return None
            return min(
                self._pending_last + self._SETTINGS_DEBOUNCE,
                self._pending_first + self._SETTINGS_MAX_DELAY,
            )

    def _call_port(self, method_name: str) -> None:
        fn = getattr(self.port, method_name, None)
        if callable(fn):
            try:
                fn()
            except Exception:  # pylint: disable=broad-exception-caught
                LOGGER.debug("exception", exc_info=True)

    # ---------------------------------------------------------------- shutdown

    def stop_stream(self):
        """Interrupt an in-flight stream_data() promptly from another thread."""
        with self._state_lock:
            if not self._stream_active:
                return
            self._stop_requested.set()
        self._call_port("cancel_read")

    def cleanup(self):
        """Cleanup function to ensure proper shutdown (idempotent, thread-safe)."""
        with self._state_lock:
            already_closing = self._closing.is_set()
            if not already_closing:
                self._closing.set()
                self._stop_requested.set()
        if already_closing:
            self._closed.wait(timeout=3.0)
            return

        self._call_port("cancel_read")
        try:
            acquired = self._io_lock.acquire(  # pylint: disable=consider-using-with
                timeout=self._CLEANUP_LOCK_TIMEOUT
            )
            if not acquired:
                self._call_port("cancel_write")
            else:
                try:
                    # Do not call port.flush() (tcdrain), which ignores write_timeout.
                    self._write_frame(MessageType.STOP)
                except Exception:  # pylint: disable=broad-exception-caught
                    LOGGER.debug("exception", exc_info=True)
                finally:
                    self._device_streaming = False
                    self._io_lock.release()
        finally:
            self._call_port("cancel_read")
            self._call_port("close")
            with self._state_lock:
                self._consts = AttrDict()
                self._pending.clear()
                self._applying.clear()
            self._closed.set()

    # ------------------------------------------------------------ wire I/O

    def _write_frame(self, message_type: MessageType, data: bytes = b"", *,
                     allow_stop: bool = False) -> None:
        LOGGER.debug("sending %s %s", message_type, data)
        try:
            self.port.write(_build_message(message_type, data))
        except OSError as ex:
            if allow_stop and self._closing.is_set():
                raise _StreamStopped() from ex
            raise ConnectionError(f"Serial write failed: {ex}") from ex

    def _drain_available(self) -> None:
        """Consume any already-buffered bytes/frames before starting a new command."""
        self._rx_frames.clear()
        try:
            waiting = self.port.in_waiting
            if waiting > 0:
                chunk = self.port.read(waiting)
                self._framer.extract(chunk, time.monotonic(), self._FRAME_STALE_TIMEOUT)
        except OSError:
            pass

    def _read_frame(self, deadline: float, *, allow_stop: bool = False,
                    max_queued: int | None = None) -> tuple[int, bytes] | None:
        """Read and return the next valid wire frame before `deadline`, or None."""
        while True:
            if self._rx_frames:
                return self._rx_frames.popleft()
            self._check_open(allow_stop=allow_stop)
            if time.monotonic() >= deadline:
                return None

            try:
                chunk = self.port.read(max(1, self.port.in_waiting))
            except Exception as ex:  # pylint: disable=broad-exception-caught
                self._check_open(allow_stop=allow_stop)
                LOGGER.warning("serial read failed: %s", ex)
                raise ConnectionError(f"Serial read failed: {ex}") from ex

            for frame in self._framer.extract(chunk, time.monotonic(), self._FRAME_STALE_TIMEOUT):
                if max_queued is not None and len(self._rx_frames) >= max_queued:
                    self._rx_frames.popleft()
                    self._dropped_frames += 1
                    if self._dropped_frames % 100 == 1:
                        LOGGER.warning("consumer too slow, dropping data frames (%d so far)",
                                       self._dropped_frames)
                self._rx_frames.append(frame)

    def _request(self, message_type: MessageType, data: bytes = b"", *,
                 timeout: float | None = None, allow_stop: bool = False) -> dict:
        """Send a command and return the parsed reply of the same type (with retries)."""
        reply_timeout = self._RESPONSE_TIMEOUT if timeout is None else timeout
        attempts = self._REQUEST_ATTEMPTS
        for attempt in range(1, attempts + 1):
            self._check_open(allow_stop=allow_stop)
            self._wait_quiet(message_type, allow_stop=allow_stop)
            self._drain_available()
            self._write_frame(message_type, data, allow_stop=allow_stop)
            deadline = time.monotonic() + reply_timeout
            try:
                while True:
                    frame = self._read_frame(deadline, allow_stop=allow_stop)
                    if frame is None:
                        raise TimeoutError(f"No {message_type} response from device")
                    type_code, payload = frame
                    if self._framer.is_spectrum(payload) or type_code != message_type.value:
                        continue
                    response = _parse_message(message_type, payload)
                    LOGGER.debug("response: %s", response)
                    return response
            except (TimeoutError, ValueError, struct.error, IndexError) as ex:
                self._check_open(allow_stop=allow_stop)
                if attempt == attempts:
                    raise
                LOGGER.info("bad/missing %s reply (%s), repeating (%d/%d)",
                            message_type, ex, attempt, attempts)
        raise TimeoutError(f"No {message_type} response from device")

    # ------------------------------------------------------- stream control

    def _apply_flush_result(self, flush: bytes, last_status: int | None) -> None:
        """Manual: always clean. Automatic: clean when flush status didn't change."""
        expected = TBExposureStatus.NORMAL.value if last_status is None else last_status
        if not self._is_device_auto() or (flush and flush[0] == expected):
            self._cmd_ready_at = self._stream_ready_at = 0.0
        else:
            self._set_quiet_windows(time.monotonic())

    def _is_hunting(self) -> bool:
        """Is automatic exposure still hunting (so STOP aborts with no flush frame)?"""
        status = self._last_status
        if not self._is_device_auto() or status in (None, TBExposureStatus.NORMAL.value):
            return False
        if self._last_exposure_us is None:
            return True
        if status == TBExposureStatus.UNDER.value:
            return self._last_exposure_us < self._MAX_EXPOSURE_US
        return self._last_exposure_us > self._MIN_EXPOSURE_US

    def _start_device_stream(self) -> None:
        """Ask the device for data. Caller holds _io_lock."""
        self._wait_quiet(MessageType.GET_DATA, allow_stop=True)
        self._check_open(allow_stop=True)
        self._drain_available()
        self._device_streaming = True
        self._got_frame = False
        self._last_status = None
        self._last_exposure_us = None
        self._last_activity = time.monotonic()
        try:
            self._write_frame(MessageType.GET_DATA, allow_stop=True)
        except Exception:
            self._device_streaming = False
            raise

    def _set_busy_quiet(self, stop_sent: float, late_flush_until: float | None = None) -> None:
        busy = self._frame_period() + self._BUSY_OVERHEAD
        self._set_quiet_windows(stop_sent, busy)
        self._late_flush_until = stop_sent + busy if late_flush_until is None else late_flush_until

    def _stop_device_stream(self, *, send_stop: bool = True, wait_flush: bool = True,
                            flush_status: bytes = b"") -> None:
        """Stop streaming and update quiet deadlines. Caller holds _io_lock."""
        if not self._device_streaming:
            return
        self._device_streaming = False
        self._rx_frames.clear()
        last_status = self._last_status
        hunting = self._is_hunting()

        if not send_stop:
            self._apply_flush_result(flush_status, last_status)
            return

        self._write_frame(MessageType.STOP, allow_stop=True)
        stop_sent = time.monotonic()
        if hunting or not wait_flush:
            LOGGER.debug("STOP without waiting for a flush frame")
            self._set_busy_quiet(stop_sent)
            return

        ack_timeout = self._ack_timeout()
        deadline = stop_sent + ack_timeout
        try:
            while True:
                frame = self._read_frame(deadline, allow_stop=True)
                if frame is None:
                    LOGGER.debug("no flush frame after STOP")
                    self._set_busy_quiet(stop_sent, late_flush_until=time.monotonic() + ack_timeout)
                    return
                type_code, payload = frame
                if type_code == MessageType.STOP.value:
                    self._apply_flush_result(payload[:1], last_status)
                    return
        except _StreamStopped:
            self._set_busy_quiet(stop_sent)
            raise

    def _write_settings(self, settings: dict, *, allow_stop: bool = False) -> None:
        """Send SET commands in device-required order; commit each only on ACK."""
        errors = []
        order = self._SETTINGS_ORDER
        if settings.get('exposure_mode') == ExposureMode.AUTOMATIC:
            order = tuple(reversed(order))

        for name in order:
            if name not in settings:
                continue
            if name == 'exposure_mode':
                msg_type = MessageType.SET_EXPOSURE_MODE
                data = struct.pack("<B", TBExposureMode.from_generic(settings[name]).value)
            else:
                msg_type = MessageType.SET_EXPOSURE_VALUE
                data = struct.pack("<I", settings[name])

            try:
                response = self._request(msg_type, data, allow_stop=allow_stop)
            except (TimeoutError, ValueError, struct.error, IndexError) as ex:
                self._check_open(allow_stop=allow_stop)
                errors.append(f"{name}: {ex}")
                continue

            if not response.get('success'):
                errors.append(f"{name}: rejected by device")
            else:
                with self._state_lock:
                    self._props.set(name, settings[name])

        if errors:
            raise SettingError("Failed to set " + "; ".join(errors))

    def _apply_pending(self) -> None:
        """Stream loop: apply coalesced property changes in a single STOP/SET/START pause."""
        with self._io_lock:
            self._check_open(allow_stop=True)
            with self._state_lock:
                if not self._pending:
                    return
                settings, self._pending = self._pending, {}
                self._applying = dict(settings)

            LOGGER.debug("applying %s (with a pause)", settings)
            try:
                self._stop_device_stream()
                try:
                    self._write_settings(settings, allow_stop=True)
                except SettingError as ex:
                    LOGGER.warning("%s", ex)
            finally:
                with self._state_lock:
                    self._applying.clear()
            self._start_device_stream()

    def _finish_stream(self) -> None:
        """Stream teardown: stop device and flush any leftover pending settings."""
        with self._io_lock:
            with self._state_lock:
                self._stream_active = False
                aborted = self._stop_requested.is_set()
                self._stop_requested.clear()
                leftover, self._pending = self._pending, {}
                self._applying = {} if aborted else dict(leftover)
            if self._closing.is_set():
                with self._state_lock:
                    self._applying.clear()
                return

            LOGGER.debug("about to stop")
            try:
                self._stop_device_stream(wait_flush=not aborted)
                if not aborted and leftover:
                    self._write_settings(leftover, allow_stop=True)
            except _StreamStopped:
                pass
            except SettingError as ex:
                LOGGER.warning("%s", ex)
            except (ValueError, ConnectionError, CaptureError):
                LOGGER.warning("failed to stop device or apply settings", exc_info=True)
            except Exception:  # pylint: disable=broad-exception-caught
                LOGGER.warning("nested exception", exc_info=True)
            finally:
                with self._state_lock:
                    self._applying.clear()

    def _restart_stream(self, kind: str, restarts: int, flush_status: bytes = b"") -> None:
        """Restart a stalled/stopped stream, raising TimeoutError when retries are exhausted."""
        if restarts > self._MAX_STALL_RESTARTS:
            raise TimeoutError("Device stopped sending data")
        with self._io_lock:
            self._check_open(allow_stop=True)
            LOGGER.info("restarting stream (%s)", kind)
            if kind == 'restart':
                self._stop_device_stream(send_stop=False, flush_status=flush_status)
            else:
                self._stop_device_stream()
            self._start_device_stream()

    def stream_data(self, where_to: Callable[[Spectrum, bool], bool]):
        """Stream spectral data to `where_to` until it returns False, stop_stream(), or cleanup."""
        LOGGER.debug("enter")
        with self._io_lock:
            try:
                with self._state_lock:
                    self._check_open()
                    if self._stream_active:
                        raise CaptureError("Already streaming")
                    spec_range = self._consts.wavelength_range
                    device = self._consts.device_id.split('-')[0]
                    self._stop_requested.clear()
                    self._stream_active = True
            except CaptureError:
                raise
            except Exception as ex:
                raise CaptureError(ex) from ex

            try:
                LOGGER.debug("requesting data")
                self._start_device_stream()
            except Exception as ex:
                with self._state_lock:
                    self._stream_active = False
                    self._stop_requested.clear()
                if isinstance(ex, _StreamStopped):
                    return self
                raise CaptureError(ex) from ex

        try:
            self._stream_loop(where_to, spec_range, device)
        except _StreamStopped:
            pass
        except CaptureError:
            raise
        except Exception as ex:
            raise CaptureError(ex) from ex
        finally:
            self._finish_stream()

        LOGGER.debug("done")
        return self

    def _deliver_data_frame(self, payload: bytes, where_to, spec_range: range, device: str):
        """Parse a data frame and deliver it to `where_to` ('continue', 'stop', or 'malformed')."""
        self._late_flush_until = 0.0
        if len(payload) >= 5:
            self._last_status = payload[0]
            self._last_exposure_us = struct.unpack_from("<I", payload, 1)[0]
        try:
            response = _parse_message(MessageType.GET_DATA, payload)
        except (ValueError, struct.error, IndexError, OverflowError):
            LOGGER.warning("dropping malformed data frame", exc_info=True)
            return 'malformed'

        self._last_activity = time.monotonic()
        self._got_frame = True
        spectrum = Spectrum(
            status=response['exposure_status'].to_generic(),
            exposure=ExposureMode.AUTOMATIC if self._is_device_auto() else ExposureMode.MANUAL,
            time=response["exposure_time"],
            spd={spec_range.start + i: v for i, v in enumerate(response["spectrum"])},
            wavelength_range=spec_range,
            wavelengths_raw=list(range(spec_range.start, spec_range.stop + 1)),
            spd_raw=response["spectrum"],
            ts=datetime.now(),
            name=None,
            device=device,
            y_axis="$W\\cdot{}m^{-2}\\cdot{}nm^{-1}$",
            meta={},
        )
        if not where_to:
            print('Data (no where_to):')
            pprint.pprint(spectrum)
            return 'continue'
        cont = where_to(spectrum, response['exposure_status'] == TBExposureStatus.NORMAL)
        LOGGER.debug("callback says: %s", "continue" if cont else "stop")
        return 'continue' if cont else 'stop'

    def _poll_stream_event(self, read_deadline: float):
        """Read next wire frame and classify it as skip, restart, or data."""
        with self._io_lock:
            frame = self._read_frame(
                read_deadline, allow_stop=True, max_queued=self._MAX_QUEUED_FRAMES
            )
        if frame is None:
            return 'skip', b""
        type_code, payload = frame
        if type_code == MessageType.STOP.value:
            if self._framer.is_spectrum(payload) and time.monotonic() <= self._late_flush_until:
                LOGGER.debug("ignoring late STOP flush frame")
                return 'skip', b""
            LOGGER.info("STOP-labelled frame while streaming, will restart")
            return 'restart', payload[:1]
        return ('data', payload) if self._framer.is_spectrum(payload) else ('skip', b"")

    def _stream_loop(self, where_to, spec_range, device) -> None:
        restarts = 0
        while not self._closing.is_set() and not self._stop_requested.is_set():
            pending_due = self._pending_due()
            now = time.monotonic()
            if pending_due is not None and now >= pending_due:
                self._apply_pending()
                continue

            stall_deadline = self._last_activity + self._current_timeout()
            if now >= stall_deadline:
                restarts += 1
                self._restart_stream('stalled', restarts)
                continue

            kind, payload = self._poll_stream_event(
                min(stall_deadline, pending_due) if pending_due else stall_deadline
            )
            if kind == 'skip':
                continue
            if kind == 'restart':
                restarts += 1
                self._restart_stream('restart', restarts, flush_status=payload)
                continue

            outcome = self._deliver_data_frame(payload, where_to, spec_range, device)
            if outcome == 'stop':
                return
            if outcome == 'malformed':
                continue
            restarts = 0

    # ------------------------------------------------------------ properties

    def constants(self):
        """Return list of spectrometer-related constants with their values."""
        with self._state_lock:
            return copy.deepcopy(self._consts)

    @property
    def device_id(self):
        """Get device identifier (serial)."""
        with self._state_lock:
            self._check_open()
            return self._consts.device_id

    @property
    def wavelength_range(self) -> range:
        """Get device spectral range (min, max) in nm."""
        with self._state_lock:
            self._check_open()
            return self._consts.wavelength_range

    @property
    def basic_info(self) -> BasicInfo:
        """Get basic info about the device."""
        with self._state_lock:
            self._check_open()
            return BasicInfo(
                device_type=self.__class__,
                device_id=self._consts.device_id,
                wavelength_range=self._consts.wavelength_range,
                exposure_mode=self._effective_prop('exposure_mode'),
                time=self._effective_prop('exposure_time'),
            )

    def _effective_prop(self, name: str):
        """Effective property value (pending > applying > confirmed). Holds _state_lock."""
        if name in self._pending:
            return self._pending[name]
        if name in self._applying:
            return self._applying[name]
        return self._props.get(name)

    def _changed_props(self, validated: dict) -> dict:
        """Filter `validated` to entries differing from effective values. Holds _state_lock."""
        return {k: v for k, v in validated.items() if self._effective_prop(k) != v}

    def property_get(self, name):
        """Get value of property with given name."""
        with self._state_lock:
            return self._effective_prop(name)

    def property_set(self, name, value):
        """Set property of given name to value."""
        self.properties_set_many({name: value})

    def properties_set_many(self, props):
        """Set many properties atomically in the device's required order.

        Streaming: record into `_pending` for coalesced application (never blocks).
        Idle: send immediately under `_io_lock`; only acknowledged values commit.
        """
        self._check_open()
        if not props:
            return
        validated = {name: self._props.validate(name, value) for name, value in props.items()}

        while True:
            with self._state_lock:
                self._check_open()
                changed = self._changed_props(validated)
                if not changed:
                    return
                if self._stream_active:
                    now = time.monotonic()
                    if not self._pending:
                        self._pending_first = now
                    self._pending_last = now
                    self._pending.update(changed)
                    return

            with self._io_lock:
                with self._state_lock:
                    self._check_open()
                    if self._stream_active:
                        continue
                    changed = self._changed_props(validated)
                    if not changed:
                        return
                self._write_settings(changed)
                return
