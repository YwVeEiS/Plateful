"""Helpers for fake printer adapters in the tests."""

from app.printers.base import CAPABILITIES
from app.printers.manager import ADAPTERS


class ProtocolCaps:
    """Mixin for a fake adapter: the capabilities a real adapter of the printer's protocol has before it's
    connected (from the printer row the manager passes, else `self.printer`, else `self.protocol`)."""

    def capabilities(self, printer: dict | None = None) -> dict:
        row = printer or getattr(self, "printer", None) or {}
        protocol = getattr(self, "protocol", None) or row.get("protocol") or ""
        cls = ADAPTERS.get(protocol)
        return cls.static_capabilities(row) if cls else dict(CAPABILITIES)
