"""Backward compatibility -- use tools.bluos.bridge instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.bluos.bridge")

# Make sys.modules["tools.bluos_bridge"] point to the real module so that
# ``from tools.bluos_bridge import X`` and ``@patch("tools.bluos_bridge.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
