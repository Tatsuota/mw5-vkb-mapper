"""A photo-based VKB Gladiator stick view for the editor.

While you choose keybinds, this shows an actual photo of the device with a
live-highlight marker over each mapped control. Each marker carries the
physical button/hat number it (probably) reports and lights up green as you
press it — so you can *confirm* which physical input is which, the same
self-correcting idea as the live axis bars.

Two grips are bundled (``assets/standard.png`` and ``assets/ota.png``) and
switchable at runtime:

* ``Standard`` — the VKB Gladiator NXT EVO flight grip (Space Combat grip).
* ``OTA``      — the Omni Throttle Adapter grip (used as a throttle).

Photos are VKB product images, used locally for identification. Marker
coordinates are best-effort placements over the photo (normalised 0..1); the
live highlight is the source of truth and the tables below are easy to tweak.

If Pillow or an image is missing, the view falls back to a simple schematic so
the app still runs.
"""

from __future__ import annotations

import os
import sys
import tkinter as tk
from dataclasses import dataclass, field
from tkinter import ttk
from typing import Dict, List, Optional

from . import mw5_constants as C
from . import theme

try:
    from PIL import Image, ImageTk
    PIL_AVAILABLE = True
except Exception:  # pragma: no cover - depends on environment
    Image = ImageTk = None  # type: ignore
    PIL_AVAILABLE = False

if getattr(sys, "frozen", False):  # bundled by PyInstaller
    ASSETS_DIR = os.path.join(sys._MEIPASS, "mw5_vkb_mapper", "assets")
else:
    ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")

# Square display size for the photo (px). Photos are square (300x300).
DISPLAY = 250
MARK_R = 9  # marker radius

# Colours
COL_MARK = "#f4f4f4"
COL_MARK_OUT = "#1c1f24"
COL_ACTIVE = "#2e9e3f"
COL_ACTIVE_TXT = "#ffffff"
COL_TXT = "#1c1f24"
COL_HAT = "#dbe4f0"
COL_DIM = "#b8bdc4"

_HAT_ARROWS = {
    (0, 0): "", (0, 1): "▲", (1, 1): "◥", (1, 0): "▶", (1, -1): "◢",
    (0, -1): "▼", (-1, -1): "◣", (-1, 0): "◀", (-1, 1): "◤",
}


@dataclass
class Control:
    kind: str            # "button" | "hat"
    index: int           # 1-based physical button or hat number
    label: str           # short caption shown under the number
    x: float             # 0..1 across the photo (left->right)
    y: float             # 0..1 down the photo (top->bottom)


@dataclass
class Layout:
    image: str                       # filename in assets/
    controls: List[Control] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Layout tables — coordinates are normalised over the bundled photo. The live
# highlight verifies them against the real device, so approximate is fine.
# ---------------------------------------------------------------------------
# Marker index = the VKB button/hat number, so the on-photo marker, the named
# list in the Controls popup, and the live highlight all agree.
STANDARD = Layout(
    image="standard.png",
    controls=[
        Control("hat", 1, "", 0.51, 0.15),        # Top Hat (POV) — top-right
        Control("hat", 2, "", 0.46, 0.21),        # Coolie hat — centre
        Control("button", 6, "", 0.41, 0.155),    # Ministick press — top-left
        Control("button", 3, "", 0.40, 0.225),    # A1 red button
        Control("button", 4, "", 0.60, 0.30),     # A2 thumb
        Control("button", 5, "", 0.60, 0.45),     # A3 thumb
        Control("button", 1, "", 0.42, 0.35),     # Trigger 1st stage
        Control("button", 2, "", 0.40, 0.45),     # Trigger 2nd stage
        Control("button", 7, "", 0.585, 0.55),    # Pinky paddle
    ],
)

OTA = Layout(
    image="ota.png",
    controls=[
        Control("hat", 1, "", 0.685, 0.17),       # Top Hat (POV)
        Control("hat", 2, "", 0.65, 0.24),        # Coolie hat
        Control("button", 6, "", 0.71, 0.27),     # Ministick press
        Control("button", 3, "", 0.64, 0.31),     # A1 red button
        Control("button", 1, "", 0.40, 0.30),     # Trigger 1st stage
        Control("button", 7, "", 0.51, 0.36),     # Pinky / thumb
        Control("button", 4, "", 0.30, 0.28),     # A2 thumb
        Control("button", 5, "", 0.52, 0.24),     # A3 thumb
    ],
)

LAYOUTS: Dict[str, Layout] = {"Standard": STANDARD, "OTA": OTA}
LAYOUT_NAMES = list(LAYOUTS.keys())


class StickVisual(ttk.Frame):
    """Photo of the stick with live button/hat highlighting overlaid."""

    def __init__(self, parent, layout: str = "Standard", name_mode: str = "ingame",
                 **kw):
        super().__init__(parent, **kw)
        self.layout_name = layout if layout in LAYOUTS else LAYOUT_NAMES[0]
        # name_mode: "ingame" -> markers labelled Btn N / Hat N (the in-game
        # number); "vkb" -> labelled with the VKB control name (Trig, Red, POV…).
        self.name_mode = name_mode

        self.canvas = tk.Canvas(self, width=DISPLAY, height=DISPLAY,
                                highlightthickness=0,
                                background=theme.PALETTE["surface"])
        self.canvas.pack(fill="both", expand=False)
        cap = ("Markers show the VKB control name. Press a control to see it light up."
               if name_mode == "vkb" else
               "Marker # = the in-game Button / Hat number. Press a control to "
               "confirm it lights up. (Photos: VKB)")
        self.caption = ttk.Label(
            self, foreground=theme.PALETTE["subtext"], justify="left",
            wraplength=DISPLAY, text=cap)
        self.caption.pack(anchor="w", pady=(2, 0))

        self._photo_cache: Dict[str, object] = {}   # name -> PhotoImage
        self._items: Dict[int, tuple] = {}           # control idx -> canvas ids
        self._num_buttons = 0
        self._num_hats = 0
        self.redraw()

    # -- public API ------------------------------------------------------
    def set_layout(self, name: str):
        if name in LAYOUTS and name != self.layout_name:
            self.layout_name = name
            self.redraw()

    def set_device(self, state) -> None:
        nb = state.num_buttons if state else 0
        nh = state.num_hats if state else 0
        if nb != self._num_buttons or nh != self._num_hats:
            self._num_buttons, self._num_hats = nb, nh
            self.redraw()

    def update_live(self, state) -> None:
        for i, c in enumerate(LAYOUTS[self.layout_name].controls):
            if i not in self._items:
                continue
            shape_id, text_id, _label_id = self._items[i]
            active = False
            extra = None
            if c.kind == "button" and state and 0 < c.index <= len(state.buttons):
                active = bool(state.buttons[c.index - 1])
            elif c.kind == "hat" and state and 0 < c.index <= len(state.hats):
                hx, hy = (int(state.hats[c.index - 1][0]),
                          int(state.hats[c.index - 1][1]))
                active = (hx, hy) != (0, 0)
                extra = _HAT_ARROWS.get((hx, hy), "")
            base = COL_HAT if c.kind == "hat" else COL_MARK
            self.canvas.itemconfigure(shape_id, fill=COL_ACTIVE if active else base)
            self.canvas.itemconfigure(
                text_id,
                fill=COL_ACTIVE_TXT if active else COL_TXT,
                text=(extra or str(c.index)) if c.kind == "hat" else str(c.index))

    # -- drawing ---------------------------------------------------------
    def redraw(self):
        cv = self.canvas
        cv.delete("all")
        self._items.clear()
        layout = LAYOUTS[self.layout_name]
        photo = self._load_photo(layout.image)
        if photo is not None:
            cv.create_image(DISPLAY // 2, DISPLAY // 2, image=photo)
        else:
            self._draw_fallback()
        for i, c in enumerate(layout.controls):
            self._items[i] = self._draw_marker(c)

    def _load_photo(self, name: str):
        if name in self._photo_cache:
            return self._photo_cache[name]
        path = os.path.join(ASSETS_DIR, name)
        if not (PIL_AVAILABLE and os.path.isfile(path)):
            self._photo_cache[name] = None
            return None
        try:
            im = Image.open(path).convert("RGBA").resize((DISPLAY, DISPLAY),
                                                          Image.LANCZOS)
            photo = ImageTk.PhotoImage(im)
        except Exception:
            photo = None
        self._photo_cache[name] = photo
        return photo

    def _draw_fallback(self):
        cv = self.canvas
        cx = DISPLAY / 2
        cv.create_oval(cx - 60, DISPLAY - 50, cx + 60, DISPLAY - 18,
                       fill="#3a4048", outline="")
        cv.create_rectangle(cx - 14, 120, cx + 14, DISPLAY - 34, fill="#444c56",
                            outline="")
        cv.create_oval(cx - 80, 24, cx + 80, 150, fill="#5a6470",
                       outline="#444c56", width=2)
        cv.create_text(cx, DISPLAY - 6, text=f"{self.layout_name} (image missing)",
                       fill="#999", font=("", 8))

    def _draw_marker(self, c: Control):
        cv = self.canvas
        px, py = c.x * DISPLAY, c.y * DISPLAY
        dim = ((c.kind == "button" and self._num_buttons and c.index > self._num_buttons)
               or (c.kind == "hat" and self._num_hats and c.index > self._num_hats))
        base_fill = COL_DIM if dim else (COL_HAT if c.kind == "hat" else COL_MARK)
        outline = COL_DIM if dim else COL_MARK_OUT
        txt_col = "#8a8f96" if dim else COL_TXT
        if c.kind == "hat":
            shape_id = cv.create_rectangle(
                px - MARK_R, py - MARK_R, px + MARK_R, py + MARK_R,
                fill=base_fill, outline=outline, width=2)
        else:
            shape_id = cv.create_oval(
                px - MARK_R, py - MARK_R, px + MARK_R, py + MARK_R,
                fill=base_fill, outline=outline, width=2)
        text_id = cv.create_text(px, py, text=str(c.index), fill=txt_col,
                                 font=("", 8, "bold"))
        # Label: in-game "Btn N / Hat N", or the VKB control name in "vkb" mode.
        if self.name_mode == "vkb":
            label = (C.vkb_hat_short(c.index) if c.kind == "hat"
                     else C.vkb_button_short(c.index))
        else:
            label = f"Hat {c.index}" if c.kind == "hat" else f"Btn {c.index}"
        label_id = cv.create_text(px, py + MARK_R + 6, text=label,
                                  fill=theme.PALETTE["subtext"], font=("", 7))
        return (shape_id, text_id, label_id)
