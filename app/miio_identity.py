"""Select only the provisioned Mi Home device; DHCP addresses are just hints."""
from __future__ import annotations

import re
import socket
from typing import Any

from app.lan_addresses import candidate_ips, compact_mac, neighbor_matches


MIIO_HELLO = bytes.fromhex("21310020" + "ff" * 28)
MIIO_PORT = 54321


class AupuError(RuntimeError):
    """Common error surfaced by the existing bath heater and plug APIs."""


def _mac(value: Any) -> str:
    compact = compact_mac(value)
    if not compact:
        raise AupuError("米家设备 MAC 无效")
    return compact


def _did(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if not re.fullmatch(r"[0-9]{1,10}", str(value)) or not 0 < int(value) < 0xFFFFFFFF:
        raise AupuError("米家设备 ID 无效，请重新绑定")
    return int(value)


def read_properties(properties: dict[str, dict[str, Any]], result: list[Any]) -> dict[str, Any]:
    """Do not reinterpret partial/reordered MIoT replies as the wrong property."""
    keys = {(spec["siid"], spec["piid"]): name for name, spec in properties.items()}
    names = list(properties)
    values = {}
    for i, item in enumerate(result):
        if not isinstance(item, dict) or item.get("code", 0) != 0 or item.get("value") is None:
            continue
        if "siid" in item or "piid" in item:
            name = keys.get((item.get("siid"), item.get("piid")))
        elif len(result) == len(names):
            name = names[i]
        else:
            continue
        if name:
            if name in values:
                raise AupuError("设备上报了重复属性，无法确认状态")
            values[name] = item["value"]
    return values


def select_device(devices: Any, locale: str, mac: str, model: str,
                  saved: dict[str, Any]) -> dict[str, Any] | None:
    wanted = _mac(mac)
    saved_did = _did(saved.get("did")) if saved.get("mac") and _mac(saved["mac"]) == wanted else None
    matches = []
    for entry in devices.values() if isinstance(devices, dict) else devices:
        item = {key: entry.get(key) if isinstance(entry, dict) else getattr(entry, key, None)
                for key in ("did", "mac", "model", "token", "localip", "ip")}
        if item["model"] != model:
            continue
        try:
            did = _did(item["did"])
            if not did or (saved_did and did != saved_did):
                continue
            if item["mac"]:
                if _mac(item["mac"]) != wanted:
                    continue
            elif not saved_did:
                continue
        except AupuError:
            continue
        matches.append(item)
    if not matches:
        return None
    if len(matches) != 1:
        raise AupuError("米家返回多个匹配设备，未覆盖原配置")
    selected = matches[0]
    token = selected["token"]
    token = token.hex() if isinstance(token, bytes) else str(token or "").strip()
    if not re.fullmatch("[0-9a-fA-F]{32}", token):
        raise AupuError("米家未返回有效的本地控制令牌")
    selected.update(locale=locale, mac=mac, token=token, ip=selected["localip"] or selected["ip"])
    return selected


def handshake(sock: socket.socket, mac: str, configured_ip: str, model: str,
              config: dict[str, Any]) -> tuple[str, bytes]:
    if config.get("mac") and _mac(config["mac"]) != _mac(mac):
        raise AupuError("已绑定的米家设备 MAC 与配置不一致")
    if config.get("model") and config["model"] != model:
        raise AupuError("已绑定的米家设备型号与配置不一致")
    expected_did = _did(config.get("did"))
    sock.settimeout(1.2)
    for ip in candidate_ips(mac, configured_ip):
        try:
            sock.sendto(MIIO_HELLO, (ip, MIIO_PORT))
            reply, source = sock.recvfrom(64)
        except OSError:
            continue
        if source != (ip, MIIO_PORT) or len(reply) != 32 or reply[:4] != MIIO_HELLO[:4]:
            continue
        did = int.from_bytes(reply[8:12], "big")
        if not 0 < did < 0xFFFFFFFF or (expected_did is not None and did != expected_did):
            continue
        # Sending the hello also populates a cold on-link neighbor table.
        # Never use a reply from a different device that inherited the old IP.
        if neighbor_matches(mac, ip):
            return ip, reply
    raise AupuError("未收到目标米家设备的有效握手，请检查网络与设备绑定")


def reachable_ip(mac: str, configured_ip: str, model: str) -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            return handshake(sock, mac, configured_ip, model, {})[0]
    except (OSError, AupuError):
        return None
