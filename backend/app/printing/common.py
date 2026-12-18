"""Shared by the printing modules: logger, time stamp, the running slice tasks."""

from __future__ import annotations

import asyncio
import logging

from ..auth import iso, now_utc

log = logging.getLogger("plateful.printing")

_slice_tasks: dict[int, asyncio.Task] = {}


def _now() -> str:
    return iso(now_utc())
