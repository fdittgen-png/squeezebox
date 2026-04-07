"""mDNS/Bonjour service announcement for BluOS facade.

Announces BluOS-compatible services via mDNS (multicast DNS) so that
BluOS controllers can discover this device on the local network.

Services announced:
- _musc._tcp: BluOS streaming control
- _musp._tcp: BluOS streaming playback
- _musz._tcp: BluOS zone management
- _mush._tcp: BluOS shared library

Uses socket-based mDNS (no external dependencies) by sending multicast
DNS packets to 224.0.0.251:5353.

Refs:
- Issue #17: BluOS facade mDNS/Bonjour service announcement
"""

from __future__ import annotations

import socket
import struct
import threading
from dataclasses import dataclass, field
from typing import Optional, Callable, List, Dict


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MDNS_MULTICAST_ADDR = "224.0.0.251"
MDNS_PORT = 5353
DEFAULT_TTL = 120  # seconds

BLUOS_VERSION = "4.0.0"
DEFAULT_DEVICE_NAME = "Squeezebox Touch"
DEFAULT_MODEL = "C500"


# ---------------------------------------------------------------------------
# ServiceRecord
# ---------------------------------------------------------------------------

@dataclass
class ServiceRecord:
    """Represents a single mDNS service to announce.

    Attributes:
        service_type: Service type string (e.g. '_musc._tcp').
        port: TCP/UDP port the service listens on.
        name: Human-readable service instance name.
        txt_records: TXT record key-value pairs.
    """
    service_type: str
    port: int
    name: str
    txt_records: Dict[str, str] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Default BluOS service records
# ---------------------------------------------------------------------------

def build_txt_records(
    device_name: str = DEFAULT_DEVICE_NAME,
    model: str = DEFAULT_MODEL,
    version: str = BLUOS_VERSION,
) -> Dict[str, str]:
    """Build TXT record dict for BluOS mDNS announcements.

    Args:
        device_name: Human-readable device name.
        model: Device model identifier.
        version: BluOS software version.

    Returns:
        Dict of TXT record key-value pairs.
    """
    return {
        "version": version,
        "name": device_name,
        "model": model,
    }


def _make_bluos_services(
    device_name: str = DEFAULT_DEVICE_NAME,
    model: str = DEFAULT_MODEL,
    version: str = BLUOS_VERSION,
    port: int = 11000,
) -> List[ServiceRecord]:
    """Create the default list of BluOS service records.

    Args:
        device_name: Device name for TXT records and instance names.
        model: Model identifier.
        version: BluOS version string.
        port: Port number for all services.

    Returns:
        List of ServiceRecord instances for the four BluOS services.
    """
    txt = build_txt_records(device_name, model, version)
    service_types = [
        "_musc._tcp",
        "_musp._tcp",
        "_musz._tcp",
        "_mush._tcp",
    ]
    return [
        ServiceRecord(
            service_type=stype,
            port=port,
            name=device_name,
            txt_records=dict(txt),
        )
        for stype in service_types
    ]


BLUOS_SERVICES: List[ServiceRecord] = _make_bluos_services()


# ---------------------------------------------------------------------------
# mDNS packet helpers
# ---------------------------------------------------------------------------

def _encode_dns_name(name: str) -> bytes:
    """Encode a DNS name into wire format (length-prefixed labels).

    Args:
        name: Dotted DNS name, e.g. '_musc._tcp.local'.

    Returns:
        Bytes in DNS wire format.
    """
    parts = name.split(".")
    result = b""
    for part in parts:
        encoded = part.encode("utf-8")
        result += struct.pack("B", len(encoded)) + encoded
    result += b"\x00"  # root label
    return result


def _encode_txt_records(txt: Dict[str, str]) -> bytes:
    """Encode TXT records into DNS wire format.

    Each TXT record entry is a length-prefixed string of 'key=value'.

    Args:
        txt: Key-value pairs.

    Returns:
        Bytes containing all TXT record entries.
    """
    result = b""
    for key, value in txt.items():
        entry = f"{key}={value}".encode("utf-8")
        result += struct.pack("B", len(entry)) + entry
    return result


def _build_mdns_announcement(service: ServiceRecord, ttl: int = DEFAULT_TTL) -> bytes:
    """Build an mDNS announcement packet for a service.

    Constructs a minimal DNS response packet with a PTR record
    for the service type and a TXT record with metadata.

    Args:
        service: The service to announce.
        ttl: Time-to-live in seconds.

    Returns:
        Bytes containing the mDNS packet.
    """
    # DNS header: ID=0, QR=1 (response), AA=1, QDCOUNT=0, ANCOUNT=1
    header = struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0)

    # Answer: PTR record for service type
    service_name = f"{service.service_type}.local"
    instance_name = f"{service.name}.{service.service_type}.local"

    name_wire = _encode_dns_name(service_name)
    instance_wire = _encode_dns_name(instance_name)

    # PTR record: name, type=PTR(12), class=IN(1), TTL, rdlength, rdata
    rdata = instance_wire
    answer = name_wire + struct.pack(">HHIH", 12, 1, ttl, len(rdata)) + rdata

    # TXT record in additional section
    txt_data = _encode_txt_records(service.txt_records)
    txt_record = (
        _encode_dns_name(instance_name)
        + struct.pack(">HHIH", 16, 1, ttl, len(txt_data))
        + txt_data
    )

    # Update header ARCOUNT to 1
    header = struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 1)

    return header + answer + txt_record


def _build_mdns_goodbye(service: ServiceRecord) -> bytes:
    """Build an mDNS goodbye packet (TTL=0) for service de-registration.

    Args:
        service: The service to de-register.

    Returns:
        Bytes containing the goodbye mDNS packet.
    """
    return _build_mdns_announcement(service, ttl=0)


# ---------------------------------------------------------------------------
# MDNSAnnouncer
# ---------------------------------------------------------------------------

class MDNSAnnouncer:
    """Announces BluOS services via mDNS multicast.

    Uses raw socket-based mDNS to announce services on the local network.
    No external dependencies required.

    Attributes:
        services: List of services to announce.
        ttl: Time-to-live for mDNS records.
    """

    def __init__(
        self,
        services: Optional[List[ServiceRecord]] = None,
        ttl: int = DEFAULT_TTL,
        socket_factory: Optional[Callable] = None,
    ):
        self.services = services if services is not None else list(BLUOS_SERVICES)
        self.ttl = ttl
        self._registered = False
        self._socket: Optional[socket.socket] = None
        self._socket_factory = socket_factory or self._default_socket_factory

    @staticmethod
    def _default_socket_factory() -> socket.socket:
        """Create a default UDP multicast socket."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        return sock

    @property
    def is_registered(self) -> bool:
        """Return True if services are currently registered."""
        return self._registered

    def register_services(self) -> None:
        """Register (announce) all services via mDNS multicast.

        Sends mDNS announcement packets for each service to the
        multicast group 224.0.0.251:5353.
        """
        if self._registered:
            return

        self._socket = self._socket_factory()

        for service in self.services:
            packet = _build_mdns_announcement(service, self.ttl)
            self._socket.sendto(packet, (MDNS_MULTICAST_ADDR, MDNS_PORT))

        self._registered = True

    def unregister_services(self) -> None:
        """Unregister (goodbye) all services via mDNS.

        Sends mDNS goodbye packets (TTL=0) so clients remove cached
        service entries promptly.
        """
        if not self._registered:
            return

        if self._socket:
            for service in self.services:
                packet = _build_mdns_goodbye(service)
                self._socket.sendto(packet, (MDNS_MULTICAST_ADDR, MDNS_PORT))

            self._socket.close()
            self._socket = None

        self._registered = False


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def format_service_info(services: List[ServiceRecord]) -> str:
    """Format a human-readable summary of announced services.

    Args:
        services: List of service records to describe.

    Returns:
        Multi-line string with service details.
    """
    if not services:
        return "No services registered."

    lines = [f"Registered {len(services)} mDNS service(s):"]
    for svc in services:
        txt_str = ", ".join(f"{k}={v}" for k, v in svc.txt_records.items())
        lines.append(
            f"  - {svc.name}.{svc.service_type} on port {svc.port}"
            + (f" [{txt_str}]" if txt_str else "")
        )
    return "\n".join(lines)
