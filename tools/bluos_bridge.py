"""LMS CLI bridge for the BluOS facade.

Bridges BluOS API commands to LMS CLI (Logitech Media Server Command
Line Interface) over a persistent TCP connection on port 9090.

The LMS CLI protocol is telnet-based, line-oriented, and URL-encoded:
- Commands: <playerid> <command> <args...>\\n
- Responses: echoed command + results, URL-encoded

This module provides:
- Command mapping from BluOS endpoints to LMS CLI commands
- Status field parsing and translation
- A persistent bridge with command queueing and status subscription

Refs:
- Issue #20: BluOS facade LMS CLI bridge (port 9090)
"""

from __future__ import annotations

import socket
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Callable, Dict, List, Any, Tuple


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

LMS_CLI_PORT = 9090
DEFAULT_PLAYER_ID = "00:00:00:00:00:00"


# ---------------------------------------------------------------------------
# StatusField enum
# ---------------------------------------------------------------------------

class StatusField(Enum):
    """Fields in an LMS status response relevant to BluOS translation."""
    TITLE = "title"
    ARTIST = "artist"
    ALBUM = "album"
    DURATION = "duration"
    POSITION = "time"
    VOLUME = "mixer volume"
    MODE = "mode"
    SHUFFLE = "playlist shuffle"
    REPEAT = "playlist repeat"
    PLAYLIST_INDEX = "playlist_cur_index"
    PLAYLIST_COUNT = "playlist_tracks"
    MUTE = "mixer muting"
    ARTWORK_URL = "artwork_url"
    BITRATE = "bitrate"
    REMOTE_TITLE = "remote_title"
    PLAYLIST_TIMESTAMP = "playlist_timestamp"


# ---------------------------------------------------------------------------
# LMS Command Mapping
# ---------------------------------------------------------------------------

# Maps BluOS endpoint names to (LMS command, [args]) tuples
LMS_COMMAND_MAP: Dict[str, Tuple[str, List[str]]] = {
    "play": ("play", []),
    "pause": ("pause", []),
    "stop": ("stop", []),
    "skip": ("playlist", ["index", "+1"]),
    "back": ("playlist", ["index", "-1"]),
    "volume": ("mixer", ["volume"]),
    "mute": ("mixer", ["muting"]),
    "shuffle": ("playlist", ["shuffle"]),
    "repeat": ("playlist", ["repeat"]),
    "status": ("status", ["-", "1", "tags:aAlcdtK"]),
    "playlist": ("status", []),
}


def translate_command(
    endpoint: str,
    params: Optional[Dict[str, Any]] = None,
) -> str:
    """Translate a BluOS endpoint and params into an LMS CLI command string.

    Args:
        endpoint: BluOS endpoint name (e.g. 'play', 'volume', 'status').
        params: Optional dict of parameters (e.g. {'level': 75}).

    Returns:
        LMS CLI command string (without player ID prefix).

    Raises:
        ValueError: If the endpoint is not recognized.
    """
    endpoint_lower = endpoint.lower()
    if endpoint_lower not in LMS_COMMAND_MAP:
        raise ValueError(f"Unknown endpoint: {endpoint}")

    command, base_args = LMS_COMMAND_MAP[endpoint_lower]
    args = list(base_args)

    if params:
        if endpoint_lower == "volume" and "level" in params:
            args.append(str(params["level"]))
        elif endpoint_lower == "mute" and "mute" in params:
            args.append(str(params["mute"]))
        elif endpoint_lower == "shuffle" and "state" in params:
            args.append(str(params["state"]))
        elif endpoint_lower == "repeat" and "state" in params:
            args.append(str(params["state"]))
        elif endpoint_lower == "playlist":
            start = params.get("start", 0)
            count = params.get("count", 100)
            args = [str(start), str(count), "tags:aAl"]
        elif endpoint_lower == "status":
            # Override default status args if custom params given
            pass

    return " ".join([command] + args)


# ---------------------------------------------------------------------------
# Status parsing
# ---------------------------------------------------------------------------

def parse_lms_status(raw: str) -> Dict[StatusField, str]:
    """Parse a raw LMS status response into a dict of StatusField values.

    LMS responses are space-separated key:value pairs, URL-encoded.
    Example: 00:04:20:ab:cd:ef mode:play artist:Pink%20Floyd title:Money

    Args:
        raw: Raw decoded LMS status response string.

    Returns:
        Dict mapping StatusField to decoded string values.
    """
    result: Dict[StatusField, str] = {}
    parts = raw.split(" ")

    # Build a lookup from LMS key names to StatusField
    field_lookup: Dict[str, StatusField] = {
        sf.value: sf for sf in StatusField
    }

    for part in parts:
        if ":" not in part:
            continue

        # Split on first colon only
        colon_idx = part.index(":")
        key = part[:colon_idx]
        value = part[colon_idx + 1:]

        # Skip MAC address components (two hex chars)
        if len(key) == 2 and all(c in "0123456789abcdefABCDEF" for c in key):
            continue

        decoded_key = urllib.parse.unquote(key)
        decoded_value = urllib.parse.unquote(value)

        # Check for compound keys like "mixer volume" → "mixer%20volume"
        # The raw LMS protocol uses URL-encoded spaces in keys
        if decoded_key in field_lookup:
            result[field_lookup[decoded_key]] = decoded_value

    return result


def translate_status(lms_status: Dict[StatusField, str]) -> Dict[str, Any]:
    """Translate parsed LMS status fields to BluOS status dict.

    Args:
        lms_status: Dict of StatusField to string values from LMS.

    Returns:
        Dict suitable for build_status_response() in bluos_api.
    """
    # Map LMS mode to BluOS state
    mode = lms_status.get(StatusField.MODE, "stop")
    state_map = {"play": "play", "pause": "pause", "stop": "stop"}
    state = state_map.get(mode, "stop")

    # Volume
    volume = "50"
    vol_str = lms_status.get(StatusField.VOLUME, "")
    if vol_str:
        try:
            volume = str(max(0, min(100, int(vol_str))))
        except ValueError:
            pass

    # Mute
    mute = "1" if lms_status.get(StatusField.MUTE, "") == "1" else "0"

    # Shuffle
    shuffle_val = lms_status.get(StatusField.SHUFFLE, "0")
    try:
        shuffle = "1" if int(shuffle_val) > 0 else "0"
    except ValueError:
        shuffle = "0"

    # Repeat
    repeat = lms_status.get(StatusField.REPEAT, "0")

    # Time/duration
    totlen = "0"
    dur = lms_status.get(StatusField.DURATION, "0")
    try:
        totlen = str(int(float(dur)))
    except (ValueError, TypeError):
        pass

    secs = "0"
    pos = lms_status.get(StatusField.POSITION, "0")
    try:
        secs = str(int(float(pos)))
    except (ValueError, TypeError):
        pass

    return {
        "state": state,
        "title1": lms_status.get(StatusField.TITLE, ""),
        "title2": lms_status.get(StatusField.ARTIST, ""),
        "title3": lms_status.get(StatusField.ALBUM, ""),
        "image": lms_status.get(StatusField.ARTWORK_URL, ""),
        "volume": volume,
        "mute": mute,
        "shuffle": shuffle,
        "repeat": repeat,
        "service": lms_status.get(StatusField.REMOTE_TITLE, ""),
        "totlen": totlen,
        "secs": secs,
        "song": lms_status.get(StatusField.PLAYLIST_INDEX, "0"),
        "playlistLength": lms_status.get(StatusField.PLAYLIST_COUNT, "0"),
        "quality": lms_status.get(StatusField.BITRATE, ""),
    }


# ---------------------------------------------------------------------------
# LMSBridge
# ---------------------------------------------------------------------------

class LMSBridge:
    """Persistent TCP bridge to the LMS CLI.

    Maintains a TCP connection to LMS CLI port 9090 and provides
    synchronous command sending, status polling, and subscription.

    Attributes:
        host: LMS server hostname/IP.
        port: LMS CLI port.
        player_id: MAC address of the target player.
    """

    def __init__(
        self,
        host: str = "localhost",
        port: int = LMS_CLI_PORT,
        player_id: str = DEFAULT_PLAYER_ID,
        socket_factory: Optional[Callable] = None,
    ):
        self.host = host
        self.port = port
        self.player_id = player_id
        self._socket: Optional[socket.socket] = None
        self._socket_factory = socket_factory or self._default_socket_factory
        self._connected = False
        self._lock = threading.Lock()
        self._poll_thread: Optional[threading.Thread] = None
        self._poll_running = False
        self._status_callback: Optional[Callable] = None
        self._poll_interval: float = 1.0

    @staticmethod
    def _default_socket_factory() -> socket.socket:
        """Create a default TCP socket."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(5.0)
        return sock

    @property
    def connected(self) -> bool:
        """Return True if connected to LMS CLI."""
        return self._connected

    def connect(self) -> None:
        """Open a TCP connection to the LMS CLI."""
        self._socket = self._socket_factory()
        self._socket.connect((self.host, self.port))
        self._connected = True

    def disconnect(self) -> None:
        """Close the TCP connection."""
        self._poll_running = False
        if self._poll_thread:
            self._poll_thread.join(timeout=3)
            self._poll_thread = None
        if self._socket:
            self._socket.close()
            self._socket = None
        self._connected = False

    def _format_command(self, cmd: str) -> str:
        """Format a command with player ID prefix and URL-encoding.

        Args:
            cmd: Raw command string (e.g. 'play', 'mixer volume 50').

        Returns:
            URL-encoded command with player ID prefix.
        """
        encoded_id = urllib.parse.quote(self.player_id, safe=":")
        parts = cmd.split(" ")
        encoded_parts = [urllib.parse.quote(p, safe="") for p in parts]
        return encoded_id + " " + " ".join(encoded_parts)

    def send_command(self, cmd: str) -> str:
        """Send a command to LMS CLI and return the response.

        Args:
            cmd: Command string (without player ID).

        Returns:
            Decoded response string.

        Raises:
            ConnectionError: If not connected.
        """
        if not self._connected or not self._socket:
            raise ConnectionError("Not connected to LMS CLI")

        with self._lock:
            full_cmd = self._format_command(cmd) + "\n"
            self._socket.sendall(full_cmd.encode("utf-8"))

            # Read response line
            response = b""
            while True:
                chunk = self._socket.recv(4096)
                if not chunk:
                    raise ConnectionError("Connection closed by LMS")
                response += chunk
                if b"\n" in response:
                    break

            line = response.split(b"\n")[0]
            return urllib.parse.unquote(line.decode("utf-8").strip())

    def get_current_status(self) -> Dict[str, Any]:
        """Get current player status as a BluOS-format dict.

        Returns:
            Dict suitable for BluOS status response building.

        Raises:
            ConnectionError: If not connected.
        """
        raw = self.send_command("status - 1 tags:aAlcdtK")
        parsed = parse_lms_status(raw)
        return translate_status(parsed)

    def subscribe_status(
        self,
        callback: Callable[[Dict[str, Any]], None],
        interval: float = 1.0,
    ) -> None:
        """Start polling LMS status at regular intervals.

        Calls the callback with a BluOS-format status dict each interval.

        Args:
            callback: Function called with status dict on each poll.
            interval: Seconds between polls.
        """
        self._status_callback = callback
        self._poll_interval = interval
        self._poll_running = True
        self._poll_thread = threading.Thread(
            target=self._poll_loop, daemon=True
        )
        self._poll_thread.start()

    def unsubscribe_status(self) -> None:
        """Stop polling LMS status."""
        self._poll_running = False
        if self._poll_thread:
            self._poll_thread.join(timeout=3)
            self._poll_thread = None
        self._status_callback = None

    def _poll_loop(self) -> None:
        """Background loop that polls LMS for status."""
        while self._poll_running and self._connected:
            try:
                status = self.get_current_status()
                if self._status_callback:
                    self._status_callback(status)
            except (ConnectionError, OSError):
                if self._poll_running:
                    pass  # Will retry next interval
            time.sleep(self._poll_interval)
