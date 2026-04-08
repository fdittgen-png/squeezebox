"""QEMU ARM binary validator for Squeezebox Touch cross-compiled binaries.

Inspects and validates ARM binaries, runs them under QEMU user-mode
emulation, and produces human-readable validation reports.

Addresses GitHub issues #60-63: Simulation infrastructure.
"""

from __future__ import annotations

import shutil
import subprocess
import textwrap
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass
class QEMUConfig:
    """Configuration for the QEMU ARM user-mode emulator."""
    qemu_binary: str = "qemu-arm"
    sysroot_path: str = ""
    cpu: str = "arm1136"
    memory_mb: int = 128


@dataclass
class QEMUResult:
    """Result of running a binary under QEMU."""
    command: str
    exit_code: int
    stdout: str
    stderr: str
    duration_seconds: float
    binary_info: Dict[str, object] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# QEMU availability
# ---------------------------------------------------------------------------

def check_qemu_available() -> bool:
    """Check whether qemu-arm is installed and on the PATH.

    Returns:
        True if ``qemu-arm`` (or ``qemu-arm-static``) is found.
    """
    return (
        shutil.which("qemu-arm") is not None
        or shutil.which("qemu-arm-static") is not None
    )


# ---------------------------------------------------------------------------
# Binary inspection
# ---------------------------------------------------------------------------

def inspect_binary(binary_path: str) -> Dict[str, object]:
    """Inspect an ELF binary using the ``file`` command.

    Args:
        binary_path: Path to the binary to inspect.

    Returns:
        Dictionary with keys: arch, abi, endian, has_vfp, is_stripped,
        size_kb.
    """
    path = Path(binary_path)
    info: Dict[str, object] = {
        "arch": "unknown",
        "abi": "unknown",
        "endian": "unknown",
        "has_vfp": False,
        "is_stripped": False,
        "size_kb": 0,
    }

    if path.exists():
        info["size_kb"] = path.stat().st_size / 1024.0

    try:
        result = subprocess.run(
            ["file", binary_path],
            capture_output=True,
            text=True,
            timeout=10,
        )
        output = result.stdout

        # Architecture
        if "ARM" in output:
            info["arch"] = "ARM"
        elif "x86-64" in output or "x86_64" in output:
            info["arch"] = "x86_64"
        elif "Intel 80386" in output or "i386" in output:
            info["arch"] = "x86"

        # ABI
        if "EABI5" in output:
            info["abi"] = "EABI5"
        elif "EABI4" in output:
            info["abi"] = "EABI4"
        elif "GNU/Linux" in output:
            info["abi"] = "GNU/Linux"

        # Endianness
        if "LSB" in output:
            info["endian"] = "little"
        elif "MSB" in output:
            info["endian"] = "big"

        # VFP (soft-float or hard-float marker)
        if "VFP" in output or "hard-float" in output or "softfp" in output:
            info["has_vfp"] = True

        # Stripped
        if "stripped" in output.lower():
            if "not stripped" in output.lower():
                info["is_stripped"] = False
            else:
                info["is_stripped"] = True

    except (subprocess.TimeoutExpired, OSError):
        pass

    return info


# ---------------------------------------------------------------------------
# Binary validation
# ---------------------------------------------------------------------------

def validate_arm_binary(binary_path: str) -> List[str]:
    """Validate that a binary is suitable for the Squeezebox Touch.

    Checks architecture, ABI, and endianness.

    Args:
        binary_path: Path to the binary file.

    Returns:
        List of issue descriptions. Empty list means the binary is valid.
    """
    issues: List[str] = []

    path = Path(binary_path)
    if not path.exists():
        issues.append(f"Binary not found: {binary_path}")
        return issues

    info = inspect_binary(binary_path)

    if info["arch"] != "ARM":
        issues.append(
            f"Wrong architecture: expected ARM, got {info['arch']}"
        )

    if info["arch"] == "ARM" and info["abi"] not in ("EABI5", "EABI4"):
        issues.append(
            f"Unexpected ABI: {info['abi']} (expected EABI4 or EABI5)"
        )

    if info["endian"] != "little":
        issues.append(
            f"Wrong endianness: expected little, got {info['endian']}"
        )

    return issues


# ---------------------------------------------------------------------------
# QEMU execution
# ---------------------------------------------------------------------------

def run_in_qemu(
    config: QEMUConfig,
    binary_path: str,
    args: Optional[List[str]] = None,
    timeout: int = 10,
) -> QEMUResult:
    """Run a binary under QEMU user-mode emulation.

    Args:
        config: QEMU configuration.
        binary_path: Path to the ARM binary.
        args: Optional command-line arguments.
        timeout: Maximum execution time in seconds.

    Returns:
        QEMUResult with captured output and timing.
    """
    if args is None:
        args = []

    cmd_parts = [config.qemu_binary, "-cpu", config.cpu]
    if config.sysroot_path:
        cmd_parts.extend(["-L", config.sysroot_path])
    cmd_parts.append(binary_path)
    cmd_parts.extend(args)

    command_str = " ".join(cmd_parts)
    binary_info = inspect_binary(binary_path)

    start = time.monotonic()
    try:
        result = subprocess.run(
            cmd_parts,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        duration = time.monotonic() - start
        return QEMUResult(
            command=command_str,
            exit_code=result.returncode,
            stdout=result.stdout,
            stderr=result.stderr,
            duration_seconds=duration,
            binary_info=binary_info,
        )
    except subprocess.TimeoutExpired:
        duration = time.monotonic() - start
        return QEMUResult(
            command=command_str,
            exit_code=-1,
            stdout="",
            stderr=f"TIMEOUT after {timeout}s",
            duration_seconds=duration,
            binary_info=binary_info,
        )
    except OSError as exc:
        duration = time.monotonic() - start
        return QEMUResult(
            command=command_str,
            exit_code=-1,
            stdout="",
            stderr=f"ERROR: {exc}",
            duration_seconds=duration,
            binary_info=binary_info,
        )


def run_version_check(
    config: QEMUConfig,
    binary_path: str,
) -> QEMUResult:
    """Attempt to get version information from an ARM binary.

    Tries ``--version``, then ``-v``, then ``--help``.

    Args:
        config: QEMU configuration.
        binary_path: Path to the ARM binary.

    Returns:
        QEMUResult from the first flag that returns exit code 0,
        or the result from ``--help`` if none succeed.
    """
    for flag in ("--version", "-v", "--help"):
        result = run_in_qemu(config, binary_path, args=[flag], timeout=5)
        if result.exit_code == 0:
            return result
    # Return last attempt
    return result


# ---------------------------------------------------------------------------
# Test program generator
# ---------------------------------------------------------------------------

def create_test_program() -> str:
    """Return C source code for a minimal ARM validation test program.

    The program prints architecture details so the output can be parsed
    to confirm correct cross-compilation.

    Returns:
        C source code as a string.
    """
    return textwrap.dedent("""\
        #include <stdio.h>
        int main() {
            printf("arch: ARM\\n");
            #ifdef __ARM_ARCH_6__
            printf("arm_version: 6\\n");
            #endif
            #ifdef __VFP_FP__
            printf("vfp: yes\\n");
            #endif
            printf("sizeof_ptr: %zu\\n", sizeof(void*));
            return 0;
        }
    """)


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def format_validation_report(
    binary_path: str,
    result: QEMUResult,
) -> str:
    """Format a human-readable validation report for a QEMU run.

    Args:
        binary_path: Path to the binary that was tested.
        result: QEMUResult from running the binary.

    Returns:
        Multi-line report string.
    """
    info = result.binary_info
    status = "PASS" if result.exit_code == 0 else "FAIL"

    lines = [
        "=" * 60,
        "QEMU ARM BINARY VALIDATION REPORT",
        "=" * 60,
        "",
        f"Binary:        {binary_path}",
        f"Architecture:  {info.get('arch', 'unknown')}",
        f"ABI:           {info.get('abi', 'unknown')}",
        f"Endianness:    {info.get('endian', 'unknown')}",
        f"VFP:           {'yes' if info.get('has_vfp') else 'no'}",
        f"Stripped:       {'yes' if info.get('is_stripped') else 'no'}",
        f"Size:          {info.get('size_kb', 0):.1f} KB",
        "",
        f"QEMU Command:  {result.command}",
        f"Exit Code:     {result.exit_code}",
        f"Duration:      {result.duration_seconds:.3f}s",
        f"Status:        {status}",
        "",
    ]

    if result.stdout.strip():
        lines.append("--- stdout ---")
        lines.append(result.stdout.strip())
        lines.append("")

    if result.stderr.strip():
        lines.append("--- stderr ---")
        lines.append(result.stderr.strip())
        lines.append("")

    lines.append("=" * 60)
    return "\n".join(lines)
