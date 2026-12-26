# Adding a printer

How Plateful learns a new printer: a new **model** of a known system (e.g. another Klipper printer) is a catalog
entry or just an Orca profile; a new **printer system** (a new way to talk to printers) needs an adapter. Everything
else asks for **capabilities** instead of checking `protocol == …` or a model id. This guide is a start and grows
with the next printer system. The layers, rules and modules of the backend: [architecture.md](architecture.md).

## Capabilities

A printer's capabilities come from two places and are put together by `manager.capabilities_for()`
(`backend/app/printers/manager.py`):

| Where | What | Examples |
|---|---|---|
| model: `catalog.capabilities()` (`backend/app/engine/catalog.py`) | what the printer profile says | `bed_size`, `gcode_flavor`, `auto_flow_dynamics`, `tool_offset` |
| connection: `Adapter.CAPS` and `Adapter.capabilities()` (`backend/app/printers/base.py`) | what the printer system can do, and what the connected printer reports | `can_remap`, `bed_level_option`, `timelapse_option`, `timelapse_default`, `manual_lanes`, `filament_system`, `filament_swap` (spool swaps during the print: `live` or `pause`), `spool_link`, `plateful_books_usage`, `rfid_vendor`, `skip_objects`; the controls of the printer page: `temp_control`, `fan_control`, `speed_levels`, `jog`, `gcode_console`, `macros`, `filament_load`, `filament_unload`, `timelapses`, `experimental` |

The meaning and default of every connection key is in `CAPABILITIES` in `base.py`. The API delivers them:

- `GET /api/printers` and `GET /api/printers/{id}`: `capabilities` of each printer (connected state included,
  e.g. a QIDI Box or a U1 the printer reported).
- `GET /api/catalog`: `capabilities` per model, as a printer of it would have before it's connected.

Code outside `printers/` (slicing, spools, timelapses, calibration, maintenance, and the frontend) asks
`manager.capabilities(printer_id)`, `adapter.capabilities()` or `catalog.capabilities(model_id)`. Checks of the
protocol stay in `printers/`, in `engine/machines.py` / `engine/catalog.py` (which system a model uses) and in the
printer picker when adding one. A new capability: add it to `CAPABILITIES` with a comment and to `Capabilities` in
`printers/types.py` (and `frontend/src/lib/types.js`), set it in the adapters that have it, use it where the
protocol was checked before, and add it to `backend/tests/test_capabilities.py`.

## A new model of a known system

- Usually nothing: every printer Orca has a profile for can be picked (`orca:<machine>`), and imported printer
  profiles work as `user:<id>`. `engine/machines.py` picks the system by vendor (`protocol_for`).
- A built-in model with hand-picked quality levels, build plates and filament vendor: an entry in `catalog.MODELS`.
  `"toolchanger": True` marks a toolchanger (tool offset after a hotend swap). Bambu models also need their code in
  `BAMBU_MODEL_IDS` / `BAMBU_MODEL_CODES`.
- Power draw for the electricity cost: `POWER_W` / `POWER_W_BY_NAME`.

## A new printer system

1. **Adapter** in `backend/app/printers/<name>.py`: a subclass of `Adapter` (`base.py`) with `protocol = "<name>"`.
   It keeps the connection and delivers the uniform state (`PrinterState` with its `Tool`s, `Temps` …, in
   `printers/types.py`; build it from `empty_state()`): `start`, `stop`,
   `send_job`, `command`, and what the printer can do of `control`, `skip_objects`, `timelapses`, `console`,
   `camera`, `set_filament`, `check_mapping`, `check_ready`. Methods it doesn't support keep the default
   (`not_supported`). Annotate with the types of `printers/types.py` (`JSON` for raw printer data): mypy checks
   `app/printers/` strictly (`cd backend && .venv/bin/mypy`), and a key the types don't know yet is added there
   and in `frontend/src/lib/types.js`.
2. **Capabilities**: `CAPS` with the values that differ from `CAPABILITIES`; override `static_capabilities()` for
   values that depend on the model and `capabilities()` for values the connected printer reports.
3. **Register** the adapter in `ADAPTERS` (`printers/manager.py`).
4. **Database**: the `printers.protocol` column has a `CHECK` list; add the protocol with a migration in
   `backend/app/migrations/` (see `20261218_anycubic_protocol.sql`).
5. **Models**: `machines.protocol_for()` (which Orca vendors/machines use the system), optionally
   `protocols_for()` when a model can be reached two ways.
6. **Adding and finding**: the check when adding (`_check` in `printers/api.py`, sign-in or a probe) and, if the
   printer can be found in the network, a scan in `printers/discovery.py`.
7. **Frontend**: the fields for adding (`AddPrinter.svelte`, `lib/onboarding.js`) and the texts in both locales.
   The rest comes from the capabilities: the printer pages ask them through `frontend/src/lib/printer.js`.
8. **Tests**: a fake printer (see `tests/test_moonraker_ws.py`, `tests/test_anycubic.py`) for state and start,
   the capabilities in `tests/test_capabilities.py`, and the adapter's state in `tests/test_printer_types.py`. Never start a real printer from a test.
9. A short test guide for owners of the printer in `docs/` (see `qidi-testing.md`, `anycubic-testing.md`).
