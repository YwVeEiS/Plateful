"""Android app: start Orca through the loader, name resolution without /etc/resolv.conf, sign-in of the start page."""

import socket
import struct
import threading

import pytest

from app import android_dns, config
from app.engine import slicer
from tests.test_foreign import APP_PROFILES
from tests.test_local import _local


def test_orca_prefix(monkeypatch):
    assert config._prefix("") == []
    assert config._prefix('["/a/libold.so", "--library-path", "/a/o"]') == ["/a/libold.so", "--library-path", "/a/o"]
    with pytest.raises(ValueError):
        config._prefix('{"x": 1}')


@pytest.mark.skipif(not APP_PROFILES.is_dir(), reason="Orca-Profile fehlen")
def test_orca_prefix_in_command(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ORCA_PROFILES", str(APP_PROFILES))
    monkeypatch.setattr("app.engine.library._library", None)
    monkeypatch.setattr(config, "ORCA_PREFIX", ["/n/libold.so", "--library-path", "/f/o"])
    monkeypatch.setattr(config, "ORCA_BIN", "/n/liborca.so")
    src = tmp_path / "m.3mf"
    src.write_bytes(b"x")
    job = slicer.SliceJob(
        source=src,
        source_name="m.3mf",
        model_id="snapmaker_u1",
        workdir=tmp_path / "w",
        plate_type="smooth",
        filaments=["Snapmaker PLA Basic @U1"],
        use_creator=True,
    )
    job.workdir.mkdir()
    monkeypatch.setattr(slicer.files3d, "prepare_project", lambda a, b, *r: b.write_bytes(a.read_bytes()))
    cmd = slicer.build_command(job)
    assert cmd[:4] == ["/n/libold.so", "--library-path", "/f/o", "/n/liborca.so"]
    assert cmd[4] == "--slice"


def test_local_login_android(client, monkeypatch):
    c = _local(client, monkeypatch)
    r = c.get("/api/auth/local", params={"key": "k" * 40, "app": "https://appassets.androidplatform.net"})
    assert r.headers["location"] == "/?platefulApp=https%3A%2F%2Fappassets.androidplatform.net#/"


def _dns_server(answers: dict[str, str]):
    """Small DNS server on 127.0.0.1 (A records, answer with name pointer like real servers)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(5)
    seen = []

    def loop():
        while True:
            try:
                msg, addr = s.recvfrom(512)
            except OSError:
                return
            qid = msg[:2]
            i, labels = 12, []
            while msg[i]:
                labels.append(msg[i + 1 : i + 1 + msg[i]].decode())
                i += msg[i] + 1
            q = msg[12 : i + 5]
            qtype = struct.unpack_from(">H", msg, i + 1)[0]
            name = ".".join(labels)
            seen.append((name, qtype))
            ip = answers.get(name) if qtype == 1 else None
            head = qid + struct.pack(">HHHHH", 0x8180 if ip else 0x8183, 1, 1 if ip else 0, 0, 0)
            body = q
            if ip:
                body += b"\xc0\x0c" + struct.pack(">HHIH", 1, 1, 120, 4) + socket.inet_aton(ip)
            s.sendto(head + body, addr)

    threading.Thread(target=loop, daemon=True).start()
    return s, seen


def test_dns_resolves_via_file(tmp_path, monkeypatch):
    srv, seen = _dns_server({"spoolman.home.arpa": "192.168.1.50"})
    monkeypatch.setattr(android_dns, "PORT", srv.getsockname()[1])
    monkeypatch.setattr(android_dns, "_cache", {})
    monkeypatch.setattr(socket, "getaddrinfo", android_dns._original)
    conf = tmp_path / "resolv.conf"
    conf.write_text("nameserver 127.0.0.1\n")
    android_dns.install(str(conf))
    try:
        res = socket.getaddrinfo("Spoolman.home.arpa", 7912, type=socket.SOCK_STREAM)
        assert {r[4] for r in res} == {("192.168.1.50", 7912)}
        assert seen == [("spoolman.home.arpa", 1)]
        socket.getaddrinfo("spoolman.home.arpa", 80)  # from the cache
        assert len(seen) == 1
        assert socket.getaddrinfo("localhost", 1, socket.AF_INET)[0][4] == ("127.0.0.1", 1)
        assert socket.getaddrinfo("10.0.0.1", 2)[0][4] == ("10.0.0.1", 2)
        with pytest.raises(socket.gaierror):
            socket.getaddrinfo("gibtsnicht.invalid", 80)
    finally:
        socket.getaddrinfo = android_dns._original
        srv.close()


def test_dns_servers_file(tmp_path):
    conf = tmp_path / "r"
    conf.write_text("# x\nnameserver 192.168.1.1\nnameserver fe80::1%wlan0\nnameserver kaputt\n")
    assert android_dns.servers(str(conf)) == ["192.168.1.1", "fe80::1%wlan0"]
    assert android_dns.servers(str(tmp_path / "fehlt")) == []


def test_crash_on_another_plate_slices_the_wanted_one_alone(tmp_path, monkeypatch):
    """Orca crashes on a plate that isn't wanted (seen with a Bambu Studio 2.4 project): try the wanted plate alone."""
    import asyncio

    from app.engine import slicer

    calls = []

    async def orca(cmd, workdir):
        calls.append(cmd[cmd.index("--slice") + 1])
        if cmd[cmd.index("--slice") + 1] == "0":
            return -11, "Initializing StaticPrintConfigs\n"
        (workdir / "result.gcode.3mf").write_bytes(b"x")
        return 0, "ok"

    monkeypatch.setattr(slicer, "_orca", orca)
    inp = tmp_path / "input.stl"
    inp.write_bytes(b"solid")
    code, _log, cmd = asyncio.run(slicer.execute(["orca", "--slice", "0", str(inp)], tmp_path, 1))
    assert calls == ["0", "1"] and code == 0 and cmd[2] == "1"
    assert (tmp_path / "slice.all.log").exists()
    # a crash of the wanted plate itself stays an error
    calls.clear()

    async def always(cmd, workdir):
        calls.append(cmd[cmd.index("--slice") + 1])
        return -11, ""

    monkeypatch.setattr(slicer, "_orca", always)
    (tmp_path / "result.gcode.3mf").unlink()
    code, _log, _cmd = asyncio.run(slicer.execute(["orca", "--slice", "0", str(inp)], tmp_path, 2))
    assert calls == ["0", "2"] and code == -11


def test_bambu_print_file_names_the_printer_model(tmp_path):
    """Orca's CLI leaves printer_model_id empty, the X1C then warns "not sliced for this printer"."""
    import zipfile

    from app.engine import slicer

    def result(model):
        src = tmp_path / f"{model}.gcode.3mf"
        with zipfile.ZipFile(src, "w") as z:
            plate = '<plate><metadata key="printer_model_id" value=""/></plate>'
            z.writestr("Metadata/slice_info.config", f"<config>{plate * 3}</config>")
            z.writestr("Metadata/project_settings.config", f'{{"printer_model": "{model}"}}')
        return slicer._printer_model_id(src)

    fix = result("Bambu Lab X1 Carbon")
    assert fix["Metadata/slice_info.config"].count(b'key="printer_model_id" value="BL-P001"') == 3  # every plate
    assert result("Snapmaker U1") == {}


def test_bambu_print_file_holds_only_the_wanted_plate(tmp_path):
    """Orca slices all plates; the printer would start the first G-code in the file, so only the wanted one."""
    import zipfile

    from app.engine import gcode, slicer

    src = tmp_path / "result.gcode.3mf"
    with zipfile.ZipFile(src, "w") as z:
        for n in (1, 2, 3):
            for f in (
                f"plate_{n}.gcode",
                f"plate_{n}.gcode.md5",
                f"plate_{n}.png",
                f"plate_{n}_small.png",
                f"top_{n}.png",
                f"plate_no_light_{n}.png",
            ):
                z.writestr("Metadata/" + f, f)
        z.writestr(
            "Metadata/slice_info.config",
            "<config>"
            + "".join(f'\n  <plate>\n    <metadata key="index" value="{n}"/>\n  </plate>' for n in (1, 2, 3))
            + "\n</config>",
        )
        z.writestr("Metadata/project_settings.config", '{"printer_model": "Bambu Lab P1S"}')
        z.writestr("_rels/.rels", '<R>\n <Relationship Target="/Metadata/plate_1.png" Id="a"/>\n</R>')
        z.writestr(
            "Metadata/_rels/model_settings.config.rels",
            "<R>\n"
            + "".join(f' <Relationship Target="/Metadata/plate_{n}.gcode" Id="r{n}"/>\n' for n in (1, 2, 3))
            + "</R>",
        )
    replace, drop = slicer._one_plate(src, 2)
    out = tmp_path / "print.gcode.3mf"
    gcode.rewrite_3mf(src, out, replace, drop)
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
        info = z.read("Metadata/slice_info.config").decode()
        rels = z.read("_rels/.rels").decode()
        mrels = z.read("Metadata/_rels/model_settings.config.rels").decode()
    assert {n for n in names if n.endswith(".gcode")} == {"Metadata/plate_2.gcode"}
    assert not any("_1" in n or "_3" in n for n in names)
    assert 'value="2"' in info and 'value="1"' not in info and 'value="3"' not in info
    assert "plate_2.png" in rels
    assert "plate_2.gcode" in mrels and "plate_1" not in mrels and "plate_3" not in mrels


def test_bambu_print_file_describes_the_nozzle():
    """Without the nozzle in slice_info.config an X1 pauses at the start (0500803C)."""
    from app.engine import slicer

    text = (
        '<config>\n  <header>\n    <header_item key="X-SM-Client-Type" value="slicer"/>\n'
        '    <header_item key="X-SM-Client-Version" value=""/>\n  </header>\n  <plate>\n'
        '    <metadata key="index" value="1"/>\n    <metadata key="printer_model_id" value="BL-P001"/>\n'
        '    <filament id="2" type="PLA" color="#F4F400" used_m="3.72" used_g="11.10" />\n'
        '    <warning msg="x" level="1" />\n  </plate>\n</config>'
    )
    out = slicer._bbl_header(
        slicer._nozzle_info(text, {"nozzle_diameter": ["0.4"], "nozzle_volume_type": ["High Flow"]})
    )
    assert (
        '<metadata key="extruder_type" value="0"/>' in out and '<metadata key="nozzle_volume_type" value="1"/>' in out
    )
    assert 'used_g="11.10" group_id="0" nozzle_diameter="0.40" volume_type="High Flow"/>' in out
    assert out.index('<nozzle id="0" extruder_id="1" nozzle_diameter="0.4" volume_type="High Flow"/>') < out.index(
        "<warning"
    )
    assert 'X-BBL-Client-Version" value="02.08.01.55"' in out and "X-SM" not in out
    assert slicer._nozzle_info(out, {}) == out  # already there
