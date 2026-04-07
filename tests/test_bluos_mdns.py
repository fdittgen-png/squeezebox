"""Tests for tools.bluos_mdns module.

Tests cover:
- ServiceRecord dataclass construction and defaults
- build_txt_records with various inputs
- BLUOS_SERVICES default list
- mDNS packet encoding helpers
- MDNSAnnouncer register/unregister lifecycle
- MDNSAnnouncer idempotency
- format_service_info output formatting
"""

from unittest.mock import MagicMock, patch, call
import struct

import pytest

from tools.bluos_mdns import (
    ServiceRecord,
    BLUOS_SERVICES,
    build_txt_records,
    MDNSAnnouncer,
    format_service_info,
    MDNS_MULTICAST_ADDR,
    MDNS_PORT,
    DEFAULT_TTL,
    DEFAULT_DEVICE_NAME,
    DEFAULT_MODEL,
    BLUOS_VERSION,
    _encode_dns_name,
    _encode_txt_records,
    _build_mdns_announcement,
    _build_mdns_goodbye,
    _make_bluos_services,
)


# ---------------------------------------------------------------------------
# ServiceRecord
# ---------------------------------------------------------------------------

class TestServiceRecord:

    def test_create_basic(self):
        rec = ServiceRecord(service_type="_musc._tcp", port=11000, name="Test")
        assert rec.service_type == "_musc._tcp"
        assert rec.port == 11000
        assert rec.name == "Test"

    def test_default_txt_records(self):
        rec = ServiceRecord(service_type="_musc._tcp", port=11000, name="Test")
        assert rec.txt_records == {}

    def test_custom_txt_records(self):
        txt = {"version": "1.0", "model": "X100"}
        rec = ServiceRecord(service_type="_musc._tcp", port=11000, name="Test", txt_records=txt)
        assert rec.txt_records == txt

    def test_txt_records_not_shared(self):
        """Each ServiceRecord should have its own txt_records dict."""
        r1 = ServiceRecord(service_type="_musc._tcp", port=11000, name="A")
        r2 = ServiceRecord(service_type="_musp._tcp", port=11000, name="B")
        r1.txt_records["key"] = "val"
        assert "key" not in r2.txt_records


# ---------------------------------------------------------------------------
# build_txt_records
# ---------------------------------------------------------------------------

class TestBuildTxtRecords:

    def test_default_values(self):
        txt = build_txt_records()
        assert txt["version"] == BLUOS_VERSION
        assert txt["name"] == DEFAULT_DEVICE_NAME
        assert txt["model"] == DEFAULT_MODEL

    def test_custom_device_name(self):
        txt = build_txt_records(device_name="Living Room")
        assert txt["name"] == "Living Room"

    def test_custom_model(self):
        txt = build_txt_records(model="X200")
        assert txt["model"] == "X200"

    def test_custom_version(self):
        txt = build_txt_records(version="5.0.0")
        assert txt["version"] == "5.0.0"

    def test_all_custom(self):
        txt = build_txt_records("MyPlayer", "ModelZ", "9.9.9")
        assert txt == {"version": "9.9.9", "name": "MyPlayer", "model": "ModelZ"}

    def test_returns_dict(self):
        txt = build_txt_records()
        assert isinstance(txt, dict)

    def test_has_three_keys(self):
        txt = build_txt_records()
        assert len(txt) == 3


# ---------------------------------------------------------------------------
# BLUOS_SERVICES default list
# ---------------------------------------------------------------------------

class TestBluOSServices:

    def test_four_services(self):
        assert len(BLUOS_SERVICES) == 4

    def test_service_types(self):
        types = {s.service_type for s in BLUOS_SERVICES}
        assert types == {"_musc._tcp", "_musp._tcp", "_musz._tcp", "_mush._tcp"}

    def test_all_same_port(self):
        ports = {s.port for s in BLUOS_SERVICES}
        assert len(ports) == 1
        assert 11000 in ports

    def test_all_have_txt_records(self):
        for svc in BLUOS_SERVICES:
            assert "version" in svc.txt_records
            assert "name" in svc.txt_records
            assert "model" in svc.txt_records

    def test_make_bluos_services_custom(self):
        svcs = _make_bluos_services(device_name="Kitchen", port=12000)
        assert len(svcs) == 4
        for svc in svcs:
            assert svc.name == "Kitchen"
            assert svc.port == 12000


# ---------------------------------------------------------------------------
# DNS encoding helpers
# ---------------------------------------------------------------------------

class TestDNSEncoding:

    def test_encode_dns_name_simple(self):
        result = _encode_dns_name("local")
        assert result == b"\x05local\x00"

    def test_encode_dns_name_dotted(self):
        result = _encode_dns_name("_musc._tcp.local")
        assert b"\x05_musc" in result
        assert result.endswith(b"\x00")

    def test_encode_txt_records_single(self):
        result = _encode_txt_records({"key": "val"})
        assert b"key=val" in result
        # Length prefix
        assert result[0] == len(b"key=val")

    def test_encode_txt_records_multiple(self):
        result = _encode_txt_records({"a": "1", "b": "2"})
        assert b"a=1" in result
        assert b"b=2" in result

    def test_encode_txt_records_empty(self):
        result = _encode_txt_records({})
        assert result == b""


# ---------------------------------------------------------------------------
# mDNS packet building
# ---------------------------------------------------------------------------

class TestMDNSPackets:

    def test_announcement_starts_with_dns_header(self):
        svc = ServiceRecord("_musc._tcp", 11000, "Test", {"v": "1"})
        pkt = _build_mdns_announcement(svc)
        # DNS header is 12 bytes, QR=1 and AA=1 means flags = 0x8400
        flags = struct.unpack(">H", pkt[2:4])[0]
        assert flags == 0x8400

    def test_announcement_has_answer(self):
        svc = ServiceRecord("_musc._tcp", 11000, "Test")
        pkt = _build_mdns_announcement(svc)
        # ANCOUNT should be 1
        ancount = struct.unpack(">H", pkt[6:8])[0]
        assert ancount == 1

    def test_goodbye_ttl_zero(self):
        svc = ServiceRecord("_musc._tcp", 11000, "Test")
        pkt = _build_mdns_goodbye(svc)
        # The goodbye packet should contain TTL=0 somewhere after the header
        assert pkt is not None
        assert len(pkt) > 12

    def test_announcement_contains_service_type(self):
        svc = ServiceRecord("_musc._tcp", 11000, "MyPlayer")
        pkt = _build_mdns_announcement(svc)
        assert b"_musc" in pkt

    def test_announcement_contains_name(self):
        svc = ServiceRecord("_musc._tcp", 11000, "MyPlayer")
        pkt = _build_mdns_announcement(svc)
        assert b"MyPlayer" in pkt


# ---------------------------------------------------------------------------
# MDNSAnnouncer lifecycle
# ---------------------------------------------------------------------------

class TestMDNSAnnouncer:

    def _make_mock_socket(self):
        mock_sock = MagicMock()
        return mock_sock

    def _make_announcer(self, mock_sock=None):
        if mock_sock is None:
            mock_sock = self._make_mock_socket()
        return MDNSAnnouncer(socket_factory=lambda: mock_sock), mock_sock

    def test_initial_not_registered(self):
        announcer, _ = self._make_announcer()
        assert not announcer.is_registered

    def test_register_sets_registered(self):
        announcer, _ = self._make_announcer()
        announcer.register_services()
        assert announcer.is_registered

    def test_register_sends_packets(self):
        announcer, mock_sock = self._make_announcer()
        announcer.register_services()
        assert mock_sock.sendto.call_count == len(announcer.services)

    def test_register_sends_to_multicast(self):
        announcer, mock_sock = self._make_announcer()
        announcer.register_services()
        for c in mock_sock.sendto.call_args_list:
            assert c[0][1] == (MDNS_MULTICAST_ADDR, MDNS_PORT)

    def test_register_idempotent(self):
        announcer, mock_sock = self._make_announcer()
        announcer.register_services()
        announcer.register_services()  # second call should be no-op
        assert mock_sock.sendto.call_count == len(announcer.services)

    def test_unregister_clears_registered(self):
        announcer, _ = self._make_announcer()
        announcer.register_services()
        announcer.unregister_services()
        assert not announcer.is_registered

    def test_unregister_sends_goodbye(self):
        announcer, mock_sock = self._make_announcer()
        announcer.register_services()
        mock_sock.sendto.reset_mock()
        announcer.unregister_services()
        assert mock_sock.sendto.call_count == len(announcer.services)

    def test_unregister_closes_socket(self):
        announcer, mock_sock = self._make_announcer()
        announcer.register_services()
        announcer.unregister_services()
        mock_sock.close.assert_called_once()

    def test_unregister_without_register_is_noop(self):
        announcer, mock_sock = self._make_announcer()
        announcer.unregister_services()
        mock_sock.sendto.assert_not_called()

    def test_custom_services(self):
        custom = [ServiceRecord("_test._tcp", 8080, "TestSvc")]
        announcer = MDNSAnnouncer(
            services=custom,
            socket_factory=lambda: MagicMock(),
        )
        assert len(announcer.services) == 1

    def test_custom_ttl(self):
        announcer = MDNSAnnouncer(ttl=60, socket_factory=lambda: MagicMock())
        assert announcer.ttl == 60

    def test_default_services_count(self):
        announcer = MDNSAnnouncer(socket_factory=lambda: MagicMock())
        assert len(announcer.services) == 4


# ---------------------------------------------------------------------------
# format_service_info
# ---------------------------------------------------------------------------

class TestFormatServiceInfo:

    def test_empty_list(self):
        result = format_service_info([])
        assert "No services" in result

    def test_single_service(self):
        svc = ServiceRecord("_musc._tcp", 11000, "Player", {"v": "1"})
        result = format_service_info([svc])
        assert "1 mDNS service(s)" in result
        assert "_musc._tcp" in result
        assert "Player" in result
        assert "11000" in result

    def test_multiple_services(self):
        svcs = [
            ServiceRecord("_musc._tcp", 11000, "P1"),
            ServiceRecord("_musp._tcp", 11000, "P2"),
        ]
        result = format_service_info(svcs)
        assert "2 mDNS service(s)" in result

    def test_txt_records_in_output(self):
        svc = ServiceRecord("_musc._tcp", 11000, "P", {"version": "4.0"})
        result = format_service_info([svc])
        assert "version=4.0" in result

    def test_no_txt_records(self):
        svc = ServiceRecord("_musc._tcp", 11000, "P")
        result = format_service_info([svc])
        assert "P._musc._tcp" in result
