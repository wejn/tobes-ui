"""Unit tests for the Loader ABC contract and loader plugin implementations."""

import inspect
from pathlib import Path

import pytest

from tobes_ui.loader import Loader
import tobes_ui.loaders
from tobes_ui.loaders.hopoo import HopooLoader
from tobes_ui.loaders.hpcs_310 import Hpcs310Loader
from tobes_ui.loaders.json import JsonLoader
from tobes_ui.loaders.ohs import OhsFileLoader
from tobes_ui.loaders.plain_csv import CsvLoader
from tobes_ui.spectrometer import ExposureMode, ExposureStatus, Spectrum

# pylint: disable=missing-function-docstring,missing-class-docstring,protected-access
# pylint: disable=too-few-public-methods

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / 'examples'

LOADER_CASES = [
    (JsonLoader, 'json', EXAMPLES_DIR / 'halogen.json'),
    (HopooLoader, 'hpcs', EXAMPLES_DIR / 'overcast-hpcs320.csv'),
    (Hpcs310Loader, 'hpcs310', EXAMPLES_DIR / 'HPCS-310.csv'),
    (OhsFileLoader, 'ohs', EXAMPLES_DIR / 'overcast-hpcs320.ohs'),
]


def test_all_loader_plugins_loaded_without_failures():
    assert not tobes_ui.loaders.failed_plugins()
    registered_types = Loader.loader_types()
    for expected in (
        'json',
        'hpcs',
        'hpcs-csv',
        'hpcs310',
        'hpcs310-csv',
        'ohs',
        'hopoo-ohs',
        'csv',
    ):
        assert expected in registered_types
    for loader_cls, _, _ in LOADER_CASES:
        assert loader_cls in Loader._registry
    assert CsvLoader in Loader._registry


def test_loader_abc_blocks_incomplete_subclasses_and_allows_plugins(monkeypatch):
    with pytest.raises(TypeError):
        Loader()  # pylint: disable=abstract-class-instantiated

    monkeypatch.setattr(Loader, '_registry', Loader._registry.copy())
    monkeypatch.setattr(Loader, '_loader_types', Loader._loader_types.copy())

    class _IncompleteLoader(Loader):  # pylint: disable=abstract-method
        pass

    with pytest.raises(TypeError):
        _IncompleteLoader()  # pylint: disable=abstract-class-instantiated

    for loader_cls, _, _ in LOADER_CASES:
        assert not loader_cls.__abstractmethods__
        instance = loader_cls()
        assert isinstance(instance, Loader)
    assert not CsvLoader.__abstractmethods__
    assert isinstance(CsvLoader(), Loader)


@pytest.mark.parametrize(('loader_cls', 'canonical_type', 'sample_path'), LOADER_CASES)
def test_loader_liskov_contract_across_all_plugins(loader_cls, canonical_type, sample_path):
    assert loader_cls.load.__func__ is Loader.load.__func__
    assert inspect.signature(loader_cls.from_file) == inspect.signature(Loader.from_file)
    assert inspect.signature(loader_cls.load) == inspect.signature(Loader.load)

    path_str = str(sample_path)
    from_cls = loader_cls.from_file(path_str)
    from_inst = loader_cls().from_file(path_str)
    assert isinstance(from_cls, Spectrum)
    assert isinstance(from_inst, Spectrum)

    loaded_base, name_base = Loader.load(path_str)
    loaded_sub, name_sub = loader_cls.load(path_str)
    assert isinstance(loaded_base, Spectrum)
    assert isinstance(loaded_sub, Spectrum)
    assert name_base == f'{canonical_type}:{path_str}'
    assert name_sub == f'{canonical_type}:{path_str}'

    # Cross-format dispatch on subclass preserves Loader.load's tuple[Spectrum, str] return type
    other_path = str(EXAMPLES_DIR / 'halogen.json')
    other_spec, other_name = loader_cls.load(other_path)
    assert isinstance(other_spec, Spectrum)
    assert other_name == f'json:{other_path}'


@pytest.mark.parametrize(
    ('loader_cls', 'prefixes', 'sample_name', 'expected_canonical'),
    [
        (JsonLoader, ['json'], 'halogen.json', 'json'),
        (HopooLoader, ['hpcs', 'hpcs-csv'], 'overcast-hpcs320.csv', 'hpcs'),
        (Hpcs310Loader, ['hpcs310', 'hpcs310-csv'], 'HPCS-310.csv', 'hpcs310'),
        (OhsFileLoader, ['ohs', 'hopoo-ohs'], 'overcast-hpcs320.ohs', 'ohs'),
        (OhsFileLoader, ['ohs', 'hopoo-ohs'], 'sun-spectra-330p.ohs', 'ohs'),
    ],
)
def test_loader_real_example_files_explicit_and_autodetect(
    loader_cls, prefixes, sample_name, expected_canonical
):
    path_str = str(EXAMPLES_DIR / sample_name)
    direct = loader_cls.from_file(path_str)
    assert isinstance(direct, Spectrum)
    assert len(direct.spd) > 0

    auto_spec, auto_name = Loader.load(path_str)
    assert isinstance(auto_spec, Spectrum)
    assert auto_name == f'{expected_canonical}:{path_str}'

    for prefix in prefixes:
        spec, canonical = Loader.load(f'{prefix}:{path_str}')
        assert isinstance(spec, Spectrum)
        assert canonical == f'{prefix}:{path_str}'


def test_hopoo_missing_timestamp_raises_value_error_not_unbound_local():
    with pytest.raises(ValueError, match='not enough data for timestamp'):
        HopooLoader.from_file(str(EXAMPLES_DIR / 'halogen.json'))


def test_loader_load_errors_raise_value_error(tmp_path):
    with pytest.raises(ValueError, match='No such loader type'):
        Loader.load(f'nope:{EXAMPLES_DIR / "halogen.json"}')

    with pytest.raises(ValueError, match="Couldn't initialize loader json"):
        Loader.load(f'json:{EXAMPLES_DIR / "overcast-hpcs320.csv"}')

    missing = tmp_path / 'does_not_exist.json'
    with pytest.raises(ValueError, match='No loader implementation can take'):
        Loader.load(str(missing))


def test_plain_csv_loader_formats_interpolation_and_rejections(tmp_path):
    assert CsvLoader.load.__func__ is Loader.load.__func__
    assert inspect.signature(CsvLoader.from_file) == inspect.signature(Loader.from_file)

    # 1. Plain two-column CSV without header
    no_hdr = tmp_path / 'plain_lamp.csv'
    no_hdr.write_text('400,10.5\n500,25.0\n600,15.5\n', encoding='utf-8')
    spec_auto, canon_auto = Loader.load(str(no_hdr))
    assert canon_auto == f'csv:{no_hdr}'
    assert spec_auto.spd == {400: 10.5, 500: 25.0, 600: 15.5}
    assert spec_auto.wavelengths_raw == [400, 500, 600]
    assert spec_auto.spd_raw == [10.5, 25.0, 15.5]
    assert spec_auto.wavelength_range == range(400, 600)
    assert spec_auto.name == 'plain_lamp'
    assert spec_auto.y_axis == 'counts'
    assert spec_auto.time is None
    assert spec_auto.status == ExposureStatus.NORMAL
    assert spec_auto.exposure == ExposureMode.MANUAL
    assert not spec_auto.meta

    spec_eq, canon_eq = Loader.load(f'csv={no_hdr}')
    assert canon_eq == f'csv:{no_hdr}'
    assert spec_eq.spd == spec_auto.spd

    # 2. CSV with UTF-8 BOM, blank lines, whitespace, and header row
    with_hdr = tmp_path / 'hdr_lamp.csv'
    with_hdr.write_text(
        '\ufeff  wavelength_nm , intensity_uW \n\n450 , 12.0\n\n550 , 42.5\n',
        encoding='utf-8',
    )
    spec_hdr, canon_hdr = Loader.load(f'csv:{with_hdr}')
    assert canon_hdr == f'csv:{with_hdr}'
    assert spec_hdr.y_axis == 'intensity_uW'
    assert spec_hdr.meta == {'header': ['wavelength_nm', 'intensity_uW']}
    assert spec_hdr.spd == {450: 12.0, 550: 42.5}

    # 3. Fractional and unsorted wavelengths preserve raw values and linearly interpolate spd
    frac = tmp_path / 'frac.csv'
    frac.write_text('wl,flux\n402.5,20.0\n400.5,10.0\n', encoding='utf-8')
    spec_frac = CsvLoader.from_file(str(frac))
    assert spec_frac.wavelengths_raw == [400.5, 402.5]
    assert spec_frac.spd_raw == [10.0, 20.0]
    assert spec_frac.spd == pytest.approx({400: 10.0, 401: 12.5, 402: 17.5, 403: 20.0})


def test_loader_priority_runs_specialized_before_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(Loader, '_registry', Loader._registry.copy())
    monkeypatch.setattr(Loader, '_loader_types', Loader._loader_types.copy())

    class _LateSpecializedLoader(Loader, registered_types=['late-spec']):
        @classmethod
        def from_file(cls, file: str) -> Spectrum:
            spec = CsvLoader.from_file(file)
            return Spectrum(
                status=spec.status,
                exposure=spec.exposure,
                time=spec.time,
                spd=spec.spd,
                wavelength_range=spec.wavelength_range,
                wavelengths_raw=spec.wavelengths_raw,
                spd_raw=spec.spd_raw,
                ts=spec.ts,
                name='from-late-spec',
                y_axis=spec.y_axis,
                device=spec.device,
                meta=spec.meta,
            )

    assert Loader._registry[-1] is _LateSpecializedLoader
    sample = tmp_path / 'sample.txt'
    sample.write_text('400\t10\n500\t20\n', encoding='utf-8')
    spec, canonical = Loader.load(str(sample))
    assert canonical == f'late-spec:{sample}'
    assert spec.name == 'from-late-spec'


def test_plain_csv_loader_delimiters_and_decimal_commas(tmp_path):
    # 1. Semicolon with dot decimals
    path = tmp_path / 'semi.csv'
    path.write_text('wavelength;intensity\n400;1.5\n500;2.5\n', encoding='utf-8')
    spec, canonical = Loader.load(str(path))
    assert canonical == f'csv:{path}'
    assert spec.spd == {400: 1.5, 500: 2.5}
    assert spec.y_axis == 'intensity'
    assert spec.meta == {'header': ['wavelength', 'intensity']}

    # 2. Semicolon with European decimal commas
    path = tmp_path / 'eu_semi.csv'
    path.write_text('nm;wert\n400,5;12,34\n402,5;22,34\n', encoding='utf-8')
    spec = CsvLoader.from_file(str(path))
    assert spec.wavelengths_raw == [400.5, 402.5]
    assert spec.spd_raw == [12.34, 22.34]
    assert spec.y_axis == 'wert'

    # 3. Tab-separated PhotochemCAD no-header negative values + explicit txt/tsv prefixes
    path = tmp_path / 'pcc_bare.txt'
    path.write_text('280\t-0.00032\n281\t-0.00044\n282\t0.00028\n', encoding='utf-8')
    spec, canonical = Loader.load(str(path))
    assert canonical == f'csv:{path}'
    assert spec.spd == {280: -0.00032, 281: -0.00044, 282: 0.00028}
    assert spec.y_axis == 'counts'
    assert not spec.meta
    for prefix in ('tsv:', 'txt:', 'tsv=', 'txt='):
        spec_pref, canon_pref = Loader.load(f'{prefix}{path}')
        assert spec_pref.spd == spec.spd
        assert canon_pref == f'{prefix.rstrip("=").rstrip(":")}:{path}'

    # 4. Tab-separated PhotochemCAD header with spaces and apostrophe
    path = tmp_path / 'pcc_hdr.txt'
    path.write_text(
        "Wavelength (nm)\t3'-Hydroxy-echinenone (hexanes)\n"
        '330.00\t0.072670\n331.00\t0.072940\n',
        encoding='utf-8',
    )
    spec = CsvLoader.from_file(str(path))
    assert spec.y_axis == "3'-Hydroxy-echinenone (hexanes)"
    assert spec.meta == {'header': ['Wavelength (nm)', "3'-Hydroxy-echinenone (hexanes)"]}
    assert spec.spd == {330: 0.07267, 331: 0.07294}

    # 5. Tab-separated with European decimal commas
    path = tmp_path / 'eu_tab.tsv'
    path.write_text('wl\tval\n343,42\t-88,5\n345,42\t11,5\n', encoding='utf-8')
    spec = CsvLoader.from_file(str(path))
    assert spec.wavelengths_raw == [343.42, 345.42]
    assert spec.spd_raw == [-88.5, 11.5]


def test_plain_csv_loader_whitespace_comments_and_multiline_headers(tmp_path):
    # 1. Whitespace-separated with indent, multi-space header, and decimal commas
    ws_file = tmp_path / 'spaces.txt'
    ws_file.write_text(
        '  Wavelength (nm)   Intensity (a.u.)\n  400   1,5e1\n  500   2,5e1\n',
        encoding='utf-8',
    )
    spec_ws = CsvLoader.from_file(str(ws_file))
    assert spec_ws.spd == {400: 15.0, 500: 25.0}
    assert spec_ws.y_axis == 'Intensity (a.u.)'
    assert spec_ws.meta == {'header': ['Wavelength (nm)', 'Intensity (a.u.)']}

    # 2. Whitespace-separated with "Key: Value" header line must NOT become column header
    ws_meta = tmp_path / 'spaces_meta.txt'
    ws_meta.write_text('User: Wejn\n400 10\n500 20\n', encoding='utf-8')
    spec_ws_meta = CsvLoader.from_file(str(ws_meta))
    assert spec_ws_meta.y_axis == 'counts'
    assert spec_ws_meta.meta == {'header_lines': ['User: Wejn']}

    # 8. Comments: full-line before/inside/after data, inline, and '#' inside quoted CSV header
    commented = tmp_path / 'commented.csv'
    commented.write_text(
        '# leading comment\n'
        '"Wavelength (nm)","LED #1"\n'
        '400, 10.5 # peak A\n'
        '# mid-data comment\n'
        '500, 20.0 # peak B\n'
        '# trailing comment\n',
        encoding='utf-8',
    )
    spec_c = CsvLoader.from_file(str(commented))
    assert spec_c.spd == {400: 10.5, 500: 20.0}
    assert spec_c.y_axis == 'LED #1'
    assert spec_c.meta == {
        'header': ['Wavelength (nm)', 'LED #1'],
        'comments': ['# leading comment', '# peak A', '# mid-data comment', '# peak B',
                     '# trailing comment'],
    }

    # 9. Multi-line header preserves earlier lines in header_lines
    two_hdr = tmp_path / 'two_headers.csv'
    two_hdr.write_text('h1,h2\nh3,h4\n400,1\n500,2\n', encoding='utf-8')
    spec_two = CsvLoader.from_file(str(two_hdr))
    assert spec_two.y_axis == 'h4'
    assert spec_two.meta == {'header': ['h3', 'h4'], 'header_lines': ['h1,h2']}


def test_plain_csv_loader_oceanview_style_and_json_roundtrip(tmp_path):
    ov_path = tmp_path / 'spectrum.txt'
    content = (
        'Data from sensor__0__08-03-00-350.txt Node\r\n'
        '\r\n'
        'Date: Tue Dec 29 08:03:00 CET 2026\r\n'
        'User: Wejn\r\n'
        'Note: 12" fixture\r\n'
        'Spectrometer: xxxxxxxxx\r\n'
        'Trigger mode: 0\r\n'
        'Integration Time (sec): 2.500000E-1\r\n'
        'Scans to average: 1\r\n'
        'Electric dark correction enabled: true\r\n'
        'Nonlinearity correction enabled: true\r\n'
        'Boxcar width: 0\r\n'
        'XAxis mode: Wavelengths\r\n'
        'Number of Pixels in Spectrum: 3\r\n'
        '>>>>>Begin Spectral Data<<<<<\r\n'
        '343.42\t-88.82599\r\n'
        '344.50\t12.5\r\n'
        '345.42\t41.05894\r\n'
        '>>>>>End Spectral Data<<<<<\r\n'
    )
    ov_path.write_bytes(content.encode('utf-8'))

    spec, canonical = Loader.load(str(ov_path))
    assert canonical == f'csv:{ov_path}'
    assert spec.y_axis == 'counts'
    assert spec.wavelengths_raw == [343.42, 344.5, 345.42]
    assert spec.spd_raw == [-88.82599, 12.5, 41.05894]
    assert 'header' not in spec.meta
    assert spec.meta['header_lines'][-1] == '>>>>>Begin Spectral Data<<<<<'
    assert 'Note: 12" fixture' in spec.meta['header_lines']
    assert len(spec.meta['header_lines']) == 14
    assert spec.meta['trailer_lines'] == ['>>>>>End Spectral Data<<<<<']

    roundtripped = Spectrum.from_json(spec.to_json())
    assert roundtripped.meta == spec.meta
    assert roundtripped.spd == spec.spd


def test_plain_csv_loader_rejects_other_formats_and_bad_rows(tmp_path):
    for sample_name in (
        'overcast-hpcs320.csv',
        'halogen.json',
        'overcast-hpcs320.ohs',
    ):
        with pytest.raises(ValueError, match="Can't read"):
            CsvLoader.from_file(str(EXAMPLES_DIR / sample_name))

    # HPCS-310 auto-detects as hpcs310 (priority), while explicit csv: works as fallback
    hpcs310_path = EXAMPLES_DIR / 'HPCS-310.csv'
    spec_auto, canon_auto = Loader.load(str(hpcs310_path))
    assert canon_auto == f'hpcs310:{hpcs310_path}'
    spec_fb, canon_fb = Loader.load(f'csv:{hpcs310_path}')
    assert canon_fb == f'csv:{hpcs310_path}'
    assert spec_fb.spd == spec_auto.spd
    assert spec_fb.wavelength_range == spec_auto.wavelength_range
    assert spec_fb.meta['header'] == ['Wavelength (nm)', 'Intensity']
    assert spec_fb.meta['header_lines'][0] == 'Parameter,Value'
    assert spec_fb.meta['trailer_lines'][0] == 'Timestamp,Lux Over Time'

    bad_cases = [
        ('three_cols.csv', 'wl,counts,extra\n400,1,2\n500,2,3\n'),
        ('mid_corrupt.csv', '400,10\n450,bad\n500,20\n'),
        ('multi_block.csv', '400,10\n500,20\nsection two\n600,30\n700,40\n'),
        ('mixed_decimal.csv', '400.5;10,2\n500.5;20,4\n'),
        ('trailing_comma_ws.txt', '400, 10\n500, bad\n600, 20\n'),
        ('zero_wl.csv', '0,10\n500,20\n'),
        ('negative_wl.csv', '-10,10\n500,20\n'),
        ('single_point.csv', '400,10.0\n'),
        ('duplicate_wl.csv', '400,10.0\n400,12.0\n'),
        ('nan_val.csv', '400,nan\n500,10.0\n'),
        ('inf_val.csv', '400,inf\n500,10.0\n'),
        ('empty.csv', '\n\n'),
        ('comments_only.csv', '# just a comment\n# another\n'),
    ]
    for fname, content in bad_cases:
        bad_path = tmp_path / fname
        bad_path.write_text(content, encoding='utf-8')
        with pytest.raises(ValueError, match="Can't read"):
            CsvLoader.from_file(str(bad_path))

    binary_path = tmp_path / 'binary.txt'
    binary_path.write_bytes(b'400\t10\n\x00500\t20\n')
    with pytest.raises(ValueError, match="Can't read"):
        CsvLoader.from_file(str(binary_path))

    latin1_path = tmp_path / 'latin1.csv'
    latin1_path.write_bytes(b'wl,val\n# \xb5W\n400,1\n500,2\n')
    with pytest.raises(ValueError, match="Can't read"):
        CsvLoader.from_file(str(latin1_path))

    with pytest.raises(ValueError, match='not a file'):
        CsvLoader.from_file(str(tmp_path / 'missing.csv'))


def test_typed_target_helpers():
    from tobes_ui.types import (  # pylint: disable=import-outside-toplevel
        format_typed_target,
        parse_typed_target,
        split_typed_name,
        typed_prefix_sep,
    )

    assert typed_prefix_sep('linux') == ':'
    assert typed_prefix_sep('win32') == '='
    assert format_typed_target('json', '/tmp/a.json', platform='linux') == 'json:/tmp/a.json'
    assert format_typed_target('json', 'C:\\a.json', platform='win32') == 'json=C:\\a.json'

    known = ('json', 'hpcs', 'ohs')
    assert parse_typed_target('json=C:\\data\\lamp.json', known) == ('json', 'C:\\data\\lamp.json')
    assert parse_typed_target('json:C:\\data\\lamp.json', known) == ('json', 'C:\\data\\lamp.json')
    assert parse_typed_target('C:\\data\\lamp.json', known) == (None, 'C:\\data\\lamp.json')
    assert parse_typed_target('D:/data/scan=5000K.json', known) == (
        None,
        'D:/data/scan=5000K.json',
    )
    assert parse_typed_target('/tmp/a=1/b:2.json', known) == (None, '/tmp/a=1/b:2.json')

    assert split_typed_name('json=C:\\data\\lamp.json') == ('json', 'C:\\data\\lamp.json')
    assert split_typed_name('hpcs-csv:/data/a.csv') == ('hpcs-csv', '/data/a.csv')
    assert split_typed_name('C:\\data\\lamp.json') == (None, 'C:\\data\\lamp.json')
    assert split_typed_name('/tmp/a=1/b.json') == (None, '/tmp/a=1/b.json')


def test_loader_and_spectrometer_support_equals_and_windows_paths(monkeypatch, tmp_path):
    from tobes_ui.spectrometer import Spectrometer  # pylint: disable=import-outside-toplevel
    from tobes_ui.types import format_typed_target  # pylint: disable=import-outside-toplevel

    # Loader accepts '=' separator and uses win32 separator when sys.platform == 'win32'
    sample = str(EXAMPLES_DIR / 'halogen.json')
    spec_eq, name_eq = Loader.load(f'json={sample}')
    assert isinstance(spec_eq, Spectrum)
    assert name_eq == format_typed_target('json', sample)

    monkeypatch.setattr('tobes_ui.types.sys.platform', 'win32')
    spec_win, name_win = Loader.load(f'json={sample}')
    assert isinstance(spec_win, Spectrum)
    assert name_win == f'json={sample}'
    monkeypatch.undo()

    # Unknown Windows drive path falls through to brute force cleanly (no "No such loader type: Z")
    with pytest.raises(ValueError, match='No loader implementation can take'):
        Loader.load(r'Z:\nonexistent\sample.json')

    # Real existing file with '=' in relative filename falls through to brute force
    eq_file = tmp_path / 'scan_T=5000K.json'
    text = (EXAMPLES_DIR / 'halogen.json').read_text(encoding='utf-8')
    eq_file.write_text(text, encoding='utf-8')
    monkeypatch.chdir(tmp_path)
    eq_spec, eq_canonical = Loader.load('scan_T=5000K.json')
    assert isinstance(eq_spec, Spectrum)
    assert eq_canonical == 'json:scan_T=5000K.json'

    with pytest.raises(ValueError, match='No such loader type: bogus'):
        Loader.load('bogus=does_not_exist.json')

    # Spectrometer.create also supports 'type=target' and rejects unknown 'type='
    fake_sm = Spectrometer.create(f'fake={EXAMPLES_DIR / "halogen.json"}')
    try:
        assert 'FakeSpectrometer' in type(fake_sm).__name__
    finally:
        fake_sm.cleanup()

    with pytest.raises(ValueError, match='No such spectrometer type: bogus'):
        Spectrometer.create('bogus=COM3')


def test_loaders_reject_non_finite_values(tmp_path):
    # JSON loader rejects NaN/Infinity
    json_src = (EXAMPLES_DIR / 'halogen.json').read_text(encoding='utf-8')
    bad_json = tmp_path / 'nan.json'
    bad_json.write_text(json_src.replace(': 0.', ': NaN', 1), encoding='utf-8')
    with pytest.raises(ValueError, match='non-finite JSON constant'):
        Loader.load(f'json:{bad_json}')

    # HPCS-310 rejects NaN/Inf in SPD rows
    hpcs310_src = (EXAMPLES_DIR / 'HPCS-310.csv').read_text(encoding='utf-8-sig')
    for token in ('NaN', 'Infinity'):
        bad_310 = tmp_path / f'hpcs310_{token}.csv'
        lines = hpcs310_src.splitlines()
        replaced = False
        for idx, line in enumerate(lines):
            if line.startswith('400.0,'):
                lines[idx] = f'400.0,{token}'
                replaced = True
                break
        assert replaced
        bad_310.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        with pytest.raises(ValueError, match='non-finite'):
            Loader.load(f'hpcs310:{bad_310}')

    # Hopoo rejects NaN/Inf in intensity rows
    hopoo_src = (EXAMPLES_DIR / 'overcast-hpcs320.csv').read_text(encoding='utf-8')
    for token in ('NaN', 'inf'):
        lines = hopoo_src.splitlines()
        replaced = False
        for idx, line in enumerate(lines):
            if line.startswith('400,'):
                lines[idx] = f'400,{token}'
                replaced = True
                break
        assert replaced
        bad_hopoo = tmp_path / f'hopoo_{token}.csv'
        bad_hopoo.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        with pytest.raises(ValueError, match='non-finite'):
            Loader.load(f'hpcs:{bad_hopoo}')
