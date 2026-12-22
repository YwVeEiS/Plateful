#!/usr/bin/env python3
"""Plateful: record what an Anycubic printer in LAN Mode reports, for the Plateful developers.

READ ONLY. The script asks the printer for its state and listens; it sends no command that changes anything
(no print, pause, light, temperature, camera or ACE command). It only uses the same read-only queries the
Anycubic Slicer and the Home Assistant integrations send. Addresses, serial numbers, ids, sign-in data, upload
tokens and file names are replaced before anything is written.

Needs Python 3.10+ and paho-mqtt:   python3 -m pip install paho-mqtt
Run:                                python3 anycubic_probe.py 192.168.1.50
                                    python3 anycubic_probe.py 192.168.1.50 --seconds 600 --out s1max.json
Send us the JSON file it writes (default: anycubic-probe-<time>.json in the current folder).

Best: run it once while the printer is idle and once during a short print (with the ACE in use), and while it
runs change something by hand on the printer's screen (e.g. load a slot), so we see how the printer reports it.

The protocol (discovery document on port 18910, signed sign-in, MQTT over TLS on 9883) is the one documented by
anycubic_ha_local (github.com/chrisfore/anycubic_ha_local, AGPL-3.0) and anycubic-lan (MIT). License: AGPL-3.0,
part of Plateful.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import random
import re
import socket
import ssl
import string
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid

PREFIX = "anycubic/anycubicCloud/v1"
QUERIES = (("info", "query", {}), ("tempature", "query", {}), ("fan", "query", {}), ("light", "query", {}),
           ("multiColorBox", "getInfo", None), ("peripherie", "query", {}), ("extfilbox", "query", {}),
           ("print", "query", {}), ("aiSettings", "query", {}), ("axis", "query", {}))
FILE_LIST = ("file", "listLocal", {"path": "/", "keyword": "", "page_num": 1, "page_size": 20})
SECRET_KEYS = {"token", "password", "username", "deviceId", "device_id", "cn", "usn", "mac", "ip", "host",
               "printerName", "deviceName", "fileUploadurl", "localtask", "file_key", "sku"}
NAME_KEYS = {"filename", "display_filename", "origin3mf", "temp_gcode", "plate_name", "filepath", "name",
             "file_name", "temp_dir", "objects_skip_parts"}
IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
MAC = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")


# --- AES-128-CBC decryption (same as backend/app/printers/aes.py, so the script needs nothing but paho) ---------
def _xtime(a):
    a <<= 1
    return (a ^ 0x11B) & 0xFF if a & 0x100 else a


def _mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _xtime(a)
        b >>= 1
    return r


def _sbox():
    box, p, q = [0] * 256, 1, 1
    while True:
        p = p ^ _xtime(p)
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q ^ ((q << 1) | (q >> 7)) ^ ((q << 2) | (q >> 6)) ^ ((q << 3) | (q >> 5)) ^ ((q << 4) | (q >> 4))
        box[p] = (x ^ 0x63) & 0xFF
        if p == 1:
            break
    box[0] = 0x63
    return box


SBOX = _sbox()
INV = [0] * 256
for _i, _v in enumerate(SBOX):
    INV[_v] = _i


def _keys(key):
    w = [list(key[i:i + 4]) for i in range(0, 16, 4)]
    rcon = (1, 2, 4, 8, 16, 32, 64, 128, 27, 54)
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = [SBOX[b] for b in t[1:] + t[:1]]
            t[0] ^= rcon[i // 4 - 1]
        w.append([a ^ b for a, b in zip(w[i - 4], t)])
    return [sum(w[r * 4:r * 4 + 4], []) for r in range(11)]


def _block(blk, rk):
    s = [b ^ k for b, k in zip(blk, rk[10])]
    for rnd in range(9, -1, -1):
        s = [INV[s[((c - r) % 4) * 4 + r]] for c in range(4) for r in range(4)]
        s = [b ^ k for b, k in zip(s, rk[rnd])]
        if rnd:
            o = []
            for c in range(4):
                a0, a1, a2, a3 = s[c * 4:c * 4 + 4]
                o += [_mul(a0, 14) ^ _mul(a1, 11) ^ _mul(a2, 13) ^ _mul(a3, 9),
                      _mul(a0, 9) ^ _mul(a1, 14) ^ _mul(a2, 11) ^ _mul(a3, 13),
                      _mul(a0, 13) ^ _mul(a1, 9) ^ _mul(a2, 14) ^ _mul(a3, 11),
                      _mul(a0, 11) ^ _mul(a1, 13) ^ _mul(a2, 9) ^ _mul(a3, 14)]
            s = o
    return bytes(s)


def decrypt_cbc(data, key, iv):
    rk, out, prev = _keys(key), bytearray(), iv
    for i in range(0, len(data), 16):
        out += bytes(a ^ b for a, b in zip(_block(data[i:i + 16], rk), prev))
        prev = data[i:i + 16]
    pad = out[-1]
    if not 1 <= pad <= 16 or out[-pad:] != bytes([pad]) * pad:
        raise ValueError("bad padding")
    return bytes(out[:-pad])


# --- anonymising ---------------------------------------------------------------------------------------------
class Scrubber:
    def __init__(self):
        self.secrets: dict[str, str] = {}
        self.names: dict[str, str] = {}

    def add(self, value, label):
        if isinstance(value, (str, int)) and len(str(value)) >= 4:
            self.secrets.setdefault(str(value), f"<{label}>")

    def _name(self, v: str) -> str:
        """A file name: kept as its shape (folder, extension), the name itself replaced by a number."""
        base = v.replace("\\", "/").rsplit("/", 1)
        folder = base[0] + "/" if len(base) == 2 else ""
        stem = base[-1]
        ext = "".join(re.findall(r"\.(?:gcode|3mf|bgcode|stl)", stem))
        key = stem
        if key not in self.names:
            self.names[key] = f"file{len(self.names) + 1}"
        folder = re.sub(r"[^/.\w]+", "_", folder)
        return f"{folder}<{self.names[key]}>{ext}"

    def text(self, v: str) -> str:
        for s in sorted(self.secrets, key=len, reverse=True):
            v = v.replace(s, self.secrets[s])
        v = re.sub(r"([?&](?:s|token|sign)=)[^&\s\"]+", r"\1<token>", v)
        v = IP.sub(lambda m: m.group(0) if m.group(0).startswith(("0.", "127.")) else "<ip>", v)
        return MAC.sub("<mac>", v)

    def __call__(self, obj, key=None):
        if isinstance(obj, dict):
            return {k: self(v, k) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self(v, key) for v in obj]
        if isinstance(obj, str):
            if key in SECRET_KEYS:
                return "<hidden>" if obj else obj
            if key in NAME_KEYS and obj:
                return self._name(obj)
            return self.text(obj)
        if key in SECRET_KEYS and isinstance(obj, int):
            return "<hidden>"
        return obj


# --- talking to the printer ------------------------------------------------------------------------------------
def http_json(method, url, timeout=8):
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 – plain HTTP on the LAN
        return json.loads(r.read().decode())


def on_host(host, supplied, port):
    p = urllib.parse.urlsplit(supplied)
    path = p.path if p.path.startswith("/") else "/" + p.path
    return f"http://{host}:{p.port or port}{path}" + (f"?{p.query}" if p.query else "")


def port_open(host, port):
    try:
        with socket.create_connection((host, port), timeout=3):
            return True
    except OSError:
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description="Record what an Anycubic printer in LAN Mode reports (read only).")
    ap.add_argument("host", help="the printer's IP address")
    ap.add_argument("--seconds", type=int, default=300, help="how long to listen (default 300)")
    ap.add_argument("--out", help="file to write (default anycubic-probe-<time>.json)")
    args = ap.parse_args()
    host = args.host.strip()
    out = args.out or time.strftime("anycubic-probe-%Y%m%d-%H%M%S.json")
    scrub = Scrubber()
    scrub.add(host, "ip")
    report: dict = {"tool": "plateful anycubic_probe 1", "started": time.strftime("%Y-%m-%d %H:%M:%S %z"),
                    "ports": {}, "messages": [], "problems": []}

    def save():
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(scrub(report), fh, indent=1, ensure_ascii=False)

    for port in (18910, 9883, 18088, 80, 7125):
        report["ports"][str(port)] = port_open(host, port)
    try:
        info = http_json("GET", f"http://{host}:18910/info")
    except Exception as e:  # noqa: BLE001
        report["problems"].append(f"/info: {type(e).__name__}")
        save()
        print(f"The printer does not answer on port 18910 ({type(e).__name__}). Is the address right? Wrote {out}")
        return 1
    for k in ("token", "cn", "usn", "ip", "deviceName"):
        scrub.add(info.get(k), k)
    mac = MAC.search(str(info.get("usn") or ""))
    if mac:
        scrub.add(mac.group(0), "mac")
    report["info"] = info
    if info.get("ctrlType") == "cloud":
        report["problems"].append("LAN Mode is off")
        save()
        print(f"LAN Mode is off on the printer (Settings → Network → LAN Mode). Wrote {out}")
        return 1
    token = str(info.get("token") or "")
    if len(token) < 32 or not info.get("ctrlInfoUrl"):
        report["problems"].append("no LAN Mode handshake offered (older firmware?)")
        save()
        print(f"This printer does not offer the LAN Mode sign-in. Wrote {out}")
        return 1

    ts = int(time.time() * 1000)
    nonce = "".join(random.choices(string.ascii_letters + string.digits, k=6))
    did = "".join(random.choices(string.ascii_uppercase + string.digits, k=32))
    first = hashlib.md5(token[:16].encode()).hexdigest()
    sign = hashlib.md5((first + str(ts) + nonce).encode()).hexdigest()
    url = on_host(host, info["ctrlInfoUrl"], 18910)
    url += ("&" if "?" in url else "?") + f"ts={ts}&nonce={nonce}&sign={sign}&did={did}"
    ctrl = None
    try:
        ctrl = http_json("POST", url)
        sealed = ctrl["data"]
        iv = str(sealed["token"]).encode()[:16].ljust(16, b"\0")
        login = json.loads(decrypt_cbc(base64.b64decode(sealed["info"]), token[16:32].encode(), iv).decode())
    except Exception as e:  # noqa: BLE001
        code = ctrl.get("code") if isinstance(ctrl, dict) else None
        report["problems"].append(f"sign-in failed: {type(e).__name__} (answer code {code})")
        save()
        print(f"The sign-in failed ({type(e).__name__}). Wrote {out}")
        return 1
    for k in ("username", "password", "deviceId"):
        scrub.add(login.get(k), k)
    m = re.match(r"mqtts?://([^:/]+)(?::(\d+))?", str(login.get("broker") or ""))
    report["broker"] = {"scheme": str(login.get("broker", "")).split(":")[0], "port": int(m.group(2) or 9883) if m
                        else None, "same_host": bool(m and m.group(1) == host)}
    model, device = str(info.get("modelId")), login["deviceId"]

    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        report["problems"].append("paho-mqtt missing")
        save()
        print("Please install paho-mqtt first: python3 -m pip install paho-mqtt")
        return 1
    lock = threading.Lock()
    t0 = time.monotonic()
    connected = threading.Event()

    def on_connect(c, userdata, flags, rc, props=None):
        report["mqtt_connect"] = str(rc)
        c.subscribe(f"{PREFIX}/printer/public/{model}/{device}/#")
        connected.set()

    def on_message(c, userdata, msg):
        try:
            payload = json.loads(msg.payload)
        except ValueError:
            payload = {"_not_json": len(msg.payload)}
        tail = msg.topic.split(f"/{device}/", 1)[-1] if f"/{device}/" in msg.topic else "<other>"
        with lock:
            report["messages"].append({"t": round(time.monotonic() - t0, 2), "topic": tail, "msg": payload})

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"plateful-probe-{uuid.uuid4().hex[:8]}")
    c.username_pw_set(login["username"], login["password"])
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # the printer's self-signed certificate
    c.tls_set_context(ctx)
    c.on_connect, c.on_message = on_connect, on_message
    c.connect(host, report["broker"]["port"] or 9883, keepalive=60)
    c.loop_start()
    if not connected.wait(15):
        report["problems"].append("no MQTT connection")
    print(f"Listening for {args.seconds} s … (Ctrl+C stops early; nothing on the printer is changed)")

    def ask(mtype, action, data):
        body = {"type": mtype, "action": action, "timestamp": int(time.time() * 1000), "msgid": str(uuid.uuid4()),
                "data": data}
        c.publish(f"{PREFIX}/web/printer/{model}/{device}/{mtype}", json.dumps(body))

    end = time.monotonic() + args.seconds
    asked_files = False
    try:
        while time.monotonic() < end:
            for q in QUERIES:
                ask(*q)
            if not asked_files:
                ask(*FILE_LIST)
                asked_files = True
            with lock:
                n = len(report["messages"])
            print(f"\r{int(end - time.monotonic()):4d} s left, {n} messages", end="", flush=True)
            time.sleep(15)
            save()
    except KeyboardInterrupt:
        pass
    c.loop_stop()
    c.disconnect()
    report["ended"] = time.strftime("%Y-%m-%d %H:%M:%S %z")
    save()
    print(f"\nDone. Please send us {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
