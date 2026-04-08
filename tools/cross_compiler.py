"""Backward compatibility -- use tools.build.cross_compiler instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.build.cross_compiler")

# Make sys.modules["tools.cross_compiler"] point to the real module so that
# ``from tools.cross_compiler import X`` and ``@patch("tools.cross_compiler.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
