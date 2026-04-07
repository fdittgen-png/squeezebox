"""Tests for tools.bluos_bridge module.

Tests cover:
- StatusField enum values and completeness
- LMS_COMMAND_MAP entries for all endpoints
- translate_command for all endpoint types and parameter combinations
- parse_lms_status with various raw responses
- translate_status mapping correctness
- LMSBridge lifecycle (connect/disconnect/connected)
- LMSBridge send_command
- LMSBridge get_current_status
- LMSBridge subscribe/unsubscribe status
"""

from unittest.mock import MagicMock, patch, call
import socket

import pytest

from tools.bluos_bridge import (
    StatusField,
    LMS_COMMAND_MAP,
    translate_command,
    parse_lms_status,
    translate_status,
    LMSBridge,
    LMS_CLI_PORT,
    DEFAULT_PLAYER_ID,
)


# ---------------------------------------------------------------------------
# StatusField enum
# ---------------------------------------------------------------------------

class TestStatusField:

    def test_title_value(self):
        assert StatusField.TITLE.value == "title"

    def test_artist_value(self):
        assert StatusField.ARTIST.value == "artist"

    def test_album_value(self):
        assert StatusField.ALBUM.value == "album"

    def test_duration_value(self):
        assert StatusField.DURATION.value == "duration"

    def test_position_value(self):
        assert StatusField.POSITION.value == "time"

    def test_volume_value(self):
        assert StatusField.VOLUME.value == "mixer volume"

    def test_mode_value(self):
        assert StatusField.MODE.value == "mode"

    def test_shuffle_value(self):
        assert StatusField.SHUFFLE.value == "playlist shuffle"

    def test_repeat_value(self):
        assert StatusField.REPEAT.value == "playlist repeat"

    def test_playlist_index_value(self):
        assert StatusField.PLAYLIST_INDEX.value == "playlist_cur_index"

    def test_playlist_count_value(self):
        assert StatusField.PLAYLIST_COUNT.value == "playlist_tracks"

    def test_mute_value(self):
        assert StatusField.MUTE.value == "mixer muting"

    def test_total_fields(self):
        assert len(StatusField) == 16


# ---------------------------------------------------------------------------
# LMS_COMMAND_MAP
# ---------------------------------------------------------------------------

class TestLMSCommandMap:

    def test_play_mapping(self):
        assert "play" in LMS_COMMAND_MAP
        cmd, args = LMS_COMMAND_MAP["play"]
        assert cmd == "play"

    def test_pause_mapping(self):
        assert "pause" in LMS_COMMAND_MAP

    def test_stop_mapping(self):
        assert "stop" in LMS_COMMAND_MAP

    def test_skip_mapping(self):
        cmd, args = LMS_COMMAND_MAP["skip"]
        assert cmd == "playlist"
        assert "+1" in args

    def test_back_mapping(self):
        cmd, args = LMS_COMMAND_MAP["back"]
        assert cmd == "playlist"
        assert "-1" in args

    def test_volume_mapping(self):
        cmd, args = LMS_COMMAND_MAP["volume"]
        assert cmd == "mixer"

    def test_status_mapping(self):
        assert "status" in LMS_COMMAND_MAP


# ---------------------------------------------------------------------------
# translate_command
# ---------------------------------------------------------------------------

class TestTranslateCommand:

    def test_play(self):
        assert translate_command("play") == "play"

    def test_pause(self):
        assert translate_command("pause") == "pause"

    def test_stop(self):
        assert translate_command("stop") == "stop"

    def test_skip(self):
        result = translate_command("skip")
        assert "playlist" in result
        assert "+1" in result

    def test_back(self):
        result = translate_command("back")
        assert "-1" in result

    def test_volume_with_level(self):
        result = translate_command("volume", {"level": 75})
        assert "mixer" in result
        assert "volume" in result
        assert "75" in result

    def test_volume_without_level(self):
        result = translate_command("volume")
        assert "mixer" in result

    def test_shuffle_with_state(self):
        result = translate_command("shuffle", {"state": 1})
        assert "playlist" in result
        assert "shuffle" in result
        assert "1" in result

    def test_repeat_with_state(self):
        result = translate_command("repeat", {"state": 2})
        assert "2" in result

    def test_status(self):
        result = translate_command("status")
        assert "status" in result

    def test_playlist_with_params(self):
        result = translate_command("playlist", {"start": 0, "count": 50})
        assert "0" in result
        assert "50" in result

    def test_unknown_endpoint_raises(self):
        with pytest.raises(ValueError, match="Unknown endpoint"):
            translate_command("nonexistent")

    def test_case_insensitive(self):
        result = translate_command("Play")
        assert result == "play"

    def test_mute_with_param(self):
        result = translate_command("mute", {"mute": 1})
        assert "mixer" in result
        assert "muting" in result
        assert "1" in result


# ---------------------------------------------------------------------------
# parse_lms_status
# ---------------------------------------------------------------------------

class TestParseLmsStatus:

    def test_empty_string(self):
        result = parse_lms_status("")
        assert result == {}

    def test_mode_play(self):
        result = parse_lms_status("mode:play")
        assert result[StatusField.MODE] == "play"

    def test_title(self):
        result = parse_lms_status("title:Money")
        assert result[StatusField.TITLE] == "Money"

    def test_artist(self):
        result = parse_lms_status("artist:Pink%20Floyd")
        assert result[StatusField.ARTIST] == "Pink Floyd"

    def test_skips_mac_address_parts(self):
        result = parse_lms_status("00:04:20:ab:cd:ef mode:play")
        assert StatusField.MODE in result
        # MAC parts should not appear as fields

    def test_multiple_fields(self):
        raw = "mode:play title:Song artist:Band album:Disc"
        result = parse_lms_status(raw)
        assert result[StatusField.MODE] == "play"
        assert result[StatusField.TITLE] == "Song"
        assert result[StatusField.ARTIST] == "Band"
        assert result[StatusField.ALBUM] == "Disc"

    def test_duration(self):
        result = parse_lms_status("duration:245.5")
        assert result[StatusField.DURATION] == "245.5"

    def test_playlist_index(self):
        result = parse_lms_status("playlist_cur_index:3")
        assert result[StatusField.PLAYLIST_INDEX] == "3"

    def test_playlist_count(self):
        result = parse_lms_status("playlist_tracks:15")
        assert result[StatusField.PLAYLIST_COUNT] == "15"

    def test_no_colon_parts_ignored(self):
        result = parse_lms_status("nocolon mode:stop")
        assert StatusField.MODE in result
        assert len(result) == 1


# ---------------------------------------------------------------------------
# translate_status
# ---------------------------------------------------------------------------

class TestTranslateStatus:

    def test_play_state(self):
        status = translate_status({StatusField.MODE: "play"})
        assert status["state"] == "play"

    def test_pause_state(self):
        status = translate_status({StatusField.MODE: "pause"})
        assert status["state"] == "pause"

    def test_stop_state(self):
        status = translate_status({StatusField.MODE: "stop"})
        assert status["state"] == "stop"

    def test_unknown_mode_defaults_to_stop(self):
        status = translate_status({StatusField.MODE: "unknown"})
        assert status["state"] == "stop"

    def test_no_mode_defaults_to_stop(self):
        status = translate_status({})
        assert status["state"] == "stop"

    def test_volume(self):
        status = translate_status({StatusField.VOLUME: "75"})
        assert status["volume"] == "75"

    def test_volume_clamped_high(self):
        status = translate_status({StatusField.VOLUME: "150"})
        assert status["volume"] == "100"

    def test_volume_clamped_low(self):
        status = translate_status({StatusField.VOLUME: "-10"})
        assert status["volume"] == "0"

    def test_volume_default(self):
        status = translate_status({})
        assert status["volume"] == "50"

    def test_mute_on(self):
        status = translate_status({StatusField.MUTE: "1"})
        assert status["mute"] == "1"

    def test_mute_off(self):
        status = translate_status({StatusField.MUTE: "0"})
        assert status["mute"] == "0"

    def test_shuffle_on(self):
        status = translate_status({StatusField.SHUFFLE: "1"})
        assert status["shuffle"] == "1"

    def test_shuffle_off(self):
        status = translate_status({StatusField.SHUFFLE: "0"})
        assert status["shuffle"] == "0"

    def test_title_mapping(self):
        status = translate_status({StatusField.TITLE: "My Song"})
        assert status["title1"] == "My Song"

    def test_artist_mapping(self):
        status = translate_status({StatusField.ARTIST: "The Band"})
        assert status["title2"] == "The Band"

    def test_album_mapping(self):
        status = translate_status({StatusField.ALBUM: "Greatest Hits"})
        assert status["title3"] == "Greatest Hits"

    def test_duration(self):
        status = translate_status({StatusField.DURATION: "245.5"})
        assert status["totlen"] == "245"

    def test_position(self):
        status = translate_status({StatusField.POSITION: "120.3"})
        assert status["secs"] == "120"

    def test_all_fields_present(self):
        status = translate_status({})
        expected_keys = [
            "state", "title1", "title2", "title3", "image", "volume",
            "mute", "shuffle", "repeat", "service", "totlen", "secs",
            "song", "playlistLength", "quality",
        ]
        for key in expected_keys:
            assert key in status, f"Missing key: {key}"


# ---------------------------------------------------------------------------
# LMSBridge lifecycle
# ---------------------------------------------------------------------------

class TestLMSBridge:

    def _make_mock_socket(self):
        mock_sock = MagicMock()
        return mock_sock

    def test_initial_not_connected(self):
        bridge = LMSBridge(socket_factory=lambda: self._make_mock_socket())
        assert not bridge.connected

    def test_connect_sets_connected(self):
        bridge = LMSBridge(socket_factory=lambda: self._make_mock_socket())
        bridge.connect()
        assert bridge.connected

    def test_disconnect_clears_connected(self):
        bridge = LMSBridge(socket_factory=lambda: self._make_mock_socket())
        bridge.connect()
        bridge.disconnect()
        assert not bridge.connected

    def test_disconnect_closes_socket(self):
        mock_sock = self._make_mock_socket()
        bridge = LMSBridge(socket_factory=lambda: mock_sock)
        bridge.connect()
        bridge.disconnect()
        mock_sock.close.assert_called_once()

    def test_default_host(self):
        bridge = LMSBridge()
        assert bridge.host == "localhost"

    def test_default_port(self):
        bridge = LMSBridge()
        assert bridge.port == LMS_CLI_PORT

    def test_default_player_id(self):
        bridge = LMSBridge()
        assert bridge.player_id == DEFAULT_PLAYER_ID

    def test_send_command_not_connected(self):
        bridge = LMSBridge(socket_factory=lambda: self._make_mock_socket())
        with pytest.raises(ConnectionError):
            bridge.send_command("play")

    def test_send_command_sends_data(self):
        mock_sock = self._make_mock_socket()
        mock_sock.recv.return_value = b"response\n"
        bridge = LMSBridge(socket_factory=lambda: mock_sock)
        bridge.connect()
        bridge.send_command("play")
        mock_sock.sendall.assert_called_once()

    def test_send_command_returns_response(self):
        mock_sock = self._make_mock_socket()
        mock_sock.recv.return_value = b"00%3A00%3A00%3A00%3A00%3A00 play\n"
        bridge = LMSBridge(socket_factory=lambda: mock_sock)
        bridge.connect()
        result = bridge.send_command("play")
        assert "play" in result

    def test_format_command_includes_player_id(self):
        bridge = LMSBridge(player_id="AA:BB:CC:DD:EE:FF")
        cmd = bridge._format_command("play")
        assert "AA:BB:CC:DD:EE:FF" in cmd

    def test_get_current_status(self):
        mock_sock = self._make_mock_socket()
        mock_sock.recv.return_value = b"mode:play title:Song\n"
        bridge = LMSBridge(socket_factory=lambda: mock_sock)
        bridge.connect()
        status = bridge.get_current_status()
        assert isinstance(status, dict)
        assert "state" in status

    def test_subscribe_status(self):
        mock_sock = self._make_mock_socket()
        mock_sock.recv.return_value = b"mode:play\n"
        bridge = LMSBridge(socket_factory=lambda: mock_sock)
        bridge.connect()
        callback = MagicMock()
        bridge.subscribe_status(callback, interval=0.1)
        assert bridge._poll_running
        bridge.unsubscribe_status()
        assert not bridge._poll_running

    def test_unsubscribe_without_subscribe(self):
        bridge = LMSBridge(socket_factory=lambda: self._make_mock_socket())
        bridge.unsubscribe_status()  # should not raise
        assert not bridge._poll_running
