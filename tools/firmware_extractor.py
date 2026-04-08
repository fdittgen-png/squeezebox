"""Backward compatibility -- use tools.firmware.extractor instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.firmware.extractor")

# Make sys.modules["tools.firmware_extractor"] point to the real module so that
# ``from tools.firmware_extractor import X`` and ``@patch("tools.firmware_extractor.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
