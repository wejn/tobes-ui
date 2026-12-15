"""Tests for signal handling and Tk GUI shutdown wiring in tobes_ui.main."""

import os
import signal
import threading
import time

import pytest

from tobes_ui.main import (
    _install_signal_handlers,
    _run_tk_gui,
    _shutdown_signal_handler,
)

# pylint: disable=missing-function-docstring,missing-class-docstring,too-few-public-methods


def test_shutdown_signal_unwinds_held_locks_before_cleanup():
    """SIGINT/SIGTERM must unwind the stack so locks are released before cleanup."""
    lock = threading.Lock()
    cleaned_up = []

    def cleanup():
        # Previously, calling cleanup() inside the signal handler deadlocked here
        # whenever the main thread held a non-reentrant lock (e.g. _cond).
        acquired = lock.acquire(timeout=0.5)  # pylint: disable=consider-using-with
        assert acquired, "cleanup deadlocked on a lock held when the signal arrived"
        try:
            cleaned_up.append(True)
        finally:
            lock.release()

    prev_sigint = signal.getsignal(signal.SIGINT)
    prev_sigterm = signal.getsignal(signal.SIGTERM)
    prev_sigusr1 = signal.getsignal(signal.SIGUSR1) if hasattr(signal, 'SIGUSR1') else None
    try:
        _install_signal_handlers()
        assert signal.getsignal(signal.SIGINT) is _shutdown_signal_handler
        assert signal.getsignal(signal.SIGTERM) is _shutdown_signal_handler

        with pytest.raises(SystemExit) as exc_info:
            with lock:
                os.kill(os.getpid(), signal.SIGTERM)
        assert exc_info.value.code == 0

        # Lock has unwound cleanly; simulated atexit cleanup completes immediately.
        t0 = time.monotonic()
        cleanup()
        assert time.monotonic() - t0 < 0.2
        assert cleaned_up == [True]
    finally:
        signal.signal(signal.SIGINT, prev_sigint)
        signal.signal(signal.SIGTERM, prev_sigterm)
        if prev_sigusr1 is not None:
            signal.signal(signal.SIGUSR1, prev_sigusr1)


def test_run_tk_gui_closes_gui_on_signal_exit():
    """_run_tk_gui must run gui.close() even when mainloop exits via SystemExit."""
    closed = []

    class _FakeRoot:
        def mainloop(self):
            _shutdown_signal_handler(signal.SIGINT, None)

    class _FakeGUI:
        def close(self):
            closed.append(True)

    with pytest.raises(SystemExit) as exc_info:
        _run_tk_gui(_FakeRoot(), _FakeGUI())
    assert exc_info.value.code == 0
    assert closed == [True]


def test_run_tk_gui_closes_gui_on_normal_exit():
    """_run_tk_gui also calls gui.close() on normal mainloop return."""
    closed = []

    class _FakeRoot:
        def mainloop(self):
            return None

    class _FakeGUI:
        def close(self):
            closed.append(True)

    _run_tk_gui(_FakeRoot(), _FakeGUI())
    assert closed == [True]
