# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-04-08

### Added
- CLI tools for device management, firmware building, and security auditing
- BluOS API facade for BluOS controller app compatibility
- Device connector with SSH-based management and health monitoring
- Cross-compilation runner with build recipes for ARM target packages
- Build pipeline orchestrator and toolchain verification
- Security auditor with NVD vulnerability database integration
- Home Assistant test runner and SD card tester
- Comprehensive test suite with unit and integration tests
- CI pipeline with ruff linting and format checking

### Security
- SSH password moved from hardcoded default to environment variable lookup
- HTTP authentication added to BluOS facade server
- Shell injection vectors replaced with safe subprocess calls
- NVD API rate limiting to respect upstream quotas

### Changed
- Dockerfile upgraded to Ubuntu 18.04 base image
- Tools reorganized into sub-packages (bluos, build, device, security)

### Fixed
- Ruff violations resolved across all tool modules
- Error handling standardized with consistent exception hierarchy
- Duplicate dataclasses consolidated into shared models
