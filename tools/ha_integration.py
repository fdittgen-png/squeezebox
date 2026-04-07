"""Home Assistant integration tools for Squeezebox Touch.

Generates configuration, automations, and documentation for integrating
the Squeezebox Touch with Home Assistant as an orchestration layer.

References:
- Issue #41
- Home Assistant Squeezebox integration docs
- Music Assistant add-on
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List


# ---------------------------------------------------------------------------
# Integration enum
# ---------------------------------------------------------------------------

class HAIntegration(Enum):
    """Home Assistant integrations relevant to Squeezebox Touch."""
    LMS = "lms"
    BLUESOUND = "bluesound"
    MUSIC_ASSISTANT = "music_assistant"
    SNAPCAST = "snapcast"


# ---------------------------------------------------------------------------
# Integration configuration
# ---------------------------------------------------------------------------

@dataclass
class IntegrationConfig:
    """Configuration for a Home Assistant integration."""
    integration: HAIntegration
    config_yaml: str
    required_addons: List[str] = field(default_factory=list)
    features: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Integration registry
# ---------------------------------------------------------------------------

INTEGRATIONS: Dict[HAIntegration, IntegrationConfig] = {
    HAIntegration.LMS: IntegrationConfig(
        integration=HAIntegration.LMS,
        config_yaml=(
            "media_player:\n"
            "  - platform: squeezebox\n"
            "    host: !secret lms_host\n"
            "    port: 9000\n"
        ),
        required_addons=[],
        features=[
            "play/pause",
            "volume control",
            "media browse",
            "TTS playback",
            "queue management",
        ],
    ),
    HAIntegration.BLUESOUND: IntegrationConfig(
        integration=HAIntegration.BLUESOUND,
        config_yaml=(
            "media_player:\n"
            "  - platform: bluesound\n"
            "    hosts:\n"
            "      - host: !secret bluesound_host\n"
        ),
        required_addons=[],
        features=[
            "play/pause",
            "volume control",
            "source selection",
            "grouping",
        ],
    ),
    HAIntegration.MUSIC_ASSISTANT: IntegrationConfig(
        integration=HAIntegration.MUSIC_ASSISTANT,
        config_yaml=(
            "# Music Assistant is configured via the HA add-on UI\n"
            "# No YAML configuration needed\n"
        ),
        required_addons=[
            "Music Assistant",
            "Snapcast Server (for multi-room)",
        ],
        features=[
            "multi-room via Snapcast",
            "all streaming services",
            "library management",
            "queue management",
            "crossfade",
        ],
    ),
    HAIntegration.SNAPCAST: IntegrationConfig(
        integration=HAIntegration.SNAPCAST,
        config_yaml=(
            "media_player:\n"
            "  - platform: snapcast\n"
            "    host: !secret snapcast_host\n"
        ),
        required_addons=[
            "Snapcast Server",
        ],
        features=[
            "multi-room sync",
            "per-client volume",
            "group management",
            "latency control",
        ],
    ),
}


# ---------------------------------------------------------------------------
# Configuration generation
# ---------------------------------------------------------------------------

def generate_ha_config(integrations: List[HAIntegration]) -> str:
    """Generate Home Assistant configuration.yaml snippet.

    Args:
        integrations: List of integrations to include.

    Returns:
        YAML configuration string.
    """
    lines = [
        "# Home Assistant configuration for Squeezebox Touch",
        "# Auto-generated - review before applying",
        "",
    ]

    for integration in integrations:
        config = INTEGRATIONS.get(integration)
        if config is None:
            continue
        lines.append(f"# --- {integration.value} ---")
        lines.append(config.config_yaml)

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Automation examples
# ---------------------------------------------------------------------------

def generate_automation_examples() -> List[Dict[str, str]]:
    """Generate example Home Assistant automations for Squeezebox Touch.

    Returns:
        List of dicts with 'name', 'description', and 'yaml' keys.
    """
    return [
        {
            "name": "Morning Music Routine",
            "description": (
                "Start playing a morning playlist on the Squeezebox Touch "
                "at a set time on weekdays."
            ),
            "yaml": (
                "automation:\n"
                "  - alias: Morning Music Routine\n"
                "    trigger:\n"
                "      - platform: time\n"
                "        at: '07:00:00'\n"
                "    condition:\n"
                "      - condition: time\n"
                "        weekday:\n"
                "          - mon\n"
                "          - tue\n"
                "          - wed\n"
                "          - thu\n"
                "          - fri\n"
                "    action:\n"
                "      - service: media_player.volume_set\n"
                "        target:\n"
                "          entity_id: media_player.squeezebox_touch\n"
                "        data:\n"
                "          volume_level: 0.3\n"
                "      - service: media_player.play_media\n"
                "        target:\n"
                "          entity_id: media_player.squeezebox_touch\n"
                "        data:\n"
                "          media_content_id: 'morning_playlist'\n"
                "          media_content_type: 'playlist'\n"
            ),
        },
        {
            "name": "Doorbell Pause",
            "description": (
                "Pause the Squeezebox Touch when the doorbell rings, "
                "resume after 30 seconds."
            ),
            "yaml": (
                "automation:\n"
                "  - alias: Doorbell Pause\n"
                "    trigger:\n"
                "      - platform: state\n"
                "        entity_id: binary_sensor.doorbell\n"
                "        to: 'on'\n"
                "    action:\n"
                "      - service: media_player.media_pause\n"
                "        target:\n"
                "          entity_id: media_player.squeezebox_touch\n"
                "      - delay: '00:00:30'\n"
                "      - service: media_player.media_play\n"
                "        target:\n"
                "          entity_id: media_player.squeezebox_touch\n"
            ),
        },
        {
            "name": "Sleep Timer",
            "description": (
                "Gradually reduce volume and stop playback at bedtime."
            ),
            "yaml": (
                "automation:\n"
                "  - alias: Sleep Timer\n"
                "    trigger:\n"
                "      - platform: time\n"
                "        at: '22:30:00'\n"
                "    action:\n"
                "      - service: media_player.volume_set\n"
                "        target:\n"
                "          entity_id: media_player.squeezebox_touch\n"
                "        data:\n"
                "          volume_level: 0.15\n"
                "      - delay: '00:15:00'\n"
                "      - service: media_player.volume_set\n"
                "        target:\n"
                "          entity_id: media_player.squeezebox_touch\n"
                "        data:\n"
                "          volume_level: 0.05\n"
                "      - delay: '00:15:00'\n"
                "      - service: media_player.media_stop\n"
                "        target:\n"
                "          entity_id: media_player.squeezebox_touch\n"
            ),
        },
        {
            "name": "TTS Announcement",
            "description": (
                "Use Squeezebox Touch for text-to-speech announcements."
            ),
            "yaml": (
                "automation:\n"
                "  - alias: TTS Announcement\n"
                "    trigger:\n"
                "      - platform: state\n"
                "        entity_id: sensor.washing_machine\n"
                "        to: 'complete'\n"
                "    action:\n"
                "      - service: tts.speak\n"
                "        target:\n"
                "          entity_id: tts.google_en\n"
                "        data:\n"
                "          media_player_entity_id: media_player.squeezebox_touch\n"
                "          message: 'The washing machine has finished.'\n"
            ),
        },
    ]


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_ha_setup(integrations: List[HAIntegration]) -> List[str]:
    """Validate Home Assistant setup requirements.

    Args:
        integrations: List of integrations to validate.

    Returns:
        List of requirement/issue strings.
    """
    issues: List[str] = []

    if not integrations:
        issues.append("No integrations selected")
        return issues

    all_addons: List[str] = []
    for integration in integrations:
        config = INTEGRATIONS.get(integration)
        if config is None:
            issues.append(f"Unknown integration: {integration}")
            continue
        all_addons.extend(config.required_addons)

    if HAIntegration.MUSIC_ASSISTANT in integrations:
        if HAIntegration.SNAPCAST not in integrations:
            issues.append(
                "Music Assistant requires Snapcast for multi-room output; "
                "consider adding SNAPCAST integration"
            )

    if HAIntegration.LMS not in integrations:
        issues.append(
            "LMS integration is recommended as the primary media player "
            "for Squeezebox Touch"
        )

    if all_addons:
        addon_list = ", ".join(sorted(set(all_addons)))
        issues.append(f"Required add-ons: {addon_list}")

    return issues


# ---------------------------------------------------------------------------
# Guide formatting
# ---------------------------------------------------------------------------

def format_integration_guide(integrations: List[HAIntegration]) -> str:
    """Format a human-readable setup guide for selected integrations.

    Args:
        integrations: List of integrations to include.

    Returns:
        Formatted guide string.
    """
    lines = [
        "Home Assistant Integration Guide for Squeezebox Touch",
        "=" * 55,
        "",
    ]

    for i, integration in enumerate(integrations, 1):
        config = INTEGRATIONS.get(integration)
        if config is None:
            continue

        lines.append(f"{i}. {integration.value.upper()}")
        lines.append("-" * 40)

        if config.features:
            lines.append("   Features:")
            for feature in config.features:
                lines.append(f"     - {feature}")

        if config.required_addons:
            lines.append("   Required add-ons:")
            for addon in config.required_addons:
                lines.append(f"     - {addon}")

        lines.append("   Configuration:")
        for yaml_line in config.config_yaml.strip().split("\n"):
            lines.append(f"     {yaml_line}")

        lines.append("")

    # Validation notes
    issues = validate_ha_setup(integrations)
    if issues:
        lines.append("Notes:")
        for issue in issues:
            lines.append(f"  * {issue}")
        lines.append("")

    return "\n".join(lines)
