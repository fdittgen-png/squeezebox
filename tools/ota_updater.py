"""Backward compatibility -- use tools.deploy.ota_updater instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.deploy.ota_updater")

# Make sys.modules["tools.ota_updater"] point to the real module so that
# ``from tools.ota_updater import X`` and ``@patch("tools.ota_updater.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
