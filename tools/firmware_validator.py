"""Backward compatibility -- use tools.firmware.validator instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.firmware.validator")

# Make sys.modules["tools.firmware_validator"] point to the real module so that
# ``from tools.firmware_validator import X`` and ``@patch("tools.firmware_validator.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
