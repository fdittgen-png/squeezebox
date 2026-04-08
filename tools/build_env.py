"""Backward compatibility -- use tools.build.env instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.build.env")

# Make sys.modules["tools.build_env"] point to the real module so that
# ``from tools.build_env import X`` and ``@patch("tools.build_env.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
