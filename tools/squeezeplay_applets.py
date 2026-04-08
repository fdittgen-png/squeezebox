"""Backward compatibility -- use tools.streaming.squeezeplay_applets instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.streaming.squeezeplay_applets")

# Make sys.modules["tools.squeezeplay_applets"] point to the real module so that
# ``from tools.squeezeplay_applets import X`` and ``@patch("tools.squeezeplay_applets.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
