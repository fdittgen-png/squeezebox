"""Backward compatibility -- use tools.storage.sd_card_manager instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.storage.sd_card_manager")

# Make sys.modules["tools.sd_card_manager"] point to the real module so that
# ``from tools.sd_card_manager import X`` and ``@patch("tools.sd_card_manager.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
