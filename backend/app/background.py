"""Helpers for background loops and tasks (code audit E6).

``LogThrottle`` keeps loops that retry every few seconds (printer adapters, failure detection, cameras) from
flooding the log with the same traceback: the first error per key is logged with its traceback, repeats at most
once per interval, with how many were left out.

``stop_task`` cancels a task and waits for it; an error the task ended with is logged instead of raised, so
stopping one part never stops the others.
"""

import asyncio
import logging
import time

log = logging.getLogger(__name__)


class LogThrottle:
    """``throttle.exception(key, msg, *args)`` from an except block: logs the exception with its traceback the first
    time per key, then at most once per ``every`` seconds. ``ok(key)`` after a success, so the next error shows at
    once."""

    def __init__(self, logger: logging.Logger, every: float = 300.0) -> None:
        self.logger = logger
        self.every = every
        self._last: dict[str, float] = {}
        self._skipped: dict[str, int] = {}

    def _due(self, key: str) -> int | None:
        """None: stay quiet; otherwise the number of messages left out since the last one."""
        now = time.monotonic()
        last = self._last.get(key)
        if last is not None and now - last < self.every:
            self._skipped[key] = self._skipped.get(key, 0) + 1
            return None
        self._last[key] = now
        return self._skipped.pop(key, 0)

    def exception(self, key: str, msg: str, *args) -> None:
        skipped = self._due(key)
        if skipped is None:
            return
        if skipped:
            msg += " (%d more since the last message)"
            args = (*args, skipped)
        self.logger.exception(msg, *args)

    def ok(self, key: str) -> None:
        self._last.pop(key, None)
        self._skipped.pop(key, None)


async def stop_task(task: asyncio.Task | None) -> None:
    """Cancel task and wait until it has ended."""
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception:  # noqa: BLE001 – the task's own error; stopping the rest must go on
        log.exception("Task %s ended with an error", task.get_name())
