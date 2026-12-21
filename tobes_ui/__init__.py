"""Totally Bearable Spectrometer UI package."""

import numpy as _np


def _ensure_numpy_compat(numpy_module=_np) -> None:
    """Restore ``np.float_`` removed in NumPy 2.0 for older colour-science releases.

    Some environments (e.g. newer Python versions falling back to older
    ``colour-science`` packages) evaluate ``np.finfo(np.float_).eps`` during
    ``import colour``. See issue #31.
    """
    if not hasattr(numpy_module, 'float_'):
        setattr(numpy_module, 'float_', numpy_module.float64)


_ensure_numpy_compat()
