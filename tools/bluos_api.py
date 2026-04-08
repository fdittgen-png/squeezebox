"""Backward compatibility -- use tools.bluos.api instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.bluos.api")

# Make sys.modules["tools.bluos_api"] point to the real module so that
# ``from tools.bluos_api import X`` and ``@patch("tools.bluos_api.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
