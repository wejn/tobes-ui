"""All the different spectrometer implementations supported by tobes"""
import os

from tobes_ui.plugins import load_plugins

_loaded, _failed_plugins = load_plugins(__name__, os.path.dirname(__file__))
__all__ = ['failed_plugins', *_loaded]


def failed_plugins():
    """Returns dict of failed plugins and the reason they failed"""
    return _failed_plugins.copy()
