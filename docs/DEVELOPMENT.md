# Developer Guide

This document covers development workflows for the Squeezebox Touch custom firmware project.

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

The `tools/` directory contains Python utilities for build orchestration and issue analysis.

### Project Setup

```bash
# Install in development mode
pip install -e ".[dev]"
```

### Tools Overview

| Tool | Description |
|------|-------------|
| `tools/issue_analyzer.py` | Analyzes GitHub issues for parallelizable work |
| `tools/orchestrator.py` | Dispatches parallel subagent work streams |

### Adding New Tools

1. Create a new module in `tools/`.
2. Add any new dependencies to `pyproject.toml`.
3. Write tests in `tests/`.
4. Ensure the tool works with both local development and CI.

## Testing

### Running Tests

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=tools --cov-report=term-missing

# Run a specific test file
pytest tests/test_issue_analyzer.py

# Run a specific test
pytest tests/test_issue_analyzer.py::test_function_name -v
```

### Test Structure

```
tests/
  __init__.py
  test_issue_analyzer.py    # Tests for issue analysis tool
  test_orchestrator.py      # Tests for orchestrator tool
```

### Writing Tests

Follow these conventions:

- Test files: `test_<module>.py`
- Test functions: `test_<description>()`
- Use `pytest` fixtures for shared setup
- Mock external dependencies (network, GitHub API)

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

- **test_runner** — Executes test suites on the Squeezebox Touch hardware, reporting pass/fail and timing.
- **resource_profiler** — Monitors CPU, memory, and I/O during test runs to detect resource constraints.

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

- **Python:** Follow PEP 8. Use type hints where practical.
- **Lua:** Follow existing SqueezePlay conventions. 4-space indentation.
- **Shell scripts:** Use `#!/bin/bash`, quote variables, use `set -e`.
- **C/C++:** Follow the existing SqueezeOS coding style (Linux kernel style for kernel modules).
