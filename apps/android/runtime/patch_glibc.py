"""glibc for Android apps: set_robust_list and rseq return ENOSYS right away.

Android restricts the system calls of apps with seccomp. These two are missing from the list (Bionic doesn't use
them), and calling one kills the process with SIGSYS ("Bad system call"). glibc calls both at every program
and thread start, but copes with ENOSYS (then without the robust mutex list or without rseq).
The patch hits each `svc #0` before which x8 is loaded with the number of the call: the call becomes
`movn x0, #37`, so x0 = -38 = -ENOSYS. Affects ld-linux-aarch64.so.1 and libc.so.6 (aarch64).
Usage: python3 patch_glibc.py <file> … (changes the files, reports the places; error if nothing matched)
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
        # search backwards for the last instruction that writes x8/w8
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
            sys.exit(f"{p}: set_robust_list/rseq not found")
