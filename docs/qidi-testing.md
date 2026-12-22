# Testing the QIDI Box (QIDI Plus4, Q2, Max4) – experimental

QIDI printers run Klipper with Moonraker, so Plateful already talks to them like to any Klipper printer. With a
**QIDI Box** attached, Plateful now also reads the box's slots (lanes) and tells the printer which slot each
filament of a print comes from.

**This is experimental.** It was built from the files of QIDI's stock firmware and tested against simulated
printer answers, not on a real printer. Your test tells us what works. Thank you!

The code started from the community pull request #102; thanks to its author.

## What Plateful does

- **Reading the slots:** the box state comes from Klipper's `save_variables` (`enable_box`, `box_count`,
  `slot<n>`, `filament_slot<n>`, `color_slot<n>`, `vendor_slot<n>`). Material, colour and vendor numbers are looked
  up in the printer's `config/officiall_filas_list.cfg`. Plateful shows the slots as **1A … 1D, 2A …** like the
  printer's screen. Without a box (or with the box switched off) the printer behaves as before.
- **Print start:** right before the start Plateful sends `SAVE_VARIABLE VARIABLE=value_t<n> VALUE='slot<m>'` for
  each filament used, then starts the print normally.

> **The mapping is stored in the printer.** `SAVE_VARIABLE` writes to the printer's variables file, so the
> assignment stays after the print, also for prints you later start on the printer's screen, until something
> sets it again (Plateful, QIDI Studio or the screen).

## What you need

- A QIDI Plus4, Q2 or Max4 with stock firmware and a QIDI Box, on the same network as Plateful.
- Slicer profile: the Plus4 ("Qidi X-Plus 4") and Q2 are built in. For the **Max4** there is no profile in
  Plateful's slicer yet: export it from a current OrcaSlicer or QIDI Studio and upload it under
  **More → Profiles**.

## How to test

1. Add the printer (Printers → +, or enter the IP address; Moonraker port 7125).
2. Open the printer page. You should see the note that the QIDI Box is experimental and one slot per box lane with
   the material and colour set on the printer. Load or change a spool on the printer: the slot should update within
   a second or two.
3. Slice a multi-colour print, assign the colours to slots and start it. Check that the printer uses the slots you
   chose.
4. Tell us what you saw: an issue with the printer model, firmware version, what worked and what didn't. A copy of
   `printer_data/config/saved_variables.cfg` (it contains no secrets) helps a lot.

## Known limits

- Remaining filament and RFID data are not read; the slots show material, colour and vendor only.
- Setting a slot's filament from Plateful is not supported yet (use the printer's screen).
- At most 16 filaments per print (`value_t0` … `value_t15`).
