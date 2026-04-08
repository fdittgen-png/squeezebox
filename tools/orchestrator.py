"""Backward compatibility -- use tools.analysis.orchestrator instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.analysis.orchestrator")

# Make sys.modules["tools.orchestrator"] point to the real module so that
# ``from tools.orchestrator import X`` and ``@patch("tools.orchestrator.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
