"""Backward compatibility -- use tools.services.ha_integration instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.services.ha_integration")

# Make sys.modules["tools.ha_integration"] point to the real module so that
# ``from tools.ha_integration import X`` and ``@patch("tools.ha_integration.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
