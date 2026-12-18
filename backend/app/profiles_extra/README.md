# Extra slicer profiles

Printer profiles Plateful ships itself, read next to the engine's profiles (same layout:
`<vendor>/machine/<name>.json`). If the engine brings a profile of the same name, the engine's one wins,
so a file here can be removed once the bundled Orca has it.

A printer here builds on (`inherits`) a printer of the engine and also gets that printer's process and
filament profiles.

| Profile | Built on | Source |
|---|---|---|
| Anycubic Kobra S1 Max 0.4 nozzle | Anycubic Kobra S1 0.4 nozzle | values of the official profile in OrcaSlicer 2.5 (AGPL-3.0), without `retraction_distances_when_cut = 0`, which Snapmaker Orca 2.4.1 and 2.4.2 refuse (the Kobra S1's 18 applies), and `printer_flush_multiplier` (unused by Orca, 1 is its default) |
