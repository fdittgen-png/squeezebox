"""End-to-end tests for the BluOS facade HTTP and LSDP services.

These tests start real HTTP and UDP servers on random localhost ports,
so they do not require Docker or external services.  They exercise the
full request-response path through the BluOS API handler and LSDP
responder.

Run:

    python -m pytest tests/integration/test_bluos_e2e.py -v -m integration
"""

from __future__ import annotations

import socket
import struct
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import HTTPServer

import pytest

from tools.bluos_facade import (
    BluOSAPIHandler,
    BluOSStatus,
    LSDP_MAGIC,
    LSDP_TYPE_QUERY,
    LSDP_VERSION,
    LSDPResponder,
    PlayState,
    build_lsdp_response,
    parse_lsdp_packet,
    xml_to_bytes,
)


pytestmark = pytest.mark.integration


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _find_free_port() -> int:
    """Return an available TCP port on localhost."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _find_free_udp_port() -> int:
    """Return an available UDP port on localhost."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _build_lsdp_query() -> bytes:
    """Build a minimal LSDP query packet."""
    pkt = bytearray()
    pkt.extend(LSDP_MAGIC)
    pkt.append(LSDP_VERSION)
    pkt.append(LSDP_TYPE_QUERY)
    pkt.extend(struct.pack(">H", 0))
    pkt.extend(b"\x00")  # model (empty)
    pkt.extend(b"\x00")  # name (empty)
    return bytes(pkt)


def _http_get(port: int, path: str, timeout: float = 5.0) -> tuple[int, bytes]:
    """Send an HTTP GET to localhost:*port**path* and return (status, body)."""
    url = f"http://127.0.0.1:{port}{path}"
    req = urllib.request.Request(url)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def bluos_server():
    """Start a BluOS HTTP server on a random port and yield its port number.

    The server is shut down after the test.
    """
    port = _find_free_port()
    server = HTTPServer(("127.0.0.1", port), BluOSAPIHandler)
    # Attach a default status so the handler can read it
    server.status = BluOSStatus(  # type: ignore[attr-defined]
        state=PlayState.STOP,
        title="Test Track",
        artist="Test Artist",
        album="Test Album",
        volume=42,
        player_name="Integration Test Player",
        mac_address="aa:bb:cc:dd:ee:ff",
    )

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    yield port

    server.shutdown()


@pytest.fixture()
def lsdp_udp_port():
    """Return a free UDP port for LSDP testing."""
    return _find_free_udp_port()


# ---------------------------------------------------------------------------
# HTTP server tests
# ---------------------------------------------------------------------------


class TestBluOSHTTPServer:
    """Test the BluOS HTTP API handler running on a real port."""

    def test_server_starts_and_accepts_connections(self, bluos_server):
        """The HTTP server should accept TCP connections."""
        with socket.create_connection(("127.0.0.1", bluos_server), timeout=3):
            pass  # connection succeeded

    def test_status_returns_valid_xml(self, bluos_server):
        """GET /Status should return well-formed XML with expected tags."""
        status_code, body = _http_get(bluos_server, "/Status")
        assert status_code == 200

        root = ET.fromstring(body)
        assert root.tag == "status"
        # Check expected child elements
        state_elem = root.find("state")
        assert state_elem is not None
        assert state_elem.text in ("play", "pause", "stop", "stream")

        title_elem = root.find("title1")
        assert title_elem is not None
        assert title_elem.text == "Test Track"

    def test_play_endpoint(self, bluos_server):
        """GET /Play should return XML with state=play."""
        status_code, body = _http_get(bluos_server, "/Play")
        assert status_code == 200
        root = ET.fromstring(body)
        assert root.tag == "state"
        assert root.text == "play"

    def test_pause_endpoint(self, bluos_server):
        """GET /Pause should return XML with state=pause."""
        status_code, body = _http_get(bluos_server, "/Pause")
        assert status_code == 200
        root = ET.fromstring(body)
        assert root.text == "pause"

    def test_volume_endpoint(self, bluos_server):
        """GET /Volume should return volume XML."""
        status_code, body = _http_get(bluos_server, "/Volume")
        assert status_code == 200
        root = ET.fromstring(body)
        assert root.tag == "volume"
        assert root.text == "42"

    def test_volume_set_level(self, bluos_server):
        """GET /Volume?level=80 should accept the level parameter."""
        status_code, body = _http_get(bluos_server, "/Volume?level=80")
        assert status_code == 200
        root = ET.fromstring(body)
        assert root.tag == "volume"
        assert root.text == "80"

    def test_info_endpoint(self, bluos_server):
        """GET /Info should return player info XML."""
        status_code, body = _http_get(bluos_server, "/Info")
        assert status_code == 200
        root = ET.fromstring(body)
        name_elem = root.find("name")
        assert name_elem is not None
        assert name_elem.text == "Integration Test Player"

    def test_unknown_endpoint_returns_404(self, bluos_server):
        """GET /NonExistent should return 404."""
        status_code, _body = _http_get(bluos_server, "/NonExistent")
        assert status_code == 404


# ---------------------------------------------------------------------------
# LSDP discovery tests
# ---------------------------------------------------------------------------


class TestLSDPDiscovery:
    """Test the LSDP UDP responder with real sockets."""

    def test_lsdp_query_response(self, lsdp_udp_port):
        """Send an LSDP query and verify the response packet."""
        # Start an LSDP responder on the test port using a custom socket
        # factory that binds to the chosen port.
        test_port = lsdp_udp_port

        def _socket_factory():
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            return sock

        responder = LSDPResponder(
            player_name="TestPlayer",
            model="TestModel",
            api_port=11000,
            socket_factory=_socket_factory,
        )
        # Monkey-patch the bind port via start -- we need to bind to our port
        # The LSDPResponder.start() binds to LSDP_PORT, so instead we
        # manually set up the responder.
        sock = _socket_factory()
        sock.bind(("127.0.0.1", test_port))
        sock.settimeout(1.0)
        responder._socket = sock
        responder._running = True
        listen_thread = threading.Thread(
            target=responder._listen_loop, daemon=True
        )
        listen_thread.start()

        try:
            # Send query
            query = _build_lsdp_query()
            client_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            client_sock.settimeout(3.0)
            client_sock.sendto(query, ("127.0.0.1", test_port))

            # Receive response
            data, _addr = client_sock.recvfrom(1024)
            client_sock.close()

            parsed = parse_lsdp_packet(data)
            assert parsed is not None
            assert parsed["name"] == "TestPlayer"
            assert parsed["model"] == "TestModel"
            assert parsed["port"] == 11000
            assert parsed["type"] == 1  # response
        finally:
            responder.stop()

    def test_lsdp_ignores_non_query(self, lsdp_udp_port):
        """The responder should ignore non-query LSDP packets."""
        test_port = lsdp_udp_port
        # Build a response packet (type=1) and send it to the responder
        response_pkt = build_lsdp_response("Ignore", "Model", 11000)

        def _socket_factory():
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            return sock

        responder = LSDPResponder(
            player_name="TestPlayer",
            socket_factory=_socket_factory,
        )
        sock = _socket_factory()
        sock.bind(("127.0.0.1", test_port))
        sock.settimeout(1.0)
        responder._socket = sock
        responder._running = True
        listen_thread = threading.Thread(
            target=responder._listen_loop, daemon=True
        )
        listen_thread.start()

        try:
            client_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            client_sock.settimeout(2.0)
            client_sock.sendto(response_pkt, ("127.0.0.1", test_port))

            # Should NOT receive a reply
            with pytest.raises(socket.timeout):
                client_sock.recvfrom(1024)
            client_sock.close()
        finally:
            responder.stop()


# ---------------------------------------------------------------------------
# Long-polling test
# ---------------------------------------------------------------------------


class TestLongPolling:
    """Test long-polling behaviour of /Status?timeout=N."""

    def test_status_returns_immediately_without_timeout(self, bluos_server):
        """Without timeout param, /Status should respond quickly."""
        start = time.monotonic()
        status_code, _body = _http_get(bluos_server, "/Status")
        elapsed = time.monotonic() - start
        assert status_code == 200
        assert elapsed < 2.0

    def test_status_with_timeout_param(self, bluos_server):
        """With timeout=1, /Status should still respond (no state change
        to wait for in our test server, so it returns immediately)."""
        status_code, body = _http_get(
            bluos_server, "/Status?timeout=1&etag=old"
        )
        assert status_code == 200
        root = ET.fromstring(body)
        assert root.tag == "status"


# ---------------------------------------------------------------------------
# Concurrent request tests
# ---------------------------------------------------------------------------


class TestConcurrentRequests:
    """Verify the server handles concurrent requests correctly."""

    def test_parallel_status_requests(self, bluos_server):
        """Multiple /Status requests in parallel should all succeed."""
        num_requests = 10
        results = []

        with ThreadPoolExecutor(max_workers=num_requests) as executor:
            futures = [
                executor.submit(_http_get, bluos_server, "/Status")
                for _ in range(num_requests)
            ]
            for future in as_completed(futures):
                results.append(future.result())

        assert len(results) == num_requests
        for status_code, body in results:
            assert status_code == 200
            root = ET.fromstring(body)
            assert root.tag == "status"

    def test_mixed_endpoint_requests(self, bluos_server):
        """Different endpoints hit concurrently should all succeed."""
        endpoints = ["/Status", "/Play", "/Pause", "/Volume", "/Info"]

        with ThreadPoolExecutor(max_workers=len(endpoints)) as executor:
            futures = {
                executor.submit(_http_get, bluos_server, ep): ep
                for ep in endpoints
            }
            for future in as_completed(futures):
                status_code, body = future.result()
                assert status_code == 200
                # Should all return valid XML
                ET.fromstring(body)

    def test_rapid_sequential_requests(self, bluos_server):
        """Many rapid sequential requests should not crash the server."""
        for _ in range(50):
            status_code, _body = _http_get(bluos_server, "/Status")
            assert status_code == 200
