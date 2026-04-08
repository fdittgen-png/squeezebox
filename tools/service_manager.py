"""Backward compatibility -- use tools.services.service_manager instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.services.service_manager")

# Make sys.modules["tools.service_manager"] point to the real module so that
# ``from tools.service_manager import X`` and ``@patch("tools.service_manager.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
