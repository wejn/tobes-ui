#!/usr/bin/env python3
"""Generate deterministic static PNG and animated APNG screenshots of tobes-ui."""

# pylint: disable=protected-access,too-many-lines

import argparse
from collections.abc import Callable, Iterator, Mapping, Sequence
import contextlib
import copy
import ctypes
from dataclasses import dataclass, replace
from datetime import datetime
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from tkinter import font as tkfont
from types import SimpleNamespace
from typing import Any
import warnings

import matplotlib
import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# pylint: disable=wrong-import-position
from tobes_ui.app_settings import AppSettings
from tobes_ui.common_gui import create_hidpi_root
from tobes_ui.graph_options import GraphOptionsStore
from tobes_ui.graphs import graph_class_for_type
from tobes_ui.loader import Loader
import tobes_ui.loaders  # pylint: disable=unused-import  # register file loaders
from tobes_ui.new_plot import PlotGUI
from tobes_ui.properties import BoolProperty, FloatProperty, IntProperty
from tobes_ui.spectrometer import (
    BasicInfo,
    ExposureMode,
    ExposureStatus,
    Spectrometer,
    SpectrometerProperties,
    Spectrum,
)
from tobes_ui.spectrometers.fake import FakeSpectrometer
from tobes_ui.types import GraphType, RefreshType
from tobes_ui.ui_state import UiStateStore
from tobes_ui.wavelength_calibration import WavelengthCalibrationGUI
from tobes_ui.window_state import WindowStateStore
# pylint: enable=wrong-import-position

DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 960
DEFAULT_DPI = 120
DEFAULT_HISTORY_SASH = 280
DEFAULT_FONT_FAMILY = 'DejaVu Sans'
DEFAULT_FONT_SIZE = 10
DEFAULT_MONO_FONT_FAMILY = 'DejaVu Sans Mono'
DEFAULT_DURATION_MS = 2200
CAPTURE_DURATION_MS = 2000
DEFAULT_OUTPUT_DIR = REPO_ROOT / 'screenshots'
EXAMPLES_DIR = REPO_ROOT / 'examples'

_UI_NAMED_FONTS = (
    'TkDefaultFont',
    'TkTextFont',
    'TkHeadingFont',
    'TkMenuFont',
    'TkCaptionFont',
    'TkSmallCaptionFont',
    'TkIconFont',
    'TkTooltipFont',
)


def history_sash_for_dpi(dpi: int) -> int:
    """Compute a DPI-proportional History sidebar sash width (280 px at 120 DPI)."""
    return int(round(224 * dpi / 96.0))

_Z_PIXMAP = 2
_ALL_PLANES = 0xFFFFFFFF


class _MemorySettingsStore:
    """In-memory settings store so screenshot generation never touches user config."""

    def __init__(self, settings: AppSettings) -> None:
        self.path = None
        self._settings = settings

    def load(self) -> AppSettings:
        """Return isolated in-memory settings."""
        return self._settings

    def save(self, settings: AppSettings) -> None:
        """Update in-memory settings without writing to disk."""
        self._settings = settings


class _XImage(ctypes.Structure):
    """Minimal ctypes mirror of Xlib's XImage struct."""

    _fields_ = [
        ('width', ctypes.c_int),
        ('height', ctypes.c_int),
        ('xoffset', ctypes.c_int),
        ('format', ctypes.c_int),
        ('data', ctypes.c_void_p),
        ('byte_order', ctypes.c_int),
        ('bitmap_unit', ctypes.c_int),
        ('bitmap_bit_order', ctypes.c_int),
        ('bitmap_pad', ctypes.c_int),
        ('depth', ctypes.c_int),
        ('bytes_per_line', ctypes.c_int),
        ('bits_per_pixel', ctypes.c_int),
        ('red_mask', ctypes.c_ulong),
        ('green_mask', ctypes.c_ulong),
        ('blue_mask', ctypes.c_ulong),
    ]


class X11WindowGrabber:
    """Capture X11 window pixels directly via libX11 XGetImage."""

    def __init__(self) -> None:
        self._x11 = ctypes.CDLL('libX11.so.6')
        self._x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self._x11.XOpenDisplay.restype = ctypes.c_void_p
        self._x11.XGetImage.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_ulong,
            ctypes.c_int,
        ]
        self._x11.XGetImage.restype = ctypes.POINTER(_XImage)
        self._x11.XDestroyImage.argtypes = [ctypes.POINTER(_XImage)]
        self._x11.XFlush.argtypes = [ctypes.c_void_p]
        self._x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        self._display = None

    def __enter__(self) -> 'X11WindowGrabber':
        display_env = os.environ.get('DISPLAY')
        display_arg = display_env.encode('utf-8') if display_env else None
        self._display = self._x11.XOpenDisplay(display_arg)
        if not self._display:
            raise RuntimeError(
                f"Failed to open X11 display ({display_env!r}). Run under xvfb-run."
            )
        return self

    def __exit__(self, _exc_type, _exc, _tb) -> None:
        if self._display:
            self._x11.XCloseDisplay(self._display)
            self._display = None

    def grab(self, root: tk.Tk, width: int, height: int) -> Image.Image:
        """Grab ``width x height`` RGB pixels from ``root``."""
        if not self._display:
            raise RuntimeError("X11WindowGrabber must be used inside a context manager.")
        self._x11.XFlush(self._display)
        ximg = self._x11.XGetImage(
            self._display,
            int(root.winfo_id()),
            0,
            0,
            width,
            height,
            _ALL_PLANES,
            _Z_PIXMAP,
        )
        if not ximg:
            raise RuntimeError(
                f"XGetImage returned NULL for window {root.winfo_id()} ({width}x{height})."
            )
        try:
            img = ximg.contents
            if img.bits_per_pixel != 32:
                raise RuntimeError(f"Unsupported X11 bits_per_pixel={img.bits_per_pixel}.")
            raw_mode = (
                'BGRX'
                if img.red_mask == 0xFF0000 and img.blue_mask == 0xFF
                else 'RGBX'
            )
            buf = ctypes.string_at(img.data, img.bytes_per_line * img.height)
            return Image.frombytes(
                'RGB',
                (img.width, img.height),
                buf,
                'raw',
                raw_mode,
                img.bytes_per_line,
                1,
            ).copy()
        finally:
            self._x11.XDestroyImage(ximg)


def save_frames(
    path: Path,
    frames: Sequence[Image.Image],
    durations_ms: Sequence[int] | int = DEFAULT_DURATION_MS,
) -> None:
    """Save a single PNG or a lossless delta-compressed APNG animation."""
    if not frames:
        raise ValueError("Cannot save empty frame sequence.")
    path.parent.mkdir(parents=True, exist_ok=True)
    if len(frames) == 1:
        frames[0].save(path, format='PNG', optimize=True, compress_level=9)
        return
    frames[0].save(
        path,
        format='PNG',
        save_all=True,
        append_images=list(frames[1:]),
        duration=durations_ms,
        loop=0,
        optimize=True,
        compress_level=9,
    )


class DemoLiveProperties(SpectrometerProperties):
    """Properties exposed by the deterministic capture-tools demo spectrometer."""

    auto_min_exposure_time = IntProperty(min_value=1000, max_value=1000000)
    auto_max_exposure_time = IntProperty(min_value=1000, max_value=1000000)
    correct_dark_counts = BoolProperty()
    correct_nonlinearity = BoolProperty()
    max_fps = FloatProperty(min_value=0, max_value=1000)


class DemoLiveSpectrometer(Spectrometer):
    """Deterministic spectrometer stub for capture-tools screenshots (unregistered)."""

    def __init__(self) -> None:
        self._props = DemoLiveProperties(
            exposure_mode=ExposureMode.MANUAL,
            exposure_time=25000,
            auto_min_exposure_time=1000,
            auto_max_exposure_time=1000000,
            correct_dark_counts=True,
            correct_nonlinearity=False,
            max_fps=6.3,
        )
        self._configure_exposure_limits((1000, 1000000))

    def cleanup(self) -> None:
        """Stop the idle background wait loop."""
        self.stop_stream()

    @property
    def device_id(self) -> str:
        """Return synthetic device identifier."""
        return 'DEMO-LIVE-001'

    @property
    def wavelength_range(self) -> range:
        """Return synthetic wavelength range."""
        return range(340, 1021)

    @property
    def basic_info(self) -> BasicInfo:
        """Return synthetic BasicInfo snapshot."""
        return self._build_basic_info(
            device_id=self.device_id,
            wavelength_range=self.wavelength_range,
        )

    def stream_data(self, where_to: Callable[[Spectrum, bool], bool]):
        """Wait until stopped; frames are pushed deterministically by the recipe."""
        del where_to
        self._stop_event.clear()
        self._stop_event.wait()
        return self

    def read_wavelength_calibration(self):
        """Demo spectrometer does not support wavelength calibration."""
        raise NotImplementedError("DemoLiveSpectrometer has no wavelength calibration.")

    def write_wavelength_calibration(self, calibration):
        """Demo spectrometer does not support wavelength calibration."""
        raise NotImplementedError("DemoLiveSpectrometer has no wavelength calibration.")


class _QuietWlcSpectrometer(FakeSpectrometer):
    """FakeSpectrometer variant that disables async streaming for WLC capture."""

    def stream_data(self, where_to: Callable[[Spectrum, bool], bool]):
        del where_to
        self._stop_event.clear()
        self._stop_event.wait()
        return self


# Spectrometer.__init_subclass__ unconditionally appends subclasses to _registry.
for _helper_cls in (DemoLiveSpectrometer, _QuietWlcSpectrometer):
    if _helper_cls in Spectrometer._registry:
        Spectrometer._registry.remove(_helper_cls)


def _gaussian(wls: np.ndarray, center: float, sigma: float, amp: float) -> np.ndarray:
    """Evaluate a Gaussian spectral peak."""
    return amp * np.exp(-0.5 * ((wls - center) / sigma) ** 2)


def _make_demo_spectrum(
    wls: np.ndarray,
    vals: np.ndarray,
    *,
    name: str | None,
    exposure_ms: float,
    ts: datetime,
) -> Spectrum:
    """Build a synthetic counts spectrum from wavelength and intensity arrays."""
    wl_list = [float(x) for x in wls]
    val_list = [float(y) for y in vals]
    spd = {int(round(x)): float(y) for x, y in zip(wl_list, val_list)}
    return Spectrum(
        status=ExposureStatus.NORMAL,
        exposure=ExposureMode.MANUAL,
        time=exposure_ms,
        spd=spd,
        wavelength_range=range(int(round(wl_list[0])), int(round(wl_list[-1])) + 1),
        wavelengths_raw=wl_list,
        spd_raw=val_list,
        ts=ts,
        name=name,
        y_axis='Counts',
        device='DEMO-LIVE-001',
        meta={},
    )


def _build_demo_shadows(
    rng: np.random.Generator, wls: np.ndarray, ramp: np.ndarray
) -> dict[str, Spectrum]:
    """Build three deterministic historical shadow traces for capture-tools."""
    shadow_configs = (
        (
            '100 ms',
            100.0,
            datetime(2026, 12, 17, 21, 25, 10),
            ramp
            + _gaussian(wls, 540.0, 20.0, 260.0)
            + _gaussian(wls, 611.0, 2.5, 920.0)
            + _gaussian(wls, 631.0, 2.0, 1650.0)
            + _gaussian(wls, 715.0, 28.0, 420.0)
            + _gaussian(wls, 745.0, 1.3, 860.0),
        ),
        (
            '50 ms',
            50.0,
            datetime(2026, 12, 17, 21, 25, 32),
            ramp
            + _gaussian(wls, 388.0, 1.1, 440.0)
            + _gaussian(wls, 611.0, 2.5, 420.0)
            + _gaussian(wls, 631.0, 2.0, 740.0)
            + _gaussian(wls, 715.0, 28.0, 180.0),
        ),
        (
            '250 ms',
            250.0,
            datetime(2026, 12, 17, 21, 25, 58),
            ramp
            + _gaussian(wls, 631.0, 2.2, 1850.0)
            + _gaussian(wls, 612.0, 3.0, 680.0)
            + _gaussian(wls, 745.0, 1.3, 390.0)
            + _gaussian(wls, 860.0, 1.2, 240.0),
        ),
    )
    history_data: dict[str, Spectrum] = {}
    for label, exp_ms, ts, curve in shadow_configs:
        noisy = np.maximum(0.0, curve + rng.normal(0.0, 18.0, size=wls.size))
        history_data[label] = _make_demo_spectrum(
            wls, noisy, name=label, exposure_ms=exp_ms, ts=ts
        )
    return history_data


def _make_demo_live_spectra() -> tuple[dict[str, Spectrum], list[Spectrum]]:
    """Create deterministic shadow traces and 20 noisy live frames."""
    rng = np.random.default_rng(42)
    wls = np.arange(340, 1021, 1.0)
    ramp = np.maximum(150.0, 420.0 * (1.0 - np.exp(-(wls - 332.0) / 8.0)))
    base_curve = (
        ramp
        + _gaussian(wls, 546.0, 22.0, 40.0)
        + _gaussian(wls, 631.0, 1.8, 175.0)
        + _gaussian(wls, 710.0, 28.0, 55.0)
        + _gaussian(wls, 745.0, 1.2, 85.0)
        + _gaussian(wls, 860.0, 1.2, 60.0)
    )
    history_data = _build_demo_shadows(rng, wls, ramp)
    live_ts = datetime(2026, 12, 17, 21, 27, 28, 124770)
    live_frames = [
        _make_demo_spectrum(
            wls,
            np.maximum(
                0.0,
                base_curve
                + rng.normal(0.0, 58.0, size=wls.size)
                + (_gaussian(wls, 631.0, 1.6, 190.0) if idx == 14 else 0.0),
            ),
            name=None,
            exposure_ms=25.0,
            ts=live_ts,
        )
        for idx in range(20)
    ]
    return history_data, live_frames


def _load_examples(examples_dir: Path = EXAMPLES_DIR) -> dict[str, Spectrum]:
    """Load all sample files in sorted order using registered loaders."""
    loaded: dict[str, Spectrum] = {}
    for path in sorted(examples_dir.iterdir()):
        if not path.is_file():
            continue
        spectrum, label = Loader.load(str(path))
        loaded[label] = spectrum
    return loaded


_FONTCONFIG_TEMPLATE = """<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
  <include ignore_missing="yes">/etc/fonts/fonts.conf</include>
  <match target="font">
    <edit name="antialias" mode="assign"><bool>true</bool></edit>
    <edit name="rgba" mode="assign"><const>none</const></edit>
    <edit name="hinting" mode="assign"><bool>true</bool></edit>
    <edit name="hintstyle" mode="assign"><const>hintslight</const></edit>
    <edit name="lcdfilter" mode="assign"><const>lcdnone</const></edit>
  </match>
</fontconfig>
"""


def _apply_xft_dpi(dpi: int) -> None:
    """Load deterministic DPI and grayscale Xft resources via xrdb."""
    resources = (
        f'Xft.dpi: {dpi}\n'
        'Xft.antialias: 1\n'
        'Xft.rgba: none\n'
        'Xft.hinting: 1\n'
        'Xft.hintstyle: hintslight\n'
        'Xft.lcdfilter: lcdnone\n'
    )
    try:
        subprocess.run(
            ['xrdb', '-nocpp', '-load'],
            input=resources,
            text=True,
            check=False,
            capture_output=True,
            timeout=2.0,
        )
    except (OSError, subprocess.SubprocessError):
        pass


@contextlib.contextmanager
def _grayscale_fontconfig() -> Iterator[Path]:
    """Temporarily point FONTCONFIG_FILE at a grayscale, slight-hinting config."""
    prev = os.environ.get('FONTCONFIG_FILE')
    with tempfile.TemporaryDirectory(prefix='tobes-fc-') as tmp_dir:
        conf_path = Path(tmp_dir) / 'fonts.conf'
        conf_path.write_text(_FONTCONFIG_TEMPLATE, encoding='utf-8')
        os.environ['FONTCONFIG_FILE'] = str(conf_path)
        try:
            yield conf_path
        finally:
            if prev is None:
                os.environ.pop('FONTCONFIG_FILE', None)
            else:
                os.environ['FONTCONFIG_FILE'] = prev


def configure_screenshot_fonts(
    root: tk.Tk,
    family: str = DEFAULT_FONT_FAMILY,
    size: int = DEFAULT_FONT_SIZE,
) -> None:
    """Pin standard Tk named fonts for cross-host screenshot reproducibility."""
    available = set(tkfont.names(root))
    for name in _UI_NAMED_FONTS:
        if name in available:
            tkfont.nametofont(name, root=root).configure(family=family, size=size)
    if 'TkFixedFont' in available:
        tkfont.nametofont('TkFixedFont', root=root).configure(
            family=DEFAULT_MONO_FONT_FAMILY,
            size=size,
        )


def create_screenshot_root(
    width: int,
    height: int,
    *,
    font_family: str = DEFAULT_FONT_FAMILY,
    font_size: int = DEFAULT_FONT_SIZE,
) -> tk.Tk:
    """Create an undecorated fixed-geometry Tk root window with pinned fonts."""
    root = create_hidpi_root()
    configure_screenshot_fonts(root, font_family, font_size)
    root.overrideredirect(True)
    root.geometry(f'{width}x{height}+0+0')
    root.update_idletasks()
    root.update()
    return root


def _isolated_settings() -> AppSettings:
    """Return AppSettings that disables all disk persistence and quit prompts."""
    return AppSettings(
        window_geometry_mode='off',
        remember_ui_state=False,
        save_graph_options=False,
        confirm_unsaved=False,
        auto_capture=False,
        icon_size='small',
    )


def _create_plot_gui(
    root: tk.Tk,
    *,
    initial_data: Mapping[str, Spectrum] | None = None,
    graph_type: GraphType = GraphType.SPECTRUM,
    spectrometer: Spectrometer | None = None,
    refresh_type: RefreshType = RefreshType.DISABLED,
) -> PlotGUI:
    """Construct an isolated PlotGUI that never touches user config directories."""
    settings = _isolated_settings()
    return PlotGUI(
        root=root,
        spectrometer=spectrometer,
        initial_data=dict(initial_data) if initial_data is not None else None,
        graph_type=graph_type,
        refresh_type=refresh_type,
        settings_store=_MemorySettingsStore(settings),
        graph_options_store=GraphOptionsStore(),
        window_state_store=WindowStateStore(),
        ui_state_store=UiStateStore(),
    )


def settle_ui(root: tk.Tk, canvas=None, *, pause_s: float = 0.03) -> None:
    """Flush Matplotlib and Tk layout/paint work before capturing X11 pixels."""
    if canvas is not None:
        canvas.draw()
    for _ in range(2):
        root.update_idletasks()
        root.update()
    if pause_s > 0:
        time.sleep(pause_s)
    root.update_idletasks()
    root.update()


def settle_plot_gui(root: tk.Tk, gui: PlotGUI) -> None:
    """Flush PlotGUI's Matplotlib canvas and Tk widgets."""
    settle_ui(root, gui._view.plot_area.plot_canvas)


def apply_graph_options(
    gui: PlotGUI,
    graph_type: GraphType,
    options_by_key: Mapping[str, Mapping[str, Any]],
) -> None:
    """Populate graph options store and remount the graph + option widgets cleanly."""
    graph_cls = graph_class_for_type(graph_type)
    specs = {spec.key: spec for spec in graph_cls.OPTION_PANELS}
    for key, overrides in options_by_key.items():
        if key not in specs:
            raise KeyError(f"Unknown option panel {key!r} for {graph_type.name}.")
        spec = specs[key]
        merged = spec.default_data
        merged.update(overrides)
        gui._graph_options_store.set(graph_type, spec, merged)
    if gui._graph_type == graph_type:
        gui._graph_type = None
    gui.action_set_graph_type(graph_type)


def find_uid_by_name(gui: PlotGUI, target: str) -> int:
    """Return history UID matching exact or case-insensitive prefix spectrum name."""
    lower = target.lower()
    for item in gui._state.history:
        name = item.spectrum.name or ''
        if name == target:
            return item.uid
    for item in gui._state.history:
        name = (item.spectrum.name or '').lower()
        if name.startswith(lower) or lower in name:
            return item.uid
    available = [item.spectrum.name for item in gui._state.history]
    raise LookupError(f"Spectrum {target!r} not found in history: {available}")


def set_only_visible(gui: PlotGUI, names: Sequence[str], *, current: str) -> None:
    """Hide all history spectra except ``names`` and select ``current``."""
    all_uids = [item.uid for item in gui._state.history]
    keep_uids = [find_uid_by_name(gui, name) for name in names]
    gui.action_select([find_uid_by_name(gui, current)])
    gui.action_visibility_change(all_uids, mode='unset')
    gui.action_visibility_change(keep_uids, mode='set')


def open_history_panel(root: tk.Tk, gui: PlotGUI, sash: int = DEFAULT_HISTORY_SASH) -> None:
    """Show the history panel at a clean width so names are readable."""
    gui.action_show_history_panel(True)
    root.update_idletasks()
    gui._view.set_history_sash(sash)
    root.update_idletasks()


def hover_plot(root: tk.Tk, gui: PlotGUI, x_val: float, y_val: float | None = None) -> None:
    """Synthesize a Matplotlib hover event on ``gui``'s active graph cursor."""
    settle_plot_gui(root, gui)
    axis = gui._graph._axis
    effective_y = y_val if y_val is not None else float(np.mean(axis.get_ylim()))
    px, py = axis.transData.transform((x_val, effective_y))
    event = SimpleNamespace(inaxes=axis, xdata=x_val, ydata=effective_y, x=px, y=py)
    if gui._graph.on_motion(event):
        gui._graph.redraw_cursor()
    settle_ui(root, canvas=None, pause_s=0.02)


@dataclass(frozen=True)
class ShotContext:
    """Runtime inputs passed to every screenshot recipe."""

    grabber: X11WindowGrabber
    width: int
    height: int
    examples: Mapping[str, Spectrum]
    font_family: str = DEFAULT_FONT_FAMILY
    font_size: int = DEFAULT_FONT_SIZE
    history_sash: int = DEFAULT_HISTORY_SASH


@dataclass(frozen=True)
class ShotSpec:
    """Declarative metadata for one generated screenshot or APNG."""

    name: str
    filename: str
    frame_count: int
    durations_ms: tuple[int, ...] | int
    description: str
    runner: Callable[[ShotContext], list[Image.Image]]


def _enforce_geometry(root: tk.Tk, width: int, height: int) -> None:
    """Re-apply undecorated geometry after GUI init overrides default size."""
    root.geometry(f'{width}x{height}+0+0')
    root.update_idletasks()
    root.update()


def _run_plot_shot(
    ctx: ShotContext,
    *,
    graph_type: GraphType,
    configure: Callable[[tk.Tk, PlotGUI], list[Image.Image]],
    live: tuple[Mapping[str, Spectrum], Spectrometer] | None = None,
) -> list[Image.Image]:
    """Create an isolated PlotGUI window, run ``configure``, and clean up."""
    root = create_screenshot_root(
        ctx.width,
        ctx.height,
        font_family=ctx.font_family,
        font_size=ctx.font_size,
    )
    if live is None:
        initial_data = ctx.examples
        spectrometer = None
        refresh_type = RefreshType.DISABLED
    else:
        initial_data, spectrometer = live
        refresh_type = RefreshType.NONE
    gui = _create_plot_gui(
        root,
        initial_data=initial_data,
        graph_type=graph_type,
        spectrometer=spectrometer,
        refresh_type=refresh_type,
    )
    _enforce_geometry(root, ctx.width, ctx.height)
    try:
        return configure(root, gui)
    finally:
        gui.close()


def _shot_spectrum(ctx: ShotContext) -> list[Image.Image]:
    def _cfg(root: tk.Tk, gui: PlotGUI) -> list[Image.Image]:
        gui.action_select([find_uid_by_name(gui, 'early sunset')])
        gui._update_status('File load: success=17, invalid=0')
        hover_plot(root, gui, 600.0)
        return [ctx.grabber.grab(root, ctx.width, ctx.height)]

    return _run_plot_shot(ctx, graph_type=GraphType.SPECTRUM, configure=_cfg)


def _shot_cie1976ucs(ctx: ShotContext) -> list[Image.Image]:
    def _cfg(root: tk.Tk, gui: PlotGUI) -> list[Image.Image]:
        open_history_panel(root, gui, ctx.history_sash)
        gui.action_select([find_uid_by_name(gui, 'early sunset')])
        gui._update_status('File load: success=17, invalid=0')
        settle_plot_gui(root, gui)
        return [ctx.grabber.grab(root, ctx.width, ctx.height)]

    return _run_plot_shot(ctx, graph_type=GraphType.CIE1976UCS, configure=_cfg)


def _shot_cie1931_shadows(ctx: ShotContext) -> list[Image.Image]:
    def _cfg(root: tk.Tk, gui: PlotGUI) -> list[Image.Image]:
        open_history_panel(root, gui, ctx.history_sash)
        apply_graph_options(
            gui,
            GraphType.CIE1931,
            {
                'display': {
                    'show_shadows': True,
                    'show_bb_locus': True,
                    'show_isotherms': True,
                },
            },
        )
        gui.action_select([find_uid_by_name(gui, 'halogen light')])
        gui._update_status('File load: success=17, invalid=0')
        hover_plot(root, gui, 0.6385, 0.3351)
        return [ctx.grabber.grab(root, ctx.width, ctx.height)]

    return _run_plot_shot(ctx, graph_type=GraphType.CIE1931, configure=_cfg)


def _shot_cie1931_analytical(ctx: ShotContext) -> list[Image.Image]:
    def _cfg(root: tk.Tk, gui: PlotGUI) -> list[Image.Image]:
        open_history_panel(root, gui, ctx.history_sash)
        gui.action_show_graph_options_panel(True)
        set_only_visible(
            gui,
            ('Candle on 320', 'Christmas light', 'random sun spectra 330P'),
            current='random sun spectra 330P',
        )
        gui._update_status('Ready.')
        configs = (
            {
                'display': {
                    'show_legend': True,
                    'show_shadows': True,
                    'show_bb_locus': False,
                    'show_isotherms': False,
                },
                'gamut': {'srgb': True, 'adobe_rgb': True, 'show_hull': True},
                'illuminants': {'d65': True},
            },
            {
                'display': {
                    'show_legend': True,
                    'show_shadows': True,
                    'show_bb_locus': True,
                    'show_isotherms': True,
                },
                'gamut': {'srgb': True, 'adobe_rgb': True, 'show_hull': True},
                'illuminants': {'d65': True, 'd50': True},
            },
            {
                'display': {
                    'show_legend': True,
                    'show_shadows': True,
                    'show_bb_locus': False,
                    'show_isotherms': False,
                },
                'gamut': {
                    'srgb': True,
                    'dci_p3': True,
                    'bt2020': True,
                    'show_hull': True,
                },
                'illuminants': {'d65': True, 'a': True},
            },
        )
        frames: list[Image.Image] = []
        for opts in configs:
            apply_graph_options(gui, GraphType.CIE1931, opts)
            settle_plot_gui(root, gui)
            frames.append(ctx.grabber.grab(root, ctx.width, ctx.height))
        return frames

    return _run_plot_shot(ctx, graph_type=GraphType.CIE1931, configure=_cfg)


def _shot_cri(ctx: ShotContext) -> list[Image.Image]:
    def _cfg(root: tk.Tk, gui: PlotGUI) -> list[Image.Image]:
        open_history_panel(root, gui, ctx.history_sash)
        gui.action_select([find_uid_by_name(gui, 'early sunset')])
        gui._update_status('File load: success=17, invalid=0')
        settle_plot_gui(root, gui)
        return [ctx.grabber.grab(root, ctx.width, ctx.height)]

    return _run_plot_shot(ctx, graph_type=GraphType.CRI, configure=_cfg)


def _shot_tm30(ctx: ShotContext) -> list[Image.Image]:
    def _cfg(root: tk.Tk, gui: PlotGUI) -> list[Image.Image]:
        open_history_panel(root, gui, ctx.history_sash)
        gui.action_select([find_uid_by_name(gui, 'early sunset')])
        gui._update_status('File load: success=17, invalid=0')
        settle_plot_gui(root, gui)
        return [ctx.grabber.grab(root, ctx.width, ctx.height)]

    return _run_plot_shot(ctx, graph_type=GraphType.TM30, configure=_cfg)


def _prepare_ces(root: tk.Tk, gui: PlotGUI, history_sash: int) -> None:
    open_history_panel(root, gui, history_sash)
    gui.action_show_graph_options_panel(True)
    gui.action_reference_change([find_uid_by_name(gui, 'overcast flame-s-vis-nir-es')], 'set')
    gui.action_select([find_uid_by_name(gui, 'random sun spectra 330P')])
    gui._update_status('Ready.')


def _shot_ces_swatch(ctx: ShotContext) -> list[Image.Image]:
    def _cfg(root: tk.Tk, gui: PlotGUI) -> list[Image.Image]:
        _prepare_ces(root, gui, ctx.history_sash)
        frames: list[Image.Image] = []
        refs = (
            {'ref_mode': 'blackbody', 'blackbody_temp': 2026, 'adapt': True},
            {'ref_mode': 'auto', 'adapt': True},
        )
        for ref_opts in refs:
            apply_graph_options(
                gui,
                GraphType.CES,
                {'ces': {'mode': 'swatches'}, 'tm30_reference': ref_opts},
            )
            settle_plot_gui(root, gui)
            frames.append(ctx.grabber.grab(root, ctx.width, ctx.height))
        return frames

    return _run_plot_shot(ctx, graph_type=GraphType.CES, configure=_cfg)


def _shot_ces_bars(ctx: ShotContext) -> list[Image.Image]:
    def _cfg(root: tk.Tk, gui: PlotGUI) -> list[Image.Image]:
        _prepare_ces(root, gui, ctx.history_sash)
        apply_graph_options(
            gui,
            GraphType.CES,
            {
                'ces': {'mode': 'bars'},
                'tm30_reference': {
                    'ref_mode': 'blackbody',
                    'blackbody_temp': 2026,
                    'adapt': True,
                },
            },
        )
        hover_plot(root, gui, 57.0)
        return [ctx.grabber.grab(root, ctx.width, ctx.height)]

    return _run_plot_shot(ctx, graph_type=GraphType.CES, configure=_cfg)


def _shot_overlay_noref_log(ctx: ShotContext) -> list[Image.Image]:
    def _cfg(root: tk.Tk, gui: PlotGUI) -> list[Image.Image]:
        open_history_panel(root, gui, ctx.history_sash)
        set_only_visible(
            gui,
            ('early sunset', 'halogen light', 'lcd screen'),
            current='halogen light',
        )
        apply_graph_options(
            gui,
            GraphType.OVERLAY,
            {'y_axis': {'scale': 'log'}},
        )
        gui._update_status('File load: success=17, invalid=0')
        hover_plot(root, gui, 633.0)
        return [ctx.grabber.grab(root, ctx.width, ctx.height)]

    return _run_plot_shot(ctx, graph_type=GraphType.OVERLAY, configure=_cfg)


def _shot_overlay(ctx: ShotContext) -> list[Image.Image]:
    def _cfg(root: tk.Tk, gui: PlotGUI) -> list[Image.Image]:
        open_history_panel(root, gui, ctx.history_sash)
        gui.action_show_graph_options_panel(True)
        set_only_visible(
            gui,
            ('Candle on 330P', 'Christmas light', 'random sun spectra 330P'),
            current='random sun spectra 330P',
        )
        gui.action_reference_change([find_uid_by_name(gui, 'random sun spectra 330P')], 'set')
        gui._update_status('File load: success=17, invalid=0')
        modes = (
            {'mode': 'match', 'wavelength': 550.0, 'delta': 0.0},
            {'mode': 'ratio', 'wavelength': 550.0, 'delta': 0.0},
            {'mode': 'peak', 'wavelength': 550.0, 'delta': 0.0},
            {'mode': 'difference', 'wavelength': 550.0, 'delta': 0.0},
        )
        frames: list[Image.Image] = []
        for ref_scale in modes:
            apply_graph_options(
                gui,
                GraphType.OVERLAY,
                {
                    'y_axis': {'mode': 'global'},
                    'display': {'show_legend': True},
                    'reference_scale': ref_scale,
                },
            )
            settle_plot_gui(root, gui)
            frames.append(ctx.grabber.grab(root, ctx.width, ctx.height))
        return frames

    return _run_plot_shot(ctx, graph_type=GraphType.OVERLAY, configure=_cfg)


def _push_live_frames(gui: PlotGUI, frames: Sequence[Spectrum]) -> None:
    for frame in frames:
        gui._process_spectrum(frame, usable=True)


def _shot_capture_tools(ctx: ShotContext) -> list[Image.Image]:
    history_data, live_frames = _make_demo_live_spectra()
    spectrometer = DemoLiveSpectrometer()

    def _cfg(root: tk.Tk, gui: PlotGUI) -> list[Image.Image]:
        open_history_panel(root, gui, ctx.history_sash)
        gui.action_show_capture_options_panel(True)
        apply_graph_options(gui, GraphType.LINE, {'display': {'show_shadows': True}})
        sampling = gui._view.capture.sampling_control

        steps = (
            ('avg', 1, live_frames[-1:]),
            ('avg', 20, live_frames),
            ('max', 20, live_frames),
        )
        frames: list[Image.Image] = []
        for mode, count, batch in steps:
            sampling._num_samples_spinbox.set(count)
            sampling._mode.set(mode)
            gui._pipeline.reset()
            _push_live_frames(gui, batch)
            gui.action_show_live_capture()
            gui._update_status('Capture stopped.')
            hover_plot(root, gui, 696.0)
            frames.append(ctx.grabber.grab(root, ctx.width, ctx.height))
        return frames

    return _run_plot_shot(
        ctx,
        graph_type=GraphType.LINE,
        configure=_cfg,
        live=(history_data, spectrometer),
    )


def _shot_wlc_bigger(ctx: ShotContext) -> list[Image.Image]:
    cali_path = EXAMPLES_DIR / 'cali-sample.json'
    spectrometer = _QuietWlcSpectrometer(str(cali_path))
    spectrometer.property_set('randomize_by', 0.0)
    raw_spec, _label = Loader.load(f'json:{cali_path}')
    fixed_spec = replace(
        copy.deepcopy(raw_spec),
        ts=datetime(2026, 10, 9, 20, 56, 28, 233365),
    )

    root = create_screenshot_root(
        ctx.width,
        ctx.height,
        font_family=ctx.font_family,
        font_size=ctx.font_size,
    )
    gui = WavelengthCalibrationGUI(
        root,
        spectrometer,
        window_geometry_mode='off',
        window_state_store=WindowStateStore(),
    )
    _enforce_geometry(root, ctx.width, ctx.height)
    try:
        gui._acquisition.set_refresh_type(RefreshType.NONE)
        gui._ui_elements.capture_button.config(text='Capture')
        gui._ui_elements.sampling_control._num_samples_spinbox.set(2)
        gui._ui_elements.reference_match_control._delta_plus_spinbox.set(2.0)
        gui._ui_elements.reference_match_control._delta_minus_spinbox.set(2.0)
        gui._ui_elements.peak_detection_control._prominence_spinbox.set(1)
        gui._ui_elements.peak_detection_control._distance_spinbox.set(1)
        gui._ui_elements.peak_detection_control._window_length_spinbox.set(20)
        gui._ui_elements.smoothing_control._width_spinbox.set(1)
        gui._ui_elements.smoothing_control._mode.set('gaussian')

        slc = _find_strong_lines_control(root)
        if slc is None:
            raise LookupError("StrongLinesControl widget not found.")
        slc._persistent_only.set(True)
        slc._intensity.set(10)
        for elem in ('Ar', 'H', 'He', 'Ne'):
            slc._vars[elem].set(True)
        slc._change_cb()

        gui._process_spectrum(fixed_spec, usable=True)
        gui._process_spectrum(fixed_spec, usable=True)
        gui._detect_peaks()

        cal_points = (
            (121, 388.864560),
            (662, 585.248790),
            (1148, 750.386900),
            (1188, 763.510600),
            (1285, 794.817600),
            (1306, 801.478600),
            (1337, 811.290120),
        )
        for pixel, wl in cal_points:
            gui._add_calibration_point(pixel, wl)

        settle_ui(root, gui._ui_elements.plot_canvas)
        gui._on_motion(SimpleNamespace(xdata=583.563101))
        settle_ui(root, gui._ui_elements.plot_canvas)
        return [ctx.grabber.grab(root, ctx.width, ctx.height)]
    finally:
        gui.close()


def _find_strong_lines_control(widget: tk.Misc):
    """Locate StrongLinesControl child widget inside WavelengthCalibrationGUI."""
    from tobes_ui.controls.strong_lines import StrongLinesControl  # pylint: disable=import-outside-toplevel

    for child in widget.winfo_children():
        if isinstance(child, StrongLinesControl):
            return child
        found = _find_strong_lines_control(child)
        if found is not None:
            return found
    return None


SHOT_SPECS: tuple[ShotSpec, ...] = (
    ShotSpec(
        'spectrum',
        'spectrum.png',
        1,
        DEFAULT_DURATION_MS,
        'Default spectrum graph with cursor readout',
        _shot_spectrum,
    ),
    ShotSpec(
        'cie1976ucs',
        'cie1976ucs.png',
        1,
        DEFAULT_DURATION_MS,
        'CIE1976UCS locus graph with history open',
        _shot_cie1976ucs,
    ),
    ShotSpec(
        'cie1931-shadows',
        'cie1931-shadows.png',
        1,
        DEFAULT_DURATION_MS,
        'CIE1931 locus with shadows, blackbody curve, and isotherms',
        _shot_cie1931_shadows,
    ),
    ShotSpec(
        'cie1931-analytical',
        'cie1931-analytical.png',
        3,
        DEFAULT_DURATION_MS,
        'CIE1931 analytical bench cycling gamuts and illuminants (APNG)',
        _shot_cie1931_analytical,
    ),
    ShotSpec(
        'cri',
        'cri.png',
        1,
        DEFAULT_DURATION_MS,
        'CRI bar chart graph',
        _shot_cri,
    ),
    ShotSpec(
        'tm30',
        'tm30.png',
        1,
        DEFAULT_DURATION_MS,
        'TM-30-18 color vector graphic',
        _shot_tm30,
    ),
    ShotSpec(
        'ces-swatch',
        'ces-swatch.png',
        2,
        DEFAULT_DURATION_MS,
        'CES color swatches comparing Blackbody 2026 K vs Auto reference (APNG)',
        _shot_ces_swatch,
    ),
    ShotSpec(
        'ces-bars',
        'ces-bars.png',
        1,
        DEFAULT_DURATION_MS,
        'CES fidelity bars with CES57 hover readout',
        _shot_ces_bars,
    ),
    ShotSpec(
        'overlay-noref-log',
        'overlay-noref-log.png',
        1,
        DEFAULT_DURATION_MS,
        'Log-scale overlay of three spectra with cursor readout',
        _shot_overlay_noref_log,
    ),
    ShotSpec(
        'overlay',
        'overlay.png',
        4,
        DEFAULT_DURATION_MS,
        'Overlay Transform panel cycling match, ratio, peak, and difference (APNG)',
        _shot_overlay,
    ),
    ShotSpec(
        'capture-tools',
        'capture-tools.png',
        3,
        CAPTURE_DURATION_MS,
        'Live capture panel cycling Avg(1), Avg(20), and Max(20) (APNG)',
        _shot_capture_tools,
    ),
    ShotSpec(
        'wlc-bigger',
        'wlc-bigger.png',
        1,
        DEFAULT_DURATION_MS,
        'Wavelength calibration UI with strong lines and polynomial fit',
        _shot_wlc_bigger,
    ),
)

SHOTS_BY_NAME: dict[str, ShotSpec] = {spec.name: spec for spec in SHOT_SPECS}


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description='Generate deterministic PNG and APNG screenshots of tobes-ui.'
    )
    parser.add_argument(
        '--output-dir',
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f'Output directory (default: {DEFAULT_OUTPUT_DIR})',
    )
    parser.add_argument(
        '--only',
        nargs='+',
        metavar='NAME',
        help='Generate only the named screenshot(s)',
    )
    parser.add_argument(
        '--list',
        action='store_true',
        help='List registered screenshot names and exit',
    )
    parser.add_argument(
        '--width',
        type=int,
        default=DEFAULT_WIDTH,
        help=f'Window width in pixels (default: {DEFAULT_WIDTH})',
    )
    parser.add_argument(
        '--height',
        type=int,
        default=DEFAULT_HEIGHT,
        help=f'Window height in pixels (default: {DEFAULT_HEIGHT})',
    )
    parser.add_argument(
        '--dpi',
        type=int,
        default=DEFAULT_DPI,
        help=f'Xft DPI to apply via xrdb (default: {DEFAULT_DPI})',
    )
    parser.add_argument(
        '--font-family',
        default=DEFAULT_FONT_FAMILY,
        help=f'Tk UI font family to pin (default: {DEFAULT_FONT_FAMILY!r})',
    )
    parser.add_argument(
        '--font-size',
        type=int,
        default=DEFAULT_FONT_SIZE,
        help=f'Tk UI font size in points (default: {DEFAULT_FONT_SIZE})',
    )
    parser.add_argument(
        '--static-only',
        action='store_true',
        help='Save only the first frame of multi-frame APNG shots',
    )
    parser.add_argument(
        '--suffix',
        default='',
        help='Suffix inserted before .png in output filenames (e.g. _dpi144)',
    )
    parser.add_argument(
        '--strict-warnings',
        action=argparse.BooleanOptionalAction,
        default=True,
        help='Treat UserWarning and RuntimeWarning as errors (default: enabled)',
    )
    return parser.parse_args(argv)


def _select_shots(only: Sequence[str] | None) -> list[ShotSpec]:
    if not only:
        return list(SHOT_SPECS)
    unknown = [name for name in only if name not in SHOTS_BY_NAME]
    if unknown:
        valid = ', '.join(SHOTS_BY_NAME)
        raise SystemExit(
            f"Unknown screenshot name(s): {', '.join(unknown)}. Valid names: {valid}"
        )
    return [SHOTS_BY_NAME[name] for name in only]


@dataclass(frozen=True)
class RenderConfig:  # pylint: disable=too-many-instance-attributes
    """Window geometry, DPI, font, and output policy for screenshot generation."""

    width: int = DEFAULT_WIDTH
    height: int = DEFAULT_HEIGHT
    dpi: int = DEFAULT_DPI
    font_family: str = DEFAULT_FONT_FAMILY
    font_size: int = DEFAULT_FONT_SIZE
    static_only: bool = False
    suffix: str = ''
    strict_warnings: bool = True


def _output_filename(filename: str, suffix: str) -> str:
    if not suffix:
        return filename
    path = Path(filename)
    return f'{path.stem}{suffix}{path.suffix}'


def _render_single_shot(
    spec: ShotSpec,
    ctx: ShotContext,
    output_dir: Path,
    cfg: RenderConfig,
) -> Path:
    t0 = time.monotonic()
    frames = spec.runner(ctx)
    if cfg.static_only:
        frames = frames[:1]
    out_path = output_dir / _output_filename(spec.filename, cfg.suffix)
    save_frames(out_path, frames, spec.durations_ms)
    elapsed = time.monotonic() - t0
    kind = 'APNG' if len(frames) > 1 else 'PNG'
    size_kb = out_path.stat().st_size / 1024.0
    print(
        f"Wrote {out_path.name:28s} [{kind}, {len(frames)}f, "
        f"{size_kb:6.1f} KiB, {elapsed:4.2f}s]"
    )
    return out_path


def generate_shots(
    shots: Sequence[ShotSpec],
    output_dir: Path,
    config: RenderConfig | None = None,
) -> list[Path]:
    """Generate the requested screenshots into ``output_dir`` and return written paths."""
    cfg = RenderConfig() if config is None else config
    matplotlib.use('TkAgg')
    examples = _load_examples()
    with warnings.catch_warnings():
        if cfg.strict_warnings:
            warnings.simplefilter('error', UserWarning)
            warnings.simplefilter('error', RuntimeWarning)
        with _grayscale_fontconfig(), X11WindowGrabber() as grabber:
            # Apply Xft resources while an X11 client is connected so Xvfb does not reset them.
            _apply_xft_dpi(cfg.dpi)
            ctx = ShotContext(
                grabber=grabber,
                width=cfg.width,
                height=cfg.height,
                examples=examples,
                font_family=cfg.font_family,
                font_size=cfg.font_size,
                history_sash=history_sash_for_dpi(cfg.dpi),
            )
            return [_render_single_shot(spec, ctx, output_dir, cfg) for spec in shots]


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    if args.list:
        for spec in SHOT_SPECS:
            kind = f'APNG ({spec.frame_count} frames)' if spec.frame_count > 1 else 'PNG (static)'
            print(f'{spec.name:20s} {spec.filename:24s} {kind:16s} {spec.description}')
        return 0
    selected = _select_shots(args.only)
    generate_shots(
        selected,
        args.output_dir,
        RenderConfig(
            width=args.width,
            height=args.height,
            dpi=args.dpi,
            font_family=args.font_family,
            font_size=args.font_size,
            static_only=args.static_only,
            suffix=args.suffix,
            strict_warnings=args.strict_warnings,
        ),
    )
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
