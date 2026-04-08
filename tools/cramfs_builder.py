"""Backward compatibility -- use tools.firmware.cramfs_builder instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.firmware.cramfs_builder")

# Make sys.modules["tools.cramfs_builder"] point to the real module so that
# ``from tools.cramfs_builder import X`` and ``@patch("tools.cramfs_builder.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
