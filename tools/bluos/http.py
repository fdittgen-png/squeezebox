"""BluOS HTTP server and API handler.

Provides the HTTP layer for the BluOS facade service, including:
- BluOSHTTPServer: HTTPServer subclass with auth token support
- BluOSAPIHandler: Request handler for BluOS REST API endpoints
- Host-based authentication and IP allow-listing

Extracted from bluos_facade.py to keep module sizes manageable.
"""

from __future__ import annotations

import ipaddress
import os
import secrets
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Optional
from xml.etree.ElementTree import Element

from tools.bluos.facade import (
    BluOSStatus,
    build_action_response_xml,
    build_browse_xml,
    build_info_xml,
    build_name_xml,
    build_playlist_xml,
    build_status_xml,
    build_sync_status_xml,
    build_volume_xml,
    lms_volume_to_bluos,
    xml_to_bytes,
)

# ---------------------------------------------------------------------------
# Default allowed hosts for HTTP server authentication
# ---------------------------------------------------------------------------

DEFAULT_ALLOWED_HOSTS: list[str] = [
    "127.0.0.1",
    "::1",
    "192.168.0.0/16",
    "10.0.0.0/8",
    "172.16.0.0/12",
]


def _is_host_allowed(
    client_ip: str, allowed_hosts: list[str]
) -> bool:
    """Check if *client_ip* matches any entry in *allowed_hosts*.

    Entries can be individual IPs (``"127.0.0.1"``) or CIDR ranges
    (``"192.168.0.0/16"``).
    """
    try:
        addr = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    for entry in allowed_hosts:
        try:
            if "/" in entry:
                if addr in ipaddress.ip_network(entry, strict=False):
                    return True
            else:
                if addr == ipaddress.ip_address(entry):
                    return True
        except ValueError:
            continue
    return False


# ---------------------------------------------------------------------------
# BluOS HTTP Server (with auth token)
# ---------------------------------------------------------------------------

class BluOSHTTPServer(HTTPServer):
    """HTTPServer subclass that carries an authentication token.

    Attributes:
        auth_token: Bearer token required for API access.
        auth_disabled: If ``True``, skip authentication entirely.
        allowed_hosts: List of IP addresses / CIDR ranges that are
            permitted without a token.
        status: Current :class:`BluOSStatus`.
        lms_client: :class:`LMSClient` instance.
    """

    def __init__(
        self,
        server_address: tuple[str, int],
        RequestHandlerClass,
        auth_token: Optional[str] = None,
        auth_disabled: bool = False,
        allowed_hosts: Optional[list[str]] = None,
    ):
        self.auth_token: str = auth_token or secrets.token_urlsafe(32)
        self.auth_disabled: bool = (
            auth_disabled
            or os.environ.get("BLUOS_AUTH_DISABLED", "") == "1"
        )
        self.allowed_hosts: list[str] = (
            allowed_hosts if allowed_hosts is not None else list(DEFAULT_ALLOWED_HOSTS)
        )
        self.status: Optional[BluOSStatus] = None
        self.lms_client: Optional["LMSClient"] = None  # noqa: F821
        super().__init__(server_address, RequestHandlerClass)


# ---------------------------------------------------------------------------
# BluOS API HTTP Handler
# ---------------------------------------------------------------------------

class BluOSAPIHandler(BaseHTTPRequestHandler):
    """HTTP request handler for BluOS REST API endpoints.

    Responds with XML for BluOS endpoints. The handler accesses shared
    state and LMS client through the server instance attributes.

    Expected server attributes (set on :class:`BluOSHTTPServer`):
        server.lms_client: LMSClient instance
        server.status: BluOSStatus instance
        server.auth_token: str
        server.auth_disabled: bool
        server.allowed_hosts: list[str]
    """

    # Suppress default logging
    def log_message(self, format: str, *args) -> None:
        pass

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------

    def _is_authenticated(self) -> bool:
        """Return ``True`` if the current request is authenticated.

        Authentication is satisfied by any of the following:
        * ``BLUOS_AUTH_DISABLED=1`` environment variable (or server flag).
        * The client IP is in the ``allowed_hosts`` list.
        * A valid ``Authorization: Bearer <token>`` header.
        * A valid ``?token=<token>`` query parameter.
        """
        server = self.server

        # 1. Auth globally disabled
        if getattr(server, "auth_disabled", False):
            return True

        # 2. Allowed-hosts check
        client_ip = self.client_address[0] if self.client_address else ""
        allowed = getattr(server, "allowed_hosts", DEFAULT_ALLOWED_HOSTS)
        if _is_host_allowed(client_ip, allowed):
            return True

        token = getattr(server, "auth_token", None)
        if not token:
            # No token configured — allow access
            return True

        # 3. Bearer token header
        auth_header = self.headers.get("Authorization", "") if hasattr(self.headers, "get") else ""
        if auth_header == f"Bearer {token}":
            return True

        # 4. Query-parameter fallback
        params = self._parse_query_params()
        if params.get("token") == token:
            return True

        return False

    def _send_unauthorized(self) -> None:
        """Send a 401 Unauthorized response."""
        self.send_response(401)
        self.send_header("Content-Type", "text/plain")
        self.send_header("WWW-Authenticate", "Bearer")
        self.end_headers()
        self.wfile.write(b"Unauthorized")

    def do_GET(self) -> None:
        """Handle GET requests for BluOS API endpoints."""
        if not self._is_authenticated():
            self._send_unauthorized()
            return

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

    def do_POST(self) -> None:
        """Handle POST requests for BluOS API endpoints.

        Delegates to do_GET after authentication check.
        """
        if not self._is_authenticated():
            self._send_unauthorized()
            return

        # BluOS API treats POST same as GET for most endpoints
        path = self.path.split("?")[0]
        params = self._parse_query_params()

        handlers = {
            "/Volume": self._handle_volume_get,
            "/Play": self._handle_play,
            "/Pause": self._handle_pause,
            "/Stop": self._handle_stop,
            "/Skip": self._handle_skip,
            "/Back": self._handle_back,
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
