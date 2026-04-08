"""Backward compatibility -- use tools.build.toolchain instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.build.toolchain")

# Make sys.modules["tools.toolchain"] point to the real module so that
# ``from tools.toolchain import X`` and ``@patch("tools.toolchain.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
