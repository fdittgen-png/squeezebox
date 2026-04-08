"""Backward compatibility -- use tools.deploy.alsa_config instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.deploy.alsa_config")

# Make sys.modules["tools.alsa_config"] point to the real module so that
# ``from tools.alsa_config import X`` and ``@patch("tools.alsa_config.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
