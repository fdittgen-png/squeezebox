"""Backward compatibility -- use tools.firmware.packager instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.firmware.packager")

# Make sys.modules["tools.firmware_packager"] point to the real module so that
# ``from tools.firmware_packager import X`` and ``@patch("tools.firmware_packager.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
