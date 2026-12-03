"""Stub libraries for parts of Orca that only the user interface needs.

Orca is a GUI program and depends on WebKit, GStreamer & co., even when it runs with --slice without a window.
It is built with BIND_NOW: all symbols must resolve at load time. A stub therefore has the same
SONAME and exactly the symbols other libraries need from it. Functions end in a trap
(never called while slicing), data is zeros. Their own dependencies drop out that way.

Aufruf: python3 stub_libs.py <Orca-Programm> <Bibliotheksordner> <Ausgabeordner> <SONAME,…>
Result: output folder with the stubs and keep.txt (the real libraries that are still needed).
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys


def run(*a: str) -> str:
    return subprocess.run(a, capture_output=True, text=True, check=True).stdout


def needed(f) -> list[str]:
    return re.findall(r"\(NEEDED\).*\[(.+)\]", run("readelf", "-d", str(f)))


def soname(f) -> str:
    m = re.search(r"\(SONAME\).*\[(.+)\]", run("readelf", "-d", str(f)))
    return m.group(1) if m else pathlib.Path(f).name


def main(exe: str, libdir: str, out: str, stubs: str) -> None:
    libs = {p.name: p for p in pathlib.Path(libdir).iterdir()}
    stub = set(stubs.split(","))
    seen, order, todo = set(), [], [pathlib.Path(exe)]
    while todo:
        for n in needed(todo.pop()):
            if n in seen or n.startswith("ld-linux"):
                continue
            seen.add(n)
            order.append(n)
            if n not in stub:
                todo.append(libs[n])
    users = [pathlib.Path(exe)] + [libs[n] for n in seen if n not in stub]
    undef = set()
    for u in users:
        for line in run("nm", "-D", "--undefined-only", str(u)).splitlines():
            if line.split():
                undef.add(line.split()[-1].split("@")[0])
    o = pathlib.Path(out)
    shutil.rmtree(o, ignore_errors=True)
    o.mkdir(parents=True)
    for s in sorted(stub & seen):
        code, nf, nd = [], 0, 0
        for line in run("readelf", "-W", "--dyn-syms", str(libs[s])).splitlines():
            p = line.split()
            if len(p) < 8 or p[6] == "UND" or not p[0].endswith(":"):
                continue
            name = p[7].split("@")[0]
            if name not in undef:
                continue
            if p[3] in ("FUNC", "IFUNC"):
                code.append(f"void {name}(void){{__builtin_trap();}}")
                nf += 1
            elif p[3] in ("OBJECT", "TLS"):
                code.append(f"char {name}[{max(int(p[2], 0), 1)}] __attribute__((aligned(16)));")
                nd += 1
        c = o / (s + ".c")
        c.write_text("\n".join(code) + "\n")
        subprocess.run(["gcc", "-shared", "-fPIC", "-nostdlib", "-O1", "-fno-builtin", "-w",
                        "-Wl,-soname," + soname(libs[s]), "-o", str(o / s), str(c)], check=True)
        c.unlink()
        print(f"Stummel {s}: {nf} Funktionen, {nd} Daten")
    for s in sorted(stub - seen):
        print(f"not needed: {s}")
    keep = [n for n in order if n not in stub]
    (o / "keep.txt").write_text("\n".join(keep) + "\n")
    mb = sum(libs[n].stat().st_size for n in keep) / 1e6
    print(f"{len(keep)} echte Bibliotheken ({mb:.0f} MB), {len(stub & seen)} Stummel")


if __name__ == "__main__":
    main(*sys.argv[1:5])
