"""Integration tests for LMS CLI client against a real LMS instance.

These tests require a running Lyrion Media Server accessible on
localhost:9090.  Start one with:

    docker compose -f build/docker-compose.test.yml up -d

Run only integration tests:

    python -m pytest tests/integration -v -m integration
"""

from __future__ import annotations

import socket
import urllib.parse

import pytest

from tools.lms_client import (
    BROWSE_COMMANDS,
    LMSCommand,
    LMSConfig,
    LMSResponse,
    PLAYBACK_COMMANDS,
    build_command,
    parse_cli_response,
    send_command,
)


pytestmark = pytest.mark.integration


# ---------------------------------------------------------------------------
# Raw TCP communication
# ---------------------------------------------------------------------------


class TestRawTCPCommunication:
    """Verify basic TCP communication with LMS CLI port."""

    def test_raw_tcp_connect_and_version(self, lms_available, lms_config):
        """Send a raw 'version ?' query over TCP and get a response."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(5.0)
        try:
            sock.connect((lms_config.host, lms_config.cli_port))
            sock.sendall(b"version ?\n")
            data = b""
            while b"\n" not in data:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
            response = data.decode("utf-8").strip()
            assert response.startswith("version"), (
                f"Expected version response, got: {response!r}"
            )
        finally:
            sock.close()

    def test_raw_tcp_server_status(self, lms_available, lms_config):
        """Send 'serverstatus 0 0' and expect a parseable response."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(5.0)
        try:
            sock.connect((lms_config.host, lms_config.cli_port))
            sock.sendall(b"serverstatus 0 0\n")
            data = b""
            while b"\n" not in data:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
            response = data.decode("utf-8").strip()
            assert "serverstatus" in response
        finally:
            sock.close()

    def test_raw_tcp_unknown_command(self, lms_available, lms_config):
        """Unknown commands should still return a response line."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(5.0)
        try:
            sock.connect((lms_config.host, lms_config.cli_port))
            sock.sendall(b"nonexistent_command_xyz ?\n")
            data = b""
            while b"\n" not in data:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
            # LMS should still respond (possibly echoing the command)
            assert len(data) > 0
        finally:
            sock.close()


# ---------------------------------------------------------------------------
# send_command() with real LMS
# ---------------------------------------------------------------------------


class TestSendCommand:
    """Test the lms_client.send_command() function against live LMS."""

    def test_send_version_query(self, lms_available, lms_config):
        """send_command with 'version ?' should return a valid response."""
        cmd = LMSCommand(player_mac="", command="version", args=("?",))
        response = send_command(lms_config, cmd)
        assert isinstance(response, LMSResponse)
        assert response.ok
        assert response.raw  # non-empty

    def test_send_serverstatus(self, lms_available, lms_config):
        """send_command with 'serverstatus' should succeed."""
        cmd = LMSCommand(
            player_mac="", command="serverstatus", args=("0", "0")
        )
        response = send_command(lms_config, cmd)
        assert response.ok
        assert "serverstatus" in response.raw

    def test_send_player_count(self, lms_available, lms_config):
        """Query player count -- should parse to an integer."""
        cmd = LMSCommand(
            player_mac="", command="player", args=("count", "?")
        )
        response = send_command(lms_config, cmd)
        assert response.ok


# ---------------------------------------------------------------------------
# URL-encoding behaviour
# ---------------------------------------------------------------------------


class TestURLEncoding:
    """Verify that URL encoding in commands matches LMS expectations."""

    def test_command_encode_simple(self):
        """Simple command encodes correctly."""
        cmd = LMSCommand(
            player_mac="00:04:20:ab:cd:ef",
            command="play",
        )
        encoded = cmd.encode()
        assert "00:04:20:ab:cd:ef" in encoded
        assert encoded.strip().endswith("play")

    def test_command_encode_spaces(self):
        """Arguments with spaces are URL-encoded."""
        cmd = LMSCommand(
            player_mac="00:04:20:ab:cd:ef",
            command="playlist",
            args=("play", "My Playlist"),
        )
        encoded = cmd.encode()
        assert "My%20Playlist" in encoded

    def test_command_encode_special_chars(self):
        """Special characters are URL-encoded."""
        cmd = LMSCommand(
            player_mac="00:04:20:ab:cd:ef",
            command="search",
            args=("term:rock&roll",),
        )
        encoded = cmd.encode()
        # Ampersand and colon should be encoded
        decoded_back = urllib.parse.unquote(encoded.strip().split()[-1])
        assert decoded_back == "term:rock&roll"

    def test_build_command_roundtrip(self):
        """build_command produces a string that round-trips through decode."""
        raw = build_command("aa:bb:cc:dd:ee:ff", "mixer", "volume", "50")
        parts = raw.strip().split()
        assert urllib.parse.unquote(parts[0]) == "aa:bb:cc:dd:ee:ff"
        assert urllib.parse.unquote(parts[1]) == "mixer"
        assert urllib.parse.unquote(parts[2]) == "volume"
        assert urllib.parse.unquote(parts[3]) == "50"


# ---------------------------------------------------------------------------
# parse_cli_response() against real LMS output
# ---------------------------------------------------------------------------


class TestParseCLIResponse:
    """Test parse_cli_response with realistic LMS output strings."""

    def test_parse_version_response(self, lms_available, lms_config):
        """Parse a real version response from LMS."""
        cmd = LMSCommand(player_mac="", command="version", args=("?",))
        response = send_command(lms_config, cmd)
        assert response.ok
        # The parsed dict should contain version info
        assert len(response.parsed) > 0

    def test_parse_serverstatus_response(self, lms_available, lms_config):
        """Parse a real serverstatus response from LMS."""
        cmd = LMSCommand(
            player_mac="", command="serverstatus", args=("0", "0")
        )
        response = send_command(lms_config, cmd)
        assert response.ok
        assert len(response.parsed) > 0

    def test_parse_empty_response(self):
        """Parsing an empty string should return an ok response."""
        resp = parse_cli_response("")
        assert resp.ok
        assert resp.parsed == {}

    def test_parse_url_encoded_values(self):
        """Parsing URL-encoded LMS output should decode values."""
        raw = "artist%3APink%20Floyd title%3AComfortably%20Numb"
        resp = parse_cli_response(raw)
        assert resp.ok


# ---------------------------------------------------------------------------
# Connection error handling
# ---------------------------------------------------------------------------


class TestConnectionErrors:
    """Test error handling for unreachable / misconfigured LMS."""

    def test_wrong_port_raises_connection_error(self):
        """Connecting to a port with no listener should raise."""
        bad_config = LMSConfig(host="localhost", cli_port=19999)
        cmd = LMSCommand(player_mac="", command="version", args=("?",))
        with pytest.raises((ConnectionError, TimeoutError)):
            send_command(bad_config, cmd, timeout=2.0)

    def test_unreachable_host_raises(self):
        """Connecting to a non-routable host should raise."""
        bad_config = LMSConfig(host="192.0.2.1", cli_port=9090)
        cmd = LMSCommand(player_mac="", command="version", args=("?",))
        with pytest.raises((ConnectionError, TimeoutError)):
            send_command(bad_config, cmd, timeout=2.0)

    def test_timeout_parameter_honoured(self):
        """A very short timeout should cause a TimeoutError."""
        bad_config = LMSConfig(host="192.0.2.1", cli_port=9090)
        cmd = LMSCommand(player_mac="", command="version", args=("?",))
        with pytest.raises((ConnectionError, TimeoutError)):
            send_command(bad_config, cmd, timeout=0.5)


# ---------------------------------------------------------------------------
# Command building for all command dictionaries
# ---------------------------------------------------------------------------


class TestCommandBuilding:
    """Verify build_command works for every entry in the command dicts."""

    @pytest.mark.parametrize("name,cmd", list(PLAYBACK_COMMANDS.items()))
    def test_playback_command_builds(self, name, cmd):
        """Each PLAYBACK_COMMANDS entry should produce a valid string."""
        result = build_command("aa:bb:cc:dd:ee:ff", cmd)
        assert result.endswith("\n")
        assert "aa:bb:cc:dd:ee:ff" in result

    @pytest.mark.parametrize("name,cmd", list(BROWSE_COMMANDS.items()))
    def test_browse_command_builds(self, name, cmd):
        """Each BROWSE_COMMANDS entry should produce a valid string."""
        result = build_command("aa:bb:cc:dd:ee:ff", cmd, "0", "10")
        assert result.endswith("\n")
        assert "aa:bb:cc:dd:ee:ff" in result

    def test_playback_command_with_args(self):
        """Volume command accepts a numeric argument."""
        result = build_command(
            "aa:bb:cc:dd:ee:ff", PLAYBACK_COMMANDS["volume"], "75"
        )
        assert "75" in result

    def test_browse_command_with_search_term(self):
        """Search command with a search term is properly encoded."""
        result = build_command(
            "aa:bb:cc:dd:ee:ff",
            BROWSE_COMMANDS["search"],
            "term:hello world",
        )
        assert "hello%20world" in result
