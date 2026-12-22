"""Setup assistant (Feature 1): mDNS parser, merging the search hits, Bambu error codes, /api/onboarding."""

import asyncio
import ssl
import struct
from pathlib import Path

import pytest

from app.printers import bambu, discovery, mdns
from app.printers.base import PrinterError

FIX = Path(__file__).parent / "fixtures"


# --- mDNS ---------------------------------------------------------------------------------------------------
# The fixtures are answers as Moonraker ([zeroconf]) and PrusaLink send them: PTR in the answer section,
# SRV/TXT/A as additional records, names compressed. Addresses from test networks, no real devices.


def test_query_packet():
    q = mdns.build_query()
    _, flags, qd, an, ns, ar = struct.unpack("!HHHHHH", q[:12])
    assert (flags, qd, an, ns, ar) == (0, 3, 0, 0, 0)
    assert b"\x0a_moonraker\x04_tcp\x05local\x00\x00\x0c\x00\x01" in q
    assert b"\x0a_octoprint" in q and b"\x05_http" in q


def test_parse_moonraker():
    rec = mdns.parse_response((FIX / "mdns_moonraker.bin").read_bytes())
    assert rec["ptr"] == {"_moonraker._tcp.local": ["snapmaker u1._moonraker._tcp.local"]}
    assert rec["srv"]["snapmaker u1._moonraker._tcp.local"] == ("lava.local", 7125)
    assert rec["a"] == {"lava.local": "10.0.7.21"}
    assert mdns.services_found(rec) == [
        {
            "service": "_moonraker",
            "instance": "snapmaker u1._moonraker._tcp.local",
            "name": "snapmaker u1",
            "host": "10.0.7.21",
            "port": 7125,
        }
    ]


def test_parse_prusalink_two_services():
    found = mdns.services_found(mdns.parse_response((FIX / "mdns_prusalink.bin").read_bytes()))
    assert sorted(f["service"] for f in found) == ["_http", "_octoprint"]
    assert {f["host"] for f in found} == {"10.0.8.5"}


def test_parse_merges_packets_and_skips_missing_address():
    a = mdns.parse_response((FIX / "mdns_moonraker.bin").read_bytes())
    b = mdns.parse_response((FIX / "mdns_prusalink.bin").read_bytes())
    rec = mdns.merge_records([a, b])
    assert len(mdns.services_found(rec)) == 3
    del rec["a"]["lava.local"]
    assert {f["host"] for f in mdns.services_found(rec)} == {"10.0.8.5"}


def test_parse_ignores_queries_and_rejects_broken():
    assert mdns.parse_response(mdns.build_query()) == {"ptr": {}, "srv": {}, "a": {}}
    data = (FIX / "mdns_moonraker.bin").read_bytes()
    with pytest.raises(ValueError):
        mdns.parse_response(data[:40])
    with pytest.raises(ValueError):
        mdns.parse_response(b"\x00" * 5)
    # pointer to itself
    loop = struct.pack("!HHHHHH", 0, 0x8400, 0, 1, 0, 0) + b"\xc0\x0c" + struct.pack("!HHIH", 12, 1, 1, 0)
    with pytest.raises(ValueError):
        mdns.parse_response(loop)


def test_mdns_discover_checks_each_address_once(monkeypatch):
    rec = mdns.merge_records(
        [mdns.parse_response((FIX / n).read_bytes()) for n in ("mdns_moonraker.bin", "mdns_prusalink.bin")]
    )
    monkeypatch.setattr(mdns, "query", lambda seconds: mdns.services_found(rec))
    calls = []

    async def moon(host, port, timeout=3):
        calls.append(("moonraker", host, port))
        return {
            "protocol": "moonraker",
            "host": host,
            "port": port,
            "model": "snapmaker_u1",
            "name": "U1",
            "serial": None,
        }

    async def prusa(host, code, port=None, timeout=4):
        calls.append(("prusa", host, port))
        return {"protocol": "prusalink", "host": host, "port": port, "model": None, "name": "Prusa", "serial": None}

    monkeypatch.setattr(mdns.moonraker, "probe", moon)
    monkeypatch.setattr(mdns.prusalink, "probe", prusa)
    hits = asyncio.run(mdns.discover())
    assert sorted(calls) == [("moonraker", "10.0.7.21", 7125), ("prusa", "10.0.8.5", None)]
    assert {h["protocol"] for h in hits} == {"moonraker", "prusalink"}


# --- merging the hits -----------------------------------------------------------------------------------------


def test_merge_by_host_first_source_wins():
    ssdp = [
        {
            "protocol": "bambu",
            "host": "10.0.0.20",
            "serial": "S1",
            "name": "P1S",
            "model": "bambu_p1s",
            "lan_mode": True,
            "port": None,
        }
    ]
    via_mdns = [
        {"protocol": "moonraker", "host": "10.0.0.9", "port": 7125, "model": None, "name": "U1", "serial": None}
    ]
    scan = [
        {
            "protocol": "moonraker",
            "host": "10.0.0.9",
            "port": 7125,
            "model": "snapmaker_u1",
            "name": "Snapmaker U1",
            "serial": None,
        },
        {"protocol": "prusalink", "host": "10.0.0.100", "port": None, "model": None, "name": "Prusa", "serial": None},
    ]
    out = discovery.merge(ssdp, via_mdns, scan)
    assert [d["host"] for d in out] == ["10.0.0.9", "10.0.0.20", "10.0.0.100"]  # numeric order
    u1 = out[0]
    assert u1["via"] == "mdns" and u1["name"] == "U1"
    assert u1["model"] == "snapmaker_u1"  # filled in from the scan
    assert out[1]["via"] == "ssdp" and out[2]["via"] == "scan"


def test_discover_uses_all_sources(monkeypatch):
    async def ssdp(seconds=6):
        return []

    async def m():
        return [
            {"protocol": "moonraker", "host": "10.0.0.9", "port": 7125, "model": None, "name": "U1", "serial": None}
        ]

    async def scan(port=7125):
        return [
            {
                "protocol": "moonraker",
                "host": "10.0.0.9",
                "port": 7125,
                "model": "snapmaker_u1",
                "name": "U1",
                "serial": None,
            }
        ]

    async def none():
        return []

    monkeypatch.setattr(discovery, "bambu_ssdp", ssdp)
    monkeypatch.setattr(discovery.mdns, "discover", m)
    monkeypatch.setattr(discovery, "moonraker_scan", scan)
    monkeypatch.setattr(discovery, "prusa_scan", none)
    monkeypatch.setattr(discovery, "anycubic_scan", none)
    out = asyncio.run(discovery.discover())
    assert len(out) == 1 and out[0]["via"] == "mdns" and out[0]["model"] == "snapmaker_u1"


# --- Bambu error codes with a fake MQTT client ---------------------------------------------------------------


class FakeRC:
    def __init__(self, value):
        self.value = value
        self.is_failure = value >= 128 or 0 < value < 128


class FakeClient:
    """Plays one scenario: rc of the sign-in, an exception on connect, a drop or an answer."""

    def __init__(self, rc=0, exc=None, drop=False, answer=True):
        self.rc, self.exc, self.drop, self.answer = rc, exc, drop, answer
        self.on_connect = self.on_message = self.on_disconnect = None
        self.user = None

    def username_pw_set(self, user, pw):
        self.user = (user, pw)

    def connect(self, host, port, keepalive):
        if self.exc:
            raise self.exc

    def loop_start(self):
        if self.drop:
            self.on_disconnect(self, None, None, FakeRC(7), None)
            return
        self.on_connect(self, None, None, FakeRC(self.rc), None)
        if self.rc == 0 and self.answer:
            msg = type("M", (), {"payload": b'{"print": {"gcode_state": "IDLE"}}'})()
            self.on_message(self, None, msg)

    def subscribe(self, topic):
        pass

    def publish(self, topic, payload):
        pass

    def disconnect(self):
        pass

    def loop_stop(self):
        pass


def _probe(**kw):
    return asyncio.run(
        bambu.probe("10.0.0.20", "SERIAL", "12345678", timeout=0.2, client_factory=lambda: FakeClient(**kw))
    )


def test_bambu_probe_ok():
    assert _probe() == {"gcode_state": "IDLE"}


@pytest.mark.parametrize("rc", [134, 135, 5])
def test_bambu_probe_wrong_code(rc):
    with pytest.raises(PrinterError) as e:
        _probe(rc=rc)
    assert e.value.code == "bambu_auth"


@pytest.mark.parametrize(
    "exc,code",
    [
        (ConnectionRefusedError(61, "refused"), "bambu_refused"),
        (ConnectionResetError(54, "reset"), "bambu_busy"),
        (ssl.SSLEOFError(8, "eof"), "bambu_busy"),
        (TimeoutError("timed out"), "printer_unreachable"),
        (OSError(65, "no route"), "printer_unreachable"),
    ],
)
def test_bambu_probe_connect_errors(exc, code):
    with pytest.raises(PrinterError) as e:
        _probe(exc=exc)
    assert e.value.code == code


def test_bambu_probe_dropped_and_busy_codes():
    with pytest.raises(PrinterError) as e:
        _probe(drop=True)
    assert e.value.code == "bambu_busy"
    with pytest.raises(PrinterError) as e:
        _probe(rc=137)  # server busy
    assert e.value.code == "bambu_busy"


def test_bambu_probe_no_answer():
    with pytest.raises(PrinterError) as e:
        _probe(answer=False)
    assert e.value.code == "no_answer"


def test_add_printer_passes_bambu_code(client, admin, monkeypatch):
    async def probe(host, serial, code, timeout=8):
        raise PrinterError("bambu_refused")

    monkeypatch.setattr(bambu, "probe", probe)
    r = client.post(
        "/api/printers",
        json={"name": "P1S", "model": "bambu_p1s", "host": "10.0.0.20", "serial": "S1", "access_code": "12345678"},
    )
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "bambu_refused"


# --- /api/onboarding ----------------------------------------------------------------------------------------


def test_onboarding_start(client, admin):
    r = client.get("/api/onboarding")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["step"] == {"step": "search", "printer_id": None, "done": False}
    assert d["printers"] == []
    assert d["detect_configured"] is False
    assert isinstance(d["push"], bool)
    assert d["sample"] in (None, *[s["id"] for s in d["samples"]])


def test_onboarding_saves_step(client, admin):
    r = client.put("/api/onboarding", json={"step": "plate", "printer_id": None})
    assert r.status_code == 200
    assert client.get("/api/onboarding").json()["step"]["step"] == "plate"
    # the other account settings stay
    client.put("/api/me/settings", json={"settings": {"theme": "dark"}})
    assert client.get("/api/onboarding").json()["step"]["step"] == "plate"
    assert client.get("/api/auth/state").json()["user"]["settings"]["theme"] == "dark"
    r = client.put("/api/onboarding", json={"step": "done", "done": True})
    assert r.json()["step"] == {"step": "done", "printer_id": None, "done": True}


def test_onboarding_removed_printer_goes_back_to_search(client, admin):
    client.put("/api/onboarding", json={"step": "check", "printer_id": 42})
    assert client.get("/api/onboarding").json()["step"] == {"step": "search", "printer_id": None, "done": False}


def test_onboarding_rejects_unknown_step(client, admin):
    assert client.put("/api/onboarding", json={"step": "fly"}).status_code == 422


def test_onboarding_admin_only(client, admin):
    from fastapi.testclient import TestClient

    code = client.post("/api/admin/invites", json={"role": "user"}).json()["code"]
    other = TestClient(client.app, headers={"X-Plateful": "1"})
    r = other.post("/api/auth/register", json={"username": "kim", "password": "geheim123", "code": code})
    assert r.status_code == 200, r.text
    assert other.get("/api/onboarding").status_code == 403
    assert other.put("/api/onboarding", json={"step": "test"}).status_code == 403


def test_clean_state():
    from app.onboarding import clean_state

    assert clean_state(None) == {"step": "search", "printer_id": None, "done": False}
    assert clean_state({"step": "x", "printer_id": True}) == {"step": "search", "printer_id": None, "done": False}
    assert clean_state({"step": "test", "printer_id": 3, "done": 1}) == {"step": "test", "printer_id": 3, "done": True}
