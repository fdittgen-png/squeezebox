"""ALSA config deployment and audio testing automation for Squeezebox Touch.

Deploys .asoundrc configuration to device via SSH and runs automated
audio tests (device probing, sample rate testing, dmix verification,
latency measurement).

References:
- Issue #64
- tools/alsa_config.py for config generation
- tools/device_connector.py for DeviceConnection
"""

from __future__ import annotations

import math
import re
import struct
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class ALSATestResult:
    """Result of a single ALSA audio test."""
    test_name: str
    passed: bool
    device: str
    sample_rate: int
    format: str
    output: str
    error: Optional[str] = None


@dataclass
class DeployResult:
    """Result of deploying an ALSA config file."""
    success: bool
    remote_path: str
    backup_path: Optional[str] = None
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Deployment
# ---------------------------------------------------------------------------

def deploy_alsa_config(connection, config_content: str) -> DeployResult:
    """Push .asoundrc content to the device via SSH.

    Creates a backup of the existing config before overwriting.

    Args:
        connection: DeviceConnection instance with run_command method.
        config_content: Content to write to ~/.asoundrc.

    Returns:
        DeployResult with success status and details.
    """
    remote_path = "/etc/asound.conf"
    backup_path = f"{remote_path}.bak"

    try:
        # Backup existing config
        connection.run_command(f"cp {remote_path} {backup_path} 2>/dev/null")

        # Write new config via heredoc
        escaped = config_content.replace("'", "'\\''")
        write_cmd = f"printf '%s' '{escaped}' > {remote_path}"
        stdout, stderr, rc = connection.run_command(write_cmd)

        if rc != 0:
            return DeployResult(
                success=False,
                remote_path=remote_path,
                backup_path=backup_path,
                error=f"Failed to write config: {stderr}",
            )

        # Verify the file was written
        stdout, stderr, rc = connection.run_command(f"cat {remote_path}")
        if rc != 0:
            return DeployResult(
                success=False,
                remote_path=remote_path,
                backup_path=backup_path,
                error=f"Failed to verify config: {stderr}",
            )

        return DeployResult(
            success=True,
            remote_path=remote_path,
            backup_path=backup_path,
        )

    except Exception as exc:
        return DeployResult(
            success=False,
            remote_path=remote_path,
            error=str(exc),
        )


# ---------------------------------------------------------------------------
# Audio device testing
# ---------------------------------------------------------------------------

def test_audio_device(
    connection,
    device_name: str,
    sample_rate: int = 44100,
    format: str = "S16_LE",
) -> ALSATestResult:
    """Test an ALSA audio device by playing a short burst from /dev/urandom.

    Args:
        connection: DeviceConnection instance.
        device_name: ALSA device name (e.g., "hw:0,0", "plughw:1,0").
        sample_rate: Sample rate to test.
        format: ALSA sample format string.

    Returns:
        ALSATestResult with pass/fail and output.
    """
    cmd = (
        f"aplay -D {device_name} -r {sample_rate} -f {format} "
        f"-c 2 -d 1 /dev/urandom 2>&1"
    )
    stdout, stderr, rc = connection.run_command(cmd)
    combined_output = stdout + stderr

    if rc == 0:
        return ALSATestResult(
            test_name=f"audio_device_{device_name}",
            passed=True,
            device=device_name,
            sample_rate=sample_rate,
            format=format,
            output=combined_output,
        )

    error_msg = combined_output.strip() or "Device test failed"
    return ALSATestResult(
        test_name=f"audio_device_{device_name}",
        passed=False,
        device=device_name,
        sample_rate=sample_rate,
        format=format,
        output=combined_output,
        error=error_msg,
    )


def test_all_audio_paths(connection) -> List[ALSATestResult]:
    """Test all standard audio output paths on the device.

    Tests internal DAC (hw:0,0), S/PDIF (hw:0,1), and USB DAC
    (hw:1,0) if connected.

    Args:
        connection: DeviceConnection instance.

    Returns:
        List of ALSATestResult for each tested path.
    """
    devices = [
        ("hw:0,0", "internal_dac"),
        ("hw:0,1", "spdif"),
        ("hw:1,0", "usb_dac"),
    ]

    results: List[ALSATestResult] = []
    for device, name in devices:
        result = test_audio_device(connection, device)
        result.test_name = f"audio_path_{name}"
        results.append(result)

    return results


def test_dmix(connection) -> ALSATestResult:
    """Verify dmix configuration works with two simultaneous streams.

    Launches two aplay instances in parallel and checks that both
    complete without errors.

    Args:
        connection: DeviceConnection instance.

    Returns:
        ALSATestResult indicating dmix pass/fail.
    """
    cmd = (
        "aplay -D dmix -r 44100 -f S16_LE -c 2 -d 1 /dev/urandom &"
        " BGPID=$!;"
        " aplay -D dmix -r 44100 -f S16_LE -c 2 -d 1 /dev/urandom;"
        " FG_RC=$?;"
        " wait $BGPID;"
        " BG_RC=$?;"
        " echo \"fg=$FG_RC bg=$BG_RC\""
    )
    stdout, stderr, rc = connection.run_command(cmd)
    combined = stdout + stderr

    passed = rc == 0 and "fg=0" in combined and "bg=0" in combined

    return ALSATestResult(
        test_name="dmix_concurrent",
        passed=passed,
        device="dmix",
        sample_rate=44100,
        format="S16_LE",
        output=combined,
        error=None if passed else "dmix concurrent playback failed",
    )


def test_sample_rates(
    connection,
    device: str,
) -> List[ALSATestResult]:
    """Test multiple sample rates on a given device.

    Tests 44100, 48000, 96000, and 192000 Hz.

    Args:
        connection: DeviceConnection instance.
        device: ALSA device name.

    Returns:
        List of ALSATestResult, one per sample rate tested.
    """
    rates = [44100, 48000, 96000, 192000]
    results: List[ALSATestResult] = []

    for rate in rates:
        result = test_audio_device(connection, device, sample_rate=rate)
        result.test_name = f"sample_rate_{rate}"
        results.append(result)

    return results


def measure_audio_latency(connection, device: str) -> Optional[float]:
    """Measure audio playback latency using aplay timing output.

    Parses the aplay verbose output to extract buffer/period timing
    information and estimate latency in milliseconds.

    Args:
        connection: DeviceConnection instance.
        device: ALSA device name.

    Returns:
        Estimated latency in milliseconds, or None if measurement failed.
    """
    cmd = (
        f"aplay -D {device} -r 44100 -f S16_LE -c 2 -d 1 -v "
        f"/dev/urandom 2>&1"
    )
    stdout, stderr, rc = connection.run_command(cmd)
    combined = stdout + stderr

    if rc != 0:
        return None

    # Parse buffer_size and period_size from verbose output
    # Example: "buffer_size : 8192"  "period_size : 1024"
    buffer_match = re.search(r"buffer_size\s*:\s*(\d+)", combined)
    rate_match = re.search(r"rate\s*:\s*(\d+)", combined)

    if buffer_match and rate_match:
        buffer_size = int(buffer_match.group(1))
        rate = int(rate_match.group(1))
        if rate > 0:
            latency_ms = (buffer_size / rate) * 1000.0
            return round(latency_ms, 2)

    # Fallback: parse "Latency:" line if present
    latency_match = re.search(r"[Ll]atency:\s*([\d.]+)\s*ms", combined)
    if latency_match:
        return float(latency_match.group(1))

    return None


# ---------------------------------------------------------------------------
# Test tone generation
# ---------------------------------------------------------------------------

def generate_alsa_test_tone(
    frequency: int = 440,
    duration: int = 2,
    sample_rate: int = 44100,
) -> bytes:
    """Generate a sine wave test tone as WAV file data.

    Pure Python implementation using the struct module. Produces a
    16-bit stereo WAV.

    Args:
        frequency: Tone frequency in Hz.
        duration: Duration in seconds.
        sample_rate: Sample rate in Hz.

    Returns:
        Complete WAV file content as bytes.
    """
    num_channels = 2
    bits_per_sample = 16
    num_samples = sample_rate * duration
    bytes_per_sample = bits_per_sample // 8
    block_align = num_channels * bytes_per_sample
    byte_rate = sample_rate * block_align
    data_size = num_samples * block_align

    # WAV header (44 bytes)
    header = struct.pack(
        "<4sI4s"      # RIFF chunk
        "4sIHHIIHH"   # fmt sub-chunk
        "4sI",         # data sub-chunk header
        b"RIFF",
        36 + data_size,         # file size - 8
        b"WAVE",
        b"fmt ",
        16,                     # fmt chunk size (PCM)
        1,                      # audio format (PCM = 1)
        num_channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
        b"data",
        data_size,
    )

    # Generate samples
    amplitude = 32767 * 0.8  # 80% of max to avoid clipping
    samples = bytearray()
    for i in range(num_samples):
        t = i / sample_rate
        value = int(amplitude * math.sin(2.0 * math.pi * frequency * t))
        # Clamp
        value = max(-32768, min(32767, value))
        # Stereo: same sample on both channels
        sample_bytes = struct.pack("<hh", value, value)
        samples.extend(sample_bytes)

    return header + bytes(samples)


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def format_audio_test_report(results: List[ALSATestResult]) -> str:
    """Format audio test results into a human-readable report.

    Args:
        results: List of ALSATestResult from various tests.

    Returns:
        Formatted multi-line report string.
    """
    lines = [
        "Audio Test Report",
        "=" * 60,
        "",
        f"{'Test':<30} {'Device':<15} {'Rate':<10} {'Status':<10}",
        "-" * 65,
    ]

    passed_count = 0
    failed_count = 0

    for r in results:
        status = "PASS" if r.passed else "FAIL"
        if r.passed:
            passed_count += 1
        else:
            failed_count += 1

        lines.append(
            f"{r.test_name:<30} {r.device:<15} {r.sample_rate:<10} {status:<10}"
        )
        if r.error:
            lines.append(f"  Error: {r.error}")

    lines.extend([
        "",
        "-" * 65,
        f"Total: {len(results)}  Passed: {passed_count}  Failed: {failed_count}",
    ])

    return "\n".join(lines)
