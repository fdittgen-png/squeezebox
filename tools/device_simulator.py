"""Backward compatibility -- use tools.device.simulator instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.device.simulator")

# Make sys.modules["tools.device_simulator"] point to the real module so that
# ``from tools.device_simulator import X`` and ``@patch("tools.device_simulator.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
