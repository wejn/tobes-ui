"""Pytest configuration and global test isolation fixtures."""

from pathlib import Path
import sys

import pytest

from tobes_ui.app_settings import DEFAULT_ICON_SIZE
from tobes_ui.logger import LOGGER
from tobes_ui.ui_elements import set_icon_size


def pytest_addoption(parser):
    """Register custom pytest command-line options."""
    parser.addoption(
        "--torchbearer",
        action="store_true",
        default=False,
        help="Run torchbearer tests",
    )


def pytest_collection_modifyitems(config, items):
    """Skip hardware-dependent torchbearer tests unless --torchbearer is passed."""
    if config.getoption("--torchbearer"):
        return

    skip_torchbearer = pytest.mark.skip(reason="Use --torchbearer to run these tests")

    for item in items:
        if "test_torchbearer.py" in item.nodeid:
            item.add_marker(skip_torchbearer)


@pytest.fixture(autouse=True)
def _isolate_user_config_and_global_state(tmp_path, monkeypatch):
    """Prevent tests from reading/writing user config files or leaking global UI/log state."""
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path / 'xdg_config'))
    monkeypatch.setenv('APPDATA', str(tmp_path / 'appdata'))
    if sys.platform == 'darwin':
        monkeypatch.setattr(Path, 'home', classmethod(lambda _cls: tmp_path / 'home'))

    orig_level = LOGGER.level
    set_icon_size(DEFAULT_ICON_SIZE)
    try:
        yield
    finally:
        set_icon_size(DEFAULT_ICON_SIZE)
        LOGGER.setLevel(orig_level)
