"""Deprecated: use tools.build_pipeline instead.

This module is a backward-compatibility shim.  All classes, constants, and
functions that used to live here have been consolidated into
``tools.build_pipeline`` (GitHub issue #87).
"""

from tools.build.pipeline import (  # noqa: F401 -- re-exports
    DEFAULT_CONFIG,
    BuildConfig,
    build_firmware,
    clone_sources,
    format_build_instructions,
    generate_docker_compose,
    generate_dockerfile,
    validate_build_prerequisites,
)
