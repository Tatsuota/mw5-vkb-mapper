"""Write joystick binds into MechWarrior Online's CryEngine ``actionmaps.xml``.

MWO is CryEngine, not Unreal — it stores keybinds in
``%USERPROFILE%\\Saved Games\\MechWarrior Online\\Profiles\\<you>\\actionmaps.xml``
as ``<action name="...">`` elements, each holding ``<rebind>`` children, one per
input device. A joystick button bind looks like (verbatim from a real profile)::

    <action name="m_wg1">
      <rebind device="joystick" input="j0_button0" index="1" defaultInput="j1_button4"/>
    </action>

So a joystick button is ``j<stick>_button<n>`` with **both indices zero-based**
(``j0_button0`` = stick 1, button 1) and ``index="1"``; analog axes use
``j<stick>_axis_x`` / ``_rot_y`` / ``_slider0`` with ``index="2"``.

This module gives MWO the **same kind of save** the MW5 writer gives those
titles, with the same safety guarantees:

* **Surgical** — only the ``<rebind device="joystick">`` of the ``<action>``
  elements you actually bound is changed; every other byte is preserved.
* **Backup-first** — a timestamped ``.bak`` copy is made before writing.
* **Live file is authoritative** — action names are read from *your* file, so we
  never guess MWO's real command ids; an action you map that isn't in the file is
  reported as skipped rather than invented.
* **Requires an existing file** — we never fabricate the whole CryEngine profile
  (run MWO once so it creates ``actionmaps.xml``).

MWO ships no HOSAS layout, so we bundle a curated action list (:data:`MWO_LABELS`
/ :data:`MWO_FALLBACK_ACTIONS`) using MWO's in-game Controls wording, and a
ready-made stick layout (:data:`MWO_HOSAS_DEFAULT`).
"""

from __future__ import annotations

import os
import re
import shutil
import time
from typing import Dict, List, Tuple

from . import mw5_constants as C


def js_button_token(stick: int, button: int) -> str:
    """CryEngine joystick BUTTON input token.

    ``stick`` is the 0-based device index (j0 = first stick) and ``button`` is
    the 1-based physical button number — MWO numbers buttons from 0, so physical
    button 1 -> ``button0``. e.g. js_button_token(0, 1) -> ``"j0_button0"``.
    """
    return f"j{stick}_button{button - 1}"


def is_axis_action(name: str) -> bool:
    """True for MWO's analog-axis actions (joy_*), which are bound as axes, not
    buttons, and so are kept out of the button list."""
    return name.lower().startswith("joy_")


# ---------------------------------------------------------------------------
# Curated MWO vocabulary (in-game Controls-menu wording).
#   Confirmed ids (m_wg1..m_wg6, m_turnleft/right, joy_*) come from real
#   actionmaps.xml samples. The rest follow MWO's m_* naming and are best-effort
#   fallbacks for when the live file can't be read — when it CAN, those real ids
#   win and these labels just prettify whatever ids appear.
# ---------------------------------------------------------------------------
MWO_LABELS: Dict[str, str] = {
    # --- weapons (confirmed: m_wgN = fire weapon group N) ---
    "m_wg1": "Fire Weapon Group 1", "m_wg2": "Fire Weapon Group 2",
    "m_wg3": "Fire Weapon Group 3", "m_wg4": "Fire Weapon Group 4",
    "m_wg5": "Fire Weapon Group 5", "m_wg6": "Fire Weapon Group 6",
    "m_chainfire": "Toggle Chain Fire",
    # --- movement (confirmed: m_turnleft / m_turnright) ---
    "m_turnleft": "Turn Left", "m_turnright": "Turn Right",
    "m_throttleup": "Throttle Up", "m_throttledown": "Throttle Down",
    "m_throttle100": "Throttle 100% (Full)", "m_throttle0": "Full Stop",
    "m_reverse": "Reverse", "m_togglethrottledecay": "Toggle Throttle Decay",
    # --- 'Mech systems ---
    "m_centertorso": "Center Torso", "m_centerlegs": "Center Legs",
    "m_togglearmlock": "Toggle Arm Lock", "m_jumpjet": "Jump Jets",
    "m_override": "Override Shutdown / Heat Override",
    # --- vision / zoom ---
    "m_nightvision": "Toggle Night Vision", "m_thermalvision": "Toggle Thermal Vision",
    "m_advzoom": "Toggle Advanced Zoom", "m_zoomin": "Zoom In", "m_zoomout": "Zoom Out",
    # --- targeting ---
    "m_target": "Target Under Reticle", "m_targetnext": "Cycle Next Target",
    "m_targetprev": "Cycle Previous Target", "m_cleartarget": "Clear Target",
    # --- HUD / UI ---
    "m_battlegrid": "Toggle Battlegrid", "m_togglehud": "Toggle HUD",
    # --- consumables / comms ---
    "m_coolant": "Coolant Flush", "m_voip": "Push To Talk (VOIP)",
    # --- analog axes (bound in the Axes section, not as buttons) ---
    "joy_throttle": "Throttle (analog axis)", "joy_turn": "Turn (analog axis)",
    "joy_torso_rotateyaw": "Torso Yaw (analog axis)",
    "joy_torso_rotatepitch": "Torso Pitch (analog axis)",
}

# Button-bindable command actions only (axes excluded), in a keybinding-flow order.
MWO_FALLBACK_ACTIONS: List[str] = [
    "m_wg1", "m_wg2", "m_wg3", "m_wg4", "m_wg5", "m_wg6", "m_chainfire",
    "m_throttleup", "m_throttledown", "m_throttle100", "m_throttle0", "m_reverse",
    "m_turnleft", "m_turnright", "m_togglethrottledecay",
    "m_centertorso", "m_centerlegs", "m_togglearmlock", "m_jumpjet", "m_override",
    "m_nightvision", "m_thermalvision", "m_advzoom", "m_zoomin", "m_zoomout",
    "m_target", "m_targetnext", "m_targetprev", "m_cleartarget",
    "m_battlegrid", "m_togglehud", "m_coolant", "m_voip",
]

# A ready-made HOSAS button layout (MWO ships none). {action: (stick, button)} —
# stick 0 = right/aim, 1 = left/throttle; button = 1-based physical number.
MWO_HOSAS_DEFAULT: Dict[str, Tuple[int, int]] = {
    "m_wg1": (0, 1), "m_wg2": (0, 2), "m_wg3": (0, 3), "m_wg4": (0, 4),
    "m_wg5": (1, 3), "m_wg6": (1, 4),
    "m_target": (0, 5), "m_targetnext": (0, 6), "m_cleartarget": (0, 7),
    "m_jumpjet": (1, 1), "m_override": (1, 2),
    "m_nightvision": (1, 5), "m_advzoom": (0, 8),
}


# Short "what it does in the cockpit" blurbs, shown on hover. Keyed by id; the
# m_wgN groups fall back to a generated line in :func:`help_text`.
MWO_HELP: Dict[str, str] = {
    "m_chainfire": "Toggles chain-fire: weapons in a group fire one after another "
                   "instead of all at once.",
    "m_turnleft": "Steers the 'Mech's legs to the left.",
    "m_turnright": "Steers the 'Mech's legs to the right.",
    "m_throttleup": "Increases throttle — the 'Mech speeds up.",
    "m_throttledown": "Decreases throttle; past zero the 'Mech reverses.",
    "m_throttle100": "Sets throttle to 100% (full forward).",
    "m_throttle0": "Cuts throttle to zero for a full stop.",
    "m_reverse": "Drives the 'Mech in reverse.",
    "m_togglethrottledecay": "Toggles whether the throttle springs back to zero "
                             "when you release the axis (good for a self-centering throttle).",
    "m_centertorso": "Snaps your torso back to centre, aligned with your legs.",
    "m_centerlegs": "Turns your legs to face where your torso is aimed.",
    "m_togglearmlock": "Locks/unlocks the arms to the torso reticle so arm and "
                       "torso weapons converge on one point.",
    "m_jumpjet": "Fires jump jets to leap/hover (if the 'Mech mounts them).",
    "m_override": "Overrides the automatic heat shutdown / forces a restart — risks "
                  "heat damage.",
    "m_nightvision": "Toggles night vision for low-light combat.",
    "m_thermalvision": "Toggles thermal vision — highlights hot targets through smoke.",
    "m_advzoom": "Toggles the Advanced Zoom module (extra magnification).",
    "m_zoomin": "Increases the zoom magnification.",
    "m_zoomout": "Decreases the zoom magnification.",
    "m_target": "Targets the enemy directly under your reticle.",
    "m_targetnext": "Cycles to the next hostile target.",
    "m_targetprev": "Cycles to the previous hostile target.",
    "m_cleartarget": "Drops your current target lock.",
    "m_battlegrid": "Opens the Battlegrid map for situational awareness and commands.",
    "m_togglehud": "Shows/hides the heads-up display.",
    "m_coolant": "Triggers a Coolant Flush consumable to dump heat fast.",
    "m_voip": "Push-to-talk voice comms with your team.",
    "joy_throttle": "Analog joystick throttle axis (set in MWO's joystick options).",
    "joy_turn": "Analog joystick turn axis (set in MWO's joystick options).",
    "joy_torso_rotateyaw": "Analog joystick torso yaw axis (left/right aim).",
    "joy_torso_rotatepitch": "Analog joystick torso pitch axis (up/down aim).",
}

_WG_RE = re.compile(r"^m_wg(\d+)$", re.IGNORECASE)


def help_text(action_id: str) -> str:
    """Short in-game description for an MWO action id ('' if unknown)."""
    if action_id in MWO_HELP:
        return MWO_HELP[action_id]
    m = _WG_RE.match(action_id)
    if m:
        return (f"Fires every weapon assigned to weapon group {m.group(1)} "
                "(set groups in the 'Mech loadout). Hold to keep firing; with "
                "chain-fire on they fire in sequence.")
    return ""


def action_label(action_id: str) -> str:
    """In-game label for an MWO action id ('' if unknown — caller may humanize)."""
    return MWO_LABELS.get(action_id, "")


def fallback_actions() -> List[str]:
    return list(MWO_FALLBACK_ACTIONS)


def hosas_default() -> Dict[str, Tuple[int, int]]:
    return dict(MWO_HOSAS_DEFAULT)


# ---------------------------------------------------------------------------
# Reading / writing actionmaps.xml
# ---------------------------------------------------------------------------
# A full <action ...>...</action> element (or self-closing <action .../>).
_ACTION_EL_RE = re.compile(r"<action\b[^>]*?(?:/>|>.*?</action>)",
                           re.IGNORECASE | re.DOTALL)
_NAME_RE = re.compile(r'\bname\s*=\s*"([^"]*)"', re.IGNORECASE)
# A joystick <rebind .../> child within an action element.
_JOY_REBIND_RE = re.compile(r'<rebind\b[^>]*?\bdevice\s*=\s*"joystick"[^>]*?/?>',
                            re.IGNORECASE)
_INPUT_RE = re.compile(r'(\binput\s*=\s*")[^"]*(")', re.IGNORECASE)


def parse_actions(text: str) -> List[str]:
    """Bindable action names in file order (de-duplicated)."""
    out: List[str] = []
    seen = set()
    for m in re.finditer(r"<action\b[^>]*?>", text, re.IGNORECASE | re.DOTALL):
        nm = _NAME_RE.search(m.group(0))
        if nm and nm.group(1) not in seen:
            seen.add(nm.group(1))
            out.append(nm.group(1))
    return out


def read_actions(path: str | None = None) -> List[str]:
    path = path or C.mwo_config_path()
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return parse_actions(fh.read())
    except OSError:
        return []


def _set_joystick(element: str, token: str) -> str:
    """Set the joystick <rebind> input on one <action> element (add if absent)."""
    mjoy = _JOY_REBIND_RE.search(element)
    if mjoy:                                   # update existing joystick rebind
        reb = mjoy.group(0)
        if _INPUT_RE.search(reb):
            new_reb = _INPUT_RE.sub(lambda mm: mm.group(1) + token + mm.group(2),
                                    reb, count=1)
        elif reb.endswith("/>"):
            new_reb = reb[:-2].rstrip() + f' input="{token}" />'
        else:
            new_reb = reb[:-1].rstrip() + f' input="{token}">'
        return element[:mjoy.start()] + new_reb + element[mjoy.end():]
    rebind = f'<rebind device="joystick" input="{token}" index="1"/>'
    if element.endswith("/>"):                 # <action .../> -> add a body
        return element[:-2].rstrip() + f">{rebind}</action>"
    idx = element.rfind("</action>")           # insert before </action>
    return element[:idx] + rebind + element[idx:]


def apply_to_text(text: str, action_to_token: Dict[str, str]
                  ) -> Tuple[str, List[str], List[str]]:
    """Bind each named action to a joystick input token.

    Returns (new_text, changed, missing). ``changed`` are actions found (and
    updated); ``missing`` are requested actions absent from the file.
    """
    found = set()
    changed: List[str] = []

    def repl(m: "re.Match[str]") -> str:
        element = m.group(0)
        nm = _NAME_RE.search(element)
        if not nm or nm.group(1) not in action_to_token:
            return element
        name = nm.group(1)
        found.add(name)
        new = _set_joystick(element, action_to_token[name])
        if new != element:
            changed.append(name)
        return new

    new_text = _ACTION_EL_RE.sub(repl, text)
    missing = [a for a in action_to_token if a not in found]
    return new_text, changed, missing


def apply_bindings(action_to_token: Dict[str, str], path: str | None = None,
                   backup: bool = True) -> dict:
    """Write a {action: joystick-token} map into MWO's actionmaps.xml.

    Returns {path, changed:[...], missing:[...], backup:path|None}. Raises
    FileNotFoundError if the file isn't present (run MWO once first).
    """
    path = path or C.mwo_config_path()
    if not os.path.isfile(path):
        raise FileNotFoundError(
            "actionmaps.xml not found — launch MechWarrior Online once so it "
            f"creates your profile.\nExpected near:\n{path}")

    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    new_text, changed, missing = apply_to_text(text, action_to_token)

    bpath = None
    if backup:
        bpath = f"{path}.{time.strftime('%Y%m%d-%H%M%S')}.bak"
        shutil.copy2(path, bpath)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(new_text)
    return {"path": path, "changed": changed, "missing": missing, "backup": bpath}
