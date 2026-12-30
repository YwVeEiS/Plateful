"""Hooks between modules: a module that has to react to something in a module above it registers here
instead of being imported (or importing) the other way round. Direction of the imports:

    config, db, auth, live, hooks  ←  engine/, printers/ (adapters, manager)  ←  services  ←  printing, importer,
    dispatch, orders, printers/api, main   (checked by tests/test_import_layers.py)

Each hook is a list of async callables, called in the order they were added.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

log = logging.getLogger("plateful.hooks")

# fn(printer_id, prev_state, state): after printing.on_printer_change updated the printer's jobs from a state
# change (so an ended job already counts). Calibration ("evaluate now"), maintenance (reminders).
jobs_updated: list[Callable[[int, dict, dict], Awaitable[None]]] = []

# fn(job_id, slice_id, printed_share): a print job ended (done, failed or cancelled at the printer; share 0..1).
# Statistics (preview image), usage (filament usage per job).
job_ended: list[Callable[[int, int, float], Awaitable[None]]] = []

# fn(order_id): an order changed in the queue (dispatch.py); orders.py announces it on the live channel.
order_changed: list[Callable[[int], Awaitable[None]]] = []


async def run(hooks: list, *args, what: str = "") -> None:
    """Call every hook; an error in one is logged and doesn't stop the others."""
    for fn in list(hooks):
        try:
            await fn(*args)
        except Exception:  # noqa: BLE001 – boundary: one hook must not stop the others
            log.exception("Hook %s %s", what, getattr(fn, "__qualname__", fn))
