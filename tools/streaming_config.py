"""Streaming service plugin manager for LMS.

Manages configuration and validation of streaming service plugins
for Lyrion Media Server (LMS). Covers Spotify, TIDAL, Qobuz, Deezer,
YouTube Music, and SoundCloud.

References:
- https://lyrion.org/plugins/directory/
- Individual plugin documentation on GitHub
"""

from __future__ import annotations

import sys
import os
from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Optional

# Allow importing sibling modules when running from project root
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lms_client import LMSConfig, LMSCommand, LMSResponse, send_command


# ---------------------------------------------------------------------------
# Streaming service enum
# ---------------------------------------------------------------------------

class StreamingService(Enum):
    """Supported streaming services."""
    SPOTIFY = "spotify"
    TIDAL = "tidal"
    QOBUZ = "qobuz"
    DEEZER = "deezer"
    YOUTUBE = "youtube"
    SOUNDCLOUD = "soundcloud"


# ---------------------------------------------------------------------------
# Plugin info
# ---------------------------------------------------------------------------

@dataclass
class PluginInfo:
    """Metadata for an LMS streaming plugin."""
    service: StreamingService
    plugin_name: str
    plugin_id: str
    install_url: str
    audio_format: str
    max_quality: str
    requires_premium: bool
    notes: str


# ---------------------------------------------------------------------------
# Plugin registry
# ---------------------------------------------------------------------------

PLUGIN_REGISTRY: Dict[StreamingService, PluginInfo] = {
    StreamingService.SPOTIFY: PluginInfo(
        service=StreamingService.SPOTIFY,
        plugin_name="Spotty",
        plugin_id="Plugins::Spotty",
        install_url="https://github.com/michaelherger/Spotty",
        audio_format="OGG Vorbis",
        max_quality="320kbps",
        requires_premium=True,
        notes="Supports Spotify Connect; requires Spotify Premium account",
    ),
    StreamingService.TIDAL: PluginInfo(
        service=StreamingService.TIDAL,
        plugin_name="TIDAL",
        plugin_id="Plugins::TIDAL",
        install_url="https://github.com/michaelherger/lms-plugin-tidal",
        audio_format="FLAC/MQA",
        max_quality="MQA (up to 24/96)",
        requires_premium=True,
        notes="Requires TIDAL HiFi+ subscription for MQA quality",
    ),
    StreamingService.QOBUZ: PluginInfo(
        service=StreamingService.QOBUZ,
        plugin_name="Qobuz",
        plugin_id="Plugins::Qobuz",
        install_url="https://github.com/pierreprinetti/lms-plugin-qobuz",
        audio_format="FLAC",
        max_quality="Hi-Res FLAC (up to 24/192)",
        requires_premium=False,
        notes="Hi-res quality available with Sublime+ subscription",
    ),
    StreamingService.DEEZER: PluginInfo(
        service=StreamingService.DEEZER,
        plugin_name="Deezer",
        plugin_id="Plugins::Deezer",
        install_url="https://github.com/philippe44/lms-deezer",
        audio_format="FLAC",
        max_quality="CD Quality FLAC (16/44.1)",
        requires_premium=True,
        notes="Requires Deezer HiFi tier for FLAC quality",
    ),
    StreamingService.YOUTUBE: PluginInfo(
        service=StreamingService.YOUTUBE,
        plugin_name="YouTube",
        plugin_id="Plugins::YouTube",
        install_url="https://github.com/philippe44/lms-youtube",
        audio_format="AAC/OPUS",
        max_quality="Variable (up to 256kbps)",
        requires_premium=False,
        notes="Quality varies; may require youtube-dl/yt-dlp helper",
    ),
    StreamingService.SOUNDCLOUD: PluginInfo(
        service=StreamingService.SOUNDCLOUD,
        plugin_name="SoundCloud",
        plugin_id="Plugins::SoundCloud",
        install_url="https://github.com/danielvijge/lms-soundcloud",
        audio_format="MP3/AAC",
        max_quality="128-256kbps",
        requires_premium=False,
        notes="Free tier available; Go+ for higher quality and offline",
    ),
}


# ---------------------------------------------------------------------------
# Required config fields per service
# ---------------------------------------------------------------------------

_REQUIRED_FIELDS: Dict[StreamingService, List[str]] = {
    StreamingService.SPOTIFY: ["username", "password"],
    StreamingService.TIDAL: ["username", "password"],
    StreamingService.QOBUZ: ["username", "password"],
    StreamingService.DEEZER: ["username", "password"],
    StreamingService.YOUTUBE: [],
    StreamingService.SOUNDCLOUD: [],
}


# ---------------------------------------------------------------------------
# Install command generation
# ---------------------------------------------------------------------------

def generate_install_commands(services: List[StreamingService]) -> List[str]:
    """Generate LMS CLI commands to install streaming plugins.

    Args:
        services: List of streaming services to install.

    Returns:
        List of CLI command strings for plugin installation.
    """
    commands = []
    for service in services:
        info = PLUGIN_REGISTRY.get(service)
        if info is None:
            continue
        # LMS CLI command to install a plugin by its repository URL
        commands.append(
            f"pref set plugin.{info.plugin_id}.enabled 1"
        )
        commands.append(
            f"pref set plugin.{info.plugin_id}.url {info.install_url}"
        )
    return commands


# ---------------------------------------------------------------------------
# Config validation
# ---------------------------------------------------------------------------

def validate_plugin_config(
    service: StreamingService,
    config_dict: Dict[str, str],
) -> Dict[str, object]:
    """Validate configuration for a streaming service plugin.

    Args:
        service: The streaming service to validate.
        config_dict: Configuration key-value pairs to validate.

    Returns:
        Dict with 'valid' (bool), 'missing' (list of missing field names),
        and 'service' (service name).
    """
    required = _REQUIRED_FIELDS.get(service, [])
    missing = [f for f in required if f not in config_dict or not config_dict[f]]
    return {
        "valid": len(missing) == 0,
        "missing": missing,
        "service": service.value,
    }


# ---------------------------------------------------------------------------
# Test command generation
# ---------------------------------------------------------------------------

def generate_test_commands(
    service: StreamingService,
    player_mac: str,
) -> List[str]:
    """Generate LMS CLI commands to test a streaming service plugin.

    Produces commands to verify the plugin is loaded, search for content,
    and attempt playback.

    Args:
        service: The streaming service to test.
        player_mac: MAC address of the target player.

    Returns:
        List of CLI command strings for testing.
    """
    info = PLUGIN_REGISTRY.get(service)
    if info is None:
        return []

    safe_mac = player_mac
    commands = [
        # Check plugin is loaded
        f"pref get plugin.{info.plugin_id}.enabled",
        # Search for test content
        f"{safe_mac} {info.plugin_name.lower()}items 0 10 search:test",
        # Verify player status after search
        f"{safe_mac} status 0 10",
    ]
    return commands


# ---------------------------------------------------------------------------
# Service matrix formatting
# ---------------------------------------------------------------------------

def format_service_matrix() -> str:
    """Format a human-readable table of all streaming services.

    Returns:
        Multi-line string with service details including format,
        quality, and requirements.
    """
    header = (
        f"{'Service':<12} {'Plugin':<12} {'Format':<12} "
        f"{'Max Quality':<25} {'Premium':<8} {'Notes'}"
    )
    separator = "-" * len(header)
    lines = [header, separator]

    for service in StreamingService:
        info = PLUGIN_REGISTRY[service]
        premium = "Yes" if info.requires_premium else "No"
        lines.append(
            f"{service.value:<12} {info.plugin_name:<12} "
            f"{info.audio_format:<12} {info.max_quality:<25} "
            f"{premium:<8} {info.notes}"
        )

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Compatibility checks
# ---------------------------------------------------------------------------

# Squeezebox Touch hardware constraints
_SBT_MAX_SAMPLE_RATE = 96000  # kHz via analog out, 48kHz via digital
_SBT_SUPPORTED_FORMATS = {"FLAC", "MP3", "AAC", "OGG", "WMA", "ALAC"}

_COMPATIBILITY_NOTES: Dict[StreamingService, str] = {
    StreamingService.SPOTIFY: (
        "Fully compatible. OGG Vorbis 320kbps plays natively on "
        "Squeezebox Touch. Spotify Connect supported via Spotty."
    ),
    StreamingService.TIDAL: (
        "Compatible with limitations. FLAC playback works natively. "
        "MQA requires software decoding (first unfold only); full MQA "
        "not supported by Touch hardware."
    ),
    StreamingService.QOBUZ: (
        "Compatible with limitations. FLAC up to 24/96 supported via "
        "analog output. 24/192 requires downsampling to 96kHz. "
        "Digital output limited to 48kHz."
    ),
    StreamingService.DEEZER: (
        "Fully compatible. CD-quality FLAC (16/44.1) plays natively "
        "on Squeezebox Touch without any conversion."
    ),
    StreamingService.YOUTUBE: (
        "Compatible. AAC/OPUS streams are transcoded by LMS to a "
        "format supported by Squeezebox Touch. Quality is variable."
    ),
    StreamingService.SOUNDCLOUD: (
        "Fully compatible. MP3/AAC streams play natively on "
        "Squeezebox Touch without conversion."
    ),
}


def check_service_compatibility(service: StreamingService) -> str:
    """Return compatibility notes for a streaming service on Squeezebox Touch.

    Args:
        service: The streaming service to check.

    Returns:
        Human-readable compatibility notes string.
    """
    return _COMPATIBILITY_NOTES.get(
        service,
        f"No compatibility information available for {service.value}.",
    )


# ---------------------------------------------------------------------------
# Real LMS plugin installation
# ---------------------------------------------------------------------------

def install_plugin(
    lms_config: LMSConfig,
    service: StreamingService,
) -> bool:
    """Install a streaming plugin via LMS CLI.

    Uses lms_client.send_command() to send plugin install CLI commands
    that enable the plugin and set its repository URL.

    Args:
        lms_config: LMS connection configuration.
        service: The streaming service whose plugin to install.

    Returns:
        True if installation command succeeded, False otherwise.
    """
    info = PLUGIN_REGISTRY.get(service)
    if info is None:
        return False

    commands = generate_install_commands([service])
    for cmd_str in commands:
        parts = cmd_str.split(" ", 2)
        if len(parts) < 3:
            continue
        # Build command: "pref set key value" -> command="pref", args=("set", key, value)
        cmd = LMSCommand(
            player_mac="",
            command=parts[0],
            args=tuple(parts[1:]),
        )
        try:
            response = send_command(lms_config, cmd)
            if not response.ok:
                return False
        except (ConnectionError, TimeoutError):
            return False

    return True


def verify_plugin_installed(
    lms_config: LMSConfig,
    service: StreamingService,
) -> bool:
    """Verify that a streaming plugin is installed and enabled on LMS.

    Queries LMS for the plugin's enabled pref and checks the result.

    Args:
        lms_config: LMS connection configuration.
        service: The streaming service to verify.

    Returns:
        True if the plugin is installed and enabled, False otherwise.
    """
    info = PLUGIN_REGISTRY.get(service)
    if info is None:
        return False

    cmd = LMSCommand(
        player_mac="",
        command="pref",
        args=("get", f"plugin.{info.plugin_id}.enabled"),
    )

    try:
        response = send_command(lms_config, cmd)
        # LMS returns the pref value; "1" means enabled
        return "1" in response.raw
    except (ConnectionError, TimeoutError):
        return False


def install_all_plugins(
    lms_config: LMSConfig,
    services: Optional[List[StreamingService]] = None,
) -> Dict[str, bool]:
    """Install all (or specified) streaming plugins.

    Args:
        lms_config: LMS connection configuration.
        services: List of services to install. If None, installs all.

    Returns:
        Dict mapping service name to install success status.
    """
    if services is None:
        services = list(StreamingService)

    results: Dict[str, bool] = {}
    for service in services:
        results[service.value] = install_plugin(lms_config, service)

    return results


def get_plugin_status(
    lms_config: LMSConfig,
) -> Dict[str, dict]:
    """Get status of all known streaming plugins.

    Queries LMS for each plugin's enabled state and returns a status dict.

    Args:
        lms_config: LMS connection configuration.

    Returns:
        Dict mapping service name to status dict with keys:
        'installed' (bool), 'plugin_name' (str), 'plugin_id' (str),
        'enabled' (bool).
    """
    status: Dict[str, dict] = {}

    for service in StreamingService:
        info = PLUGIN_REGISTRY[service]
        installed = verify_plugin_installed(lms_config, service)
        status[service.value] = {
            "installed": installed,
            "plugin_name": info.plugin_name,
            "plugin_id": info.plugin_id,
            "enabled": installed,
        }

    return status


def format_plugin_status(status: Dict[str, dict]) -> str:
    """Format plugin status as a human-readable table.

    Args:
        status: Dict from get_plugin_status().

    Returns:
        Multi-line formatted table string.
    """
    header = (
        f"{'Service':<14} {'Plugin':<14} {'Installed':<12} {'Enabled':<10}"
    )
    separator = "-" * len(header)
    lines = [header, separator]

    for service_name, info in status.items():
        installed = "Yes" if info.get("installed") else "No"
        enabled = "Yes" if info.get("enabled") else "No"
        plugin = info.get("plugin_name", "Unknown")
        lines.append(
            f"{service_name:<14} {plugin:<14} {installed:<12} {enabled:<10}"
        )

    return "\n".join(lines)
