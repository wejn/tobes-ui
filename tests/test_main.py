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


def test_run_tk_gui_unregisters_meter_cleanup_from_atexit(monkeypatch):
    """Once _run_tk_gui takes ownership, atexit must no longer hold meter.cleanup."""
    registered = []
    closed = []

    class _FakeMeter:
        def __init__(self):
            self.cleanup_calls = 0

        def cleanup(self):
            self.cleanup_calls += 1

    class _FakeRoot:
        def mainloop(self):
            # Must already be unregistered before mainloop runs
            assert not registered

    class _FakeGUI:
        def close(self):
            closed.append(True)

    meter = _FakeMeter()
    registered.append(meter.cleanup)
    monkeypatch.setattr(
        'tobes_ui.main.atexit.unregister',
        lambda fn: registered[:] and [registered.remove(x) for x in list(registered) if x == fn],
    )

    _run_tk_gui(_FakeRoot(), _FakeGUI(), meter=meter)
    assert not registered
    assert closed == [True]
    assert meter.cleanup_calls == 0


def _setup_main_atexit_case(monkeypatch, argv, *, plot_gui_exc=None):
    """Stub main() dependencies to observe atexit register/unregister handoff."""
    import tobes_ui.main as main_mod  # pylint: disable=import-outside-toplevel

    class _FakeMeter:
        def __init__(self):
            self.cleanup_calls = 0

        def properties_list(self):
            return []

        def stream_data(self, _cb):
            return None

        def supports_wavelength_calibration(self):
            return True

        def cleanup(self):
            self.cleanup_calls += 1

    class _DummyRoot:
        def mainloop(self):
            return None

    class _DummyGui:
        def __init__(self, *_a, **_kw):
            if plot_gui_exc is not None:
                raise plot_gui_exc

        def start(self):
            return None

        def close(self):
            gui_closed.append(True)

    meter = _FakeMeter()
    atexit_cbs = []
    gui_closed = []

    monkeypatch.setattr(main_mod, 'configure_logging', lambda *_a: None)
    monkeypatch.setattr(main_mod, '_install_signal_handlers', lambda: None)
    monkeypatch.setattr(main_mod, '_init_meter', lambda *_a: None)
    monkeypatch.setattr(main_mod.matplotlib, 'use', lambda *_a: None)
    monkeypatch.setattr(main_mod, 'parse_args', lambda: argv)
    monkeypatch.setattr(main_mod.Spectrometer, 'create', lambda _dev: meter)
    monkeypatch.setattr(main_mod.atexit, 'register', atexit_cbs.append)
    monkeypatch.setattr(
        main_mod.atexit,
        'unregister',
        lambda fn: [atexit_cbs.remove(x) for x in list(atexit_cbs) if x == fn],
    )
    monkeypatch.setattr(main_mod.tk, 'Tk', _DummyRoot)
    monkeypatch.setattr(main_mod, 'PlotGUI', _DummyGui)
    monkeypatch.setattr(main_mod, 'WavelengthCalibrationGUI', _DummyGui)
    return main_mod, meter, atexit_cbs, gui_closed


def test_main_atexit_preserved_on_early_exit_and_handed_off_to_tk_gui(monkeypatch):
    """Early exits keep atexit meter.cleanup; Tk GUI modes hand ownership off."""
    from types import SimpleNamespace  # pylint: disable=import-outside-toplevel
    import tobes_ui.main as main_mod  # pylint: disable=import-outside-toplevel
    from tobes_ui.logger import LogLevel  # pylint: disable=import-outside-toplevel
    from tobes_ui.types import GraphType  # pylint: disable=import-outside-toplevel

    def _base_args(**overrides):
        defaults = {
            'log_level': LogLevel.WARN,
            'log_file': None,
            'backends': False,
            'loaders': False,
            'input_device': 'fake:x',
            'exposure': 'auto',
            'set_property': [],
            'properties': False,
            'data': None,
            'no_refresh': False,
            'oneshot': False,
            'quick_graph': False,
            'graph_type': GraphType.LINE,
            'file_template': None,
            'history_size': 10,
            'mode': main_mod.ToolMode.PLOT,
        }
        defaults.update(overrides)
        return SimpleNamespace(**defaults)

    # 1. CLI --properties exits early: atexit retains meter.cleanup
    mod, meter, atexit_cbs, _closed = _setup_main_atexit_case(
        monkeypatch, _base_args(properties=True)
    )
    with pytest.raises(SystemExit) as exc_info:
        mod.main()
    assert exc_info.value.code == 0
    assert atexit_cbs == [meter.cleanup]

    # 2. Error constructing PlotGUI before _run_tk_gui: atexit retains meter.cleanup
    mod, meter, atexit_cbs, _closed = _setup_main_atexit_case(
        monkeypatch,
        _base_args(mode=main_mod.ToolMode.PLOT),
        plot_gui_exc=RuntimeError('tk init failed'),
    )
    with pytest.raises(RuntimeError, match='tk init failed'):
        mod.main()
    assert atexit_cbs == [meter.cleanup]

    # 3. Normal ToolMode.PLOT: _run_tk_gui unregisters atexit and closes GUI
    mod, meter, atexit_cbs, gui_closed = _setup_main_atexit_case(
        monkeypatch, _base_args(mode=main_mod.ToolMode.PLOT)
    )
    mod.main()
    assert not atexit_cbs
    assert gui_closed == [True]

    # 4. Normal ToolMode.WLC: _run_tk_gui unregisters atexit and closes GUI
    mod, meter, atexit_cbs, gui_closed = _setup_main_atexit_case(
        monkeypatch, _base_args(mode=main_mod.ToolMode.WLC)
    )
    mod.main()
    assert not atexit_cbs
    assert gui_closed == [True]


def test_main_wlc_requires_input_device(monkeypatch, capsys):
    """-m wlc without input_device must exit cleanly with an error instead of AttributeError."""
    from types import SimpleNamespace  # pylint: disable=import-outside-toplevel
    import tobes_ui.main as main_mod  # pylint: disable=import-outside-toplevel
    from tobes_ui.logger import LogLevel  # pylint: disable=import-outside-toplevel
    from tobes_ui.types import GraphType  # pylint: disable=import-outside-toplevel

    argv = SimpleNamespace(
        log_level=LogLevel.WARN,
        log_file=None,
        backends=False,
        loaders=False,
        input_device=None,
        exposure='auto',
        set_property=[],
        properties=False,
        data=None,
        no_refresh=False,
        oneshot=False,
        quick_graph=False,
        graph_type=GraphType.LINE,
        file_template=None,
        history_size=10,
        mode=main_mod.ToolMode.WLC,
    )
    mod, _meter, _atexit_cbs, _gui_closed = _setup_main_atexit_case(monkeypatch, argv)

    def _unexpected(*_a, **_kw):
        raise AssertionError("should not initialize spectrometer or Tk GUI without input_device")

    monkeypatch.setattr(mod.Spectrometer, 'create', _unexpected)
    monkeypatch.setattr(mod.tk, 'Tk', _unexpected)
    monkeypatch.setattr(mod, 'WavelengthCalibrationGUI', _unexpected)

    with pytest.raises(SystemExit) as exc_info:
        mod.main()

    assert exc_info.value.code == 1
    out = capsys.readouterr().out
    assert 'Wavelength calibration requires an input device' in out


def test_tool_mode_str_closes_parentheses():
    from tobes_ui.main import ToolMode  # pylint: disable=import-outside-toplevel

    assert str(ToolMode.PLOT) == 'plot (Plot spectrum)'
    assert str(ToolMode.WLC) == 'wlc (Wavelength Calibration)'


def test_main_uses_persisted_log_level_unless_cli_overrides(monkeypatch, tmp_path):
    """main() honors persisted AppSettings.log_level and lets CLI -l override it."""
    from types import SimpleNamespace  # pylint: disable=import-outside-toplevel
    import tobes_ui.main as main_mod  # pylint: disable=import-outside-toplevel
    from tobes_ui.app_settings import AppSettings, AppSettingsStore  # pylint: disable=import-outside-toplevel
    from tobes_ui.logger import LogLevel  # pylint: disable=import-outside-toplevel
    from tobes_ui.types import GraphType  # pylint: disable=import-outside-toplevel

    cfg_path = tmp_path / 'settings.json'
    AppSettingsStore(cfg_path).save(AppSettings(log_level='debug'))
    configured = []
    gui_kwargs = []

    class _DummyRoot:
        def mainloop(self):
            return None

    class _DummyGui:
        def __init__(self, *_a, **kw):
            gui_kwargs.append(kw)

        def start(self):
            return None

        def close(self):
            return None

    def _make_args(cli_log_level):
        return SimpleNamespace(
            log_level=cli_log_level,
            log_file=None,
            backends=False,
            loaders=False,
            input_device=None,
            exposure='auto',
            set_property=[],
            properties=False,
            data=None,
            no_refresh=False,
            oneshot=False,
            quick_graph=False,
            graph_type=GraphType.LINE,
            file_template=None,
            history_size=None,
            mode=main_mod.ToolMode.PLOT,
        )

    monkeypatch.setattr(main_mod, 'AppSettingsStore', lambda: AppSettingsStore(cfg_path))
    monkeypatch.setattr(main_mod, 'configure_logging', lambda lvl, lf: configured.append((lvl, lf)))
    monkeypatch.setattr(main_mod, '_install_signal_handlers', lambda: None)
    monkeypatch.setattr(main_mod.matplotlib, 'use', lambda *_a: None)
    monkeypatch.setattr(main_mod.tk, 'Tk', _DummyRoot)
    monkeypatch.setattr(main_mod, 'PlotGUI', _DummyGui)

    # 1. No -l flag -> persisted Debug level used and log_level=None forwarded to PlotGUI
    monkeypatch.setattr(main_mod, 'parse_args', lambda: _make_args(None))
    main_mod.main()
    assert configured[-1] == (LogLevel.DEBUG, None)
    assert gui_kwargs[-1]['log_level'] is None

    # 2. Explicit -l ERROR -> CLI overrides persisted Debug setting
    monkeypatch.setattr(main_mod, 'parse_args', lambda: _make_args(LogLevel.ERROR))
    main_mod.main()
    assert configured[-1] == (LogLevel.ERROR, None)
    assert gui_kwargs[-1]['log_level'] is LogLevel.ERROR


def test_parse_args_and_main_graph_type_override(monkeypatch):
    """CLI -t/-q override initial_graph_type setting; omitting them passes None."""
    import sys  # pylint: disable=import-outside-toplevel
    import tobes_ui.main as main_mod  # pylint: disable=import-outside-toplevel
    from tobes_ui.types import GraphType  # pylint: disable=import-outside-toplevel

    monkeypatch.setattr(sys, 'argv', ['tobes-ui'])
    default_argv = main_mod.parse_args()
    assert default_argv.graph_type is None
    assert default_argv.quick_graph is False

    monkeypatch.setattr(sys, 'argv', ['tobes-ui', '-t', 'cie1931'])
    explicit_argv = main_mod.parse_args()
    assert explicit_argv.graph_type is GraphType.CIE1931
    assert explicit_argv.quick_graph is False

    monkeypatch.setattr(sys, 'argv', ['tobes-ui', '-q'])
    quick_argv = main_mod.parse_args()
    assert quick_argv.quick_graph is True
    assert quick_argv.graph_type is None

    gui_kwargs = []

    class _DummyRoot:
        def mainloop(self):
            return None

    class _DummyGui:
        def __init__(self, *_a, **kwargs):
            gui_kwargs.append(kwargs)

        def start(self):
            return None

        def close(self):
            return None

    monkeypatch.setattr(main_mod, 'configure_logging', lambda *_a: None)
    monkeypatch.setattr(main_mod, '_install_signal_handlers', lambda: None)
    monkeypatch.setattr(main_mod.matplotlib, 'use', lambda *_a: None)
    monkeypatch.setattr(main_mod.tk, 'Tk', _DummyRoot)
    monkeypatch.setattr(main_mod, 'PlotGUI', _DummyGui)

    for argv, expected in (
        (default_argv, None),
        (explicit_argv, GraphType.CIE1931),
        (quick_argv, GraphType.LINE),
    ):
        monkeypatch.setattr(main_mod, 'parse_args', lambda a=argv: a)
        main_mod.main()
        assert gui_kwargs[-1]['graph_type'] is expected


def test_numpy_float_compat_shim():
    """Importing tobes_ui restores np.float_ without overwriting existing aliases."""
    from types import SimpleNamespace  # pylint: disable=import-outside-toplevel
    import warnings  # pylint: disable=import-outside-toplevel

    import numpy as np  # pylint: disable=import-outside-toplevel

    from tobes_ui import _ensure_numpy_compat  # pylint: disable=import-outside-toplevel

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        assert hasattr(np, 'float_')
        assert np.finfo(np.float_).eps > 0  # pylint: disable=no-member

    missing = SimpleNamespace(float64=np.float64)
    _ensure_numpy_compat(missing)
    assert missing.float_ is np.float64

    sentinel = object()
    existing = SimpleNamespace(float64=np.float64, float_=sentinel)
    _ensure_numpy_compat(existing)
    assert existing.float_ is sentinel
