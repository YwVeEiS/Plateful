"""Find printers via mDNS (Bonjour/zeroconf), standard library only.

One query (PTR) to 224.0.0.251:5353 for the services printers announce: Moonraker (`_moonraker._tcp`, only with
`[zeroconf]` in moonraker.conf), OctoPrint-compatible (`_octoprint._tcp`, PrusaLink) and web interfaces
(`_http._tcp`, Prusa). The query goes out from a random port ("legacy unicast"), so the answers come straight
back to that port and nothing needs to listen on 5353. The answers are parsed here (PTR/SRV/A, with name
compression), the hits are then checked like the hits of the network scan (`moonraker.probe`, `prusalink.probe`).
mDNS also reaches printers outside the own /24 network as long as multicast gets there (same LAN segment).
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import struct
import time

from . import moonraker, prusalink
from .types import JSON

MDNS_ADDR = ("224.0.0.251", 5353)
SERVICES = ("_moonraker._tcp.local", "_octoprint._tcp.local", "_http._tcp.local")

T_A, T_PTR, T_TXT, T_SRV = 1, 12, 16, 33


def _encode_name(name: str) -> bytes:
    out = b""
    for label in name.strip(".").split("."):
        raw = label.encode()
        out += bytes([len(raw)]) + raw
    return out + b"\x00"


def build_query(services: tuple[str, ...] = SERVICES, qid: int = 0) -> bytes:
    """mDNS query with one PTR question per service (class IN)."""
    head = struct.pack("!HHHHHH", qid, 0, len(services), 0, 0, 0)
    return head + b"".join(_encode_name(s) + struct.pack("!HH", T_PTR, 1) for s in services)


def _read_name(data: bytes, pos: int) -> tuple[str, int]:
    """Name at pos (with compression pointers). Returns the name and the position after it."""
    labels: list[str] = []
    end = None
    jumps = 0
    while True:
        if pos >= len(data):
            raise ValueError("name past end")
        n = data[pos]
        if n == 0:
            pos += 1
            break
        if n & 0xC0 == 0xC0:
            if pos + 1 >= len(data):
                raise ValueError("pointer past end")
            if end is None:
                end = pos + 2
            pos = ((n & 0x3F) << 8) | data[pos + 1]
            jumps += 1
            if jumps > 32:
                raise ValueError("pointer loop")
            continue
        if n & 0xC0:
            raise ValueError("bad label")
        labels.append(data[pos + 1 : pos + 1 + n].decode(errors="replace"))
        pos += 1 + n
    return ".".join(labels), (end if end is not None else pos)


def parse_response(data: bytes) -> JSON:
    """Records of one mDNS answer: {"ptr": {service: [instance]}, "srv": {instance: (target, port)},
    "a": {host: ip}}. Names lower case without a trailing dot. Raises ValueError for broken packets."""
    if len(data) < 12:
        raise ValueError("short packet")
    _, flags, qd, an, ns, ar = struct.unpack("!HHHHHH", data[:12])
    out: JSON = {"ptr": {}, "srv": {}, "a": {}}
    if not flags & 0x8000:  # a query, not an answer
        return out
    pos = 12
    for _ in range(qd):
        _, pos = _read_name(data, pos)
        pos += 4
    for _ in range(an + ns + ar):
        name, pos = _read_name(data, pos)
        if pos + 10 > len(data):
            raise ValueError("record past end")
        rtype, _, _, rdlen = struct.unpack("!HHIH", data[pos : pos + 10])
        pos += 10
        rdata = pos
        if rdata + rdlen > len(data):
            raise ValueError("rdata past end")
        key = name.lower()
        if rtype == T_PTR:
            target, _ = _read_name(data, rdata)
            out["ptr"].setdefault(key, [])
            if target.lower() not in out["ptr"][key]:
                out["ptr"][key].append(target.lower())
        elif rtype == T_SRV and rdlen >= 7:
            _, _, port = struct.unpack("!HHH", data[rdata : rdata + 6])
            target, _ = _read_name(data, rdata + 6)
            out["srv"][key] = (target.lower(), port)
        elif rtype == T_A and rdlen == 4:
            out["a"][key] = str(ipaddress.IPv4Address(data[rdata : rdata + 4]))
        pos = rdata + rdlen
    return out


def merge_records(parts: list[JSON]) -> JSON:
    out: JSON = {"ptr": {}, "srv": {}, "a": {}}
    for p in parts:
        for svc, inst in p["ptr"].items():
            lst = out["ptr"].setdefault(svc, [])
            lst += [i for i in inst if i not in lst]
        out["srv"].update(p["srv"])
        out["a"].update(p["a"])
    return out


def services_found(rec: JSON) -> list[JSON]:
    """Instances with address: [{service, instance, name, host, port}] (host = IPv4, instances without one are
    left out). name = the instance's own label (e.g. "Snapmaker U1")."""
    out = []
    for svc in SERVICES:
        for inst in rec["ptr"].get(svc, []):
            srv = rec["srv"].get(inst)
            if not srv:
                continue
            target, port = srv
            ip = rec["a"].get(target)
            if not ip:
                continue
            label = inst[: -len(svc) - 1] if inst.endswith("." + svc) else inst
            out.append({"service": svc.split(".")[0], "instance": inst, "name": label, "host": ip, "port": port})
    return out


def query(seconds: float = 2.5) -> list[JSON]:
    """Send the query (twice, mDNS packets get lost) and collect the answers. Blocking."""
    parts = []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        s.bind(("", 0))
        s.settimeout(0.3)
        packet = build_query()
        end = time.time() + seconds
        sent = 0
        while time.time() < end:
            if sent < 2 and time.time() > end - seconds + sent * 0.8:
                try:
                    s.sendto(packet, MDNS_ADDR)
                except OSError:
                    return []
                sent += 1
            try:
                data, _ = s.recvfrom(9000)
            except (TimeoutError, OSError):
                continue
            try:
                parts.append(parse_response(data))
            except (ValueError, struct.error):
                continue
    finally:
        s.close()
    return services_found(merge_records(parts))


async def _check(svc: JSON) -> JSON | None:
    try:
        if svc["service"] == "_moonraker":
            return await moonraker.probe(svc["host"], svc["port"] or 7125)
        port = None if svc["port"] in (80, 0) else svc["port"]
        return await prusalink.probe(svc["host"], None, port, timeout=2)
    except Exception:  # noqa: BLE001 – any announced host: whatever it does means "not a printer"
        return None


async def discover(seconds: float = 2.5) -> list[JSON]:
    """Printers found via mDNS, in the same form as the scan hits."""
    found = await asyncio.to_thread(query, seconds)
    # one check per address and kind (a printer often announces several services)
    unique: dict[tuple[str, int, str], JSON] = {}
    for svc in found:
        kind = "moonraker" if svc["service"] == "_moonraker" else "http"
        unique.setdefault((svc["host"], svc["port"], kind), svc)
    hits = await asyncio.gather(*(_check(s) for s in unique.values()))
    return [h for h in hits if h]
