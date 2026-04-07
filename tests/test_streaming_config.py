"""Tests for tools.streaming_config module.

Tests cover:
- StreamingService enum completeness
- PluginInfo dataclass fields
- PLUGIN_REGISTRY completeness and field validation
- Install command generation
- Config validation (valid, missing fields, no-auth services)
- Test command generation
- Service matrix formatting
- Compatibility checks for all services
- Edge cases (empty inputs, unknown services)
"""

import pytest

from tools.streaming_config import (
    StreamingService,
    PluginInfo,
    PLUGIN_REGISTRY,
    generate_install_commands,
    validate_plugin_config,
    generate_test_commands,
    format_service_matrix,
    check_service_compatibility,
)


# ---------------------------------------------------------------------------
# StreamingService enum
# ---------------------------------------------------------------------------

class TestStreamingService:

    def test_all_six_services(self):
        services = list(StreamingService)
        assert len(services) == 6

    def test_expected_members(self):
        expected = {"SPOTIFY", "TIDAL", "QOBUZ", "DEEZER", "YOUTUBE", "SOUNDCLOUD"}
        assert set(s.name for s in StreamingService) == expected

    def test_values(self):
        assert StreamingService.SPOTIFY.value == "spotify"
        assert StreamingService.TIDAL.value == "tidal"
        assert StreamingService.QOBUZ.value == "qobuz"
        assert StreamingService.DEEZER.value == "deezer"
        assert StreamingService.YOUTUBE.value == "youtube"
        assert StreamingService.SOUNDCLOUD.value == "soundcloud"


# ---------------------------------------------------------------------------
# PluginInfo
# ---------------------------------------------------------------------------

class TestPluginInfo:

    def test_dataclass_fields(self):
        info = PluginInfo(
            service=StreamingService.SPOTIFY,
            plugin_name="Spotty",
            plugin_id="Plugins::Spotty",
            install_url="https://example.com",
            audio_format="OGG",
            max_quality="320kbps",
            requires_premium=True,
            notes="Test note",
        )
        assert info.service == StreamingService.SPOTIFY
        assert info.plugin_name == "Spotty"
        assert info.requires_premium is True
        assert info.notes == "Test note"


# ---------------------------------------------------------------------------
# PLUGIN_REGISTRY
# ---------------------------------------------------------------------------

class TestPluginRegistry:

    def test_all_services_registered(self):
        for service in StreamingService:
            assert service in PLUGIN_REGISTRY, (
                f"{service.value} missing from PLUGIN_REGISTRY"
            )

    def test_registry_size(self):
        assert len(PLUGIN_REGISTRY) == 6

    def test_spotify_info(self):
        info = PLUGIN_REGISTRY[StreamingService.SPOTIFY]
        assert info.plugin_name == "Spotty"
        assert "320kbps" in info.max_quality
        assert info.audio_format == "OGG Vorbis"
        assert info.requires_premium is True
        assert "Connect" in info.notes

    def test_tidal_info(self):
        info = PLUGIN_REGISTRY[StreamingService.TIDAL]
        assert "FLAC" in info.audio_format
        assert "MQA" in info.max_quality
        assert info.requires_premium is True

    def test_qobuz_info(self):
        info = PLUGIN_REGISTRY[StreamingService.QOBUZ]
        assert info.audio_format == "FLAC"
        assert "24/192" in info.max_quality
        assert info.requires_premium is False

    def test_deezer_info(self):
        info = PLUGIN_REGISTRY[StreamingService.DEEZER]
        assert "FLAC" in info.audio_format
        assert info.requires_premium is True

    def test_youtube_info(self):
        info = PLUGIN_REGISTRY[StreamingService.YOUTUBE]
        assert info.requires_premium is False
        assert "Variable" in info.max_quality

    def test_soundcloud_info(self):
        info = PLUGIN_REGISTRY[StreamingService.SOUNDCLOUD]
        assert "MP3" in info.audio_format
        assert info.requires_premium is False

    def test_all_have_install_url(self):
        for service, info in PLUGIN_REGISTRY.items():
            assert info.install_url.startswith("https://"), (
                f"{service.value} missing valid install_url"
            )

    def test_all_have_plugin_id(self):
        for service, info in PLUGIN_REGISTRY.items():
            assert info.plugin_id.startswith("Plugins::"), (
                f"{service.value} has invalid plugin_id: {info.plugin_id}"
            )


# ---------------------------------------------------------------------------
# generate_install_commands
# ---------------------------------------------------------------------------

class TestGenerateInstallCommands:

    def test_single_service(self):
        cmds = generate_install_commands([StreamingService.SPOTIFY])
        assert len(cmds) == 2
        assert "Spotty" in cmds[0] or "Spotty" in cmds[1]
        assert any("enabled" in c for c in cmds)
        assert any("url" in c for c in cmds)

    def test_multiple_services(self):
        cmds = generate_install_commands([
            StreamingService.SPOTIFY,
            StreamingService.TIDAL,
        ])
        assert len(cmds) == 4

    def test_all_services(self):
        cmds = generate_install_commands(list(StreamingService))
        assert len(cmds) == 12  # 2 commands per service

    def test_empty_list(self):
        cmds = generate_install_commands([])
        assert cmds == []

    def test_commands_contain_plugin_id(self):
        for service in StreamingService:
            info = PLUGIN_REGISTRY[service]
            cmds = generate_install_commands([service])
            combined = " ".join(cmds)
            assert info.plugin_id in combined


# ---------------------------------------------------------------------------
# validate_plugin_config
# ---------------------------------------------------------------------------

class TestValidatePluginConfig:

    def test_valid_spotify_config(self):
        result = validate_plugin_config(
            StreamingService.SPOTIFY,
            {"username": "user", "password": "pass"},
        )
        assert result["valid"] is True
        assert result["missing"] == []
        assert result["service"] == "spotify"

    def test_missing_password(self):
        result = validate_plugin_config(
            StreamingService.TIDAL,
            {"username": "user"},
        )
        assert result["valid"] is False
        assert "password" in result["missing"]

    def test_empty_config(self):
        result = validate_plugin_config(
            StreamingService.DEEZER,
            {},
        )
        assert result["valid"] is False
        assert "username" in result["missing"]
        assert "password" in result["missing"]

    def test_empty_value_treated_as_missing(self):
        result = validate_plugin_config(
            StreamingService.SPOTIFY,
            {"username": "user", "password": ""},
        )
        assert result["valid"] is False
        assert "password" in result["missing"]

    def test_youtube_no_auth_required(self):
        result = validate_plugin_config(
            StreamingService.YOUTUBE,
            {},
        )
        assert result["valid"] is True
        assert result["missing"] == []

    def test_soundcloud_no_auth_required(self):
        result = validate_plugin_config(
            StreamingService.SOUNDCLOUD,
            {},
        )
        assert result["valid"] is True

    def test_extra_fields_ignored(self):
        result = validate_plugin_config(
            StreamingService.SPOTIFY,
            {"username": "u", "password": "p", "extra": "ignored"},
        )
        assert result["valid"] is True


# ---------------------------------------------------------------------------
# generate_test_commands
# ---------------------------------------------------------------------------

class TestGenerateTestCommands:

    def test_returns_commands(self):
        cmds = generate_test_commands(
            StreamingService.SPOTIFY,
            "aa:bb:cc:dd:ee:ff",
        )
        assert len(cmds) == 3

    def test_contains_plugin_check(self):
        cmds = generate_test_commands(
            StreamingService.TIDAL,
            "aa:bb:cc:dd:ee:ff",
        )
        assert any("enabled" in c for c in cmds)

    def test_contains_search(self):
        cmds = generate_test_commands(
            StreamingService.QOBUZ,
            "aa:bb:cc:dd:ee:ff",
        )
        assert any("search" in c for c in cmds)

    def test_contains_status(self):
        cmds = generate_test_commands(
            StreamingService.DEEZER,
            "aa:bb:cc:dd:ee:ff",
        )
        assert any("status" in c for c in cmds)

    def test_uses_player_mac(self):
        mac = "11:22:33:44:55:66"
        cmds = generate_test_commands(StreamingService.YOUTUBE, mac)
        assert any(mac in c for c in cmds)

    def test_all_services_produce_commands(self):
        for service in StreamingService:
            cmds = generate_test_commands(service, "aa:bb:cc:dd:ee:ff")
            assert len(cmds) >= 1, (
                f"{service.value} produced no test commands"
            )


# ---------------------------------------------------------------------------
# format_service_matrix
# ---------------------------------------------------------------------------

class TestFormatServiceMatrix:

    def test_contains_header(self):
        output = format_service_matrix()
        assert "Service" in output
        assert "Plugin" in output
        assert "Format" in output
        assert "Max Quality" in output
        assert "Premium" in output

    def test_contains_all_services(self):
        output = format_service_matrix()
        for service in StreamingService:
            assert service.value in output

    def test_contains_separator(self):
        output = format_service_matrix()
        lines = output.split("\n")
        assert len(lines) >= 8  # header + separator + 6 services
        # Second line should be all dashes
        assert set(lines[1]) == {"-"}

    def test_premium_indicators(self):
        output = format_service_matrix()
        assert "Yes" in output
        assert "No" in output

    def test_multiline_output(self):
        output = format_service_matrix()
        lines = output.strip().split("\n")
        assert len(lines) == 8  # header + separator + 6 services


# ---------------------------------------------------------------------------
# check_service_compatibility
# ---------------------------------------------------------------------------

class TestCheckServiceCompatibility:

    def test_spotify_compatible(self):
        result = check_service_compatibility(StreamingService.SPOTIFY)
        assert "compatible" in result.lower()
        assert "OGG" in result or "Spotify Connect" in result

    def test_tidal_mqa_limitation(self):
        result = check_service_compatibility(StreamingService.TIDAL)
        assert "MQA" in result
        assert "limitation" in result.lower()

    def test_qobuz_sample_rate_info(self):
        result = check_service_compatibility(StreamingService.QOBUZ)
        assert "96" in result or "192" in result

    def test_deezer_compatible(self):
        result = check_service_compatibility(StreamingService.DEEZER)
        assert "compatible" in result.lower()

    def test_youtube_compatible(self):
        result = check_service_compatibility(StreamingService.YOUTUBE)
        assert "compatible" in result.lower()

    def test_soundcloud_compatible(self):
        result = check_service_compatibility(StreamingService.SOUNDCLOUD)
        assert "compatible" in result.lower()

    def test_all_services_have_notes(self):
        for service in StreamingService:
            result = check_service_compatibility(service)
            assert len(result) > 20, (
                f"{service.value} has insufficient compatibility info"
            )


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class TestEdgeCases:

    def test_install_commands_idempotent(self):
        """Generating twice should produce same result."""
        services = [StreamingService.SPOTIFY, StreamingService.TIDAL]
        cmds1 = generate_install_commands(services)
        cmds2 = generate_install_commands(services)
        assert cmds1 == cmds2

    def test_validate_all_services(self):
        """All services should be validatable."""
        for service in StreamingService:
            result = validate_plugin_config(service, {})
            assert "valid" in result
            assert "missing" in result
            assert "service" in result

    def test_registry_service_matches_key(self):
        """Each registry entry's service field matches its key."""
        for service, info in PLUGIN_REGISTRY.items():
            assert info.service == service
