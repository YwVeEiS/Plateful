<p align="center">
  <img src="docs/icon-full-1024.png" width="128" alt="Plateful icon">
</p>

<h1 align="center">Plateful</h1>

<p align="center">
  <b>3D printing, as simple as it should be.</b><br>
  A self-hosted slicer in your browser and one control center for every printer in your home,
  powered by Snapmaker Orca (OrcaSlicer).
</p>

---

Plateful is a web app you run on your own server. Drop in a model, pick a printer and the colors, and print. Slicing
runs on the real OrcaSlicer engine, either on your server or on your phone, tablet or Mac. The same interface
shows all your printers with live cameras, plus the queue, your filament spools and statistics.

You can use the web app in any browser (it can be installed as a PWA), the **Mac app** or the **Android app**.

<p align="center">
  <img src="docs/screenshots/layers.png" alt="Layer preview of a sliced multi-color model, colored by filament">
</p>

<p align="center">
  <img src="docs/screenshots/mobile.png" alt="Plateful on a phone: printers, printer page with live camera, library and layer preview">
</p>

<details>
<summary>More screenshots</summary>

| Print flow | Painting |
|---|---|
| ![Print flow with printer, color mapping and estimated time](docs/screenshots/print.png) | ![Painting colors directly on the model](docs/screenshots/paint.png) |

</details>

> [!WARNING]
> Plateful controls real machines: it heats nozzles and beds, moves axes and starts prints. Use it at your own risk
> and keep an eye on your printers. See the [disclaimer](#disclaimer).

## Highlights

### 📱 Real slicing on Android, fully on the device

The Android app ships the complete OrcaSlicer engine and the Plateful backend **inside the app**. It needs no
server, no cloud and no internet connection:

- **Local mode:** Plateful runs entirely on your phone or tablet, with its own library, printers and statistics.
  You can slice a model on the couch and send it to the printer over your Wi-Fi.
- **Slice on this device:** you stay connected to your Plateful server (the library, queue and printers stay
  there), but your phone does the slicing. A fast phone takes the load off a small home server.

How it works: the app bundles the Linux build of Orca and Python with their own glibc and starts them through
glibc's loader. It works around Android's seccomp filter and strips the GUI libraries that Orca never needs for
slicing. On a recent Android tablet, a three-plate project with 300 layers slices in about 4 seconds. The details
are in [apps/android/README.md](apps/android/README.md).

### Everything else

- **Printers:** Klipper printers with Moonraker, Bambu Lab printers in LAN mode, Prusa printers with PrusaLink
  (untested so far) and, experimental, Anycubic Kobra S1 / S1 Max (and Kobra 3, 4, X) in LAN Mode
  ([test guide](docs/anycubic-testing.md)), experimental, the QIDI Box on QIDI Plus4 / Q2 / Max4
  ([test guide](docs/qidi-testing.md)), tested with a Snapmaker U1,
  Bambu Lab P1S and X1C. Every printer the slicer has a profile for can be picked as the model, one entry per nozzle
  size, and you can import your own printer profiles from Orca. Plateful finds printers on your network. You get the live camera, temperatures, fans, speed, filament load/unload, jog controls, console, macros
  and timelapses.
- **Timelapse gallery:** after each print Plateful copies its timelapse from the printer to the server and links it
  to the print (More → Timelapses). Star a video to keep it forever; the others are deleted after 90 days or when
  the gallery grows beyond 20 GB. Bambu P1/A1 videos are converted to MP4 with ffmpeg.
- **Queue and multiple plates:** each printer has its own queue. Multi-plate 3MF projects are sliced in one go and
  printed one after another. Before the next print starts, Plateful asks "Is the plate clear?".
- **Edit in 3D:** move, rotate, lay on face, scale, arrange, center, fill the plate with copies and cut. You can add
  modifier volumes, negative parts, text and height ranges.
- **Paint on the model:** colors (up to 16 filaments), support enforcers and blockers, and seam painting. The triangle
  subdivision is the same as in Orca. Existing paint from Bambu Studio or Orca is kept. Mixed colors use Snapmaker's
  "Color Mixing".
- **Profiles:** basic settings (quality, supports, brim, strength) and about 30 advanced Orca settings. You can pick
  any of Orca's process and filament profiles for your printer when you prepare a print, or use your own, imported
  straight from Orca or Bambu Studio.
- **Layer preview** after slicing, colored by feature or by filament.
- **Library and import:** all your models with thumbnails and "print again". Open links from Printables, MakerWorld
  and direct URLs, search Printables, and share links and files from other apps. Links from Snapmaker Space and
  MakerOnline show the model and how to get its files there (both sites only hand them out after you sign in).
- **Test models:** "Print a test model" offers the models that come with Orca (3DBenchy, Orca Cube, Voron Design
  Cube, tolerance test, stringing test and more), read from the slicer installation, with rendered previews.
- **Spools:** works with [Spoolman](https://github.com/Donkie/Spoolman). Spools with an RFID tag are created
  automatically, and usage and cost are booked after every print.
- **Statistics and history:** prints, success rate, time, filament and cost per printer.
- **"Something went wrong?" help:** tap the picture that looks like your failed print and get one concrete change
  for the next print of that model (before → after), plus tips. Material values can also go into the slot's own
  filament profile.
- **AI failure detection:** spaghetti detection with the self-hosted Obico ML API. It notifies you or pauses the
  print.
- **Push notifications** when a print finishes or needs attention.
- **Accounts:** invite links, admin and user roles, and access keys for other programs.
- **MCP server** that lets AI assistants check printers, slice and print, with your confirmation.
- English and German, light and dark mode, ten accent colors.

## Contents

- [Quick start (Docker)](#quick-start-docker)
- [First steps](#first-steps)
- [Connecting printers](#connecting-printers)
- [HTTPS and remote access](#https-and-remote-access)
- [Optional services](#optional-services)
- [Apps](#apps)
- [Configuration](#configuration)
- [Updating, data and backups](#updating-data-and-backups)
- [Architecture](#architecture)
- [Development](#development)
- [MCP server](#mcp-server)
- [Disclaimer](#disclaimer)
- [License](#license)

The full user guide is in the [wiki](https://github.com/YwVeEiS/Plateful/wiki).

## Quick start (Docker)

**Requirements**

- A Linux server (x86_64) with Docker and Docker Compose. The slicer engine is only available for x86_64 Linux.
- Host networking. Plateful finds printers via SSDP/mDNS and talks to them directly. Docker Desktop on macOS and
  Windows does not fully support host networking, so use a Linux machine such as a NAS or a mini PC.
- About 3 GB of disk space for the images, plus space for your models and slices.
- Ports **8320** (web app) and **8321** (backend) must be free.
- Your printers on the same network.

**Install**

```bash
mkdir plateful && cd plateful
curl -O https://raw.githubusercontent.com/YwVeEiS/Plateful/main/docker-compose.yml
docker compose up -d
```

Open `http://<your-server>:8320`. The setup assistant asks for your language and creates the first account, which
becomes the admin. It also lets you name your instance and pick an accent color.

All data (database, models, slices, backups) is stored in `./plateful-data` next to the compose file.

If you use a NAS or a home server UI (Portainer, Unraid, TrueNAS, CasaOS …), import
[`docker-compose.yml`](docker-compose.yml) as a stack or app and change the volume path to a folder on your storage.
Keep `network_mode: host`.

**Build from source instead**

```bash
git clone https://github.com/YwVeEiS/Plateful.git && cd Plateful
docker compose -f docker-compose.build.yml up -d --build
```

The first build takes a few minutes. It downloads Snapmaker Orca, checks its checksum against GitHub and builds the
web app.

## First steps

1. **Add a printer** (admins only): Printers → Add printer. Plateful scans your network. If a printer is not found,
   enter its IP address. See [Connecting printers](#connecting-printers).
2. **Print:** go to Print and drop a file (STL, 3MF, OBJ or ZIP), paste a link or type a search term. Then choose
   the printer, assign each color to a tool or AMS slot, and pick the settings and the build plate. Plateful slices
   automatically after every change and shows the time, weight and cost. Finally choose **Print**, **Queue** or
   **Upload only**.
3. **Invite others:** More → Users & invites creates single-use invite links (user or admin, valid for 1, 7 or 30
   days). Admins can also create password reset links.
4. **On your phone:** open the address in the browser and add it to your home screen, or install the
   [Android app](#android-app). On iPhone and iPad, push notifications only work from the home screen web app over
   HTTPS.

## Connecting printers

| Printer | Connection | What you need |
|---|---|---|
| Snapmaker U1 | Moonraker, port 7125 | nothing, it is found automatically |
| Other Klipper printers | Moonraker, port 7125 | pick the model (and nozzle size) when you add it |
| Bambu Lab P1S | MQTT 8883 + FTPS 990 (TLS) | **LAN mode with developer mode** enabled, serial number and access code |
| Bambu Lab X1C | like the P1S, camera via RTSPS 322 | additionally turn on "LAN Mode Liveview" on the printer |
| Prusa (MK4/MK4S, CORE One, XL, MINI, MK3.5, MK3S) | PrusaLink, HTTP port 80 | PrusaLink on, its password (user `maker`) or the API key of older versions; a USB stick in the printer |

For Bambu Lab printers:

1. On the printer, go to Settings → Network and turn on **LAN Only** mode and **Developer mode**. In cloud mode the
   printer rejects jobs from third-party software.
2. Write down the **access code** (8 characters, on the same screen) and the **serial number** (Settings → Device).
3. Enter both in Plateful when you add the printer. The access code is stored on your server and never shown again.

Bambu printers accept only a few MQTT connections at a time. If a printer shows as unreachable, close Bambu Studio,
the Bambu Handy app and any other tool connected to it.

**Printer model and nozzle.** The model decides which slicer profile Plateful uses. Search for your printer when you
add it; there is one entry per nozzle size. When you swap the nozzle, change the model in the printer settings. If
your printer isn't listed or you have tuned it, export the printer profile from Orca and import it under More →
Profiles; it then shows up as a model. Connection details and API keys in the file are not kept.

Plateful reads the nozzle from the printer where it can: Bambu printers report size and type, Klipper printers the
size from their config. If the reported size doesn't match the model, the printer settings offer the matching model.
The nozzle type (brass, stainless, hardened) is set in the printer settings; Auto uses what the printer reports, else
the profile. Plateful passes it to the slicer and warns before printing a carbon or glass fibre filament through a
nozzle that isn't hardened. High Flow nozzles can't be set yet (the bundled Orca version has no setting for them).

**Other Klipper printers** get the live view, temperatures, camera, jog controls, console and macros like the U1.
Plateful uploads the G-code and starts it with Moonraker's normal print start, so your `PRINT_START` macro runs as
usual. Filament n goes to extruder n; tool mapping, RFID filament and the bed levelling and timelapse switches are
U1 features. Only the U1, P1S and X1C are tested so far; reports for other printers are very welcome.

**Prusa printers** connect over PrusaLink, the local web interface of the printer. Plateful shows status,
progress, temperatures and the nozzle size, uploads the G-code to the USB stick (or PrusaLink's own storage) and
starts it, and can pause, resume and cancel. Camera, jog controls, console and timelapses aren't available over
PrusaLink. Plateful was written against Prusa's API description and has not been tried on a real Prusa yet, so
please report what works and what doesn't.

## HTTPS and remote access

Plateful is meant for your own network. For HTTPS, put a reverse proxy (Caddy, Traefik, Nginx Proxy Manager, plain
nginx …) in front of port 8320:

- forward WebSockets (path `/ws`),
- allow large uploads (for nginx: `client_max_body_size 1g;`),
- pass `X-Forwarded-Proto`, so login cookies are marked `Secure`.

Example with Caddy:

```caddy
plateful.example.com {
    reverse_proxy 127.0.0.1:8320
}
```

Push notifications and some browser features only work over HTTPS. To reach Plateful from outside your home, use a
VPN (for example WireGuard or Tailscale) instead of exposing it to the internet.

## Optional services

### Spoolman (filament spools)

Run [Spoolman](https://github.com/Donkie/Spoolman) and enter its address under More → Plateful settings → Spools (or
set `SPOOLMAN_URL`). Plateful then:

- creates spools for Bambu RFID tags and Snapmaker U1 cards automatically,
- lets you assign spools without a chip to a slot,
- books usage and cost after every print,
- warns you when a spool won't be enough.

### AI failure detection (Obico ML API)

During a print, Plateful sends a camera frame to a self-hosted
[Obico](https://github.com/TheSpaghettiDetective/obico-server) ML API every 20 seconds. If the frame looks like
spaghetti, you get a notification, and if you want, the print is paused. Nothing leaves your network.

1. In `docker-compose.yml`, set `ML_API_TOKEN` of the `ml-api` service to a long random value and start it with the
   profile `detect`: `docker compose --profile detect up -d`. It builds the CPU image from
   `ml_api/Containerfile.cpu` in the obico-server repository. The old `thespaghettidetective/ml_api` image on
   Docker Hub is from 2019, so don't use it.
2. In Plateful, go to More → Plateful settings → Failure detection and enter `http://<your-server>:3333` and the
   token. "Test" grades a real camera frame.
3. Printers you add from then on watch and pause by default (sensitivity normal). Printers added before keep their
   setting: on the printer page, open Failure detection and choose "Just tell me" or "Pause", plus a sensitivity
   (relaxed, normal or strict).

On a hit, the notification shows the camera frame with "Resume (false alarm)" and "Cancel" (Android app and
Chrome). The printer page shows the same frame with the boxes the detection saw. A false alarm makes the detection
one step more relaxed for the rest of that print. Under Failure detection → Recent hits you find the frames of the
last 30 days (at most 500 MB) and can mark each one as real or false alarm. Prusa printers have no camera over
PrusaLink, so there is no detection for them. In the apps without a server (local mode), the detection only runs while
the app is running.

The ML API fetches the frame from Plateful itself (port 8321 on your LAN). Use the server's LAN address here, not a
domain behind an access list.

## Apps

The apps show the same web app as the browser, so interface updates arrive without a new app version. Downloads are
on the [Releases](https://github.com/YwVeEiS/Plateful/releases) page.

### Android app

- Requires arm64 and Android 10 or newer.
- On first start, enter your server address **or** choose **Local on this device**.
- **Local mode:** Plateful and Orca run on the device. While they run, Android shows a "Plateful is running locally"
  notification with a Stop button.
- **Slice on this device** (with a server): More → Slicing → On this device.
- You can share links and 3MF/STL/OBJ/ZIP files from other apps to Plateful, and sign in to MakerWorld inside the
  app.

To install, download the APK from the Releases page and open it. Allow installing from your browser or file manager
when Android asks. The APK is about 87 MB and takes about 200 MB once installed.

### iPhone and iPad app (preview)

- Requires iOS/iPadOS 16.4 or newer. Connects to your server; local mode is planned.
- Slicer buttons on MakerWorld and Printables open the model in Plateful; 3MF/STL/OBJ/ZIP files opened with
  Plateful are added to your library.
- There is no App Store build yet: build it yourself with Xcode, see [apps/ios/README.md](apps/ios/README.md).

### Mac app

- Requires Apple silicon (arm64).
- On first start, enter your server address or choose **Local on this computer**. In local mode the app downloads
  Snapmaker Orca 2.4.2 from GitHub the first time and checks its checksum.
- **Change server:** menu Plateful → Change Server … (⌘⇧K).
- **Slicer buttons:** "Open in Bambu Studio" on MakerWorld, "PrusaSlicer" on Printables, "Open in Snapmaker Orca" on
  Snapmaker Space and `orcaslicer://` links can open Plateful. Turn this on with menu Plateful → Slicer Buttons Open Plateful.

To install, download `Plateful-mac-arm64.zip`, unzip it and move `Plateful.app` to `/Applications`. The app is not
notarized, so macOS blocks the first start. Open System Settings → Privacy & Security and click **Open Anyway**, or
run `xattr -dr com.apple.quarantine /Applications/Plateful.app`.

### Windows and Linux

The desktop app is built with Tauri 2, so Windows and Linux builds are possible
(`cd apps/tauri && npx tauri build`). Local mode has code for both, but it is untested and there are no build scripts
yet. Until then, use the web app in your browser.

### Building the apps yourself

> **Change the app ID before you build.** The source uses the placeholder `com.example.plateful`. Use your own
> reverse-domain ID, for example `io.github.yourname.plateful`. Two apps with the same ID but different signing keys
> cannot be installed over each other.

**Android** (on macOS or Linux; no Gradle, the build uses the SDK tools directly):

```bash
# once: Android SDK build-tools 35 + platform android-35, JDK 17+, Docker with arm64 support
# macOS: brew install colima docker openjdk@21 && brew install --cask android-commandlinetools
#        sdkmanager "build-tools;35.0.0" "platforms;android-35" && colima start --arch aarch64
PLATEFUL_APP_ID=io.github.yourname.plateful apps/android/build.sh
```

The result is `apps/android/build/Plateful.apk`. Add `--install <device>` to install it via adb. The first build also
builds the Orca + Python runtime in Docker, which downloads about 1.5 GB and takes a few minutes.

The APK is signed with `~/.android/plateful.keystore`, which is created on the first build. **Back it up:** an update
signed with a different key can only be installed after uninstalling the app, and that deletes the local data.

Other variables:

- `PLATEFUL_VERSION_CODE`: must increase with every update,
- `PLATEFUL_KEYSTORE`: path to a different keystore,
- `DEBUG=1`: turns on WebView debugging via `chrome://inspect`.

**Mac** (needs Rust, Node.js 20+ and Python 3.13):

```bash
cd apps/tauri && npm install && cd ../..
PLATEFUL_APP_ID=io.github.yourname.plateful apps/tauri/local/build-mac.sh
```

The result is `apps/tauri/src-tauri/target/release/bundle/macos/Plateful.app` (about 40 MB). With `ORCA_BUNDLE=1`,
Orca is built into the app for offline use. The app is then about 530 MB, and the build needs Snapmaker Orca in
`/Applications`. Instead of the environment variable, you can also set `identifier` in
`apps/tauri/src-tauri/tauri.conf.json`.

## Configuration

Backend environment variables (all optional):

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8321` | Backend port |
| `DATA_DIR` | `/data` | Data folder in the container |
| `TZ` | `UTC` | Time zone |
| `ADMIN_USER`, `ADMIN_PASSWORD` | – | Create this admin account on the very first start (otherwise the setup assistant does) |
| `SESSION_DAYS` | `90` | How long logins stay valid |
| `BACKUP_KEEP` | `14` | Number of daily database backups to keep |
| `SLICE_PARALLEL` | `2` | Number of slicing jobs at the same time |
| `SLICE_TIMEOUT` | `900` | Maximum duration of a slicing job in seconds |
| `MAX_UPLOAD_MB` | `1024` | Largest allowed file |
| `ORCA_MODELS` | `handy_models` next to `ORCA_PROFILES` | Folder with Orca's test models ("Print a test model"); without it the button is hidden |
| `SPOOLMAN_URL` | – | Preset the Spoolman address |
| `DETECT_URL` | – | Preset the Obico ML API address |
| `PLATEFUL_PUSH_SUBJECT` | `mailto:plateful@example.com` | Contact sent to push services (VAPID `sub`) |

Most settings (Spoolman, failure detection, prices, currency) can also be changed in the app under More → Plateful
settings.

## Updating, data and backups

```bash
docker compose pull && docker compose up -d
```

If you built from source: `git pull && docker compose -f docker-compose.build.yml up -d --build`.

Database migrations run automatically on start. Open apps notice the new version and reload once.

`plateful-data/` contains:

- `plateful.db` (SQLite),
- uploaded models, slices and timelapses,
- daily database backups in `backups/`.

The database holds the printers' access codes in plain text, and so do its backups: keep them private.
Timelapse copies of the gallery are in `timelapses/archive/`. Old slice results are removed after 48 hours unless a queued job still needs them. Include the folder in your own
backups.

## Architecture

```
Browser, Mac app or Android app
   │  https://plateful.example.com  (optional reverse proxy → :8320)
   ▼
plateful-webapp   nginx, host network, :8320
   │  serves the web app, forwards /api/ and /ws
   ▼
plateful-backend  FastAPI, host network, :8321
      accounts, live channel, printers (Moonraker, Bambu MQTT/FTPS), slicing with Snapmaker Orca (CLI)
```

The backend runs as one process (printer connections and the queue live in memory): no `--workers` above 1.
Inside the backend: [docs/architecture.md](docs/architecture.md).

| Folder | Contents |
|---|---|
| `backend/` | FastAPI backend (Python 3.12+), SQLite, tests (`pytest`); `app/engine/` slicer and scene, `app/printers/` printer drivers |
| `frontend/` | Web app (Svelte 5, Vite, three.js); texts in `src/lib/locales/` |
| `webapp/` | nginx config and image for the web app container |
| `apps/tauri/` | Desktop app (Tauri 2) with local mode and on-device slicing |
| `apps/android/` | Android app (plain Java, no Gradle) with the Orca + Python runtime |
| `mcp/` | MCP server for AI assistants |

Code comments are mostly in German. The [wiki](https://github.com/YwVeEiS/Plateful/wiki) explains more of the
internals.

## Development

```bash
cd backend && python3.13 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

Run the backend on a Mac with Snapmaker Orca installed:

```bash
cd backend && DATA_DIR=../.devdata \
  ORCA_BIN="/Applications/Snapmaker Orca.app/Contents/MacOS/Snapmaker_Orca" \
  ORCA_PROFILES="/Applications/Snapmaker Orca.app/Contents/Resources/profiles" \
  .venv/bin/uvicorn app.main:app --port 8321 --reload --reload-dir app
```

```bash
cd frontend && npm install && npm run dev
```

Vite forwards `/api` and `/ws` to `127.0.0.1:8321`.

Careful: a dev backend connects to the printers in its database. Bambu printers only accept a few MQTT connections,
so don't point a dev instance at printers that are in use.

Run the tests:

```bash
cd backend && .venv/bin/pytest -q
```

```bash
cd frontend && npm test
```

One test checks that `de.js` and `en.js` have the same keys and placeholders.

Keep the event loop free: printer status, the camera relay and every other request share one event loop, and
anything that blocks it makes all of them hang. An endpoint is only `async def` when it really waits (printer
adapter, subprocess, upload stream, HTTP); otherwise it is a plain `def` and FastAPI runs it in the threadpool. In an
`async` handler, file, zip/3MF, G-code, gzip, hashing and other CPU work goes into `await asyncio.to_thread(...)`
(a sync helper function); small, quick database queries may stay. Futures, tasks and the live hub stay in the event
loop. `backend/tests/test_event_loop.py` runs upload, slice start and queueing of a large 3MF in an event loop in
debug mode and fails when one step blocks it for more than 100 ms (`PLATEFUL_LOOP_TEST_MB=50` for a bigger file).

Layout test (before every PR that touches the frontend): opens every page and the main sheets in phone widths
(320–412 px) with overlong names and checks that the page never gets wider than the screen. It uses mocked API
answers (`frontend/tests/fixtures/`), no backend needed. It runs in Playwright's Chromium if installed
(`npx playwright install chromium`), otherwise in the installed Google Chrome.

```bash
cd frontend && npm run test:layout
```

Direction of the backend imports: infrastructure (`config`, `db`, `auth`, `live`, `hooks`) ← `engine/` and
`printers/` ← services (spools, stats, calibration, …) ← `printing`, `dispatch`, `orders`, `importer`,
`printers/api`. A module that has to react to one above it registers a callback in `app/hooks.py` (e.g. a job
ended, an order changed) instead of importing it inside a function. `backend/tests/test_import_layers.py` checks the
direction, that there are no import cycles and no app imports inside functions. Shared file and slice lookups are in
`app/store.py`.

Adding a printer model or a new printer system, and the printer capabilities the code asks for instead of the
protocol: [docs/adding-a-printer.md](docs/adding-a-printer.md). Layers, important modules, the async rule, types and
how to run it (one process, backups contain the printers' access codes): [docs/architecture.md](docs/architecture.md).

Lint and format (the CI checks the same, so run this before a PR). Backend with `ruff` and `mypy` (settings in
`backend/pyproject.toml`, mypy strict for `app/printers/`), frontend with `prettier` and `svelte-check`, 120 characters per line on both sides:

```bash
cd backend && .venv/bin/ruff check . && .venv/bin/ruff format . && .venv/bin/mypy
```

```bash
cd frontend && npm run format && npm run check
```

`ruff check --fix` repairs many findings by itself; `npm run lint` only checks the formatting without changing files.
The commit that formatted everything once is listed in `.git-blame-ignore-revs`; to hide it in `git blame`:
`git config blame.ignoreRevsFile .git-blame-ignore-revs`.

GitHub Actions: [`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs lint, `pytest`, `npm test`, the build
and the layout test for every pull request on `develop`/`main` and every push to `develop`.
[`.github/workflows/docker.yml`](.github/workflows/docker.yml) builds the Docker images for every
`v*` tag and pushes them to `ghcr.io/<owner>/plateful-backend` and `ghcr.io/<owner>/plateful-webapp`.

## MCP server

`mcp/plateful_mcp.py` (standard library only, stdio) lets AI assistants:

- view printers and the queue,
- upload models and slice them,
- print, pause, resume and cancel.

Starting and cancelling a print require your explicit confirmation. Create a separate account with the user role and
an access key for it (More → Access keys):

```bash
claude mcp add plateful -e PLATEFUL_URL=https://plateful.example.com -e PLATEFUL_TOKEN=plf_… -- python3 /path/to/Plateful/mcp/plateful_mcp.py
```

## Disclaimer

Plateful is a hobby project and is provided **"as is", without warranty of any kind**, as stated in sections 15 and 16
of the [AGPL-3.0](LICENSE).

Plateful sends commands to real hardware. It heats nozzles, beds and chambers, moves axes, loads filament, starts,
pauses and cancels prints, and runs G-code and macros. Sliced files, profiles, automatic actions (queue, failure
detection) and bugs can lead to failed prints or damage. **You use Plateful entirely at your own risk.** To the extent
permitted by law, the authors and contributors are not liable for any damage to printers, other devices, property or
people, for lost material or time, or for any other loss resulting from using Plateful.

- Never leave a running printer unattended unless it is safe to do so.
- Check sliced files and settings before printing, especially with profiles from other printers.
- Third-party firmware, printer modes (such as Bambu LAN/developer mode) and their consequences, including warranty,
  are your responsibility.

## License

Plateful is licensed under the [GNU Affero General Public License v3.0](LICENSE). If you modify Plateful and offer it
to others as a service, you must make your modified source code available.

Plateful runs Snapmaker Orca (OrcaSlicer, AGPL-3.0) as a separate program for slicing. It also uses other open-source
components under their own licenses; see [THIRD_PARTY.md](THIRD_PARTY.md).

Plateful is an independent project and is not affiliated with Snapmaker, Bambu Lab, Anycubic, Printables, MakerWorld, MakerOnline or Obico.
