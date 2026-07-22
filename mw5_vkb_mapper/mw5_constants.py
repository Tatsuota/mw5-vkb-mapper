"""Constants and valid token lists taken from Piranha Games' official
'MW5 HOTAS Remapping Documentation' PDF.

These lists are authoritative: MechWarrior 5's RawInput layer only accepts the
exact strings below. Anything else in the .Remap file is silently ignored by
the game, so the GUI must restrict the user to these values.
"""

from __future__ import annotations

import os
import re

# ---------------------------------------------------------------------------
# File location
# ---------------------------------------------------------------------------
# Each Piranha MechWarrior title reads/writes its own HOTAS remap here:
#   C:\Users\<user>\AppData\Local\<AppDir>\Saved\SavedHOTAS\HOTASMappings.Remap
# The folder is created on first boot of that game. Both MW5 titles use the
# identical .Remap text format.
REMAP_FILENAME = "HOTASMappings.Remap"
SAVED_HOTAS_SUBPATH = os.path.join("Saved", "SavedHOTAS")

# Known games, in display order.
#   engine "ue"        -> UE titles using HOTASMappings.Remap + GameUserSettings.ini
#                         (this app's native pipeline); `appdir` is the LOCALAPPDATA folder.
#   engine "cryengine" -> MechWarrior Online, which uses a CryEngine actionmaps.xml
#                         under Saved Games (a different system; see notes in the app).
KNOWN_GAMES = [
    {"key": "mercs", "name": "MechWarrior 5: Mercenaries", "appdir": "MW5Mercs",
     "engine": "ue"},
    {"key": "clans", "name": "MechWarrior 5: Clans", "appdir": "MW5Clans",
     "engine": "ue"},
    {"key": "mwo", "name": "MechWarrior Online", "appdir": "", "engine": "cryengine"},
]


def local_appdata() -> str:
    return os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local")


def user_profile_dir() -> str:
    return os.environ.get("USERPROFILE") or os.path.expanduser("~")


def mwo_config_path() -> str:
    """MechWarrior Online's keybind file:
    %USERPROFILE%\\Saved Games\\MechWarrior Online\\Profiles\\<name>\\actionmaps.xml
    (returns the first profile's file, or a placeholder path if none yet)."""
    base = os.path.join(user_profile_dir(), "Saved Games",
                        "MechWarrior Online", "Profiles")
    if os.path.isdir(base):
        for name in sorted(os.listdir(base)):
            p = os.path.join(base, name, "actionmaps.xml")
            if os.path.isfile(p):
                return p
    return os.path.join(base, "actionmaps.xml")


def mwo_present() -> bool:
    base = os.path.join(user_profile_dir(), "Saved Games", "MechWarrior Online")
    return os.path.isdir(base)


def game_remap_dir(appdir: str) -> str:
    """SavedHOTAS folder for a game's LOCALAPPDATA dir name (may not exist)."""
    return os.path.join(local_appdata(), appdir, SAVED_HOTAS_SUBPATH)


def game_remap_path(appdir: str) -> str:
    return os.path.join(game_remap_dir(appdir), REMAP_FILENAME)


def _game_entry(key: str, name: str, appdir: str, engine: str = "ue") -> dict:
    if engine == "cryengine":   # MechWarrior Online (actionmaps.xml)
        cfg = mwo_config_path()
        return {
            "key": key, "name": name, "appdir": appdir, "engine": engine,
            "dir": os.path.dirname(cfg), "remap_path": cfg,
            "present": mwo_present(), "has_remap": os.path.isfile(cfg),
        }
    saved = os.path.join(local_appdata(), appdir, "Saved")
    remap = game_remap_path(appdir)
    return {
        "key": key, "name": name, "appdir": appdir, "engine": "ue",
        "dir": game_remap_dir(appdir),
        "remap_path": remap,
        "present": os.path.isdir(saved),
        "has_remap": os.path.isfile(remap),
    }


def _looks_like_mw(folder: str) -> bool:
    """A LOCALAPPDATA folder that looks like a MechWarrior UE title."""
    low = folder.lower()
    if "vkb" in low or "mapper" in low:   # our own app folder
        return False
    return low.startswith("mw") or "mechwarrior" in low


def detect_games() -> list[dict]:
    """Return every MechWarrior title that uses the HOTASMappings.Remap system.

    Starts with the curated KNOWN_GAMES (so they appear even before first run),
    then **auto-discovers any other MechWarrior folder** under LOCALAPPDATA that
    has a ``Saved`` directory — so a newly-installed MW title shows up on its own,
    each with its own per-game keybinds. ``present``/``has_remap`` flag install
    state.
    """
    out = [_game_entry(g["key"], g["name"], g.get("appdir", ""),
                       g.get("engine", "ue")) for g in KNOWN_GAMES]
    seen = {g["appdir"].lower() for g in KNOWN_GAMES if g.get("appdir")}
    base = local_appdata()
    try:
        for folder in sorted(os.listdir(base)):
            if folder.lower() in seen:
                continue
            path = os.path.join(base, folder)
            if not os.path.isdir(path) or not _looks_like_mw(folder):
                continue
            if not os.path.isdir(os.path.join(path, "Saved")):
                continue  # not a PGI UE game (no Saved tree)
            out.append(_game_entry(folder, folder, folder))
            seen.add(folder.lower())
    except OSError:
        pass
    return out


def engine_for(game_key: str) -> str:
    """'ue' (HOTASMappings.Remap pipeline) or 'cryengine' (MWO actionmaps.xml)."""
    for g in KNOWN_GAMES:
        if g["key"] == game_key:
            return g.get("engine", "ue")
    return "ue"   # auto-detected MW titles are UE


def game_appdir(game_key: str) -> str | None:
    """Resolve a game key to its LOCALAPPDATA folder (known or auto-detected)."""
    for g in KNOWN_GAMES:
        if g["key"] == game_key:
            return g["appdir"]
    for g in detect_games():
        if g["key"] == game_key:
            return g["appdir"]
    return None


def default_remap_dir() -> str:
    """Back-compat: the Mercenaries SavedHOTAS folder (may not exist yet)."""
    return game_remap_dir("MW5Mercs")


def default_remap_path() -> str:
    return game_remap_path("MW5Mercs")


# Saved mapping profiles live in our own app folder (not the game's), so we
# never clutter MW5's SavedHOTAS directory.
APP_DIR_NAME = "mw5-vkb-mapper"
PROFILES_DIR_NAME = "profiles"


def app_data_dir() -> str:
    local = os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local")
    return os.path.join(local, APP_DIR_NAME)


def profiles_dir() -> str:
    """Folder where named mapping profiles are stored (may not exist yet)."""
    return os.path.join(app_data_dir(), PROFILES_DIR_NAME)


# ---------------------------------------------------------------------------
# Allowed InAxis  (the "generic engine axis" the game detects on a device)
# ---------------------------------------------------------------------------
# HOTAS_* are the named HID axes; GenericUSBController_AxisN are the extra ones.
NAMED_IN_AXES = [
    "HOTAS_XAxis",
    "HOTAS_YAxis",
    "HOTAS_ZAxis",
    "HOTAS_RZAxis",
]
GENERIC_IN_AXES = [f"GenericUSBController_Axis{i}" for i in range(1, 11)]
ALLOWED_IN_AXES = NAMED_IN_AXES + GENERIC_IN_AXES

# ---------------------------------------------------------------------------
# Allowed InButton / InHat (generic engine buttons + hats the game detects)
# ---------------------------------------------------------------------------
ALLOWED_IN_BUTTONS = [f"GenericUSBController_Button{i}" for i in range(1, 36)]
ALLOWED_IN_HATS = [f"GenericUSBController_Hat{i}" for i in range(1, 9)]

# ---------------------------------------------------------------------------
# Friendly VKB control names (so the UI isn't full of "GenericUSBController_…").
#
# Based on the VKB Gladiator NXT EVO grip layout (the same grip used on the Omni
# Throttle). VKB doesn't publish a fixed per-firmware number→control table, so
# these are best-effort defaults — the live panel is the source of truth (press
# a control and watch which number lights, then adjust if needed).
# ---------------------------------------------------------------------------
VKB_BUTTON_NAMES = {
    1: "Trigger (1st stage)",
    2: "Trigger (2nd stage)",
    3: "A1 — Red Button",
    4: "A2 — Thumb",
    5: "A3 — Thumb",
    6: "Ministick Press",
    7: "Pinky Button",
    8: "Top Hat Up",
    9: "Top Hat Right",
    10: "Top Hat Down",
    11: "Top Hat Left",
    12: "Top Hat Press",
    13: "Coolie Hat Up",
    14: "Coolie Hat Right",
    15: "Coolie Hat Down",
    16: "Coolie Hat Left",
    17: "Coolie Hat Press",
    18: "Encoder CW",
    19: "Encoder CCW",
    20: "Brake / Paddle",
}
VKB_HAT_NAMES = {
    1: "Top Hat (POV)",
    2: "Coolie Hat",
    3: "Ministick (8-way)",
}


# Short tags for the on-photo markers (the full names are long).
VKB_BUTTON_SHORT = {
    1: "Trig1", 2: "Trig2", 3: "Red", 4: "A2", 5: "A3", 6: "Mini",
    7: "Pinky", 18: "Enc+", 19: "Enc-", 20: "Brake",
}
VKB_HAT_SHORT = {1: "POV", 2: "Coolie", 3: "Mini"}


def vkb_button_short(n: int) -> str:
    return VKB_BUTTON_SHORT.get(n, f"B{n}")


def vkb_hat_short(n: int) -> str:
    return VKB_HAT_SHORT.get(n, f"H{n}")


def _num_after(token: str, marker: str) -> int:
    m = re.search(re.escape(marker) + r"(\d+)", token)
    return int(m.group(1)) if m else 0


def in_button_label(token: str) -> str:
    """'GenericUSBController_Button1' -> 'B1 · Trigger (1st stage)'."""
    n = _num_after(token, "Button")
    if not n:
        return token
    name = VKB_BUTTON_NAMES.get(n)
    return f"B{n} · {name}" if name else f"B{n}"


def in_button_token(label: str) -> str:
    """'B1 · Trigger …' -> 'GenericUSBController_Button1' (reverse of above)."""
    m = re.match(r"\s*B(\d+)", label)
    return f"GenericUSBController_Button{m.group(1)}" if m else label


def in_hat_label(token: str) -> str:
    n = _num_after(token, "Hat")
    if not n:
        return token
    name = VKB_HAT_NAMES.get(n)
    return f"H{n} · {name}" if name else f"H{n}"


def in_hat_token(label: str) -> str:
    m = re.match(r"\s*H(\d+)", label)
    return f"GenericUSBController_Hat{m.group(1)}" if m else label


ALLOWED_IN_BUTTON_LABELS = [in_button_label(t) for t in ALLOWED_IN_BUTTONS]
ALLOWED_IN_HAT_LABELS = [in_hat_label(t) for t in ALLOWED_IN_HATS]

# ---------------------------------------------------------------------------
# Allowed OutAxis (the virtual axis the game binding screen will see)
# ---------------------------------------------------------------------------
# MW5 exposes two virtual devices: "Joystick" and "Throttle". For a HOSAS you
# route one physical stick to Joystick_* and the other to Throttle_*.
JOYSTICK_OUT_AXES = [f"Joystick_Axis{i}" for i in range(1, 6)]
THROTTLE_OUT_AXES = [f"Throttle_Axis{i}" for i in range(1, 6)]
ALLOWED_OUT_AXES = JOYSTICK_OUT_AXES + THROTTLE_OUT_AXES

# What each virtual axis actually DOES in-game. Both MW5 titles map these the
# same way in GameUserSettings.ini (InputTypeToAxisKeyList), so a binding only
# works if the .Remap sends the right physical axis to the right OutAxis:
#   Throttle_Axis1 = throttle, Joystick_Axis1 = pitch, _Axis2 = yaw, _Axis3 = legs.
AXIS_FUNCTION = {
    "Joystick_Axis1": "Torso Pitch (look up/down)",
    "Joystick_Axis2": "Torso Yaw (look left/right)",
    "Joystick_Axis3": "Leg turn (rotate hips)",
    "Joystick_Axis4": "(spare)",
    "Joystick_Axis5": "(spare)",
    "Throttle_Axis1": "Throttle (forward/back)",
    "Throttle_Axis2": "(spare)",
    "Throttle_Axis3": "(spare)",
    "Throttle_Axis4": "(spare)",
    "Throttle_Axis5": "(spare)",
}

# Preset assignment of physical-axis index -> OutAxis, chosen so the common
# stick layout lands on the right function. Aiming stick: X(0)->Yaw(Axis2),
# Y(1)->Pitch(Axis1), twist(2)->Legs(Axis3). Throttle stick: the primary axis
# drives Throttle_Axis1.
JOYSTICK_AXIS_ORDER = ["Joystick_Axis2", "Joystick_Axis1", "Joystick_Axis3",
                       "Joystick_Axis4", "Joystick_Axis5"]
THROTTLE_AXIS_ORDER = ["Throttle_Axis1", "Throttle_Axis2", "Throttle_Axis3",
                       "Throttle_Axis4", "Throttle_Axis5"]


def axis_label(out_axis: str) -> str:
    """A human label like 'Joystick_Axis2  (Torso Yaw …)' for the dropdowns."""
    fn = AXIS_FUNCTION.get(out_axis)
    return f"{out_axis}  ({fn})" if fn and not fn.startswith("(") else out_axis


def preset_axis_order(target: str) -> list[str]:
    return JOYSTICK_AXIS_ORDER if target == TARGET_JOYSTICK else THROTTLE_AXIS_ORDER

# ---------------------------------------------------------------------------
# Allowed OutButtons (what gets emitted; several may be combined with '+')
# ---------------------------------------------------------------------------
def _out_button_set(prefix: str) -> list[str]:
    out = [f"{prefix}_Button{i}" for i in range(1, 21)]
    out += [f"{prefix}_Hat_{i}" for i in range(1, 9)]
    for pad in range(1, 5):
        for direction in ("Up", "Down", "Left", "Right"):
            out.append(f"{prefix}_DPad{pad}_{direction}")
    return out


def _out_hat_set(prefix: str) -> list[str]:
    """Hat outputs: the single ``*_Hat_N`` POV tokens plus the directional
    ``*_DPad*`` tokens a hat can be decomposed into.

    NOTE the underscore: the games reference hats as ``Joystick_Hat_1`` in
    GameUserSettings.ini, so the .Remap output token must match exactly or the
    hat never binds. (The *input* side stays ``GenericUSBController_Hat1`` with
    no underscore — that's the engine's own token.)"""
    out = [f"{prefix}_Hat_{i}" for i in range(1, 9)]
    for pad in range(1, 5):
        for direction in ("Up", "Down", "Left", "Right"):
            out.append(f"{prefix}_DPad{pad}_{direction}")
    return out


JOYSTICK_OUT_BUTTONS = _out_button_set("Joystick")
THROTTLE_OUT_BUTTONS = _out_button_set("Throttle")
ALLOWED_OUT_BUTTONS = JOYSTICK_OUT_BUTTONS + THROTTLE_OUT_BUTTONS

JOYSTICK_OUT_HATS = _out_hat_set("Joystick")
THROTTLE_OUT_HATS = _out_hat_set("Throttle")
ALLOWED_OUT_HATS = JOYSTICK_OUT_HATS + THROTTLE_OUT_HATS

# ---------------------------------------------------------------------------
# Virtual target devices
# ---------------------------------------------------------------------------
TARGET_JOYSTICK = "Joystick"
TARGET_THROTTLE = "Throttle"
TARGETS = [TARGET_JOYSTICK, TARGET_THROTTLE]


def out_axes_for(target: str) -> list[str]:
    return JOYSTICK_OUT_AXES if target == TARGET_JOYSTICK else THROTTLE_OUT_AXES


def out_buttons_for(target: str) -> list[str]:
    return JOYSTICK_OUT_BUTTONS if target == TARGET_JOYSTICK else THROTTLE_OUT_BUTTONS


def out_hats_for(target: str) -> list[str]:
    return JOYSTICK_OUT_HATS if target == TARGET_JOYSTICK else THROTTLE_OUT_HATS


# ---------------------------------------------------------------------------
# Best-effort default mapping of SDL/pygame axis index -> InAxis name.
#
# pygame does not expose the underlying HID usage of each axis, so we cannot be
# 100% certain. SDL enumerates DirectInput axes in the order X, Y, Z, Rx, Ry,
# Rz, sliders... which lines up with the names below for the common case. The
# user can override any of these in the GUI and confirm against the live bars.
# ---------------------------------------------------------------------------
DEFAULT_AXIS_INDEX_TO_INAXIS = {
    0: "HOTAS_XAxis",
    1: "HOTAS_YAxis",
    2: "HOTAS_ZAxis",
    3: "GenericUSBController_Axis1",
    4: "GenericUSBController_Axis2",
    5: "HOTAS_RZAxis",
}


def default_in_axis_for_index(index: int) -> str:
    if index in DEFAULT_AXIS_INDEX_TO_INAXIS:
        return DEFAULT_AXIS_INDEX_TO_INAXIS[index]
    # Fall back to a generic axis, clamped to the 10 the game supports.
    generic_n = min(index - 2, 10)
    if 1 <= generic_n <= 10:
        return f"GenericUSBController_Axis{generic_n}"
    return GENERIC_IN_AXES[0]
