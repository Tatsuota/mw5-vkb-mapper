"""Joystick enumeration and live polling via pygame/SDL.

Why pygame: it is the most reliable cross-device way to read DirectInput
controllers on Windows, and SDL exposes a stable GUID we can decode into the
VID/PID that MechWarrior 5 keys its bindings on.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

try:
    import pygame

    PYGAME_AVAILABLE = True
    PYGAME_IMPORT_ERROR = ""
except Exception as exc:  # pragma: no cover - depends on environment
    pygame = None  # type: ignore
    PYGAME_AVAILABLE = False
    PYGAME_IMPORT_ERROR = str(exc)


def vid_pid_from_guid(guid: str) -> tuple[int, int]:
    """Decode an SDL joystick GUID (32 hex chars) into (vid, pid).

    SDL layout for USB devices: bytes [0:2]=bus, [2:4]=crc16, [4:6]=vendor,
    [6:8]=0, [8:10]=product, ... all little-endian. As a hex string that puts
    the vendor at chars 8-11 and the product at chars 16-19, byte-swapped.
    """
    if not guid or len(guid) < 20:
        return (0, 0)
    try:
        vid = int(guid[10:12] + guid[8:10], 16)
        pid = int(guid[18:20] + guid[16:18], 16)
    except ValueError:
        return (0, 0)
    return (vid, pid)


@dataclass
class DeviceState:
    """Live snapshot of a connected controller."""

    index: int
    name: str
    guid: str
    vid: int
    pid: int
    num_axes: int
    num_buttons: int
    num_hats: int
    axes: List[float] = field(default_factory=list)
    buttons: List[bool] = field(default_factory=list)
    hats: List[tuple] = field(default_factory=list)

    @property
    def vid_hex(self) -> str:
        return f"0x{self.vid:04X}"

    @property
    def pid_hex(self) -> str:
        return f"0x{self.pid:04X}"


class DeviceManager:
    """Owns the pygame joystick subsystem and the set of open joysticks."""

    def __init__(self) -> None:
        self._joysticks: Dict[int, "pygame.joystick.Joystick"] = {}
        self._initialized = False

    def init(self) -> None:
        if not PYGAME_AVAILABLE:
            raise RuntimeError(
                "pygame is not installed. Run: pip install pygame"
            )
        if not self._initialized:
            # No video window needed; just the joystick subsystem.
            pygame.init()
            pygame.joystick.init()
            self._initialized = True

    def refresh(self) -> List[DeviceState]:
        """(Re)open all connected joysticks and return their static info."""
        self.init()
        # Re-init to pick up hot-plugged devices.
        pygame.joystick.quit()
        pygame.joystick.init()
        self._joysticks.clear()

        states: List[DeviceState] = []
        for i in range(pygame.joystick.get_count()):
            js = pygame.joystick.Joystick(i)
            js.init()
            self._joysticks[i] = js
            guid = ""
            try:
                guid = js.get_guid()
            except Exception:
                pass
            vid, pid = vid_pid_from_guid(guid)
            states.append(
                DeviceState(
                    index=i,
                    name=js.get_name(),
                    guid=guid,
                    vid=vid,
                    pid=pid,
                    num_axes=js.get_numaxes(),
                    num_buttons=js.get_numbuttons(),
                    num_hats=js.get_numhats(),
                )
            )
        return states

    def poll(self) -> Dict[int, DeviceState]:
        """Pump events and read the live value of every open joystick."""
        if not self._initialized:
            return {}
        pygame.event.pump()
        out: Dict[int, DeviceState] = {}
        for i, js in self._joysticks.items():
            try:
                axes = [js.get_axis(a) for a in range(js.get_numaxes())]
                buttons = [bool(js.get_button(b)) for b in range(js.get_numbuttons())]
                hats = [js.get_hat(h) for h in range(js.get_numhats())]
            except Exception:
                continue
            guid = js.get_guid() if hasattr(js, "get_guid") else ""
            vid, pid = vid_pid_from_guid(guid)
            out[i] = DeviceState(
                index=i,
                name=js.get_name(),
                guid=guid,
                vid=vid,
                pid=pid,
                num_axes=len(axes),
                num_buttons=len(buttons),
                num_hats=len(hats),
                axes=axes,
                buttons=buttons,
                hats=hats,
            )
        return out

    def quit(self) -> None:
        if self._initialized:
            pygame.joystick.quit()
            pygame.quit()
            self._initialized = False


def find_collisions(states: List[DeviceState]) -> List[tuple[int, int]]:
    """Return VID/PID pairs shared by 2+ devices.

    This is the HOSAS gotcha: MW5 matches bindings by VID/PID, so two devices
    with the same VID/PID cannot be told apart. VKB sticks can be given a
    distinct Product ID in VKBDevCfg to fix this.
    """
    seen: Dict[tuple[int, int], int] = {}
    collisions: List[tuple[int, int]] = []
    for s in states:
        key = (s.vid, s.pid)
        seen[key] = seen.get(key, 0) + 1
    for key, count in seen.items():
        if count > 1 and key != (0, 0):
            collisions.append(key)
    return collisions
