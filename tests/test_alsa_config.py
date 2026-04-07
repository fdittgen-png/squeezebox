"""Tests for tools.alsa_config module.

Tests cover:
- AudioPath enum values
- ALSADevice and MixerConfig dataclasses
- DEFAULT_DEVICES configuration
- .asoundrc generation
- dmix configuration generation
- Passthrough (bit-perfect) configuration
- Audio path to device routing
- ALSA config validation
- Audio pipeline ASCII diagram
"""

import pytest

from tools.alsa_config import (
    AudioPath,
    ALSADevice,
    MixerConfig,
    DEFAULT_DEVICES,
    generate_asoundrc,
    generate_dmix_config,
    generate_passthrough_config,
    get_audio_path_device,
    validate_alsa_config,
    format_audio_pipeline_diagram,
)


# ---------------------------------------------------------------------------
# AudioPath enum
# ---------------------------------------------------------------------------

class TestAudioPath:

    def test_lms_native(self):
        assert AudioPath.LMS_NATIVE.value == "lms_native"

    def test_airplay(self):
        assert AudioPath.AIRPLAY.value == "airplay"

    def test_snapcast(self):
        assert AudioPath.SNAPCAST.value == "snapcast"

    def test_upnp(self):
        assert AudioPath.UPNP.value == "upnp"

    def test_usb_dac(self):
        assert AudioPath.USB_DAC.value == "usb_dac"

    def test_five_paths(self):
        assert len(AudioPath) == 5


# ---------------------------------------------------------------------------
# ALSADevice dataclass
# ---------------------------------------------------------------------------

class TestALSADevice:

    def test_create(self):
        dev = ALSADevice(name="test", card=0, device=0, type="hw")
        assert dev.name == "test"
        assert dev.card == 0
        assert dev.sample_rates == []

    def test_with_sample_rates(self):
        dev = ALSADevice(
            name="test", card=0, device=0, type="hw",
            sample_rates=[44100, 48000],
        )
        assert dev.sample_rates == [44100, 48000]


# ---------------------------------------------------------------------------
# MixerConfig dataclass
# ---------------------------------------------------------------------------

class TestMixerConfig:

    def test_defaults(self):
        cfg = MixerConfig(name="mix", slave_device="hw:0,0")
        assert cfg.format == "S16_LE"
        assert cfg.rate == 44100
        assert cfg.channels == 2
        assert cfg.periods == 4
        assert cfg.period_size == 1024

    def test_custom(self):
        cfg = MixerConfig(
            name="mix", slave_device="hw:0,0",
            format="S32_LE", rate=96000, channels=2,
            periods=8, period_size=2048,
        )
        assert cfg.format == "S32_LE"
        assert cfg.rate == 96000
        assert cfg.period_size == 2048


# ---------------------------------------------------------------------------
# DEFAULT_DEVICES
# ---------------------------------------------------------------------------

class TestDefaultDevices:

    def test_three_devices(self):
        assert len(DEFAULT_DEVICES) == 3

    def test_internal_dac_present(self):
        names = [d.name for d in DEFAULT_DEVICES]
        assert "internal-dac" in names

    def test_spdif_present(self):
        names = [d.name for d in DEFAULT_DEVICES]
        assert "spdif" in names

    def test_usb_dac_present(self):
        names = [d.name for d in DEFAULT_DEVICES]
        assert "usb-dac" in names

    def test_internal_dac_card_0(self):
        dac = [d for d in DEFAULT_DEVICES if d.name == "internal-dac"][0]
        assert dac.card == 0
        assert dac.device == 0

    def test_spdif_card_0_device_1(self):
        spdif = [d for d in DEFAULT_DEVICES if d.name == "spdif"][0]
        assert spdif.card == 0
        assert spdif.device == 1

    def test_usb_dac_card_1(self):
        usb = [d for d in DEFAULT_DEVICES if d.name == "usb-dac"][0]
        assert usb.card == 1

    def test_internal_dac_rates(self):
        dac = [d for d in DEFAULT_DEVICES if d.name == "internal-dac"][0]
        assert 44100 in dac.sample_rates
        assert 96000 in dac.sample_rates

    def test_spdif_supports_192k(self):
        spdif = [d for d in DEFAULT_DEVICES if d.name == "spdif"][0]
        assert 192000 in spdif.sample_rates

    def test_usb_dac_supports_384k(self):
        usb = [d for d in DEFAULT_DEVICES if d.name == "usb-dac"][0]
        assert 384000 in usb.sample_rates


# ---------------------------------------------------------------------------
# generate_asoundrc
# ---------------------------------------------------------------------------

class TestGenerateAsoundrc:

    def test_returns_string(self):
        result = generate_asoundrc(DEFAULT_DEVICES)
        assert isinstance(result, str)

    def test_contains_comment_header(self):
        result = generate_asoundrc(DEFAULT_DEVICES)
        assert "ALSA configuration" in result

    def test_contains_device_definitions(self):
        result = generate_asoundrc(DEFAULT_DEVICES)
        assert "pcm.internal_dac" in result
        assert "pcm.spdif" in result
        assert "pcm.usb_dac" in result

    def test_device_has_type(self):
        result = generate_asoundrc(DEFAULT_DEVICES)
        assert "type hw" in result

    def test_device_has_card(self):
        result = generate_asoundrc(DEFAULT_DEVICES)
        assert "card 0" in result

    def test_default_device_present(self):
        result = generate_asoundrc(DEFAULT_DEVICES)
        assert "pcm.!default" in result

    def test_default_ctl_present(self):
        result = generate_asoundrc(DEFAULT_DEVICES)
        assert "ctl.!default" in result

    def test_with_mixer_config(self):
        mixer = MixerConfig(name="dmixer", slave_device="hw:0,0")
        result = generate_asoundrc(DEFAULT_DEVICES, mixer)
        assert "pcm.dmixer" in result
        assert "type dmix" in result

    def test_mixer_has_slave(self):
        mixer = MixerConfig(name="dmixer", slave_device="hw:0,0")
        result = generate_asoundrc(DEFAULT_DEVICES, mixer)
        assert "hw:0,0" in result

    def test_mixer_has_format(self):
        mixer = MixerConfig(name="dmixer", slave_device="hw:0,0")
        result = generate_asoundrc(DEFAULT_DEVICES, mixer)
        assert "S16_LE" in result

    def test_mixer_has_rate(self):
        mixer = MixerConfig(name="dmixer", slave_device="hw:0,0")
        result = generate_asoundrc(DEFAULT_DEVICES, mixer)
        assert "44100" in result

    def test_ends_with_newline(self):
        result = generate_asoundrc(DEFAULT_DEVICES)
        assert result.endswith("\n")

    def test_empty_devices(self):
        result = generate_asoundrc([])
        assert "ALSA configuration" in result

    def test_valid_config(self):
        result = generate_asoundrc(DEFAULT_DEVICES)
        issues = validate_alsa_config(result)
        assert issues == []


# ---------------------------------------------------------------------------
# generate_dmix_config
# ---------------------------------------------------------------------------

class TestGenerateDmixConfig:

    def test_returns_string(self):
        result = generate_dmix_config("hw:0,0")
        assert isinstance(result, str)

    def test_type_dmix(self):
        result = generate_dmix_config("hw:0,0")
        assert "type dmix" in result

    def test_ipc_key(self):
        result = generate_dmix_config("hw:0,0")
        assert "ipc_key" in result

    def test_ipc_perm(self):
        result = generate_dmix_config("hw:0,0")
        assert "ipc_perm" in result

    def test_slave_device(self):
        result = generate_dmix_config("hw:0,0")
        assert "hw:0,0" in result

    def test_format(self):
        result = generate_dmix_config("hw:0,0")
        assert "S16_LE" in result

    def test_rate(self):
        result = generate_dmix_config("hw:0,0")
        assert "44100" in result

    def test_channels(self):
        result = generate_dmix_config("hw:0,0")
        assert "channels 2" in result

    def test_custom_device(self):
        result = generate_dmix_config("hw:1,0")
        assert "hw:1,0" in result


# ---------------------------------------------------------------------------
# generate_passthrough_config
# ---------------------------------------------------------------------------

class TestGeneratePassthroughConfig:

    def _spdif_device(self):
        return [d for d in DEFAULT_DEVICES if d.name == "spdif"][0]

    def test_returns_string(self):
        result = generate_passthrough_config(self._spdif_device())
        assert isinstance(result, str)

    def test_type_hw(self):
        result = generate_passthrough_config(self._spdif_device())
        assert "type hw" in result

    def test_contains_card(self):
        result = generate_passthrough_config(self._spdif_device())
        assert "card 0" in result

    def test_contains_device(self):
        dev = self._spdif_device()
        result = generate_passthrough_config(dev)
        assert f"device {dev.device}" in result

    def test_bit_perfect_comment(self):
        result = generate_passthrough_config(self._spdif_device())
        assert "Bit-perfect" in result or "bit-perfect" in result

    def test_has_ctl(self):
        result = generate_passthrough_config(self._spdif_device())
        assert "ctl.passthrough" in result

    def test_format_s32(self):
        result = generate_passthrough_config(self._spdif_device())
        assert "S32_LE" in result

    def test_nonblock(self):
        result = generate_passthrough_config(self._spdif_device())
        assert "nonblock" in result


# ---------------------------------------------------------------------------
# get_audio_path_device
# ---------------------------------------------------------------------------

class TestGetAudioPathDevice:

    def test_lms_native_gets_internal_dac(self):
        dev = get_audio_path_device(AudioPath.LMS_NATIVE, DEFAULT_DEVICES)
        assert dev is not None
        assert dev.name == "internal-dac"

    def test_airplay_gets_internal_dac(self):
        dev = get_audio_path_device(AudioPath.AIRPLAY, DEFAULT_DEVICES)
        assert dev is not None
        assert dev.name == "internal-dac"

    def test_snapcast_gets_internal_dac(self):
        dev = get_audio_path_device(AudioPath.SNAPCAST, DEFAULT_DEVICES)
        assert dev is not None
        assert dev.name == "internal-dac"

    def test_upnp_gets_spdif(self):
        dev = get_audio_path_device(AudioPath.UPNP, DEFAULT_DEVICES)
        assert dev is not None
        assert dev.name == "spdif"

    def test_usb_dac_path(self):
        dev = get_audio_path_device(AudioPath.USB_DAC, DEFAULT_DEVICES)
        assert dev is not None
        assert dev.name == "usb-dac"

    def test_missing_device_returns_none(self):
        # Provide a list that has no matching device
        limited = [ALSADevice(name="other", card=5, device=5, type="hw")]
        dev = get_audio_path_device(AudioPath.LMS_NATIVE, limited)
        assert dev is None

    def test_empty_devices_returns_none(self):
        dev = get_audio_path_device(AudioPath.LMS_NATIVE, [])
        assert dev is None


# ---------------------------------------------------------------------------
# validate_alsa_config
# ---------------------------------------------------------------------------

class TestValidateAlsaConfig:

    def test_empty_config(self):
        issues = validate_alsa_config("")
        assert any("empty" in i.lower() for i in issues)

    def test_whitespace_only(self):
        issues = validate_alsa_config("   \n  \n  ")
        assert any("empty" in i.lower() for i in issues)

    def test_valid_config(self):
        config = generate_asoundrc(DEFAULT_DEVICES)
        issues = validate_alsa_config(config)
        assert issues == []

    def test_unbalanced_braces(self):
        config = "pcm.test {\n    type hw\n"
        issues = validate_alsa_config(config)
        assert any("brace" in i.lower() for i in issues)

    def test_no_pcm_definition(self):
        config = "# just a comment\nctl.test {\n    type hw\n}\n"
        issues = validate_alsa_config(config)
        assert any("PCM" in i or "pcm" in i.lower() for i in issues)

    def test_missing_type_declaration(self):
        config = "pcm.test {\n    card 0\n    device 0\n}\n"
        issues = validate_alsa_config(config)
        assert any("type" in i.lower() for i in issues)

    def test_invalid_card_number(self):
        config = "pcm.test {\n    type hw\n    card 99\n}\n"
        issues = validate_alsa_config(config)
        assert any("card" in i.lower() for i in issues)

    def test_valid_dmix_config(self):
        config = generate_dmix_config("hw:0,0")
        issues = validate_alsa_config(config)
        assert issues == []


# ---------------------------------------------------------------------------
# format_audio_pipeline_diagram
# ---------------------------------------------------------------------------

class TestFormatAudioPipelineDiagram:

    def test_returns_string(self):
        result = format_audio_pipeline_diagram(DEFAULT_DEVICES, list(AudioPath))
        assert isinstance(result, str)

    def test_contains_header(self):
        result = format_audio_pipeline_diagram(DEFAULT_DEVICES, list(AudioPath))
        assert "Audio Pipeline" in result

    def test_contains_all_paths(self):
        paths = list(AudioPath)
        result = format_audio_pipeline_diagram(DEFAULT_DEVICES, paths)
        for p in paths:
            assert p.value in result

    def test_contains_arrows(self):
        result = format_audio_pipeline_diagram(DEFAULT_DEVICES, [AudioPath.LMS_NATIVE])
        assert "---->" in result

    def test_contains_device_names(self):
        result = format_audio_pipeline_diagram(DEFAULT_DEVICES, list(AudioPath))
        assert "internal-dac" in result
        assert "spdif" in result

    def test_contains_hw_references(self):
        result = format_audio_pipeline_diagram(DEFAULT_DEVICES, list(AudioPath))
        assert "hw:0,0" in result
        assert "hw:0,1" in result

    def test_devices_section(self):
        result = format_audio_pipeline_diagram(DEFAULT_DEVICES, list(AudioPath))
        assert "Devices:" in result

    def test_empty_paths(self):
        result = format_audio_pipeline_diagram(DEFAULT_DEVICES, [])
        assert "Audio Pipeline" in result

    def test_empty_devices(self):
        result = format_audio_pipeline_diagram([], [AudioPath.LMS_NATIVE])
        assert "not connected" in result
