"""Local DHCP hints. No network scanning, configuration or secret writes."""
from __future__ import annotations

import json
import os
import re
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path


def compact_mac(value: str) -> str:
    clean = str(value).lower().replace(":", "").replace("-", "")
    if not re.fullmatch("[0-9a-f]{12}", clean) or clean in ("000000000000", "ffffffffffff"):
        return ""
    return clean


def _neighbors() -> dict[str, str]:
    result = {}
    try:
        lines = Path("/proc/net/arp").read_text(encoding="ascii").splitlines()
    except OSError:
        return result
    for line in lines[1:]:
        fields = line.split()
        if len(fields) < 6 or fields[2] not in ("0x2", "0x6"):
            continue
        mac = compact_mac(fields[3])
        if mac:
            result[fields[0]] = mac
    return result


def neighbor_matches(mac: str, ip: str) -> bool:
    expected = compact_mac(mac)
    return bool(expected and _neighbors().get(ip) == expected)


def candidate_ips(mac: str, configured_ip: str) -> list[str]:
    """Use a confirmed neighbor first. Never propose a known conflicting host."""
    network = IPv4Network(f"{configured_ip}/24", strict=False)
    expected = compact_mac(mac)
    if not expected or not network.is_private or network.is_loopback or network.is_link_local:
        return []
    known = _neighbors()
    found = [ip for ip, owner in known.items() if owner == expected
             and IPv4Address(ip) in network
             and IPv4Address(ip) not in (network.network_address, network.broadcast_address)]
    if configured_ip not in known and IPv4Address(configured_ip) not in (
        network.network_address, network.broadcast_address
    ):
        found.append(configured_ip)
    return found


def identities() -> dict[str, str]:
    root = Path((os.getenv("SMARTHOME_DATA_DIR") or os.getenv("GREE_DATA_DIR", str(Path(__file__).resolve().parents[1] / "data"))))
    try:
        data = json.loads((root / "lan_identities.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("设备身份配置无效")
    pairs = {str(IPv4Address(ip)): compact_mac(mac) for ip, mac in data.items()}
    if not all(pairs.values()) or len(set(pairs.values())) != len(pairs):
        raise ValueError("设备身份无效或重复")
    return pairs


def bound_ip(configured_ip: str) -> str:
    """Resolve a provisioned address, refusing ambiguous or conflicting records."""
    mac = identities().get(configured_ip)
    if not mac:
        return configured_ip
    choices = candidate_ips(mac, configured_ip)
    confirmed = [ip for ip in choices if neighbor_matches(mac, ip)]
    if len(confirmed) == 1:
        return confirmed[0]
    if not confirmed and choices == [configured_ip]:
        return configured_ip
    raise ValueError("局域网地址与已绑定设备不符，请确认设备地址")
