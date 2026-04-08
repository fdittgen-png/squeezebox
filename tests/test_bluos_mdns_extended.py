"""Extended tests for tools.bluos_mdns module.

Tests cover:
- Multicast socket creation and group join (mock socket)
- Announcement packet sent on register
- Goodbye packet sent on unregister
- Re-announcement thread starts/stops
- Multi-interface IP detection (mock getaddrinfo)
- Lifecycle: register -> is_registered=True -> unregister -> is_registered=False
- Socket factory injection for testing
- _build_goodbye_packet instance method
- get_local_addresses utility
"""

import socket
import struct
import threading
import time
from unittest.mock import MagicMock, patch, call

import pytest

from tools.bluos_mdns import (
    ServiceRecord,
    BLUOS_SERVICES,
    MDNSAnnouncer,
    MDNS_MULTICAST_ADDR,
    MDNS_PORT,
    DEFAULT_TTL,
    _build_mdns_announcement,
    _build_mdns_goodbye,
    get_local_addresses,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_mock_socket():
    """Create a mock socket for testing."""
    return MagicMock()


def _make_announcer(mock_sock=None, services=None, ttl=DEFAULT_TTL):
    """Create an MDNSAnnouncer with a mock socket factory."""
    if mock_sock is None:
        mock_sock = _make_mock_socket()
    announcer = MDNSAnnouncer(
        services=services,
        ttl=ttl,
        socket_factory=lambda: mock_sock,
    )
    return announcer, mock_sock


# ---------------------------------------------------------------------------
# Multicast socket creation
# ---------------------------------------------------------------------------

class TestMulticastSocketCreation:

    def test_socket_created_on_register(self):
        factory = MagicMock(return_value=MagicMock())
        announcer = MDNSAnnouncer(socket_factory=factory)
        announcer.register_services()
        factory.assert_called_once()
        announcer.unregister_services()

    def test_socket_factory_injection(self):
        mock_sock = _make_mock_socket()
        factory = MagicMock(return_value=mock_sock)
        announcer = MDNSAnnouncer(socket_factory=factory)
        announcer.register_services()
        assert announcer._socket is mock_sock
        announcer.unregister_services()

    def test_default_socket_factory_creates_udp(self):
        """Test that the default factory creates a proper UDP socket."""
        with patch("tools.bluos_mdns.socket.socket") as mock_cls:
            mock_instance = MagicMock()
            mock_cls.return_value = mock_instance
            sock = MDNSAnnouncer._default_socket_factory()
            mock_cls.assert_called_once_with(
                socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP
            )

    def test_default_socket_factory_sets_multicast_ttl(self):
        with patch("tools.bluos_mdns.socket.socket") as mock_cls:
            mock_instance = MagicMock()
            mock_cls.return_value = mock_instance
            MDNSAnnouncer._default_socket_factory()
            calls = mock_instance.setsockopt.call_args_list
            ttl_call = [
                c for c in calls
                if c[0][1] == socket.IP_MULTICAST_TTL
            ]
            assert len(ttl_call) == 1
            assert ttl_call[0][0][2] == 2

    def test_default_socket_factory_joins_multicast_group(self):
        with patch("tools.bluos_mdns.socket.socket") as mock_cls:
            mock_instance = MagicMock()
            mock_cls.return_value = mock_instance
            MDNSAnnouncer._default_socket_factory()
            calls = mock_instance.setsockopt.call_args_list
            membership_call = [
                c for c in calls
                if c[0][1] == socket.IP_ADD_MEMBERSHIP
            ]
            assert len(membership_call) == 1

    def test_socket_not_created_when_already_registered(self):
        factory = MagicMock(return_value=MagicMock())
        announcer = MDNSAnnouncer(socket_factory=factory)
        announcer.register_services()
        announcer.register_services()  # should be no-op
        factory.assert_called_once()
        announcer.unregister_services()


# ---------------------------------------------------------------------------
# Announcement packets
# ---------------------------------------------------------------------------

class TestAnnouncementPackets:

    def test_announcement_sent_for_each_service(self):
        announcer, mock_sock = _make_announcer()
        announcer.register_services()
        assert mock_sock.sendto.call_count == len(announcer.services)
        announcer.unregister_services()

    def test_announcement_sent_to_multicast_addr(self):
        announcer, mock_sock = _make_announcer()
        announcer.register_services()
        for c in mock_sock.sendto.call_args_list:
            assert c[0][1] == (MDNS_MULTICAST_ADDR, MDNS_PORT)
        announcer.unregister_services()

    def test_announcement_packet_is_bytes(self):
        announcer, mock_sock = _make_announcer()
        announcer.register_services()
        for c in mock_sock.sendto.call_args_list:
            assert isinstance(c[0][0], bytes)
        announcer.unregister_services()

    def test_announcement_uses_configured_ttl(self):
        svc = ServiceRecord("_test._tcp", 8080, "Test")
        announcer, mock_sock = _make_announcer(services=[svc], ttl=300)
        announcer.register_services()
        packet = mock_sock.sendto.call_args_list[0][0][0]
        expected = _build_mdns_announcement(svc, ttl=300)
        assert packet == expected
        announcer.unregister_services()


# ---------------------------------------------------------------------------
# Goodbye packets
# ---------------------------------------------------------------------------

class TestGoodbyePackets:

    def test_goodbye_sent_on_unregister(self):
        announcer, mock_sock = _make_announcer()
        announcer.register_services()
        mock_sock.sendto.reset_mock()
        announcer.unregister_services()
        assert mock_sock.sendto.call_count == len(announcer.services)

    def test_goodbye_sent_to_multicast_addr(self):
        announcer, mock_sock = _make_announcer()
        announcer.register_services()
        mock_sock.sendto.reset_mock()
        announcer.unregister_services()
        for c in mock_sock.sendto.call_args_list:
            assert c[0][1] == (MDNS_MULTICAST_ADDR, MDNS_PORT)

    def test_goodbye_packet_has_ttl_zero(self):
        svc = ServiceRecord("_test._tcp", 8080, "Test")
        announcer, mock_sock = _make_announcer(services=[svc])
        announcer.register_services()
        mock_sock.sendto.reset_mock()
        announcer.unregister_services()
        packet = mock_sock.sendto.call_args_list[0][0][0]
        expected = _build_mdns_goodbye(svc)
        assert packet == expected

    def test_build_goodbye_packet_method(self):
        svc = ServiceRecord("_test._tcp", 8080, "Test")
        announcer, _ = _make_announcer(services=[svc])
        pkt = announcer._build_goodbye_packet(svc)
        expected = _build_mdns_announcement(svc, ttl=0)
        assert pkt == expected

    def test_no_goodbye_without_register(self):
        announcer, mock_sock = _make_announcer()
        announcer.unregister_services()
        mock_sock.sendto.assert_not_called()

    def test_socket_closed_on_unregister(self):
        announcer, mock_sock = _make_announcer()
        announcer.register_services()
        announcer.unregister_services()
        mock_sock.close.assert_called_once()

    def test_socket_none_after_unregister(self):
        announcer, mock_sock = _make_announcer()
        announcer.register_services()
        announcer.unregister_services()
        assert announcer._socket is None


# ---------------------------------------------------------------------------
# Re-announcement thread
# ---------------------------------------------------------------------------

class TestReannounceThread:

    def test_reannounce_thread_starts_on_register(self):
        announcer, _ = _make_announcer()
        announcer.register_services()
        assert announcer._reannounce_thread is not None
        assert announcer._reannounce_thread.is_alive()
        announcer.unregister_services()

    def test_reannounce_thread_stops_on_unregister(self):
        announcer, _ = _make_announcer()
        announcer.register_services()
        announcer.unregister_services()
        assert announcer._reannounce_thread is None

    def test_reannounce_thread_is_daemon(self):
        announcer, _ = _make_announcer()
        announcer.register_services()
        assert announcer._reannounce_thread.daemon is True
        announcer.unregister_services()

    def test_reannounce_sends_packets(self):
        """Force the reannounce loop to fire by using a very short interval."""
        announcer, mock_sock = _make_announcer()
        announcer.REANNOUNCE_INTERVAL = 0.05  # 50ms for test
        announcer.register_services()
        initial_count = mock_sock.sendto.call_count
        time.sleep(0.15)  # Wait for at least one re-announcement
        assert mock_sock.sendto.call_count > initial_count
        announcer.unregister_services()

    def test_reannounce_stops_when_stop_event_set(self):
        announcer, mock_sock = _make_announcer()
        announcer.REANNOUNCE_INTERVAL = 0.05
        announcer.register_services()
        announcer._stop_event.set()
        time.sleep(0.15)
        count_after_stop = mock_sock.sendto.call_count
        time.sleep(0.15)
        # Should not have sent more packets
        assert mock_sock.sendto.call_count == count_after_stop
        announcer._reannounce_thread = None
        announcer._registered = False


# ---------------------------------------------------------------------------
# Multi-interface IP detection
# ---------------------------------------------------------------------------

class TestGetLocalAddresses:

    def test_returns_list(self):
        result = get_local_addresses()
        assert isinstance(result, list)
        assert len(result) >= 1

    def test_returns_strings(self):
        result = get_local_addresses()
        for addr in result:
            assert isinstance(addr, str)

    @patch("tools.bluos_mdns.socket.getaddrinfo")
    @patch("tools.bluos_mdns.socket.gethostname", return_value="testhost")
    def test_multiple_interfaces(self, mock_hostname, mock_getaddrinfo):
        mock_getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_DGRAM, 0, "", ("192.168.1.10", 0)),
            (socket.AF_INET, socket.SOCK_DGRAM, 0, "", ("10.0.0.5", 0)),
            (socket.AF_INET, socket.SOCK_DGRAM, 0, "", ("192.168.1.10", 0)),  # dup
        ]
        result = get_local_addresses()
        assert "192.168.1.10" in result
        assert "10.0.0.5" in result
        assert len(result) == 2  # deduplication

    @patch("tools.bluos_mdns.socket.getaddrinfo")
    @patch("tools.bluos_mdns.socket.gethostname", return_value="testhost")
    def test_empty_result_falls_back(self, mock_hostname, mock_getaddrinfo):
        mock_getaddrinfo.return_value = []
        result = get_local_addresses()
        assert result == ["127.0.0.1"]

    @patch("tools.bluos_mdns.socket.gethostname", side_effect=OSError("fail"))
    def test_oserror_falls_back(self, mock_hostname):
        result = get_local_addresses()
        assert result == ["127.0.0.1"]


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------

class TestLifecycle:

    def test_full_lifecycle(self):
        announcer, mock_sock = _make_announcer()
        assert not announcer.is_registered
        announcer.register_services()
        assert announcer.is_registered
        announcer.unregister_services()
        assert not announcer.is_registered

    def test_double_unregister_safe(self):
        announcer, _ = _make_announcer()
        announcer.register_services()
        announcer.unregister_services()
        announcer.unregister_services()  # should not raise
        assert not announcer.is_registered

    def test_register_unregister_register(self):
        mock_sock1 = _make_mock_socket()
        mock_sock2 = _make_mock_socket()
        socks = iter([mock_sock1, mock_sock2])
        announcer = MDNSAnnouncer(socket_factory=lambda: next(socks))
        announcer.register_services()
        announcer.unregister_services()
        announcer.register_services()
        assert announcer.is_registered
        announcer.unregister_services()

    def test_leave_multicast_group_on_unregister(self):
        announcer, mock_sock = _make_announcer()
        announcer.register_services()
        announcer.unregister_services()
        drop_calls = [
            c for c in mock_sock.setsockopt.call_args_list
            if len(c[0]) >= 2 and c[0][1] == socket.IP_DROP_MEMBERSHIP
        ]
        assert len(drop_calls) == 1
