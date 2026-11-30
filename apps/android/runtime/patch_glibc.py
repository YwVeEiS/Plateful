"""glibc für Android-Apps: set_robust_list und rseq liefern sofort ENOSYS.

Android beschränkt die Systemaufrufe von Apps per Seccomp. Diese beiden fehlen in der Liste (Bionic nutzt sie
nicht), und ein Aufruf beendet den Prozess mit SIGSYS („Bad system call“). glibc ruft beide bei jedem Programm-
und Thread-Start auf, kommt aber mit ENOSYS zurecht (dann eben ohne Robust-Mutex-Liste bzw. ohne rseq).
Gepatcht wird jeweils der Befehl `svc #0`, vor dem x8 mit der Nummer des Aufrufs geladen wird: aus dem Aufruf wird
`movn x0, #37`, also x0 = -38 = -ENOSYS. Betrifft ld-linux-aarch64.so.1 und libc.so.6 (aarch64).
Aufruf: python3 patch_glibc.py <Datei> … (ändert die Dateien, meldet die Stellen; ohne Treffer Fehler)
"""
import struct
import sys

SVC = 0xD4000001
ENOSYS = 0x928004A0  # movn x0, #37
CALLS = {99: "set_robust_list", 293: "rseq"}


def patch(path: str) -> int:
    b = bytearray(open(path, "rb").read())
    hits = 0
    for off in range(0, len(b) - 3, 4):
        if struct.unpack_from("<I", b, off)[0] != SVC:
            continue
        # rückwärts den letzten Befehl suchen, der x8/w8 schreibt
        for k in range(1, 9):
            o = off - 4 * k
            if o < 0:
                break
            w = struct.unpack_from("<I", b, o)[0]
            if w & 0x1F != 8:
                continue
            if w & 0x7FE00000 == 0x52800000:  # movz x8/w8, #imm
                nr = (w >> 5) & 0xFFFF
                if nr in CALLS:
                    struct.pack_into("<I", b, off, ENOSYS)
                    hits += 1
                    print(f"{path}: {CALLS[nr]} @ {off:#x}")
            break
    open(path, "wb").write(b)
    return hits


if __name__ == "__main__":
    for p in sys.argv[1:]:
        if patch(p) < 2:
            sys.exit(f"{p}: set_robust_list/rseq nicht gefunden")
