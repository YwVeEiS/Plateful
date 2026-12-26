"""Shapes of the data that crosses the adapter boundary (code audit E3).

TypedDicts, not dataclasses: at runtime they are the plain dicts the adapters always built, so the JSON of the API,
the live channel and the stored rows stays exactly as it was, and `state.get(...)`, `{**state, ...}` and
`json.dumps` keep working. mypy checks the keys and value types (strict for app/printers, see pyproject.toml).

`total=False` where an adapter only sets some keys; keys every adapter sets are marked `Required`.
"""

from collections.abc import Awaitable, Callable
from typing import Any, Literal, NotRequired, Required, TypedDict

# A JSON object as it comes from a printer, the database or a request body; narrowed where it is read.
JSON = dict[str, Any]

Status = Literal["offline", "idle", "preparing", "printing", "paused", "finished", "error"]


class Temp(TypedDict):
    cur: int
    target: int | None  # None: a sensor without a heater (e.g. chamber on Klipper)


class Temps(TypedDict, total=False):
    nozzle: list[Temp]  # one per extruder
    bed: Temp | None
    chamber: Temp | None  # None or missing: the printer has no chamber sensor


class Nozzle(TypedDict):
    diameter: str  # as the printer reports it, e.g. "0.4"
    type: str | None  # "hardened_steel", "stainless_steel" … or None (unknown)


class Tool(TypedDict, total=False):
    """A tool (extruder), AMS/ACE slot or filament lane, as in state["tools"]."""

    index: Required[int]  # what a mapping refers to (Bambu: unit * 4 + tray, external spool 254/255)
    label: Required[str]  # as the printer's screen names it ("1", "A1", "1A", "ext")
    type: str | None  # material, e.g. "PLA"; None = unknown or empty
    sub_type: str | None
    vendor: str | None
    color: str | None  # "#RRGGBB"
    empty: bool
    detected: bool  # the printer sees a spool (also one without a chip)
    loaded: bool | None  # filament in the nozzle path; None = the printer doesn't say
    remain: int | None  # percent left (spools with a chip)
    bambu_id: str | None  # Bambu filament id (tray_info_idx)
    uuid: str | None  # chip of a Bambu spool
    card_uid: str | None  # RFID card of a Snapmaker spool
    spool_id: int | None  # Spoolman spool linked at the printer or by Plateful (manager.public)
    weight: int | None  # spool weight in g (chip)
    unit: str  # filament system unit (Anycubic ACE model)
    humidity: int | None  # percent
    humidity_level: int | None  # Bambu AMS level 1..5
    manual: bool  # filament set by hand (slots.py)
    profile: JSON | None  # filament profile set by hand: {"name": …} (Orca) or {"id": …} (own)


# AMS backup: the spool `from` ran out, the AMS feeds from `to` (labels). "from" is a keyword: functional syntax.
Refill = TypedDict("Refill", {"from": str | None, "to": str | None})


class PrinterState(TypedDict):
    """The uniform state every adapter delivers (base.empty_state() has the defaults)."""

    status: Status
    stage: str | None  # step before or during the print (heating_bed, leveling, refilling …)
    progress: float | None  # 0..1
    remaining: float | None  # seconds
    elapsed: float | None  # seconds
    layer: int | None
    layers: int | None
    job_file: str | None  # file name as the printer reports the job
    job_name: str | None
    temps: Temps
    tools: list[Tool]
    error: str | None  # plain-text key or message from the printer
    message: str | None
    updated: float | None  # Unix time of the last state, set by Adapter._changed
    light: bool | None  # chamber light, None = unknown
    speed: int | None  # speed level 1..4 (silent, normal, sport, turbo)
    fans: dict[str, float]  # "part" | "aux" | "chamber" → 0..1
    active_tool: int | None  # index of the tool or slot printing right now
    skipped_objects: list[str]  # ids of objects skipped in this print
    current_object: str | None
    nozzle: Nozzle | None  # what the printer reports about its nozzle
    changer: str | None  # filament changer Plateful reads itself where it isn't the printer's own: "qidi_box"
    # only some adapters:
    speed_percent: NotRequired[int | None]
    homed: NotRequired[str]  # homed axes, e.g. "xyz"
    refill: NotRequired[Refill]  # AMS backup feeding right now
    refills: NotRequired[list[Refill]]  # AMS backups during this print


class JobOptions(TypedDict, total=False):
    """Start options of a job (printing.jobs._clean_options); an adapter uses the ones it supports."""

    bed_level: bool
    flow_cali: bool
    timelapse: bool
    first_layer: bool
    skip: list[str]  # objects to skip (engine/objects.py ids)


class Capabilities(TypedDict, total=False):
    """What a kind of printer can do (base.CAPABILITIES has the defaults and the meaning of each key)."""

    can_remap: bool
    bed_level_option: bool
    timelapse_option: bool
    timelapse_default: bool
    manual_lanes: bool
    filament_system: Literal["ams", "toolchanger", "qidi_box"] | None
    spool_link: bool
    plateful_books_usage: bool
    rfid_vendor: str | None
    skip_objects: Literal["ids", "defined"] | None
    temp_control: bool
    fan_control: Literal["always", "printing"] | None
    speed_levels: int
    jog: bool
    gcode_console: Literal["log", "send"] | None
    macros: bool
    filament_load: bool
    filament_unload: Literal["slot", "current"] | None
    timelapses: bool
    experimental: str | None
    filament_swap: Literal["live", "pause"] | None


class Camera(TypedDict, total=False):
    """A camera source: built-in (Adapter.camera()) or added in the printer settings (manager.camera_source)."""

    kind: Required[str]  # "snapshot" | "mjpeg" | "bambu" | "rtsps" | "flv" | …
    url: str
    host: str  # Bambu P1/A1 JPEG stream
    code: str  # access code of the stream
    stream_url: str | None  # MJPEG stream next to the snapshot (Moonraker webcams)
    flip_h: bool
    flip_v: bool
    rotation: int
    wake: Callable[[], Awaitable[None]]  # start the stream before reading it (Anycubic)
    sleep: Callable[[], Awaitable[None]]
