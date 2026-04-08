"""Backward compatibility -- use tools.streaming.streaming_config instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.streaming.streaming_config")

# Make sys.modules["tools.streaming_config"] point to the real module so that
# ``from tools.streaming_config import X`` and ``@patch("tools.streaming_config.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
