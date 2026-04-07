"""OTA firmware update mechanism for Squeezebox Touch.

Uses GitHub Releases API as the update source, replacing the defunct
Logitech update servers. Supports stable, beta, and nightly channels,
A/B partition failover, and LMS-based update paths.

Usage:
    python -m tools.ota_updater check   --repo fdittgen-png/squeezebox
    python -m tools.ota_updater download --version 1.2.3 -o firmware.bin
"""

from __future__ import annotations

import enum
import hashlib
import json
import re
import subprocess
import textwrap
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Enums and data classes
# ---------------------------------------------------------------------------

class UpdateChannel(enum.Enum):
    """Firmware update channel."""
    STABLE = "stable"
    BETA = "beta"
    NIGHTLY = "nightly"


@dataclass
class ReleaseInfo:
    """Information about a firmware release."""
    version: str
    channel: UpdateChannel
    url: str
    checksum_sha256: str
    size_bytes: int
    release_date: str
    release_notes: str


@dataclass
class CurrentFirmware:
    """Information about the currently installed firmware."""
    version: str
    partition_active: str = "A"
    board_revision: str = "fab4"


@dataclass
class UpdateCheckResult:
    """Result of an update check."""
    available: bool
    current_version: str
    latest_version: str
    release_info: Optional[ReleaseInfo] = None
    can_update: bool = False
    reason: str = ""


# ---------------------------------------------------------------------------
# Version comparison
# ---------------------------------------------------------------------------

def compare_versions(v1: str, v2: str) -> int:
    """Compare two version strings numerically.

    Compares major.minor.patch components left-to-right.
    Missing components are treated as 0.

    Args:
        v1: First version string (e.g., "1.2.3").
        v2: Second version string (e.g., "1.2.4").

    Returns:
        -1 if v1 < v2, 0 if equal, 1 if v1 > v2.
    """
    def _parts(v: str) -> List[int]:
        # Strip leading 'v' if present
        v = v.lstrip("v")
        # Strip any suffix after hyphen (e.g., -beta, -rc1)
        v = v.split("-")[0]
        parts = []
        for segment in v.split("."):
            try:
                parts.append(int(segment))
            except ValueError:
                parts.append(0)
        return parts

    p1 = _parts(v1)
    p2 = _parts(v2)

    # Pad to equal length
    max_len = max(len(p1), len(p2))
    p1.extend([0] * (max_len - len(p1)))
    p2.extend([0] * (max_len - len(p2)))

    for a, b in zip(p1, p2):
        if a < b:
            return -1
        if a > b:
            return 1
    return 0


# ---------------------------------------------------------------------------
# GitHub release parsing
# ---------------------------------------------------------------------------

def parse_github_release(release_json: Dict[str, Any]) -> ReleaseInfo:
    """Parse a GitHub Releases API JSON object into a ReleaseInfo.

    Looks for a .bin asset in the release. Uses the first .bin file found.
    Extracts checksum from the release body if present (format: SHA256: <hash>).

    Args:
        release_json: Parsed JSON from GitHub Releases API.

    Returns:
        ReleaseInfo populated from the release data.
    """
    tag = release_json.get("tag_name", "")
    version = tag.lstrip("v")

    # Determine channel from tag/prerelease flag
    is_prerelease = release_json.get("prerelease", False)
    tag_lower = tag.lower()
    if "nightly" in tag_lower:
        channel = UpdateChannel.NIGHTLY
    elif is_prerelease or "beta" in tag_lower or "rc" in tag_lower:
        channel = UpdateChannel.BETA
    else:
        channel = UpdateChannel.STABLE

    # Find .bin asset
    url = ""
    size_bytes = 0
    assets = release_json.get("assets", [])
    for asset in assets:
        name = asset.get("name", "")
        if name.endswith(".bin"):
            url = asset.get("browser_download_url", "")
            size_bytes = asset.get("size", 0)
            break

    # Extract checksum from body
    body = release_json.get("body", "") or ""
    checksum = ""
    checksum_match = re.search(r"SHA256:\s*([a-fA-F0-9]{64})", body)
    if checksum_match:
        checksum = checksum_match.group(1).lower()

    release_date = release_json.get("published_at", "")

    return ReleaseInfo(
        version=version,
        channel=channel,
        url=url,
        checksum_sha256=checksum,
        size_bytes=size_bytes,
        release_date=release_date,
        release_notes=body,
    )


# ---------------------------------------------------------------------------
# Update checking
# ---------------------------------------------------------------------------

def check_for_updates(
    current: CurrentFirmware,
    repo: str,
    channel: UpdateChannel = UpdateChannel.STABLE,
) -> UpdateCheckResult:
    """Check for firmware updates from GitHub Releases.

    Uses the ``gh`` CLI to query the GitHub Releases API. Falls back to
    returning a "no update" result if the command fails.

    Args:
        current: Currently installed firmware information.
        repo: GitHub repository in "owner/name" format.
        channel: Desired update channel.

    Returns:
        UpdateCheckResult indicating whether an update is available.
    """
    try:
        result = subprocess.run(
            ["gh", "api", f"repos/{repo}/releases"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            return UpdateCheckResult(
                available=False,
                current_version=current.version,
                latest_version=current.version,
                can_update=False,
                reason=f"Failed to fetch releases: {result.stderr.strip()}",
            )

        releases = json.loads(result.stdout)
    except (subprocess.TimeoutExpired, FileNotFoundError, json.JSONDecodeError) as exc:
        return UpdateCheckResult(
            available=False,
            current_version=current.version,
            latest_version=current.version,
            can_update=False,
            reason=f"Error checking for updates: {exc}",
        )

    # Filter releases by channel
    candidates: List[ReleaseInfo] = []
    for rel in releases:
        info = parse_github_release(rel)
        if channel == UpdateChannel.STABLE and info.channel != UpdateChannel.STABLE:
            continue
        if channel == UpdateChannel.BETA and info.channel == UpdateChannel.NIGHTLY:
            continue
        # NIGHTLY channel gets everything
        candidates.append(info)

    if not candidates:
        return UpdateCheckResult(
            available=False,
            current_version=current.version,
            latest_version=current.version,
            can_update=False,
            reason="No releases found for the selected channel",
        )

    # Find the latest version
    latest = candidates[0]
    for c in candidates[1:]:
        if compare_versions(c.version, latest.version) > 0:
            latest = c

    cmp = compare_versions(latest.version, current.version)
    if cmp <= 0:
        return UpdateCheckResult(
            available=False,
            current_version=current.version,
            latest_version=latest.version,
            release_info=latest,
            can_update=False,
            reason="Already up to date" if cmp == 0 else "Downgrade not allowed",
        )

    return UpdateCheckResult(
        available=True,
        current_version=current.version,
        latest_version=latest.version,
        release_info=latest,
        can_update=True,
        reason="",
    )


# ---------------------------------------------------------------------------
# Download and verification
# ---------------------------------------------------------------------------

def download_update(release: ReleaseInfo, output_path: Path) -> Path:
    """Download a firmware update .bin file.

    Args:
        release: Release information with download URL.
        output_path: Directory to save the downloaded file.

    Returns:
        Path to the downloaded file.

    Raises:
        RuntimeError: If the download fails.
    """
    output_path = Path(output_path)
    output_path.mkdir(parents=True, exist_ok=True)
    filename = release.url.rsplit("/", 1)[-1] if "/" in release.url else "firmware.bin"
    dest = output_path / filename

    result = subprocess.run(
        ["curl", "-fSL", "-o", str(dest), release.url],
        capture_output=True,
        text=True,
        timeout=600,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Download failed: {result.stderr.strip()}")

    return dest


def verify_download(path: Path, expected_checksum: str) -> bool:
    """Verify a downloaded firmware file against its SHA-256 checksum.

    Args:
        path: Path to the downloaded file.
        expected_checksum: Expected SHA-256 hex digest.

    Returns:
        True if the checksum matches, False otherwise.
    """
    sha256 = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256.update(chunk)
    return sha256.hexdigest().lower() == expected_checksum.lower()


# ---------------------------------------------------------------------------
# Update script generation
# ---------------------------------------------------------------------------

def generate_update_script(release: ReleaseInfo, current: CurrentFirmware) -> str:
    """Generate a shell script for flashing the firmware update.

    Implements A/B partition failover: writes to the inactive partition
    and switches the boot flag on success.

    Args:
        release: Release to install.
        current: Currently running firmware.

    Returns:
        Shell script content as a string.
    """
    inactive = "B" if current.partition_active == "A" else "A"
    mtd_inactive = "mtd1" if inactive == "A" else "mtd2"
    mtd_active = "mtd1" if current.partition_active == "A" else "mtd2"

    return textwrap.dedent(f"""\
        #!/bin/sh
        # Squeezebox Touch firmware update script
        # From: {current.version} -> To: {release.version}
        # Active partition: {current.partition_active} -> Write to: {inactive}

        set -e

        FIRMWARE="/tmp/firmware.bin"
        MTD_INACTIVE="/dev/{mtd_inactive}"
        MTD_ACTIVE="/dev/{mtd_active}"
        EXPECTED_SHA256="{release.checksum_sha256}"

        echo "Squeezebox Touch firmware update"
        echo "Current: {current.version} (partition {current.partition_active})"
        echo "Target:  {release.version} (partition {inactive})"
        echo ""

        # Verify firmware checksum
        ACTUAL_SHA256=$(sha256sum "$FIRMWARE" | awk '{{print $1}}')
        if [ "$ACTUAL_SHA256" != "$EXPECTED_SHA256" ]; then
            echo "ERROR: Checksum mismatch!"
            echo "Expected: $EXPECTED_SHA256"
            echo "Actual:   $ACTUAL_SHA256"
            exit 1
        fi
        echo "Checksum verified."

        # Flash to inactive partition
        echo "Flashing to partition {inactive} ($MTD_INACTIVE)..."
        flash_eraseall "$MTD_INACTIVE"
        nandwrite -p "$MTD_INACTIVE" "$FIRMWARE"

        # Switch boot partition
        echo "Switching boot to partition {inactive}..."
        fw_setenv boot_partition {inactive}

        echo "Update complete. Reboot to apply."
    """)


# ---------------------------------------------------------------------------
# Notification formatting
# ---------------------------------------------------------------------------

def format_update_notification(result: UpdateCheckResult) -> str:
    """Format an update check result as a human-readable message.

    Args:
        result: The update check result.

    Returns:
        Formatted notification string.
    """
    if not result.available:
        if result.reason:
            return f"No update available: {result.reason}"
        return f"No update available. Current version: {result.current_version}"

    lines = [
        f"Firmware update available!",
        f"Current version: {result.current_version}",
        f"New version: {result.latest_version}",
    ]
    if result.release_info and result.release_info.size_bytes > 0:
        size_mb = result.release_info.size_bytes / (1024 * 1024)
        lines.append(f"Download size: {size_mb:.1f} MB")
    if result.release_info and result.release_info.release_notes:
        # Show first line of release notes
        first_line = result.release_info.release_notes.strip().split("\n")[0]
        lines.append(f"Notes: {first_line}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# LMS update configuration
# ---------------------------------------------------------------------------

def generate_lms_update_config(repo: str) -> Dict[str, str]:
    """Generate configuration for the LMS-based update path.

    The Logitech Media Server can serve firmware updates to Squeezebox devices.
    This generates the configuration to point LMS at our GitHub releases.

    The update file should be placed at:
        Cache/Updates/custom.fab4.bin

    Args:
        repo: GitHub repository in "owner/name" format.

    Returns:
        Dictionary with LMS update configuration keys.
    """
    return {
        "update_url": f"https://api.github.com/repos/{repo}/releases/latest",
        "update_check_interval": "86400",
        "firmware_path": "Cache/Updates/custom.fab4.bin",
        "board_type": "fab4",
        "repo": repo,
        "api_base": f"https://api.github.com/repos/{repo}",
    }
