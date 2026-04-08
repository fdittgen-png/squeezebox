"""Backward compatibility -- use tools.firmware.cramfs_overlay instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.firmware.cramfs_overlay")

# Make sys.modules["tools.cramfs_overlay"] point to the real module so that
# ``from tools.cramfs_overlay import X`` and ``@patch("tools.cramfs_overlay.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
