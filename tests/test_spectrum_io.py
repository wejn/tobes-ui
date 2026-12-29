"""Headless unit tests for SpectrumIO and PlotGUI file I/O delegation."""

from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace

from tobes_ui.captured_spectrum import CapturedSpectrum, LiveCapturedSpectrum
from tobes_ui.plot_view import PlotAreaWidgets, StatusBarWidgets
from tobes_ui.spectrometer import ExposureMode, ExposureStatus, Spectrum
from tobes_ui.spectrum_io import SpectrumIO
from tobes_ui.types import GraphType

from tests.gui_helpers import make_headless_plot_gui

# pylint: disable=missing-function-docstring,missing-class-docstring,too-few-public-methods,protected-access


def _make_spectrum(name: str | None = 'lamp', ts: datetime | None = None) -> Spectrum:
    return Spectrum(
        status=ExposureStatus.NORMAL,
        exposure=ExposureMode.MANUAL,
        time=12.5,
        spd={400: 10.0, 550: 250.0, 700: 50.0},
        wavelength_range=range(400, 701),
        wavelengths_raw=[400.0, 550.0, 700.0],
        spd_raw=[10.0, 250.0, 50.0],
        ts=ts or datetime(2026, 5, 10, 14, 30, 45, 500000, tzinfo=timezone.utc),
        name=name,
        y_axis='Counts',
        device='fake',
        meta={},
    )


def test_path_from_template_all_keys_and_leading_dot():
    ts = datetime(2026, 5, 10, 14, 30, 45, 500000, tzinfo=timezone.utc)
    item = CapturedSpectrum(spectrum=_make_spectrum(name='sun', ts=ts))
    io = SpectrumIO('/tmp/out/{name}{graph_type}-{timestamp}-{timestamp_full}-{timestamp_human}')

    p1 = io.path_from_template('png', item, graph_type=GraphType.LINE, with_graph_type=True)
    p2 = io.path_from_template('.png', item, graph_type=GraphType.LINE, with_graph_type=True)
    human_ts = ts.strftime('%Y-%m-%d_%H-%M-%S')
    expected = Path(
        f'/tmp/out/sun-{GraphType.LINE}-{int(ts.timestamp())}-{ts.timestamp()}-{human_ts}.png'
    )
    assert p1 == expected
    assert p2 == expected

    io_short = SpectrumIO('{name}{graph_type}-{timestamp}')
    assert io_short.path_from_template(
        'json', item, graph_type=GraphType.LINE, with_graph_type=False
    ) == Path(f'sun-{int(ts.timestamp())}.json')


def test_path_from_template_none_item_and_none_spectrum_do_not_crash():
    fixed_now = datetime(2026, 6, 1, 8, 0, 0, tzinfo=timezone.utc)

    p_none = SpectrumIO('{name}{graph_type}-{timestamp}').path_from_template(
        'png', None, graph_type=GraphType.SPECTRUM, now=fixed_now
    )
    assert p_none == Path(f'spectrum-{GraphType.SPECTRUM}-{int(fixed_now.timestamp())}.png')

    empty_cap = CapturedSpectrum(spectrum=None)
    assert SpectrumIO('{name}-{timestamp_full}').path_from_template(
        '.json', empty_cap, with_graph_type=False, now=fixed_now
    ) == Path(f'spectrum-{fixed_now.timestamp()}.json')

    empty_live = LiveCapturedSpectrum(spectrum_callable=lambda: None)
    assert SpectrumIO('{name}-{timestamp}').path_from_template(
        'json', empty_live, with_graph_type=False, now=fixed_now
    ) == Path(f'spectrum-{int(fixed_now.timestamp())}.json')

    unnamed = CapturedSpectrum(spectrum=_make_spectrum(name=None, ts=fixed_now))
    assert SpectrumIO('{name}-{timestamp}').path_from_template(
        'json', unnamed, with_graph_type=False
    ) == Path(f'spectrum-{int(fixed_now.timestamp())}.json')


def test_path_from_template_none_template_fallback():
    fixed_now = datetime(2026, 7, 2, 9, 15, 0, tzinfo=timezone.utc)
    io = SpectrumIO(None)
    assert io.path_from_template('json', None, now=fixed_now) == Path(
        f'spectrum-{fixed_now.timestamp()}.json'
    )
    assert io.path_from_template('.png', None, now=fixed_now) == Path(
        f'spectrum-{fixed_now.timestamp()}.png'
    )


def test_load_files_valid_invalid_and_mixed():
    s1 = _make_spectrum('s1')
    s2 = _make_spectrum('s2')

    def _loader(path: str):
        if path.endswith('ok1.json'):
            return s1, 'json:/a/ok1.json'
        if path.endswith('ok2.csv'):
            return s2, 'csv:/a/ok2.csv'
        if path.endswith('missing.json'):
            raise OSError('no such file')
        if path.endswith('corrupt.json'):
            raise json.JSONDecodeError('bad json', '{', 1)
        raise ValueError('unsupported format')

    io = SpectrumIO(loader=_loader)
    loaded, status = io.load_files(
        ['ok1.json', 'missing.json', 'corrupt.json', 'unknown.bin', 'ok2.csv']
    )
    assert loaded == {'json:/a/ok1.json': s1, 'csv:/a/ok2.csv': s2}
    assert status == 'File load: success=2, invalid=3'

    empty_loaded, empty_status = io.load_files([])
    assert not empty_loaded
    assert empty_status == 'File load: success=0, invalid=0'

    assert (
        SpectrumIO(ask_open_paths=lambda **_kw: (), loader=_loader).prompt_and_load_files()
        is None
    )


def test_save_items_single_and_batch_outcomes(tmp_path: Path):
    spec = _make_spectrum('desk-lamp')
    dialog_calls: list[dict] = []

    def _ask_ok(**kwargs):
        dialog_calls.append(kwargs)
        return str(tmp_path / 'chosen.json')

    io = SpectrumIO(file_template=str(tmp_path / '{name}'), ask_save_path=_ask_ok)

    # Empty
    assert io.save_items([]) == 'Nothing to save.'

    # Invalid
    assert io.save_items([(1, None)]) == 'Not saved: invalid item.'
    assert io.save_items([(1, CapturedSpectrum(spectrum=None, dirty=True))]) == (
        'Not saved: invalid item.'
    )

    # Not dirty -> no dialog, no write
    assert io.save_items([(1, CapturedSpectrum(spectrum=spec, dirty=False))]) == (
        'Not saved: not dirty.'
    )
    assert not dialog_calls

    # Dirty with existing json: path -> writes directly without dialog
    existing = tmp_path / 'existing.json'
    saved_cb: list[tuple[int, str]] = []
    status = io.save_items(
        [(1, CapturedSpectrum(spectrum=spec, file_name=f'json:{existing}', dirty=True))],
        on_saved=lambda uid, fn: saved_cb.append((uid, fn)),
    )
    assert status == f'Saved as: json:{existing}'
    assert saved_cb == [(1, f'json:{existing}')]
    assert not dialog_calls
    assert existing.read_text(encoding='utf-8') == spec.to_json()

    # Dirty without filename -> prompts with template path, writes chosen path
    dirty_new = CapturedSpectrum(spectrum=spec, file_name=None, dirty=True)
    status = io.save_items([(2, dirty_new)])
    assert status == f'Saved as: json:{tmp_path / "chosen.json"}'
    assert dialog_calls[-1]['title'] == 'Save "desk-lamp" as...'
    assert dialog_calls[-1]['initialfile'] == 'desk-lamp.json'
    assert dialog_calls[-1]['initialdir'] == tmp_path
    assert (tmp_path / 'chosen.json').read_text(encoding='utf-8') == spec.to_json()

    # Dirty non-native file (csv:) -> suggests <path>.json
    status = io.save_items([
        (
            3,
            CapturedSpectrum(
                spectrum=_make_spectrum(name=None),
                file_name=f'csv:{tmp_path / "sample.csv"}',
                dirty=True,
            ),
        )
    ])
    assert status == f'Saved as: json:{tmp_path / "chosen.json"}'
    assert dialog_calls[-1]['title'] == 'Save spectrum as...'
    assert dialog_calls[-1]['initialfile'] == 'sample.csv.json'
    assert dialog_calls[-1]['initialdir'] == tmp_path

    # Cancelled dialog
    io_cancel = SpectrumIO(ask_save_path=lambda **_kw: '')
    assert io_cancel.save_items([(4, dirty_new)]) == 'Not saved.'

    # OSError during write
    unwritable = tmp_path / 'nonexistent_dir' / 'fail.json'
    err_status = io.save_items(
        [(5, CapturedSpectrum(spectrum=spec, file_name=f'json:{unwritable}', dirty=True))]
    )
    assert err_status.startswith('Save failed: ')

    # Multi-item batch summary (without dialog cancellation)
    ok_path = tmp_path / 'ok.json'
    batch_saved: list[tuple[int, str]] = []
    batch_status = io_cancel.save_items(
        [
            (1, CapturedSpectrum(spectrum=spec, file_name=f'json:{ok_path}', dirty=True)),
            (2, CapturedSpectrum(spectrum=spec, dirty=False)),
            (3, None),
            (4, CapturedSpectrum(spectrum=spec, file_name=f'json:{unwritable}', dirty=True)),
        ],
        on_saved=lambda uid, fn: batch_saved.append((uid, fn)),
    )
    assert batch_saved == [(1, f'json:{ok_path}')]
    assert batch_status == 'Multi-save 1/4: ok=1, not dirty=1, invalid=1, error=1'


def test_save_items_aborts_sequential_dialogs_on_cancel(tmp_path: Path):
    spec = _make_spectrum('batch-lamp')
    dialog_prompts: list[str] = []
    responses = iter([])

    def _ask_save(**kwargs):
        dialog_prompts.append(kwargs['title'])
        return next(responses)

    io = SpectrumIO(file_template=str(tmp_path / '{name}'), ask_save_path=_ask_save)

    # 1. Cancel on first dialog out of 5 unsaved dirty items: prompts once, skips 4
    responses = iter([''])
    saved_cb: list[tuple[int, str]] = []
    items_all_unsaved = [
        (uid, CapturedSpectrum(spectrum=spec, file_name=None, dirty=True))
        for uid in range(1, 6)
    ]
    status = io.save_items(items_all_unsaved, on_saved=lambda uid, fn: saved_cb.append((uid, fn)))
    assert len(dialog_prompts) == 1
    assert not saved_cb
    assert status == 'Multi-save 0/5 (aborted): no filename=1, skipped=4'

    # 2. Cancel mid-batch: saves #1, skips #2 (not dirty), cancels #3, skips #4 and named #5
    dialog_prompts.clear()
    saved_cb.clear()
    first_path = tmp_path / 'first.json'
    fifth_path = tmp_path / 'fifth.json'
    responses = iter([str(first_path), ''])
    mixed_entries = [
        (10, CapturedSpectrum(spectrum=spec, file_name=None, dirty=True)),
        (11, CapturedSpectrum(spectrum=spec, file_name=None, dirty=False)),
        (12, CapturedSpectrum(spectrum=spec, file_name=None, dirty=True)),
        (13, CapturedSpectrum(spectrum=spec, file_name=None, dirty=True)),
        (14, CapturedSpectrum(spectrum=spec, file_name=f'json:{fifth_path}', dirty=True)),
    ]
    status = io.save_items(mixed_entries, on_saved=lambda uid, fn: saved_cb.append((uid, fn)))
    assert len(dialog_prompts) == 2
    assert saved_cb == [(10, f'json:{first_path}')]
    assert first_path.read_text(encoding='utf-8') == spec.to_json()
    assert not fifth_path.exists()
    assert status == 'Multi-save 1/5 (aborted): ok=1, not dirty=1, no filename=1, skipped=2'

    # 3. Cancel on last item of a 2-item batch: no skipped=0 in summary
    dialog_prompts.clear()
    saved_cb.clear()
    named_first = tmp_path / 'named_first.json'
    responses = iter([''])
    status = io.save_items(
        [
            (20, CapturedSpectrum(spectrum=spec, file_name=f'json:{named_first}', dirty=True)),
            (21, CapturedSpectrum(spectrum=spec, file_name=None, dirty=True)),
        ],
        on_saved=lambda uid, fn: saved_cb.append((uid, fn)),
    )
    assert len(dialog_prompts) == 1
    assert saved_cb == [(20, f'json:{named_first}')]
    assert named_first.exists()
    assert status == 'Multi-save 1/2 (aborted): ok=1, no filename=1'


def test_save_plot_outcomes_and_oserror(tmp_path: Path):
    spec = _make_spectrum('rainbow')
    item = CapturedSpectrum(spectrum=spec)
    saved_calls: list[tuple[str, str, int]] = []

    class _FakeFigure:
        def __init__(self, should_fail=False):
            self.should_fail = should_fail

        def savefig(self, filename, **kwargs):
            if self.should_fail:
                raise OSError('disk full')
            saved_calls.append((filename, kwargs.get('format', 'png'), kwargs.get('dpi', 300)))

    dialog_kwargs: list[dict] = []
    io_cancel = SpectrumIO(
        file_template='{name}{graph_type}',
        ask_save_path=lambda **kw: (dialog_kwargs.append(kw), '')[1],
    )

    assert io_cancel.save_plot(_FakeFigure(), None, graph_type=GraphType.LINE) == (
        'Nothing to save (yet).'
    )
    assert io_cancel.save_plot(None, item, graph_type=GraphType.LINE) is None

    assert io_cancel.save_plot(_FakeFigure(), item, graph_type=GraphType.LINE) is None
    assert dialog_kwargs[-1]['title'] == 'Save "rainbow" as...'
    assert dialog_kwargs[-1]['initialfile'] == f'rainbow-{GraphType.LINE}.png'
    assert not saved_calls

    out_png = str(tmp_path / 'out.png')
    unnamed = CapturedSpectrum(spectrum=_make_spectrum(name=None))
    io_ok = SpectrumIO(
        ask_save_path=lambda **kw: (dialog_kwargs.append(kw), out_png)[1],
        dpi=150,
    )
    assert io_ok.save_plot(_FakeFigure(), unnamed, graph_type=GraphType.SPECTRUM) == (
        f'Saved as {out_png}'
    )
    assert dialog_kwargs[-1]['title'] == 'Save plot as...'
    assert saved_calls == [(out_png, 'png', 150)]

    assert io_ok.save_plot(_FakeFigure(should_fail=True), item, graph_type=GraphType.LINE) == (
        'Save plot failed: disk full'
    )


def test_spectrum_io_coordinator_and_plot_gui_delegation(tmp_path: Path):
    spec = _make_spectrum('gui-spec')
    statuses: list[str] = []
    fig_calls: list[tuple[str, str, int]] = []

    class _StatusLabel:
        def config(self, *, text=None):
            if text is not None:
                statuses.append(text)

    class _FakeFig:
        def __init__(self):
            self.fail = False

        def savefig(self, filename, **kwargs):
            if self.fail:
                raise OSError('read-only fs')
            fig_calls.append((filename, kwargs.get('format', 'png'), kwargs.get('dpi', 300)))

    fig = _FakeFig()
    out_json = tmp_path / 'saved.json'
    out_png = tmp_path / 'plot.png'
    gui = make_headless_plot_gui(
        graph=None,
        graph_type=GraphType.LINE,
        history_size=5,
        io=SpectrumIO(
            file_template=str(tmp_path / '{name}'),
            ask_save_path=lambda **kw: str(
                out_png if kw['defaultextension'] == '.png' else out_json
            ),
        ),
        plot_area=PlotAreaWidgets(plot_canvas=SimpleNamespace(figure=fig)),
        status_bar=StatusBarWidgets(status_label=_StatusLabel()),
    )

    gui.action_save('current')
    assert statuses[-1] == 'Nothing to save.'
    gui.action_plot_save()
    assert statuses[-1] == 'Nothing to save (yet).'

    gui._state.add_loaded(None, spec, dirty=True)
    item = gui._state.current
    assert item is not None and item.dirty is True

    gui.action_save('current')
    assert item.dirty is False
    assert item.file_name == f'json:{out_json}'
    assert out_json.read_text(encoding='utf-8') == spec.to_json()
    assert statuses[-1] == f'Saved as: json:{out_json}'

    gui.action_save('current')
    assert statuses[-1] == 'Not saved: not dirty.'

    bad_path = tmp_path / 'no_such_dir' / 'x.json'
    gui._state.add_loaded(f'json:{bad_path}', spec, dirty=True)
    bad_item = gui._state.current
    gui.action_save('current')
    assert bad_item.dirty is True
    assert statuses[-1].startswith('Save failed: ')

    gui.action_plot_save()
    assert fig_calls == [(str(out_png), 'png', 300)]
    assert statuses[-1] == f'Saved as {out_png}'

    fig.fail = True
    gui.action_plot_save()
    assert statuses[-1] == 'Save plot failed: read-only fs'


def test_save_items_supports_equals_separator_and_windows_formatting(
    tmp_path: Path, monkeypatch
):
    spec = _make_spectrum('win-lamp')
    prompts: list[dict] = []
    chosen_csv = tmp_path / 'from_csv.json'

    def _ask(**kwargs):
        prompts.append(kwargs)
        return str(chosen_csv)

    io = SpectrumIO(file_template=str(tmp_path / '{name}'), ask_save_path=_ask)

    # Existing 'json=...' canonical name saves directly without dialog
    direct = tmp_path / 'direct.json'
    saved: list[tuple[int, str]] = []
    status = io.save_items(
        [(1, CapturedSpectrum(spectrum=spec, file_name=f'json={direct}', dirty=True))],
        on_saved=lambda uid, fn: saved.append((uid, fn)),
    )
    assert status == f'Saved as: json={direct}'
    assert saved == [(1, f'json={direct}')]
    assert direct.read_text(encoding='utf-8') == spec.to_json()
    assert not prompts

    # Non-native 'csv=...' extracts path properly and uses win32 '=' prefix on Windows
    monkeypatch.setattr('tobes_ui.types.sys.platform', 'win32')
    saved.clear()
    status_csv = io.save_items(
        [(2, CapturedSpectrum(spectrum=spec, file_name=f'csv={tmp_path / "raw.csv"}', dirty=True))],
        on_saved=lambda uid, fn: saved.append((uid, fn)),
    )
    assert prompts[-1]['initialfile'] == 'raw.csv.json'
    assert prompts[-1]['initialdir'] == tmp_path
    assert saved == [(2, f'json={chosen_csv}')]
    assert status_csv == f'Saved as: json={chosen_csv}'


def test_path_from_template_sanitizes_cross_platform_hazards():
    from tobes_ui.spectrum_io import (  # pylint: disable=import-outside-toplevel
        TIMESTAMP_HUMAN_FORMAT,
        sanitize_filename_component,
        sanitize_output_path,
    )

    ts = datetime(2026, 5, 10, 14, 30, 45, tzinfo=timezone.utc)

    # 1. timestamp_human uses Windows/POSIX-safe punctuation
    rendered_ts = SpectrumIO('{timestamp_human}').path_from_template(
        'json',
        CapturedSpectrum(spectrum=_make_spectrum(name='lamp', ts=ts)),
        with_graph_type=False,
    )
    assert rendered_ts == Path(f'{ts.strftime(TIMESTAMP_HUMAN_FORMAT)}.json')
    assert ':' not in str(rendered_ts)

    # 2. Spectrum name cannot inject subdirectories, illegal chars, or trailing dots
    nasty = _make_spectrum(name='../evil/lamp:1*2?<>|"foo\x01. .', ts=ts)
    out = SpectrumIO('/tmp/out/{name}{graph_type}').path_from_template(
        'png', CapturedSpectrum(spectrum=nasty), graph_type=GraphType.LINE
    )
    assert out == Path('/tmp/out/.._evil_lamp_1_2_____foo_-line.png')

    # 3. Literal illegal chars, reserved Windows device names, and all-dots stems are neutralized
    assert SpectrumIO('/tmp/dir:1/CON').path_from_template(
        'json', CapturedSpectrum(spectrum=nasty), with_graph_type=False
    ) == Path('/tmp/dir_1/_CON.json')
    assert SpectrumIO('lpt9').path_from_template('png', None, with_graph_type=False) == Path(
        '_lpt9.png'
    )
    assert SpectrumIO('...').path_from_template('json', None, with_graph_type=False) == Path(
        'spectrum.json'
    )
    assert SpectrumIO('../rel/{name}').path_from_template(
        'json', CapturedSpectrum(spectrum=_make_spectrum(name='nul', ts=ts))
    ) == Path('../rel/_nul.json')

    assert sanitize_filename_component('..') == ''
    assert sanitize_output_path('COM1/aux. ..txt') == Path('_COM1/_aux.txt')


def test_skip_save_dialog_writes_and_deduplicates_without_prompt(tmp_path: Path):
    def _unexpected_prompt(**_kw):
        raise AssertionError("Save As dialog must not be opened when skip_save_dialog=True")

    spec = _make_spectrum('auto-lamp')
    io = SpectrumIO(
        file_template=str(tmp_path / '{name}{graph_type}'),
        ask_save_path=_unexpected_prompt,
        skip_save_dialog=True,
    )
    assert io.skip_save_dialog is True

    # Multiple unsaved spectra sharing a template are deduplicated without prompting
    saved: list[tuple[int, str]] = []
    entries = [
        (1, CapturedSpectrum(spectrum=spec, file_name=None, dirty=True)),
        (2, CapturedSpectrum(spectrum=spec, file_name=None, dirty=True)),
        (3, CapturedSpectrum(spectrum=spec, file_name=None, dirty=True)),
    ]
    status = io.save_items(entries, on_saved=lambda uid, fn: saved.append((uid, fn)))
    assert status == 'Multi-save 3/3: ok=3'
    p0 = tmp_path / 'auto-lamp.json'
    p1 = tmp_path / 'auto-lamp-1.json'
    p2 = tmp_path / 'auto-lamp-2.json'
    assert saved == [(1, f'json:{p0}'), (2, f'json:{p1}'), (3, f'json:{p2}')]
    assert p0.exists() and p1.exists() and p2.exists()

    # Plot save also bypasses Save As and avoids overwriting existing PNGs
    png_calls: list[str] = []

    class _FakeFig:
        def savefig(self, filename, **_kw):
            png_calls.append(filename)
            Path(filename).write_bytes(b'PNG')

    item = CapturedSpectrum(spectrum=spec)
    assert io.save_plot(_FakeFig(), item, graph_type=GraphType.LINE) == (
        f'Saved as {tmp_path / "auto-lamp-line.png"}'
    )
    assert io.save_plot(_FakeFig(), item, graph_type=GraphType.LINE) == (
        f'Saved as {tmp_path / "auto-lamp-line-1.png"}'
    )
    assert png_calls == [
        str(tmp_path / 'auto-lamp-line.png'),
        str(tmp_path / 'auto-lamp-line-1.png'),
    ]


def test_save_plot_export_dimensions_fixed_and_current(tmp_path: Path):
    import pytest  # pylint: disable=import-outside-toplevel
    from matplotlib.backends.backend_agg import (  # pylint: disable=import-outside-toplevel
        FigureCanvasAgg,
    )
    from matplotlib.figure import Figure  # pylint: disable=import-outside-toplevel
    from PIL import Image  # pylint: disable=import-outside-toplevel

    fig = Figure(figsize=(6.4, 4.8), layout='compressed')
    FigureCanvasAgg(fig)
    fig.add_subplot(111).plot([400, 500, 600], [1, 3, 2])
    orig_size = tuple(fig.get_size_inches())
    item = CapturedSpectrum(spectrum=_make_spectrum('sized'))

    # 1. Fixed mode exports exact configured pixel dimensions and restores figsize
    io = SpectrumIO(
        file_template=str(tmp_path / '{name}'),
        dpi=150,
        skip_save_dialog=True,
        export_size_mode='fixed',
        export_width=1600,
        export_height=900,
    )
    assert io.save_plot(fig, item, graph_type=GraphType.LINE) == (
        f'Saved as {tmp_path / "sized.png"}'
    )
    with Image.open(tmp_path / 'sized.png') as img:
        assert img.size == (1600, 900)
    assert tuple(fig.get_size_inches()) == pytest.approx(orig_size)

    # 2. Restores original figure size even if savefig raises OSError
    io_fail = SpectrumIO(
        ask_save_path=lambda **_kw: str(tmp_path / 'no_such_dir' / 'fail.png'),
        dpi=150,
        export_size_mode='fixed',
        export_width=1280,
        export_height=720,
    )
    fail_status = io_fail.save_plot(fig, item, graph_type=GraphType.LINE)
    assert fail_status is not None and fail_status.startswith('Save plot failed: ')
    assert tuple(fig.get_size_inches()) == pytest.approx(orig_size)

    # 3. Current mode renders at figure's current size * dpi
    io.export_size_mode = 'current'
    assert io.save_plot(fig, item, graph_type=GraphType.LINE) == (
        f'Saved as {tmp_path / "sized-1.png"}'
    )
    with Image.open(tmp_path / 'sized-1.png') as img:
        assert img.size == (round(orig_size[0] * 150), round(orig_size[1] * 150))

    with pytest.raises(ValueError, match='export_size_mode'):
        io.export_size_mode = 'stretch'
    with pytest.raises(ValueError, match='export_width'):
        io.export_width = 0
    with pytest.raises(ValueError, match='export_height'):
        io.export_height = True  # type: ignore[assignment]


def test_open_file_type_ordering_remembering_and_fixed_mode():
    import pytest  # pylint: disable=import-outside-toplevel
    from tobes_ui.spectrum_io import (  # pylint: disable=import-outside-toplevel
        OPEN_FILETYPES,
        ordered_open_filetypes,
    )

    assert ordered_open_filetypes('json') == OPEN_FILETYPES
    assert ordered_open_filetypes('csv')[0] == ('CSV / Text files', '*.csv *.tsv *.txt')
    assert ordered_open_filetypes('ohs')[0] == ('OHS files', '*.ohs')
    assert ordered_open_filetypes('supported')[0] == (
        'Supported files',
        '*.json *.csv *.tsv *.txt *.ohs',
    )
    assert ordered_open_filetypes('all')[0] == ('All files', '*.*')
    assert ordered_open_filetypes('unknown') == OPEN_FILETYPES

    spec = _make_spectrum('loaded')
    calls: list[dict] = []
    responses: list[tuple[str, ...]] = []

    def _ask_open(**kwargs):
        calls.append(kwargs)
        return responses.pop(0)

    io = SpectrumIO(
        ask_open_paths=_ask_open,
        loader=lambda path: (spec, f'load:{path}'),
    )
    assert io.open_file_type == 'last'
    assert io.last_open_file_type == 'json'

    with pytest.raises(ValueError, match='open_file_type'):
        io.open_file_type = 'xml'

    # Starts with JSON first, then remembers CSV -> OHS -> Supported -> All
    responses.extend([
        ('/tmp/a.csv',),
        (),  # cancel must NOT overwrite last_open_file_type
        ('/tmp/b.ohs',),
        ('/tmp/c.json', '/tmp/d.csv'),
        ('/tmp/e.dat',),
        ('/tmp/sample.txt',),
        ('/tmp/sample.tsv',),
    ])

    io.prompt_and_load_files()
    assert calls[-1]['filetypes'][0] == ('JSON files', '*.json')
    assert io.last_open_file_type == 'csv'

    assert io.prompt_and_load_files() is None
    assert calls[-1]['filetypes'][0] == ('CSV / Text files', '*.csv *.tsv *.txt')
    assert io.last_open_file_type == 'csv'

    io.prompt_and_load_files()
    assert calls[-1]['filetypes'][0] == ('CSV / Text files', '*.csv *.tsv *.txt')
    assert io.last_open_file_type == 'ohs'

    io.prompt_and_load_files()
    assert calls[-1]['filetypes'][0] == ('OHS files', '*.ohs')
    assert io.last_open_file_type == 'supported'

    io.prompt_and_load_files()
    assert calls[-1]['filetypes'][0] == ('Supported files', '*.json *.csv *.tsv *.txt *.ohs')
    assert io.last_open_file_type == 'all'

    io.prompt_and_load_files()
    assert io.last_open_file_type == 'csv'

    io.prompt_and_load_files()
    assert io.last_open_file_type == 'csv'

    # Fixed mode always keeps the configured filter first
    io.open_file_type = 'csv'
    responses.append(('/tmp/f.json',))
    io.prompt_and_load_files()
    assert calls[-1]['filetypes'][0] == ('CSV / Text files', '*.csv *.tsv *.txt')
    responses.append(('/tmp/g.ohs',))
    io.prompt_and_load_files()
    assert calls[-1]['filetypes'][0] == ('CSV / Text files', '*.csv *.tsv *.txt')


def test_open_file_type_typevariable_honored_with_tk(monkeypatch):
    import tkinter as tk  # pylint: disable=import-outside-toplevel

    try:
        root = tk.Tk()
    except tk.TclError:
        return
    root.withdraw()
    try:
        spec = _make_spectrum('loaded')
        tk_calls: list[dict] = []

        def _fake_askopenfilenames(**kwargs):
            tk_calls.append(kwargs)
            kwargs['typevariable'].set('OHS files')
            return ('/tmp/weird_name.dat',)

        monkeypatch.setattr(
            'tobes_ui.spectrum_io.filedialog.askopenfilenames', _fake_askopenfilenames
        )
        tk_io = SpectrumIO(loader=lambda path: (spec, f'load:{path}'))
        tk_io.prompt_and_load_files()
        assert 'typevariable' in tk_calls[0]
        assert tk_io.last_open_file_type == 'ohs'
    finally:
        root.destroy()


def test_save_items_clean_non_native_converts_to_json(tmp_path: Path):
    spec = _make_spectrum('conv-lamp')
    dialog_calls: list[dict] = []
    out_idx = 0

    def _ask_save(**kwargs):
        nonlocal out_idx
        dialog_calls.append(kwargs)
        out_idx += 1
        return str(tmp_path / f'out_{out_idx}.json')

    io = SpectrumIO(file_template=str(tmp_path / '{name}'), ask_save_path=_ask_save)

    for idx, (prefix, src_name) in enumerate(
        (
            ('csv:', 'sample.csv'),
            ('ohs:', 'sample.ohs'),
            ('txt:', 'sample.txt'),
            ('csv=', 'sample_eq.csv'),
        ),
        start=1,
    ):
        saved_cb: list[tuple[int, str]] = []
        src = tmp_path / src_name
        status = io.save_items(
            [(idx, CapturedSpectrum(spectrum=spec, file_name=f'{prefix}{src}', dirty=False))],
            on_saved=lambda uid, fn, cb=saved_cb: cb.append((uid, fn)),
        )
        expected_out = tmp_path / f'out_{idx}.json'
        assert dialog_calls[-1]['initialfile'] == f'{src_name}.json'
        assert dialog_calls[-1]['initialdir'] == tmp_path
        assert expected_out.read_text(encoding='utf-8') == spec.to_json()
        assert saved_cb == [(idx, f'json:{expected_out}')]
        assert status == f'Saved as: json:{expected_out}'


def test_save_items_skips_clean_live_and_respects_only_dirty(tmp_path: Path):
    spec = _make_spectrum('conv-lamp')
    dialog_calls: list[dict] = []
    chosen_live = tmp_path / 'live_out.json'

    def _ask_save(**kwargs):
        dialog_calls.append(kwargs)
        return str(chosen_live)

    io = SpectrumIO(file_template=str(tmp_path / '{name}'), ask_save_path=_ask_save)

    # Clean native JSON, clean file_name=None, and clean live items are skipped with no dialog
    skipped_items = (
        CapturedSpectrum(
            spectrum=spec, file_name=f'json:{tmp_path / "native.json"}', dirty=False
        ),
        CapturedSpectrum(spectrum=spec, file_name=None, dirty=False),
        LiveCapturedSpectrum(spectrum_callable=lambda: spec, file_name=None, dirty=False),
        LiveCapturedSpectrum(
            spectrum_callable=lambda: spec, file_name=f'csv:{tmp_path / "live.csv"}', dirty=False
        ),
    )
    for skipped in skipped_items:
        assert io.save_items([(99, skipped)]) == 'Not saved: not dirty.'
    assert not dialog_calls

    # Dirty live spectrum still saves normally
    live_dirty = LiveCapturedSpectrum(spectrum_callable=lambda: spec, file_name=None, dirty=True)
    assert io.save_items([(50, live_dirty)]) == f'Saved as: json:{chosen_live}'
    assert chosen_live.read_text(encoding='utf-8') == spec.to_json()
    assert len(dialog_calls) == 1

    # only_dirty=True skips clean non-native files while saving dirty items
    dirty_json_path = tmp_path / 'dirty.json'
    clean_csv = CapturedSpectrum(
        spectrum=spec, file_name=f'csv:{tmp_path / "a.csv"}', dirty=False
    )
    dirty_json = CapturedSpectrum(spectrum=spec, file_name=f'json:{dirty_json_path}', dirty=True)
    saved_batch: list[tuple[int, str]] = []
    batch_status = io.save_items(
        [(1, clean_csv), (2, dirty_json)],
        on_saved=lambda uid, fn: saved_batch.append((uid, fn)),
        only_dirty=True,
    )
    assert len(dialog_calls) == 1
    assert saved_batch == [(2, f'json:{dirty_json_path}')]
    assert dirty_json_path.read_text(encoding='utf-8') == spec.to_json()
    assert batch_status == 'Multi-save 1/2: ok=1, not dirty=1'


def test_plot_gui_action_save_clean_non_native_and_only_dirty(tmp_path: Path):
    spec = _make_spectrum('gui-conv')
    statuses: list[str] = []
    dialogs: list[dict] = []

    class _StatusLabel:
        def config(self, **kwargs):
            statuses.append(kwargs['text'])

    converted_path = tmp_path / 'converted.json'
    dirty_path = tmp_path / 'already_dirty.json'
    gui = make_headless_plot_gui(
        graph=None,
        graph_type=GraphType.LINE,
        history_size=5,
        io=SpectrumIO(
            file_template=str(tmp_path / '{name}'),
            ask_save_path=lambda **kw: (dialogs.append(kw), str(converted_path))[1],
        ),
        status_bar=StatusBarWidgets(status_label=_StatusLabel()),
    )

    # Clean CSV loaded -> explicit action_save('current') converts to JSON
    gui._state.add_loaded(f'csv:{tmp_path / "in.csv"}', spec, dirty=False)
    csv_item = gui._state.current
    assert csv_item is not None and csv_item.dirty is False

    gui.action_save('current')
    assert len(dialogs) == 1
    assert csv_item.file_name == f'json:{converted_path}'
    assert csv_item.dirty is False
    assert converted_path.read_text(encoding='utf-8') == spec.to_json()
    assert statuses[-1] == f'Saved as: json:{converted_path}'

    # Repeating explicit save on the converted JSON item is rejected as not dirty
    gui.action_save('current')
    assert len(dialogs) == 1
    assert statuses[-1] == 'Not saved: not dirty.'

    # only_dirty=True skips a clean non-native file while saving a dirty item
    gui._state.add_loaded(f'csv:{tmp_path / "ref.csv"}', spec, dirty=False)
    ref_item = gui._state.current
    gui._state.add_loaded(f'json:{dirty_path}', spec, dirty=True)
    dirty_item = gui._state.current
    assert ref_item is not None and dirty_item is not None

    gui.action_save([ref_item.uid, dirty_item.uid], only_dirty=True)
    assert len(dialogs) == 1
    assert ref_item.file_name == f'csv:{tmp_path / "ref.csv"}'
    assert dirty_item.dirty is False
    assert dirty_path.read_text(encoding='utf-8') == spec.to_json()
    assert statuses[-1] == 'Multi-save 1/2: ok=1, not dirty=1'
