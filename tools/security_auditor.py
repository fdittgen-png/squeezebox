"""Backward compatibility -- use tools.security.security_auditor instead."""
import importlib as _importlib
import sys as _sys

# Import the real module from its new location
_real = _importlib.import_module("tools.security.security_auditor")

# Make sys.modules["tools.security_auditor"] point to the real module so that
# ``from tools.security_auditor import X`` and ``@patch("tools.security_auditor.X")``
# both resolve to the real module's namespace.
_sys.modules[__name__] = _real
