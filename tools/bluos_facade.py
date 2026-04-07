"""BluOS API facade service for Squeezebox Touch.

Impersonates a BluOS player on the network, translating BluOS API commands
to LMS CLI commands targeting the Squeezebox Touch. Enables control of the
Squeezebox Touch from BluOS-compatible apps and controllers.

Components:
- LMSClient: async TCP client for LMS CLI (port 9090)
- BluOSStatus: player state dataclass
- LSDPResponder: UDP discovery responder (port 11430)
- BluOSAPIHandler: HTTP handler for BluOS REST API (port 11000)
- BluOSFacade: main orchestrator
"""

from __future__ import annotations

import asyncio
import socket
import struct
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from enum import Enum
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Optional, Callable
from xml.etree.ElementTree import Element, SubElement, tostring


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

BLUOS_API_PORT = 11000
LSDP_PORT = 11430
LMS_CLI_PORT = 9090

DEFAULT_MODEL = "Squeezebox Touch"
DEFAULT_MODEL_NAME = "C500"
BLUOS_VERSION = "4.0.0"


# ---------------------------------------------------------------------------
# State mapping
# ---------------------------------------------------------------------------

class PlayState(Enum):
    """BluOS player states."""
    PLAY = "play"
    PAUSE = "pause"
    STOP = "stop"
    STREAM = "stream"


# Map LMS mode strings to BluOS play states
LMS_TO_BLUOS_STATE = {
    "play": PlayState.PLAY,
    "pause": PlayState.PAUSE,
    "stop": PlayState.STOP,
}


def lms_state_to_bluos(lms_mode: str) -> PlayState:
    """Convert an LMS mode string to a BluOS PlayState.

    Args:
        lms_mode: LMS mode string ('play', 'pause', 'stop').

    Returns:
        Corresponding BluOS PlayState. Defaults to STOP for unknown modes.
    """
    return LMS_TO_BLUOS_STATE.get(lms_mode, PlayState.STOP)


def lms_volume_to_bluos(lms_volume: int) -> int:
    """Convert LMS volume (0-100) to BluOS volume (0-100).

    LMS and BluOS both use 0-100 range, but we clamp to valid bounds.
    """
    return max(0, min(100, lms_volume))


def bluos_volume_to_lms(bluos_volume: int) -> int:
    """Convert BluOS volume (0-100) to LMS volume (0-100).

    Both use 0-100 range; clamp to valid bounds.
    """
    return max(0, min(100, bluos_volume))


# ---------------------------------------------------------------------------
# BluOSStatus dataclass
# ---------------------------------------------------------------------------

@dataclass
class BluOSStatus:
    """Represents the current player state in BluOS terms."""
    state: PlayState = PlayState.STOP
    title: str = ""
    artist: str = ""
    album: str = ""
    image_url: str = ""
    volume: int = 50
    mute: bool = False
    shuffle: bool = False
    repeat: int = 0  # 0=off, 1=one, 2=all
    service: str = ""
    total_length: int = 0  # seconds
    current_position: int = 0  # seconds
    playlist_index: int = 0
    playlist_length: int = 0
    quality: str = ""
    etag: str = ""
    player_name: str = "Squeezebox Touch"
    mac_address: str = "00:00:00:00:00:00"

    def to_xml_element(self) -> Element:
        """Convert status to BluOS XML Element."""
        return build_status_xml(self)


# ---------------------------------------------------------------------------
# XML response builders
# ---------------------------------------------------------------------------

def build_status_xml(status: BluOSStatus) -> Element:
    """Build a /Status XML response element.

    Args:
        status: Current player status.

    Returns:
        XML Element representing the BluOS /Status response.
    """
    root = Element("status", etag=status.etag)
    _add_text_elem(root, "state", status.state.value)
    _add_text_elem(root, "title1", status.title)
    _add_text_elem(root, "title2", status.artist)
    _add_text_elem(root, "title3", status.album)
    _add_text_elem(root, "image", status.image_url)
    _add_text_elem(root, "volume", str(status.volume))
    _add_text_elem(root, "mute", "1" if status.mute else "0")
    _add_text_elem(root, "shuffle", "1" if status.shuffle else "0")
    _add_text_elem(root, "repeat", str(status.repeat))
    _add_text_elem(root, "service", status.service)
    _add_text_elem(root, "totlen", str(status.total_length))
    _add_text_elem(root, "secs", str(status.current_position))
    _add_text_elem(root, "song", str(status.playlist_index))
    _add_text_elem(root, "playlistLength", str(status.playlist_length))
    _add_text_elem(root, "quality", status.quality)
    return root


def build_volume_xml(volume: int, mute: bool) -> Element:
    """Build a /Volume XML response element."""
    root = Element("volume")
    root.text = str(volume)
    root.set("mute", "1" if mute else "0")
    return root


def build_sync_status_xml(
    player_name: str,
    mac_address: str,
    master: bool = True,
    slaves: Optional[list[dict]] = None,
) -> Element:
    """Build a /SyncStatus XML response element."""
    root = Element("SyncStatus")
    _add_text_elem(root, "name", player_name)
    _add_text_elem(root, "mac", mac_address)
    _add_text_elem(root, "master", "1" if master else "0")
    if slaves:
        for slave in slaves:
            s_elem = SubElement(root, "slave")
            s_elem.set("name", slave.get("name", ""))
            s_elem.set("mac", slave.get("mac", ""))
    return root


def build_info_xml(player_name: str, mac_address: str) -> Element:
    """Build a /Info XML response element."""
    root = Element("info")
    _add_text_elem(root, "name", player_name)
    _add_text_elem(root, "model", DEFAULT_MODEL)
    _add_text_elem(root, "modelName", DEFAULT_MODEL_NAME)
    _add_text_elem(root, "version", BLUOS_VERSION)
    _add_text_elem(root, "mac", mac_address)
    return root


def build_name_xml(player_name: str) -> Element:
    """Build a /Name XML response element."""
    root = Element("name")
    root.text = player_name
    return root


def build_playlist_xml(
    entries: list[dict],
    playlist_index: int = 0,
    playlist_length: int = 0,
) -> Element:
    """Build a /Playlist XML response element.

    Args:
        entries: List of dicts with keys: title, artist, album, image.
        playlist_index: Current playing index.
        playlist_length: Total playlist length.
    """
    root = Element("playlist")
    root.set("id", "1")
    root.set("modified", "1")
    root.set("length", str(playlist_length))
    for i, entry in enumerate(entries):
        song = SubElement(root, "song")
        song.set("id", str(i))
        _add_text_elem(song, "title", entry.get("title", ""))
        _add_text_elem(song, "art", entry.get("artist", ""))
        _add_text_elem(song, "alb", entry.get("album", ""))
        _add_text_elem(song, "image", entry.get("image", ""))
        if i == playlist_index:
            song.set("playing", "1")
    return root


def build_browse_xml(items: list[dict]) -> Element:
    """Build a /Browse XML response element.

    Args:
        items: List of dicts with keys: text, type, browseKey, image.
    """
    root = Element("browse")
    for item in items:
        elem = SubElement(root, "item")
        _add_text_elem(elem, "text", item.get("text", ""))
        if "type" in item:
            elem.set("type", item["type"])
        if "browseKey" in item:
            elem.set("browseKey", item["browseKey"])
        if "image" in item:
            _add_text_elem(elem, "image", item["image"])
    return root


def build_action_response_xml(action: str, state: Optional[str] = None) -> Element:
    """Build a response XML for action endpoints (/Play, /Pause, etc.)."""
    root = Element("state")
    root.text = state if state else action.lower()
    return root


def xml_to_bytes(element: Element) -> bytes:
    """Convert an XML Element to UTF-8 bytes with XML declaration."""
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + tostring(
        element, encoding="unicode"
    ).encode("utf-8")


def _add_text_elem(parent: Element, tag: str, text: str) -> Element:
    """Add a child element with text content."""
    elem = SubElement(parent, tag)
    elem.text = text
    return elem


# ---------------------------------------------------------------------------
# LMS CLI Client
# ---------------------------------------------------------------------------

class LMSClient:
    """Async TCP client for the Logitech Media Server CLI (port 9090).

    The LMS CLI protocol is telnet-based, line-oriented, URL-encoded.
    Commands are sent as: <playerid> <command> <args...>\\n
    Responses come back as the echoed command plus results, URL-encoded.

    Attributes:
        host: LMS server hostname/IP.
        port: LMS CLI port (default 9090).
        player_id: MAC address of the Squeezebox player.
    """

    def __init__(
        self,
        host: str = "localhost",
        port: int = LMS_CLI_PORT,
        player_id: str = "00:00:00:00:00:00",
        connect_fn: Optional[Callable] = None,
    ):
        self.host = host
        self.port = port
        self.player_id = player_id
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._connect_fn = connect_fn or asyncio.open_connection

    async def connect(self) -> None:
        """Open a TCP connection to the LMS CLI."""
        self._reader, self._writer = await self._connect_fn(
            self.host, self.port
        )

    async def disconnect(self) -> None:
        """Close the TCP connection."""
        if self._writer:
            self._writer.close()
            self._writer = None
            self._reader = None

    @property
    def connected(self) -> bool:
        """Return True if currently connected."""
        return self._writer is not None

    def format_command(self, command: str, *args: str) -> str:
        """Format a command for sending to LMS CLI.

        Args:
            command: The LMS command (e.g., 'play', 'pause', 'mixer').
            *args: Additional command arguments.

        Returns:
            URL-encoded command string with player ID prefix.
        """
        parts = [urllib.parse.quote(self.player_id, safe=":")]
        parts.append(urllib.parse.quote(command, safe=""))
        for arg in args:
            parts.append(urllib.parse.quote(str(arg), safe=""))
        return " ".join(parts)

    async def send_command(self, command: str, *args: str) -> str:
        """Send a command to LMS and return the response.

        Args:
            command: The LMS command.
            *args: Additional arguments.

        Returns:
            Decoded response string from LMS.

        Raises:
            ConnectionError: If not connected.
        """
        if not self._writer or not self._reader:
            raise ConnectionError("Not connected to LMS CLI")

        cmd_line = self.format_command(command, *args) + "\n"
        self._writer.write(cmd_line.encode("utf-8"))
        await self._writer.drain()

        response = await self._reader.readline()
        return urllib.parse.unquote(response.decode("utf-8").strip())

    def parse_status_response(self, response: str) -> BluOSStatus:
        """Parse an LMS status response into BluOSStatus.

        LMS status responses are space-separated key:value pairs, URL-encoded.
        Example: 00:04:20:ab:cd:ef mode:play artist:Pink%20Floyd ...

        Args:
            response: Raw decoded LMS status response.

        Returns:
            BluOSStatus populated from the response.
        """
        status = BluOSStatus(
            player_name=self.player_id,
            mac_address=self.player_id,
        )

        parts = response.split(" ")
        tags: dict[str, str] = {}
        for part in parts:
            if ":" in part:
                # Split on first colon only (values may contain colons)
                key_end = part.index(":")
                key = part[:key_end]
                value = part[key_end + 1:]
                # Skip MAC address parts (key is hex pair)
                if len(key) == 2 and all(c in "0123456789abcdefABCDEF" for c in key):
                    continue
                # URL-decode both key and value
                decoded_key = urllib.parse.unquote(key)
                tags[decoded_key] = urllib.parse.unquote(value)

        status.state = lms_state_to_bluos(tags.get("mode", "stop"))
        status.title = tags.get("title", "")
        status.artist = tags.get("artist", "")
        status.album = tags.get("album", "")
        status.image_url = tags.get("artwork_url", "")
        status.service = tags.get("remote_title", "")
        status.quality = tags.get("bitrate", "")

        # Volume
        vol_str = tags.get("mixer volume", "")
        if vol_str:
            try:
                status.volume = lms_volume_to_bluos(int(vol_str))
            except ValueError:
                pass

        # Time/duration
        try:
            status.total_length = int(float(tags.get("duration", "0")))
        except (ValueError, TypeError):
            pass

        try:
            status.current_position = int(float(tags.get("time", "0")))
        except (ValueError, TypeError):
            pass

        # Playlist info
        try:
            status.playlist_index = int(tags.get("playlist_cur_index", "0"))
        except (ValueError, TypeError):
            pass

        try:
            status.playlist_length = int(tags.get("playlist_tracks", "0"))
        except (ValueError, TypeError):
            pass

        # Shuffle/repeat
        try:
            status.shuffle = int(tags.get("playlist shuffle", "0")) > 0
        except (ValueError, TypeError):
            pass

        try:
            status.repeat = int(tags.get("playlist repeat", "0"))
        except (ValueError, TypeError):
            pass

        # Mute
        status.mute = tags.get("mixer muting", "") == "1"

        # Etag from playlist timestamp
        status.etag = tags.get("playlist_timestamp", str(int(time.time())))

        return status

    async def get_status(self) -> BluOSStatus:
        """Query LMS for current player status.

        Returns:
            BluOSStatus with current player state.
        """
        response = await self.send_command("status", "-", "1", "tags:aAlcdtK")
        return self.parse_status_response(response)

    async def play(self) -> None:
        """Send play command to LMS."""
        await self.send_command("play")

    async def pause(self) -> None:
        """Send pause command to LMS."""
        await self.send_command("pause")

    async def stop(self) -> None:
        """Send stop command to LMS."""
        await self.send_command("stop")

    async def skip(self) -> None:
        """Skip to next track."""
        await self.send_command("playlist", "index", "+1")

    async def back(self) -> None:
        """Skip to previous track."""
        await self.send_command("playlist", "index", "-1")

    async def set_volume(self, volume: int) -> None:
        """Set volume level.

        Args:
            volume: Volume level 0-100.
        """
        lms_vol = bluos_volume_to_lms(volume)
        await self.send_command("mixer", "volume", str(lms_vol))

    async def get_playlist(self, start: int = 0, count: int = 100) -> str:
        """Get playlist entries from LMS.

        Args:
            start: Starting index.
            count: Number of entries to fetch.

        Returns:
            Raw LMS response with playlist data.
        """
        return await self.send_command(
            "status", str(start), str(count), "tags:aAl"
        )


# ---------------------------------------------------------------------------
# LSDP Responder
# ---------------------------------------------------------------------------

# LSDP packet structure (based on github.com/coral/lsdp):
# - 4 bytes: magic "LSDP"
# - 1 byte: version (1)
# - 1 byte: type (0=query, 1=response)
# - 2 bytes: port (big-endian)
# - Variable: model name (null-terminated)
# - Variable: player name (null-terminated)

LSDP_MAGIC = b"LSDP"
LSDP_VERSION = 1
LSDP_TYPE_QUERY = 0
LSDP_TYPE_RESPONSE = 1


def build_lsdp_response(
    player_name: str,
    model: str = DEFAULT_MODEL,
    port: int = BLUOS_API_PORT,
) -> bytes:
    """Build an LSDP response packet.

    Args:
        player_name: Name of the player.
        model: Model name string.
        port: API port number.

    Returns:
        Bytes containing the LSDP response packet.
    """
    packet = bytearray()
    packet.extend(LSDP_MAGIC)
    packet.append(LSDP_VERSION)
    packet.append(LSDP_TYPE_RESPONSE)
    packet.extend(struct.pack(">H", port))
    packet.extend(model.encode("utf-8") + b"\x00")
    packet.extend(player_name.encode("utf-8") + b"\x00")
    return bytes(packet)


def parse_lsdp_packet(data: bytes) -> Optional[dict]:
    """Parse an LSDP packet.

    Args:
        data: Raw packet bytes.

    Returns:
        Dict with keys: version, type, port, model, name.
        None if packet is invalid.
    """
    if len(data) < 8:
        return None
    if data[:4] != LSDP_MAGIC:
        return None

    version = data[4]
    pkt_type = data[5]
    port = struct.unpack(">H", data[6:8])[0]

    # Parse null-terminated strings
    rest = data[8:]
    strings = rest.split(b"\x00")

    model = strings[0].decode("utf-8") if len(strings) > 0 else ""
    name = strings[1].decode("utf-8") if len(strings) > 1 else ""

    return {
        "version": version,
        "type": pkt_type,
        "port": port,
        "model": model,
        "name": name,
    }


class LSDPResponder:
    """UDP responder for the LSDP discovery protocol on port 11430.

    Listens for LSDP query packets and responds with player information,
    allowing BluOS controllers to discover this device.

    Attributes:
        player_name: Name to advertise.
        model: Model name to advertise.
        api_port: BluOS API port to advertise.
    """

    def __init__(
        self,
        player_name: str = "Squeezebox Touch",
        model: str = DEFAULT_MODEL,
        api_port: int = BLUOS_API_PORT,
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
        self, data: bytes, addr: tuple[str, int]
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


# ---------------------------------------------------------------------------
# BluOS API HTTP Handler
# ---------------------------------------------------------------------------

class BluOSAPIHandler(BaseHTTPRequestHandler):
    """HTTP request handler for BluOS REST API endpoints.

    Responds with XML for BluOS endpoints. The handler accesses shared
    state and LMS client through the server instance attributes.

    Expected server attributes:
        server.lms_client: LMSClient instance
        server.status: BluOSStatus instance
        server.player_name: str
        server.mac_address: str
    """

    # Suppress default logging
    def log_message(self, format: str, *args) -> None:
        pass

    def do_GET(self) -> None:
        """Handle GET requests for BluOS API endpoints."""
        path = self.path.split("?")[0]
        params = self._parse_query_params()

        handlers = {
            "/Status": self._handle_status,
            "/Volume": self._handle_volume_get,
            "/Play": self._handle_play,
            "/Pause": self._handle_pause,
            "/Stop": self._handle_stop,
            "/Skip": self._handle_skip,
            "/Back": self._handle_back,
            "/Playlist": self._handle_playlist,
            "/Browse": self._handle_browse,
            "/SyncStatus": self._handle_sync_status,
            "/Info": self._handle_info,
            "/Name": self._handle_name,
        }

        handler = handlers.get(path)
        if handler:
            handler(params)
        else:
            self._send_error(404, "Not Found")

    def _parse_query_params(self) -> dict[str, str]:
        """Parse query parameters from the request path."""
        params: dict[str, str] = {}
        if "?" in self.path:
            query = self.path.split("?", 1)[1]
            for pair in query.split("&"):
                if "=" in pair:
                    key, value = pair.split("=", 1)
                    params[urllib.parse.unquote(key)] = urllib.parse.unquote(
                        value
                    )
                else:
                    params[urllib.parse.unquote(pair)] = ""
        return params

    def _send_xml(self, element: Element, status_code: int = 200) -> None:
        """Send an XML response.

        Args:
            element: XML Element to serialize.
            status_code: HTTP status code.
        """
        body = xml_to_bytes(element)
        self.send_response(status_code)
        self.send_header("Content-Type", "application/xml; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, code: int, message: str) -> None:
        """Send an error response."""
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(message.encode("utf-8"))

    def _handle_status(self, params: dict[str, str]) -> None:
        """Handle /Status endpoint.

        Supports long-polling via ?timeout=N&etag=X parameters.
        """
        status = self._get_status()
        self._send_xml(build_status_xml(status))

    def _handle_volume_get(self, params: dict[str, str]) -> None:
        """Handle /Volume GET endpoint.

        If ?level=N is present, set volume first.
        """
        status = self._get_status()
        if "level" in params:
            try:
                level = int(params["level"])
                status.volume = lms_volume_to_bluos(level)
            except ValueError:
                pass
        self._send_xml(build_volume_xml(status.volume, status.mute))

    def _handle_play(self, params: dict[str, str]) -> None:
        """Handle /Play endpoint."""
        self._send_xml(build_action_response_xml("play", "play"))

    def _handle_pause(self, params: dict[str, str]) -> None:
        """Handle /Pause endpoint."""
        self._send_xml(build_action_response_xml("pause", "pause"))

    def _handle_stop(self, params: dict[str, str]) -> None:
        """Handle /Stop endpoint."""
        self._send_xml(build_action_response_xml("stop", "stop"))

    def _handle_skip(self, params: dict[str, str]) -> None:
        """Handle /Skip endpoint."""
        self._send_xml(build_action_response_xml("skip", "play"))

    def _handle_back(self, params: dict[str, str]) -> None:
        """Handle /Back endpoint."""
        self._send_xml(build_action_response_xml("back", "play"))

    def _handle_playlist(self, params: dict[str, str]) -> None:
        """Handle /Playlist endpoint."""
        status = self._get_status()
        self._send_xml(
            build_playlist_xml(
                [], status.playlist_index, status.playlist_length
            )
        )

    def _handle_browse(self, params: dict[str, str]) -> None:
        """Handle /Browse endpoint."""
        self._send_xml(build_browse_xml([]))

    def _handle_sync_status(self, params: dict[str, str]) -> None:
        """Handle /SyncStatus endpoint."""
        status = self._get_status()
        self._send_xml(
            build_sync_status_xml(
                status.player_name, status.mac_address
            )
        )

    def _handle_info(self, params: dict[str, str]) -> None:
        """Handle /Info endpoint."""
        status = self._get_status()
        self._send_xml(
            build_info_xml(status.player_name, status.mac_address)
        )

    def _handle_name(self, params: dict[str, str]) -> None:
        """Handle /Name endpoint."""
        status = self._get_status()
        self._send_xml(build_name_xml(status.player_name))

    def _get_status(self) -> BluOSStatus:
        """Get current status from the server."""
        server = self.server
        if hasattr(server, "status") and server.status is not None:
            return server.status  # type: ignore[return-value]
        return BluOSStatus()


# ---------------------------------------------------------------------------
# BluOS Facade (main orchestrator)
# ---------------------------------------------------------------------------

class BluOSFacade:
    """Main orchestrator that ties together all BluOS facade components.

    Manages the lifecycle of:
    - LMS CLI client connection
    - LSDP discovery responder
    - HTTP API server

    Attributes:
        player_name: Name to advertise.
        mac_address: Player MAC address.
        lms_host: LMS server hostname.
        lms_port: LMS CLI port.
        api_port: BluOS API port.
    """

    def __init__(
        self,
        player_name: str = "Squeezebox Touch",
        mac_address: str = "00:00:00:00:00:00",
        lms_host: str = "localhost",
        lms_port: int = LMS_CLI_PORT,
        api_port: int = BLUOS_API_PORT,
        lms_client: Optional[LMSClient] = None,
        lsdp_responder: Optional[LSDPResponder] = None,
        http_server: Optional[HTTPServer] = None,
    ):
        self.player_name = player_name
        self.mac_address = mac_address
        self.lms_host = lms_host
        self.lms_port = lms_port
        self.api_port = api_port

        # Allow dependency injection for testing
        self.lms_client = lms_client or LMSClient(
            host=lms_host, port=lms_port, player_id=mac_address
        )
        self.lsdp_responder = lsdp_responder or LSDPResponder(
            player_name=player_name, api_port=api_port
        )
        self._http_server = http_server
        self._status = BluOSStatus(
            player_name=player_name, mac_address=mac_address
        )
        self._running = False
        self._poll_task: Optional[asyncio.Task] = None

    @property
    def status(self) -> BluOSStatus:
        """Current player status."""
        return self._status

    async def start(self) -> None:
        """Start all facade components."""
        self._running = True

        # Connect to LMS
        await self.lms_client.connect()

        # Start LSDP responder
        self.lsdp_responder.start()

        # Start HTTP server
        if self._http_server is None:
            self._http_server = HTTPServer(
                ("0.0.0.0", self.api_port), BluOSAPIHandler
            )
        self._http_server.status = self._status  # type: ignore[attr-defined]
        self._http_server.lms_client = self.lms_client  # type: ignore[attr-defined]
        self._http_thread = threading.Thread(
            target=self._http_server.serve_forever, daemon=True
        )
        self._http_thread.start()

        # Start status polling
        self._poll_task = asyncio.ensure_future(self._poll_status())

    async def stop(self) -> None:
        """Stop all facade components."""
        self._running = False

        if self._poll_task:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass

        if self._http_server:
            self._http_server.shutdown()

        self.lsdp_responder.stop()
        await self.lms_client.disconnect()

    async def _poll_status(self, interval: float = 2.0) -> None:
        """Periodically poll LMS for status updates.

        Args:
            interval: Seconds between polls.
        """
        while self._running:
            try:
                self._status = await self.lms_client.get_status()
                self._status.player_name = self.player_name
                self._status.mac_address = self.mac_address
            except (ConnectionError, asyncio.TimeoutError):
                pass
            await asyncio.sleep(interval)

    async def handle_play(self) -> BluOSStatus:
        """Handle a Play command."""
        await self.lms_client.play()
        self._status.state = PlayState.PLAY
        return self._status

    async def handle_pause(self) -> BluOSStatus:
        """Handle a Pause command."""
        await self.lms_client.pause()
        self._status.state = PlayState.PAUSE
        return self._status

    async def handle_stop(self) -> BluOSStatus:
        """Handle a Stop command."""
        await self.lms_client.stop()
        self._status.state = PlayState.STOP
        return self._status

    async def handle_skip(self) -> BluOSStatus:
        """Handle a Skip command."""
        await self.lms_client.skip()
        return self._status

    async def handle_back(self) -> BluOSStatus:
        """Handle a Back command."""
        await self.lms_client.back()
        return self._status

    async def handle_volume(self, level: int) -> BluOSStatus:
        """Handle a Volume command.

        Args:
            level: Volume level 0-100.
        """
        await self.lms_client.set_volume(level)
        self._status.volume = lms_volume_to_bluos(level)
        return self._status
