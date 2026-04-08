"""Backward compatibility -- use tools.storage.partition_simulator instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.storage.partition_simulator")

# Make sys.modules["tools.partition_simulator"] point to the real module so that
# ``from tools.partition_simulator import X`` and ``@patch("tools.partition_simulator.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
