# Developer Guide

This document covers development workflows for the Squeezebox Touch custom firmware project.

## Python Development Environment

### Prerequisites

- Python 3.9 or later
- pip

### Setup

```bash
# Clone the repository
git clone https://github.com/fdittgen-png/squeezebox.git
cd squeezebox

# Install in development mode with test dependencies
pip install -e ".[dev]"
```

### Using the CLI

The project provides a unified CLI with 17 subcommands for firmware operations, build management, service control, and testing.

```bash
# Show all available commands
python -m tools --help

# Show version
python -m tools --version
```

See [CLI.md](CLI.md) for the full command reference.

## Running Tests

### Unit Tests

```bash
# Run all unit tests
python -m pytest tests/ -v

# Run a specific test file
python -m pytest tests/test_firmware_packager.py -v

# Run a specific test function
python -m pytest tests/test_firmware_packager.py::TestPackageFirmware::test_valid_manifest -v
```

### Test Coverage

```bash
# Run with coverage report
python -m pytest tests/ --cov=tools --cov-report=term-missing

# Generate HTML coverage report
python -m pytest tests/ --cov=tools --cov-report=html
open htmlcov/index.html
```

### Integration Tests

Integration tests require a running LMS instance. Use Docker Compose to start one:

```bash
# Start LMS for integration testing
docker compose -f build/docker-compose.test.yml up -d

# Wait for LMS to be healthy, then run integration tests
python -m pytest tests/integration/ -v -m integration

# Stop LMS when done
docker compose -f build/docker-compose.test.yml down
```

### Emulation Tests

Emulation tests use QEMU and CramFS tools to test firmware operations. These require the test Docker image:

```bash
# Build the test image
docker build -t squeezebox-test -f build/Dockerfile.test .

# Run emulation tests
docker run --rm --privileged squeezebox-test \
    python3 -m pytest tests/ -v -k "emulation or cramfs or qemu"
```

### Full Test Suite

Use the test runner script to run everything:

```bash
# Run unit tests only (default)
./build/run-tests.sh unit

# Run integration tests (starts LMS automatically)
./build/run-tests.sh integration

# Run emulation tests (builds Docker image)
./build/run-tests.sh emulation

# Run all test suites
./build/run-tests.sh all
```

Or use Docker Compose for full orchestration:

```bash
docker compose -f build/docker-compose.fulltest.yml up --abort-on-container-exit
```

## Development Workflows

### SD Card Boot Script Workflow

The SD card boot script (`squeezeos-boot.sh`) enables rapid iteration without reflashing NAND:

1. Place a modified root filesystem on an SD card.
2. Insert the SD card and boot the Touch.
3. The bootloader checks for `squeezeos-boot.sh` on the SD card and executes it.
4. The script can mount an overlay filesystem from the SD card, replacing or augmenting the NAND rootfs.

This allows testing changes without modifying the on-device firmware.

```bash
# Example: SD card directory structure
/mnt/sdcard/
  squeezeos-boot.sh       # Boot script (executed by init)
  overlay/                # Files overlaid onto rootfs
    etc/
      shairport-sync.conf # Custom config
    usr/
      bin/
        shairport-sync    # Custom binary
```

### SD Card Dev Workflow

For iterative development using an SD card:

1. Prepare the SD card with a FAT32 partition.
2. Copy your modified files to the overlay directory.
3. Insert the card and reboot the Touch.
4. Test your changes.
5. SSH in for live debugging if needed.
6. Power off, remove the SD card, make changes on your workstation, repeat.

```bash
# Mount the SD card on your workstation
mount /dev/sdX1 /mnt/sdcard

# Copy updated files
cp -r output/overlay/* /mnt/sdcard/overlay/

# Safely eject
umount /mnt/sdcard
```

### SSH Deploy Workflow

For quick iteration on individual binaries or scripts:

```bash
# Cross-compile your component
make

# Deploy to the Touch via SCP
scp shairport-sync root@<touch-ip>:/usr/bin/

# Restart the service
ssh root@<touch-ip> /etc/init.d/shairport-sync restart

# Check logs
ssh root@<touch-ip> logread | tail -20
```

For deploying multiple files:

```bash
# Use rsync for bulk deploys
rsync -avz ./deploy-root/ root@<touch-ip>:/
```

### Device Testing

Connect to a real Squeezebox Touch for on-device testing:

```bash
# Verify device connectivity
ssh root@<touch-ip> "uname -a"

# Show hardware test definitions
python -m tools hardware info

# Check flash wear levels
python -m tools flash audit

# Run security audit
python -m tools security audit
```

## Lua Applet Development (SqueezePlay)

The Squeezebox Touch UI is built with SqueezePlay, which uses Lua applets for its interface.

### Applet Structure

```
applets/
  MyApplet/
    MyAppletMeta.lua    # Metadata and registration
    MyAppletApplet.lua  # Main applet code
    strings.txt         # Localizable strings
```

### Minimal Applet Example

**MyAppletMeta.lua:**
```lua
local oo = require("loop.simple")
local AppletMeta = require("jive.AppletMeta")
local meta = oo.class({}, AppletMeta)

function meta:jiveVersion()
    return 1, 1
end

function meta:defaultSettings()
    return {}
end

function meta:registerApplet()
    jiveMain:addItem(
        self:menuItem('appletMyApplet', 'home', self:string("MYAPPLET_TITLE"),
            function(applet, ...) applet:menu(...) end
        )
    )
end

return meta
```

### Deploying Applets

```bash
# Copy applet to the Touch
scp -r MyApplet/ root@<touch-ip>:/usr/share/jive/applets/

# Restart SqueezePlay to load the applet
ssh root@<touch-ip> /etc/init.d/squeezeplay restart
```

### Debugging

- SqueezePlay logs: `/var/log/jive.log`
- Enable verbose logging: set `log.debug = true` in applet code
- Remote Lua console (if enabled): `telnet <touch-ip> 9090`

## Python Tools Development

The `tools/` directory contains Python utilities for build orchestration, firmware management, and device testing.

### Tools Overview

| Tool | Description |
|------|-------------|
| `tools/issue_analyzer.py` | Analyzes GitHub issues for parallelizable work |
| `tools/orchestrator.py` | Dispatches parallel subagent work streams |
| `tools/firmware_packager.py` | Firmware packaging, verification, extraction |
| `tools/build_env.py` | Build environment setup and Dockerfile generation |
| `tools/toolchain.py` | Cross-compilation toolchain management |
| `tools/service_manager.py` | Service lifecycle and memory budget management |
| `tools/alsa_config.py` | ALSA audio configuration generation |
| `tools/security_auditor.py` | Security audit and CVE tracking |
| `tools/flash_manager.py` | Flash wear monitoring and audit |
| `tools/streaming_config.py` | Streaming service compatibility matrix |
| `tools/hardware_tester.py` | Hardware test definitions and execution |
| `tools/lms_client.py` | LMS CLI protocol client |

### Adding New Tools

1. Create a new module in `tools/`.
2. Add any new dependencies to `pyproject.toml`.
3. Register the subcommand in `tools/__main__.py`.
4. Write tests in `tests/`.
5. Ensure the tool works with both local development and CI.

## Testing

### Test Structure

```
tests/
  __init__.py
  integration/            # Integration tests (require LMS)
  test_issue_analyzer.py  # Tests for each tools/ module
  test_orchestrator.py
  test_firmware_packager.py
  ...
```

### Writing Tests

Follow these conventions:

- Test files: `test_<module>.py`
- Test functions: `test_<description>()`
- Use `pytest` fixtures for shared setup
- Mock external dependencies (network, GitHub API)
- Use stdlib only in production code; pytest and pytest-cov are dev-only dependencies

```python
import pytest
from tools.issue_analyzer import analyze_issue

def test_analyze_issue_returns_work_streams():
    result = analyze_issue("sample issue text")
    assert "work_streams" in result
    assert len(result["work_streams"]) > 0
```

### Test Runner and Resource Profiler

For on-device testing:

- **test_runner** -- Executes test suites on the Squeezebox Touch hardware, reporting pass/fail and timing.
- **resource_profiler** -- Monitors CPU, memory, and I/O during test runs to detect resource constraints.

```bash
# Profile a service startup
python tools/resource_profiler.py --target <touch-ip> --service shairport-sync
```

## Contributing Guidelines

### Branch Naming

Use descriptive branch names with the issue number:

```
feature/issue-14-firmware-packaging
feature/bluos-issues-3
fix/issue-22-memory-leak
```

### Commit Messages

- Use present tense ("Add feature" not "Added feature").
- Reference issue numbers where applicable.
- Keep the first line under 72 characters.

### Pull Request Process

1. Create a feature branch from `main`.
2. Make your changes and add tests.
3. Run the test suite and confirm all tests pass.
4. Push your branch and open a pull request.
5. Describe the changes and link related issues (e.g., "Closes #14").
6. Wait for review before merging.

### Code Style

- **Python:** Follow PEP 8. Use type hints where practical. stdlib only for production code.
- **Lua:** Follow existing SqueezePlay conventions. 4-space indentation.
- **Shell scripts:** Use `#!/bin/bash`, quote variables, use `set -e`.
- **C/C++:** Follow the existing SqueezeOS coding style (Linux kernel style for kernel modules).
