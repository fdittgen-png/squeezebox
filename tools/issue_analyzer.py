"""Backward compatibility -- use tools.analysis.issue_analyzer instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.analysis.issue_analyzer")

# Make sys.modules["tools.issue_analyzer"] point to the real module so that
# ``from tools.issue_analyzer import X`` and ``@patch("tools.issue_analyzer.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
