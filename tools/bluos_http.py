"""Backward compatibility -- use tools.bluos.http instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.bluos.http")

# Make sys.modules["tools.bluos_http"] point to the real module so that
# ``from tools.bluos_http import X`` and ``@patch("tools.bluos_http.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
