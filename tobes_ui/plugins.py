"""Shared plugin-discovery helper for package-based plugin registries."""

import importlib
import pkgutil
import sys


def load_plugins(package_name: str, package_dir: str) -> tuple[list[str], dict[str, str]]:
    """Discover and import plugin submodules in `package_dir` under `package_name`.

    Attaches each loaded submodule to `sys.modules[package_name]` and returns
    ``(loaded_names, failed_plugins)``.
    """
    loaded: list[str] = []
    failed: dict[str, str] = {}
    pkg = sys.modules[package_name]
    for _, name, _ in pkgutil.iter_modules([package_dir]):
        try:
            mod = importlib.import_module(f"{package_name}.{name}")
            setattr(pkg, name, mod)
            loaded.append(name)
        except ImportError as ex:
            failed[name] = str(ex)
        except Exception as ex:  # pylint: disable=broad-exception-caught
            failed[name] = f"Unexpected error: {ex}"
    return loaded, failed
