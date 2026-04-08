"""Backward compatibility -- use tools.bluos.mdns instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.bluos.mdns")

# Make sys.modules["tools.bluos_mdns"] point to the real module so that
# ``from tools.bluos_mdns import X`` and ``@patch("tools.bluos_mdns.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
