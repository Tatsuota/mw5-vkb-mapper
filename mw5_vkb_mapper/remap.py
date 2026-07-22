"""Read/write the MechWarrior 5 ``HOTASMappings.Remap`` file.

The on-disk format (from PGI's official documentation) looks like::

    START_BIND
    NAME: THRUSTMASTER TWCS Throttle
    VID: 0x044F
    PID: 0xB687
    BUTTON: InButton=GenericUSBController_Button1, OutButtons=Throttle_Button1
    AXIS: InAxis=HOTAS_ZAxis, OutAxis=Throttle_Axis1, Invert=TRUE, Offset=0.5, DeadZoneMin=-0.08, DeadZoneMax=0.08, MapToDeadZone=TRUE

Blocks are separated by a blank line. There is no explicit end marker - a new
``START_BIND`` (or end of file) terminates the previous block.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List


def _fmt_num(value: float) -> str:
    """Format a float the way the .Remap file does: minimal but always with a
    decimal point (e.g. 0.5 -> '0.5', 0 -> '0.0', -0.498039 -> '-0.498039')."""
    if value == 0:
        value = 0.0  # collapse -0.0
    s = f"{value:.6f}".rstrip("0")
    if s.endswith("."):
        s += "0"
    return s


def _fmt_bool(value: bool) -> str:
    return "TRUE" if value else "FALSE"


def _parse_bool(text: str) -> bool:
    return text.strip().upper() == "TRUE"


def _parse_hex(text: str) -> int:
    text = text.strip()
    return int(text, 16)  # handles both '0x044F' and '044F'


@dataclass
class AxisBinding:
    in_axis: str
    out_axis: str
    invert: bool = False
    offset: float = -0.5
    deadzone_min: float = 0.0
    deadzone_max: float = 0.0
    map_to_deadzone: bool = False

    def to_line(self) -> str:
        return (
            "AXIS: "
            f"InAxis={self.in_axis}, "
            f"OutAxis={self.out_axis}, "
            f"Invert={_fmt_bool(self.invert)}, "
            f"Offset={_fmt_num(self.offset)}, "
            f"DeadZoneMin={_fmt_num(self.deadzone_min)}, "
            f"DeadZoneMax={_fmt_num(self.deadzone_max)}, "
            f"MapToDeadZone={_fmt_bool(self.map_to_deadzone)}"
        )


@dataclass
class ButtonBinding:
    in_button: str
    out_buttons: List[str] = field(default_factory=list)

    def to_line(self) -> str:
        return (
            "BUTTON: "
            f"InButton={self.in_button}, "
            f"OutButtons={'+'.join(self.out_buttons)}"
        )


@dataclass
class HatBinding:
    """A hat/POV switch mapping.

    MW5 stores hats as ordinary ``BUTTON`` lines whose ``InButton`` is a
    ``GenericUSBController_HatN`` token; the output is a ``*_HatN`` (single POV
    the in-game screen exposes) or one/more directional ``*_DPad*`` tokens.
    We model them separately so the GUI can give them their own section with
    8-way live feedback, but they serialize to the same ``BUTTON`` line.
    """

    in_hat: str
    out_buttons: List[str] = field(default_factory=list)

    def to_line(self) -> str:
        return (
            "BUTTON: "
            f"InButton={self.in_hat}, "
            f"OutButtons={'+'.join(self.out_buttons)}"
        )


@dataclass
class BindBlock:
    name: str
    vid: int
    pid: int
    buttons: List[ButtonBinding] = field(default_factory=list)
    hats: List[HatBinding] = field(default_factory=list)
    axes: List[AxisBinding] = field(default_factory=list)

    def to_text(self) -> str:
        lines = [
            "START_BIND",
            f"NAME: {self.name}",
            f"VID: 0x{self.vid:04X}",
            f"PID: 0x{self.pid:04X}",
        ]
        lines += [b.to_line() for b in self.buttons]
        lines += [h.to_line() for h in self.hats]
        lines += [a.to_line() for a in self.axes]
        return "\n".join(lines)


@dataclass
class RemapFile:
    blocks: List[BindBlock] = field(default_factory=list)

    def to_text(self) -> str:
        # Blocks separated by a single blank line, trailing newline at EOF.
        return "\n\n".join(block.to_text() for block in self.blocks) + "\n"

    # -- parsing ----------------------------------------------------------
    @classmethod
    def parse(cls, text: str) -> "RemapFile":
        blocks: List[BindBlock] = []
        current: BindBlock | None = None

        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                continue
            if line == "START_BIND":
                current = BindBlock(name="", vid=0, pid=0)
                blocks.append(current)
                continue
            if current is None:
                # tolerate junk before the first block
                continue

            key, _, rest = line.partition(":")
            key = key.strip().upper()
            rest = rest.strip()

            if key == "NAME":
                current.name = rest
            elif key == "VID":
                current.vid = _parse_hex(rest)
            elif key == "PID":
                current.pid = _parse_hex(rest)
            elif key == "BUTTON":
                hat = _parse_hat(rest)
                if hat is not None:
                    current.hats.append(hat)
                else:
                    current.buttons.append(_parse_button(rest))
            elif key == "AXIS":
                current.axes.append(_parse_axis(rest))
            # unknown keys are ignored

        return cls(blocks=blocks)

    @classmethod
    def load(cls, path: str) -> "RemapFile":
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return cls.parse(fh.read())

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8", newline="\r\n") as fh:
            fh.write(self.to_text())


def _split_kv(rest: str) -> dict:
    out = {}
    for token in rest.split(","):
        token = token.strip()
        if not token or "=" not in token:
            continue
        k, _, v = token.partition("=")
        out[k.strip()] = v.strip()
    return out


def _parse_button(rest: str) -> ButtonBinding:
    kv = _split_kv(rest)
    in_button = kv.get("InButton", "")
    raw_out = kv.get("OutButtons", "")
    out_buttons = [p.strip() for p in raw_out.split("+") if p.strip()]
    return ButtonBinding(in_button=in_button, out_buttons=out_buttons)


def _parse_hat(rest: str):
    """Return a HatBinding if this BUTTON line maps a hat, else None.

    Hats are identified by a ``Hat`` token in the ``InButton`` field (e.g.
    ``GenericUSBController_Hat1``)."""
    kv = _split_kv(rest)
    in_button = kv.get("InButton", "")
    if "Hat" not in in_button:
        return None
    raw_out = kv.get("OutButtons", "")
    out_buttons = [p.strip() for p in raw_out.split("+") if p.strip()]
    return HatBinding(in_hat=in_button, out_buttons=out_buttons)


def _parse_axis(rest: str) -> AxisBinding:
    kv = _split_kv(rest)

    def num(name: str, default: float) -> float:
        if name in kv:
            try:
                return float(kv[name])
            except ValueError:
                return default
        return default

    return AxisBinding(
        in_axis=kv.get("InAxis", ""),
        out_axis=kv.get("OutAxis", ""),
        invert=_parse_bool(kv.get("Invert", "FALSE")),
        offset=num("Offset", -0.5),
        deadzone_min=num("DeadZoneMin", 0.0),
        deadzone_max=num("DeadZoneMax", 0.0),
        map_to_deadzone=_parse_bool(kv.get("MapToDeadZone", "FALSE")),
    )
