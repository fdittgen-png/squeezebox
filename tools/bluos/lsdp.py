"""LSDP (Lenbrook Service Discovery Protocol) implementation.

Detailed protocol handler for LSDP discovery on UDP port 11430.
BluOS controllers broadcast LSDP query packets to discover players
on the network. This module handles encoding, decoding, validation,
and a UDP server that responds to those queries.

Packet structure (big-endian):
- 4 bytes: magic "LSDP"
- 1 byte:  version (1)
- 1 byte:  packet type (0=query, 1=response)
- 2 bytes: port (big-endian uint16)
- Variable: model name (null-terminated UTF-8)
- Variable: player name (null-terminated UTF-8)

Refs:
- Issue #18: BluOS facade LSDP responder (UDP 11430)
"""

from __future__ import annotations

import socket
import struct
import threading
from dataclasses import dataclass
from enum import IntEnum
from typing import Callable, Optional, Tuple

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

LSDP_MAGIC = b"LSDP"
LSDP_VERSION = 1
LSDP_PORT = 11430
LSDP_HEADER_SIZE = 8  # 4 (magic) + 1 (version) + 1 (type) + 2 (port)

DEFAULT_MODEL = "Squeezebox Touch"
DEFAULT_NAME = "Squeezebox Touch"
DEFAULT_API_PORT = 11000


# ---------------------------------------------------------------------------
# Packet type enum
# ---------------------------------------------------------------------------

class LSDPPacketType(IntEnum):
    """LSDP packet types."""
    QUERY = 0
    RESPONSE = 1


# ---------------------------------------------------------------------------
# LSDPPacket dataclass
# ---------------------------------------------------------------------------

@dataclass
class LSDPPacket:
    """Represents an LSDP protocol packet.

    Attributes:
        magic: Protocol magic bytes, always b'LSDP'.
        version: Protocol version (currently 1).
        packet_type: QUERY or RESPONSE.
        port: API port number.
        model: Device model string.
        name: Device/player name string.
    """
    magic: bytes = LSDP_MAGIC
    version: int = LSDP_VERSION
    packet_type: LSDPPacketType = LSDPPacketType.QUERY
    port: int = DEFAULT_API_PORT
    model: str = DEFAULT_MODEL
    name: str = DEFAULT_NAME


# ---------------------------------------------------------------------------
# Encoding / Decoding
# ---------------------------------------------------------------------------

def encode_packet(packet: LSDPPacket) -> bytes:
    """Encode an LSDPPacket to wire-format bytes.

    Format: magic(4) + version(1) + type(1) + port(2, big-endian)
            + model(null-terminated) + name(null-terminated)

    Args:
        packet: The packet to encode.

    Returns:
        Bytes representation of the packet.
    """
    buf = bytearray()
    buf.extend(packet.magic)
    buf.append(packet.version)
    buf.append(int(packet.packet_type))
    buf.extend(struct.pack(">H", packet.port))
    buf.extend(packet.model.encode("utf-8") + b"\x00")
    buf.extend(packet.name.encode("utf-8") + b"\x00")
    return bytes(buf)


def decode_packet(data: bytes) -> LSDPPacket:
    """Decode raw bytes into an LSDPPacket.

    Args:
        data: Raw packet bytes (at least 8 bytes).

    Returns:
        Decoded LSDPPacket.

    Raises:
        ValueError: If the packet is too short or has invalid magic.
    """
    if len(data) < LSDP_HEADER_SIZE:
        raise ValueError(
            f"Packet too short: {len(data)} bytes, need at least {LSDP_HEADER_SIZE}"
        )

    magic = data[:4]
    if magic != LSDP_MAGIC:
        raise ValueError(f"Invalid magic: {magic!r}, expected {LSDP_MAGIC!r}")

    version = data[4]
    pkt_type = LSDPPacketType(data[5])
    port = struct.unpack(">H", data[6:8])[0]

    # Parse null-terminated strings from the remainder
    rest = data[8:]
    strings = rest.split(b"\x00")

    model = strings[0].decode("utf-8") if len(strings) > 0 and strings[0] else ""
    name = strings[1].decode("utf-8") if len(strings) > 1 and strings[1] else ""

    return LSDPPacket(
        magic=magic,
        version=version,
        packet_type=pkt_type,
        port=port,
        model=model,
        name=name,
    )


def validate_packet(data: bytes) -> bool:
    """Validate whether raw bytes form a valid LSDP packet.

    Args:
        data: Raw bytes to validate.

    Returns:
        True if the data is a valid LSDP packet, False otherwise.
    """
    if len(data) < LSDP_HEADER_SIZE:
        return False
    if data[:4] != LSDP_MAGIC:
        return False
    # Version check
    version = data[4]
    if version < 1:
        return False
    # Type check
    pkt_type = data[5]
    if pkt_type not in (LSDPPacketType.QUERY, LSDPPacketType.RESPONSE):
        return False
    return True


# ---------------------------------------------------------------------------
# LSDPServer
# ---------------------------------------------------------------------------

class LSDPServer:
    """UDP server that listens for LSDP queries and sends responses.

    Binds to UDP port 11430 and responds to discovery broadcasts
    with device information.

    Attributes:
        model: Device model to advertise.
        name: Player name to advertise.
        port: API port to advertise in responses.
    """

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        name: str = DEFAULT_NAME,
        port: int = DEFAULT_API_PORT,
        bind_port: int = LSDP_PORT,
        socket_factory: Optional[Callable] = None,
    ):
        self.model = model
        self.name = name
        self.port = port
        self._bind_port = bind_port
        self._socket: Optional[socket.socket] = None
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._socket_factory = socket_factory or self._default_socket_factory

    @staticmethod
    def _default_socket_factory() -> socket.socket:
        """Create a default UDP socket."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        return sock

    @property
    def is_running(self) -> bool:
        """Return True if the server is currently running."""
        return self._running

    def start(self, bind_address: str = "0.0.0.0") -> None:
        """Start the LSDP server in a background thread.

        Args:
            bind_address: Network address to bind to.
        """
        if self._running:
            return

        self._socket = self._socket_factory()
        self._socket.bind((bind_address, self._bind_port))
        self._socket.settimeout(1.0)
        self._running = True
        self._thread = threading.Thread(target=self._listen_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop the LSDP server and release resources."""
        self._running = False
        if self._socket:
            self._socket.close()
            self._socket = None
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None

    def _listen_loop(self) -> None:
        """Main loop: receive packets and dispatch responses."""
        while self._running:
            sock = self._socket
            if sock is None:
                break
            try:
                data, addr = sock.recvfrom(1024)
                self._handle_packet(data, addr)
            except socket.timeout:
                continue
            except OSError:
                if self._running:
                    raise
                break

    def _handle_packet(self, data: bytes, addr: Tuple[str, int]) -> None:
        """Handle an incoming LSDP packet.

        Only responds to valid QUERY packets.

        Args:
            data: Raw packet bytes.
            addr: Sender (host, port) tuple.
        """
        if not validate_packet(data):
            return

        try:
            packet = decode_packet(data)
        except ValueError:
            return

        if packet.packet_type != LSDPPacketType.QUERY:
            return

        response = LSDPPacket(
            packet_type=LSDPPacketType.RESPONSE,
            port=self.port,
            model=self.model,
            name=self.name,
        )
        response_bytes = encode_packet(response)

        if self._socket:
            self._socket.sendto(response_bytes, addr)

    def build_response_packet(self) -> LSDPPacket:
        """Build a response packet with current server settings.

        Returns:
            LSDPPacket configured as a response.
        """
        return LSDPPacket(
            packet_type=LSDPPacketType.RESPONSE,
            port=self.port,
            model=self.model,
            name=self.name,
        )


# ---------------------------------------------------------------------------
# Facade-oriented helpers (originally in bluos_facade.py)
# ---------------------------------------------------------------------------

# Simple integer type constants for backward compatibility with
# code that used the bluos_facade LSDP constants directly.
LSDP_TYPE_QUERY = int(LSDPPacketType.QUERY)    # 0
LSDP_TYPE_RESPONSE = int(LSDPPacketType.RESPONSE)  # 1


def build_lsdp_response(
    player_name: str,
    model: str = DEFAULT_MODEL,
    port: int = DEFAULT_API_PORT,
) -> bytes:
    """Build an LSDP response packet (dict-style helper).

    Args:
        player_name: Name of the player.
        model: Model name string.
        port: API port number.

    Returns:
        Bytes containing the LSDP response packet.
    """
    packet = LSDPPacket(
        packet_type=LSDPPacketType.RESPONSE,
        port=port,
        model=model,
        name=player_name,
    )
    return encode_packet(packet)


def parse_lsdp_packet(data: bytes) -> Optional[dict]:
    """Parse an LSDP packet into a plain dict.

    This is the dict-based API originally in bluos_facade.py.
    Returns None for invalid packets instead of raising.

    Args:
        data: Raw packet bytes.

    Returns:
        Dict with keys: version, type, port, model, name.
        None if packet is invalid.
    """
    if len(data) < LSDP_HEADER_SIZE:
        return None
    if data[:4] != LSDP_MAGIC:
        return None

    version = data[4]
    pkt_type = data[5]
    port_val = struct.unpack(">H", data[6:8])[0]

    # Parse null-terminated strings
    rest = data[8:]
    strings = rest.split(b"\x00")

    model_str = strings[0].decode("utf-8") if len(strings) > 0 else ""
    name_str = strings[1].decode("utf-8") if len(strings) > 1 else ""

    return {
        "version": version,
        "type": pkt_type,
        "port": port_val,
        "model": model_str,
        "name": name_str,
    }


class LSDPResponder:
    """UDP responder for the LSDP discovery protocol on port 11430.

    Simplified responder used by the BluOS facade. Listens for LSDP
    query packets and responds with player information, allowing
    BluOS controllers to discover this device.

    Attributes:
        player_name: Name to advertise.
        model: Model name to advertise.
        api_port: BluOS API port to advertise.
    """

    def __init__(
        self,
        player_name: str = DEFAULT_NAME,
        model: str = DEFAULT_MODEL,
        api_port: int = DEFAULT_API_PORT,
        socket_factory: Optional[Callable] = None,
    ):
        self.player_name = player_name
        self.model = model
        self.api_port = api_port
        self._socket: Optional[socket.socket] = None
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._socket_factory = socket_factory or self._default_socket_factory

    @staticmethod
    def _default_socket_factory() -> socket.socket:
        """Create a default UDP socket."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        return sock

    def start(self, bind_address: str = "0.0.0.0") -> None:
        """Start the LSDP responder in a background thread.

        Args:
            bind_address: Address to bind the UDP socket to.
        """
        self._socket = self._socket_factory()
        self._socket.bind((bind_address, LSDP_PORT))
        self._socket.settimeout(1.0)
        self._running = True
        self._thread = threading.Thread(
            target=self._listen_loop, daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        """Stop the LSDP responder."""
        self._running = False
        if self._socket:
            self._socket.close()
            self._socket = None
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None

    def _listen_loop(self) -> None:
        """Main listen loop for LSDP queries."""
        while self._running and self._socket:
            try:
                data, addr = self._socket.recvfrom(1024)
                self._handle_packet(data, addr)
            except socket.timeout:
                continue
            except OSError:
                if self._running:
                    raise
                break

    def _handle_packet(
        self, data: bytes, addr: Tuple[str, int]
    ) -> None:
        """Handle an incoming LSDP packet.

        Args:
            data: Raw packet data.
            addr: Sender address tuple (host, port).
        """
        parsed = parse_lsdp_packet(data)
        if parsed is None:
            return
        if parsed["type"] != LSDP_TYPE_QUERY:
            return

        response = build_lsdp_response(
            self.player_name, self.model, self.api_port
        )
        if self._socket:
            self._socket.sendto(response, addr)
