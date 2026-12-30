"""Composable acquisition runner, spectrum pipeline, and shared GUI helpers."""

import atexit
from collections import deque
import ctypes
from dataclasses import dataclass, field
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import font as tkfont, ttk
from types import SimpleNamespace
from typing import Any, Callable

import matplotlib.pyplot as plt

from tobes_ui.common import (
    SpectrumAggregator,
    SpectrumAggregatorSmoother,
    SpectrumSmoother,
)
from tobes_ui.logger import LOGGER
from tobes_ui.spectrometer import CaptureError, ExposureMode, Spectrum
from tobes_ui.types import RefreshType
from tobes_ui.ui_elements import APP_ICON_NAME, load_app_icon_photos

DEFAULT_GEOMETRY = "1024x680"
DEFAULT_MINSIZE = (800, 520)
WINDOWS_APP_USER_MODEL_ID = 'org.wejn.tobes_ui'
_GEOMETRY_RE = re.compile(r'^(\d+)x(\d+)$')
_XFT_DPI_RE = re.compile(r'^Xft\.dpi:\s*([0-9]+(?:\.[0-9]+)?)$', re.MULTILINE)


def enable_hidpi_awareness() -> bool:
    """Opt into per-monitor DPI awareness on Windows before creating Tk root."""
    if sys.platform != 'win32':
        return False
    try:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        func = user32.SetProcessDpiAwarenessContext
        func.argtypes = [ctypes.c_void_p]
        func.restype = ctypes.c_bool
        if func(ctypes.c_void_p(-4)):
            return True
    except (AttributeError, OSError):
        pass
    try:
        shcore = ctypes.windll.shcore  # type: ignore[attr-defined]
        if shcore.SetProcessDpiAwareness(2) == 0:
            return True
    except (AttributeError, OSError):
        pass
    try:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        return bool(user32.SetProcessDPIAware())
    except (AttributeError, OSError):
        return False


def query_xft_dpi() -> float | None:
    """Query X11 ``Xft.dpi`` via ``xrdb -query`` and return a sane DPI value or ``None``."""
    try:
        proc = subprocess.run(
            ['xrdb', '-query'],
            capture_output=True,
            text=True,
            timeout=0.5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    match = _XFT_DPI_RE.search(proc.stdout)
    if match is None:
        return None
    try:
        dpi = float(match.group(1))
    except ValueError:
        return None
    if 72.0 <= dpi <= 480.0:
        return dpi
    return None


def configure_hidpi_scaling(root) -> float | None:
    """Apply ``Xft.dpi`` to Tk scaling on Linux/X11 when Xft reports a different DPI."""
    if sys.platform != 'linux' or not hasattr(root, 'tk') or not hasattr(root, 'winfo_fpixels'):
        return None
    try:
        if root.tk.call('tk', 'windowingsystem') != 'x11':
            return None
        current_dpi = float(root.winfo_fpixels('1i'))
    except (tk.TclError, ValueError, TypeError):
        return None
    xft_dpi = query_xft_dpi()
    if xft_dpi is None or abs(xft_dpi - current_dpi) <= 1.0:
        return None
    try:
        root.tk.call('tk', 'scaling', xft_dpi / 72.0)
    except tk.TclError:
        return None
    return xft_dpi


def configure_windows_app_id(app_id: str = WINDOWS_APP_USER_MODEL_ID) -> bool:
    """Set explicit Windows AppUserModelID so the taskbar uses our custom icon."""
    if sys.platform != 'win32':
        return False
    try:
        shell32 = ctypes.windll.shell32  # type: ignore[attr-defined]
        return shell32.SetCurrentProcessExplicitAppUserModelID(app_id) == 0
    except (AttributeError, OSError):
        return False


def create_hidpi_root(tk_factory: Callable[[], tk.Tk] | None = None) -> tk.Tk:
    """Enable HiDPI awareness, create a Tk root window, and configure X11 scaling."""
    enable_hidpi_awareness()
    configure_windows_app_id()
    root = (tk.Tk if tk_factory is None else tk_factory)()
    configure_hidpi_scaling(root)
    return root


def ui_dpi_scale(root) -> float:
    """Return HiDPI UI scale factor relative to 96 DPI (clamped to >= 1.0)."""
    if not hasattr(root, 'winfo_fpixels'):
        return 1.0
    try:
        return max(1.0, float(root.winfo_fpixels('1i')) / 96.0)
    except (tk.TclError, ValueError, TypeError):
        return 1.0


def attach_window_dpi_awareness(
    root, on_dpi_change: Callable[[], None] | None = None
) -> bool:
    """Register Matplotlib's per-monitor DPI trace on Windows to rescale Tk styles and assets."""
    if sys.platform != 'win32':
        return False
    if not (hasattr(root, 'wm_frame') and hasattr(root, 'tk') and hasattr(root, 'bind')):
        return False
    try:
        from matplotlib.backends import _tkagg  # pylint: disable=import-outside-toplevel

        frame_id = int(root.wm_frame(), 16)
        dpi_var = tk.IntVar(master=root, value=96, name=f'window_dpi{frame_id}')
        if not _tkagg.enable_dpi_awareness(frame_id, root.tk.interpaddr()):
            return False
    except (AttributeError, ImportError, OSError, tk.TclError, ValueError):
        return False

    def _on_write(*_args) -> None:
        try:
            new_dpi = int(dpi_var.get())
            if new_dpi > 0:
                root.tk.call('tk', 'scaling', new_dpi / 72.0)
            configure_default_styles(root)
            configure_window_icon(root)
            if on_dpi_change is not None:
                on_dpi_change()
        except tk.TclError:
            pass

    cbname = dpi_var.trace_add('write', _on_write)

    def _cleanup(event=None) -> None:
        if event is None or getattr(event, 'widget', None) is root:
            try:
                dpi_var.trace_remove('write', cbname)
            except tk.TclError:
                pass

    root.bind('<Destroy>', _cleanup, add='+')
    return True


def _resolve_window_sizing(
    root,
    geometry: str,
    minsize: tuple[int, int],
    *,
    scale_geometry: bool,
) -> tuple[str, tuple[int, int]]:
    scale = ui_dpi_scale(root)
    if (
        scale <= 1.0
        or not hasattr(root, 'winfo_screenwidth')
        or not hasattr(root, 'winfo_screenheight')
    ):
        return (geometry, minsize)
    try:
        screen_w = int(root.winfo_screenwidth())
        screen_h = int(root.winfo_screenheight())
    except (tk.TclError, ValueError, TypeError):
        screen_w, screen_h = 0, 0
    match = _GEOMETRY_RE.match(geometry) if scale_geometry else None
    if match is not None:
        scaled_w = int(round(int(match.group(1)) * scale))
        scaled_h = int(round(int(match.group(2)) * scale))
        if screen_w > 0 and screen_h > 0:
            scaled_w = min(scaled_w, int(screen_w * 0.9))
            scaled_h = min(scaled_h, int(screen_h * 0.85))
        return (
            f'{scaled_w}x{scaled_h}',
            (
                min(int(round(minsize[0] * scale)), scaled_w),
                min(int(round(minsize[1] * scale)), scaled_h),
            ),
        )
    min_w = int(round(minsize[0] * scale))
    min_h = int(round(minsize[1] * scale))
    if screen_w > 0 and screen_h > 0 and not scale_geometry:
        min_w = min(min_w, screen_w)
        min_h = min(min_h, screen_h)
    return (geometry, (min_w, min_h))


def configure_window_icon(root, *, icon_name: str = APP_ICON_NAME) -> bool:
    """Attach multi-resolution app icons (largest first) to ``root`` and child windows."""
    if not (hasattr(root, 'iconphoto') and hasattr(root, 'tk')):
        return False
    try:
        photos = load_app_icon_photos(root, name=icon_name)
        if not photos:
            return False
        root.iconphoto(True, *photos)
    except (tk.TclError, OSError, ValueError) as exc:
        LOGGER.debug("Failed to set window icon %r: %s", icon_name, exc)
        return False
    setattr(root, '_app_icon_photos', photos)
    return True


def configure_window(  # pylint: disable=too-many-arguments
    root,
    title: str,
    on_close: Callable[[], None],
    *,
    geometry: str = DEFAULT_GEOMETRY,
    minsize: tuple[int, int] = DEFAULT_MINSIZE,
    scale_geometry: bool = True,
) -> None:
    """Configure standard window title, geometry, minsize, icon, and close protocol."""
    root.title(title)
    root.protocol("WM_DELETE_WINDOW", on_close)
    effective_geometry, effective_minsize = _resolve_window_sizing(
        root, geometry, minsize, scale_geometry=scale_geometry
    )
    root.geometry(effective_geometry)
    root.minsize(*effective_minsize)
    configure_window_icon(root)


def configure_default_styles(root) -> None:
    """Configure shared Tk default widget styles for GUI windows."""
    font = tkfont.nametofont('TkDefaultFont')
    metrics = font.metrics()
    if 'linespace' in metrics:
        style = ttk.Style(root)
        style.configure('Treeview', font=font, rowheight=int(metrics['linespace']))


def close_matplotlib_figures() -> None:
    """Close all open Matplotlib figures safely during GUI shutdown."""
    # Workaround https://github.com/colour-science/colour/issues/1426 (and similar):
    # Explicitly close _all_ matplot windows (if any).
    try:
        plt.close('all')
    except Exception:  # pylint: disable=broad-exception-caught
        pass


def _ensure_figure_physical_size(canvas, target_w: int, target_h: int) -> bool:
    """Nudge Figure inches when float truncation drops physical size by 1 pixel."""
    if target_w <= 0 or target_h <= 0:
        return False
    fig = getattr(canvas, 'figure', None)
    if fig is None or not callable(getattr(fig, 'set_size_inches', None)):
        return False
    dpival = float(getattr(fig, 'dpi', 0.0) or 0.0)
    if dpival <= 0.0:
        return False
    fig_w, fig_h = canvas.get_width_height(physical=True)
    if (fig_w, fig_h) == (target_w, target_h):
        return False
    if not (0 <= target_w - fig_w <= 1 and 0 <= target_h - fig_h <= 1):
        return False
    winch = (target_w + 1e-4) / dpival if fig_w < target_w else target_w / dpival
    hinch = (target_h + 1e-4) / dpival if fig_h < target_h else target_h / dpival
    fig.set_size_inches(winch, hinch, forward=False)
    return True


def sync_tk_canvas_size(canvas) -> bool:
    """Sync Figure/PhotoImage physical size to the Tk canvas widget when out of sync."""
    tk_widget = canvas.get_tk_widget()
    if not hasattr(tk_widget, 'winfo_exists'):
        return False
    try:
        if not tk_widget.winfo_exists():
            return False
        width = tk_widget.winfo_width()
        height = tk_widget.winfo_height()
    except tk.TclError:
        return False

    if width <= 1 or height <= 1:
        return False

    fig_w, fig_h = canvas.get_width_height(physical=True)
    photo = getattr(canvas, '_tkphoto', None)
    photo_mismatch = (
        photo is not None
        and (photo.width() != width or photo.height() != height)
    )
    if (fig_w, fig_h) == (width, height) and not photo_mismatch:
        return False

    canvas.resize(SimpleNamespace(width=width, height=height))
    _ensure_figure_physical_size(canvas, width, height)
    return True


def attach_tk_canvas_size_sync(canvas) -> Callable[[], bool]:
    """Ensure Matplotlib Tk canvas syncs physical size after ``<Map>`` and DPI changes."""
    tk_widget = canvas.get_tk_widget()
    if not hasattr(tk_widget, 'bind'):
        return lambda: False
    pending_idle: list[str | None] = [None]
    resize_cid: list[int | None] = [None]

    def _on_resize(_event=None) -> None:
        photo = getattr(canvas, '_tkphoto', None)
        if photo is not None:
            _ensure_figure_physical_size(canvas, int(photo.width()), int(photo.height()))

    if callable(getattr(canvas, 'mpl_connect', None)):
        resize_cid[0] = canvas.mpl_connect('resize_event', _on_resize)

    def _run_idle() -> None:
        pending_idle[0] = None
        sync_tk_canvas_size(canvas)

    def _cancel_idle(_event=None) -> None:
        after_id = pending_idle[0]
        pending_idle[0] = None
        if after_id is not None:
            try:
                tk_widget.after_cancel(after_id)
            except tk.TclError:
                pass
        cid = resize_cid[0]
        resize_cid[0] = None
        if cid is not None and callable(getattr(canvas, 'mpl_disconnect', None)):
            try:
                canvas.mpl_disconnect(cid)
            except (ValueError, RuntimeError):
                pass

    def _on_map(_event=None) -> None:
        sync_tk_canvas_size(canvas)
        try:
            if tk_widget.winfo_exists() and pending_idle[0] is None:
                pending_idle[0] = tk_widget.after_idle(_run_idle)
        except tk.TclError:
            pass

    tk_widget.bind('<Map>', _on_map, add='+')
    tk_widget.bind('<Destroy>', _cancel_idle, add='+')
    return lambda: sync_tk_canvas_size(canvas)


def set_status_label(status_label, message: str) -> None:
    """Log status message and update widget label text when mounted."""
    LOGGER.debug(message)
    if status_label is not None:
        status_label.config(text=message)
    else:
        print('Status:', message)


def close_window(root, acquisition: 'AcquisitionRunner', *, before_close=None) -> None:
    """Idempotently stop acquisition, run optional pre-close hook, and destroy root."""
    if acquisition.closed:
        return
    if before_close is not None:
        before_close()
    acquisition.close()
    root.destroy()


class SpectrumPipeline:
    """Stateful aggregation and smoothing pipeline for captured spectra."""

    def __init__(self, *, raw_only: bool = False):
        fields: tuple[str, ...] = ('spd_raw',) if raw_only else ('spd', 'spd_raw')
        self._agg = SpectrumAggregator(1, fields=fields)
        self._sm = SpectrumSmoother(0, "boxcar", fields=fields)
        self._chain = SpectrumAggregatorSmoother(self._agg, self._sm)
        self._last_exposure_time: float | int | None = None

    @property
    def aggregator(self) -> SpectrumAggregator:
        """Underlying spectrum aggregator stage."""
        return self._agg

    @property
    def smoother(self) -> SpectrumSmoother:
        """Underlying spectrum smoother stage."""
        return self._sm

    def reset(self) -> None:
        """Clear pipeline buffers while keeping current configuration."""
        self._last_exposure_time = None
        self._chain.clear()

    def push(self, spectrum: Spectrum) -> Spectrum:
        """Push a usable spectrum through aggregation and smoothing."""
        if (
            self._last_exposure_time is not None
            and spectrum.time != self._last_exposure_time
        ):
            self._chain.clear()
        self._last_exposure_time = spectrum.time
        return self._chain.add(spectrum)

    def apply_sampling(self, data: dict) -> Spectrum | None:
        """Update sampling config and return re-evaluated last spectrum."""
        self._agg.func = data['mode'] or 'avg'
        self._agg.window_size = data['samples'] or 1
        return self._chain.last()

    def apply_smoothing(self, data: dict) -> Spectrum | None:
        """Update smoothing config and return re-evaluated last spectrum."""
        self._sm.func = data['mode'] or 'boxcar'
        self._sm.window_size = data['width'] or 0
        return self._chain.last()

    def last(self) -> Spectrum | None:
        """Return last spectrum re-evaluated under current pipeline settings."""
        return self._chain.last()


@dataclass(frozen=True)
class AcquisitionCallbacks:
    """Callbacks invoked on the main thread by AcquisitionRunner."""

    on_spectrum: Callable[[Any, bool], None]
    on_capture_stop: Callable[[], None]
    on_status: Callable[[str], None]
    on_reset_pipeline: Callable[[], None] | None = None


@dataclass
class _RunnerState:
    """Synchronized runtime state for AcquisitionRunner."""

    refresh_type: RefreshType
    refresh_cond: threading.Condition
    worker_thread: threading.Thread | None = None
    closed: bool = False
    property_names: frozenset[str] | None = None
    capture_flags: dict[str, bool] = field(default_factory=dict)


@dataclass
class _EventQueue:
    """Thread-safe event and coalesced spectrum queue scheduled via root.after."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    events: deque = field(default_factory=deque)
    after_id: Any = None


class AcquisitionRunner:  # pylint: disable=too-many-public-methods
    """Background spectrometer acquisition loop and Tk event-queue bridge."""

    DEFAULT_EXPOSURE_LIMITS_MS = (0.1, 65535.0)
    DEFAULT_MAX_FPS_LIMITS = (0.0, 999.0)

    def __init__(
        self,
        root,
        spectrometer,
        callbacks: AcquisitionCallbacks,
        *,
        refresh_type: RefreshType | None = None,
        shutdown_timeout: float = 2.0,
    ):
        self._root = root
        self._spectrometer = spectrometer
        self._callbacks = callbacks
        self._shutdown_timeout = shutdown_timeout

        if spectrometer is None:
            initial_rt = RefreshType.DISABLED
        elif refresh_type is None:
            initial_rt = RefreshType.NONE
        else:
            initial_rt = refresh_type

        self._state = _RunnerState(
            refresh_type=initial_rt,
            refresh_cond=threading.Condition(),
        )
        self._queue = _EventQueue()

    @property
    def spectrometer(self):
        """Currently attached spectrometer instance (or None after close/replay)."""
        return self._spectrometer

    @property
    def refresh_type(self) -> RefreshType:
        """Current refresh mode (thread-safe)."""
        with self._state.refresh_cond:
            return self._state.refresh_type

    @property
    def closed(self) -> bool:
        """Whether this runner has been shut down."""
        return self._state.closed

    @property
    def worker_thread(self) -> threading.Thread | None:
        """Background acquisition thread, if started and not closed."""
        with self._state.refresh_cond:
            return self._state.worker_thread

    def property_names(self) -> frozenset[str]:
        """Return cached spectrometer property names without racing stream_data."""
        if self._state.property_names is None:
            if self._spectrometer is None or not hasattr(self._spectrometer, 'properties'):
                return frozenset()
            self._state.property_names = frozenset(self._spectrometer.properties())
        return self._state.property_names

    def exposure_limits_ms(self) -> tuple[float, float]:
        """Return (min_ms, max_ms) bounds for exposure_time from spectrometer metadata."""
        default_min, default_max = self.DEFAULT_EXPOSURE_LIMITS_MS
        sm = self._spectrometer
        if sm is None or not hasattr(sm, 'property_info'):
            return self.DEFAULT_EXPOSURE_LIMITS_MS

        info = sm.property_info('exposure_time')
        if not info:
            return self.DEFAULT_EXPOSURE_LIMITS_MS

        raw_min = info.get('min')
        raw_max = info.get('max')
        min_ms = raw_min / 1000 if raw_min is not None and raw_min > 0 else default_min
        max_ms = raw_max / 1000 if raw_max is not None and raw_max > 0 else default_max
        if min_ms > max_ms:
            return self.DEFAULT_EXPOSURE_LIMITS_MS
        return (float(min_ms), float(max_ms))

    def max_fps_limits(self) -> tuple[float, float]:
        """Return (min_fps, max_fps) from spectrometer metadata or defaults."""
        default_min, default_max = self.DEFAULT_MAX_FPS_LIMITS
        sm = self._spectrometer
        if sm is None or not hasattr(sm, 'property_info'):
            return self.DEFAULT_MAX_FPS_LIMITS
        info = sm.property_info('max_fps')
        if not info:
            return self.DEFAULT_MAX_FPS_LIMITS
        raw_min = info.get('min')
        raw_max = info.get('max')
        min_fps = float(raw_min) if raw_min is not None else default_min
        max_fps = float(raw_max) if raw_max is not None else default_max
        if min_fps > max_fps:
            return self.DEFAULT_MAX_FPS_LIMITS
        return (min_fps, max_fps)

    def initial_integration_config(self) -> tuple[dict, bool]:
        """Build initial IntegrationControl data and disabled_minmax flag from spectrometer."""
        sm = self._spectrometer
        min_ms, max_ms = self.exposure_limits_ms()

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

    def initial_capture_config(self) -> tuple[dict, dict[str, bool]] | None:
        """Return initial CaptureControl data and boolean flag snapshot, or None."""
        sm = self._spectrometer
        if sm is None or not hasattr(sm, 'properties'):
            return None
        props = sm.properties()
        capture_keys = ('correct_dark_counts', 'correct_nonlinearity', 'max_fps')
        if not any(k in props for k in capture_keys):
            return None
        initial_cc = {
            k: props[k] for k in capture_keys if k in props and props[k] is not None
        }
        flags = {k: bool(v) for k, v in initial_cc.items() if k != 'max_fps'}
        self._state.capture_flags = dict(flags)
        return initial_cc, flags

    def _reset_pipeline(self) -> None:
        if self._callbacks.on_reset_pipeline is not None:
            self._callbacks.on_reset_pipeline()

    def set_properties(self, updates: dict, *, reset_pipeline: bool = False) -> bool:
        """Apply spectrometer property updates directly via thread-safe spectrometer API."""
        if not updates or self._spectrometer is None or self._state.closed:
            return False

        try:
            self._spectrometer.properties_set_many(dict(updates))
        except Exception as ex:  # pylint: disable=broad-exception-caught
            LOGGER.debug("Failed to apply spectrometer properties %s", updates, exc_info=True)
            self._callbacks.on_status(f'Property update error: {ex}')
            return False

        if reset_pipeline:
            self._reset_pipeline()
        return True

    def apply_integration_control(self, data: dict) -> bool:
        """Apply IntegrationControl payload to spectrometer properties."""
        LOGGER.debug(data)
        if self._spectrometer is None:
            return False
        prop_names = self.property_names()
        updates = {}
        match data['mode']:
            case 'auto':
                if 'auto_min_exposure_time' in prop_names:
                    updates['auto_min_exposure_time'] = round(data['min'] * 1000)
                if 'auto_max_exposure_time' in prop_names:
                    updates['auto_max_exposure_time'] = round(data['max'] * 1000)
                updates['exposure_mode'] = ExposureMode.AUTOMATIC
            case 'manual':
                updates['exposure_mode'] = ExposureMode.MANUAL
                updates['exposure_time'] = round(data['value'] * 1000)

        return self.set_properties(updates, reset_pipeline=True)

    def apply_capture_control(self, data: dict) -> bool:
        """Apply CaptureControl payload to spectrometer properties and diff flags."""
        LOGGER.debug(data)
        if self._spectrometer is None:
            return False
        prop_names = self.property_names()
        updates = {k: v for k, v in data.items() if k in prop_names}
        next_flags = dict(self._state.capture_flags)
        reset_pipeline = False
        for key, val in updates.items():
            if key != 'max_fps':
                new_val = bool(val)
                if next_flags.get(key, False) != new_val:
                    reset_pipeline = True
                next_flags[key] = new_val
        if not self.set_properties(updates, reset_pipeline=reset_pipeline):
            return False
        self._state.capture_flags = next_flags
        return True

    def start(self) -> None:
        """Start background acquisition worker (if enabled) and event queue loop."""
        if self._state.closed:
            return

        self.property_names()

        with self._state.refresh_cond:
            if (
                self._state.worker_thread is None
                and self._spectrometer is not None
                and self._state.refresh_type != RefreshType.DISABLED
            ):
                worker = threading.Thread(target=self._data_refresh_loop, daemon=True)
                self._state.worker_thread = worker
                worker.start()

        # Kick off event Q processing only when polling or draining queued events
        with self._queue.lock:
            has_events = bool(self._queue.events)
        if (
            self._queue.after_id is None
            and not self._state.closed
            and (has_events or self._needs_event_polling())
        ):
            self._queue.after_id = self._root.after(0, self.process_event_queue)

    def _stop_spectrometer_stream(self, spectrometer=None) -> None:
        target = self._spectrometer if spectrometer is None else spectrometer
        stop_stream = getattr(target, 'stop_stream', None)
        if callable(stop_stream):
            try:
                stop_stream()
            except Exception:  # pylint: disable=broad-exception-caught
                LOGGER.debug("Spectrometer stop_stream failed", exc_info=True)

    def _pop_next_event(self, *, allow_spectrum: bool):
        with self._queue.lock:
            if not self._queue.events:
                return None
            if self._queue.events[0][0] == 'spectrum' and not allow_spectrum:
                return None
            return self._queue.events.popleft()

    def _needs_event_polling(self) -> bool:
        return not (self._spectrometer is None and self.refresh_type == RefreshType.DISABLED)

    def process_event_queue(self) -> None:
        """Drain queued control events and at most one coalesced spectrum frame."""
        self._queue.after_id = None
        if self._state.closed:
            return

        spectrum_processed = False
        while not self._state.closed:
            item = self._pop_next_event(allow_spectrum=not spectrum_processed)
            if item is None:
                break
            if item[0] == 'spectrum':
                _, value, usable = item
                self._callbacks.on_spectrum(value, usable)
                spectrum_processed = True
            else:
                item[1]()

        if self._state.closed:
            return

        with self._queue.lock:
            has_more = bool(self._queue.events)
        if not has_more and not self._needs_event_polling():
            return
        delay = (
            20 if has_more or self.refresh_type in (RefreshType.ONESHOT, RefreshType.CONTINUOUS)
            else 100
        )
        self._queue.after_id = self._root.after(delay, self.process_event_queue)

    def cancel_event_queue(self) -> None:
        """Cancel any pending event-queue Tk timer callback."""
        if self._queue.after_id is not None:
            after_id = self._queue.after_id
            self._queue.after_id = None
            try:
                self._root.after_cancel(after_id)
            except Exception:  # pylint: disable=broad-exception-caught
                LOGGER.debug("after_cancel(%s) failed", after_id, exc_info=True)

    def push_event(self, event: Callable[[], None]) -> None:
        """Enqueue a callable to execute on the main Tk thread."""
        if not callable(event):
            raise ValueError(f"Event {event} is not callable")
        with self._queue.lock:
            self._queue.events.append(('control', event))

    def push_spectrum(self, value, usable: bool) -> None:
        """Enqueue a spectrum frame without letting unusable frames overwrite usable ones."""
        with self._queue.lock:
            if usable:
                while self._queue.events and self._queue.events[-1][0] == 'spectrum':
                    self._queue.events.pop()
                self._queue.events.append(('spectrum', value, True))
                return

            if (
                self._queue.events
                and self._queue.events[-1][0] == 'spectrum'
                and not self._queue.events[-1][2]
            ):
                self._queue.events[-1] = ('spectrum', value, False)
                return
            self._queue.events.append(('spectrum', value, False))

    def set_refresh_type(self, rt: RefreshType) -> None:
        """Transition acquisition refresh mode safely across threads."""
        with self._state.refresh_cond:
            old_rt = self._state.refresh_type
            if rt == old_rt:
                LOGGER.debug("already at %s", rt)
                return
            if old_rt == RefreshType.DISABLED:
                LOGGER.debug("disabled→%s is not happening", rt)
                return

        match rt:
            case RefreshType.CONTINUOUS:
                self._reset_pipeline()
                self._callbacks.on_status('Starting capture...')
            case RefreshType.NONE:
                self._callbacks.on_status('Stopping capture...')
            case RefreshType.ONESHOT:
                if old_rt == RefreshType.CONTINUOUS:
                    self._callbacks.on_status('Switching to single capture...')
                else:
                    self._reset_pipeline()
                    self._callbacks.on_status('Starting single capture...')
            case RefreshType.DISABLED:
                self._callbacks.on_status('Disabling capture...')
            case _:
                pass

        with self._state.refresh_cond:
            if self._state.refresh_type == RefreshType.DISABLED:
                return
            self._state.refresh_type = rt
            self._state.refresh_cond.notify_all()

        if rt in (RefreshType.NONE, RefreshType.DISABLED):
            self._stop_spectrometer_stream()

    def _data_refresh_loop(self) -> None:
        # WARNING: Does NOT run in main thread; do not run any Tkinter code here!
        while True:
            with self._state.refresh_cond:
                while self._state.refresh_type == RefreshType.NONE:
                    self._state.refresh_cond.wait()
                rt = self._state.refresh_type

            if rt == RefreshType.DISABLED:
                return

            self._run_capture_session()

    def _run_capture_session(self) -> None:
        stop_notified = False

        def notify_stop(*, announce_stop: bool = True):
            nonlocal stop_notified
            if not stop_notified:
                stop_notified = True
                if announce_stop:
                    self.push_event(lambda: self._callbacks.on_status('Capture stopped.'))
                self.push_event(self._callbacks.on_capture_stop)

        def handle_spectrum(value, usable):
            with self._state.refresh_cond:
                if self._state.refresh_type not in (RefreshType.ONESHOT, RefreshType.CONTINUOUS):
                    if self._state.refresh_type == RefreshType.NONE:
                        notify_stop()
                    return False
                oneshot_completed = usable and self._state.refresh_type == RefreshType.ONESHOT
                if oneshot_completed:
                    self._state.refresh_type = RefreshType.NONE
                    self._state.refresh_cond.notify_all()

            if oneshot_completed:
                self.push_event(lambda v=value, u=usable: self._callbacks.on_spectrum(v, u))
                notify_stop(announce_stop=False)
                return False

            self.push_spectrum(value, usable)
            with self._state.refresh_cond:
                if self._state.refresh_type == RefreshType.NONE:
                    notify_stop()
                    return False
                return self._state.refresh_type != RefreshType.DISABLED

        self.push_event(lambda: self._callbacks.on_status('Capture running...'))
        try:
            self._spectrometer.stream_data(handle_spectrum)
        except CaptureError as ex:
            LOGGER.debug("exception", exc_info=True)
            with self._state.refresh_cond:
                if self._state.refresh_type != RefreshType.DISABLED:
                    self._state.refresh_type = RefreshType.NONE
                    self._state.refresh_cond.notify_all()
            self.push_event(self._callbacks.on_capture_stop)
            self.push_event(lambda ex=ex: self._callbacks.on_status(f'Capture error: {ex}'))
            return

        if self.refresh_type == RefreshType.NONE:
            notify_stop()

    def _join_worker(self, worker: threading.Thread | None) -> bool:
        if worker is None:
            return True
        worker.join(timeout=self._shutdown_timeout)
        if worker.is_alive():
            LOGGER.warning(
                "Worker thread did not terminate within %.2fs; "
                "skipping spectrometer cleanup",
                self._shutdown_timeout,
            )
            return False
        return True

    @staticmethod
    def _cleanup_spectrometer(spectrometer, worker_stopped: bool) -> None:
        if spectrometer is None:
            return
        cleanup = getattr(spectrometer, 'cleanup', None)
        if cleanup is not None:
            atexit.unregister(cleanup)
        if worker_stopped and cleanup is not None:
            try:
                cleanup()
            except Exception:  # pylint: disable=broad-exception-caught
                LOGGER.debug("Spectrometer cleanup failed", exc_info=True)

    def close(self) -> None:
        """Stop worker thread, clean up spectrometer, and close Matplotlib figures."""
        if self._state.closed:
            return
        self._state.closed = True

        self.cancel_event_queue()
        self._callbacks.on_status('Terminating capture...')
        with self._state.refresh_cond:
            self._state.refresh_type = RefreshType.DISABLED
            self._state.refresh_cond.notify_all()
            worker = self._state.worker_thread
            self._state.worker_thread = None

        spectrometer = self._spectrometer
        self._stop_spectrometer_stream(spectrometer)
        worker_stopped = self._join_worker(worker)

        self._callbacks.on_status('Terminating spectrometer...')
        self._spectrometer = None
        self._cleanup_spectrometer(spectrometer, worker_stopped)

        self._callbacks.on_status('Bye!')
        close_matplotlib_figures()
