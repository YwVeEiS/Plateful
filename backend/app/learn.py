"""Learning path (B5): "first steps" checklist whose ticks set themselves from data Plateful already has.

Printer set up → test print → calibrations (temperature, flow, pressure advance, retraction, max volumetric speed)
→ own model, supports, brim, multi-colour, a print rated "good". Plus per loaded slot: which tests were applied for
the material in it ("PETG in slot 2 is not calibrated yet").

Read-only on jobs, slices, files, calibrations and print_feedback. The only thing stored is the account's choice
(card hidden, steps skipped) in `users.settings.learn`: no table of its own, no migration.

A new calibration (K2 fit/shrink …) is one entry in CALIB_STEPS; its label and text come from the calib locale
(`calib.kind.<kind>`, `calib.explain.<kind>`).
"""

from __future__ import annotations

import json
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import samples
from .auth import current_user
from .db import get_db, rows
from .printers.manager import manager

router = APIRouter(prefix="/api/learn", tags=["learn"])

APPLIED = ("applied",)
# calibration steps in the recommended order (Orca/Ellis): (kind, statuses that count as done)
CALIB_STEPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("temp", APPLIED),
    ("flow", APPLIED),
    ("pa", APPLIED),
    ("retract", APPLIED),
    ("mvs", APPLIED),
    ("overhang", APPLIED),
)
# steps in order; calibration steps are "calib_<kind>"
STEPS: tuple[str, ...] = (
    "printer",
    "test_print",
    *(f"calib_{k}" for k, _ in CALIB_STEPS),
    "own_model",
    "supports",
    "brim",
    "multicolor",
    "rated_good",
)
GROUPS = {
    "printer": "start",
    "test_print": "start",
    "own_model": "practice",
    "supports": "practice",
    "brim": "practice",
    "multicolor": "practice",
    "rated_good": "practice",
    **{f"calib_{k}": "calibrate" for k, _ in CALIB_STEPS},
}
# where the button of an open step leads (hash route of the web app); calibration: More → Calibrate
ACTIONS = {
    "printer": "/setup",
    "test_print": "/print?samples=1",
    "own_model": "/print",
    "supports": "/print",
    "brim": "/print",
    "multicolor": "/print",
    "rated_good": "/more/stats",
}
# test prints for "test print": the small test models that come with Plateful
TEST_SAMPLES = ("orca-cube", "voron-cube", "benchy", "fdmtest")
# how many finished jobs are looked at (newest first): enough for the ticks, cheap on a big history
JOB_SCAN = 2000


def _settings(user: dict) -> dict:
    try:
        s = json.loads(user.get("settings") or "{}")
    except ValueError:
        s = {}
    return s if isinstance(s, dict) else {}


def clean_state(v) -> dict:
    """Saved choice: {hidden, skipped}; unknown steps fall out."""
    v = v if isinstance(v, dict) else {}
    skipped = v.get("skipped") if isinstance(v.get("skipped"), list) else []
    return {"hidden": v.get("hidden") is True, "skipped": [s for s in dict.fromkeys(skipped) if s in STEPS]}


def _json(text: str | None) -> dict:
    try:
        v = json.loads(text or "{}")
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def job_facts(conn, user_id: int) -> dict:
    """What the account's finished prints show: {test_print, own_model, supports, brim, multicolor}."""
    test_names = {s.file for s in samples.CATALOG if s.id in TEST_SAMPLES}
    other_samples = {s.file for s in samples.CATALOG} - test_names
    facts = dict.fromkeys(("test_print", "own_model", "supports", "brim", "multicolor"), False)
    for r in rows(
        conn.execute(
            "SELECT s.params, f.name, f.kind FROM jobs j JOIN slices s ON s.id = j.slice_id "
            "JOIN files f ON f.id = s.file_id WHERE j.user_id = ? AND j.status = 'done' ORDER BY j.id DESC LIMIT ?",
            (user_id, JOB_SCAN),
        )
    ):
        if r["kind"] == "calibration":
            continue
        p = _json(r["params"])
        if r["name"] in test_names:
            facts["test_print"] = True
        elif r["name"] not in other_samples:
            facts["own_model"] = True
        basic = p.get("basic") if isinstance(p.get("basic"), dict) else {}
        if basic.get("supports") in ("auto", "everywhere"):
            facts["supports"] = True
        if basic.get("adhesion") == "on":
            facts["brim"] = True
        mapping = p.get("mapping") if isinstance(p.get("mapping"), list) else []
        if len(set(mapping)) > 1 or p.get("painted") or p.get("mixes"):
            facts["multicolor"] = True
        if all(facts.values()):
            break
    return facts


def calib_results(conn, user_id: int) -> dict:
    """Newest finished calibration per kind of the account: {kind: {printer_id, printer, tool, material, values}}."""
    out: dict = {}
    kinds = {k: st for k, st in CALIB_STEPS}
    for r in rows(
        conn.execute(
            "SELECT c.kind, c.status, c.printer_id, c.tool, c.material, c.value, c.params, p.name AS printer "
            "FROM calibrations c LEFT JOIN printers p ON p.id = c.printer_id "
            "WHERE c.user_id = ? ORDER BY c.updated_at DESC, c.id DESC",
            (user_id,),
        )
    ):
        k = r["kind"]
        if k in out or k not in kinds or r["status"] not in kinds[k]:
            continue
        params = _json(r["params"])
        applied = params.get("applied") if isinstance(params.get("applied"), dict) else {}
        values = applied.get("new") or params.get("result") or {}
        out[k] = {
            "printer_id": r["printer_id"],
            "printer": r["printer"] or "",
            "tool": r["tool"],
            "material": r["material"],
            "value": r["value"],
            "values": values if isinstance(values, dict) else {},
        }
    return out


def slot_calibrations(conn) -> list[dict]:
    """Every loaded slot of every printer with the tests applied for the material in it (by any account: the
    result goes into the slot's profile, which all accounts print with)."""
    done: dict[tuple[int, int, str], list[str]] = {}
    kinds = {k: st for k, st in CALIB_STEPS}
    for r in rows(
        conn.execute(
            "SELECT DISTINCT printer_id, tool, UPPER(material) AS material, kind, status "
            "FROM calibrations WHERE status != 'discarded'"
        )
    ):
        if r["kind"] in kinds and r["status"] in kinds[r["kind"]]:
            lst = done.setdefault((r["printer_id"], r["tool"], r["material"]), [])
            if r["kind"] not in lst:
                lst.append(r["kind"])
    order = [k for k, _ in CALIB_STEPS]
    out = []
    for pid in sorted(manager.rows, key=lambda i: (manager.rows[i].get("sort", 0), i)):
        p = manager.rows[pid]
        a = manager.adapters.get(pid)
        tools = (a.state.get("tools") if a else None) or []
        for t in tools:
            if t.get("index") is None or t.get("empty") or not t.get("type"):
                continue
            material = str(t["type"]).upper()
            got = done.get((p["id"], t["index"], material), [])
            out.append(
                {
                    "printer_id": p["id"],
                    "printer": p["name"],
                    "tool": t["index"],
                    "label": str(t.get("label") or t["index"] + 1),
                    "material": material,
                    "color": t.get("color"),
                    "done": sorted(got, key=order.index),
                }
            )
    return out


def overview(conn, user: dict) -> dict:
    state = clean_state(_settings(user).get("learn"))
    facts = job_facts(conn, user["id"])
    results = calib_results(conn, user["id"])
    rated = (
        conn.execute(
            "SELECT 1 FROM print_feedback WHERE user_id = ? AND rating = 'good' LIMIT 1", (user["id"],)
        ).fetchone()
        is not None
    )
    has_printer = bool(manager.rows)
    steps = []
    for sid in STEPS:
        kind = sid[len("calib_") :] if sid.startswith("calib_") else None
        if sid == "printer":
            done = has_printer
        elif sid == "rated_good":
            done = rated
        elif kind:
            done = kind in results
        else:
            done = facts[sid]
        action = "/more/calibrate" if kind else ACTIONS[sid]
        if sid == "printer" and user["role"] != "admin":
            action = None  # only admins add printers
        steps.append(
            {
                "id": sid,
                "group": GROUPS[sid],
                "kind": kind,
                "done": done,
                "skipped": not done and sid in state["skipped"],
                "action": action,
                "result": results.get(kind) if kind else None,
            }
        )
    open_ = [s for s in steps if not s["done"] and not s["skipped"]]
    return {
        "hidden": state["hidden"],
        "skipped": state["skipped"],
        "steps": steps,
        "done": sum(1 for s in steps if s["done"]),
        "total": len(steps),
        "next": open_[0]["id"] if open_ else None,
        "slots": slot_calibrations(conn) if has_printer else [],
    }


@router.get("")
def get_learn(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return overview(conn, user)


class LearnIn(BaseModel):
    hidden: bool | None = None
    skip: str | None = Field(default=None, max_length=40)
    unskip: str | None = Field(default=None, max_length=40)


@router.put("")
def put_learn(body: LearnIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Hide/show the card, skip a step or take it back. → the overview."""
    for s in (body.skip, body.unskip):
        if s is not None and s not in STEPS:
            raise HTTPException(400, {"code": "learn_step_unknown"})
    settings = _settings(user)
    state = clean_state(settings.get("learn"))
    if body.hidden is not None:
        state["hidden"] = body.hidden
    if body.skip and body.skip not in state["skipped"]:
        state["skipped"].append(body.skip)
    if body.unskip:
        state["skipped"] = [s for s in state["skipped"] if s != body.unskip]
    settings["learn"] = state
    conn.execute("UPDATE users SET settings = ? WHERE id = ?", (json.dumps(settings), user["id"]))
    user = {**user, "settings": json.dumps(settings)}
    return overview(conn, user)
