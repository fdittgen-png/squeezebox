"""Backward compatibility -- use tools.bluos.lsdp instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.bluos.lsdp")

# Make sys.modules["tools.bluos_lsdp"] point to the real module so that
# ``from tools.bluos_lsdp import X`` and ``@patch("tools.bluos_lsdp.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
