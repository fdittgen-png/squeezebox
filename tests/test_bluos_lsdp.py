"""Tests for tools.bluos_lsdp module.

Tests cover:
- LSDPPacketType enum values
- LSDPPacket dataclass defaults and construction
- encode_packet produces correct wire format
- decode_packet parses valid packets
- Roundtrip encode/decode
- validate_packet accepts/rejects correctly
- LSDPServer lifecycle (start/stop/is_running)
- LSDPServer packet handling
"""

from unittest.mock import MagicMock, patch, PropertyMock
import struct
import socket

import pytest

from tools.bluos_lsdp import (
    LSDPPacketType,
    LSDPPacket,
    encode_packet,
    decode_packet,
    validate_packet,
    LSDPServer,
    LSDP_MAGIC,
    LSDP_VERSION,
    LSDP_PORT,
    LSDP_HEADER_SIZE,
    DEFAULT_MODEL,
    DEFAULT_NAME,
    DEFAULT_API_PORT,
)


# ---------------------------------------------------------------------------
# LSDPPacketType
# ---------------------------------------------------------------------------

class TestLSDPPacketType:

    def test_query_value(self):
        assert LSDPPacketType.QUERY == 0

    def test_response_value(self):
        assert LSDPPacketType.RESPONSE == 1

    def test_query_is_int(self):
        assert isinstance(LSDPPacketType.QUERY, int)

    def test_response_is_int(self):
        assert isinstance(LSDPPacketType.RESPONSE, int)


# ---------------------------------------------------------------------------
# LSDPPacket defaults
# ---------------------------------------------------------------------------

class TestLSDPPacket:

    def test_default_magic(self):
        pkt = LSDPPacket()
        assert pkt.magic == LSDP_MAGIC

    def test_default_version(self):
        pkt = LSDPPacket()
        assert pkt.version == LSDP_VERSION

    def test_default_packet_type(self):
        pkt = LSDPPacket()
        assert pkt.packet_type == LSDPPacketType.QUERY

    def test_default_port(self):
        pkt = LSDPPacket()
        assert pkt.port == DEFAULT_API_PORT

    def test_default_model(self):
        pkt = LSDPPacket()
        assert pkt.model == DEFAULT_MODEL

    def test_default_name(self):
        pkt = LSDPPacket()
        assert pkt.name == DEFAULT_NAME

    def test_custom_values(self):
        pkt = LSDPPacket(
            packet_type=LSDPPacketType.RESPONSE,
            port=12000,
            model="TestModel",
            name="TestName",
        )
        assert pkt.packet_type == LSDPPacketType.RESPONSE
        assert pkt.port == 12000
        assert pkt.model == "TestModel"
        assert pkt.name == "TestName"


# ---------------------------------------------------------------------------
# encode_packet
# ---------------------------------------------------------------------------

class TestEncodePacket:

    def test_starts_with_magic(self):
        pkt = LSDPPacket()
        data = encode_packet(pkt)
        assert data[:4] == LSDP_MAGIC

    def test_version_byte(self):
        pkt = LSDPPacket()
        data = encode_packet(pkt)
        assert data[4] == LSDP_VERSION

    def test_type_byte_query(self):
        pkt = LSDPPacket(packet_type=LSDPPacketType.QUERY)
        data = encode_packet(pkt)
        assert data[5] == 0

    def test_type_byte_response(self):
        pkt = LSDPPacket(packet_type=LSDPPacketType.RESPONSE)
        data = encode_packet(pkt)
        assert data[5] == 1

    def test_port_big_endian(self):
        pkt = LSDPPacket(port=11000)
        data = encode_packet(pkt)
        port = struct.unpack(">H", data[6:8])[0]
        assert port == 11000

    def test_model_null_terminated(self):
        pkt = LSDPPacket(model="TestModel")
        data = encode_packet(pkt)
        rest = data[8:]
        assert b"TestModel\x00" in rest

    def test_name_null_terminated(self):
        pkt = LSDPPacket(name="TestName")
        data = encode_packet(pkt)
        rest = data[8:]
        parts = rest.split(b"\x00")
        assert parts[1] == b"TestName"

    def test_minimum_length(self):
        pkt = LSDPPacket(model="", name="")
        data = encode_packet(pkt)
        assert len(data) >= LSDP_HEADER_SIZE

    def test_returns_bytes(self):
        data = encode_packet(LSDPPacket())
        assert isinstance(data, bytes)


# ---------------------------------------------------------------------------
# decode_packet
# ---------------------------------------------------------------------------

class TestDecodePacket:

    def test_decode_query(self):
        data = LSDP_MAGIC + bytes([1, 0]) + struct.pack(">H", 11000) + b"Model\x00Name\x00"
        pkt = decode_packet(data)
        assert pkt.packet_type == LSDPPacketType.QUERY
        assert pkt.model == "Model"
        assert pkt.name == "Name"

    def test_decode_response(self):
        data = LSDP_MAGIC + bytes([1, 1]) + struct.pack(">H", 12000) + b"M\x00N\x00"
        pkt = decode_packet(data)
        assert pkt.packet_type == LSDPPacketType.RESPONSE
        assert pkt.port == 12000

    def test_decode_too_short(self):
        with pytest.raises(ValueError, match="too short"):
            decode_packet(b"LSD")

    def test_decode_bad_magic(self):
        data = b"XXXX" + bytes([1, 0]) + struct.pack(">H", 11000)
        with pytest.raises(ValueError, match="Invalid magic"):
            decode_packet(data)

    def test_decode_empty_strings(self):
        data = LSDP_MAGIC + bytes([1, 0]) + struct.pack(">H", 11000) + b"\x00\x00"
        pkt = decode_packet(data)
        assert pkt.model == ""
        assert pkt.name == ""

    def test_decode_version(self):
        data = LSDP_MAGIC + bytes([2, 0]) + struct.pack(">H", 11000) + b"M\x00N\x00"
        pkt = decode_packet(data)
        assert pkt.version == 2

    def test_decode_preserves_magic(self):
        data = LSDP_MAGIC + bytes([1, 0]) + struct.pack(">H", 11000) + b"M\x00N\x00"
        pkt = decode_packet(data)
        assert pkt.magic == LSDP_MAGIC


# ---------------------------------------------------------------------------
# Roundtrip encode/decode
# ---------------------------------------------------------------------------

class TestRoundtrip:

    def test_roundtrip_query(self):
        original = LSDPPacket(
            packet_type=LSDPPacketType.QUERY,
            port=11000,
            model="Squeezebox Touch",
            name="Living Room",
        )
        data = encode_packet(original)
        decoded = decode_packet(data)
        assert decoded.packet_type == original.packet_type
        assert decoded.port == original.port
        assert decoded.model == original.model
        assert decoded.name == original.name

    def test_roundtrip_response(self):
        original = LSDPPacket(
            packet_type=LSDPPacketType.RESPONSE,
            port=12345,
            model="CustomModel",
            name="CustomName",
        )
        data = encode_packet(original)
        decoded = decode_packet(data)
        assert decoded.packet_type == original.packet_type
        assert decoded.port == original.port
        assert decoded.model == original.model
        assert decoded.name == original.name

    def test_roundtrip_empty_strings(self):
        original = LSDPPacket(model="", name="")
        data = encode_packet(original)
        decoded = decode_packet(data)
        assert decoded.model == ""
        assert decoded.name == ""

    def test_roundtrip_unicode(self):
        original = LSDPPacket(model="Modell", name="Wohnzimmer")
        data = encode_packet(original)
        decoded = decode_packet(data)
        assert decoded.model == "Modell"
        assert decoded.name == "Wohnzimmer"


# ---------------------------------------------------------------------------
# validate_packet
# ---------------------------------------------------------------------------

class TestValidatePacket:

    def test_valid_query(self):
        data = LSDP_MAGIC + bytes([1, 0]) + struct.pack(">H", 11000)
        assert validate_packet(data) is True

    def test_valid_response(self):
        data = LSDP_MAGIC + bytes([1, 1]) + struct.pack(">H", 11000)
        assert validate_packet(data) is True

    def test_too_short(self):
        assert validate_packet(b"LSDP") is False

    def test_bad_magic(self):
        data = b"XXXX" + bytes([1, 0]) + struct.pack(">H", 11000)
        assert validate_packet(data) is False

    def test_bad_version_zero(self):
        data = LSDP_MAGIC + bytes([0, 0]) + struct.pack(">H", 11000)
        assert validate_packet(data) is False

    def test_bad_type(self):
        data = LSDP_MAGIC + bytes([1, 5]) + struct.pack(">H", 11000)
        assert validate_packet(data) is False

    def test_empty_data(self):
        assert validate_packet(b"") is False

    def test_valid_with_trailing_data(self):
        data = LSDP_MAGIC + bytes([1, 0]) + struct.pack(">H", 11000) + b"extra"
        assert validate_packet(data) is True


# ---------------------------------------------------------------------------
# LSDPServer lifecycle
# ---------------------------------------------------------------------------

class TestLSDPServer:

    def _make_mock_socket(self):
        mock_sock = MagicMock()
        mock_sock.recvfrom.side_effect = socket.timeout()
        return mock_sock

    def test_initial_not_running(self):
        server = LSDPServer(socket_factory=lambda: self._make_mock_socket())
        assert not server.is_running

    def test_start_sets_running(self):
        mock_sock = self._make_mock_socket()
        server = LSDPServer(socket_factory=lambda: mock_sock)
        server.start()
        assert server.is_running
        server.stop()

    def test_stop_clears_running(self):
        mock_sock = self._make_mock_socket()
        server = LSDPServer(socket_factory=lambda: mock_sock)
        server.start()
        server.stop()
        assert not server.is_running

    def test_start_binds_socket(self):
        mock_sock = self._make_mock_socket()
        server = LSDPServer(socket_factory=lambda: mock_sock)
        server.start()
        mock_sock.bind.assert_called_once()
        server.stop()

    def test_stop_closes_socket(self):
        mock_sock = self._make_mock_socket()
        server = LSDPServer(socket_factory=lambda: mock_sock)
        server.start()
        server.stop()
        mock_sock.close.assert_called_once()

    def test_start_idempotent(self):
        mock_sock = self._make_mock_socket()
        server = LSDPServer(socket_factory=lambda: mock_sock)
        server.start()
        server.start()  # should not bind again
        assert mock_sock.bind.call_count == 1
        server.stop()

    def test_configurable_model(self):
        server = LSDPServer(model="CustomModel")
        assert server.model == "CustomModel"

    def test_configurable_name(self):
        server = LSDPServer(name="MyPlayer")
        assert server.name == "MyPlayer"

    def test_configurable_port(self):
        server = LSDPServer(port=12345)
        assert server.port == 12345

    def test_build_response_packet(self):
        server = LSDPServer(model="M", name="N", port=9000)
        pkt = server.build_response_packet()
        assert pkt.packet_type == LSDPPacketType.RESPONSE
        assert pkt.model == "M"
        assert pkt.name == "N"
        assert pkt.port == 9000

    def test_handle_packet_query_sends_response(self):
        mock_sock = self._make_mock_socket()
        server = LSDPServer(socket_factory=lambda: mock_sock)
        server.start()

        # Build a valid query packet
        query = encode_packet(LSDPPacket(packet_type=LSDPPacketType.QUERY))
        server._handle_packet(query, ("192.168.1.100", 5000))

        mock_sock.sendto.assert_called_once()
        server.stop()

    def test_handle_packet_response_ignored(self):
        mock_sock = self._make_mock_socket()
        server = LSDPServer(socket_factory=lambda: mock_sock)
        server.start()

        response = encode_packet(LSDPPacket(packet_type=LSDPPacketType.RESPONSE))
        server._handle_packet(response, ("192.168.1.100", 5000))

        mock_sock.sendto.assert_not_called()
        server.stop()

    def test_handle_packet_invalid_ignored(self):
        mock_sock = self._make_mock_socket()
        server = LSDPServer(socket_factory=lambda: mock_sock)
        server.start()

        server._handle_packet(b"garbage", ("192.168.1.100", 5000))
        mock_sock.sendto.assert_not_called()
        server.stop()
