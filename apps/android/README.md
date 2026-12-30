# Plateful for Android

A lean Java shell without Gradle. It has a WebView with the start page of the desktop app (`apps/tauri/src`) and a
local mode in which the Plateful backend and Snapmaker Orca run on the device.

```bash
PLATEFUL_APP_ID=io.github.yourname.plateful apps/android/build.sh    # build/Plateful.apk
apps/android/build.sh --install <device>                             # and install it via adb
DEBUG=1 apps/android/build.sh                                        # WebView debuggable via chrome://inspect
```

**Change the app ID before you build:** `PLATEFUL_APP_ID` sets the `applicationId`. The default is the placeholder
`com.example.plateful`. The Java package (`app.plateful`) stays the same, because `aapt2 --rename-manifest-package`
only renames the app.

| Variable | Default | Meaning |
|---|---|---|
| `PLATEFUL_APP_ID` | `com.example.plateful` | App ID (`applicationId`) |
| `PLATEFUL_VERSION_CODE` | 1000 + number of Git commits (`1000` without Git) | `versionCode`, must increase with every update |
| `PLATEFUL_KEYSTORE` | `~/.android/plateful.keystore` | Signing key; created on the first build, the password is stored next to it in `.pass` |
| `ANDROID_HOME`, `JAVA_HOME` | Homebrew paths | Android SDK and JDK |
| `DEBUG` | – | `1` = WebView debugging |

Requirements (macOS):

1. `brew install colima docker openjdk@21` and `brew install --cask android-commandlinetools`
2. `sdkmanager "build-tools;35.0.0" "platforms;android-35"`
3. `colima start --arch aarch64`

On Linux, install the same tools with your package manager and set `ANDROID_HOME` and `JAVA_HOME`.

**Back up the signing key.** An update signed with a different key can only be installed after uninstalling the
app, and that deletes the local data.

## Structure

| File | Purpose |
|---|---|
| `java/…/MainActivity.java` | WebView with the start page at `https://appassets.androidplatform.net/`, file picker, downloads, slicer links (`bambustudioopen://`, `prusaslicer://`, `orcaslicer://`, `snapmaker-orca://`), external pages open in the browser |
| `start/android.js` | replaces the Tauri calls on the start page (`local_start` …) with a message channel to the app. Only the built-in page gets this channel, not the web app from the server |
| `java/…/LocalServer.java` | starts the backend (`backend/local_main.py`) on 127.0.0.1:38321, like `apps/tauri/src-tauri/src/local.rs` |
| `java/…/LocalService.java` | foreground service with a notification while the backend runs; updates the DNS servers |
| `java/…/PrintWatch.java` | foreground service while a printer is busy: progress notification, asks the server for its messages every 10 s (`Notices.java`, `GET /api/push/notices`) and shows them (finished, problem, paused). A WebView has no Web Push and the app no Google push |
| `java/…/NoticeJob.java` | the same messages every 15 minutes while PrintWatch isn't running |
| `java/…/ProgressWidget.java`, `WidgetModel.java` | home screen widget (2×1 to 4×2): progress, remaining time and preview of the running prints from `GET /api/printers/summary`; PrintWatch refreshes it every 10 s while printing, NoticeJob about every 15 minutes otherwise; tap opens the printer's page. Layouts in `res/layout/widget*.xml`, size in `res/xml/widget_info.xml` |
| `java/…/Runtime.java` | sets up the runtime in the app's data folder (`files/rt`, again after every update) |
| `java/…/Share.java` | receives links and files shared from other apps |
| `java/…/MakerWorldLogin.java` | MakerWorld sign-in inside the app |
| `runtime/` | builds Orca and Python for the app (in Docker, see below) |

Local mode stores its data in the app's `files/local` folder (`plateful.db`, files, slices, `server.log`).

## Orca and Python on Android

Android is Linux, but it uses Bionic instead of glibc, and Orca only exists as a Linux program. So the app brings
Linux programs together with their own glibc and starts them through its loader:
`libold.so --library-path rt/o liborca.so --slice …`. Python uses the same loader and glibc with
`--library-path rt/p:rt/o` (`rt/p` only holds the few libraries Orca doesn't have, plus Python's own
`libexpat.so.1`: Orca's copy lacks a symbol that Python's XML parser needs).

- **Sources:** Orca comes from Snapmaker's Flatpak for aarch64 (checksum in `runtime/inside.sh`), and the libraries
  from the GNOME runtime on Flathub. Python 3.12 and the backend packages come from Ubuntu 24.04 and PyPI, like in the
  server image. A PyInstaller bundle doesn't work here: its launcher finds its archive via `/proc/self/exe`, and that
  is the loader in this setup.
- **Only code from the APK can run:** an app may only start or load code that was extracted into its lib folder at
  install time (`lib/arm64-v8a/lib*.so`). `runtime/pack.py` therefore stores all programs and libraries there under
  fixed names (`libzN.so`). `libmap.txt` tells `Runtime.java` under which real name to create a link for each one.
  This is also why Orca can't be downloaded on demand as on the desktop.
- **Seccomp:** Android blocks the system calls `set_robust_list` and `rseq` for apps. glibc calls both whenever a
  program or thread starts, and the process dies with SIGSYS ("Bad system call"). `runtime/patch_glibc.py` patches
  both calls in `ld-linux` and `libc.so.6` so they report "not supported" right away, which glibc handles fine.
- **Smaller:** Orca depends on WebKit, GStreamer, ICU and more, but never uses them for slicing. Orca is built with
  BIND_NOW, so `runtime/stub_libs.py` replaces these libraries with stubs that have the same symbols. This removes 56
  of 146 libraries (272 → 70 MB). All libraries and programs are stripped (`strip --strip-unneeded`). Python gets
  only the app's packages (`backend/requirements-device.txt`, without Web Push) and runs on Orca's glibc,
  libstdc++, OpenSSL and SQLite instead of bringing its own. The profiles of all vendors are included, JSON only
  (no images); `PROFILE_VENDORS=Snapmaker,BBL` packs only those (about 4 MB less, other printers then can't be
  used in local mode). Plus Orca's test models (about 5 MB). The APK is about 87 MB, about 200 MB on the device.
- **No /etc:** under Android, glibc finds neither `/etc/resolv.conf` nor `/etc/hosts` nor `/usr/share/zoneinfo`.
  - The app writes the network's DNS servers to `files/resolv.conf` (`PLATEFUL_RESOLV`), and the backend queries
    them itself (`backend/app/android_dns.py`).
  - Time zones are bundled (`TZDIR`), and certificates come from certifi (`SSL_CERT_FILE`).
  - Orca gets the loader prepended via `ORCA_PREFIX`.

To rebuild the runtime, run `apps/android/runtime/build.sh`. `build.sh` does this itself when the runtime is missing
or one of its inputs has changed (`backend/requirements-device.txt`, the scripts in `runtime/`, `PROFILE_VENDORS`). The runtime build downloads Orca (112 MB), the GNOME runtime (about 1 GB)
and Ubuntu and PyPI packages, and it takes a few minutes. `build/runtime/runtime.txt` lists what is included.

Measured on a Galaxy Tab S8 Ultra (Android 16): a project with 3 plates (300 layers) slices in just over 4 s (Mac M4:
2 s). Orca uses up to 160 MB, the backend about 60 MB.

## Limits

- arm64 only (`arm64-v8a`), Android 10 or newer.
- Android 12 and newer can kill background processes of apps ("phantom processes"). The foreground service keeps the
  backend alive, but slicing in the background can still be interrupted.
- The WebView doesn't support web push notifications.
