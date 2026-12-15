"""Nice UI for various spectrometers"""

# pylint: disable=too-many-statements,too-many-branches

import argparse
import atexit
from enum import Enum
import glob
import json
import logging
import os
import pprint
import signal
import sys
import tkinter as tk

import matplotlib
from matplotlib.backend_tools import default_toolbar_tools

from tobes_ui.app_settings import DEFAULT_FILE_TEMPLATE, DEFAULT_HISTORY_SIZE
from tobes_ui.loader import Loader
import tobes_ui.loaders
from tobes_ui.logger import LogLevel, configure_logging, LOGGER
from tobes_ui.plot import RefreshableSpectralPlot
from tobes_ui.spectrometer import ExposureMode, Spectrometer
import tobes_ui.spectrometers
from tobes_ui.types import GraphType, RefreshType
from tobes_ui.wavelength_calibration import WavelengthCalibrationGUI
from tobes_ui.new_plot import PlotGUI

# pylint: disable=broad-exception-caught

# Remove all tools by default (ouch)
default_toolbar_tools.clear()


class ToolMode(Enum):
    """ToolMode in which to operate"""
    PLOT = "Plot spectrum"
    WLC = "Wavelength Calibration"
    PLOT_NEW = "Plot spectrum (new)"

    def __init__(self, desc: str):
        self.desc = desc

    def __str__(self):
        """Convert to readable string"""
        return f'{self.name.lower()} ({self.desc}'


def parse_args():
    """Parse the arguments for the cli"""
    parser = argparse.ArgumentParser(description="Totally Bearable Spectrometer UI")

    # Somewhat optional argument: input file
    types = []
    registered = ', '.join(Spectrometer.spectrometer_types())
    unavailable = ', '.join(tobes_ui.spectrometers.failed_plugins().keys())
    if registered:
        types.append(f"registered types: {registered}")
    if unavailable:
        types.append(f"unavailable: {unavailable}")

    parser.add_argument('input_device', nargs='?', default=None,
                        help=("Spectrometer device (dev:string); "
                              f"; e.g. /dev/ttyUSB0, or type:/dev/foo ({'; '.join(types)})"))

    # Exposure: either 'auto' or number of milliseconds
    def exposure_type(value):
        err = "Exposure must be 'auto' or a positive number"
        if value == 'auto':
            return value
        try:
            fvalue = float(value)
            if fvalue < 0.001:
                raise argparse.ArgumentTypeError(err)
            return fvalue
        except ValueError as exc:
            raise argparse.ArgumentTypeError(err) from exc

    parser.add_argument(
        '-b', '--backends',
        action='store_true',
        help="List all spectrometer backends and exit"
    )

    parser.add_argument(
        '-p', '--properties',
        action='store_true',
        help="List all spectrometer properties and exit"
    )

    parser.add_argument(
        '-L', '--loaders',
        action='store_true',
        help="List all file loaders and exit"
    )

    parser.add_argument(
        '-e', '--exposure',
        type=exposure_type,
        default='auto',
        help="Exposure time in milliseconds (positive number) or 'auto' (default: auto)"
    )

    graph_opts_group = parser.add_mutually_exclusive_group()

    graph_opts_group.add_argument(
        '-q', '--quick-graph',
        action='store_true',
        help="Enable quick (LINE) graph mode"
    )

    def graph_type(value):
        try:
            return GraphType[value.upper()]
        except KeyError as exc:
            raise argparse.ArgumentTypeError(f"Invalid graph type {value}") from exc

    graph_opts_group.add_argument(
        '-t', '--graph_type',
        type=graph_type,
        default=GraphType.SPECTRUM,
        help=f"Graph type ({', '.join([e.name for e in GraphType])}) (default SPECTRUM)"
    )

    refresh_opts_group = parser.add_mutually_exclusive_group()

    refresh_opts_group.add_argument(
        '-o', '--oneshot',
        action='store_true',
        help="One shot mode (single good capture)"
    )

    refresh_opts_group.add_argument(
        '-n', '--no-refresh',
        action='store_true',
        help="Start without refresh"
    )

    default_template = DEFAULT_FILE_TEMPLATE
    template_with_name = '{name}-{timestamp_full}{graph_type}'
    parser.add_argument(
        '-f', '--file_template',
        default=None,
        help=f"File template (without .ext) for data export (default: '{default_template}')," +
            f" '{template_with_name}' might be also useful"
    )

    types = []
    registered = ', '.join(Loader.loader_types())
    unavailable = ', '.join(tobes_ui.loaders.failed_plugins().keys())
    if registered:
        types.append(f"loaders: {registered}")
    if unavailable:
        types.append(f"unavailable: {unavailable}")
    parser.add_argument(
        '-d', '--data',
        default=None,
        nargs='*',
        help=f'File(s) to load for viewing (disables data refresh); ({"; ".join(types)})'
    )

    parser.add_argument(
        '-s', '--history-size',
        type=int,
        default=None,
        dest='history_size',
        help=f'Size of the measurement history (default: {DEFAULT_HISTORY_SIZE})'
    )

    def log_level(value):
        try:
            return LogLevel[value.upper()]
        except KeyError as exc:
            raise argparse.ArgumentTypeError(f"Invalid log level {value}") from exc

    parser.add_argument(
        '-l', '--log-level',
        type=log_level,
        default=LogLevel.WARN,
        help=f'Logging level to configure: {", ".join(e.name for e in LogLevel)} (default WARN)'
    )

    parser.add_argument(
        '--log-file',
        type=str,
        default=None,
        help='Logfile to write to (defaults to none (=console))'
    )

    def tool_mode(value):
        try:
            return ToolMode[value.upper()]
        except KeyError as exc:
            raise argparse.ArgumentTypeError(f"Invalid mode {value}") from exc

    parser.add_argument(
        '-m', '--mode',
        type=tool_mode,
        default=ToolMode.PLOT,
        help=f'Mode to run in: {", ".join(e.name for e in ToolMode)} (default PLOT)'
    )

    def property_val(raw):
        try:
            name, value = raw.split('=', 1)
            return (name, value)
        except Exception as ex:
            raise argparse.ArgumentTypeError(f"Invalid property: '{raw}', need: key=value") from ex

    parser.add_argument(
        '-x', '--set-property',
        type=property_val,
        action="append",
        default=[],
        help='Property to set on spectrometer: name=value (can be repeated)'
    )

    return parser.parse_args()

def _init_meter(meter, argv):
    basic_info = meter.basic_info
    if 'TorchBearer' in str(basic_info.device_type) and not basic_info.device_id.startswith('Y'):
        print(f'Warning: only tested on Y21B*, this is {basic_info.device_id}')

    try:
        if argv.exposure == 'auto':
            meter.property_set('exposure_mode', ExposureMode.AUTOMATIC)
        else:
            exposure_us = int(argv.exposure * 1000)
            limits = meter.property_info('exposure_time')
            if limits:
                if limits['min'] <= exposure_us <= limits['max']:
                    pass
                else:
                    mi = limits['min'] / 1000
                    e_ms = exposure_us / 1000
                    ma = limits['max'] / 1000
                    raise ValueError(f'exposure_time is out of bounds: {mi} <= [{e_ms}] <= {ma}')
            meter.properties_set_many({
                'exposure_mode': ExposureMode.MANUAL,
                'exposure_time': int(argv.exposure * 1000),
            })
    except ValueError as ex:
        print(f'Error: failed to set properties: {ex}')
        LOGGER.debug("exception", exc_info=True)
        sys.exit(1)

    print("Exposure mode:", meter.property_get('exposure_mode'))
    print("Exposure time:", meter.property_get('exposure_time'), 'μs')

    basic_info = meter.basic_info
    print("Device basic info: ")
    pprint.pprint(basic_info)


def _shutdown_signal_handler(_signum, _frame):
    """Trigger graceful shutdown by unwinding the stack instead of cleaning up reentrantly."""
    raise SystemExit(0)


def _run_tk_gui(root, gui, meter=None):
    """Run the Tk event loop and ensure the GUI is closed cleanly on exit."""
    if meter is not None:
        atexit.unregister(meter.cleanup)
    try:
        root.mainloop()
    finally:
        gui.close()


def _install_signal_handlers():
    """Install process signal handlers for graceful shutdown and debug logging."""
    signal.signal(signal.SIGINT, _shutdown_signal_handler)
    signal.signal(signal.SIGTERM, _shutdown_signal_handler)

    def usr1_handler(_signum, _frame):
        """USR1 signal handler -- enable debug logging"""
        print('enabling debug logging...')
        LOGGER.setLevel(logging.DEBUG)

    if 'SIGUSR1' in dir(signal):
        # Doesn't work on windows
        signal.signal(signal.SIGUSR1, usr1_handler)


def main():  # pylint: disable=too-many-locals
    """Zee main(), like in C"""
    argv = parse_args()

    configure_logging(argv.log_level, argv.log_file)
    print(f'Logging for tobes-ui configured at: {argv.log_level}')

    if argv.backends:
        print("Available backends:")
        types =  ', '.join(Spectrometer.spectrometer_types())
        print(types)
        print("")

        u_b = tobes_ui.spectrometers.failed_plugins()
        if u_b:
            print("Unavailable backends:")
            for name, reason in u_b.items():
                print(f"{name}:\n\t{reason}")

        if argv.loaders:
            print("")
        else:
            sys.exit(0)

    if argv.loaders:
        print("Available loaders:")
        types =  ', '.join(Loader.loader_types())
        print(types)
        print("")

        u_l = tobes_ui.loaders.failed_plugins()
        if u_l:
            print("Unavailable loaders:")
            for name, reason in u_l.items():
                print(f"{name}:\n\t{reason}")
        sys.exit(0)

    _install_signal_handlers()

    if argv.input_device:
        try:
            meter = Spectrometer.create(argv.input_device)
        except Exception as spec_ex:
            LOGGER.debug("exception", exc_info=True)
            print(f"Couldn't init spectrometer: {spec_ex}")
            sys.exit(1)

        atexit.register(meter.cleanup)
        _init_meter(meter, argv)
    else:
        meter = None

    if argv.set_property:
        if meter is None:
            print('No spectrometer, no properties to set.')
            sys.exit(1)
        give_up = False
        for name, value in argv.set_property:
            try:
                meter.property_set(name, value)
            except Exception as exc:
                print(f'Failed to set "{name}": {exc}')
                give_up = True
        if give_up:
            sys.exit(2)

    if argv.properties:
        if meter is None:
            print('No spectrometer, no properties.')
            sys.exit(1)
        print('Properties:')
        for prop in meter.properties_list():
            name = prop.pop('name')
            print()
            print(f'- {name} = {meter.property_get(name)}')
            prop.pop('on_change')
            print(f'  {prop}')
        print()
        sys.exit(0)

    data = {}
    if argv.data:
        files = []
        for file_pattern in argv.data:
            matches = glob.glob(os.path.expanduser(file_pattern))
            if matches:
                LOGGER.debug('Expanded %s to %s', file_pattern, matches)
                files.extend(matches)
            else:
                files.extend([file_pattern])
        for filename in files:
            try:
                spectrum, fn = Loader.load(filename)
                data[fn] = spectrum
            except (OSError, ValueError, json.decoder.JSONDecodeError) as exc:
                print(f"File '{filename}' couldn't be parsed, skipping: {exc}")

    if not argv.input_device:
        refresh = RefreshType.DISABLED
    elif argv.no_refresh:
        refresh = RefreshType.NONE
    elif argv.oneshot:
        refresh = RefreshType.ONESHOT
    else:
        refresh = RefreshType.CONTINUOUS

    matplotlib.use("TkAgg")

    match argv.mode:
        case ToolMode.PLOT:
            app = RefreshableSpectralPlot(
                    data,
                    refresh_func=meter.stream_data if meter else None,
                    graph_type=GraphType.LINE if argv.quick_graph else argv.graph_type,
                    refresh_type=refresh,
                    file_template=(
                        DEFAULT_FILE_TEMPLATE
                        if argv.file_template is None
                        else argv.file_template
                    ),
                    history_size=(
                        DEFAULT_HISTORY_SIZE
                        if argv.history_size is None
                        else argv.history_size
                    ))
            app.start_plot()
        case ToolMode.WLC:
            if meter is None:
                print('Wavelength calibration requires an input device (spectrometer).')
                sys.exit(1)
            if not meter.supports_wavelength_calibration():
                print("Spectrometer doesn't support WL calibration.")
                sys.exit(2)
            root = tk.Tk()
            gui = WavelengthCalibrationGUI(root, meter)
            _run_tk_gui(root, gui, meter=meter)
        case ToolMode.PLOT_NEW:
            root = tk.Tk()
            gui = PlotGUI(root,
                          spectrometer=meter,
                          initial_data=data,
                          graph_type=GraphType.LINE if argv.quick_graph else argv.graph_type,
                          refresh_type=refresh,
                          file_template=argv.file_template,
                          history_size=argv.history_size)
            _run_tk_gui(root, gui, meter=meter)
        case _:
            print(f"Unsupported mode: {argv.mode}")
            sys.exit(2)


if __name__ == "__main__":
    main()
    sys.exit(0)
