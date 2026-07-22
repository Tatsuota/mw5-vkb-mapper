"""Write MechWarrior 5 *stage-2* bindings — the in-game button -> action
commands — into ``GameUserSettings.ini``.

The ``.Remap`` file only routes a physical input to a virtual ``Joystick_*`` /
``Throttle_*`` token. What that virtual token actually *does* in the cockpit is
decided by ``GameUserSettings.ini``:

    InputTypeToActionKeyMap=( (Keyboard_Mouse,(ActionKeyMaps=(...))),
                              (GamePad,       (ActionKeyMaps=(...))),
                              (Joystick,      (ActionKeyMaps=(...))) )

We surgically rewrite only the ``BoundedKeys`` of the actions we care about
inside the **Joystick** ``ActionKeyMaps`` list, leaving every other action,
the Keyboard_Mouse/GamePad maps, and the rest of the file untouched. The axis
side (``InputTypeToAxisKeyList``) is already correct in both games, so we don't
touch it — the matching axis fix lives in the ``.Remap``.

Both MW5 titles use the same format; only the location and the available
action names differ, so each game gets its own profile.
"""

from __future__ import annotations

import os
import re
import shutil
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import mw5_constants as C

_ACTION_RE = re.compile(r'ActionName="([^"]+)"')
_KEY_LINE = "InputTypeToActionKeyMap="


# ---------------------------------------------------------------------------
# Per-game command profiles
# ---------------------------------------------------------------------------
# A full HOSAS layout: every physical button on both sticks gets an in-game
# action. Aim stick -> Joystick_*, throttle stick -> Throttle_*. Keyed by action
# (the file is action->keys); these action names are shared by both MW5 titles
# (a game without a given action just skips it).
_CORE_HOSAS: Dict[str, List[str]] = {
    # --- Aim stick (Joystick) buttons 1-20 ---
    "FireWeaponGroup1": ["Joystick_Button1"],
    "FireWeaponGroup2": ["Joystick_Button2"],
    "FireWeaponGroup3": ["Joystick_Button3"],
    "FireWeaponGroup4": ["Joystick_Button4"],
    "CenterTorso": ["Joystick_Button5"],
    "CycleZoom": ["Joystick_Button6"],
    "ToggleChainFire": ["Joystick_Button7"],
    "ToggleBattleGridPanel": ["Joystick_Button8"],
    "TargetNearestHostile": ["Joystick_Button9"],
    "ToggleOverride": ["Joystick_Button10"],
    "ToggleNightVision": ["Joystick_Button11"],
    "ClearTarget": ["Joystick_Button12"],
    "TogglePower": ["Joystick_Button13"],
    "ToggleFreeLook": ["Joystick_Button14"],
    "ToggleHUD": ["Joystick_Button15"],
    "ToggleObjectivePanel": ["Joystick_Button16"],
    "TargetNextFriendly": ["Joystick_Button17"],
    "TargetPrevHostile": ["Joystick_Button18"],
    "Interact": ["Joystick_Button19"],
    "ToggleView": ["Joystick_Button20"],
    # --- Aim stick hat (POV) directions ---
    "IncreaseZoom": ["Joystick_Hat_1"],
    "TargetNextHostile": ["Joystick_Hat_3"],
    "DecreaseZoom": ["Joystick_Hat_5"],
    "TargetNearestHostileToCrosshair": ["Joystick_Hat_7"],
    # --- Throttle stick buttons 1-20 ---
    "ActivateJumpJets": ["Throttle_Button1"],
    "FireWeaponGroup6": ["Throttle_Button2"],
    "FireWeaponGroup5": ["Throttle_Button3"],
    "SelectPreviousWeapon": ["Throttle_Button4"],
    "SelectNextWeapon": ["Throttle_Button5"],
    "ToggleWeaponGroup": ["Throttle_Button6"],
    "ActivateMASC": ["Throttle_Button7"],
    "Sprint": ["Throttle_Button8"],
    "Jump": ["Throttle_Button9"],
    "CenterLegs": ["Throttle_Button10"],
    "CycleECMMode": ["Throttle_Button11"],
    "ToggleThrottleDecay": ["Throttle_Button12"],
    "Stop": ["Throttle_Button13"],
    "TemporaryToggleArmLock": ["Throttle_Button14"],
    "PermanentToggleArmLock": ["Throttle_Button15"],
    "DispatchLance": ["Throttle_Button16"],
    "DispatchLanceMate1": ["Throttle_Button17"],
    "DispatchLanceMate2": ["Throttle_Button18"],
    "DispatchLanceMate3": ["Throttle_Button19"],
    "MoveAtFormationSpeed": ["Throttle_Button20"],
    # --- Throttle stick hat (POV) directions ---
    "SelectNextWeaponGroup": ["Throttle_Hat_1"],
    "ToggleMASC": ["Throttle_Hat_3"],
    "SelectPreviousWeaponGroup": ["Throttle_Hat_5"],
    "ToggleFreeCamera": ["Throttle_Hat_7"],
}


@dataclass
class GameProfile:
    key: str
    name: str
    appdir: str
    # GameUserSettings.ini lives under one of these Config subfolders.
    config_subdirs: List[str] = field(default_factory=list)
    hosas_default: Dict[str, List[str]] = field(default_factory=dict)


GAME_PROFILES: Dict[str, GameProfile] = {
    "mercs": GameProfile(
        key="mercs", name="MechWarrior 5: Mercenaries", appdir="MW5Mercs",
        config_subdirs=["WindowsNoEditor", "Windows"],
        hosas_default=dict(_CORE_HOSAS),
    ),
    "clans": GameProfile(
        key="clans", name="MechWarrior 5: Clans", appdir="MW5Clans",
        config_subdirs=["Windows", "WindowsNoEditor"],
        hosas_default=dict(_CORE_HOSAS),
    ),
}


# Fallback action list (used if the game's settings file can't be read yet).
DEFAULT_ACTIONS: List[str] = sorted(_CORE_HOSAS.keys())

# A keybinding-friendly order for the action list: weapons first, then movement,
# 'Mech systems, targeting, view/HUD, lance commands, misc. Actions the game
# doesn't have are skipped; any extras it does have are appended after these.
ORDERED_ACTIONS: List[str] = [
    # weapons
    "FireWeaponGroup1", "FireWeaponGroup2", "FireWeaponGroup3",
    "FireWeaponGroup4", "FireWeaponGroup5", "FireWeaponGroup6",
    "ToggleWeaponGroup", "ToggleChainFire",
    "SelectNextWeapon", "SelectPreviousWeapon",
    "SelectNextWeaponGroup", "SelectPreviousWeaponGroup",
    # movement
    "ActivateJumpJets", "ActivateMASC", "Sprint", "Jump", "Stop",
    "ToggleThrottleDecay", "SetThrottleToMax",
    # 'Mech systems
    "CenterTorso", "CenterLegs", "TogglePower", "ToggleOverride",
    "CycleECMMode", "ToggleNightVision",
    # targeting
    "TargetNearestHostileToCrosshair", "TargetNearestHostile",
    "TargetNextHostile", "TargetPrevHostile", "ClearTarget",
    "TargetNearestFriendlyToCrosshair", "TargetNextFriendly", "TargetPrevFriendly",
    # view / HUD
    "CycleZoom", "IncreaseZoom", "DecreaseZoom", "ToggleFreeLook",
    "ToggleHUD", "ToggleObjectivePanel", "ToggleBattleGridPanel", "ToggleView",
    # lance
    "DispatchLance", "DispatchLanceMate1", "DispatchLanceMate2",
    "DispatchLanceMate3", "DispatchLanceMate4", "MoveAtFormationSpeed",
    "CancelOrders",
    # misc
    "Interact", "TemporaryToggleArmLock", "PermanentToggleArmLock", "EjectPilot",
]


def ordered_actions(game_key: str) -> List[str]:
    """Available actions for a game, in keybinding-flow order (curated first,
    then any extras the game exposes). For MWO the order is its file order."""
    if C.engine_for(game_key) == "cryengine":
        from . import mwo
        avail = list_actions(game_key)
        pref = [a for a in mwo.MWO_FALLBACK_ACTIONS if a in set(avail)]
        return pref + [a for a in avail if a not in set(pref)]
    avail = list_actions(game_key)
    avail_set = set(avail)
    out = [a for a in ORDERED_ACTIONS if a in avail_set]
    out += [a for a in avail if a not in set(out)]
    return out


# Friendly labels matching MW5's in-game controls menu wording. Anything not
# listed falls back to a CamelCase humanizer ("FireWeaponGroup1" -> "Fire
# Weapon Group 1"). Keyed by the internal action id stored in the config.
ACTION_LABELS: Dict[str, str] = {
    "ThrottleIncrease": "Throttle Up",
    "ThrottleDecrease": "Throttle Down",
    "SetThrottleToMax": "Throttle 100%",
    "SetThrottleTo10": "Throttle 10%", "SetThrottleTo20": "Throttle 20%",
    "SetThrottleTo30": "Throttle 30%", "SetThrottleTo40": "Throttle 40%",
    "SetThrottleTo50": "Throttle 50%", "SetThrottleTo60": "Throttle 60%",
    "SetThrottleTo70": "Throttle 70%", "SetThrottleTo80": "Throttle 80%",
    "SetThrottleTo90": "Throttle 90%",
    "ToggleThrottleDecay": "Toggle Throttle Decay",
    "Stop": "Full Stop",
    "Left": "Turn Left", "Right": "Turn Right",
    "FireWeaponGroup1": "Fire Weapon Group 1",
    "FireWeaponGroup2": "Fire Weapon Group 2",
    "FireWeaponGroup3": "Fire Weapon Group 3",
    "FireWeaponGroup4": "Fire Weapon Group 4",
    "FireWeaponGroup5": "Fire Weapon Group 5",
    "FireWeaponGroup6": "Fire Weapon Group 6",
    "SelectPreviousWeapon": "Select Previous Weapon",
    "SelectNextWeapon": "Select Next Weapon",
    "SelectPreviousWeaponGroup": "Select Previous Weapon Group",
    "SelectNextWeaponGroup": "Select Next Weapon Group",
    "ToggleWeaponGroup": "Toggle Weapon Group",
    "ToggleChainFire": "Toggle Chain Fire",
    "ToggleFreeLook": "Toggle Free Look",
    "ActivateJumpJets": "Jump Jets",
    "ToggleJumpJets": "Toggle Jump Jets",
    "ActivateMASC": "MASC / Speed Boost",
    "ToggleMASC": "Toggle MASC",
    "CycleECMMode": "Cycle ECM Mode",
    "Jump": "Jump", "Sprint": "Sprint",
    "InGameMenu": "In-Game Menu",
    "CenterTorso": "Center Torso", "CenterLegs": "Center Legs / Realign",
    "TogglePower": "Toggle Reactor Power",
    "ToggleOverride": "Override Shutdown / Heat Override",
    "TargetNearestHostileToCrosshair": "Target Nearest Enemy Under Reticle",
    "TargetNearestHostile": "Target Nearest Enemy",
    "TargetNextHostile": "Target Next Enemy",
    "TargetPrevHostile": "Target Previous Enemy",
    "TargetNearestFriendlyToCrosshair": "Target Nearest Friendly Under Reticle",
    "TargetNextFriendly": "Target Next Friendly",
    "TargetPrevFriendly": "Target Previous Friendly",
    "ClearTarget": "Clear Target",
    "ToggleObjectivePanel": "Toggle Objectives Panel",
    "CycleZoom": "Cycle Zoom",
    "IncreaseZoom": "Zoom In", "DecreaseZoom": "Zoom Out",
    "ToggleBattleGridPanel": "Toggle Battlegrid",
    "Interact": "Interact",
    "ToggleHUD": "Toggle HUD",
    "MoveAtFormationSpeed": "Move at Formation Speed",
    "ToggleFreeCamera": "Toggle Free Camera",
    "ToggleNightVision": "Toggle Night Vision / Thermal",
    "DispatchLance": "Command All Lancemates",
    "DispatchLanceMate1": "Command Lancemate 1",
    "DispatchLanceMate2": "Command Lancemate 2",
    "DispatchLanceMate3": "Command Lancemate 3",
    "DispatchLanceMate4": "Command Lancemate 4",
    "CancelOrders": "Cancel Orders",
    "TemporaryToggleArmLock": "Arm Lock (Hold)",
    "PermanentToggleArmLock": "Toggle Arm Lock",
    "EjectPilot": "Eject",
    "ToggleView": "Toggle 1st / 3rd Person",
    "SwitchMech": "Switch 'Mech",
}


def _humanize(action: str) -> str:
    """CamelCase / snake_case / trailing-number id -> spaced Title-ish label.

    Handles both MW5 (``FireWeaponGroup1``) and MWO (``fire_weapon1``) styles."""
    s = action.replace("_", " ")
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", s)         # fooBar -> foo Bar
    s = re.sub(r"(?<=[A-Za-z])(?=[0-9])", " ", s)         # Group1 -> Group 1
    s = re.sub(r"\s+", " ", s).strip()
    # Title-case all-lowercase words (MWO ids); leave CamelCase/acronyms intact.
    return " ".join(w[:1].upper() + w[1:] if w.islower() else w for w in s.split())


def display_name(action: str) -> str:
    """Friendly, in-game-matching label for an action id (MW5 or MWO)."""
    from . import mwo
    return (mwo.action_label(action) or ACTION_LABELS.get(action)
            or _humanize(action))


# Short, detailed descriptions of what each action does in the cockpit. Shown in
# the ⓘ popup next to a control. Keep each to a sentence or two.
ACTION_HELP: Dict[str, str] = {
    "ThrottleIncrease": "Steps the throttle up — the 'Mech accelerates forward.",
    "ThrottleDecrease": "Steps the throttle down; past zero it reverses.",
    "SetThrottleToMax": "Instantly sets throttle to 100% forward.",
    "ToggleThrottleDecay": "Toggles whether throttle springs back to zero when you "
        "let go of the axis — handy for a self-centering analog throttle.",
    "Stop": "Cuts throttle to zero so the 'Mech comes to a stop.",
    "Left": "Turns the legs left (steers the chassis).",
    "Right": "Turns the legs right (steers the chassis).",
    "SelectPreviousWeapon": "Selects the previous individual weapon for single fire.",
    "SelectNextWeapon": "Selects the next individual weapon for single fire.",
    "SelectPreviousWeaponGroup": "Switches to the previous weapon group.",
    "SelectNextWeaponGroup": "Switches to the next weapon group.",
    "ToggleWeaponGroup": "Adds/removes the selected weapon from the active group.",
    "ToggleChainFire": "Chain fire: weapons in a group fire one after another instead "
        "of all together — less heat spike and screen shake.",
    "ToggleFreeLook": "Look around the cockpit without turning your torso (hold/toggle).",
    "ActivateJumpJets": "Fires jump jets to leap or hover, if your 'Mech has them. "
        "Hold to keep thrusting upward.",
    "ToggleJumpJets": "Toggles continuous jump-jet thrust on/off.",
    "ActivateMASC": "Engages MASC for a burst of extra speed. Builds heat fast and "
        "can damage your legs if you hold it too long.",
    "ToggleMASC": "Toggles MASC on/off rather than holding it.",
    "CycleECMMode": "Cycles your ECM between disrupt / counter / off (if equipped).",
    "Jump": "Jump — fires jump jets / context jump.",
    "Sprint": "Brief sprint for extra speed.",
    "CenterTorso": "Snaps your torso back to line up with your legs.",
    "CenterLegs": "Turns your legs to face wherever your torso is aiming.",
    "TogglePower": "Shuts the reactor down or powers back up. Shutdown hides your heat "
        "signature but disables weapons and movement.",
    "ToggleOverride": "Overrides the auto-shutdown so you keep fighting while overheating "
        "— risks an ammo explosion.",
    "TargetNearestHostileToCrosshair": "Locks the enemy closest to your reticle.",
    "TargetNearestHostile": "Locks the nearest enemy to your 'Mech.",
    "TargetNextHostile": "Cycles to the next enemy target.",
    "TargetPrevHostile": "Cycles to the previous enemy target.",
    "TargetNearestFriendlyToCrosshair": "Locks the friendly closest to your reticle "
        "(for issuing orders).",
    "TargetNextFriendly": "Cycles to the next friendly unit.",
    "TargetPrevFriendly": "Cycles to the previous friendly unit.",
    "ClearTarget": "Drops your current target lock.",
    "ToggleObjectivePanel": "Shows/hides the mission objectives panel.",
    "CycleZoom": "Cycles through the available zoom levels.",
    "IncreaseZoom": "Zooms the view in a step.",
    "DecreaseZoom": "Zooms the view out a step.",
    "ToggleBattleGridPanel": "Opens the Battlegrid tactical map to command your lance.",
    "Interact": "Interacts with the highlighted object (switches, pickups, etc.).",
    "ToggleHUD": "Shows or hides the HUD overlay.",
    "MoveAtFormationSpeed": "Matches your speed to the lance's formation pace.",
    "ToggleFreeCamera": "Toggles a detached free-look camera.",
    "ToggleNightVision": "Cycles night-vision / thermal viewing modes.",
    "DispatchLance": "Orders your whole lance to move to or attack your target.",
    "DispatchLanceMate1": "Orders lancemate 1 to your target/position.",
    "DispatchLanceMate2": "Orders lancemate 2 to your target/position.",
    "DispatchLanceMate3": "Orders lancemate 3 to your target/position.",
    "DispatchLanceMate4": "Orders lancemate 4 to your target/position.",
    "CancelOrders": "Cancels lance orders and returns them to formation.",
    "TemporaryToggleArmLock": "While held, locks your arm weapons to the torso aim point.",
    "PermanentToggleArmLock": "Toggles arm-lock: arms track the torso, or aim freely.",
    "EjectPilot": "Ejects the pilot and abandons the 'Mech.",
    "ToggleView": "Switches between first-person cockpit and third-person view.",
    "SwitchMech": "Switches control to another 'Mech, where the mission allows it.",
}

_FIRE_RE = re.compile(r"^FireWeaponGroup(\d+)$")
_THR_RE = re.compile(r"^SetThrottleTo(\d+)$")


def help_text(action: str) -> str:
    """Short description of what an action does in-game ('' if none known)."""
    from . import mwo
    mwo_help = mwo.help_text(action)
    if mwo_help:
        return mwo_help
    if action in ACTION_HELP:
        return ACTION_HELP[action]
    m = _FIRE_RE.match(action)
    if m:
        return (f"Fires every weapon you've assigned to weapon group {m.group(1)} "
                "(set groups in the loadout screen). With chain fire on, they fire "
                "in sequence instead of all at once.")
    m = _THR_RE.match(action)
    if m:
        return f"Instantly sets the throttle to {m.group(1)}% of full forward speed."
    return ""


# What each analog axis FUNCTION does in the cockpit (shown on hover / ⓘ).
AXIS_HELP: Dict[str, str] = {
    "Joystick_Axis1": "Pitches your torso up and down — vertical aim.",
    "Joystick_Axis2": "Yaws your torso left and right — horizontal aim.",
    "Joystick_Axis3": "Turns your legs (rotates the hips) to steer the chassis.",
    "Throttle_Axis1": "Throttle: push forward to accelerate, pull back to slow and "
                      "reverse; centre is a full stop.",
}


def axis_help_text(out_axis: str) -> str:
    """Short description of what an axis function does in-game ('' if none)."""
    return AXIS_HELP.get(out_axis, "")


def clip_search_url(action: str) -> str:
    """A YouTube search URL for gameplay of this action (opened in a browser)."""
    from urllib.parse import quote_plus
    return ("https://www.youtube.com/results?search_query="
            + quote_plus(f"MechWarrior 5 {display_name(action)}"))


def list_actions(game_key: str) -> List[str]:
    """All in-game actions you can bind for this game.

    Read live from the game's GameUserSettings.ini (so it reflects exactly what
    the title supports), falling back to a static list if it's not available.
    Cinematic/menu-only actions are filtered out to keep the dropdown usable.

    MechWarrior Online (CryEngine) instead reads its action names straight from
    actionmaps.xml (its analog joy_* axes excluded — those are bound as axes, not
    buttons), falling back to a curated MWO list if the file isn't there yet.
    """
    if C.engine_for(game_key) == "cryengine":
        from . import mwo
        acts = [a for a in mwo.read_actions() if not mwo.is_axis_action(a)]
        return acts or mwo.fallback_actions()

    path = gus_path(game_key)
    if path:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            i = text.find("(Joystick,")
            m = text.find("ActionKeyMaps=", i)
            o = text.find("(", m + len("ActionKeyMaps="))
            c = _match_paren(text, o)
            acts = _ACTION_RE.findall(text[o:c])
            useful = sorted({a for a in acts if not a.startswith("Cinematics")})
            if useful:
                return useful
        except (OSError, ValueError):
            pass
    return list(DEFAULT_ACTIONS)


# Config subfolders UE titles use for GameUserSettings.ini, newest first.
_CONFIG_SUBDIRS = ["WindowsNoEditor", "Windows", "WindowsClient", "WindowsServer"]


def game_name(game_key: str) -> str:
    """Friendly name for a game key (curated, else its folder name)."""
    prof = GAME_PROFILES.get(game_key)
    if prof:
        return prof.name
    appdir = C.game_appdir(game_key)
    return appdir or game_key


def default_button_map(game_key: str) -> Dict[str, List[str]]:
    """Default action->keys map for a game (curated profile, else the shared
    HOSAS default — so an auto-detected MW title still gets sensible defaults).

    MechWarrior Online has its own action vocabulary, so it gets no prefill —
    you assign each control explicitly."""
    if C.engine_for(game_key) == "cryengine":
        return {}
    prof = GAME_PROFILES.get(game_key)
    return dict(prof.hosas_default) if prof else dict(_CORE_HOSAS)


def reverse_map(game_key: str) -> Dict[str, str]:
    """virtual key -> in-game action, from a game's default profile."""
    out: Dict[str, str] = {}
    for action, keys in default_button_map(game_key).items():
        for k in keys:
            out[k] = action
    return out


def gus_path(game_key: str) -> Optional[str]:
    """Locate GameUserSettings.ini for a game (known or auto-detected)."""
    appdir = C.game_appdir(game_key)
    if not appdir:
        return None
    prof = GAME_PROFILES.get(game_key)
    subdirs = (prof.config_subdirs if prof else []) + _CONFIG_SUBDIRS
    base = os.path.join(C.local_appdata(), appdir, "Saved", "Config")
    for sub in subdirs:
        p = os.path.join(base, sub, "GameUserSettings.ini")
        if os.path.isfile(p):
            return p
    return None


# ---------------------------------------------------------------------------
# Minimal paren-aware parsing of the one giant config line
# ---------------------------------------------------------------------------
def _match_paren(s: str, i: int) -> int:
    """Given s[i] == '(', return the index of the matching ')'."""
    depth = 0
    for j in range(i, len(s)):
        if s[j] == "(":
            depth += 1
        elif s[j] == ")":
            depth -= 1
            if depth == 0:
                return j
    raise ValueError("unbalanced parentheses")


def _split_top(s: str) -> List[str]:
    """Split a comma-separated list on commas at paren depth 0."""
    out, depth, start = [], 0, 0
    for i, ch in enumerate(s):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            out.append(s[start:i])
            start = i + 1
    out.append(s[start:])
    return [p for p in out if p.strip()]


def _build_entry(action: str, keys: List[str]) -> str:
    if not keys:
        return f'(ActionName="{action}")'
    keyparts = ",".join(f"(Key={k})" for k in keys)
    return f'(ActionName="{action}",BoundedKeys=({keyparts}))'


def apply_to_text(text: str, action_to_keys: Dict[str, List[str]]) -> tuple[str, List[str], List[str]]:
    """Return (new_text, changed_actions, missing_actions).

    Only the Joystick ActionKeyMaps entries are touched; an action listed in
    ``action_to_keys`` that the game doesn't expose is reported in `missing`.
    """
    lines = text.splitlines(keepends=True)
    for li, line in enumerate(lines):
        if not line.lstrip().startswith(_KEY_LINE):
            continue
        jpos = line.find("(Joystick,")
        if jpos == -1:
            raise ValueError("no Joystick input map found")
        akm_marker = line.find("ActionKeyMaps=", jpos)
        open_paren = line.find("(", akm_marker + len("ActionKeyMaps="))
        close_paren = _match_paren(line, open_paren)
        inner = line[open_paren + 1:close_paren]

        entries = _split_top(inner)
        seen, changed = set(), []
        for ei, entry in enumerate(entries):
            m = _ACTION_RE.search(entry)
            if not m:
                continue
            action = m.group(1)
            seen.add(action)
            if action in action_to_keys:
                entries[ei] = _build_entry(action, action_to_keys[action])
                changed.append(action)

        missing = [a for a in action_to_keys if a not in seen]
        new_inner = ",".join(entries)
        new_line = line[:open_paren + 1] + new_inner + line[close_paren:]
        lines[li] = new_line
        return "".join(lines), changed, missing

    raise ValueError("InputTypeToActionKeyMap line not found")


def apply_bindings(game_key: str, action_to_keys: Optional[Dict[str, List[str]]] = None,
                   backup: bool = True) -> dict:
    """Apply a button->action profile to a game's GameUserSettings.ini.

    Returns a dict: {path, changed:[...], missing:[...], backup:path|None}.
    Raises FileNotFoundError if the game settings file isn't present.
    """
    path = gus_path(game_key)
    if not path:
        raise FileNotFoundError(
            f"GameUserSettings.ini not found for {game_name(game_key)} — launch "
            "the game once so it creates its config.")
    mapping = (action_to_keys if action_to_keys is not None
               else default_button_map(game_key))

    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    new_text, changed, missing = apply_to_text(text, mapping)

    bpath = None
    if backup:
        bpath = f"{path}.{time.strftime('%Y%m%d-%H%M%S')}.bak"
        shutil.copy2(path, bpath)
    # UE config uses CRLF; preserve that.
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(new_text)
    return {"path": path, "changed": changed, "missing": missing, "backup": bpath}
