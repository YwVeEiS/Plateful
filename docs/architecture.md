# Architecture

A short map of the backend and the rules the code follows. New printer systems: [adding-a-printer.md](adding-a-printer.md).

## Layers

```
routers          printing/, importer, dispatch, orders, printers/api, main
   ↓ import
services         usage, stats, calibration, maintenance, timelapse, push, cameras, learn, …
   ↓
engine/ printers/  slicing, profiles, 3D files │ adapters, manager, types
   ↓
infrastructure   config, db, auth, settings_schema, live, hooks, net, background
```

Imports only go down. A module that has to react to one above it registers a callback in `app/hooks.py` (a job
ended, an order changed) or in `manager.listeners` / `manager.tool_listeners` (a printer's state or the filament in its tools changed).
No import cycles and no app imports inside functions. `backend/tests/test_import_layers.py` checks all of this.

## Important modules

| Module | What |
|---|---|
| `main.py` | FastAPI app, lifespan (start/stop of manager, dispatcher, clients), routers |
| `printers/base.py` | `Adapter` base class, `empty_state()`, `CAPABILITIES` |
| `printers/types.py` | TypedDicts of the adapter boundary: `PrinterState`, `Tool`, `Temps`, `JobOptions`, `Capabilities`, `Camera` |
| `printers/manager.py` | one adapter per printer, the public printer JSON, throttled live updates, `capabilities_for()` |
| `printers/<system>.py` | adapters: `bambu`, `moonraker` (with `qidibox`), `prusalink`, `anycubic` |
| `printing/` | slices, jobs, the queue's reaction to printer states (`lifecycle.py`) |
| `orders.py`, `dispatch.py` | queue across printers: orders, and handing them to the next free fitting printer |
| `engine/` | Orca profiles, catalog, slicer runs, 3D files, G-code |
| `engine/swaps.py`, `swapwatch.py` | more colours than slots: plan the spool swaps from the G-code, pause in the job's copy, notify and resume during the print |
| `live.py` | WebSocket hub of the web app |
| `settings_schema.py` | account settings |
| `net.py`, `background.py` | shared HTTP client, `LogThrottle`, `stop_task` |

## async or def

A handler or function is `async` only when it really waits (network, a printer, `asyncio.sleep`). File, zip,
hashing and CPU work goes into `asyncio.to_thread(...)`, or the route is a plain `def` (FastAPI runs it in a
thread). Blocking the event loop stalls printer states, the camera relay and every request.
`backend/tests/test_event_loop.py` fails on steps of the loop that take too long.

## Capabilities

Code outside `printers/` asks what a printer can do (`manager.capabilities(printer_id)`,
`catalog.capabilities(model_id)`) instead of checking `protocol` or a model id. Defaults and meaning: `CAPABILITIES`
in `printers/base.py`; details in [adding-a-printer.md](adding-a-printer.md#capabilities). The web app reads them
through `frontend/src/lib/printer.js`.

## Account settings

`settings_schema.py` (`UserSettings`) is the one place for the keys, types and defaults of `users.settings`. Writing
is strict (422), reading tolerant (defaults for values that no longer fit). The web app mirrors it in
`frontend/src/lib/settings.js`; both are checked against `frontend/src/lib/settings.schema.json`.

## HTTP clients and logging in loops

- Each adapter keeps its own `httpx.AsyncClient`, opened in `start()` and closed in `stop()`.
- Other outgoing calls (model import, failure detection) use the shared client `net.client()`, closed in
  the lifespan. Every call passes its own timeout.
- Loops that retry every few seconds log through `background.LogThrottle` (first traceback per key, then at most
  once per interval) and stop tasks with `background.stop_task`.
- Catch concrete exceptions (`httpx.HTTPError`, `OSError`, `ValueError`); a broad `except Exception` only at a
  boundary, with a `# noqa: BLE001 – reason` comment.

## Types and mypy

The dicts at the adapter boundary are TypedDicts (`printers/types.py`): at runtime plain dicts, so the JSON of the
API and the live channel stays the same, while mypy checks keys and value types. Use them for anything that builds or
reads a printer state, a tool or job options. The web app mirrors them as JSDoc types in
`frontend/src/lib/types.js` (checked by `svelte-check` in `lib/printer.js`); change both together.

mypy runs in CI (`cd backend && .venv/bin/mypy`, settings in `backend/pyproject.toml`): strict for `app/printers/`
(the router `printers/api.py` leniently), the rest leniently, and modules that still have errors are listed under
"not clean yet". Take a module off that list once it passes.

## Operation

- **One process.** The printer connections (`manager`), the live hub and the dispatcher live in memory. Run the
  backend as a single process: no `uvicorn --workers` greater than 1 and no several replicas on one database.
- **Backups contain access codes.** Printer access codes and API keys are stored in plain text in SQLite
  (`plateful.db`), so every database backup (`plateful-data/backups/`) contains them. Keep backups as private as
  the printers themselves.
