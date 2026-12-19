"""Account settings (users.settings): the one place for their keys, types and defaults.

`UserSettings` is the schema. Writing (PUT /api/me/settings, body checked against it, only the keys sent count) is
strict: an unknown key, a wrong type or a value outside the choices is a 422.
Reading is tolerant: stored values that no longer fit (old keys, a wrong type) fall back to the default, so old
rows keep loading without a migration.

The web app mirrors the defaults and choices in frontend/src/lib/settings.js; both sides are checked against
frontend/src/lib/settings.schema.json (tests/test_settings_schema.py and src/lib/settings.test.js). After a
change here, regenerate it: `python -m app.settings_schema > ../frontend/src/lib/settings.schema.json`.

users.settings also holds the state of the learning path (`learn`) and the first-start wizard (`onboarding`).
Those have their own routes and checks (learn.py, onboarding.py), are not account settings and stay untouched here.
"""

import json
import typing
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator

LANGUAGES = ("auto", "de", "en")
THEMES = ("auto", "light", "dark")
ACCENTS = ("blue", "indigo", "purple", "pink", "red", "orange", "yellow", "green", "teal", "graphite")
PRECHECK_HIDDEN_MAX = 200
PRECHECK_ID_MAX = 120

PrecheckId = Annotated[str, StringConstraints(min_length=1, max_length=PRECHECK_ID_MAX)]


def clean_hidden(v: list[str]) -> list[str]:
    """Hidden pre-check notes: no duplicates, the newest PRECHECK_HIDDEN_MAX."""
    return list(dict.fromkeys(v))[-PRECHECK_HIDDEN_MAX:]


class UserSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    language: Literal[LANGUAGES] = "auto"
    theme: Literal[THEMES] = "auto"
    accent: Literal[("", *ACCENTS)] = ""  # empty = the installation's accent colour
    advanced: bool = False  # advanced switch in the print flow
    precheck: bool = True  # notes of the pre-print check after slicing (real errors always show)
    # notes hidden with "Don't show again" (ids from the web app's lib/precheck.js), newest last
    precheck_hidden: list[PrecheckId] = Field(default_factory=list)
    expert: bool = False  # experienced mode: hides the help for beginners (explanations, tips, learning path)
    first_layer: bool = False  # look at the first layer of own prints (camera frame after layer 1, firstlayer.py)

    @field_validator("precheck_hidden")
    @classmethod
    def _hidden(cls, v: list[str]) -> list[str]:
        return clean_hidden(v)


KEYS = tuple(UserSettings.model_fields)


def defaults() -> dict:
    return UserSettings().model_dump()


def load_settings(raw) -> dict:
    """Stored settings (JSON text or dict) → all account settings; what doesn't fit counts as the default."""
    if isinstance(raw, str | bytes):
        try:
            raw = json.loads(raw or "{}")
        except ValueError:
            raw = {}
    if not isinstance(raw, dict):
        raw = {}
    out = defaults()
    for k in KEYS:
        if k not in raw:
            continue
        try:
            out[k] = UserSettings.model_validate({k: raw[k]}).model_dump()[k]
        except ValidationError:
            if k == "precheck_hidden" and isinstance(raw[k], list):  # keep the entries that still fit
                out[k] = clean_hidden([x for x in raw[k] if isinstance(x, str) and 0 < len(x) <= PRECHECK_ID_MAX])
    return out


def schema_export() -> dict:
    """What the web app mirrors: defaults, for each choice the allowed values, and the limits of lists."""
    choices = {}
    for k, f in UserSettings.model_fields.items():
        if typing.get_origin(f.annotation) is Literal:
            choices[k] = list(typing.get_args(f.annotation))
    limits = {"precheck_hidden_max": PRECHECK_HIDDEN_MAX, "precheck_id_max": PRECHECK_ID_MAX}
    return {"defaults": defaults(), "choices": choices, "limits": limits}


if __name__ == "__main__":
    print(json.dumps(schema_export(), indent=2))
