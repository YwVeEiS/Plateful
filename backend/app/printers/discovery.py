"""Drucker im Heimnetz finden.

- Bambu: Die Drucker melden sich alle paar Sekunden per SSDP-NOTIFY auf UDP 2021 (Broadcast).
  Plateful hört ein paar Sekunden zu und schickt zusätzlich eine M-SEARCH-Anfrage.
- Klipper/Moonraker: kurzer Test auf Port 7125 im eigenen /24-Netz.
- Prusa (PrusaLink): kurzer Test auf Port 80 im eigenen /24-Netz, nur Treffer mit eindeutigem PrusaLink-Hinweis.
Funktioniert nur mit Host-Netzwerk (im Docker-Bridge-Netz kommen keine Broadcasts an).
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
import time

from ..engine.catalog import BAMBU_MODEL_CODES
from . import moonraker, prusalink

SSDP_PORT = 2021
MSEARCH = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1990\r\nMAN: \"ssdp:discover\"\r\n"
           "MX: 3\r\nST: urn:bambulab-com:device:3dprinter:1\r\n\r\n").encode()


def local_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # kein Paket wird gesendet, nur die Route bestimmt
            return s.getsockname()[0]
    except OSError:
        return None


def _parse_ssdp(data: bytes, addr: str) -> dict | None:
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


async def bambu_ssdp(seconds: float = 6) -> list[dict]:
    found: dict[str, dict] = {}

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
            except (socket.timeout, OSError):
                continue
            hit = _parse_ssdp(data, addr)
            if hit and hit["serial"]:
                found[hit["serial"]] = hit
        s.close()

    await asyncio.to_thread(listen)
    return list(found.values())


async def _scan(port: int, probe) -> list[dict]:
    ip = local_ip()
    if not ip:
        return []
    net = ipaddress.ip_network(f"{ip}/24", strict=False)
    sem = asyncio.Semaphore(64)

    async def check(host: str):
        async with sem:
            try:
                _, w = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=0.6)
                w.close()
            except (OSError, asyncio.TimeoutError):
                return None
        return await probe(host, port)

    results = await asyncio.gather(*(check(str(h)) for h in net.hosts() if str(h) != ip))
    return [r for r in results if r]


async def moonraker_scan(port: int = 7125) -> list[dict]:
    return await _scan(port, moonraker.probe)


async def prusa_scan() -> list[dict]:
    async def probe(host, port):
        try:
            return await prusalink.probe(host, None, None, timeout=2)
        except Exception:  # noqa: BLE001
            return None
    return await _scan(80, probe)


async def discover() -> list[dict]:
    bambu, klipper, prusa = await asyncio.gather(bambu_ssdp(), moonraker_scan(), prusa_scan())
    return sorted(bambu + klipper + prusa, key=lambda d: d["host"])
