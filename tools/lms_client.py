"""LMS (Lyrion Media Server) CLI client library.

Provides a pure-stdlib TCP client for interacting with Lyrion Media Server
(formerly Logitech Media Server) via its CLI protocol on port 9090.

Components:
- LMSConfig: connection configuration
- LMSCommand: command representation with URL encoding
- LMSResponse: parsed response container
- Command dictionaries for playback and browse operations
- send_command(): TCP socket-based command execution

References:
- https://lyrion.org/reference/cli/
- CLI protocol uses URL-encoded parameters over raw TCP (port 9090)
"""

from __future__ import annotations

import socket
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass
class LMSConfig:
    """Connection configuration for LMS instance."""
    host: str = "localhost"
    cli_port: int = 9090
    http_port: int = 9000
    player_mac: str = ""


# ---------------------------------------------------------------------------
# Command / Response dataclasses
# ---------------------------------------------------------------------------

@dataclass
class LMSCommand:
    """Represents a CLI command to send to LMS.

    The LMS CLI protocol uses URL-encoded values separated by spaces.
    Format: <player_mac> <command> <arg1> <arg2> ...\\n
    """
    player_mac: str
    command: str
    args: Tuple[str, ...] = ()

    def encode(self) -> str:
        """Encode command for LMS CLI protocol.

        URL-encodes the player MAC, command, and each argument, then
        joins them with spaces and appends a newline.
        """
        parts = [
            urllib.parse.quote(self.player_mac, safe=":"),
            urllib.parse.quote(self.command, safe=""),
        ]
        for arg in self.args:
            parts.append(urllib.parse.quote(str(arg), safe=""))
        return " ".join(parts) + "\n"


@dataclass
class LMSResponse:
    """Parsed response from LMS CLI."""
    raw: str
    parsed: Dict[str, str] = field(default_factory=dict)
    ok: bool = True


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------

def parse_cli_response(raw: str) -> LMSResponse:
    """Parse a raw LMS CLI response into an LMSResponse.

    LMS CLI responses are URL-encoded and contain key:value pairs
    separated by spaces.  Values without a colon are stored with
    their positional index as key.

    Args:
        raw: Raw response string from LMS CLI.

    Returns:
        LMSResponse with URL-decoded key:value pairs.
    """
    raw = raw.strip()
    if not raw:
        return LMSResponse(raw=raw, parsed={}, ok=True)

    parsed: Dict[str, str] = {}
    tokens = raw.split(" ")
    positional = 0

    for token in tokens:
        decoded = urllib.parse.unquote(token)
        if ":" in decoded and not _looks_like_mac(decoded):
            key, _, value = decoded.partition(":")
            parsed[key] = value
        else:
            parsed[str(positional)] = decoded
            positional += 1

    return LMSResponse(raw=raw, parsed=parsed, ok=True)


def _looks_like_mac(s: str) -> bool:
    """Check if string looks like a MAC address (xx:xx:xx:xx:xx:xx)."""
    parts = s.split(":")
    if len(parts) != 6:
        return False
    return all(len(p) == 2 for p in parts)


# ---------------------------------------------------------------------------
# Command building
# ---------------------------------------------------------------------------

def build_command(player: str, cmd: str, *args: str) -> str:
    """Build a formatted CLI command string.

    Args:
        player: Player MAC address.
        cmd: Command name.
        *args: Command arguments.

    Returns:
        Encoded command string ready to send over TCP.
    """
    command = LMSCommand(player_mac=player, command=cmd, args=args)
    return command.encode()


# ---------------------------------------------------------------------------
# Command dictionaries
# ---------------------------------------------------------------------------

PLAYBACK_COMMANDS: Dict[str, str] = {
    "play": "play",
    "pause": "pause",
    "stop": "stop",
    "next": "playlist index +1",
    "prev": "playlist index -1",
    "volume": "mixer volume",
    "status": "status",
    "playlist": "playlist",
}

BROWSE_COMMANDS: Dict[str, str] = {
    "artists": "artists",
    "albums": "albums",
    "titles": "titles",
    "genres": "genres",
    "playlists": "playlists",
    "search": "search",
}


# ---------------------------------------------------------------------------
# Status formatting
# ---------------------------------------------------------------------------

def format_status(response: LMSResponse) -> str:
    """Format an LMS status response as human-readable text.

    Extracts common fields from a parsed status response and formats
    them into a readable multiline string.

    Args:
        response: Parsed LMSResponse from a status command.

    Returns:
        Human-readable status string.
    """
    p = response.parsed
    lines = []

    player_name = p.get("player_name", "Unknown")
    lines.append(f"Player: {player_name}")

    mode = p.get("mode", "unknown")
    lines.append(f"Mode: {mode}")

    title = p.get("title", "")
    artist = p.get("artist", "")
    album = p.get("album", "")
    if title:
        lines.append(f"Title: {title}")
    if artist:
        lines.append(f"Artist: {artist}")
    if album:
        lines.append(f"Album: {album}")

    volume = p.get("mixer volume", p.get("mixer%20volume", ""))
    if volume:
        lines.append(f"Volume: {volume}")

    duration = p.get("duration", "")
    time_elapsed = p.get("time", "")
    if duration and time_elapsed:
        lines.append(f"Time: {time_elapsed}/{duration}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Network communication
# ---------------------------------------------------------------------------

def send_command(config: LMSConfig, command: LMSCommand,
                 timeout: float = 5.0) -> LMSResponse:
    """Send a command to LMS via TCP socket and return the response.

    Opens a TCP connection to the LMS CLI port, sends the encoded
    command, reads the response, and parses it.

    Args:
        config: LMS connection configuration.
        command: Command to send.
        timeout: Socket timeout in seconds.

    Returns:
        Parsed LMSResponse.

    Raises:
        ConnectionError: If unable to connect to LMS.
        TimeoutError: If the connection or read times out.
    """
    encoded = command.encode()

    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect((config.host, config.cli_port))

        sock.sendall(encoded.encode("utf-8"))

        # Read response (CLI responses are newline-terminated)
        data = b""
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
            if b"\n" in data:
                break

        sock.close()

        raw_response = data.decode("utf-8").strip()
        return parse_cli_response(raw_response)

    except socket.timeout as exc:
        raise TimeoutError(
            f"Timeout connecting to LMS at {config.host}:{config.cli_port}"
        ) from exc
    except OSError as exc:
        raise ConnectionError(
            f"Cannot connect to LMS at {config.host}:{config.cli_port}: {exc}"
        ) from exc
