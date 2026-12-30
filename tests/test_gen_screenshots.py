"""Tests for helpers/gen_screenshots.py."""

import os
from pathlib import Path
import sys
import warnings

import numpy as np
from PIL import Image, ImageSequence
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from helpers import gen_screenshots  # pylint: disable=wrong-import-position
from tobes_ui.spectrometer import Spectrometer  # pylint: disable=wrong-import-position


def test_save_frames_single_png(tmp_path: Path) -> None:
    """Single frame saves as a static lossless PNG with exact pixels."""
    img = Image.new('RGB', (48, 32), (12, 34, 56))
    img.putpixel((5, 7), (255, 128, 0))
    out = tmp_path / 'static.png'

    gen_screenshots.save_frames(out, [img])

    with Image.open(out) as loaded:
        assert loaded.size == (48, 32)
        assert not getattr(loaded, 'is_animated', False)
        assert getattr(loaded, 'n_frames', 1) == 1
        assert loaded.getpixel((5, 7)) == (255, 128, 0)
        assert loaded.getpixel((0, 0)) == (12, 34, 56)


def test_save_frames_animated_apng(tmp_path: Path) -> None:
    """Multiple frames save as a lossless animated APNG with exact frame pixels."""
    colors = [(20, 40, 60), (200, 30, 90), (15, 180, 120)]
    frames = [Image.new('RGB', (64, 40), color) for color in colors]
    out = tmp_path / 'anim.png'

    gen_screenshots.save_frames(out, frames, durations_ms=1500)

    with Image.open(out) as loaded:
        assert getattr(loaded, 'is_animated', False)
        assert getattr(loaded, 'n_frames', 1) == 3
        recovered = [
            frame.convert('RGB').getpixel((10, 10))
            for frame in ImageSequence.Iterator(loaded)
        ]
    assert recovered == colors


def test_save_frames_empty_raises(tmp_path: Path) -> None:
    """Saving an empty frame list raises ValueError."""
    with pytest.raises(ValueError):
        gen_screenshots.save_frames(tmp_path / 'empty.png', [])


def test_demo_live_spectrometer_capabilities() -> None:
    """DemoLiveSpectrometer exposes capture-control properties without registering."""
    spec = gen_screenshots.DemoLiveSpectrometer()
    try:
        props = {entry['name'] for entry in spec.properties_list()}
        assert {
            'correct_dark_counts',
            'correct_nonlinearity',
            'max_fps',
            'exposure_mode',
            'exposure_time',
        }.issubset(props)
        exp_info = spec.property_info('exposure_time')
        assert exp_info['min'] == 1000
        assert exp_info['max'] == 1000000
        assert 'demo' not in Spectrometer.spectrometer_types()
        assert all(
            cls is not gen_screenshots.DemoLiveSpectrometer
            for cls in Spectrometer._registry  # pylint: disable=protected-access
        )
    finally:
        spec.cleanup()


def test_cli_list_and_unknown_only(capsys: pytest.CaptureFixture[str]) -> None:
    """CLI lists all shots and rejects unknown --only names cleanly."""
    exit_code = gen_screenshots.main(['--list'])
    assert exit_code == 0
    stdout = capsys.readouterr().out
    for spec in gen_screenshots.SHOT_SPECS:
        assert spec.name in stdout
        assert spec.filename in stdout

    with pytest.raises(SystemExit) as exc_info:
        gen_screenshots.main(['--only', 'does-not-exist'])
    assert 'does-not-exist' in str(exc_info.value)


@pytest.mark.skipif(not os.environ.get('DISPLAY'), reason='Requires X11 DISPLAY (xvfb-run)')
def test_generate_single_shot_smoke(tmp_path: Path) -> None:
    """End-to-end live-Tk smoke capture produces a non-blank PNG with no warnings."""
    shot = gen_screenshots.SHOTS_BY_NAME['spectrum']
    with warnings.catch_warnings():
        warnings.simplefilter('error', UserWarning)
        warnings.simplefilter('error', RuntimeWarning)
        written = gen_screenshots.generate_shots(
            [shot],
            tmp_path,
            gen_screenshots.RenderConfig(
                width=900,
                height=680,
                dpi=96,
                strict_warnings=True,
            ),
        )

    assert len(written) == 1
    out_path = written[0]
    assert out_path.exists()
    with Image.open(out_path) as loaded:
        assert loaded.size == (900, 680)
        arr = np.asarray(loaded)
    assert arr.std() > 10.0


def test_isolated_settings_uses_small_icons() -> None:
    """Screenshot settings default to small icons and 120 DPI."""
    settings = gen_screenshots._isolated_settings()  # pylint: disable=protected-access
    assert settings.icon_size == 'small'
    assert gen_screenshots.DEFAULT_DPI == 120
