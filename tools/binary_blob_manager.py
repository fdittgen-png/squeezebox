"""Backward compatibility -- use tools.security.binary_blob_manager instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.security.binary_blob_manager")

# Make sys.modules["tools.binary_blob_manager"] point to the real module so that
# ``from tools.binary_blob_manager import X`` and ``@patch("tools.binary_blob_manager.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
