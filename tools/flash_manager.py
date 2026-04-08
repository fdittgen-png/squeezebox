"""Backward compatibility -- use tools.storage.flash_manager instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.storage.flash_manager")

# Make sys.modules["tools.flash_manager"] point to the real module so that
# ``from tools.flash_manager import X`` and ``@patch("tools.flash_manager.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
