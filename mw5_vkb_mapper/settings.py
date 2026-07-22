"""Tiny persistent settings store (JSON in our app-data folder).

Remembers which game folder the user connected to and whether auto-sync was
on, so the program reconnects on the next launch. Best-effort: any IO/parse
error degrades to defaults rather than crashing the app.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict

from . import mw5_constants as C

SETTINGS_FILENAME = "settings.json"

DEFAULTS: Dict[str, Any] = {
    "game_key": None,        # e.g. "mercs" / "clans", or None for custom/unset
    "custom_path": None,     # explicit .Remap path when game_key is None
    "autosync": False,       # auto-write to the game folder on change
    "stick_layouts": {},     # per-device diagram layout, keyed by PID ("0x3200" -> "OTA")
}


def settings_path() -> str:
    return os.path.join(C.app_data_dir(), SETTINGS_FILENAME)


def load() -> Dict[str, Any]:
    data = dict(DEFAULTS)
    try:
        with open(settings_path(), "r", encoding="utf-8") as fh:
            stored = json.load(fh)
        if isinstance(stored, dict):
            data.update({k: stored[k] for k in DEFAULTS if k in stored})
    except (OSError, ValueError):
        pass
    return data


def save(values: Dict[str, Any]) -> None:
    data = {k: values.get(k, DEFAULTS[k]) for k in DEFAULTS}
    try:
        os.makedirs(C.app_data_dir(), exist_ok=True)
        with open(settings_path(), "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
    except OSError:
        pass
