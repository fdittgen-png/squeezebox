"""Deprecated: use tools.cross_compile_runner instead.

This module is a backward-compatibility shim.  All classes, constants, and
functions that used to live here have been consolidated into
``tools.cross_compile_runner`` (GitHub issue #87).
"""

from tools.build.cross_compile_runner import (  # noqa: F401 -- re-exports
    _BINARY_SIZE_ESTIMATES,
    _DEFAULT_CONFIGURE_ARGS,
    PACKAGES,
    CrossCompileConfig,
    PackageSource,
    _generate_make_commands,
    check_dependencies,
    estimate_binary_size,
    format_package_summary,
    generate_autotools_commands,
    generate_build_script,
    generate_cmake_commands,
    generate_integration_config,
)
