"""Backward compatibility -- use tools.streaming.lms_client instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.streaming.lms_client")

# Make sys.modules["tools.lms_client"] point to the real module so that
# ``from tools.lms_client import X`` and ``@patch("tools.lms_client.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
