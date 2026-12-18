"""Upload, slice and print models: files, slice jobs, print jobs with a queue.

Flow: upload a file → slice job (runs in the background, a new one replaces the old one of the same
file) → print job: print now (after "Plate is clear"), queue or only upload.
Progress comes over the live channel (`slice`, `job`).

    files.py          library: upload, list, download, rename, delete
    slices.py         slice jobs on the server and the chained start ("then")
    device_slices.py  slicing on the device (job package and result)
    jobs.py           print jobs: send, start, list, cancel, objects chosen before the start
    objects.py        skipping objects of a running print
    repeat.py         print again
    lifecycle.py      printer state changes → jobs, cleanup of old slices
    common.py         logger, time stamp, running slice tasks

Inside the package the modules call each other through the module (`jobs._new_job(...)`), so a test can replace a
function in one place. The names below are what other modules (dispatch, orders, importer, main) and the tests use.
"""

from fastapi import APIRouter

from ..store import own_file as _get_file
from ..store import store_model
from . import device_slices, files, jobs, lifecycle, objects, repeat, slices
from .common import _slice_tasks
from .files import _LIBRARY_SQL, receive_upload, refresh_analyses
from .jobs import _apply_skip, _clean_options, _ensure_can_start, _hold_reason, _new_job
from .lifecycle import cleanup_loop, cleanup_slices, on_printer_change
from .repeat import _can_remap
from .slices import SliceIn, _gcode_from_3mf, _run_slice, create_slice, filament_profiles, run_then, start_slice

__all__ = [
    "device_slices",
    "files",
    "jobs",
    "lifecycle",
    "objects",
    "repeat",
    "slices",
    "SliceIn",
    "_LIBRARY_SQL",
    "_apply_skip",
    "_can_remap",
    "_clean_options",
    "_ensure_can_start",
    "_gcode_from_3mf",
    "_get_file",
    "_hold_reason",
    "_new_job",
    "_run_slice",
    "_slice_tasks",
    "cleanup_loop",
    "cleanup_slices",
    "create_slice",
    "filament_profiles",
    "on_printer_change",
    "receive_upload",
    "refresh_analyses",
    "router",
    "run_then",
    "start_slice",
    "store_model",
]

# one router for main.py, in the order the routes had in the single printing.py
router = APIRouter()
for _m in (files, slices, device_slices, jobs, objects, repeat):
    router.include_router(_m.router)
