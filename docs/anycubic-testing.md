# Testing Anycubic printers (LAN Mode) – experimental

Plateful can talk to Anycubic printers with their **original firmware** over the printer's own **LAN Mode**:
no Anycubic cloud, no Home Assistant, no rooting. It is meant for the **Kobra S1 and S1 Max** first. The Kobra 3,
Kobra 4 and Kobra X use the same protocol and may work too.

**This is experimental.** We built it from the protocol the community documented and tested it against recorded and
rebuilt printer messages, but not on a real printer. Your test tells us what works. Thank you!

## What you need

- An Anycubic Kobra S1 or S1 Max (or Kobra 3 / 4 / X) with current firmware, on the same network as Plateful.
- Plateful from the test release (server, Mac app or Android app).
- Optional but very helpful: Python 3.10 or newer on a computer in the same network, for the diagnostic script.

## 1. Turn on LAN Mode

On the printer's screen: **Settings → Network → LAN Mode**, turn it on and confirm.

> While LAN Mode is on, the printer **disappears from the Anycubic cloud and the Anycubic app** (and remote access
> through them). Everything on the printer's own screen keeps working. To go back, turn LAN Mode off with the same
> switch.

Write down the printer's IP address (Settings → Network). Best: reserve it in your router so it doesn't change.

## 2. Add the printer in Plateful

1. **Printers → +** (or the first-start assistant). The network search should list the printer as Anycubic. If it
   says "not in LAN mode", check step 1. If it isn't listed, choose **Enter manually** and type the IP address.
2. Pick the **model** (the slicer profile):
   - **Kobra S1:** "Anycubic Kobra S1 0.4 nozzle".
   - **Kobra S1 Max:** the slicer bundled with Plateful (Orca 2.4.1) has no S1 Max profile yet. Export the printer
     profile **"Anycubic Kobra S1 Max 0.4 nozzle"** from Anycubic Slicer Next or a recent OrcaSlicer (select the
     printer, then *File → Export → Export Preset Bundle*, or export just the printer preset as JSON) and import it in
     Plateful under **More → Profiles**. It then shows up as a model and Plateful connects to it over LAN Mode.
     Leave a note if the import does not work for you: as a stop-gap you can pick the Kobra S1 profile, but its
     build volume is smaller.
3. Leave **Rinkhals firmware** off (only for printers running Rinkhals; then Plateful uses Moonraker instead).
4. **Connect.** Nothing else to enter: Plateful fetches the sign-in from the printer itself. An error "LAN Mode is off"
   means step 1 is missing.

## 3. What to test

Please go through what you can and note what happens (screenshots welcome):

| # | Test | What should happen |
|---|---|---|
| 1 | Printer page while idle | Status "Ready", nozzle, bed and (S1 / S1 Max) chamber temperature, close to the printer's screen |
| 2 | Chamber light switch | The light goes on and off; the switch shows the real state |
| 3 | Camera | The live picture appears after a few seconds. It needs ffmpeg: the Plateful server (Docker image) has it; in the apps the camera may stay dark |
| 4 | ACE slots | Each ACE slot with material and colour as on the printer; empty slots as empty; with two ACEs slots A1–A4 and B1–B4 |
| 5 | Set a temperature while idle | The printer heats to it (set it back to 0 afterwards) |
| 6 | **Small one-colour print** (e.g. Print a test model) | Upload, the printer starts, progress, layers and remaining time move; the job shows as finished |
| 7 | Pause, resume, cancel during a print | The printer pauses, resumes, stops |
| 8 | Speed and fans during a print | The printer takes the new speed (silent / normal / sport) and fan speed |
| 9 | **Small two-colour print** with the ACE | Before starting, Plateful lets you assign each filament to an ACE slot; the printer uses those slots |
| 10 | With two ACEs (if you have them): a print using a slot of the **second** ACE | Tells us whether the slot numbering counts on across the second ACE |
| 11 | An error on purpose (e.g. pause from the printer's screen) | Plateful shows the paused state and the reason |

Things Plateful does not do with Anycubic yet: jogging the axes, console and macros, loading/unloading filament from
Plateful, timelapses, skipping objects.

## 4. Run the diagnostic script (read only)

The script `tools/anycubic_probe.py` (in the test release, or in the repository) records what your printer reports, so
we can compare it with what Plateful expects. It **only reads**: it asks the printer for its state and listens. It
sends no command that changes anything (no print, pause, light, temperature, camera or ACE command).

Before it writes the file, it removes IP and MAC addresses, the serial number, device ids, sign-in data, upload
tokens and your file names. Open the file and check it yourself if you like (it is plain JSON).

```bash
python3 -m pip install paho-mqtt
python3 anycubic_probe.py 192.168.1.50
```

Replace the address with your printer's. It listens for 5 minutes (`--seconds 600` for longer, `--out name.json`
for another file name) and writes `anycubic-probe-<date>-<time>.json` in the current folder.

Most useful are two runs:

1. With the printer **idle**, ACE(s) attached, while you load or change a slot on the printer's screen.
2. During a **short two-colour print** started from Plateful or the printer (let it run through a filament change).

## 5. What to send us

- The JSON file(s) from the diagnostic script.
- Printer model, firmware version (Settings → About), ACE type (ACE Pro / ACE 2) and how many.
- Which tests from the table worked and which didn't, with what you saw.
- Plateful's log if something failed (server: `docker logs plateful-backend`).

Please don't send screenshots that show your IP address, serial number or the printer's network settings unless you
are fine with that.

## Background

The LAN Mode protocol (discovery on port 18910, a signed sign-in, MQTT over TLS on port 9883, HTTP-FLV camera on
18088) was worked out by the [anycubic_ha_local](https://github.com/chrisfore/anycubic_ha_local) project (AGPL-3.0)
and the [anycubic-lan](https://github.com/Nino6689/anycubic-lan) library (MIT). Plateful's driver is
`backend/app/printers/anycubic.py`.
