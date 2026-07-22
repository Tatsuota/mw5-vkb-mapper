"""Generate sensible default mappings.

The classic HOSAS layout for MechWarrior 5 routes one physical stick to the
virtual *Joystick* device (torso aim) and the other to the virtual *Throttle*
device (movement). The user then binds those virtual axes to game actions on
MW5's in-game controls screen.
"""

from __future__ import annotations

from typing import List

from . import mw5_constants as C
from .devices import DeviceState
from .remap import AxisBinding, BindBlock, ButtonBinding, HatBinding

# Small centre deadzone so stick/twist drift doesn't creep the 'Mech. Easy to
# zero out per-axis in the GUI.
DEFAULT_DEADZONE = 0.05
MAX_OUT_AXES = 5
MAX_OUT_BUTTONS = 20
MAX_OUT_HATS = 8


def build_block(state: DeviceState, target: str, name: str | None = None) -> BindBlock:
    """Build one START_BIND block routing `state`'s inputs to `target`
    (``"Joystick"`` or ``"Throttle"``)."""
    out_axes = C.preset_axis_order(target)
    out_buttons = C.out_buttons_for(target)

    axes: List[AxisBinding] = []
    for i in range(min(state.num_axes, MAX_OUT_AXES)):
        in_axis = C.default_in_axis_for_index(i)
        out_axis = out_axes[i]

        # Centred defaults: centre = 0 = stop, push forward = forward, pull back =
        # reverse. No axis is inverted by default (on the VKB OT throttle the raw
        # axis already increases as you push forward). If a control runs the wrong
        # way, tick Invert on that row (and flip its offset sign to stay centred).
        invert = False
        offset = -0.5

        axes.append(
            AxisBinding(
                in_axis=in_axis,
                out_axis=out_axis,
                invert=invert,
                offset=offset,
                deadzone_min=-DEFAULT_DEADZONE,
                deadzone_max=DEFAULT_DEADZONE,
                map_to_deadzone=False,
            )
        )

    buttons: List[ButtonBinding] = []
    for i in range(min(state.num_buttons, MAX_OUT_BUTTONS)):
        buttons.append(
            ButtonBinding(
                in_button=f"GenericUSBController_Button{i + 1}",
                out_buttons=[out_buttons[i]],
            )
        )

    hats: List[HatBinding] = []
    for i in range(min(state.num_hats, MAX_OUT_HATS)):
        hats.append(
            HatBinding(
                in_hat=f"GenericUSBController_Hat{i + 1}",
                out_buttons=[f"{target}_Hat_{i + 1}"],  # underscore: matches game
            )
        )

    return BindBlock(
        name=name or f"{state.name} ({target})",
        vid=state.vid,
        pid=state.pid,
        buttons=buttons,
        hats=hats,
        axes=axes,
    )


def build_hosas(states: List[DeviceState], joystick_index: int, throttle_index: int) -> List[BindBlock]:
    """Build the two blocks for a HOSAS setup.

    `joystick_index` is the stick used for torso aim (-> Joystick_*),
    `throttle_index` is the stick used for movement (-> Throttle_*).
    """
    by_index = {s.index: s for s in states}
    blocks: List[BindBlock] = []
    if joystick_index in by_index:
        blocks.append(build_block(by_index[joystick_index], C.TARGET_JOYSTICK))
    if throttle_index in by_index:
        blocks.append(build_block(by_index[throttle_index], C.TARGET_THROTTLE))
    return blocks
