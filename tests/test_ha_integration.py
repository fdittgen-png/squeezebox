"""Tests for tools.ha_integration module.

Tests cover:
- HAIntegration enum completeness
- IntegrationConfig dataclass fields
- INTEGRATIONS registry completeness and content
- HA config generation (YAML format)
- Automation example generation
- Setup validation (missing integrations, addon requirements)
- Guide formatting
- Edge cases (empty inputs, single integration)
"""

import pytest

from tools.ha_integration import (
    HAIntegration,
    IntegrationConfig,
    INTEGRATIONS,
    generate_ha_config,
    generate_automation_examples,
    validate_ha_setup,
    format_integration_guide,
)


# ---------------------------------------------------------------------------
# HAIntegration enum
# ---------------------------------------------------------------------------

class TestHAIntegration:

    def test_four_integrations(self):
        assert len(list(HAIntegration)) == 4

    def test_expected_members(self):
        expected = {"LMS", "BLUESOUND", "MUSIC_ASSISTANT", "SNAPCAST"}
        assert set(i.name for i in HAIntegration) == expected

    def test_values(self):
        assert HAIntegration.LMS.value == "lms"
        assert HAIntegration.BLUESOUND.value == "bluesound"
        assert HAIntegration.MUSIC_ASSISTANT.value == "music_assistant"
        assert HAIntegration.SNAPCAST.value == "snapcast"


# ---------------------------------------------------------------------------
# IntegrationConfig dataclass
# ---------------------------------------------------------------------------

class TestIntegrationConfig:

    def test_required_fields(self):
        config = IntegrationConfig(
            integration=HAIntegration.LMS,
            config_yaml="test: true",
        )
        assert config.integration == HAIntegration.LMS
        assert config.config_yaml == "test: true"
        assert config.required_addons == []
        assert config.features == []

    def test_optional_lists(self):
        config = IntegrationConfig(
            integration=HAIntegration.LMS,
            config_yaml="test: true",
            required_addons=["addon1"],
            features=["feature1"],
        )
        assert config.required_addons == ["addon1"]
        assert config.features == ["feature1"]


# ---------------------------------------------------------------------------
# INTEGRATIONS registry
# ---------------------------------------------------------------------------

class TestIntegrationsRegistry:

    def test_lms_config(self):
        config = INTEGRATIONS[HAIntegration.LMS]
        assert "squeezebox" in config.config_yaml
        assert "play/pause" in config.features
        assert "TTS playback" in config.features

    def test_lms_no_addons(self):
        config = INTEGRATIONS[HAIntegration.LMS]
        assert config.required_addons == []

    def test_music_assistant_config(self):
        config = INTEGRATIONS[HAIntegration.MUSIC_ASSISTANT]
        assert len(config.required_addons) > 0
        assert "multi-room via Snapcast" in config.features

    def test_snapcast_config(self):
        config = INTEGRATIONS[HAIntegration.SNAPCAST]
        assert "snapcast" in config.config_yaml
        assert "multi-room sync" in config.features

    def test_bluesound_config(self):
        config = INTEGRATIONS[HAIntegration.BLUESOUND]
        assert "bluesound" in config.config_yaml

    def test_all_integrations_covered(self):
        for integration in HAIntegration:
            assert integration in INTEGRATIONS

    def test_all_have_features(self):
        for integration, config in INTEGRATIONS.items():
            assert len(config.features) > 0, f"{integration} has no features"


# ---------------------------------------------------------------------------
# generate_ha_config
# ---------------------------------------------------------------------------

class TestGenerateHAConfig:

    def test_contains_header_comment(self):
        config = generate_ha_config([HAIntegration.LMS])
        assert "Home Assistant configuration" in config

    def test_lms_yaml(self):
        config = generate_ha_config([HAIntegration.LMS])
        assert "platform: squeezebox" in config
        assert "port: 9000" in config

    def test_multiple_integrations(self):
        config = generate_ha_config([HAIntegration.LMS, HAIntegration.SNAPCAST])
        assert "squeezebox" in config
        assert "snapcast" in config

    def test_empty_integrations(self):
        config = generate_ha_config([])
        assert "Home Assistant configuration" in config

    def test_section_headers(self):
        config = generate_ha_config([HAIntegration.LMS])
        assert "--- lms ---" in config


# ---------------------------------------------------------------------------
# generate_automation_examples
# ---------------------------------------------------------------------------

class TestGenerateAutomationExamples:

    def test_returns_list(self):
        examples = generate_automation_examples()
        assert isinstance(examples, list)
        assert len(examples) >= 3

    def test_morning_routine(self):
        examples = generate_automation_examples()
        names = [e["name"] for e in examples]
        assert "Morning Music Routine" in names

    def test_doorbell_pause(self):
        examples = generate_automation_examples()
        names = [e["name"] for e in examples]
        assert "Doorbell Pause" in names

    def test_sleep_timer(self):
        examples = generate_automation_examples()
        names = [e["name"] for e in examples]
        assert "Sleep Timer" in names

    def test_all_have_yaml(self):
        examples = generate_automation_examples()
        for ex in examples:
            assert "yaml" in ex
            assert "automation:" in ex["yaml"]

    def test_all_have_description(self):
        examples = generate_automation_examples()
        for ex in examples:
            assert "description" in ex
            assert len(ex["description"]) > 10

    def test_yaml_references_squeezebox(self):
        examples = generate_automation_examples()
        for ex in examples:
            assert "squeezebox_touch" in ex["yaml"]


# ---------------------------------------------------------------------------
# validate_ha_setup
# ---------------------------------------------------------------------------

class TestValidateHASetup:

    def test_empty_integrations(self):
        issues = validate_ha_setup([])
        assert any("no integrations" in i.lower() for i in issues)

    def test_lms_only_no_warnings(self):
        issues = validate_ha_setup([HAIntegration.LMS])
        # Should not warn about missing LMS
        assert not any("lms integration is recommended" in i.lower() for i in issues)

    def test_music_assistant_without_snapcast(self):
        issues = validate_ha_setup([HAIntegration.LMS, HAIntegration.MUSIC_ASSISTANT])
        assert any("snapcast" in i.lower() for i in issues)

    def test_music_assistant_with_snapcast(self):
        issues = validate_ha_setup([
            HAIntegration.LMS,
            HAIntegration.MUSIC_ASSISTANT,
            HAIntegration.SNAPCAST,
        ])
        # Should not warn about missing Snapcast
        assert not any(
            "consider adding snapcast" in i.lower() for i in issues
        )

    def test_missing_lms_warning(self):
        issues = validate_ha_setup([HAIntegration.SNAPCAST])
        assert any("lms" in i.lower() for i in issues)

    def test_addon_requirements_listed(self):
        issues = validate_ha_setup([
            HAIntegration.LMS,
            HAIntegration.MUSIC_ASSISTANT,
        ])
        assert any("required add-ons" in i.lower() for i in issues)


# ---------------------------------------------------------------------------
# format_integration_guide
# ---------------------------------------------------------------------------

class TestFormatIntegrationGuide:

    def test_contains_title(self):
        guide = format_integration_guide([HAIntegration.LMS])
        assert "Integration Guide" in guide

    def test_contains_features(self):
        guide = format_integration_guide([HAIntegration.LMS])
        assert "Features:" in guide
        assert "play/pause" in guide

    def test_contains_configuration(self):
        guide = format_integration_guide([HAIntegration.LMS])
        assert "Configuration:" in guide

    def test_multiple_integrations_numbered(self):
        guide = format_integration_guide([HAIntegration.LMS, HAIntegration.SNAPCAST])
        assert "1. LMS" in guide
        assert "2. SNAPCAST" in guide

    def test_empty_integrations(self):
        guide = format_integration_guide([])
        assert "Integration Guide" in guide

    def test_contains_notes(self):
        guide = format_integration_guide([HAIntegration.SNAPCAST])
        assert "Notes:" in guide
