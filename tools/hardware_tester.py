"""Backward compatibility -- use tools.device.hardware_tester instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.device.hardware_tester")

# Make sys.modules["tools.hardware_tester"] point to the real module so that
# ``from tools.hardware_tester import X`` and ``@patch("tools.hardware_tester.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
