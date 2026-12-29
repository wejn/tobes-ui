"""Live-Tk end-to-end tests loading real delimited and device files through PlotGUI."""

from pathlib import Path
import tkinter as tk
from tkinter import font as tkfont

import matplotlib
import pytest

from tobes_ui.app_settings import AppSettingsStore
from tobes_ui.graph_options import GraphOptionsStore
from tobes_ui.graphs import GraphCIE1931, GraphSpectrum
from tobes_ui.loader import Loader
from tobes_ui.new_plot import PlotGUI
from tobes_ui.spectrum_io import SpectrumIO
from tobes_ui.types import GraphType, RefreshType

matplotlib.use('TkAgg')

# pylint: disable=missing-function-docstring,missing-class-docstring,protected-access

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / 'examples'


def _scaled_geometry(root: tk.Tk, width: int, height: int) -> str:
    dpi_scale = root.winfo_fpixels('1i') / 96.0
    font_scale = tkfont.nametofont('TkDefaultFont').metrics('linespace') / 17.0
    scale = max(1.0, dpi_scale, font_scale)
    return f'{int(round(width * scale))}x{int(round(height * scale))}'


def _oceanview_bytes() -> bytes:
    header = [
        'Data from sensor__0__08-03-00-350.txt Node',
        '',
        'Date: Tue Dec 29 08:03:00 CET 2026',
        'User: Wejn',
        'Note: 12" fixture',
        'Spectrometer: xxxxxxxxx',
        'Trigger mode: 0',
        'Integration Time (sec): 2.500000E-1',
        'Scans to average: 1',
        'Electric dark correction enabled: true',
        'Nonlinearity correction enabled: true',
        'Boxcar width: 0',
        'XAxis mode: Wavelengths',
        'Number of Pixels in Spectrum: 18',
        '>>>>>Begin Spectral Data<<<<<',
    ]
    rows = [
        '343.42\t-88.82599',
        '360.50\t-12.5',
        '380.25\t10.0',
        '410.75\t80.0',
        '440.10\t220.0',
        '470.30\t150.0',
        '500.50\t190.0',
        '530.20\t320.0',
        '560.80\t410.0',
        '590.40\t380.0',
        '620.60\t290.0',
        '650.10\t180.0',
        '690.90\t90.0',
        '730.40\t40.0',
        '770.20\t15.0',
        '840.55\t5.0',
        '920.12\t2.0',
        '1020.677\t1.0',
    ]
    trailer = ['>>>>>End Spectral Data<<<<<']
    return ('\r\n'.join(header + rows + trailer) + '\r\n').encode('utf-8')


def _write_delimited_samples(tmp_path: Path) -> list[Path]:
    vis_rows = [f'{wl},{val}' for wl, val in zip(range(380, 781, 10), range(10, 420, 10))]
    euro_rows = [
        f'{wl},5;{val}'.replace('.', ',')
        for wl, val in (
            (380, 0.1), (420, 0.4), (460, 0.9), (500, 0.7), (540, 1.0),
            (580, 0.8), (620, 0.6), (660, 0.3), (700, 0.15), (740, 0.08), (780, 0.05),
        )
    ]
    samples: list[tuple[str, bytes]] = [
        (
            'plain_bom.csv',
            ('\ufeffwavelength_nm, intensity_uW\n' + '\n'.join(vis_rows) + '\n').encode('utf-8'),
        ),
        (
            'euro_semi.csv',
            ('nm;Intensity (a.u.)\n' + '\n'.join(euro_rows) + '\n').encode('utf-8'),
        ),
        (
            'photochemcad_uv_neg.txt',
            b'280\t-0.00032\n281\t-0.00044\n282\t-0.00044\n283\t-0.00019\n284\t0.00028\n',
        ),
        (
            'photochemcad_hdr.txt',
            (
                "Wavelength (nm)\t3'-Hydroxy-echinenone (hexanes)\n"
                '330.00\t0.072670\n330.50\t0.072800\n331.00\t0.072940\n'
                '331.50\t0.073080\n332.00\t0.073230\n'
            ).encode('utf-8'),
        ),
        (
            'commented_spaces.txt',
            (
                '# leading metadata comment\n'
                '  Wavelength (nm)   LED #1 (uW)\n'
                '  400   0.1 # blue\n'
                '# mid-block comment\n'
                '  550   1.0 # green\n'
                '  700   0.2 # red\n'
            ).encode('utf-8'),
        ),
        ('oceanview_spectrum.txt', _oceanview_bytes()),
        ('all_negative.tsv', b'400\t-10.0\n500\t-5.0\n600\t-1.0\n'),
    ]
    paths: list[Path] = []
    for name, payload in samples:
        path = tmp_path / name
        path.write_bytes(payload)
        paths.append(path)
    return paths


def _make_live_gui(tmp_path: Path, io: SpectrumIO) -> tuple[tk.Tk, PlotGUI]:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.overrideredirect(True)
    root.geometry(_scaled_geometry(root, 1200, 800))
    gui = PlotGUI(
        root,
        spectrometer=None,
        refresh_type=RefreshType.DISABLED,
        io=io,
        settings_store=AppSettingsStore(path=tmp_path / 'settings.json'),
        graph_options_store=GraphOptionsStore(path=tmp_path / 'graph_options.json'),
    )
    return root, gui


def _verify_graph_switches_and_toggles(root: tk.Tk, gui: PlotGUI) -> None:
    by_name = {item.spectrum.name: item for item in gui._state.history}
    tricky_names = (
        'oceanview_spectrum',
        'photochemcad_uv_neg',
        'photochemcad_hdr',
        'euro_semi',
        'commented_spaces',
        'all_negative',
    )
    for name in tricky_names:
        gui.action_select([by_name[name].uid])
        for gtype in GraphType:
            gui.action_set_graph_type(gtype)
            root.update()

    for name in ('oceanview_spectrum', 'photochemcad_uv_neg', 'all_negative'):
        gui.action_select([by_name[name].uid])
        for gtype in (GraphType.LINE, GraphType.SPECTRUM, GraphType.OVERLAY):
            gui.action_set_graph_type(gtype)
            gui._on_graph_option_change('y_axis', {'mode': 'local', 'scale': 'log'})
            root.update()
            gui._on_graph_option_change('y_axis', {'mode': 'local', 'scale': 'linear'})
            root.update()

    gui.action_select([by_name['oceanview_spectrum'].uid])
    for gtype in (GraphType.LINE, GraphType.SPECTRUM, GraphType.OVERLAY):
        gui.action_set_graph_type(gtype)
        gui._on_graph_option_change('display', {'raw_data': True})
        root.update()
        gui._on_graph_option_change('display', {'raw_data': False})
        root.update()

    gui.action_set_graph_type(GraphType.CIE1931)
    assert isinstance(gui._graph, GraphCIE1931)
    gui._on_graph_option_change('display', {'show_shadows': True})
    gui._on_graph_option_change('gamut', {'show_hull': True, 'white_mix': True})
    root.update()
    assert gui._graph._current_point is not None


def test_e2e_delimited_and_example_files_through_plot_gui(tmp_path):
    delimited_paths = _write_delimited_samples(tmp_path)
    example_paths = [
        EXAMPLES_DIR / 'HPCS-310.csv',
        EXAMPLES_DIR / 'overcast-hpcs320.csv',
        EXAMPLES_DIR / 'halogen.json',
        EXAMPLES_DIR / 'overcast-hpcs320.ohs',
    ]
    batches = [
        tuple(str(p) for p in delimited_paths),
        tuple(str(p) for p in example_paths),
    ]
    io = SpectrumIO(ask_open_paths=lambda **_kw: batches.pop(0))
    root, gui = _make_live_gui(tmp_path, io)
    try:
        root.update()
        gui.action_add_more_saved_files()
        root.update()
        assert io.last_open_file_type == 'csv'
        assert len(gui._state.history) == 7

        by_name = {item.spectrum.name: item for item in gui._state.history}
        ov_spec = by_name['oceanview_spectrum'].spectrum
        assert ov_spec.y_axis == 'counts'
        assert ov_spec.meta['header_lines'][-1] == '>>>>>Begin Spectral Data<<<<<'
        assert ov_spec.meta['trailer_lines'] == ['>>>>>End Spectral Data<<<<<']
        assert by_name['photochemcad_hdr'].spectrum.y_axis == "3'-Hydroxy-echinenone (hexanes)"

        gui.action_add_more_saved_files()
        root.update()
        assert io.last_open_file_type == 'supported'
        assert len(gui._state.history) == 11

        prefixes = {
            item.spectrum.name: item.file_name.split(':', 1)[0]
            for item in gui._state.history[-4:]
        }
        assert list(prefixes.values()) == ['hpcs310', 'hpcs', 'json', 'ohs']

        _verify_graph_switches_and_toggles(root, gui)
    finally:
        gui.close()


def test_e2e_save_and_reload_delimited_json_roundtrip(tmp_path):
    ov_path = tmp_path / 'oceanview_spectrum.txt'
    ov_path.write_bytes(_oceanview_bytes())
    saved_json = tmp_path / 'oceanview_saved.json'

    save_calls: list[dict] = []

    def _ask_save(**kwargs):
        save_calls.append(kwargs)
        return str(saved_json)

    io = SpectrumIO(
        ask_open_paths=lambda **_kw: (str(ov_path),),
        ask_save_path=_ask_save,
    )
    root, gui = _make_live_gui(tmp_path, io)
    try:
        root.update()
        gui.action_add_more_saved_files()
        root.update()
        orig_item = gui._state.history[0]
        orig_spec = orig_item.spectrum
        assert orig_item.dirty is False

        gui.action_save('current')
        assert len(save_calls) == 1
        assert saved_json.is_file()
        assert orig_item.file_name == f'json:{saved_json}'
        assert orig_item.dirty is False

        # Second explicit save on the now-native JSON entry must not reopen the dialog
        gui.action_save('current')
        assert len(save_calls) == 1

        reloaded, canonical = Loader.load(str(saved_json))
        assert canonical == f'json:{saved_json}'
        assert reloaded.spd == orig_spec.spd
        assert reloaded.wavelengths_raw == orig_spec.wavelengths_raw
        assert reloaded.spd_raw == orig_spec.spd_raw
        assert reloaded.y_axis == orig_spec.y_axis
        assert reloaded.meta == orig_spec.meta

        gui.action_set_graph_type(GraphType.SPECTRUM)
        assert isinstance(gui._graph, GraphSpectrum)
        root.update()
        gui.action_set_graph_type(GraphType.CIE1931)
        assert isinstance(gui._graph, GraphCIE1931)
        assert gui._graph._current_point is not None
        root.update()
    finally:
        gui.close()
