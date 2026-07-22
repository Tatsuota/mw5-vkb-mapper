"""Named mapping profiles.

A *profile* is just a ``HOTASMappings.Remap`` file kept under our own app data
folder (``%LOCALAPPDATA%/mw5-vkb-mapper/profiles``) instead of the game's
SavedHOTAS directory. This lets the user keep several mappings around
(e.g. "Combat", "Scouting") and switch between them, separately from the single
live file the game actually reads.

Saving a profile does *not* write to the game; the user still clicks
"Save .Remap" to push the current mapping to MW5.
"""

from __future__ import annotations

import os
import re
from typing import List

from . import mw5_constants as C
from .remap import RemapFile

PROFILE_EXT = ".Remap"
# Profile names become file names, so keep them filesystem-safe.
_SAFE_NAME = re.compile(r"[^A-Za-z0-9 _.\-()]")


def sanitize_name(name: str) -> str:
    """Turn a user-entered profile name into a safe file stem."""
    name = _SAFE_NAME.sub("_", name).strip()
    return name or "Profile"


def _path_for(name: str) -> str:
    return os.path.join(C.profiles_dir(), sanitize_name(name) + PROFILE_EXT)


def list_profiles() -> List[str]:
    """Return saved profile names (file stems), sorted, without extension."""
    folder = C.profiles_dir()
    if not os.path.isdir(folder):
        return []
    names = [
        os.path.splitext(f)[0]
        for f in os.listdir(folder)
        if f.lower().endswith(PROFILE_EXT.lower())
    ]
    return sorted(names, key=str.lower)


def save_profile(name: str, remap: RemapFile) -> str:
    """Write ``remap`` to a profile and return the path it was saved to."""
    os.makedirs(C.profiles_dir(), exist_ok=True)
    path = _path_for(name)
    remap.save(path)
    return path


def load_profile(name: str) -> RemapFile:
    return RemapFile.load(_path_for(name))


def delete_profile(name: str) -> bool:
    """Delete a profile. Returns True if a file was removed."""
    path = _path_for(name)
    if os.path.isfile(path):
        os.remove(path)
        return True
    return False


def profile_exists(name: str) -> bool:
    return os.path.isfile(_path_for(name))
