"""Backward compatibility -- use tools.device.test_runner instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.device.test_runner")

# Make sys.modules["tools.device_test_runner"] point to the real module so that
# ``from tools.device_test_runner import X`` and ``@patch("tools.device_test_runner.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
