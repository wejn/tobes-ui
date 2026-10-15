"""Tests for the Torch Bearer driver, run against a simulated device.

Run from the repo root:  python -m pytest test_torchbearer.py -q   (~25 s)
Needs pytest and pyserial; no hardware.

FakeDevice reproduces what a capture from a real Y2 device showed:
  * a spectrum frame carries the type byte of the last command received
  * a command sent mid-stream is answered after the exposure in flight
  * STOP: the exposure in flight is sent as one more spectrum labelled STOP
and, in AUTOMATIC exposure mode (from captures and the device's owner):
  * status NORMAL in and out -> the flush frame comes, the next command works
  * status under/over while the exposure is still being hunted (not UNDER at the
    exposure cap) -> STOP gets NO flush frame, and the device ignores commands for
    `busy_window` (in reality: about the exposure in flight + 0.5 s)
  * steady UNDER at the cap -> like NORMAL
  * (owner, not captured) the flush frame's status differs from the last
    spectrum's -> the next command (within `ignore_window`) is ignored
  Manual mode is always solid.
  * (manual mode, probed) STOP halts the stream after the flush frame; GET_* and
    SET_* (unchanged values) are accepted mid-stream and the stream carries on;
    GET_DATA/SET right after the flush frame work
and ASSUMES (not observed) that
  * commands arriving between STOP and that flush frame are lost
  * a SET mid-stream is recorded in `violations`, since only the pausing
    path should avoid it
If the real device differs, these tests pass while the hardware misbehaves.
"""

import logging
import struct
import threading
import time
from collections import deque

import pytest
import serial

try:
    from tobes_ui.spectrometers import torchbearer as tb
except ImportError:                      # driver lying next to the tests
    import torchbearer as tb
from tobes_ui.spectrometer import ExposureMode, CaptureError

MT = tb.MessageType
AUTO_FRAME_PERIOD_DEFAULT = tb.TorchBearerSpectrometer._AUTO_FRAME_PERIOD


def bswap(x):
    return ((x & 0xFF) << 8) | (x >> 8)


class FakeDevice:
    """Simulated device, see module docstring."""

    def __init__(self, frame_period=0.02, n_points=11):
        self.cond = threading.Condition()
        self.rx = bytearray()
        self.out = bytearray()
        self.streaming = False
        self.stopping = False      # STOP received, flush frame not out yet
        self.exposure_us = 10000
        self.mode = 0
        self.frame_period = frame_period
        self.n_points = n_points
        self.cmd_reg = 0x33        # type byte of the last command received
        self.queued = []           # commands received while streaming
        self.log = []              # (monotonic, name) of executed commands
        self.violations = []
        self.dropped = []
        self.statuses = deque()    # status of the next frames (default NORMAL)
        self.status_always = None  # or: every frame has this status
        self.flush_status = None   # status of the frame flushed by STOP (None: like the others)
        self.last_status = 0       # status of the last frame sent
        self.ignore_until = 0.0
        self.max_exposure_us = 2000000
        self.busy_window = 0.15
        self._flush_transition = False
        self.ignore_window = 0.04
        self.ignored = []          # commands ignored by the auto-mode quirk
        self.ignore_counts = {}    # cmd -> how many of the next such commands to ignore
        self.mute = False
        self.dead = False
        self.reject_sets = False
        self.no_flush = False      # STOP halts at once, no flush frame
        self.next_frame = 0.0
        self._stop = False
        self._rxbuf = bytearray()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    # --- host side
    def feed(self, data):
        with self.cond:
            self.rx += data

    def names(self):
        return [n for _, n in self.log]

    # --- device side
    def send(self, type_code, payload=b""):
        n = 9 + len(payload)
        b = b"\xCC\x81" + n.to_bytes(3, "little") + bytes([type_code]) + payload
        b += bytes([sum(b) & 0xFF]) + b"\r\n"
        self.put(b)

    def put(self, raw):
        with self.cond:
            self.out += raw
            self.cond.notify_all()

    def unsolicited_stop(self):
        self.cmd_reg = 0x04
        self._frame()
        self.streaming = False

    def silent_stop(self):
        self.streaming = False

    def _frame(self, status=None):
        if status is None:
            status = self.status_always
        if status is None:
            status = self.statuses.popleft() if self.statuses else 0
        self.last_status = status
        hdr = struct.pack("<BIHIQ", status, self.exposure_us, bswap(8848), 1234, 5678)
        body = b"".join(struct.pack("<H", (i * 7) & 0xFFFF) for i in range(self.n_points))
        self.send(self.cmd_reg, hdr + body)

    def _hunting(self):
        """Automatic exposure still looking for an exposure: STOP then aborts it"""
        if self.mode != 1 or self.last_status == 0:
            return False
        if self.last_status == 2:
            return self.exposure_us < self.max_exposure_us
        return self.exposure_us > 100

    def _on_command(self, t, cmd, payload):
        if self.mute:
            return
        if t < self.ignore_until or self.ignore_counts.get(cmd, 0) > 0:
            if self.ignore_counts.get(cmd, 0) > 0:
                self.ignore_counts[cmd] -= 1
            self.ignored.append(MT(cmd).name)
            return
        if self.stopping:
            self.dropped.append(MT(cmd).name)
            return
        self.cmd_reg = cmd
        if not self.streaming:
            self._execute(t, cmd, payload)
        elif cmd == 0x04 and (self.no_flush or self._hunting()):
            self.streaming = False
            self.log.append((t, "STOP"))
            if self._hunting():
                self.ignore_until = t + self.busy_window
        else:
            if cmd == 0x04:
                self.stopping = True
            self.queued.append((cmd, payload))

    def _execute(self, t, cmd, payload):
        name = MT(cmd).name
        self.log.append((t, name))
        if cmd == 0x04:
            self.streaming = False
            self.stopping = False
            if self.mode == 1 and self._flush_transition:
                self.ignore_until = t + self.ignore_window
            self._flush_transition = False
        elif cmd == 0x08:
            self.send(0x08, b"Y2-TEST-0001")
        elif cmd == 0x0F:
            self.send(0x0F, struct.pack("<HH", 400, 400 + self.n_points - 1))
        elif cmd == 0x0B:
            self.send(0x0B, bytes([self.mode]))
        elif cmd == 0x0D:
            self.send(0x0D, struct.pack("<I", self.exposure_us))
        elif cmd == 0x14:
            self.send(0x14, struct.pack("<I", self.max_exposure_us))
        elif cmd in (0x0A, 0x0C):
            if self.streaming:
                self.violations.append(name)
            if self.reject_sets:
                self.send(cmd, b"\x01")
                return
            if cmd == 0x0A:
                self.mode = payload[0]
            else:
                self.exposure_us = struct.unpack("<I", payload)[0]
            self.send(cmd, b"\x00")
        elif cmd == 0x33:
            self.streaming = True
            self.next_frame = t + self.frame_period

    def _tick(self, now):
        flushing = any(c == 0x04 for c, _ in self.queued)
        previous = self.last_status
        self._frame(self.flush_status if flushing else None)   # labelled with the last command
        self._flush_transition = flushing and self.last_status != previous
        self.next_frame = now + self.frame_period
        queued, self.queued = self.queued, []
        for cmd, payload in queued:         # answered after the exposure in flight
            self._execute(now, cmd, payload)

    def _run(self):
        while not self._stop:
            with self.cond:
                raw = bytes(self.rx)
                self.rx.clear()
            self._rxbuf += raw
            while len(self._rxbuf) >= 5:
                assert self._rxbuf[:2] == b"\xCC\x01", self._rxbuf
                n = int.from_bytes(self._rxbuf[2:5], "little")
                if len(self._rxbuf) < n:
                    break
                f = bytes(self._rxbuf[:n])
                del self._rxbuf[:n]
                assert sum(f[:-3]) & 0xFF == f[-3] and f[-2:] == b"\r\n"
                self._on_command(time.monotonic(), f[5], f[6:-3])
            now = time.monotonic()
            if self.streaming and not self.mute and now >= self.next_frame:
                self._tick(now)
            time.sleep(0.002)

    def close(self):
        self._stop = True


class FakeSerial:
    devices = {}

    def __init__(self, path, baudrate=9600, timeout=None, write_timeout=None):
        self.dev = FakeSerial.devices[path]
        self.timeout = timeout
        self.closed = False

    @property
    def in_waiting(self):
        return len(self.dev.out)

    def read(self, size=1):
        end = time.monotonic() + (self.timeout or 0)
        with self.dev.cond:
            while not self.dev.out:
                if self.closed or self.dev.dead:
                    raise serial.SerialException("closed/dead")
                rem = end - time.monotonic()
                if rem <= 0:
                    return b""
                self.dev.cond.wait(rem)
            if self.dev.dead:
                raise serial.SerialException("dead")
            data = bytes(self.dev.out[:size])
            del self.dev.out[:size]
            return data

    def write(self, data):
        if self.closed or self.dev.dead:
            raise serial.SerialException("closed/dead")
        self.dev.feed(data)
        return len(data)

    def flush(self):
        pass

    def close(self):
        self.closed = True


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "condition not reached"
        time.sleep(0.005)
    return time.monotonic()


@pytest.fixture
def dev(monkeypatch):
    d = FakeDevice()
    FakeSerial.devices = {"fake": d}
    monkeypatch.setattr(tb, "Serial", FakeSerial)
    monkeypatch.setattr(tb.TorchBearerSpectrometer, "_QUIET_AFTER_STOP", 0.05)
    monkeypatch.setattr(tb.TorchBearerSpectrometer, "_QUIET_BEFORE_GET_DATA", 0.3)
    monkeypatch.setattr(tb.TorchBearerSpectrometer, "_RESPONSE_TIMEOUT", 1.0)
    # Fake frames come every 20 ms, so no floor; and force the pausing path, which is
    # the one used in automatic mode, on the simulated manual device.
    monkeypatch.setattr(tb.TorchBearerSpectrometer, "_MIN_FRAME_PERIOD", 0.0)
    monkeypatch.setattr(tb.TorchBearerSpectrometer, "_AUTO_FRAME_PERIOD", 0.2)
    yield d
    d.close()


@pytest.fixture
def drv(dev):
    s = tb.TorchBearerSpectrometer("fake")
    yield s
    s.cleanup()


class Streamer:
    """Runs stream_data in a thread, records frames."""

    def __init__(self, drv, on_frame=None):
        self.drv = drv
        self.frames = []     # (t, exposure_ms, status)
        self.keep = True
        self.error = None
        self.on_frame = on_frame
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _cb(self, spectrum, ok):
        self.frames.append((time.monotonic(), spectrum.time, spectrum.status))
        if self.on_frame:
            self.on_frame(self, spectrum)
        return self.keep

    def _run(self):
        try:
            self.drv.stream_data(self._cb)
        except BaseException as ex:  # pylint: disable=broad-except
            self.error = ex

    def wait_frames(self, n, timeout=8.0):
        end = time.monotonic() + timeout
        while len(self.frames) < n:
            assert time.monotonic() < end, f"only {len(self.frames)} frames (error={self.error!r})"
            time.sleep(0.005)

    def stop(self, timeout=5.0):
        self.keep = False
        self.thread.join(timeout)
        assert not self.thread.is_alive()


# ---------------------------------------------------------------------------

def test_init_state(drv, dev):
    assert drv.device_id == "Y2-TEST-0001"
    assert drv.wavelength_range == range(400, 410)
    assert dev.dropped == []
    assert {p['name'] for p in drv.properties_list()} == {"exposure_mode", "exposure_time"}
    assert drv.properties() == {"exposure_mode": ExposureMode.MANUAL, "exposure_time": 10000}
    assert dev.names() == ["STOP", "GET_EXPOSURE_MODE", "GET_EXPOSURE_VALUE", "GET_RANGE",
                           "GET_DEVICE_ID"] or "SET_EXPOSURE_VALUE" not in dev.names()


def test_extract_frames_split_and_garbage(drv):
    def mk(t, p=b""):
        n = 9 + len(p)
        b = b"\xCC\x81" + n.to_bytes(3, "little") + bytes([t]) + p
        return b + bytes([sum(b) & 0xFF]) + b"\r\n"
    good1, good2 = mk(0x0B, b"\x01"), mk(0x0D, b"\x10\x27\x00\x00")
    bad_ck = bytearray(mk(0x0B, b"\x00")); bad_ck[-3] ^= 0xFF
    false_header = b"\xCC\x81\x19\x00\x00"      # claims 25 bytes, covers the next real frames
    stream = (b"junk\xCC" + bytes(bad_ck) + b"\x00\xCC\x81\x02\x00\x00" + false_header + good1
              + good2 + b"\xFF" + good1 + b"\xCC")
    buf = bytearray()
    out = []
    for i in range(0, len(stream), 3):          # feed in 3-byte chunks
        buf += stream[i:i + 3]
        out += drv._extract_frames(buf)
    assert out == [(0x0B, b"\x01"), (0x0D, b"\x10\x27\x00\x00"), (0x0B, b"\x01")]
    assert bytes(buf) == b"\xCC"                 # possible start of next header is kept


def test_stream_and_stop(drv, dev):
    s = Streamer(drv)
    s.wait_frames(5)
    s.stop()
    assert s.error is None
    assert dev.names()[-1] == "STOP" and not dev.streaming
    assert dev.dropped == [] and dev.violations == []
    assert all(f[2].name == "NORMAL" for f in s.frames)


def test_midstream_set_does_not_block_and_is_applied_once(drv, dev):
    s = Streamer(drv)
    s.wait_frames(3)
    base = len(dev.names())
    t0 = time.monotonic()
    drv.property_set('exposure_time', 20000)
    took = time.monotonic() - t0
    assert took < 0.05, took          # the old behaviour blocked for STOP + quiet + restart
    t_applied = wait_for(lambda: dev.exposure_us == 20000)
    n = len(s.frames)
    s.wait_frames(n + 3)              # stream resumed
    exposures = [f[1] for f in s.frames]
    s.stop()
    assert s.error is None
    assert dev.names()[base:base + 3] == ["STOP", "SET_EXPOSURE_VALUE", "GET_DATA"]
    assert dev.violations == [] and dev.dropped == []
    assert exposures == sorted(exposures) and exposures[-1] == 20.0
    assert all(f[1] == 20.0 for f in s.frames if f[0] > t_applied + 0.01)


def test_many_changes_midstream_cost_one_pause(drv, dev):
    s = Streamer(drv)
    s.wait_frames(3)
    base = len(dev.names())
    drv.properties_set_many({"exposure_mode": ExposureMode.AUTOMATIC, "exposure_time": 15000})
    drv.property_set('exposure_time', 16000)
    drv.property_set('exposure_time', 17000)
    wait_for(lambda: dev.exposure_us == 17000 and dev.mode == 1)
    n = len(s.frames)
    s.wait_frames(n + 3)
    s.stop()
    assert dev.names()[base:base + 4] == ["STOP", "SET_EXPOSURE_VALUE", "SET_EXPOSURE_MODE",
                                          "GET_DATA"], dev.names()[base:]
    assert dev.names()[base:].count("STOP") == 1 + (1 if dev.names()[-1] == "STOP" else 0)
    assert dev.violations == [] and dev.dropped == []


def test_continuous_changes_are_not_starved(drv, dev):
    s = Streamer(drv)
    s.wait_frames(2)
    for i in range(80):                       # a slider being dragged for 1.6 s
        drv.property_set('exposure_time', 10001 + i)
        time.sleep(0.02)
    assert dev.exposure_us != 10000           # applied before the dragging stopped
    wait_for(lambda: dev.exposure_us == drv.property_get('exposure_time'))
    n = len(s.frames)
    s.wait_frames(n + 2)
    s.stop()
    assert dev.violations == [] and dev.dropped == [] and s.error is None


def test_changes_just_before_stream_end_are_flushed(drv, dev):
    s = Streamer(drv)
    s.wait_frames(2)
    drv.property_set('exposure_time', 22000)
    s.stop()
    assert dev.exposure_us == 22000 and not dev.streaming
    assert dev.names()[-2:] == ["STOP", "SET_EXPOSURE_VALUE"]
    assert dev.violations == []


def test_stale_frames_dropped_on_change(drv, dev):
    s = Streamer(drv, on_frame=lambda st, sp: time.sleep(0.08))   # slow consumer, queue fills
    s.wait_frames(3)
    drv.property_set('exposure_time', 20000)
    t_applied = wait_for(lambda: dev.exposure_us == 20000)
    n = len(s.frames)
    s.wait_frames(n + 2)
    s.stop()
    late = [f for f in s.frames if f[0] > t_applied]
    assert late and all(f[1] == 20.0 for f in late), [f[1] for f in late]


def test_property_change_while_idle_is_immediate(drv, dev):
    t0 = time.monotonic()
    drv.property_set("exposure_time", 30000)
    assert dev.exposure_us == 30000            # applied before the call returned
    assert time.monotonic() - t0 < 0.5
    assert dev.names().count("STOP") == 1      # only the one from init
    s = Streamer(drv)
    s.wait_frames(2)
    s.stop()
    assert dev.violations == [] and dev.dropped == []


def test_rejected_set_when_idle_raises(drv, dev):
    dev.reject_sets = True
    with pytest.raises(tb.SettingError, match="exposure_time"):
        drv.property_set('exposure_time', 40000)


def test_rejected_set_midstream_is_logged(drv, dev, caplog):
    s = Streamer(drv)
    s.wait_frames(2)
    dev.reject_sets = True
    with caplog.at_level(logging.WARNING):
        drv.property_set('exposure_time', 40000)  # must not raise
        wait_for(lambda: "Failed to set exposure_time" in caplog.text)
    dev.reject_sets = False
    n = len(s.frames)
    s.wait_frames(n + 3)                          # stream came back
    s.stop()
    assert s.error is None and dev.dropped == []


def test_mode_change_pauses_even_in_manual_mode(drv, dev, monkeypatch):
    s = Streamer(drv)
    s.wait_frames(2)
    base = len(dev.names())
    drv.property_set('exposure_mode', ExposureMode.AUTOMATIC)
    wait_for(lambda: dev.mode == 1)
    n = len(s.frames)
    s.wait_frames(n + 2)
    s.stop()
    assert dev.names()[base:base + 3] == ["STOP", "SET_EXPOSURE_MODE", "GET_DATA"]
    assert drv._device_auto and dev.violations == []


def test_auto_mode_pauses_for_settings(auto_drv, dev, monkeypatch):
    s = Streamer(auto_drv)
    s.wait_frames(2)
    base = len(dev.names())
    auto_drv.property_set('exposure_time', 20000)
    wait_for(lambda: dev.exposure_us == 20000)
    n = len(s.frames)
    s.wait_frames(n + 2)
    s.stop()
    assert dev.names()[base:base + 3] == ["STOP", "SET_EXPOSURE_VALUE", "GET_DATA"]
    assert dev.violations == [] and dev.ignored == [] and dev.dropped == []


def test_frame_period_floor_keeps_flush_wait_realistic(dev, monkeypatch):
    # Real device: ~0.48 s per frame with a 12.8 ms exposure. Derived from the
    # exposure alone the flush wait would be 0.53 s: too tight.
    monkeypatch.setattr(tb.TorchBearerSpectrometer, "_MIN_FRAME_PERIOD", 0.6)
    dev.frame_period = 0.55
    dev.exposure_us = 12800
    d = tb.TorchBearerSpectrometer("fake")
    assert d._ack_timeout() > 1.0
    s = Streamer(d)
    s.wait_frames(2, timeout=10)
    s.stop()
    assert d._flushed_clean                    # the flush frame (0.55 s) was waited for
    assert dev.dropped == [] and s.error is None
    d.cleanup()


def test_mode_change_midstream(drv, dev):
    s = Streamer(drv)
    s.wait_frames(2)
    drv.property_set('exposure_mode', ExposureMode.AUTOMATIC)
    wait_for(lambda: dev.mode == 1)
    n = len(s.frames)
    s.wait_frames(n + 2)
    s.stop()
    assert dev.violations == [] and dev.dropped == []


def test_concurrent_setters_leave_device_consistent(drv, dev):
    props = drv._props
    import random
    for prop in ('exposure_time', 'exposure_mode'):
        orig = props._property_config[prop]['on_change']
        def slow(value, orig=orig):
            time.sleep(random.uniform(0, 0.03))   # widen the store -> push window
            orig(value)
        props.configure(prop, on_change=slow)
    s = Streamer(drv)
    s.wait_frames(2)
    errors = []
    barrier = threading.Barrier(6)

    def worker(k, rnd):
        try:
            barrier.wait(10)
            drv.property_set("exposure_time", 10000 + 1000 * (rnd * 10 + k))
        except BaseException as ex:  # pylint: disable=broad-except
            errors.append(ex)

    for rnd in range(4):
        threads = [threading.Thread(target=worker, args=(k, rnd)) for k in range(6)]
        for t in threads: t.start()
        for t in threads: t.join(30)
        assert not errors, errors
        assert all(not t.is_alive() for t in threads)
        wait_for(lambda: dev.exposure_us == drv.property_get('exposure_time'))

    drv.property_set("exposure_mode", ExposureMode.AUTOMATIC)
    wait_for(lambda: dev.mode == 1)
    n = len(s.frames)
    s.wait_frames(n + 3)
    s.stop()
    assert s.error is None
    assert dev.violations == [] and dev.dropped == []


def test_two_instances_do_not_share_callbacks(dev, monkeypatch):
    dev2 = FakeDevice(); dev2.exposure_us = 7000
    FakeSerial.devices["fake2"] = dev2
    d1 = tb.TorchBearerSpectrometer("fake")
    before = dev.names()
    d2 = tb.TorchBearerSpectrometer("fake2")          # building its properties must not touch dev
    assert dev.names() == before and d2.property_get('exposure_time') == 7000
    d2.property_set('exposure_time', 8000)
    assert dev2.exposure_us == 8000 and dev.exposure_us == 10000
    d1.property_set('exposure_time', 11000)
    assert dev.exposure_us == 11000 and dev2.exposure_us == 8000
    d1.cleanup()
    dev3 = FakeDevice(); FakeSerial.devices["fake3"] = dev3
    d3 = tb.TorchBearerSpectrometer("fake3")          # reconnecting after cleanup works
    assert d3.property_get('exposure_time') == 10000
    d3.cleanup(); d2.cleanup(); dev2.close(); dev3.close()


def test_cleanup_from_other_thread_ends_stream(drv, dev):
    s = Streamer(drv)
    s.wait_frames(2)
    t0 = time.monotonic()
    drv.cleanup()
    s.thread.join(3)
    assert not s.thread.is_alive() and s.error is None
    assert time.monotonic() - t0 < 2
    assert dev.names()[-1] == "STOP"
    assert not drv._reader.is_alive() and drv.port.closed
    with pytest.raises(ValueError):
        _ = drv.device_id
    with pytest.raises(ValueError):
        drv.property_set('exposure_time', 12345)
    drv.cleanup()   # idempotent


def test_cleanup_from_callback(drv, dev):
    s = Streamer(drv, on_frame=lambda st, sp: st.drv.cleanup())
    s.thread.join(3)
    assert not s.thread.is_alive() and s.error is None


def test_setter_from_callback_does_not_deadlock(drv, dev):
    fired = []

    def on_frame(st, sp):
        if len(st.frames) == 2 and not fired:
            fired.append(1)
            st.drv.property_set('exposure_time', 25000)

    s = Streamer(drv, on_frame=on_frame)
    s.wait_frames(2)
    wait_for(lambda: dev.exposure_us == 25000)
    n = len(s.frames)
    s.wait_frames(n + 3)
    s.stop()
    assert s.error is None and s.frames[-1][1] == 25.0
    assert dev.violations == [] and dev.dropped == []


def test_garbage_in_stream(drv, dev):
    s = Streamer(drv)
    s.wait_frames(2)
    dev.put(b"\x00\xCC\xCC\x81\x03\x00\x00junk" + b"\xCC\x81\x20\x00\x00\x33" + b"\x00" * 5)
    n = len(s.frames)
    s.wait_frames(n + 5)
    s.stop()
    assert s.error is None


def test_stop_waits_for_flush_frame_so_nothing_is_lost(drv, dev):
    s = Streamer(drv)
    s.wait_frames(2)
    s.stop()                                 # STOP, then waits for the flush frame
    s2 = Streamer(drv)                       # GET_DATA right away must not be lost
    s2.wait_frames(3)
    s2.stop()
    assert dev.dropped == [] and s2.error is None


def test_no_flush_frame_falls_back_to_settling_time(drv, dev, monkeypatch):
    dev.no_flush = True                      # like a STOP that never gets its labelled frame
    monkeypatch.setattr(drv, "_ack_timeout", lambda: 0.2)
    s = Streamer(drv)
    s.wait_frames(2)
    t0 = time.monotonic()
    s.stop()
    assert time.monotonic() - t0 < 1.5       # gave up waiting, did not hang
    s2 = Streamer(drv)
    s2.wait_frames(3)
    s2.stop()
    assert s2.error is None and not dev.streaming


def test_midstream_get_is_answered_and_labelled_spectra_are_data(drv, dev):
    s = Streamer(drv)
    s.wait_frames(3)
    n = len(s.frames)
    with drv._cmd_lock:
        reply = drv._request(MT.GET_EXPOSURE_MODE)   # device labels the next spectrum with this type
    assert reply["exposure_mode"] == tb.TBExposureMode.MANUAL
    s.wait_frames(n + 4)
    s.stop()
    assert s.error is None and dev.dropped == [] and dev.violations == []
    assert dev.names().count("GET_DATA") == 1        # stream was never interrupted


@pytest.fixture
def auto_drv(dev):
    dev.mode = 1
    s = tb.TorchBearerSpectrometer("fake")
    assert s.property_get('exposure_mode') == ExposureMode.AUTOMATIC
    yield s
    s.cleanup()


def test_auto_clean_stop_needs_no_settling(auto_drv, dev, monkeypatch):
    monkeypatch.setattr(tb.TorchBearerSpectrometer, "_QUIET_AFTER_STOP", 1.5)
    monkeypatch.setattr(tb.TorchBearerSpectrometer, "_QUIET_BEFORE_GET_DATA", 1.5)
    s = Streamer(auto_drv)
    s.wait_frames(2)
    s.stop()                                  # NORMAL frames, NORMAL flush frame
    t0 = time.monotonic()
    s2 = Streamer(auto_drv)
    s2.wait_frames(2)
    assert time.monotonic() - t0 < 1.0        # restarted at once, not after 1.5 s
    s2.stop()
    assert dev.dropped == [] and dev.ignored == []


def test_auto_stop_while_hunting_does_not_wait_but_settles(auto_drv, dev, monkeypatch):
    dev.status_always = 1                     # OVER, exposure far from the minimum: still hunting
    dev.busy_window = 0.3                     # device deaf for a while, no flush frame
    monkeypatch.setattr(auto_drv, "_ack_timeout", lambda: 3.0)
    s = Streamer(auto_drv)
    s.wait_frames(2)
    t0 = time.monotonic()
    s.stop()
    assert time.monotonic() - t0 < 1.0        # did not sit out the 3 s for a frame that never comes
    dev.status_always = None
    s2 = Streamer(auto_drv)                   # the next command must not hit the deaf window
    s2.wait_frames(3)
    s2.stop()
    assert dev.dropped == [] and dev.ignored == [] and s2.error is None


def test_auto_steady_bad_status_flush_is_clean(auto_drv, dev, monkeypatch):
    dev.status_always = 2                     # as captured: under-exposed at the cap, flush frame comes
    dev.exposure_us = dev.max_exposure_us
    monkeypatch.setattr(tb.TorchBearerSpectrometer, "_QUIET_AFTER_STOP", 1.5)
    monkeypatch.setattr(tb.TorchBearerSpectrometer, "_QUIET_BEFORE_GET_DATA", 1.5)
    s = Streamer(auto_drv)
    s.wait_frames(2)
    s.stop()
    t0 = time.monotonic()
    s2 = Streamer(auto_drv)
    s2.wait_frames(2)
    assert time.monotonic() - t0 < 1.0        # same status in and out: no settling
    s2.stop()
    assert dev.dropped == [] and dev.ignored == []


def test_auto_frame_period_covers_observed_gaps(auto_drv, monkeypatch):
    assert AUTO_FRAME_PERIOD_DEFAULT >= 3.07          # frames were seen 3.07 s apart while hunting
    monkeypatch.setattr(tb.TorchBearerSpectrometer, "_AUTO_FRAME_PERIOD", AUTO_FRAME_PERIOD_DEFAULT)
    assert auto_drv._frame_period() >= 3.07
    assert auto_drv._ack_timeout() > 2.1              # the flush frame took 2.02 s at the cap


def test_settings_order_follows_target_mode(auto_drv, dev):
    s = Streamer(auto_drv)
    s.wait_frames(2)
    base = len(dev.names())
    auto_drv.properties_set_many({"exposure_mode": ExposureMode.MANUAL, "exposure_time": 15000})
    wait_for(lambda: dev.exposure_us == 15000 and dev.mode == 0)
    assert [n for n in dev.names()[base:] if n.startswith("SET")] == [
        "SET_EXPOSURE_MODE", "SET_EXPOSURE_VALUE"]            # manual: mode first
    n = len(s.frames)
    s.wait_frames(n + 2)
    auto_drv.properties_set_many({"exposure_mode": ExposureMode.AUTOMATIC, "exposure_time": 16000})
    wait_for(lambda: dev.mode == 1 and dev.exposure_us == 16000)
    assert [n for n in dev.names()[base:] if n.startswith("SET")][-2:] == [
        "SET_EXPOSURE_VALUE", "SET_EXPOSURE_MODE"]            # automatic: exposure first
    n = len(s.frames)
    s.wait_frames(n + 2)
    s.stop()
    assert dev.dropped == [] and dev.ignored == [] and s.error is None


def test_auto_bad_flush_frame_next_command_is_not_rushed(auto_drv, dev):
    dev.flush_status = 1                      # frames NORMAL, but the flush frame isn't
    s = Streamer(auto_drv)
    s.wait_frames(2)
    auto_drv.property_set('exposure_time', 20000)
    wait_for(lambda: dev.exposure_us == 20000)
    n = len(s.frames)
    s.wait_frames(n + 2)
    s.stop()
    assert dev.ignored == [] and dev.dropped == [] and s.error is None


def test_ignored_set_is_repeated(drv, dev, monkeypatch):
    monkeypatch.setattr(drv, "_setting_timeout", lambda: 0.3)
    dev.ignore_counts[0x0C] = 1
    drv.property_set('exposure_time', 12000)
    assert dev.exposure_us == 12000 and dev.ignored == ["SET_EXPOSURE_VALUE"]


def test_ignored_set_gives_up(drv, dev, monkeypatch):
    monkeypatch.setattr(drv, "_setting_timeout", lambda: 0.2)
    dev.ignore_counts[0x0C] = 99
    with pytest.raises(tb.SettingError, match="exposure_time"):
        drv.property_set('exposure_time', 12000)
    assert len(dev.ignored) == 3


def test_ignored_get_data_is_restarted_quickly(drv, dev, monkeypatch):
    monkeypatch.setattr(drv, "_start_timeout", lambda: 0.3)
    monkeypatch.setattr(drv, "_ack_timeout", lambda: 0.2)
    dev.ignore_counts[0x33] = 1
    s = Streamer(drv)
    s.wait_frames(3, timeout=1.8)             # the 2 s stall timeout would be too slow
    s.stop()
    assert dev.ignored == ["GET_DATA"] and s.error is None


def test_unsolicited_stop_restarts_stream(drv, dev):
    s = Streamer(drv)
    s.wait_frames(2)
    dev.unsolicited_stop()
    n = len(s.frames)
    s.wait_frames(n + 3, timeout=8)
    s.stop()
    assert s.error is None and dev.dropped == []
    assert dev.names().count("GET_DATA") == 2


def test_silent_stall_recovers(drv, dev, monkeypatch):
    monkeypatch.setattr(drv, "_stall_timeout", lambda: 0.3)
    s = Streamer(drv)
    s.wait_frames(2)
    dev.silent_stop()
    n = len(s.frames)
    s.wait_frames(n + 3, timeout=8)
    s.stop()
    assert s.error is None and dev.names().count("GET_DATA") == 2


def test_dead_device_stall_gives_up(drv, dev, monkeypatch):
    monkeypatch.setattr(drv, "_stall_timeout", lambda: 0.2)
    monkeypatch.setattr(drv, "_ack_timeout", lambda: 0.1)
    s = Streamer(drv)
    s.wait_frames(2)
    dev.mute = True
    s.thread.join(20)
    assert not s.thread.is_alive()
    assert isinstance(s.error, CaptureError)


def test_init_timeout_closes_port(monkeypatch):
    d = FakeDevice(); d.mute = True
    FakeSerial.devices = {"fake": d}
    monkeypatch.setattr(tb, "Serial", FakeSerial)
    monkeypatch.setattr(tb.TorchBearerSpectrometer, "_QUIET_AFTER_STOP", 0.05)
    monkeypatch.setattr(tb.TorchBearerSpectrometer, "_RESPONSE_TIMEOUT", 0.3)
    created = []
    orig = FakeSerial.__init__
    def spy(self, *a, **k):
        orig(self, *a, **k); created.append(self)
    monkeypatch.setattr(FakeSerial, "__init__", spy)
    t0 = time.monotonic()
    with pytest.raises(ValueError, match="Couldn't init torchbearer.*response"):
        tb.TorchBearerSpectrometer("fake")
    assert time.monotonic() - t0 < 2
    assert created[0].closed
    time.sleep(0.2)
    assert not any(t.name == "torchbearer-reader" and t.is_alive() for t in threading.enumerate())
    d.close()


def test_port_failure_mid_stream(drv, dev):
    s = Streamer(drv)
    s.wait_frames(2)
    dev.dead = True
    with dev.cond:
        dev.cond.notify_all()
    s.thread.join(5)
    assert not s.thread.is_alive()
    assert isinstance(s.error, CaptureError)


def test_second_stream_rejected(drv, dev):
    s = Streamer(drv)
    s.wait_frames(1)
    with pytest.raises(CaptureError):
        drv.stream_data(lambda *_: False)
    s.stop()


def test_slow_consumer_bounded(monkeypatch, dev):
    monkeypatch.setattr(tb.TorchBearerSpectrometer, "_MAX_QUEUED_FRAMES", 4)
    d = tb.TorchBearerSpectrometer("fake")
    dev.frame_period = 0.002
    seen = []
    def slow(sp, ok):
        seen.append(1)
        time.sleep(0.05)
        return len(seen) < 5
    d.stream_data(slow)
    assert len(d._frames) <= 4 and d._dropped_frames > 0
    d.cleanup()


def test_callback_exception_propagates_and_stops_device(drv, dev):
    def boom(sp, ok):
        raise RuntimeError("boom")
    with pytest.raises(CaptureError, match="boom"):
        drv.stream_data(boom)
    assert not dev.streaming and dev.names()[-1] == "STOP"
    s = Streamer(drv)          # and it can stream again
    s.wait_frames(2)
    s.stop()
    assert dev.dropped == []
