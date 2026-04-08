"""Backward compatibility -- use tools.testing.resource_profiler instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.testing.resource_profiler")

# Make sys.modules["tools.resource_profiler"] point to the real module so that
# ``from tools.resource_profiler import X`` and ``@patch("tools.resource_profiler.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
