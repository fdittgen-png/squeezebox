"""BluOS REST API server implementation (port 11000).

Provides a threaded HTTP server that implements the BluOS REST API,
responding with XML to all endpoints. Supports long-polling on /Status
via ?timeout=&etag= parameters.

Endpoints:
- /Status  - Player status (long-poll capable)
- /Play, /Pause, /Stop, /Skip, /Back - Playback control
- /Volume  - Volume control (?level=N, ?mute=0|1)
- /Shuffle - Shuffle toggle (?state=0|1)
- /Repeat  - Repeat mode (?state=0|1|2)
- /Playlist - Current playlist
- /Browse  - Content browsing
- /SyncStatus - Multi-room sync status
- /Info    - Device information
- /Name    - Device name

Refs:
- Issue #19: BluOS facade REST API server (port 11000)
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from enum import Enum
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Optional, Callable, Dict, List, Any, Tuple
from xml.etree.ElementTree import Element, SubElement, tostring


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

BLUOS_API_PORT = 11000
DEFAULT_LONG_POLL_TIMEOUT = 30  # seconds
BLUOS_VERSION = "4.0.0"
DEFAULT_MODEL = "Squeezebox Touch"
DEFAULT_MODEL_NAME = "C500"


# ---------------------------------------------------------------------------
# BluOSEndpoint enum
# ---------------------------------------------------------------------------

class BluOSEndpoint(Enum):
    """Enumeration of all supported BluOS API endpoints."""
    STATUS = "/Status"
    PLAY = "/Play"
    PAUSE = "/Pause"
    STOP = "/Stop"
    SKIP = "/Skip"
    BACK = "/Back"
    VOLUME = "/Volume"
    SHUFFLE = "/Shuffle"
    REPEAT = "/Repeat"
    PLAYLIST = "/Playlist"
    BROWSE = "/Browse"
    SYNC_STATUS = "/SyncStatus"
    INFO = "/Info"
    NAME = "/Name"


# Map path strings to enum values
_PATH_TO_ENDPOINT: Dict[str, BluOSEndpoint] = {
    ep.value: ep for ep in BluOSEndpoint
}


# ---------------------------------------------------------------------------
# RequestParams
# ---------------------------------------------------------------------------

@dataclass
class RequestParams:
    """Parsed request parameters for a BluOS API call.

    Attributes:
        timeout: Long-poll timeout in seconds (for /Status).
        etag: ETag value for conditional long-poll (for /Status).
        level: Volume level (for /Volume).
        mute: Mute state (for /Volume).
        state: State value (for /Shuffle, /Repeat).
        start: Start index (for /Playlist).
        end: End index (for /Playlist).
        service: Service/source name (for /Browse).
        key: Browse key (for /Browse).
    """
    timeout: Optional[int] = None
    etag: Optional[str] = None
    level: Optional[int] = None
    mute: Optional[int] = None
    state: Optional[int] = None
    start: Optional[int] = None
    end: Optional[int] = None
    service: Optional[str] = None
    key: Optional[str] = None


def parse_request_params(
    path: str, query_string: str = ""
) -> Tuple[Optional[BluOSEndpoint], RequestParams]:
    """Parse a request path and query string into endpoint and parameters.

    Args:
        path: URL path (e.g. '/Status').
        query_string: Query string without leading '?' (e.g. 'timeout=30&etag=abc').

    Returns:
        Tuple of (endpoint or None, parsed parameters).
    """
    endpoint = _PATH_TO_ENDPOINT.get(path)
    params = RequestParams()

    if not query_string:
        return endpoint, params

    for pair in query_string.split("&"):
        if "=" not in pair:
            continue
        key, value = pair.split("=", 1)
        key = urllib.parse.unquote(key)
        value = urllib.parse.unquote(value)

        if key == "timeout":
            try:
                params.timeout = int(value)
            except ValueError:
                pass
        elif key == "etag":
            params.etag = value
        elif key == "level":
            try:
                params.level = int(value)
            except ValueError:
                pass
        elif key == "mute":
            try:
                params.mute = int(value)
            except ValueError:
                pass
        elif key == "state":
            try:
                params.state = int(value)
            except ValueError:
                pass
        elif key == "start":
            try:
                params.start = int(value)
            except ValueError:
                pass
        elif key == "end":
            try:
                params.end = int(value)
            except ValueError:
                pass
        elif key == "service":
            params.service = value
        elif key == "key":
            params.key = value

    return endpoint, params


# ---------------------------------------------------------------------------
# XML response builders
# ---------------------------------------------------------------------------

def _add_text_elem(parent: Element, tag: str, text: str) -> Element:
    """Add a child element with text content."""
    elem = SubElement(parent, tag)
    elem.text = text
    return elem


def _xml_to_bytes(element: Element) -> bytes:
    """Serialize an XML element to UTF-8 bytes with declaration."""
    return (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        + tostring(element, encoding="unicode").encode("utf-8")
    )


def build_status_response(
    status: Dict[str, Any],
    etag: Optional[str] = None,
) -> bytes:
    """Build a /Status XML response.

    Args:
        status: Dict with keys: state, title, artist, album, image,
                volume, mute, shuffle, repeat, service, totlen, secs,
                song, playlistLength, quality.
        etag: Optional ETag value to include.

    Returns:
        XML bytes with full status response.
    """
    root = Element("status")
    if etag is not None:
        root.set("etag", etag)

    field_defaults = {
        "state": "stop",
        "title1": "",
        "title2": "",
        "title3": "",
        "image": "",
        "volume": "50",
        "mute": "0",
        "shuffle": "0",
        "repeat": "0",
        "service": "",
        "totlen": "0",
        "secs": "0",
        "song": "0",
        "playlistLength": "0",
        "quality": "",
    }

    for tag, default in field_defaults.items():
        value = str(status.get(tag, default))
        _add_text_elem(root, tag, value)

    return _xml_to_bytes(root)


def build_playlist_response(
    items: List[Dict[str, str]],
    start: int = 0,
    end: int = 0,
    total: int = 0,
) -> bytes:
    """Build a /Playlist XML response.

    Args:
        items: List of dicts with keys: title, artist, album, image.
        start: Starting index of this page.
        end: Ending index of this page.
        total: Total number of items in the full playlist.

    Returns:
        XML bytes with playlist response.
    """
    root = Element("playlist")
    root.set("id", "1")
    root.set("modified", "1")
    root.set("length", str(total))
    root.set("start", str(start))
    root.set("end", str(end))

    for i, item in enumerate(items):
        song = SubElement(root, "song")
        song.set("id", str(start + i))
        _add_text_elem(song, "title", item.get("title", ""))
        _add_text_elem(song, "art", item.get("artist", ""))
        _add_text_elem(song, "alb", item.get("album", ""))
        _add_text_elem(song, "image", item.get("image", ""))

    return _xml_to_bytes(root)


def build_browse_response(
    items: List[Dict[str, str]],
    service_name: str = "",
) -> bytes:
    """Build a /Browse XML response.

    Args:
        items: List of dicts with keys: text, type, browseKey, image.
        service_name: Name of the browsed service/source.

    Returns:
        XML bytes with browse response.
    """
    root = Element("browse")
    if service_name:
        root.set("service", service_name)

    for item in items:
        elem = SubElement(root, "item")
        _add_text_elem(elem, "text", item.get("text", ""))
        if "type" in item:
            elem.set("type", item["type"])
        if "browseKey" in item:
            elem.set("browseKey", item["browseKey"])
        if "image" in item:
            _add_text_elem(elem, "image", item["image"])

    return _xml_to_bytes(root)


def build_volume_response(level: int, mute: bool = False) -> bytes:
    """Build a /Volume XML response.

    Args:
        level: Current volume level (0-100).
        mute: Whether player is muted.

    Returns:
        XML bytes with volume response.
    """
    root = Element("volume")
    root.text = str(level)
    root.set("mute", "1" if mute else "0")
    return _xml_to_bytes(root)


def build_info_response(
    name: str,
    model: str = DEFAULT_MODEL,
    model_name: str = DEFAULT_MODEL_NAME,
    version: str = BLUOS_VERSION,
    mac: str = "00:00:00:00:00:00",
) -> bytes:
    """Build a /Info XML response.

    Args:
        name: Player name.
        model: Model string.
        model_name: Model name code.
        version: Software version.
        mac: MAC address.

    Returns:
        XML bytes with info response.
    """
    root = Element("info")
    _add_text_elem(root, "name", name)
    _add_text_elem(root, "model", model)
    _add_text_elem(root, "modelName", model_name)
    _add_text_elem(root, "version", version)
    _add_text_elem(root, "mac", mac)
    return _xml_to_bytes(root)


def build_name_response(name: str) -> bytes:
    """Build a /Name XML response.

    Args:
        name: Player name.

    Returns:
        XML bytes with name response.
    """
    root = Element("name")
    root.text = name
    return _xml_to_bytes(root)


def build_sync_status_response(
    name: str,
    mac: str = "00:00:00:00:00:00",
    master: bool = True,
) -> bytes:
    """Build a /SyncStatus XML response.

    Args:
        name: Player name.
        mac: MAC address.
        master: Whether this player is a group master.

    Returns:
        XML bytes with sync status response.
    """
    root = Element("SyncStatus")
    _add_text_elem(root, "name", name)
    _add_text_elem(root, "mac", mac)
    _add_text_elem(root, "master", "1" if master else "0")
    return _xml_to_bytes(root)


def build_action_response(action: str, state: Optional[str] = None) -> bytes:
    """Build a response for action endpoints (/Play, /Pause, etc.).

    Args:
        action: Action name.
        state: Resulting state, defaults to action.lower().

    Returns:
        XML bytes with action response.
    """
    root = Element("state")
    root.text = state if state else action.lower()
    return _xml_to_bytes(root)


# ---------------------------------------------------------------------------
# ETag generation
# ---------------------------------------------------------------------------

def _generate_etag(status_dict: Dict[str, Any]) -> str:
    """Generate an ETag string from a status dictionary.

    Uses a deterministic JSON serialization and SHA-256 hash to produce
    a consistent ETag for the same status state.

    Args:
        status_dict: The status dictionary to hash.

    Returns:
        Hex digest string suitable for use as an ETag.
    """
    serialized = json.dumps(status_dict, sort_keys=True, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# BluOSHTTPHandler
# ---------------------------------------------------------------------------

class BluOSHTTPHandler(BaseHTTPRequestHandler):
    """HTTP request handler implementing the BluOS REST API.

    Serves XML responses for all BluOS endpoints. Supports long-polling
    on /Status via ?timeout=&etag= parameters.

    The handler accesses shared state through the server instance.

    Expected server attributes:
        server.get_status: Callable returning status dict
        server.player_name: str
        server.mac_address: str
        server.on_command: Optional callback for commands
        server.status_event: threading.Event for long-poll notification
        server.current_etag: str
    """

    def log_message(self, format: str, *args: Any) -> None:
        """Suppress default request logging."""
        pass

    def do_GET(self) -> None:
        """Handle GET requests for BluOS API endpoints."""
        # Split path and query string
        if "?" in self.path:
            path, query = self.path.split("?", 1)
        else:
            path, query = self.path, ""

        endpoint, params = parse_request_params(path, query)

        if endpoint is None:
            self._send_error(404, "Not Found")
            return

        handlers = {
            BluOSEndpoint.STATUS: self._handle_status,
            BluOSEndpoint.PLAY: self._handle_play,
            BluOSEndpoint.PAUSE: self._handle_pause,
            BluOSEndpoint.STOP: self._handle_stop,
            BluOSEndpoint.SKIP: self._handle_skip,
            BluOSEndpoint.BACK: self._handle_back,
            BluOSEndpoint.VOLUME: self._handle_volume,
            BluOSEndpoint.SHUFFLE: self._handle_shuffle,
            BluOSEndpoint.REPEAT: self._handle_repeat,
            BluOSEndpoint.PLAYLIST: self._handle_playlist,
            BluOSEndpoint.BROWSE: self._handle_browse,
            BluOSEndpoint.SYNC_STATUS: self._handle_sync_status,
            BluOSEndpoint.INFO: self._handle_info,
            BluOSEndpoint.NAME: self._handle_name,
        }

        handler = handlers.get(endpoint)
        if handler:
            handler(params)
        else:
            self._send_error(404, "Not Found")

    def _send_xml_response(
        self,
        body: bytes,
        status_code: int = 200,
        etag: Optional[str] = None,
    ) -> None:
        """Send an XML response with proper headers.

        Args:
            body: XML bytes to send.
            status_code: HTTP status code.
            etag: Optional ETag header value.
        """
        self.send_response(status_code)
        self.send_header("Content-Type", "text/xml; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if etag is not None:
            self.send_header("ETag", etag)
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, code: int, message: str) -> None:
        """Send a plain-text error response."""
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(message.encode("utf-8"))

    def _get_status(self) -> Dict[str, Any]:
        """Get current status from the server."""
        if hasattr(self.server, "get_status") and self.server.get_status:
            return self.server.get_status()  # type: ignore
        return {}

    def _get_player_name(self) -> str:
        """Get player name from server."""
        return getattr(self.server, "player_name", "Squeezebox Touch")

    def _get_mac_address(self) -> str:
        """Get MAC address from server."""
        return getattr(self.server, "mac_address", "00:00:00:00:00:00")

    def _get_current_etag(self) -> str:
        """Get current ETag from server."""
        return getattr(self.server, "current_etag", str(int(time.time())))

    def _handle_status(self, params: RequestParams) -> None:
        """Handle /Status with optional long-polling.

        If timeout and etag are provided, waits up to timeout seconds
        for the status to change (etag mismatch) before responding.
        Uses threading.Condition to efficiently block until a state
        change notification arrives.
        """
        # Long-polling: wait for status change if etag matches
        if params.timeout is not None and params.etag is not None:
            current_etag = self._get_current_etag()
            if params.etag == current_etag:
                condition = getattr(self.server, "status_condition", None)
                if condition is not None:
                    with condition:
                        # Re-check etag under lock to avoid race
                        current_etag = self._get_current_etag()
                        if params.etag == current_etag:
                            condition.wait(timeout=params.timeout)

        status = self._get_status()
        etag = self._get_current_etag()
        body = build_status_response(status, etag=etag)
        self._send_xml_response(body, etag=etag)

    def _handle_play(self, params: RequestParams) -> None:
        self._notify_command("play", params)
        self._send_xml_response(build_action_response("play", "play"))

    def _handle_pause(self, params: RequestParams) -> None:
        self._notify_command("pause", params)
        self._send_xml_response(build_action_response("pause", "pause"))

    def _handle_stop(self, params: RequestParams) -> None:
        self._notify_command("stop", params)
        self._send_xml_response(build_action_response("stop", "stop"))

    def _handle_skip(self, params: RequestParams) -> None:
        self._notify_command("skip", params)
        self._send_xml_response(build_action_response("skip", "play"))

    def _handle_back(self, params: RequestParams) -> None:
        self._notify_command("back", params)
        self._send_xml_response(build_action_response("back", "play"))

    def _handle_volume(self, params: RequestParams) -> None:
        """Handle /Volume endpoint.

        ?level=N sets volume. ?mute=0|1 sets mute state.
        """
        self._notify_command("volume", params)
        status = self._get_status()
        level = params.level if params.level is not None else int(status.get("volume", 50))
        mute = bool(params.mute) if params.mute is not None else status.get("mute", "0") == "1"
        self._send_xml_response(build_volume_response(level, mute))

    def _handle_shuffle(self, params: RequestParams) -> None:
        self._notify_command("shuffle", params)
        state = params.state if params.state is not None else 0
        body = build_action_response("shuffle", str(state))
        self._send_xml_response(body)

    def _handle_repeat(self, params: RequestParams) -> None:
        self._notify_command("repeat", params)
        state = params.state if params.state is not None else 0
        body = build_action_response("repeat", str(state))
        self._send_xml_response(body)

    def _handle_playlist(self, params: RequestParams) -> None:
        body = build_playlist_response([], start=0, end=0, total=0)
        self._send_xml_response(body)

    def _handle_browse(self, params: RequestParams) -> None:
        service = params.service or ""
        body = build_browse_response([], service_name=service)
        self._send_xml_response(body)

    def _handle_sync_status(self, params: RequestParams) -> None:
        body = build_sync_status_response(
            self._get_player_name(), self._get_mac_address()
        )
        self._send_xml_response(body)

    def _handle_info(self, params: RequestParams) -> None:
        body = build_info_response(
            self._get_player_name(), mac=self._get_mac_address()
        )
        self._send_xml_response(body)

    def _handle_name(self, params: RequestParams) -> None:
        body = build_name_response(self._get_player_name())
        self._send_xml_response(body)

    def _notify_command(self, command: str, params: RequestParams) -> None:
        """Notify the server of a command, if a callback is set."""
        callback = getattr(self.server, "on_command", None)
        if callback:
            callback(command, params)


# ---------------------------------------------------------------------------
# BluOSHTTPServer
# ---------------------------------------------------------------------------

class BluOSHTTPServer:
    """Threaded HTTP server hosting the BluOS REST API.

    Wraps Python's HTTPServer with threading support and
    shared state management.

    Attributes:
        host: Bind address.
        port: Bind port.
        player_name: Advertised player name.
        mac_address: Player MAC address.
    """

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = BLUOS_API_PORT,
        player_name: str = "Squeezebox Touch",
        mac_address: str = "00:00:00:00:00:00",
        get_status: Optional[Callable[[], Dict[str, Any]]] = None,
        on_command: Optional[Callable] = None,
        server_factory: Optional[Callable] = None,
    ):
        self.host = host
        self.port = port
        self.player_name = player_name
        self.mac_address = mac_address
        self._get_status = get_status or (lambda: {})
        self._on_command = on_command
        self._server: Optional[HTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._status_event = threading.Event()
        self._status_condition = threading.Condition()
        self._current_etag = str(int(time.time()))
        self._current_status: Dict[str, Any] = {}
        self._running = False
        self._server_factory = server_factory

    @property
    def is_running(self) -> bool:
        """Return True if the server is currently running."""
        return self._running

    @property
    def current_etag(self) -> str:
        """Current ETag for status long-polling."""
        return self._current_etag

    @current_etag.setter
    def current_etag(self, value: str) -> None:
        """Set the current ETag, notifying long-poll waiters."""
        self._current_etag = value
        self._status_event.set()
        with self._status_condition:
            self._status_condition.notify_all()

    def start(self) -> None:
        """Start the HTTP server in a background thread."""
        if self._running:
            return

        if self._server_factory:
            self._server = self._server_factory(
                (self.host, self.port), BluOSHTTPHandler
            )
        else:
            self._server = HTTPServer(
                (self.host, self.port), BluOSHTTPHandler
            )

        # Attach shared state to the server instance
        self._server.get_status = self._get_status  # type: ignore[attr-defined]
        self._server.player_name = self.player_name  # type: ignore[attr-defined]
        self._server.mac_address = self.mac_address  # type: ignore[attr-defined]
        self._server.on_command = self._on_command  # type: ignore[attr-defined]
        self._server.status_event = self._status_event  # type: ignore[attr-defined]
        self._server.status_condition = self._status_condition  # type: ignore[attr-defined]
        self._server.current_etag = self._current_etag  # type: ignore[attr-defined]

        self._running = True
        self._thread = threading.Thread(
            target=self._server.serve_forever, daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        """Stop the HTTP server."""
        self._running = False
        if self._server:
            self._server.shutdown()
            self._server = None
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None
        # Wake up any long-poll waiters
        self._status_event.set()
        with self._status_condition:
            self._status_condition.notify_all()

    def notify_status_change(
        self,
        new_etag: Optional[str] = None,
        status: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Notify that status has changed, waking long-poll waiters.

        Generates a new ETag (from the status dict if provided, or from
        the explicit new_etag, or from a timestamp), stores the current
        status, and wakes all blocked long-poll requests via the
        threading.Condition.

        Args:
            new_etag: New ETag value. If None, generates from status or timestamp.
            status: Optional new status dict; used for ETag generation.
        """
        if status is not None:
            self._current_status = status
            if new_etag is None:
                new_etag = _generate_etag(status)

        self._current_etag = new_etag or str(int(time.time()))

        if self._server:
            self._server.current_etag = self._current_etag  # type: ignore[attr-defined]

        # Wake long-poll waiters via Condition
        with self._status_condition:
            self._status_condition.notify_all()

        # Also set the legacy Event for backward compatibility
        self._status_event.set()
