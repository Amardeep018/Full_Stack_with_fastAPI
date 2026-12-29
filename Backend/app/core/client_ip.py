from collections.abc import Sequence
import ipaddress

from fastapi import Request

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


def _normalize_ip(raw_value: str) -> IPAddress | None:
    candidate = raw_value.strip()
    if not candidate:
        return None
    try:
        ip = ipaddress.ip_address(candidate)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def parse_trusted_proxy_networks(raw_cidrs: str) -> tuple[IPNetwork, ...]:
    """
    Parse and validate a comma-separated list of trusted proxy IPs or CIDRs.
    Raises ValueError if any non-empty entry is invalid.
    """
    if not raw_cidrs or not raw_cidrs.strip():
        return ()

    networks: list[IPNetwork] = []
    for raw_entry in raw_cidrs.split(","):
        entry = raw_entry.strip()
        if not entry:
            continue
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError as exc:
            raise ValueError(
                f"Invalid IP or CIDR in TRUSTED_PROXY_CIDRS: {entry!r}"
            ) from exc
        networks.append(network)
    return tuple(networks)


def _is_trusted_proxy(ip: IPAddress, trusted_networks: Sequence[IPNetwork]) -> bool:
    for network in trusted_networks:
        if ip.version == network.version and ip in network:
            return True
    return False


def get_client_ip(
    request: Request,
    trusted_networks: Sequence[IPNetwork] | None = None,
) -> str:
    """
    Resolve the real client IP safely.

    - Direct connections (or connections from peers outside trusted_networks)
      always return request.client.host and ignore X-Forwarded-For completely.
    - When the direct peer is an explicitly configured trusted proxy, inspect
      X-Forwarded-For right-to-left, skipping valid trusted proxy hops and
      stopping at the first untrusted valid IP.
    - Malformed forwarded entries stop traversal immediately so attackers cannot
      inject arbitrary leftmost IPs ahead of garbage tokens.
    """
    if request.client is None or not request.client.host:
        return "unknown"

    if trusted_networks is None:
        from app.core.config import settings

        trusted_networks = settings.trusted_proxy_networks

    peer_raw = request.client.host.strip()
    peer_ip = _normalize_ip(peer_raw)
    if peer_ip is None:
        return peer_raw

    if not trusted_networks or not _is_trusted_proxy(peer_ip, trusted_networks):
        return str(peer_ip)

    forwarded_values = request.headers.getlist("x-forwarded-for")
    if not forwarded_values:
        return str(peer_ip)

    hops = [
        hop.strip()
        for header_value in forwarded_values
        for hop in header_value.split(",")
        if hop.strip()
    ]
    if not hops:
        return str(peer_ip)

    last_valid_ip = str(peer_ip)
    for hop in reversed(hops):
        hop_ip = _normalize_ip(hop)
        if hop_ip is None:
            return last_valid_ip
        last_valid_ip = str(hop_ip)
        if not _is_trusted_proxy(hop_ip, trusted_networks):
            return str(hop_ip)

    return last_valid_ip
