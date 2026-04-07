"""Streaming service plugin manager for LMS.

Manages configuration and validation of streaming service plugins
for Lyrion Media Server (LMS). Covers Spotify, TIDAL, Qobuz, Deezer,
YouTube Music, and SoundCloud.

References:
- https://lyrion.org/plugins/directory/
- Individual plugin documentation on GitHub
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Optional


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
