"""Packs the runtime (inside.sh) for the APK.

Inside an app, Android only runs program code that lies in the APK under lib/<abi>/ and is named lib*.so (the data
folder is not executable). Everything executable therefore goes there, under fixed names:
  libold.so   loader for Orca (glibc of the GNOME runtime)    liborca.so    Snapmaker Orca
  libpld.so   loader for Python (glibc of Ubuntu)            libpython.so  Python
  libzN.so    all libraries and Python extensions
libmap.txt says for each libzN.so under which name the app creates a link (o/… Orca, p/… Python,
py/… extension in the Python tree). The rest goes into assets/ as a ZIP.
Usage: python3 pack.py <build folder> <output>
"""
import pathlib
import shutil
import sys
import zipfile

W, OUT = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
LIB, ASSETS = OUT / "lib" / "arm64-v8a", OUT / "assets"
for d in (OUT / "lib", ASSETS):
    shutil.rmtree(d, ignore_errors=True)
LIB.mkdir(parents=True)
ASSETS.mkdir(parents=True)
mapping = []


def lib(src: pathlib.Path, target: str) -> None:
    name = f"libz{len(mapping) + 1}.so"
    shutil.copy2(src, LIB / name)
    mapping.append(f"{name}\t{target}")


shutil.copy2(W / "orca/ld-linux-aarch64.so.1", LIB / "libold.so")
shutil.copy2(W / "orca/snapmaker-orca", LIB / "liborca.so")
shutil.copy2(W / "pylib/ld-linux-aarch64.so.1", LIB / "libpld.so")
shutil.copy2(W / "python", LIB / "libpython.so")
for f in sorted((W / "orca/lib").iterdir()):
    lib(f, "o/" + f.name)
for f in sorted((W / "pylib").iterdir()):
    if not f.name.startswith("ld-linux"):
        lib(f, "p/" + f.name)


def zipdir(src: pathlib.Path, name: str, native: str | None = None) -> None:
    with zipfile.ZipFile(ASSETS / name, "w", zipfile.ZIP_DEFLATED, compresslevel=9, strict_timestamps=False) as z:
        for f in sorted(src.rglob("*")):
            if f.is_dir():
                continue
            rel = f.relative_to(src).as_posix()
            if native and (f.suffix == ".so" or ".so." in f.name):
                lib(f, f"{native}/{rel}")
            else:
                z.write(f, rel)


zipdir(W / "py", "py.zip", native="py")
zipdir(W / "profiles", "profiles.zip")
zipdir(W / "handy_models", "handy_models.zip")
zipdir(W / "zoneinfo", "zoneinfo.zip")
(ASSETS / "libmap.txt").write_text("\n".join(mapping) + "\n")
shutil.copy2(W / "runtime.txt", OUT / "runtime.txt")
mb = sum(f.stat().st_size for f in LIB.iterdir()) / 1e6
print(f"{len(mapping) + 4} Programme/Bibliotheken ({mb:.0f} MB), Assets "
      f"{sum(f.stat().st_size for f in ASSETS.iterdir()) / 1e6:.0f} MB")
