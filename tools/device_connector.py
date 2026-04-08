"""Backward compatibility -- use tools.device.connector instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.device.connector")

# Make sys.modules["tools.device_connector"] point to the real module so that
# ``from tools.device_connector import X`` and ``@patch("tools.device_connector.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
