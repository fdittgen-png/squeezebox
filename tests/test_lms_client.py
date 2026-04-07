"""Tests for tools.lms_client module.

Tests cover:
- LMSConfig defaults and custom values
- LMSCommand encoding and URL-encoding (spaces, special chars)
- LMSResponse construction
- CLI response parsing (key:value pairs, URL-decoding)
- Command building for all playback/browse commands
- Status formatting (full and partial data)
- send_command with mocked socket (success, timeout, connection error)
- Edge cases (empty responses, MAC address detection)
"""

import socket
from unittest.mock import patch, MagicMock, call

import pytest

from tools.lms_client import (
    LMSConfig,
    LMSCommand,
    LMSResponse,
    parse_cli_response,
    build_command,
    format_status,
    send_command,
    PLAYBACK_COMMANDS,
    BROWSE_COMMANDS,
    _looks_like_mac,
)


# ---------------------------------------------------------------------------
# LMSConfig
# ---------------------------------------------------------------------------

class TestLMSConfig:

    def test_defaults(self):
        config = LMSConfig()
        assert config.host == "localhost"
        assert config.cli_port == 9090
        assert config.http_port == 9000
        assert config.player_mac == ""

    def test_custom_values(self):
        config = LMSConfig(
            host="192.168.1.100",
            cli_port=9091,
            http_port=9001,
            player_mac="aa:bb:cc:dd:ee:ff",
        )
        assert config.host == "192.168.1.100"
        assert config.cli_port == 9091
        assert config.http_port == 9001
        assert config.player_mac == "aa:bb:cc:dd:ee:ff"


# ---------------------------------------------------------------------------
# LMSCommand
# ---------------------------------------------------------------------------

class TestLMSCommand:

    def test_simple_command(self):
        cmd = LMSCommand(
            player_mac="aa:bb:cc:dd:ee:ff",
            command="play",
        )
        encoded = cmd.encode()
        assert encoded == "aa:bb:cc:dd:ee:ff play\n"

    def test_command_with_args(self):
        cmd = LMSCommand(
            player_mac="aa:bb:cc:dd:ee:ff",
            command="mixer",
            args=("volume", "50"),
        )
        encoded = cmd.encode()
        assert encoded == "aa:bb:cc:dd:ee:ff mixer volume 50\n"

    def test_url_encoding_spaces(self):
        cmd = LMSCommand(
            player_mac="aa:bb:cc:dd:ee:ff",
            command="search",
            args=("hello world",),
        )
        encoded = cmd.encode()
        assert "hello%20world" in encoded

    def test_url_encoding_special_chars(self):
        cmd = LMSCommand(
            player_mac="aa:bb:cc:dd:ee:ff",
            command="search",
            args=("rock & roll",),
        )
        encoded = cmd.encode()
        assert "%26" in encoded  # & encoded
        assert "%20" in encoded  # spaces encoded

    def test_mac_colons_preserved(self):
        cmd = LMSCommand(
            player_mac="aa:bb:cc:dd:ee:ff",
            command="status",
        )
        encoded = cmd.encode()
        assert encoded.startswith("aa:bb:cc:dd:ee:ff")

    def test_empty_args(self):
        cmd = LMSCommand(
            player_mac="00:11:22:33:44:55",
            command="stop",
            args=(),
        )
        encoded = cmd.encode()
        assert encoded == "00:11:22:33:44:55 stop\n"

    def test_newline_terminated(self):
        cmd = LMSCommand(player_mac="aa:bb:cc:dd:ee:ff", command="play")
        assert cmd.encode().endswith("\n")


# ---------------------------------------------------------------------------
# LMSResponse
# ---------------------------------------------------------------------------

class TestLMSResponse:

    def test_defaults(self):
        resp = LMSResponse(raw="test")
        assert resp.raw == "test"
        assert resp.parsed == {}
        assert resp.ok is True

    def test_custom(self):
        resp = LMSResponse(
            raw="data",
            parsed={"key": "val"},
            ok=False,
        )
        assert resp.parsed == {"key": "val"}
        assert resp.ok is False


# ---------------------------------------------------------------------------
# parse_cli_response
# ---------------------------------------------------------------------------

class TestParseCLIResponse:

    def test_key_value_pairs(self):
        raw = "mode:play title:Hello artist:World"
        resp = parse_cli_response(raw)
        assert resp.parsed["mode"] == "play"
        assert resp.parsed["title"] == "Hello"
        assert resp.parsed["artist"] == "World"
        assert resp.ok is True

    def test_url_decoded_values(self):
        raw = "title:Hello%20World artist:Rock%26Roll"
        resp = parse_cli_response(raw)
        assert resp.parsed["title"] == "Hello World"
        assert resp.parsed["artist"] == "Rock&Roll"

    def test_mac_address_as_positional(self):
        raw = "aa:bb:cc:dd:ee:ff status mode:play"
        resp = parse_cli_response(raw)
        # MAC should be positional, not split on ':'
        assert resp.parsed["0"] == "aa:bb:cc:dd:ee:ff"
        assert resp.parsed["mode"] == "play"

    def test_empty_response(self):
        resp = parse_cli_response("")
        assert resp.parsed == {}
        assert resp.ok is True

    def test_whitespace_only(self):
        resp = parse_cli_response("   ")
        assert resp.parsed == {}
        assert resp.ok is True

    def test_positional_tokens(self):
        raw = "aa:bb:cc:dd:ee:ff play"
        resp = parse_cli_response(raw)
        assert resp.parsed["0"] == "aa:bb:cc:dd:ee:ff"
        assert resp.parsed["1"] == "play"

    def test_mixed_tokens(self):
        raw = "aa:bb:cc:dd:ee:ff status mode:play volume:50"
        resp = parse_cli_response(raw)
        assert resp.parsed["0"] == "aa:bb:cc:dd:ee:ff"
        assert resp.parsed["1"] == "status"
        assert resp.parsed["mode"] == "play"
        assert resp.parsed["volume"] == "50"

    def test_raw_preserved(self):
        raw = "aa:bb:cc:dd:ee:ff status"
        resp = parse_cli_response(raw)
        assert resp.raw == raw


# ---------------------------------------------------------------------------
# _looks_like_mac
# ---------------------------------------------------------------------------

class TestLooksLikeMac:

    def test_valid_mac(self):
        assert _looks_like_mac("aa:bb:cc:dd:ee:ff") is True

    def test_short_mac(self):
        assert _looks_like_mac("aa:bb:cc:dd:ee") is False

    def test_key_value(self):
        assert _looks_like_mac("mode:play") is False

    def test_long_parts(self):
        assert _looks_like_mac("aaa:bb:cc:dd:ee:ff") is False


# ---------------------------------------------------------------------------
# build_command
# ---------------------------------------------------------------------------

class TestBuildCommand:

    def test_simple(self):
        result = build_command("aa:bb:cc:dd:ee:ff", "play")
        assert result == "aa:bb:cc:dd:ee:ff play\n"

    def test_with_args(self):
        result = build_command("aa:bb:cc:dd:ee:ff", "mixer", "volume", "75")
        assert result == "aa:bb:cc:dd:ee:ff mixer volume 75\n"

    def test_all_playback_commands(self):
        mac = "aa:bb:cc:dd:ee:ff"
        for name, cmd in PLAYBACK_COMMANDS.items():
            result = build_command(mac, cmd)
            assert result.startswith(mac)
            assert result.endswith("\n")

    def test_all_browse_commands(self):
        mac = "aa:bb:cc:dd:ee:ff"
        for name, cmd in BROWSE_COMMANDS.items():
            result = build_command(mac, cmd)
            assert result.startswith(mac)
            assert result.endswith("\n")


# ---------------------------------------------------------------------------
# PLAYBACK_COMMANDS / BROWSE_COMMANDS
# ---------------------------------------------------------------------------

class TestCommandDicts:

    def test_playback_keys(self):
        expected = {"play", "pause", "stop", "next", "prev",
                    "volume", "status", "playlist"}
        assert set(PLAYBACK_COMMANDS.keys()) == expected

    def test_browse_keys(self):
        expected = {"artists", "albums", "titles", "genres",
                    "playlists", "search"}
        assert set(BROWSE_COMMANDS.keys()) == expected

    def test_all_values_are_strings(self):
        for v in PLAYBACK_COMMANDS.values():
            assert isinstance(v, str)
        for v in BROWSE_COMMANDS.values():
            assert isinstance(v, str)


# ---------------------------------------------------------------------------
# format_status
# ---------------------------------------------------------------------------

class TestFormatStatus:

    def test_full_status(self):
        resp = LMSResponse(
            raw="",
            parsed={
                "player_name": "Living Room",
                "mode": "play",
                "title": "Bohemian Rhapsody",
                "artist": "Queen",
                "album": "A Night at the Opera",
                "mixer volume": "80",
                "duration": "354",
                "time": "120",
            },
        )
        output = format_status(resp)
        assert "Player: Living Room" in output
        assert "Mode: play" in output
        assert "Title: Bohemian Rhapsody" in output
        assert "Artist: Queen" in output
        assert "Album: A Night at the Opera" in output
        assert "Volume: 80" in output
        assert "Time: 120/354" in output

    def test_minimal_status(self):
        resp = LMSResponse(raw="", parsed={})
        output = format_status(resp)
        assert "Player: Unknown" in output
        assert "Mode: unknown" in output
        assert "Title" not in output
        assert "Artist" not in output

    def test_partial_status(self):
        resp = LMSResponse(
            raw="",
            parsed={
                "player_name": "Kitchen",
                "mode": "pause",
                "title": "Test Song",
            },
        )
        output = format_status(resp)
        assert "Player: Kitchen" in output
        assert "Mode: pause" in output
        assert "Title: Test Song" in output
        assert "Volume" not in output

    def test_url_encoded_volume_key(self):
        """Test fallback to URL-encoded volume key."""
        resp = LMSResponse(
            raw="",
            parsed={
                "player_name": "Test",
                "mode": "play",
                "mixer%20volume": "65",
            },
        )
        output = format_status(resp)
        assert "Volume: 65" in output


# ---------------------------------------------------------------------------
# send_command (mocked socket)
# ---------------------------------------------------------------------------

class TestSendCommand:

    def test_success(self):
        config = LMSConfig(host="localhost", cli_port=9090)
        cmd = LMSCommand(
            player_mac="aa:bb:cc:dd:ee:ff",
            command="status",
        )

        mock_sock = MagicMock()
        mock_sock.recv.return_value = b"aa:bb:cc:dd:ee:ff status mode:play\n"

        with patch("tools.lms_client.socket.socket", return_value=mock_sock):
            resp = send_command(config, cmd)

        mock_sock.connect.assert_called_once_with(("localhost", 9090))
        mock_sock.sendall.assert_called_once()
        assert resp.parsed["mode"] == "play"
        assert resp.ok is True

    def test_timeout_raises(self):
        config = LMSConfig(host="localhost", cli_port=9090)
        cmd = LMSCommand(player_mac="aa:bb:cc:dd:ee:ff", command="status")

        mock_sock = MagicMock()
        mock_sock.connect.side_effect = socket.timeout("timed out")

        with patch("tools.lms_client.socket.socket", return_value=mock_sock):
            with pytest.raises(TimeoutError, match="Timeout"):
                send_command(config, cmd)

    def test_connection_error_raises(self):
        config = LMSConfig(host="badhost", cli_port=9090)
        cmd = LMSCommand(player_mac="aa:bb:cc:dd:ee:ff", command="status")

        mock_sock = MagicMock()
        mock_sock.connect.side_effect = OSError("Connection refused")

        with patch("tools.lms_client.socket.socket", return_value=mock_sock):
            with pytest.raises(ConnectionError, match="Cannot connect"):
                send_command(config, cmd)

    def test_empty_response(self):
        config = LMSConfig()
        cmd = LMSCommand(player_mac="aa:bb:cc:dd:ee:ff", command="play")

        mock_sock = MagicMock()
        mock_sock.recv.return_value = b"\n"

        with patch("tools.lms_client.socket.socket", return_value=mock_sock):
            resp = send_command(config, cmd)

        assert resp.parsed == {}
        assert resp.ok is True

    def test_socket_closed(self):
        config = LMSConfig()
        cmd = LMSCommand(player_mac="aa:bb:cc:dd:ee:ff", command="play")

        mock_sock = MagicMock()
        mock_sock.recv.return_value = b"ok\n"

        with patch("tools.lms_client.socket.socket", return_value=mock_sock):
            send_command(config, cmd)

        mock_sock.close.assert_called_once()

    def test_timeout_parameter(self):
        config = LMSConfig()
        cmd = LMSCommand(player_mac="aa:bb:cc:dd:ee:ff", command="play")

        mock_sock = MagicMock()
        mock_sock.recv.return_value = b"ok\n"

        with patch("tools.lms_client.socket.socket", return_value=mock_sock):
            send_command(config, cmd, timeout=10.0)

        mock_sock.settimeout.assert_called_once_with(10.0)

    def test_multipart_recv(self):
        """Test reading response that arrives in multiple chunks."""
        config = LMSConfig()
        cmd = LMSCommand(player_mac="aa:bb:cc:dd:ee:ff", command="status")

        mock_sock = MagicMock()
        mock_sock.recv.side_effect = [b"mode:", b"play\n"]

        with patch("tools.lms_client.socket.socket", return_value=mock_sock):
            resp = send_command(config, cmd)

        assert resp.parsed["mode"] == "play"

    def test_recv_eof(self):
        """Test socket closing before newline (returns what we got)."""
        config = LMSConfig()
        cmd = LMSCommand(player_mac="aa:bb:cc:dd:ee:ff", command="status")

        mock_sock = MagicMock()
        mock_sock.recv.side_effect = [b"mode:stop", b""]

        with patch("tools.lms_client.socket.socket", return_value=mock_sock):
            resp = send_command(config, cmd)

        assert resp.parsed["mode"] == "stop"
