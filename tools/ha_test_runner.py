"""Backward compatibility -- use tools.testing.ha_test_runner instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.testing.ha_test_runner")

# Make sys.modules["tools.ha_test_runner"] point to the real module so that
# ``from tools.ha_test_runner import X`` and ``@patch("tools.ha_test_runner.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
