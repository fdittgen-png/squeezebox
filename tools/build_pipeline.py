"""Backward compatibility -- use tools.build.pipeline instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.build.pipeline")

# Make sys.modules["tools.build_pipeline"] point to the real module so that
# ``from tools.build_pipeline import X`` and ``@patch("tools.build_pipeline.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
