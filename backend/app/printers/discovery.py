"""Find printers in the home network.

- Bambu: the printers announce themselves every few seconds via SSDP NOTIFY on UDP 2021 (broadcast).
  Plateful listens for a few seconds and also sends an M-SEARCH request.
- Klipper/Moonraker: quick test on port 7125 in the own /24 network.
- Prusa (PrusaLink): quick test on port 80 in the own /24 network, only hits with a clear PrusaLink sign.
- Anycubic (LAN Mode): quick test on port 18910 in the own /24 network (the discovery document).
- mDNS (mdns.py): Moonraker with [zeroconf] and PrusaLink announce themselves, also outside the own /24.
Hits found more than once (same host) are merged; `via` says how a printer was found first (ssdp|mdns|scan).
Only works with host networking (no broadcasts arrive in the Docker bridge network).
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import time
from collections.abc import Awaitable, Callable

from ..engine.catalog import BAMBU_MODEL_CODES
from . import anycubic, mdns, moonraker, prusalink
from .types import JSON

SSDP_PORT = 2021
MSEARCH = (
    b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1990\r\nMAN: "ssdp:discover"\r\n'
    b"MX: 3\r\nST: urn:bambulab-com:device:3dprinter:1\r\n\r\n"
)


def local_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # no packet is sent, only the route is determined
            ip: str = s.getsockname()[0]
            return ip
    except OSError:
        return None


def _parse_ssdp(data: bytes, addr: str) -> JSON | None:
    text = data.decode(errors="ignore")
    if "bambu" not in text.lower():
        return None
    h = {}
    for line in text.split("\r\n")[1:]:
        k, _, v = line.partition(":")
        if v:
            h[k.strip().lower()] = v.strip()
    code = h.get("devmodel.bambu.com", "")
    return {
        "protocol": "bambu",
        "host": h.get("location") or addr,
        "serial": h.get("usn"),
        "name": h.get("devname.bambu.com") or "Bambu Lab",
        "model": BAMBU_MODEL_CODES.get(code),
        "model_code": code,
        "lan_mode": (h.get("devconnect.bambu.com") or "").lower() == "lan",
        "port": None,
    }


async def bambu_ssdp(seconds: float = 6) -> list[JSON]:
    found: dict[str, JSON] = {}

    def listen() -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            s.bind(("", SSDP_PORT))
        except OSError:
            s.bind(("", 0))
        s.settimeout(0.5)
        for target in (("255.255.255.255", 1990), ("239.255.255.250", 1990), ("255.255.255.255", 2021)):
            try:
                s.sendto(MSEARCH, target)
            except OSError:
                pass
        end = time.time() + seconds
        while time.time() < end:
            try:
                data, (addr, _) = s.recvfrom(4096)
            except (TimeoutError, OSError):
                continue
            hit = _parse_ssdp(data, addr)
            if hit and hit["serial"]:
                found[hit["serial"]] = hit
        s.close()

    await asyncio.to_thread(listen)
    return list(found.values())


async def _scan(port: int, probe: Callable[[str, int], Awaitable[JSON | None]]) -> list[JSON]:
    ip = local_ip()
    if not ip:
        return []
    net = ipaddress.ip_network(f"{ip}/24", strict=False)
    sem = asyncio.Semaphore(64)

    async def check(host: str) -> JSON | None:
        async with sem:
            try:
                _, w = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=0.6)
                w.close()
            except (TimeoutError, OSError):
                return None
        return await probe(host, port)

    results = await asyncio.gather(*(check(str(h)) for h in net.hosts() if str(h) != ip))
    return [r for r in results if r]


async def moonraker_scan(port: int = 7125) -> list[JSON]:
    return await _scan(port, moonraker.probe)


async def prusa_scan() -> list[JSON]:
    async def probe(host: str, port: int) -> JSON | None:
        try:
            return await prusalink.probe(host, None, None, timeout=2)
        except Exception:  # noqa: BLE001 – any host on the network: whatever it does means "not a printer"
            return None

    return await _scan(80, probe)


def merge(ssdp: list[JSON], mdns_hits: list[JSON], scan: list[JSON]) -> list[JSON]:
    """One entry per host, sorted by host. The first source wins (SSDP knows most, then mDNS, then the scan);
    fields the winner lacks (model, serial) are taken from the others."""
    out: dict[str, JSON] = {}
    for via, hits in (("ssdp", ssdp), ("mdns", mdns_hits), ("scan", scan)):
        for h in hits:
            key = h["host"]
            if key not in out:
                out[key] = {**h, "via": via}
                continue
            have = out[key]
            for k, v in h.items():
                if have.get(k) is None and v is not None:
                    have[k] = v
    return sorted(out.values(), key=lambda d: ipaddress_key(d["host"]))


def ipaddress_key(host: str) -> tuple[int, int, str]:
    try:
        return (0, int(ipaddress.ip_address(host)), "")
    except ValueError:
        return (1, 0, host)


async def anycubic_scan() -> list[JSON]:
    """Anycubic printers answer their discovery document on port 18910, also with LAN Mode off (lan_mode False)."""

    async def probe(host: str, port: int) -> JSON | None:
        try:
            return await anycubic.probe(host, timeout=2)
        except Exception:  # noqa: BLE001 – any host on the network: whatever it does means "not a printer"
            return None

    return await _scan(anycubic.INFO_PORT, probe)


async def discover() -> list[JSON]:
    bambu, via_mdns, klipper, prusa, anyc = await asyncio.gather(
        bambu_ssdp(), mdns.discover(), moonraker_scan(), prusa_scan(), anycubic_scan()
    )
    return merge(bambu, via_mdns, klipper + prusa + anyc)
