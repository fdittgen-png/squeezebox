"""Backward compatibility -- use tools.analysis.research_docs instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.analysis.research_docs")

# Make sys.modules["tools.research_docs"] point to the real module so that
# ``from tools.research_docs import X`` and ``@patch("tools.research_docs.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
