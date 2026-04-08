"""Backward compatibility -- use tools.build.cross_compile_runner instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.build.cross_compile_runner")

# Make sys.modules["tools.cross_compile_runner"] point to the real module so that
# ``from tools.cross_compile_runner import X`` and ``@patch("tools.cross_compile_runner.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
