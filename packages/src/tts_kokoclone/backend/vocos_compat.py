# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Tiny stand-in for the only ``scipy`` function vocos uses.

``vocos`` imports scipy just for ``scipy.signal.cosine`` (a window function).
Shipping the whole of scipy (~70 MB) for one window is wasteful, so packaged
builds exclude scipy and install this shim before importing vocos.  The math is
adapted from ``scipy.signal.windows.cosine`` (BSD-3-Clause).
"""

from __future__ import annotations

import sys
import types

import numpy as np


def _extend(length: int, sym: bool) -> tuple[int, bool]:
    if length < 1:
        return 0, False
    if length == 1:
        return 1, False
    if not sym:
        return length + 1, True
    return length, False


def cosine(length: int, sym: bool = True) -> np.ndarray:
    """Drop-in replacement for ``scipy.signal.windows.cosine``."""
    size, needs_trunc = _extend(int(length), bool(sym))
    if size < 1:
        return np.array([])
    window = np.sin(np.pi / size * (np.arange(size, dtype=np.float64) + 0.5))
    return window[:-1] if needs_trunc else window


def ensure_scipy_signal(*, force: bool = False) -> bool:
    """Make sure ``scipy.signal.cosine`` is importable.

    Returns True when a stub had to be installed (i.e. scipy is absent or
    ``force`` was requested), False when the real scipy is available.
    """
    if not force:
        try:
            import scipy.signal  # noqa: F401

            return False
        except Exception:  # noqa: BLE001 - scipy is optional in packaged builds
            pass
    module = types.ModuleType("scipy")
    signal = types.ModuleType("scipy.signal")
    signal.cosine = cosine  # type: ignore[attr-defined]
    signal.windows = types.SimpleNamespace(cosine=cosine)  # type: ignore[attr-defined]
    module.signal = signal  # type: ignore[attr-defined]
    module.windows = signal.windows  # type: ignore[attr-defined]
    sys.modules["scipy"] = module
    sys.modules["scipy.signal"] = signal
    return True
