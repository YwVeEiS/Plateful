"""Namensauflösung für die Android-App.

Das Backend läuft dort mit einer mitgebrachten glibc, und die findet weder /etc/resolv.conf noch /etc/hosts
(Android hat beides nicht an dieser Stelle). Ohne Hilfe scheitert so jeder Name (Spoolman, MakerWorld-Links,
Web-Push). Die App schreibt deshalb die DNS-Server des aktuellen Netzes in eine Datei (PLATEFUL_RESOLV,
eine Zeile „nameserver <IP>“ je Server) und aktualisiert sie bei jedem Netzwechsel. install() ersetzt
socket.getaddrinfo: Namen fragt es selbst per UDP bei diesen Servern an (A, sonst AAAA), Adressen und
alles andere gehen unverändert an das Original. „localhost“ ist immer 127.0.0.1 bzw. ::1.
"""
import ipaddress
import os
import secrets
import socket
import struct
import threading
import time

PORT = 53
TIMEOUT = 2.0
_original = socket.getaddrinfo
_cache: dict[tuple[str, int], tuple[float, list[tuple[int, str]]]] = {}
_lock = threading.Lock()
_path = ""


def servers(path: str) -> list[str]:
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "nameserver":
                    try:
                        out.append(str(ipaddress.ip_address(parts[1])))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def _qname(host: str) -> bytes:
    out = b""
    for label in host.encode("idna").split(b"."):
        if not label or len(label) > 63:
            raise ValueError("bad name")
        out += bytes([len(label)]) + label
    return out + b"\0"


def _skip_name(msg: bytes, i: int) -> int:
    while True:
        n = msg[i]
        if n == 0:
            return i + 1
        if n & 0xC0 == 0xC0:
            return i + 2
        i += n + 1


def _parse(msg: bytes, qid: int, qtype: int) -> tuple[list[str], int]:
    rid, flags, qd, an = struct.unpack_from(">HHHH", msg, 0)
    if rid != qid or not flags & 0x8000 or flags & 0x000F not in (0, 3):
        raise OSError("bad answer")
    i = 12
    for _ in range(qd):
        i = _skip_name(msg, i) + 4
    ips, ttl = [], 3600
    for _ in range(an):
        i = _skip_name(msg, i)
        rtype, _cls, rttl, rlen = struct.unpack_from(">HHIH", msg, i)
        i += 10
        data = msg[i:i + rlen]
        i += rlen
        if rtype == qtype == 1 and rlen == 4:
            ips.append(socket.inet_ntop(socket.AF_INET, data))
        elif rtype == qtype == 28 and rlen == 16:
            ips.append(socket.inet_ntop(socket.AF_INET6, data))
        else:
            continue
        ttl = min(ttl, rttl)
    return ips, ttl


def query(server: str, host: str, qtype: int) -> tuple[list[str], int]:
    """Eine Anfrage (qtype 1 = A, 28 = AAAA) an einen Server; Adressen und kleinste TTL."""
    qid = secrets.randbelow(65536)
    packet = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0) + _qname(host) + struct.pack(">HH", qtype, 1)
    fam = socket.AF_INET6 if ":" in server else socket.AF_INET
    with socket.socket(fam, socket.SOCK_DGRAM) as s:
        s.settimeout(TIMEOUT)
        s.sendto(packet, (server, PORT))
        deadline = time.monotonic() + TIMEOUT
        while True:
            s.settimeout(max(0.05, deadline - time.monotonic()))
            msg, _ = s.recvfrom(4096)
            try:
                return _parse(msg, qid, qtype)
            except (OSError, struct.error, IndexError):
                if time.monotonic() > deadline:
                    raise OSError("no answer") from None


def resolve(host: str, family: int = socket.AF_UNSPEC) -> list[tuple[int, str]]:
    key = (host, family)
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
    types = {socket.AF_INET: [1], socket.AF_INET6: [28]}.get(family, [1, 28])
    found: list[tuple[int, str]] = []
    ttl = 60
    for qtype in types:
        for server in servers(_path):
            try:
                ips, t = query(server, host, qtype)
            except (OSError, ValueError):
                continue
            af = socket.AF_INET if qtype == 1 else socket.AF_INET6
            found += [(af, ip) for ip in ips]
            ttl = min(max(t, 5), 300)
            break
        if found:
            break  # IPv4 genügt, AAAA nur, wenn es keine A-Einträge gibt
    if found:
        with _lock:
            _cache[key] = (now + ttl, found)
    return found


def _numeric(host: str) -> bool:
    try:
        ipaddress.ip_address(host.split("%")[0])
        return True
    except ValueError:
        return False


def getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    name = host.decode() if isinstance(host, bytes) else host
    if not name or _numeric(name) or flags & socket.AI_NUMERICHOST:
        return _original(host, port, family, type, proto, flags)
    name = name.rstrip(".").lower()
    if name == "localhost" or name.endswith(".localhost"):
        ip = "::1" if family == socket.AF_INET6 else "127.0.0.1"
        return _original(ip, port, family, type, proto, flags | socket.AI_NUMERICHOST)
    try:
        found = resolve(name, family)
    except ValueError:
        found = []
    if not found:
        return _original(host, port, family, type, proto, flags)
    out = []
    for af, ip in found:
        out += _original(ip, port, af, type, proto, flags | socket.AI_NUMERICHOST)
    return out


def install(path: str) -> None:
    global _path
    _path = path
    socket.getaddrinfo = getaddrinfo


def install_from_env() -> None:
    path = os.environ.get("PLATEFUL_RESOLV", "")
    if path:
        install(path)
