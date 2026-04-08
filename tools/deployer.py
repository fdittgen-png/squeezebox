"""Backward compatibility -- use tools.deploy.deployer instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.deploy.deployer")

# Make sys.modules["tools.deployer"] point to the real module so that
# ``from tools.deployer import X`` and ``@patch("tools.deployer.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
