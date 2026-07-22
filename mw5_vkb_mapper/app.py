"""Tkinter GUI for building MechWarrior 5 HOTASMappings.Remap files from a
VKB Gladiator HOSAS (two-stick) setup.

Run with:  python -m mw5_vkb_mapper
"""

from __future__ import annotations

import os
import re
import shutil
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Dict, List, Optional

from . import gamebindings
from . import mw5_constants as C
from . import mwo
from . import presets
from . import profiles
from . import settings as appsettings
from . import stick_view
from . import theme
from .devices import (
    PYGAME_AVAILABLE,
    PYGAME_IMPORT_ERROR,
    DeviceManager,
    DeviceState,
    find_collisions,
)
from .remap import AxisBinding, BindBlock, ButtonBinding, HatBinding, RemapFile

POLL_MS = 40  # ~25 Hz live refresh
AUTOSYNC_MS = 1500  # how often auto-sync checks for changes to push to the game
NONE_ACTION = "(none)"  # editor choice for "leave this control unbound in-game"

# Best-effort InAxis name -> pygame axis index, for the small live bars in the
# axis rows. The authoritative live view is the device panel on the left.
INAXIS_TO_INDEX = {name: idx for idx, name in C.DEFAULT_AXIS_INDEX_TO_INAXIS.items()}


# ---------------------------------------------------------------------------
# Hover tooltip — shows what a keybind does in-game on mouse-over
# ---------------------------------------------------------------------------
class Tooltip:
    """Attach an on-hover popup to a widget. ``text`` may be a string or a
    callable returning the current text (so a row whose action changes shows the
    right description). Empty text shows nothing."""

    _OPEN: list["Tooltip"] = []   # so we can hide stragglers if needed

    def __init__(self, widget, text, *, delay=450, wrap=320):
        self.widget = widget
        self._text = text
        self.delay = delay
        self.wrap = wrap
        self._after = None
        self._tip = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")
        widget.bind("<Destroy>", self._hide, add="+")

    def _resolve(self) -> str:
        try:
            t = self._text() if callable(self._text) else self._text
        except Exception:
            t = ""
        return (t or "").strip()

    def _schedule(self, _e=None):
        self._cancel()
        try:
            self._after = self.widget.after(self.delay, self._show)
        except Exception:
            self._after = None

    def _show(self):
        self._after = None
        if self._tip is not None:
            return
        text = self._resolve()
        if not text:
            return
        try:
            x = self.widget.winfo_rootx() + 18
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        except Exception:
            return
        p = theme.PALETTE
        self._tip = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x}+{y}")
        try:
            tw.attributes("-topmost", True)
        except Exception:
            pass
        border = tk.Frame(tw, background=p["accent"])
        border.pack()
        tk.Label(border, text=text, justify="left", wraplength=self.wrap,
                 background=p["surface2"], foreground=p["text"],
                 font=("", 9), padx=8, pady=6).pack(padx=1, pady=1)

    def _hide(self, _e=None):
        self._cancel()
        if self._tip is not None:
            try:
                self._tip.destroy()
            except Exception:
                pass
            self._tip = None

    def _cancel(self):
        if self._after is not None:
            try:
                self.widget.after_cancel(self._after)
            except Exception:
                pass
            self._after = None


# ---------------------------------------------------------------------------
# Reusable scrollable frame
# ---------------------------------------------------------------------------
class ScrollableFrame(ttk.Frame):
    def __init__(self, parent, height=260, **kw):
        super().__init__(parent, **kw)
        self.canvas = tk.Canvas(self, height=height, highlightthickness=0,
                                bg=theme.PALETTE["surface"])
        vsb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = ttk.Frame(self.canvas)
        self._win = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind(
            "<Configure>",
            lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        # Body always matches the canvas width — vertical scroll only, never a
        # horizontal scrollbar. The window's min size keeps the rows fully visible.
        self.canvas.bind(
            "<Configure>",
            lambda e: self.canvas.itemconfigure(self._win, width=e.width),
        )
        self.body.bind("<Enter>", lambda e: self._bind_wheel())
        self.body.bind("<Leave>", lambda e: self._unbind_wheel())
        # Smooth, even scrolling: step by a small fixed pixel amount and let the
        # live-update loop back off briefly while the wheel is moving (so the
        # continuous repaint doesn't tear against the scroll).
        self.canvas.configure(yscrollincrement=2)
        self.last_scroll = 0.0

    def _bind_wheel(self):
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)

    def _unbind_wheel(self):
        self.canvas.unbind_all("<MouseWheel>")

    def _on_wheel(self, event):
        self.last_scroll = time.time()
        # delta is ±120 per notch; with yscrollincrement=2 this is ~30px/notch.
        self.canvas.yview_scroll(int(-event.delta / 120) * 15, "units")


def _bar(value: float, slots: int = 21) -> str:
    """Render a -1..1 value as a small text bar for live feedback."""
    value = max(-1.0, min(1.0, value))
    pos = int(round((value + 1.0) / 2.0 * (slots - 1)))
    cells = ["-"] * slots
    cells[slots // 2] = "|"
    cells[pos] = "#"
    return "".join(cells)


# Shared column widths so the axis rows and the button (action) rows line up and
# scan evenly down the list. Both start: [ⓘ] [name] [🎯 set] [live] [keybind] …
COL_NAME = 30       # in-game action / axis function (locked label)
COL_SET = 7         # 🎯 set button
COL_LIVE = 11       # live feedback (dot for buttons, short bar for axes)
COL_ASSIGNED = 30   # assigned keybind / physical axis (fits "B1 · Trigger (1st stage)")
ROW_PADX = 2


def _elide(text: str, n: int = COL_NAME) -> str:
    """Trim an over-long label to fit its column (full text stays in the tooltip)."""
    return text if len(text) <= n else text[: n - 1] + "…"


KEYBIND_BG = "#08090b"   # near-black so the clickable keybind box stands out


def make_keybind_box(parent, textvar, on_click):
    """A boxed, blacked-out, clickable keybind cell. Centred so it sits evenly
    between the columns on either side. Shared by the axis/button/hat rows so all
    three look and behave identically."""
    p = theme.PALETTE
    lbl = tk.Label(parent, textvariable=textvar, width=COL_ASSIGNED, anchor="center",
                   bg=KEYBIND_BG, fg=p["accent"], cursor="hand2", font=("", 9),
                   padx=8, pady=2, highlightthickness=1,
                   highlightbackground=p["border"], highlightcolor=p["border"])
    lbl.bind("<Button-1>", lambda e: on_click())
    lbl.bind("<Enter>", lambda e: lbl.configure(highlightbackground=p["accent"]))
    lbl.bind("<Leave>", lambda e: lbl.configure(highlightbackground=p["border"]))
    return lbl


# 8-way hat/POV direction -> arrow glyph, keyed on pygame's (x, y) tuple.
_HAT_ARROWS = {
    (0, 0): "·",
    (0, 1): "↑", (1, 1): "↗", (1, 0): "→", (1, -1): "↘",
    (0, -1): "↓", (-1, -1): "↙", (-1, 0): "←", (-1, 1): "↖",
}


def _hat_arrow(value) -> str:
    try:
        return _HAT_ARROWS.get((int(value[0]), int(value[1])), "·")
    except (TypeError, IndexError, ValueError):
        return "·"


DETECT_AXIS_THRESHOLD = 0.5  # how far an axis must move to be "detected"


class _RowBase:
    """Shared bits for a control row: a self-contained frame, a 🎯 Detect button
    that listens for the next physical input and assigns it, and filtering."""

    TAG = ""
    TAG_COLOR = "subtext"

    def _build_common(self, parent, on_remove, detect_cb, confirm_cb=None,
                      stick_label="", stick_color=None):
        self.on_remove = on_remove
        self._detect_cb = detect_cb
        self._confirm_cb = confirm_cb
        self._listening = False
        self._baseline = None
        self._pending = None
        self.block_id = 0
        self.frame = ttk.Frame(parent)
        self.btn_detect = ttk.Button(self.frame, text="🎯", width=3,
                                     command=lambda: self._detect_cb(self))
        # The tag reflects which stick this control is on (R / L / JOY / THR).
        self.tag = ttk.Label(self.frame, text=stick_label or self.TAG, width=4,
                             foreground=stick_color or theme.PALETTE[self.TAG_COLOR],
                             font=("", 9, "bold"))

    def _pack(self, widgets):
        for w in widgets:
            w.pack(side="left", padx=2, pady=2)

    # -- detect (press/move to assign, with confirmation) ----------------
    def start_detect(self):
        self._listening = True
        self._baseline = None
        self.btn_detect.config(text="…")

    def cancel_detect(self):
        self._listening = False
        self.btn_detect.config(text="🎯")

    def _finish_detect(self, new_value: str):
        """A control was detected. Stash it and ask for confirmation before it
        actually changes the binding (so a stray press can't silently remap)."""
        self._pending = new_value
        self.cancel_detect()
        if self._confirm_cb:
            self._confirm_cb(self)
        else:
            self.apply_pending()

    def apply_pending(self):
        if self._pending is not None:
            self._set_in(self._pending)
            self._pending = None

    def discard_pending(self):
        self._pending = None

    def pending_in(self) -> str:
        return self._pending or ""

    def _remove(self):
        self.frame.destroy()
        self.on_remove(self)


# ---------------------------------------------------------------------------
# Axis row
# ---------------------------------------------------------------------------
class AxisRow(_RowBase):
    """One in-game axis FUNCTION, laid out like the button rows: the function is
    a fixed label on the left (ⓘ + hover tooltip), and the physical axis on the
    right is set with 🎯 then moving the stick. Invert is kept; the deadzone is a
    slider. Offset / map-to-deadzone are preserved from the preset."""

    TAG, TAG_COLOR = "AXIS", "accent"

    PLACEHOLDER = "—  (click to bind)"

    def __init__(self, parent, binding: AxisBinding, on_remove, out_values,
                 detect_cb, confirm_cb=None, stick_label="", stick_color=None,
                 help_cb=None, help_text_cb=None, edit_cb=None):
        self._build_common(parent, on_remove, detect_cb, confirm_cb,
                           stick_label, stick_color)
        self._help_cb = help_cb
        self._help_text_cb = help_text_cb
        self._edit_cb = edit_cb
        self.stick_label = stick_label
        self.out_axis_token = binding.out_axis            # locked in-game function
        self.in_axis = tk.StringVar(value=binding.in_axis)
        self.invert = tk.BooleanVar(value=binding.invert)
        self._offset = binding.offset                     # preserved (preset centring)
        self._map_dz = binding.map_to_deadzone            # preserved
        dz0 = max(abs(binding.deadzone_min), abs(binding.deadzone_max))
        self.dz = tk.DoubleVar(value=round(dz0, 3))
        self.assigned_var = tk.StringVar()
        self._set_assigned()

        f = self.frame
        # Same column order/widths as the button rows so the two areas line up.
        self.btn_help = ttk.Button(f, text="ⓘ", width=3, command=self._show_help)
        self.lbl_func = ttk.Label(f, text=_elide(self._func_name()), width=COL_NAME,
                                  anchor="w", font=("", 9, "bold"))
        # The small live dot lights up (green) when the bound axis/hat is moved —
        # same indicator the button rows use, so you can see which control it is.
        self.live = ttk.Label(f, text="○", width=COL_LIVE, anchor="w",
                              foreground=theme.PALETTE["subtext"], font=("Consolas", 9))
        # The keybind (physical axis) is a boxed, blacked-out clickable cell.
        self.lbl_assigned = make_keybind_box(f, self.assigned_var, self._edit)
        self.chk_inv = ttk.Checkbutton(f, text="Invert", variable=self.invert)
        dzf = ttk.Frame(f)
        ttk.Label(dzf, text="DZ").pack(side="left")
        self.sl_dz = ttk.Scale(dzf, from_=0.0, to=0.5, orient="horizontal",
                               length=86, variable=self.dz, command=self._on_dz)
        self.sl_dz.pack(side="left", padx=(3, 3))
        self.lbl_dz = ttk.Label(dzf, text=f"{self.dz.get():.2f}", width=4)
        self.lbl_dz.pack(side="left")
        for w in (self.btn_help, self.lbl_func, self.live,
                  self.lbl_assigned, self.chk_inv, dzf):
            w.pack(side="left", padx=ROW_PADX, pady=2)
        for w in (self.lbl_func, self.btn_help):          # hover -> what it does
            Tooltip(w, self._help_text)
        Tooltip(self.lbl_assigned, "Click to bind an axis — or to unbind this one.")

    def _edit(self):
        if self._edit_cb:
            self._edit_cb(self)

    # -- labels / help ---------------------------------------------------
    def _func_name(self) -> str:
        fn = C.AXIS_FUNCTION.get(self.out_axis_token)
        return fn if fn and not fn.startswith("(") else self.out_axis_token

    def is_bound(self) -> bool:
        return bool(self.in_axis.get())

    def current_binding_text(self) -> str:
        return self.assigned_var.get()

    def unbind(self):
        self.in_axis.set("")
        self._set_assigned()

    def _set_assigned(self):
        if not self.in_axis.get():
            self.assigned_var.set(self.PLACEHOLDER)
            return
        tag = f"{self.stick_label} · " if self.stick_label else ""
        self.assigned_var.set(f"{tag}{self.in_axis.get()}")

    def _on_dz(self, _v=None):
        self.lbl_dz.config(text=f"{self.dz.get():.2f}")

    def _help_text(self) -> str:
        fn = self._func_name()
        t = self._help_text_cb(self.out_axis_token) if self._help_text_cb else ""
        return f"{fn}\n{t}" if t else f"{fn} — in-game axis function."

    def _show_help(self):
        if self._help_cb:
            self._help_cb(self.out_axis_token)

    def matches(self, text: str) -> bool:
        return text in (self._func_name() + " " + self.in_axis.get() + " "
                        + self.out_axis_token).lower()

    # -- detect (legacy hook; binding is done via the keybind popup) ----
    def start_detect(self):
        self._listening = True
        self._baseline = None

    def cancel_detect(self):
        self._listening = False

    def _set_in(self, value: str):
        self.in_axis.set(value)
        self._set_assigned()

    def current_in(self) -> str:
        return self.in_axis.get()

    def describe(self) -> str:
        return f"axis → {self._func_name()}"

    def update_live(self, state: Optional[DeviceState]):
        if self._listening:
            self._detect(state)
            return
        lit = False
        if state and self.is_bound():
            v = self.in_axis.get()
            if "Hat" in v:                      # a hat bound as this axis
                m = re.search(r"Hat(\d+)$", v)
                hi = int(m.group(1)) - 1 if m else -1
                lit = 0 <= hi < len(state.hats) and tuple(state.hats[hi]) != (0, 0)
            else:
                idx = INAXIS_TO_INDEX.get(v)
                if idx is not None and idx < len(state.axes):
                    lit = abs(state.axes[idx]) > 0.35   # deflected = in use
        self.live.config(text="●" if lit else "○",
                         foreground=theme.PALETTE["ok"] if lit
                         else theme.PALETTE["subtext"])

    def _detect(self, state):
        self.live.config(text="move an axis…")
        if not state or not state.axes:
            return
        if self._baseline is None or len(self._baseline) != len(state.axes):
            self._baseline = list(state.axes)
            return
        deltas = [abs(state.axes[i] - self._baseline[i]) for i in range(len(state.axes))]
        best = max(range(len(deltas)), key=lambda i: deltas[i])
        if deltas[best] >= DETECT_AXIS_THRESHOLD:
            self._finish_detect(C.default_in_axis_for_index(best))

    def to_binding(self) -> Optional[AxisBinding]:
        if not self.is_bound():     # unbound axis -> not serialized
            return None
        dz = abs(self.dz.get())
        return AxisBinding(
            in_axis=self.in_axis.get(),
            out_axis=self.out_axis_token,
            invert=self.invert.get(),
            offset=self._offset,
            deadzone_min=-dz,
            deadzone_max=dz,
            map_to_deadzone=self._map_dz,
        )


# ---------------------------------------------------------------------------
# Button row
# ---------------------------------------------------------------------------
class ButtonRow(_RowBase):
    TAG, TAG_COLOR = "BTN", "subtext"

    def __init__(self, parent, binding: ButtonBinding, on_remove, out_values,
                 detect_cb, confirm_cb=None, stick_label="", stick_color=None,
                 actions_provider=None, default_resolver=None, help_cb=None):
        self._build_common(parent, on_remove, detect_cb, confirm_cb,
                           stick_label, stick_color)
        self._actions_provider = actions_provider
        self._default_resolver = default_resolver
        self._help_cb = help_cb
        self.in_button = tk.StringVar(value=C.in_button_label(binding.in_button))
        self.out_buttons = tk.StringVar(value="+".join(binding.out_buttons))
        self.action = tk.StringVar(value=NONE_ACTION)

        f = self.frame
        # In-game action first, then which HOSAS button it's assigned from.
        self.cb_action = ttk.Combobox(f, textvariable=self.action, width=26,
                                      state="readonly")
        arrow = ttk.Label(f, text="←")
        self.cb_in = ttk.Combobox(f, textvariable=self.in_button,
                                  values=C.ALLOWED_IN_BUTTON_LABELS, width=20,
                                  state="readonly")
        self.cb_out = ttk.Combobox(f, textvariable=self.out_buttons,
                                   values=out_values, width=16)  # editable: A+B combos
        self.btn_help = ttk.Button(f, text="ⓘ", width=3, command=self._show_help)
        self.live = ttk.Label(f, text="○", width=2, font=("Consolas", 11))
        self.btn_x = ttk.Button(f, text="✕", width=3, command=self._remove)
        self._pack([self.btn_detect, self.tag, self.cb_action, arrow, self.cb_in,
                    self.cb_out, self.btn_help, self.live, self.btn_x])
        self._apply_default_action()
        self.refresh_action_choices()

    def _token(self) -> str:
        return C.in_button_token(self.in_button.get())

    def _show_help(self):
        if self._help_cb:
            self._help_cb(self.action.get())

    def _first_out(self) -> str:
        outs = [p.strip() for p in self.out_buttons.get().split("+") if p.strip()]
        return outs[0] if outs else ""

    def _apply_default_action(self):
        if self._default_resolver:
            self.action.set(self._default_resolver(self._first_out()) or NONE_ACTION)

    def refresh_action_choices(self):
        if not self._actions_provider:
            return
        cur = self.action.get()
        vals = [NONE_ACTION] + list(self._actions_provider())
        if cur and cur not in vals:
            vals.append(cur)
        self.cb_action["values"] = vals
        if not cur:
            self.action.set(NONE_ACTION)

    def chosen_action(self) -> str:
        a = self.action.get()
        return "" if a in ("", NONE_ACTION) else a

    def matches(self, text: str) -> bool:
        hay = " ".join((self.in_button.get(), self.out_buttons.get(),
                        self.action.get())).lower()
        return text in hay

    def _set_in(self, value: str):
        self.in_button.set(value)

    def current_in(self) -> str:
        return self.in_button.get()

    def describe(self) -> str:
        act = self.chosen_action() or "(no action)"
        return f"{act}  →  {self._first_out() or '(no output)'}"

    def update_live(self, state: Optional[DeviceState]):
        if self._listening:
            self._detect(state)
            return
        name = self._token()
        lit = False
        if state and name.startswith("GenericUSBController_Button"):
            try:
                idx = int(name.rsplit("Button", 1)[1]) - 1
                lit = 0 <= idx < len(state.buttons) and state.buttons[idx]
            except ValueError:
                lit = False
        self.live.config(text="●" if lit else "○",
                         foreground=theme.PALETTE["ok"] if lit
                         else theme.PALETTE["subtext"])

    def _detect(self, state):
        self.live.config(text="?", foreground=theme.PALETTE["accent"])
        if not state or not state.buttons:
            return
        if self._baseline is None or len(self._baseline) != len(state.buttons):
            self._baseline = list(state.buttons)
            return
        for i in range(len(state.buttons)):
            if state.buttons[i] and not self._baseline[i]:
                self._finish_detect(
                    C.in_button_label(f"GenericUSBController_Button{i + 1}"))
                return

    def to_binding(self) -> ButtonBinding:
        outs = [p.strip() for p in self.out_buttons.get().split("+") if p.strip()]
        return ButtonBinding(in_button=self._token(), out_buttons=outs)


# ---------------------------------------------------------------------------
# Hat / POV row
# ---------------------------------------------------------------------------
class HatRow(_RowBase):
    TAG, TAG_COLOR = "HAT", "subtext"

    PLACEHOLDER = "—  (click to bind)"

    def __init__(self, parent, binding: HatBinding, on_remove, out_values,
                 detect_cb, confirm_cb=None, stick_label="", stick_color=None,
                 actions_provider=None, default_resolver=None, help_cb=None,
                 help_text_cb=None, edit_cb=None, target="Joystick"):
        self._build_common(parent, on_remove, detect_cb, confirm_cb,
                           stick_label, stick_color)
        self._actions_provider = actions_provider
        self._default_resolver = default_resolver
        self._help_cb = help_cb
        self._help_text_cb = help_text_cb
        self._edit_cb = edit_cb
        self._target = target
        self.stick_label = stick_label
        self.in_hat = tk.StringVar(
            value=C.in_hat_label(binding.in_hat) if binding.in_hat else "")
        self.out_buttons = tk.StringVar(value="+".join(binding.out_buttons))
        self.action = tk.StringVar(value=NONE_ACTION)
        self.assigned_var = tk.StringVar()
        self._set_assigned()

        self._choices = []
        f = self.frame
        # Same column order/widths as the axis & button rows so all three align.
        # The action is a clickable bold label (like the locked button/axis names),
        # but clicking it lets you pick which in-game action this hat triggers.
        self.btn_help = ttk.Button(f, text="ⓘ", width=3, command=self._show_help)
        self.lbl_action = ttk.Label(f, text="", width=COL_NAME, anchor="w",
                                    font=("", 9, "bold"), cursor="hand2")
        self.lbl_action.bind("<Button-1>", lambda e: self._pick_action())
        # The small live dot lights up when this hat direction is active.
        self.live = ttk.Label(f, text="·", width=COL_LIVE, anchor="w",
                              font=("Consolas", 9))
        # The keybind (physical hat) is a boxed, blacked-out clickable cell.
        self.lbl_assigned = make_keybind_box(f, self.assigned_var, self._edit)
        for w in (self.btn_help, self.lbl_action, self.live,
                  self.lbl_assigned):
            w.pack(side="left", padx=ROW_PADX, pady=2)
        self._apply_default_action()
        self.refresh_action_choices()
        self._refresh_action_label()
        for w in (self.lbl_action, self.btn_help):  # hover -> what it does in-game
            Tooltip(w, self._help_text)
        Tooltip(self.lbl_assigned, "Click to bind a hat direction — or to unbind it.")

    def _edit(self):
        if self._edit_cb:
            self._edit_cb(self)

    def _action_label(self) -> str:
        a = self.action.get()
        return "(click to pick action)" if (not a or a == NONE_ACTION) else a

    def _refresh_action_label(self):
        self.lbl_action.config(text=_elide(self._action_label()))

    def _pick_action(self):
        choices = [NONE_ACTION] + list(self._choices)
        ActionPickerDialog(self.frame.winfo_toplevel(), self.action.get(),
                           choices, self._set_action)

    def _set_action(self, value: str):
        self.action.set(value or NONE_ACTION)
        self._refresh_action_label()

    def _token(self) -> str:
        return C.in_hat_token(self.in_hat.get()) if self.in_hat.get() else ""

    def _set_assigned(self):
        if not self.in_hat.get():
            self.assigned_var.set(self.PLACEHOLDER)
            return
        tag = f"{self.stick_label} · " if self.stick_label else ""
        self.assigned_var.set(f"{tag}{self.in_hat.get()}")

    def is_bound(self) -> bool:
        return bool(self.in_hat.get())

    def current_binding_text(self) -> str:
        return self.assigned_var.get()

    def unbind(self):
        self.in_hat.set("")
        self.out_buttons.set("")
        self._set_assigned()

    def set_physical(self, in_hat_label: str, hat_num: int):
        """Assign a detected physical hat; derive its virtual token from the
        stick's target (physical hat N -> {target}_Hat_N), like the buttons do."""
        self.in_hat.set(in_hat_label)
        self.out_buttons.set(f"{self._target}_Hat_{hat_num}")
        self._set_assigned()

    def _help_text(self) -> str:
        a = self.action.get()
        if not a or a == NONE_ACTION:
            return "Pick an in-game action for this hat direction."
        if self._help_text_cb:
            return self._help_text_cb(a) or f"{a} — (no in-game description available)"
        return a

    def _show_help(self):
        if self._help_cb:
            self._help_cb(self.action.get())

    def _first_out(self) -> str:
        outs = [p.strip() for p in self.out_buttons.get().split("+") if p.strip()]
        return outs[0] if outs else ""

    def _apply_default_action(self):
        if self._default_resolver:
            self.action.set(self._default_resolver(self._first_out()) or NONE_ACTION)

    def refresh_action_choices(self):
        if not self._actions_provider:
            return
        self._choices = list(self._actions_provider())
        if not self.action.get():
            self.action.set(NONE_ACTION)
        if hasattr(self, "lbl_action"):
            self._refresh_action_label()

    def chosen_action(self) -> str:
        a = self.action.get()
        return "" if a in ("", NONE_ACTION) else a

    def matches(self, text: str) -> bool:
        hay = " ".join((self.in_hat.get(), self.out_buttons.get(),
                        self.action.get())).lower()
        return text in hay

    def _set_in(self, value: str):
        self.in_hat.set(value)

    def current_in(self) -> str:
        return self.in_hat.get()

    def describe(self) -> str:
        act = self.chosen_action() or "(no action)"
        return f"{act}  →  {self._first_out() or '(no output)'}"

    def update_live(self, state: Optional[DeviceState]):
        if self._listening:
            self._detect(state)
            return
        arrow = "·"
        name = self._token()
        if state and name.startswith("GenericUSBController_Hat"):
            try:
                idx = int(name.rsplit("Hat", 1)[1]) - 1
                if 0 <= idx < len(state.hats):
                    arrow = _hat_arrow(state.hats[idx])
            except ValueError:
                arrow = "·"
        lit = arrow != "·"
        self.live.config(text=arrow,
                         foreground=theme.PALETTE["ok"] if lit
                         else theme.PALETTE["subtext"])

    def _detect(self, state):
        self.live.config(text="?", foreground=theme.PALETTE["accent"])
        if not state or not state.hats:
            return
        if self._baseline is None or len(self._baseline) != len(state.hats):
            self._baseline = [tuple(h) for h in state.hats]
            return
        for i in range(len(state.hats)):
            cur = tuple(state.hats[i])
            if cur != self._baseline[i] and cur != (0, 0):
                self._finish_detect(C.in_hat_label(f"GenericUSBController_Hat{i + 1}"))
                return

    def to_binding(self) -> Optional[HatBinding]:
        if not self.is_bound():     # unbound hat -> not serialized
            return None
        outs = [p.strip() for p in self.out_buttons.get().split("+") if p.strip()]
        return HatBinding(in_hat=self._token(), out_buttons=outs)


# ---------------------------------------------------------------------------
# Action row — an in-game action (locked) with the HOSAS button assigned to it
# ---------------------------------------------------------------------------
class ButtonActionRow:
    """One in-game action. The action name is fixed (left, no dropdown); the
    keybind on the right starts empty and is set by clicking 🎯 then pressing a
    button on either stick."""

    PLACEHOLDER = "—  (click to bind)"

    def __init__(self, parent, action_id, display, detect_cb, confirm_cb, help_cb,
                 edit_cb=None):
        self.action_id = action_id
        self.display = display
        self._detect_cb = detect_cb
        self._confirm_cb = confirm_cb
        self._help_cb = help_cb
        self._edit_cb = edit_cb
        self._listening = False
        self._baseline = None
        self.pending = None            # (device_index, button_number) awaiting confirm
        self.assigned_block = None     # which stick (block index)
        self.assigned_num = None       # physical button / hat number
        self.assigned_target = None    # "Joystick" / "Throttle"
        self.assigned_stick = ""       # R / L tag
        self.assigned_is_hat = False   # bound to a hat (POV) direction vs a button
        self.block_id = 0
        self.assigned_var = tk.StringVar(value=self.PLACEHOLDER)

        f = self.frame = ttk.Frame(parent)
        # Same column order/widths as the axis rows so the two areas line up.
        self.btn_help = ttk.Button(f, text="ⓘ", width=3, command=self._show_help)
        self.lbl_action = ttk.Label(f, text=_elide(display), width=COL_NAME,
                                    anchor="w", font=("", 9, "bold"))
        # The small live dot lights up when the assigned button is pressed.
        self.live = ttk.Label(f, text="○", width=COL_LIVE, anchor="w",
                              font=("Consolas", 9))
        # The keybind is a boxed, blacked-out clickable cell (opens bind/unbind).
        self.lbl_assigned = make_keybind_box(f, self.assigned_var, self._edit)
        for w in (self.btn_help, self.lbl_action, self.live,
                  self.lbl_assigned):
            w.pack(side="left", padx=ROW_PADX, pady=2)
        # Hover anywhere on the action to see what it does in-game.
        for w in (self.lbl_action, self.btn_help):
            Tooltip(w, self._help_text)
        Tooltip(self.lbl_assigned, "Click to bind a button — or to unbind this keybind.")

    def _edit(self):
        if self._edit_cb:
            self._edit_cb(self)

    def is_bound(self) -> bool:
        return self.assigned_num is not None

    def current_binding_text(self) -> str:
        return self.assigned_var.get() if self.is_bound() else "(unbound)"

    def _help_text(self) -> str:
        # Lead with the full action name (so a truncated label is recoverable on
        # hover), then the in-game description.
        h = gamebindings.help_text(self.action_id)
        return f"{self.display}\n{h}" if h else self.display

    def _show_help(self):
        if self._help_cb:
            self._help_cb(self.display)

    # -- detect across both sticks --------------------------------------
    def start_detect(self):
        self._listening = True
        self._baseline = None

    def cancel_detect(self):
        self._listening = False

    def detect(self, polled: Dict[int, DeviceState]):
        if self._baseline is None:
            self._baseline = {d: list(s.buttons) for d, s in polled.items()}
            return
        for d, s in polled.items():
            base = self._baseline.get(d, [])
            for i in range(min(len(s.buttons), len(base))):
                if s.buttons[i] and not base[i]:
                    self.pending = (d, i + 1)
                    self.cancel_detect()
                    if self._confirm_cb:
                        self._confirm_cb(self)
                    return

    # -- assignment ------------------------------------------------------
    def assign(self, block_id, num, target, stick_label):
        """Bind to a physical BUTTON N on a stick."""
        self.assigned_block = block_id
        self.assigned_num = num
        self.assigned_target = target
        self.assigned_stick = stick_label
        self.assigned_is_hat = False
        self.block_id = block_id
        token = f"GenericUSBController_Button{num}"
        self.assigned_var.set(f"{stick_label} · {C.in_button_label(token)}")

    def assign_hat(self, block_id, num, target, stick_label):
        """Bind to a physical HAT (POV) N on a stick — hats are bindable here too,
        not just as axes."""
        self.assigned_block = block_id
        self.assigned_num = num
        self.assigned_target = target
        self.assigned_stick = stick_label
        self.assigned_is_hat = True
        self.block_id = block_id
        token = f"GenericUSBController_Hat{num}"
        self.assigned_var.set(f"{stick_label} · {C.in_hat_label(token)}")

    def clear(self):
        self.assigned_block = self.assigned_num = self.assigned_target = None
        self.assigned_stick = ""
        self.assigned_is_hat = False
        self.block_id = 0
        self.assigned_var.set(self.PLACEHOLDER)

    def show_live(self, state):
        if not (state and self.assigned_num):
            lit = False
        elif self.assigned_is_hat:
            lit = (0 < self.assigned_num <= len(state.hats)
                   and tuple(state.hats[self.assigned_num - 1]) != (0, 0))
        else:
            lit = (0 < self.assigned_num <= len(state.buttons)
                   and state.buttons[self.assigned_num - 1])
        self.live.config(text="●" if lit else "○",
                         foreground=theme.PALETTE["ok"] if lit
                         else theme.PALETTE["subtext"])

    # -- interface used by the app (action map) -------------------------
    def chosen_action(self) -> str:
        return self.display if self.assigned_num else ""

    def _first_out(self) -> str:
        if self.assigned_num and self.assigned_target:
            kind = "Hat_" if self.assigned_is_hat else "Button"
            return f"{self.assigned_target}_{kind}{self.assigned_num}"
        return ""

    def refresh_action_choices(self):
        pass  # action is fixed/locked for this row

    def matches(self, text: str) -> bool:
        return text in (self.display + " " + self.assigned_var.get()).lower()


# ---------------------------------------------------------------------------
# Block editor — ONE combined list spanning every stick/block
# ---------------------------------------------------------------------------
def _block_is_throttle(block: BindBlock) -> bool:
    """True if this block feeds the virtual Throttle device (vs Joystick)."""
    toks = ([a.out_axis for a in block.axes]
            + [o for b in block.buttons for o in b.out_buttons]
            + [o for h in block.hats for o in h.out_buttons])
    return any(t.startswith("Throttle") for t in toks)


def _stick_label_for(block: BindBlock, target: str) -> str:
    """Short tag for which physical stick a block is — R / L if the name says so,
    else JOY / THR from the virtual target."""
    toks = block.name.upper().replace("-", " ").replace("(", " ").split()
    if "R" in toks:
        return "R"
    if "L" in toks:
        return "L"
    return "JOY" if target == C.TARGET_JOYSTICK else "THR"


class BlockEditor(ttk.Frame):
    """ONE combined editor across BOTH sticks. Each row reads action-first
    (in-game action / axis function) then the HOSAS control it's assigned from,
    tagged with which stick (R / L)."""

    def __init__(self, parent, app: "App", remap: RemapFile):
        super().__init__(parent)
        self.app = app
        self.axis_rows: List[AxisRow] = []
        self.button_rows: List[ButtonRow] = []
        self.hat_rows: List[HatRow] = []
        self._listening_row = None

        # Per-block metadata (name, device binding, vid/pid, target, stick tag).
        self.blocks: List[dict] = []
        sticks = ttk.Labelframe(self, text="Sticks  (assign each to a physical device)")
        sticks.pack(fill="x", padx=6, pady=(6, 2))
        for bi, block in enumerate(remap.blocks):
            self._add_block_header(sticks, bi, block)

        # --- toolbar: filter + add-row (per stick) --------------------------
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=6, pady=(4, 0))
        ttk.Label(bar, text="🎯 click then move/press to assign  ·  Filter:",
                  foreground=theme.PALETTE["subtext"], font=("", 8)).pack(side="left")
        self.filter_var = tk.StringVar()
        e_filter = ttk.Entry(bar, textvariable=self.filter_var, width=22)
        e_filter.pack(side="left", padx=4)
        e_filter.bind("<KeyRelease>", lambda e: self._apply_filter())
        ttk.Button(bar, text="✕", width=3,
                   command=lambda: (self.filter_var.set(""), self._apply_filter())
                   ).pack(side="left")
        ttk.Label(bar, text="  Add to:").pack(side="left")
        self.add_stick_var = tk.StringVar(value=self._stick_choices()[0]
                                          if self.blocks else "")
        self.cb_addstick = ttk.Combobox(bar, textvariable=self.add_stick_var,
                                        values=self._stick_choices(), width=10,
                                        state="readonly")
        self.cb_addstick.pack(side="left", padx=2)
        ttk.Button(bar, text="+ Axis",
                   command=lambda: self._add_axis_row()).pack(side="left", padx=1)

        ttk.Label(self, text="  in-game function/action   ←   keybind   (click a "
                  "keybind to bind a control or unbind it)",
                  foreground=theme.PALETTE["subtext"],
                  font=("", 8, "bold")).pack(anchor="w", padx=10, pady=(4, 0))

        self.controls_scroll = ScrollableFrame(self, height=520)
        self.controls_scroll.pack(fill="both", expand=True, padx=6, pady=(2, 4))
        # Section title bars (shown in order: Axis, Buttons). There is no separate
        # hat section — hats (POV) are bound in the Axis or Button sections.
        self._section_headers = {
            name: self._make_section_header(name) for name in ("Axis", "Buttons")
        }
        # Axes stay physical-centric (per stick); the buttons are a fixed, ordered
        # list of in-game actions you assign a stick button OR hat direction to.
        # Existing hat bindings prefill onto their matching action rows.
        for bi, block in enumerate(remap.blocks):
            for a in block.axes:
                self._add_axis_row(a, bi)
        self._build_action_rows(remap)
        self._relayout()

    # -- per-stick header / device binding ------------------------------
    def _add_block_header(self, parent, bi: int, block: BindBlock):
        target = (C.TARGET_THROTTLE if _block_is_throttle(block)
                  else C.TARGET_JOYSTICK)
        color = (theme.PALETTE["ok"] if target == C.TARGET_THROTTLE
                 else theme.PALETTE["accent"])
        meta = {
            "name_var": tk.StringVar(value=block.name),
            "device_var": tk.StringVar(),
            "vid": block.vid, "pid": block.pid,
            "preview_index": None, "target": target,
            "label": _stick_label_for(block, target), "color": color,
        }
        row = ttk.Frame(parent)
        row.pack(fill="x", padx=4, pady=2)
        ttk.Label(row, text=meta["label"], width=4, foreground=color,
                  font=("", 10, "bold")).pack(side="left")
        ttk.Entry(row, textvariable=meta["name_var"], width=30).pack(side="left", padx=4)
        ttk.Label(row, text=f"→ {target}_*  ·  device:").pack(side="left")
        cb = ttk.Combobox(row, textvariable=meta["device_var"], width=40,
                          state="readonly")
        cb.pack(side="left", padx=2)
        cb.bind("<<ComboboxSelected>>", lambda e, b=bi: self._on_device_selected(b))
        vp = ttk.Label(row, text="", foreground=theme.PALETTE["subtext"])
        vp.pack(side="left", padx=4)
        meta["cb_device"] = cb
        meta["vidpid_lbl"] = vp
        self.blocks.append(meta)
        self._refresh_vidpid(bi)

    def _stick_choices(self) -> List[str]:
        return [f"{i + 1}: {m['label']} ({m['target']})"
                for i, m in enumerate(self.blocks)]

    def _add_stick_index(self) -> Optional[int]:
        val = self.add_stick_var.get()
        if not val or not self.blocks:
            return 0 if self.blocks else None
        try:
            return int(val.split(":")[0]) - 1
        except ValueError:
            return 0

    def _refresh_vidpid(self, bi: int):
        m = self.blocks[bi]
        m["vidpid_lbl"].config(text=f"VID 0x{m['vid']:04X}  PID 0x{m['pid']:04X}")

    def set_device_choices(self, states: List[DeviceState]):
        self._states = states
        choices = [f"[{s.index}] {s.name}  ({s.vid_hex}/{s.pid_hex})" for s in states]
        for meta in self.blocks:
            meta["cb_device"]["values"] = choices
            sel = None
            if meta["preview_index"] is not None:
                sel = next((c for s, c in zip(states, choices)
                            if s.index == meta["preview_index"]), None)
            if sel is None:
                for s, c in zip(states, choices):
                    if (s.vid, s.pid) == (meta["vid"], meta["pid"]) and meta["vid"]:
                        sel, meta["preview_index"] = c, s.index
                        break
            if sel:
                meta["device_var"].set(sel)

    def _on_device_selected(self, bi: int):
        text = self.blocks[bi]["device_var"].get()
        if not text.startswith("["):
            return
        try:
            idx = int(text[1:text.index("]")])
        except ValueError:
            return
        self.blocks[bi]["preview_index"] = idx
        for s in getattr(self, "_states", []):
            if s.index == idx:
                self.blocks[bi]["vid"], self.blocks[bi]["pid"] = s.vid, s.pid
                self._refresh_vidpid(bi)
                break

    # -- rows ------------------------------------------------------------
    def _make_section_header(self, title: str):
        h = ttk.Frame(self.controls_scroll.body)
        ttk.Separator(h, orient="horizontal").pack(fill="x", pady=(0, 3))
        ttk.Label(h, text=title, font=("", 11, "bold"),
                  foreground=theme.PALETTE["accent"]).pack(anchor="w", padx=4)
        return h

    def _relayout(self):
        text = self.filter_var.get().strip().lower() if hasattr(self, "filter_var") else ""
        # Order: Axis, then Buttons — each under its own title. (Hats are bound
        # within these sections, not in a section of their own.)
        sections = [
            ("Axis", sorted(self.axis_rows, key=lambda r: r.block_id)),
            ("Buttons", list(self.button_rows)),   # action rows, in flow order
        ]
        for hdr in self._section_headers.values():
            hdr.pack_forget()
        for _t, rows in sections:
            for row in rows:
                row.frame.pack_forget()
        for title, rows in sections:
            visible = [r for r in rows if not text or r.matches(text)]
            if not visible:
                continue
            self._section_headers[title].pack(fill="x", anchor="w", pady=(6, 0))
            for row in visible:
                row.frame.pack(fill="x", anchor="w")

    def _apply_filter(self):
        self._relayout()

    def _remove_row(self, row):
        for lst in (self.axis_rows, self.button_rows, self.hat_rows):
            if row in lst:
                lst.remove(row)
                break
        if getattr(self, "_listening_row", None) is row:
            self._listening_row = None
        self._relayout()

    def _begin_detect(self, row):
        if self._listening_row and self._listening_row is not row:
            self._listening_row.cancel_detect()
            self._listening_row = None
        if getattr(row, "_listening", False):
            row.cancel_detect()
            self._listening_row = None
        else:
            row.start_detect()
            self._listening_row = row

    def _confirm_detect(self, row):
        self._listening_row = None
        ConfirmDetectDialog(self.app, row)

    def _edit_keybind(self, row):
        """Click a keybind -> popup to bind a new control or unbind this one."""
        RebindDialog(self.app, self, row)

    # -- action rows (in-game action -> assigned button) ----------------
    def _make_action_row(self, action_id: str) -> "ButtonActionRow":
        row = ButtonActionRow(self.controls_scroll.body, action_id,
                              gamebindings.display_name(action_id),
                              self._begin_detect, self._confirm_action_detect,
                              self.app.show_action_help, edit_cb=self._edit_keybind)
        self.button_rows.append(row)
        return row

    def _build_action_rows(self, remap: RemapFile):
        default_map = gamebindings.default_button_map(self.app._game_key or "")
        for action_id in gamebindings.ordered_actions(self.app._game_key or ""):
            self._default_assign(self._make_action_row(action_id), remap, default_map)

    def _default_assign(self, row, remap, default_map):
        """Pre-fill a row's keybind from the game's default layout. MWO ships no
        HOSAS layout, so we apply our bundled one; MW5 uses its .Remap defaults."""
        if self.app._engine() == "cryengine":
            hp = mwo.hosas_default().get(row.action_id)
            if hp:
                stick, btn = hp
                if 0 <= stick < len(self.blocks):
                    m = self.blocks[stick]
                    row.assign(stick, btn, m["target"], m["label"])
            return
        self._prefill_action(row, remap, default_map)

    def rebuild_action_rows(self):
        """Rebuild action rows for the currently-selected game's own keybind
        vocabulary (MW5 and MWO name commands differently). Assignments are kept
        for any action that still exists by id; the rest fall back to the new
        game's default layout."""
        prev = {r.action_id: (r.assigned_block, r.assigned_num, r.assigned_target,
                              r.assigned_is_hat)
                for r in self.button_rows if r.assigned_num is not None}
        self._listening_row = None
        for r in self.button_rows:
            r.frame.destroy()
        self.button_rows = []
        default_map = gamebindings.default_button_map(self.app._game_key or "")
        for action_id in gamebindings.ordered_actions(self.app._game_key or ""):
            row = self._make_action_row(action_id)
            if action_id in prev:
                bi, num, target, is_hat = prev[action_id]
                if bi is not None and num and bi < len(self.blocks):
                    (row.assign_hat if is_hat else row.assign)(
                        bi, num, target, self.blocks[bi]["label"])
            else:
                self._default_assign(row, None, default_map)
        self._relayout()

    def _prefill_action(self, row, remap, default_map):
        """Pre-set a row's keybind from the loaded .Remap + default action map.
        Handles both physical buttons and physical hats (POV directions)."""
        keys = default_map.get(row.action_id) or []
        if not keys:
            return
        v = keys[0]  # e.g. "Joystick_Button3" or "Throttle_Hat_1"
        prefix = "Throttle" if v.startswith("Throttle") else "Joystick"
        bi = next((i for i, b in enumerate(self.blocks) if b["target"] == prefix), None)
        if bi is None:
            return
        mb = re.search(r"_Button(\d+)$", v)
        mh = re.search(r"_Hat_(\d+)$", v)
        if mb:
            num = int(mb.group(1))
            if remap is not None and bi < len(remap.blocks):   # honour loaded map
                for b in remap.blocks[bi].buttons:
                    if v in b.out_buttons:
                        mm = re.search(r"Button(\d+)$", b.in_button)
                        if mm:
                            num = int(mm.group(1))
                        break
            row.assign(bi, num, prefix, self.blocks[bi]["label"])
        elif mh:
            num = int(mh.group(1))
            if remap is not None and bi < len(remap.blocks):
                for h in remap.blocks[bi].hats:
                    if v in h.out_buttons:
                        mm = re.search(r"Hat(\d+)$", h.in_hat)
                        if mm:
                            num = int(mm.group(1))
                        break
            row.assign_hat(bi, num, prefix, self.blocks[bi]["label"])

    def _block_for_device(self, dev):
        for i, m in enumerate(self.blocks):
            if m["preview_index"] == dev:
                return i
        return None

    def _confirm_action_detect(self, row):
        """A button was pressed for an action row — resolve stick, warn on clash,
        and ask the user to accept."""
        self._listening_row = None
        if not row.pending:
            return
        dev, num = row.pending
        bi = self._block_for_device(dev)
        if bi is None:
            messagebox.showinfo(
                "Assign the stick first",
                "That stick isn't bound to a device yet — pick it in the Sticks "
                "panel at the top, then try again.")
            row.pending = None
            return
        m = self.blocks[bi]
        token = f"GenericUSBController_Button{num}"
        pressed = f"{m['label']} · {C.in_button_label(token)}"
        conflict = next((r for r in self.button_rows
                         if r is not row and r.assigned_block == bi
                         and r.assigned_num == num), None)
        ActionAssignDialog(self.app, row.display, pressed,
                           conflict.display if conflict else None,
                           on_accept=lambda: self._apply_action(row, bi, num, m, conflict))

    def _apply_action(self, row, bi, num, m, conflict):
        if conflict:
            conflict.clear()
        row.assign(bi, num, m["target"], m["label"])
        row.pending = None
        self._relayout()

    def _apply_action_hat(self, row, bi, num, m, conflict):
        if conflict:
            conflict.clear()
        row.assign_hat(bi, num, m["target"], m["label"])
        row.pending = None
        self._relayout()

    def _meta(self, bi):
        return self.blocks[bi]

    def _add_axis_row(self, binding: Optional[AxisBinding] = None, bi=None):
        if bi is None:
            bi = self._add_stick_index()
        if bi is None:
            return
        m = self._meta(bi)
        if binding is None:
            binding = AxisBinding(in_axis=C.ALLOWED_IN_AXES[0],
                                  out_axis=C.preset_axis_order(m["target"])[0])
        out_values = [C.axis_label(a) for a in C.out_axes_for(m["target"])]
        row = AxisRow(self.controls_scroll.body, binding, self._remove_row,
                      out_values, self._begin_detect, confirm_cb=self._confirm_detect,
                      stick_label=m["label"], stick_color=m["color"],
                      help_cb=self.app.show_axis_help,
                      help_text_cb=self.app.axis_help_text,
                      edit_cb=self._edit_keybind)
        row.block_id = bi
        self.axis_rows.append(row)
        self._relayout()

    def _add_hat_row(self, binding: Optional[HatBinding] = None, bi=None):
        if bi is None:
            bi = self._add_stick_index()
        if bi is None:
            return
        m = self._meta(bi)
        if binding is None:
            binding = HatBinding(in_hat=C.ALLOWED_IN_HATS[0], out_buttons=[])
        row = HatRow(self.controls_scroll.body, binding, self._remove_row,
                     C.out_hats_for(m["target"]), self._begin_detect,
                     confirm_cb=self._confirm_detect,
                     stick_label=m["label"], stick_color=m["color"],
                     actions_provider=self.app.action_choices,
                     default_resolver=self.app.action_for,
                     help_cb=self.app.show_action_help,
                     help_text_cb=self.app.action_help_text,
                     edit_cb=self._edit_keybind, target=m["target"])
        row.block_id = bi
        self.hat_rows.append(row)
        self._relayout()

    # -- live + serialize -----------------------------------------------
    def _state_for(self, polled, bi):
        m = self.blocks[bi]
        return (polled.get(m["preview_index"])
                if m["preview_index"] is not None else None)

    def update_live(self, polled: Dict[int, DeviceState]):
        for r in self.axis_rows:
            r.update_live(self._state_for(polled, r.block_id))
        for r in self.hat_rows:
            r.update_live(self._state_for(polled, r.block_id))
        for r in self.button_rows:   # action rows
            if r._listening:
                r.detect(polled)     # scans both sticks for the next press
            elif r.assigned_block is not None:
                r.show_live(self._state_for(polled, r.assigned_block))
            else:
                r.show_live(None)

    def to_remap(self) -> RemapFile:
        blocks = []
        for bi, m in enumerate(self.blocks):
            # Action rows assigned to this stick become button OR hat bindings
            # (a hat direction binds here too): physical N -> virtual
            # {target}_Button{N} / {target}_Hat_{N} (1:1 by number).
            btns, hat_btns = [], []
            for r in self.button_rows:
                if r.assigned_block != bi or not r.assigned_num:
                    continue
                if r.assigned_is_hat:
                    hat_btns.append(HatBinding(
                        in_hat=f"GenericUSBController_Hat{r.assigned_num}",
                        out_buttons=[f"{m['target']}_Hat_{r.assigned_num}"]))
                else:
                    btns.append(ButtonBinding(
                        in_button=f"GenericUSBController_Button{r.assigned_num}",
                        out_buttons=[f"{m['target']}_Button{r.assigned_num}"]))
            blocks.append(BindBlock(
                name=m["name_var"].get() or "Unnamed",
                vid=m["vid"], pid=m["pid"], buttons=btns,
                hats=hat_btns,
                axes=[b for r in self.axis_rows if r.block_id == bi
                      for b in (r.to_binding(),) if b is not None],
            ))
        return RemapFile(blocks=blocks)


# ---------------------------------------------------------------------------
# Main application
# ---------------------------------------------------------------------------
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("MW5 VKB HOSAS Mapper")
        # Baseline minimum so the axis/button rows can't be hidden; refined to the
        # exact content width by _enforce_min_size once an editor is built. Never a
        # horizontal scrollbar — everything stays on screen.
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.minsize(min(1300, sw - 40), 720)
        # Open as a large (but NOT maximized) window, sized to fit the screen so
        # every section — axes, buttons, hats and their action dropdowns — shows.
        w, h = min(1360, sw - 80), min(940, sh - 80)
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 2)}")

        self.palette = theme.apply(self)

        self.dm = DeviceManager()
        self.states: List[DeviceState] = []
        self.latest_poll: Dict[int, DeviceState] = {}
        self.path_var = tk.StringVar(value=C.default_remap_path())
        self.status_var = tk.StringVar(value="Ready.")
        self.profile_var = tk.StringVar()
        self.layout_var = tk.StringVar(value=stick_view.LAYOUT_NAMES[0])
        self._stick_layouts: Dict[str, str] = {}  # pid_hex -> layout, persisted

        # Game connection / auto-sync state.
        self.game_var = tk.StringVar()
        self.autosync_var = tk.BooleanVar(value=False)
        self._game_key: Optional[str] = None
        self._last_synced_text: Optional[str] = None
        self._autosync_backed_up: set = set()
        self._mwo_notice_shown = False
        self._last_sync_time = ""
        self._action_by_key: Dict[str, str] = {}
        self._actions: List[str] = []
        self._display_to_id: Dict[str, str] = {}

        self._build_toolbar()
        self._build_gamebar()
        self._build_profilebar()
        self._build_main()
        self._build_statusbar()

        self._restore_connection()

        if not PYGAME_AVAILABLE:
            self.after(200, self._warn_no_pygame)
        else:
            self.after(200, self.refresh_devices)
        self.after(POLL_MS, self._poll_loop)
        self.after(AUTOSYNC_MS, self._autosync_loop)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # -- UI construction -------------------------------------------------
    def _build_toolbar(self):
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=8, pady=6)
        ttk.Button(bar, text="↻ Refresh devices", command=self.refresh_devices).pack(side="left")
        ttk.Button(bar, text="HOSAS preset…", command=self.apply_preset_dialog).pack(side="left", padx=4)
        ttk.Button(bar, text="Calibrate…", command=self.calibrate_dialog).pack(side="left", padx=4)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(bar, text="Load .Remap", command=self.load_file).pack(side="left")
        ttk.Button(bar, text="Save .Remap", command=self.save_file).pack(side="left", padx=4)
        ttk.Label(bar, text="File:").pack(side="left", padx=(12, 2))
        ttk.Entry(bar, textvariable=self.path_var, width=70).pack(side="left", fill="x", expand=True)
        ttk.Button(bar, text="Browse", command=self._browse).pack(side="left", padx=4)

        self.collision_lbl = tk.Label(self, text="", fg="white", bg="#b00020",
                                      anchor="w", padx=8, font=("", 9, "bold"))
        # packed/unpacked dynamically

    # -- game connection / auto-sync ------------------------------------
    CUSTOM_GAME_LABEL = "Custom path…"

    def _build_gamebar(self):
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=8, pady=(0, 2))
        ttk.Label(bar, text="Game:").pack(side="left", padx=(0, 2))
        self.cb_game = ttk.Combobox(bar, textvariable=self.game_var, width=44,
                                    state="readonly")
        self.cb_game.pack(side="left")
        self.cb_game.bind("<<ComboboxSelected>>", self._on_game_selected)
        ttk.Button(bar, text="↻", width=3, command=self._refresh_games).pack(
            side="left", padx=2)
        ttk.Checkbutton(bar, text="Auto-sync to game", variable=self.autosync_var,
                        command=self._on_autosync_toggle).pack(side="left", padx=(12, 4))
        ttk.Button(bar, text="Apply button commands →",
                   command=self.apply_ingame_bindings).pack(side="left", padx=(8, 0))
        self.sync_status = tk.Label(bar, text="", anchor="w", font=("", 9, "bold"),
                                    bg=self.palette["surface"])
        self.sync_status.pack(side="left", padx=8)
        self._refresh_games()

    def _game_label(self, g: dict) -> str:
        if not g["present"]:
            return f'{g["name"]}  — not found'
        tag = "connected" if g["has_remap"] else "found (no file yet)"
        return f'{g["name"]}  ✓ {tag}'

    def _refresh_games(self):
        self._games = C.detect_games()
        self._game_label_map = {self._game_label(g): g for g in self._games}
        labels = list(self._game_label_map.keys()) + [self.CUSTOM_GAME_LABEL]
        self.cb_game["values"] = labels
        # Re-select by stable key (labels change as files appear).
        if self._game_key:
            for g in self._games:
                if g["key"] == self._game_key:
                    self.game_var.set(self._game_label(g))
                    break
        elif self.game_var.get() and self.game_var.get() != self.CUSTOM_GAME_LABEL:
            self.game_var.set("")
        self._update_sync_status()

    def action_for(self, out_token: str) -> str:
        """Default in-game action (friendly name) suggested for a token."""
        aid = self._action_by_key.get(out_token, "")
        return gamebindings.display_name(aid) if aid else ""

    def action_choices(self) -> List[str]:
        """Friendly in-game action names available for the connected game."""
        return sorted(self._display_to_id.keys())

    def _action_id(self, display: str) -> str:
        """Map a chosen friendly name back to the internal action id."""
        return self._display_to_id.get(display, display)

    def action_help_text(self, display: str) -> str:
        """In-game description for a chosen action's friendly name (for hovers)."""
        if not display or display == NONE_ACTION:
            return ""
        return gamebindings.help_text(self._action_id(display))

    def axis_help_text(self, out_axis_token: str) -> str:
        """In-game description for an axis function (for hovers)."""
        return gamebindings.axis_help_text(out_axis_token)

    def show_axis_help(self, out_axis_token: str):
        """Popup explaining what an axis function does in the cockpit."""
        fn = C.AXIS_FUNCTION.get(out_axis_token, out_axis_token)
        ActionHelpDialog(self, fn, out_axis_token,
                         gamebindings.axis_help_text(out_axis_token))

    def show_action_help(self, display: str):
        """Popup explaining what the control's in-game action does (+ video link)."""
        if not display or display == NONE_ACTION:
            messagebox.showinfo(
                "No action",
                "This control isn't bound to an in-game action yet.\n"
                "Pick one in the 'In-game action' column first.")
            return
        action_id = self._action_id(display)
        ActionHelpDialog(self, gamebindings.display_name(action_id), action_id,
                         gamebindings.help_text(action_id))

    def show_device_controls(self):
        """Popup listing every control (axes/buttons/hats) on the selected stick."""
        state = self._selected_state()
        if not state:
            messagebox.showinfo("No device",
                                "Select a controller in the list on the left first.")
            return
        DeviceControlsDialog(self, state)

    def _refresh_action_map(self):
        self._action_by_key = gamebindings.reverse_map(self._game_key or "")
        self._actions = gamebindings.list_actions(self._game_key or "")
        self._display_to_id = {gamebindings.display_name(a): a for a in self._actions}
        for ed in self.editors:
            for r in list(ed.button_rows) + list(ed.hat_rows):
                r.refresh_action_choices()

    def _engine(self) -> str:
        return C.engine_for(self._game_key) if self._game_key else "ue"

    def _mwo_notice_once(self):
        if self._mwo_notice_shown:
            return
        self._mwo_notice_shown = True
        self._mwo_notice()

    def _mwo_notice(self):
        found = os.path.isfile(C.mwo_config_path())
        tail = ("Your profile was found — pick actions, press buttons to assign. "
                "Turn on Auto-sync, or click Apply/Save, to write it."
                if found else
                "No profile yet — launch MWO once (bind anything in Controls) so "
                "it creates actionmaps.xml, then come back.")
        messagebox.showinfo(
            "MechWarrior Online (CryEngine)",
            "MWO stores binds in\n"
            "    Saved Games\\MechWarrior Online\\Profiles\\<you>\\actionmaps.xml\n"
            "(a different file from the MW5 titles). This app connects to it and "
            "syncs your stick buttons straight into it — surgically (only the "
            "actions you bind change) and backup-first.\n\n"
            "MWO must be CLOSED when syncing (it rewrites this file on exit).\n\n"
            + tail)

    def _on_game_selected(self, _evt=None):
        label = self.game_var.get()
        if label == self.CUSTOM_GAME_LABEL:
            self._game_key = None
            self.status_var.set("Custom path — edit the File box or click Browse.")
        else:
            g = self._game_label_map.get(label)
            if not g:
                return
            self._game_key = g["key"]
            self.path_var.set(g["remap_path"])
        self._last_synced_text = None  # force a fresh push on next sync
        self._refresh_action_map()
        # Rebuild the action rows so they use THIS game's keybind terms (MW5 and
        # MWO name commands differently); assignments carry over by id.
        for ed in self.editors:
            ed.rebuild_action_rows()
        self._persist_connection()
        self._update_sync_status()
        if self._engine() == "cryengine":
            self._mwo_notice_once()
        if self.autosync_var.get():
            self._do_autosync(force=True)

    def _on_autosync_toggle(self):
        self._persist_connection()
        self._update_sync_status()
        if self.autosync_var.get():
            self._do_autosync(force=True)

    def _build_action_map(self) -> Dict[str, List[str]]:
        """Collect the user's chosen action for every button/hat across all tabs
        into an {action: [virtual keys]} map. Two controls can share an action."""
        mapping: Dict[str, List[str]] = {}
        for ed in self.editors:
            for r in list(ed.button_rows) + list(ed.hat_rows):
                display = r.chosen_action()
                token = r._first_out()
                if display and token:
                    action = self._action_id(display)  # friendly name -> id
                    mapping.setdefault(action, [])
                    if token not in mapping[action]:
                        mapping[action].append(token)
        return mapping

    def apply_ingame_bindings(self):
        """Write the chosen button→action commands into the connected game's
        GameUserSettings.ini (stage 2). This is what makes the buttons actually
        *do* things in the cockpit — fully user-editable, nothing is locked."""
        if not self._game_key:
            messagebox.showinfo(
                "Pick a game",
                "Select a MechWarrior game in the Game dropdown first "
                "(a custom path can't be auto-bound).")
            return
        if self._engine() == "cryengine":
            self._apply_mwo_bindings()
            return
        game_label = gamebindings.game_name(self._game_key)
        if gamebindings.gus_path(self._game_key) is None:
            messagebox.showerror(
                "Game settings not found",
                f"Couldn't find GameUserSettings.ini for {game_label}.\n"
                "Launch the game once so it creates its config, then retry.")
            return
        mapping = self._build_action_map()
        if not mapping:
            messagebox.showinfo(
                "Nothing to bind",
                "No controls have an in-game action set. Pick actions in the "
                "'In-game action' column (or apply the HOSAS preset) first.")
            return
        if not messagebox.askyesno(
            "Apply in-game button commands",
            f"This writes YOUR chosen button→action map ({len(mapping)} actions) "
            f"into {game_label}'s settings.\n\n"
            "• The game must be CLOSED (it overwrites this file on exit).\n"
            "• Your current joystick button binds are replaced (a backup is made).\n\n"
            "Proceed?"):
            return
        try:
            result = gamebindings.apply_bindings(self._game_key, mapping)
        except FileNotFoundError as exc:
            messagebox.showerror("Game settings not found", str(exc))
            return
        except Exception as exc:
            messagebox.showerror("Apply failed", str(exc))
            return
        msg = (f"Bound {len(result['changed'])} actions in {game_label}.\n"
               f"Backup: {os.path.basename(result['backup'])}\n\n"
               "Start the game and your buttons will be mapped. Fine-tune any in "
               "the in-game controls menu.")
        if result["missing"]:
            msg += ("\n\nNot available in this game (skipped): "
                    + ", ".join(result["missing"]))
        self.status_var.set(f"Applied in-game bindings to {game_label} "
                            f"({len(result['changed'])} actions).")
        messagebox.showinfo("In-game bindings applied", msg)

    def _build_mwo_map(self) -> Dict[str, str]:
        """{MWO action name -> CryEngine joystick token} from the editor's action
        rows. Stick = 0-based block index (j0 / j1); button = physical number."""
        out: Dict[str, str] = {}
        for ed in self.editors:
            for r in ed.button_rows:
                if (r.chosen_action() and r.assigned_block is not None
                        and r.assigned_num):
                    out[r.action_id] = mwo.js_button_token(
                        r.assigned_block, r.assigned_num)
        return out

    def _apply_mwo_bindings(self):
        """Write the chosen action→button map into MWO's actionmaps.xml — the
        same kind of backup-first save the MW5 path does, for the CryEngine file."""
        path = C.mwo_config_path()
        if not os.path.isfile(path):
            messagebox.showerror(
                "MWO profile not found",
                "Couldn't find actionmaps.xml. Launch MechWarrior Online once "
                "(and bind anything in its Controls screen) so it creates your "
                f"profile, then retry.\n\nExpected near:\n{path}")
            return
        mapping = self._build_mwo_map()
        if not mapping:
            messagebox.showinfo(
                "Nothing to bind",
                "No controls have an action set. Pick an action and press a "
                "button to assign it first.")
            return
        if not messagebox.askyesno(
            "Apply MWO joystick binds",
            f"This writes YOUR chosen action→button map ({len(mapping)} actions) "
            "into MechWarrior Online's actionmaps.xml.\n\n"
            "• MWO must be CLOSED (it overwrites this file on exit).\n"
            "• Only the joystick bind of those actions changes; a backup is made.\n"
            f"\nFile:\n{path}\n\nProceed?"):
            return
        try:
            result = mwo.apply_bindings(mapping, path)
        except FileNotFoundError as exc:
            messagebox.showerror("MWO profile not found", str(exc))
            return
        except Exception as exc:
            messagebox.showerror("Apply failed", str(exc))
            return
        msg = (f"Bound {len(result['changed'])} actions in MechWarrior Online.\n"
               f"Backup: {os.path.basename(result['backup'])}\n\n"
               "Start MWO and your stick buttons will be mapped. Fine-tune any in "
               "MWO's Controls screen.")
        if result["missing"]:
            msg += ("\n\nNot found in your actionmaps.xml (skipped): "
                    + ", ".join(result["missing"]))
        self.status_var.set("Applied MWO joystick binds "
                            f"({len(result['changed'])} actions).")
        messagebox.showinfo("MWO binds applied", msg)

    def _connection_present(self) -> bool:
        """True when the target folder exists (so we can actually write)."""
        return os.path.isdir(os.path.dirname(self.path_var.get() or ""))

    def _update_sync_status(self):
        present = self._connection_present()
        if present:
            base = "● Connected"
            color = self.palette["ok"]
        else:
            base = "○ Folder not found"
            color = self.palette["danger"]
        if self.autosync_var.get():
            extra = f" · auto-sync ON{(' · ' + self._last_sync_time) if self._last_sync_time else ''}"
        else:
            extra = " · auto-sync off"
        self.sync_status.config(text=base + extra, fg=color)

    def _persist_connection(self):
        appsettings.save({
            "game_key": self._game_key,
            "custom_path": self.path_var.get() if self._game_key is None else None,
            "autosync": bool(self.autosync_var.get()),
            "stick_layouts": self._stick_layouts,
        })

    def _restore_connection(self):
        s = appsettings.load()
        self.autosync_var.set(bool(s.get("autosync")))
        self._stick_layouts = dict(s.get("stick_layouts") or {})
        key = s.get("game_key")
        if key:
            for g in self._games:
                if g["key"] == key:
                    self._game_key = key
                    self.path_var.set(g["remap_path"])
                    self.game_var.set(self._game_label(g))
                    break
        elif s.get("custom_path"):
            self._game_key = None
            self.path_var.set(s["custom_path"])
            self.game_var.set(self.CUSTOM_GAME_LABEL)
        else:
            # First run: auto-connect to the first installed game, if any.
            for g in self._games:
                if g["present"]:
                    self._game_key = g["key"]
                    self.path_var.set(g["remap_path"])
                    self.game_var.set(self._game_label(g))
                    break
        self._refresh_action_map()
        self._update_sync_status()

    def _autosync_eligible(self) -> Optional[RemapFile]:
        """Return the current RemapFile if it's safe to auto-write, else None."""
        if not self.editors:
            return None
        remap = self._current_remap()
        # Don't push half-built blocks with no device chosen.
        if any(not b.vid and not b.pid for b in remap.blocks):
            return None
        return remap

    def _do_autosync(self, force: bool = False):
        if not self.autosync_var.get():
            return
        if self._engine() == "cryengine":   # MWO: sync to actionmaps.xml instead
            self._do_autosync_mwo(force)
            return
        remap = self._autosync_eligible()
        if remap is None:
            return
        path = self.path_var.get()
        if not path:
            return
        text = remap.to_text()
        if not force and text == self._last_synced_text:
            return
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            # Back up an existing file once per path per session.
            if os.path.isfile(path) and path not in self._autosync_backed_up:
                backup = f"{path}.{time.strftime('%Y%m%d-%H%M%S')}.bak"
                try:
                    shutil.copy2(path, backup)
                except OSError:
                    pass
                self._autosync_backed_up.add(path)
            remap.save(path)
        except OSError as exc:
            self._last_sync_time = ""
            self.sync_status.config(text=f"⚠ sync failed: {exc}",
                                    fg=self.palette["danger"])
            return
        self._last_synced_text = text
        self._last_sync_time = time.strftime("%H:%M:%S")
        self._update_sync_status()

    def _do_autosync_mwo(self, force: bool = False):
        """Live-sync the chosen binds into MWO's actionmaps.xml (surgical, with a
        once-per-session backup) — the CryEngine equivalent of the .Remap sync."""
        path = C.mwo_config_path()
        if not os.path.isfile(path):   # need the real file; never fabricate it
            return
        mapping = self._build_mwo_map()
        if not mapping:
            return
        sig = "mwo:" + repr(sorted(mapping.items()))
        if not force and sig == self._last_synced_text:
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            new_text, _changed, _missing = mwo.apply_to_text(text, mapping)
            if path not in self._autosync_backed_up:
                try:
                    shutil.copy2(path, f"{path}.{time.strftime('%Y%m%d-%H%M%S')}.bak")
                except OSError:
                    pass
                self._autosync_backed_up.add(path)
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(new_text)
        except OSError as exc:
            self._last_sync_time = ""
            self.sync_status.config(text=f"⚠ sync failed: {exc}",
                                    fg=self.palette["danger"])
            return
        self._last_synced_text = sig
        self._last_sync_time = time.strftime("%H:%M:%S")
        self._update_sync_status()

    def _autosync_loop(self):
        try:
            self._do_autosync()
        except Exception:
            pass
        self.after(AUTOSYNC_MS, self._autosync_loop)

    def _build_profilebar(self):
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=8, pady=(0, 4))
        ttk.Label(bar, text="Profile:").pack(side="left", padx=(0, 2))
        self.cb_profile = ttk.Combobox(bar, textvariable=self.profile_var,
                                       width=30, state="readonly")
        self.cb_profile.pack(side="left")
        ttk.Button(bar, text="Load", command=self.load_profile).pack(side="left", padx=4)
        ttk.Button(bar, text="Save as…", command=self.save_profile_as).pack(side="left")
        ttk.Button(bar, text="Delete", command=self.delete_profile).pack(side="left", padx=4)
        ttk.Label(bar, text="(profiles are stored separately from the live game file)",
                  foreground=theme.PALETTE["subtext"]).pack(side="left", padx=8)
        self._refresh_profile_list()

    def _refresh_profile_list(self):
        names = profiles.list_profiles()
        self.cb_profile["values"] = names
        if names and self.profile_var.get() not in names:
            self.profile_var.set(names[0])
        elif not names:
            self.profile_var.set("")

    def _build_main(self):
        paned = ttk.Panedwindow(self, orient="horizontal")
        self.paned = paned
        paned.pack(fill="both", expand=True, padx=8, pady=4)
        # Keep the editor pane wide enough for the full row (deadzone included).
        paned.bind("<Configure>", self._clamp_editor_width)

        # Left: device identify panel
        left = ttk.Labelframe(paned, text="Connected controllers (wiggle to identify)")
        self.left_pane = left
        paned.add(left, weight=1)
        self.device_tree = ttk.Treeview(
            left, columns=("vidpid", "axes", "btns"), show="tree headings", height=6)
        self.device_tree.heading("#0", text="Device")
        self.device_tree.heading("vidpid", text="VID/PID")
        self.device_tree.heading("axes", text="Axes")
        self.device_tree.heading("btns", text="Btns")
        self.device_tree.column("#0", width=190)
        self.device_tree.column("vidpid", width=110, anchor="center")
        self.device_tree.column("axes", width=44, anchor="center")
        self.device_tree.column("btns", width=44, anchor="center")
        self.device_tree.pack(fill="x", padx=6, pady=6)
        self.device_tree.bind("<<TreeviewSelect>>", lambda e: self._refresh_live_panel())

        self.live_panel = ttk.Frame(left)
        self.live_panel.pack(fill="x", expand=False, padx=6, pady=6)
        self.live_axis_lbls: List[ttk.Label] = []
        self.live_button_lbl = ttk.Label(self.live_panel, text="", font=("Consolas", 10),
                                         justify="left")
        self.live_hat_lbl = ttk.Label(self.live_panel, text="", font=("Consolas", 10),
                                      justify="left")

        # Stick diagram with a per-stick Standard/OTA layout selector + controls list.
        ttk.Separator(left, orient="horizontal").pack(fill="x", padx=6, pady=(2, 4))
        layout_row = ttk.Frame(left)
        layout_row.pack(fill="x", padx=6)
        ttk.Label(layout_row, text="Layout (this stick):").pack(side="left")
        cb_layout = ttk.Combobox(layout_row, textvariable=self.layout_var,
                                 values=stick_view.LAYOUT_NAMES, width=10,
                                 state="readonly")
        cb_layout.pack(side="left", padx=4)
        cb_layout.bind("<<ComboboxSelected>>", self._on_layout_changed)
        ttk.Button(layout_row, text="▤ Controls list",
                   command=self.show_device_controls).pack(side="left", padx=4)
        self.stick = stick_view.StickVisual(left, layout=self.layout_var.get())
        self.stick.pack(fill="both", expand=True, padx=6, pady=6)

        # Right: ONE combined editor across both sticks
        right = ttk.Frame(paned)
        paned.add(right, weight=3)
        self.editor_host = right
        self.editors: List[BlockEditor] = []   # 0 or 1 element (the combined editor)
        self._placeholder = None

        # Start with an empty informative state
        self._set_remap(RemapFile())

    def _build_statusbar(self):
        bar = ttk.Frame(self)
        bar.pack(fill="x", side="bottom")
        ttk.Label(bar, textvariable=self.status_var, anchor="w",
                  relief="sunken").pack(fill="x")

    # -- device handling -------------------------------------------------
    def refresh_devices(self):
        if not PYGAME_AVAILABLE:
            self._warn_no_pygame()
            return
        try:
            self.states = self.dm.refresh()
        except Exception as exc:
            messagebox.showerror("Device error", str(exc))
            return
        self.device_tree.delete(*self.device_tree.get_children())
        for s in self.states:
            self.device_tree.insert(
                "", "end", iid=str(s.index), text=f"[{s.index}] {s.name}",
                values=(f"{s.vid_hex}/{s.pid_hex}", s.num_axes, s.num_buttons))
        for ed in self.editors:
            ed.set_device_choices(self.states)
        self._check_collisions()
        if self.states:
            self.device_tree.selection_set(str(self.states[0].index))
        self._refresh_live_panel()
        self.status_var.set(f"Found {len(self.states)} controller(s).")

    def _check_collisions(self):
        collisions = find_collisions(self.states)
        if collisions:
            parts = ", ".join(f"0x{v:04X}/0x{p:04X}" for v, p in collisions)
            self.collision_lbl.config(
                text=("⚠ Two controllers share the same VID/PID (" + parts + "). "
                      "MW5 cannot tell them apart. Use VKBDevCfg to give one VKB "
                      "stick a different Product ID, then Refresh."))
            self.collision_lbl.pack(fill="x", padx=8, before=self.children_main_marker())
        else:
            self.collision_lbl.pack_forget()

    def children_main_marker(self):
        # Pack the warning right under the toolbar (before the paned area).
        # The paned window is the 3rd packed child; packing 'before' it works.
        for child in self.pack_slaves():
            if isinstance(child, ttk.Panedwindow):
                return child
        return None

    def _selected_device_index(self) -> Optional[int]:
        sel = self.device_tree.selection()
        if not sel:
            return None
        try:
            return int(sel[0])
        except ValueError:
            return None

    def _selected_state(self) -> Optional[DeviceState]:
        idx = self._selected_device_index()
        return next((s for s in self.states if s.index == idx), None)

    def _default_layout_for(self, state: DeviceState) -> str:
        """Guess a stick's grip from its name (OT = Omni Throttle -> OTA)."""
        toks = state.name.upper().replace("-", " ").split()
        return "OTA" if ("OT" in toks or "OMNI" in toks) else "Standard"

    def _layout_for(self, state: DeviceState) -> str:
        return self._stick_layouts.get(state.pid_hex) or self._default_layout_for(state)

    def _refresh_live_panel(self):
        for lbl in self.live_axis_lbls:
            lbl.destroy()
        self.live_axis_lbls.clear()
        self.live_button_lbl.pack_forget()
        self.live_hat_lbl.pack_forget()

        state = self._selected_state()
        self.stick.set_device(state)
        # Show this stick's own saved layout (left/right can differ).
        if state:
            layout = self._layout_for(state)
            self.layout_var.set(layout)
            self.stick.set_layout(layout)
        if not state:
            return
        ttk.Label(self.live_panel, text=f"{state.name}",
                  font=("", 9, "bold")).pack(anchor="w")
        for a in range(state.num_axes):
            lbl = ttk.Label(self.live_panel, text="", font=("Consolas", 9), justify="left")
            lbl.pack(anchor="w")
            self.live_axis_lbls.append(lbl)
        self.live_button_lbl.pack(anchor="w", pady=(6, 0))
        if state.num_hats:
            self.live_hat_lbl.pack(anchor="w", pady=(2, 0))

    def _on_layout_changed(self, _evt=None):
        layout = self.layout_var.get()
        self.stick.set_layout(layout)
        # Remember this layout for the selected stick (left/right are independent).
        state = self._selected_state()
        if state:
            self._stick_layouts[state.pid_hex] = layout
            self._persist_connection()

    def _update_live_panel(self, polled: Dict[int, DeviceState]):
        idx = self._selected_device_index()
        state = polled.get(idx) if idx is not None else None
        self.stick.update_live(state)
        if not state:
            return
        for a, lbl in enumerate(self.live_axis_lbls):
            if a < len(state.axes):
                name = C.default_in_axis_for_index(a)
                lbl.config(text=f"axis {a:>2} {name:<26} {_bar(state.axes[a])} {state.axes[a]:+.2f}")
        pressed = [str(i + 1) for i, on in enumerate(state.buttons) if on]
        self.live_button_lbl.config(
            text="buttons (1-based): " + (", ".join(pressed) if pressed else "—"))
        if state.hats:
            hats_txt = "  ".join(f"hat{i + 1} {_hat_arrow(h)}"
                                 for i, h in enumerate(state.hats))
            self.live_hat_lbl.config(text="hats: " + hats_txt)

    # -- remap model <-> UI ---------------------------------------------
    def _set_remap(self, remap: RemapFile):
        for ed in self.editors:
            ed.destroy()
        self.editors.clear()
        if self._placeholder is not None:
            self._placeholder.destroy()
            self._placeholder = None

        if not remap.blocks:
            self._placeholder = ttk.Frame(self.editor_host)
            msg = (
                "No bindings yet.\n\n"
                "1. Connect both VKB sticks and click 'Refresh devices'.\n"
                "2. Click 'HOSAS preset…' to auto-build a two-stick mapping,\n"
                "   or 'Load .Remap' to edit your existing file.\n"
                "3. Pick in-game actions / assign controls, then 'Save .Remap'.\n\n"
                "Then use 'Apply button commands →' to push them to the game."
            )
            ttk.Label(self._placeholder, text=msg, justify="left",
                      padding=24).pack(anchor="nw")
            self._placeholder.pack(fill="both", expand=True)
            return

        ed = BlockEditor(self.editor_host, self, remap)
        ed.pack(fill="both", expand=True)
        self.editors = [ed]
        if self.states:
            ed.set_device_choices(self.states)
        # Grow the window's minimum size so the rows are always fully visible
        # (no horizontal scrollbar — everything stays on screen).
        self.after_idle(self._enforce_min_size)

    # Width the editor pane needs beyond the widest row: vertical scrollbar +
    # breathing room so the deadzone column never sits at the clipped edge.
    _EDITOR_CHROME = 44

    def _enforce_min_size(self):
        """Size things so every column (incl. the axis deadzone sliders) is fully
        visible without a horizontal scrollbar: set a minimum window width AND
        position the splitter so the editor pane always fits the widest row."""
        try:
            self.update_idletasks()
            row_w = 0
            for ed in self.editors:
                for r in ed.axis_rows + ed.button_rows + ed.hat_rows:
                    row_w = max(row_w, r.frame.winfo_reqwidth())
            if not row_w:
                return
            self._row_w = row_w
            self._left_w = (self.left_pane.winfo_reqwidth()
                            if getattr(self, "left_pane", None) else 380)
            editor_w = row_w + self._EDITOR_CHROME
            need_w = self._left_w + editor_w + 30   # +sash/padding
            sw = self.winfo_screenwidth()
            need_w = min(need_w, sw - 20)
            self.minsize(need_w, 720)
            if self.winfo_width() < need_w:
                self.geometry(f"{need_w}x{max(self.winfo_height(), 720)}")
            self.update_idletasks()
            self._clamp_editor_width()
        except Exception:
            pass

    def _clamp_editor_width(self, _evt=None):
        """Keep the editor (right) pane wide enough for the full row — the user can
        widen it, but never shrink it so far that the deadzone column is hidden."""
        if not getattr(self, "paned", None) or not getattr(self, "_row_w", 0):
            return
        try:
            pw = self.paned.winfo_width()
            if pw <= 1:
                return
            editor_w = self._row_w + self._EDITOR_CHROME
            max_sash = pw - editor_w
            if max_sash < self._left_w:    # window too narrow (minsize guards this)
                max_sash = self._left_w
            if self.paned.sashpos(0) > max_sash:
                self.paned.sashpos(0, max_sash)
        except Exception:
            pass

    def _guess_target(self, block: BindBlock) -> str:
        names = [a.out_axis for a in block.axes] + [
            o for b in block.buttons for o in b.out_buttons]
        if any(n.startswith("Throttle") for n in names):
            return C.TARGET_THROTTLE
        return C.TARGET_JOYSTICK

    def _current_remap(self) -> RemapFile:
        return self.editors[0].to_remap() if self.editors else RemapFile()

    # -- actions ---------------------------------------------------------
    def apply_preset_dialog(self):
        if len(self.states) < 1:
            messagebox.showinfo("No devices",
                                "Connect your stick(s) and click Refresh first.")
            return
        PresetDialog(self, self.states, self._on_preset_chosen)

    def _on_preset_chosen(self, joystick_index: int, throttle_index: Optional[int]):
        blocks = []
        by_index = {s.index: s for s in self.states}
        if joystick_index in by_index:
            blocks.append(presets.build_block(by_index[joystick_index], C.TARGET_JOYSTICK))
        if throttle_index is not None and throttle_index in by_index:
            blocks.append(presets.build_block(by_index[throttle_index], C.TARGET_THROTTLE))
        self._set_remap(RemapFile(blocks=blocks))
        self.status_var.set("HOSAS preset applied. Review and Save.")

    # -- profiles --------------------------------------------------------
    def save_profile_as(self):
        if not self.editors:
            messagebox.showinfo("Nothing to save", "Build a mapping first.")
            return
        name = simpledialog.askstring(
            "Save profile", "Profile name:", parent=self,
            initialvalue=self.profile_var.get() or "My HOSAS")
        if not name:
            return
        if profiles.profile_exists(name) and not messagebox.askyesno(
                "Overwrite?", f"Profile '{name}' already exists. Overwrite it?"):
            return
        remap = self._current_remap()
        problems = self._validate(remap)
        if problems and not messagebox.askyesno(
                "Validation warnings",
                "\n".join(problems) + "\n\nSave profile anyway?"):
            return
        try:
            profiles.save_profile(name, remap)
        except Exception as exc:
            messagebox.showerror("Save profile failed", str(exc))
            return
        self._refresh_profile_list()
        self.profile_var.set(profiles.sanitize_name(name))
        self.status_var.set(f"Saved profile '{name}'.")

    def load_profile(self):
        name = self.profile_var.get()
        if not name:
            messagebox.showinfo("No profile", "No saved profiles to load yet. "
                                "Build a mapping and use 'Save as…'.")
            return
        try:
            remap = profiles.load_profile(name)
        except Exception as exc:
            messagebox.showerror("Load profile failed", str(exc))
            return
        self._set_remap(remap)
        self.status_var.set(f"Loaded profile '{name}'. Review and Save .Remap "
                            "to push it to the game.")

    def delete_profile(self):
        name = self.profile_var.get()
        if not name:
            return
        if not messagebox.askyesno("Delete profile",
                                   f"Delete profile '{name}'? This cannot be undone."):
            return
        try:
            profiles.delete_profile(name)
        except Exception as exc:
            messagebox.showerror("Delete failed", str(exc))
            return
        self._refresh_profile_list()
        self.status_var.set(f"Deleted profile '{name}'.")

    # -- calibration -----------------------------------------------------
    def calibrate_dialog(self):
        if not PYGAME_AVAILABLE:
            messagebox.showinfo(
                "Live input needed",
                "Calibration reads your stick live, which needs pygame.\n"
                "Install pygame and Refresh devices first.")
            return
        if len(self.states) < 1:
            messagebox.showinfo("No devices",
                                "Connect your stick(s) and click Refresh first.")
            return
        CalibrationWizard(self, self.states, self._on_calibrated)

    def _on_calibrated(self, block: BindBlock):
        """Merge a freshly calibrated block into the current mapping, replacing
        any existing block bound to the same device."""
        remap = self._current_remap() if self.editors else RemapFile()
        replaced = False
        for i, b in enumerate(remap.blocks):
            if (b.vid, b.pid) == (block.vid, block.pid):
                remap.blocks[i] = block
                replaced = True
                break
        if not replaced:
            remap.blocks.append(block)
        self._set_remap(remap)
        self.status_var.set("Calibration applied. Review tuning, then Save .Remap.")

    def load_file(self):
        path = self.path_var.get()
        if not os.path.isfile(path):
            path = filedialog.askopenfilename(
                title="Open HOTASMappings.Remap",
                filetypes=[("Remap", "*.Remap"), ("All files", "*.*")])
            if not path:
                return
            self.path_var.set(path)
        try:
            remap = RemapFile.load(path)
        except Exception as exc:
            messagebox.showerror("Load failed", str(exc))
            return
        self._set_remap(remap)
        self.status_var.set(f"Loaded {len(remap.blocks)} block(s) from {path}")

    def save_file(self):
        if not self.editors:
            messagebox.showinfo("Nothing to save", "Build a mapping first.")
            return
        if self._engine() == "cryengine":
            self._apply_mwo_bindings()   # MWO save = write actionmaps.xml
            return
        path = self.path_var.get()
        remap = self._current_remap()
        problems = self._validate(remap)
        if problems:
            if not messagebox.askyesno(
                "Validation warnings",
                "\n".join(problems) + "\n\nSave anyway?"):
                return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.isfile(path):
            backup = f"{path}.{time.strftime('%Y%m%d-%H%M%S')}.bak"
            try:
                shutil.copy2(path, backup)
            except Exception as exc:
                messagebox.showwarning("Backup failed",
                                       f"Could not back up existing file:\n{exc}")
        try:
            remap.save(path)
        except Exception as exc:
            messagebox.showerror("Save failed", str(exc))
            return
        # Keep auto-sync in step with the manual write and refresh status.
        self._last_synced_text = remap.to_text()
        self._last_sync_time = time.strftime("%H:%M:%S")
        self._autosync_backed_up.add(path)
        self._refresh_games()
        self.status_var.set(f"Saved {len(remap.blocks)} block(s) to {path}")
        messagebox.showinfo(
            "Saved",
            f"Wrote {path}\n\nNext: launch MW5 and bind the virtual "
            f"Joystick/Throttle axes to game actions in the controls menu.")

    def _validate(self, remap: RemapFile) -> List[str]:
        problems = []
        for block in remap.blocks:
            if not block.vid and not block.pid:
                problems.append(f"'{block.name}': no device VID/PID set "
                                "(pick a physical device in the tab).")
            for a in block.axes:
                if a.in_axis not in C.ALLOWED_IN_AXES:
                    problems.append(f"'{block.name}': invalid InAxis '{a.in_axis}'.")
                if a.out_axis not in C.ALLOWED_OUT_AXES:
                    problems.append(f"'{block.name}': invalid OutAxis '{a.out_axis}'.")
            for b in block.buttons:
                for o in b.out_buttons:
                    if o not in C.ALLOWED_OUT_BUTTONS:
                        problems.append(f"'{block.name}': invalid OutButton '{o}'.")
            for h in block.hats:
                if h.in_hat not in C.ALLOWED_IN_HATS:
                    problems.append(f"'{block.name}': invalid InHat '{h.in_hat}'.")
                for o in h.out_buttons:
                    if o not in C.ALLOWED_OUT_HATS:
                        problems.append(f"'{block.name}': invalid hat OutButton '{o}'.")
        # collisions among bound devices
        bound = [(b.vid, b.pid) for b in remap.blocks]
        if len(bound) != len(set(bound)) and bound:
            problems.append("Two blocks use the same VID/PID — MW5 can't "
                            "distinguish them. Give one VKB stick a unique PID.")
        return problems

    def _browse(self):
        path = filedialog.asksaveasfilename(
            title="HOTASMappings.Remap location",
            defaultextension=".Remap",
            initialfile=C.REMAP_FILENAME,
            filetypes=[("Remap", "*.Remap"), ("All files", "*.*")])
        if path:
            self.path_var.set(path)
            self._game_key = None
            self.game_var.set(self.CUSTOM_GAME_LABEL)
            self._last_synced_text = None
            self._persist_connection()
            self._update_sync_status()

    # -- loop / lifecycle ------------------------------------------------
    def _poll_loop(self):
        if PYGAME_AVAILABLE and self.dm._initialized:
            try:
                polled = self.dm.poll()
            except Exception:
                polled = {}
            self.latest_poll = polled
            self._update_live_panel(polled)
            # While the wheel is actively scrolling, skip the per-row live repaint
            # so the continuous redraw doesn't tear against the scroll.
            if self.editors and not self._is_scrolling():
                self.editors[0].update_live(polled)
        self.after(POLL_MS, self._poll_loop)

    def _is_scrolling(self) -> bool:
        ed = self.editors[0] if self.editors else None
        scr = getattr(ed, "controls_scroll", None) if ed else None
        return bool(scr and (time.time() - scr.last_scroll) < 0.12)

    def _warn_no_pygame(self):
        self.status_var.set("pygame not installed — live input disabled.")
        messagebox.showwarning(
            "pygame missing",
            "pygame is not installed, so live joystick reading is disabled.\n\n"
            "Install it with:\n    pip install pygame\n\n"
            f"({PYGAME_IMPORT_ERROR})\n\n"
            "You can still load/edit/save .Remap files manually.")

    def _on_close(self):
        try:
            self.dm.quit()
        except Exception:
            pass
        self.destroy()


# ---------------------------------------------------------------------------
# Confirm a detected control change (accept / decline)
# ---------------------------------------------------------------------------
class ConfirmDetectDialog(tk.Toplevel):
    def __init__(self, parent: "App", row):
        super().__init__(parent)
        self._row = row
        self.title("Confirm control change")
        self.configure(bg=theme.PALETTE["bg"])
        self.resizable(False, False)
        self.grab_set()
        p = theme.PALETTE

        ttk.Label(self, text="Assign this control?", font=("", 12, "bold"),
                  foreground=p["accent"]).pack(anchor="w", padx=16, pady=(14, 6))
        info = ttk.Frame(self)
        info.pack(fill="x", padx=16)
        rows = [("You pressed / moved:", row.pending_in()),
                ("Assign it to:", row.describe()),
                ("Replacing:", row.current_in() or "(unset)")]
        for i, (k, v) in enumerate(rows):
            ttk.Label(info, text=k, foreground=p["subtext"]).grid(
                row=i, column=0, sticky="w", pady=2)
            ttk.Label(info, text=v, font=("", 9, "bold")).grid(
                row=i, column=1, sticky="w", padx=(10, 0), pady=2)

        btns = ttk.Frame(self)
        btns.pack(fill="x", padx=16, pady=14)
        ttk.Button(btns, text="✓ Accept", command=self._accept).pack(side="left")
        ttk.Button(btns, text="✗ Decline", command=self._decline).pack(side="right")
        self.protocol("WM_DELETE_WINDOW", self._decline)
        self.bind("<Return>", lambda e: self._accept())
        self.bind("<Escape>", lambda e: self._decline())

    def _accept(self):
        self._row.apply_pending()
        self.destroy()

    def _decline(self):
        self._row.discard_pending()
        self.destroy()


# ---------------------------------------------------------------------------
# Confirm assigning a detected button to an in-game action (with conflict warn)
# ---------------------------------------------------------------------------
class ActionAssignDialog(tk.Toplevel):
    def __init__(self, parent, action_display, pressed_label, conflict_display,
                 on_accept):
        super().__init__(parent)
        self._on_accept = on_accept
        self.title("Assign keybind")
        self.configure(bg=theme.PALETTE["bg"])
        self.resizable(False, False)
        self.grab_set()
        p = theme.PALETTE

        ttk.Label(self, text="Assign this keybind?", font=("", 12, "bold"),
                  foreground=p["accent"]).pack(anchor="w", padx=16, pady=(14, 6))
        info = ttk.Frame(self)
        info.pack(fill="x", padx=16)
        for i, (k, v) in enumerate([("Action:", action_display),
                                    ("You pressed:", pressed_label)]):
            ttk.Label(info, text=k, foreground=p["subtext"]).grid(
                row=i, column=0, sticky="w", pady=2)
            ttk.Label(info, text=v, font=("", 9, "bold")).grid(
                row=i, column=1, sticky="w", padx=(10, 0), pady=2)
        if conflict_display:
            ttk.Label(self, text=f"⚠ That button is already used for:  {conflict_display}\n"
                      "Accepting will move it to this action.",
                      foreground=p["danger"], justify="left",
                      wraplength=360).pack(anchor="w", padx=16, pady=(8, 0))

        btns = ttk.Frame(self)
        btns.pack(fill="x", padx=16, pady=14)
        ttk.Button(btns, text="✓ Accept", command=self._accept).pack(side="left")
        ttk.Button(btns, text="✗ Decline", command=self.destroy).pack(side="right")
        self.bind("<Return>", lambda e: self._accept())
        self.bind("<Escape>", lambda e: self.destroy())

    def _accept(self):
        try:
            self._on_accept()
        finally:
            self.destroy()


# ---------------------------------------------------------------------------
# Small picker for a hat's in-game action (keeps the row's name a bold label)
# ---------------------------------------------------------------------------
class ActionPickerDialog(tk.Toplevel):
    def __init__(self, parent, current, choices, on_pick):
        super().__init__(parent)
        self._on_pick = on_pick
        self.title("Pick action")
        self.configure(bg=theme.PALETTE["bg"])
        self.resizable(False, False)
        self.grab_set()
        ttk.Label(self, text="In-game action for this hat direction:",
                  foreground=theme.PALETTE["subtext"]).pack(
                      anchor="w", padx=16, pady=(14, 4))
        self.var = tk.StringVar(value=current or NONE_ACTION)
        self.cb = ttk.Combobox(self, textvariable=self.var, values=choices,
                               state="readonly", width=34)
        self.cb.pack(fill="x", padx=16)
        btns = ttk.Frame(self)
        btns.pack(fill="x", padx=16, pady=14)
        ttk.Button(btns, text="✓ OK", command=self._ok).pack(side="left")
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="right")
        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self.destroy())

    def _ok(self):
        try:
            self._on_pick(self.var.get())
        finally:
            self.destroy()


# ---------------------------------------------------------------------------
# Click a keybind -> bind a new control here, or unbind this one
# ---------------------------------------------------------------------------
class RebindDialog(tk.Toplevel):
    """Opened by clicking a row's keybind. Listens for a button press (action
    rows) or an axis move (axis rows) to rebind, and offers an Unbind button to
    clear just this keybind."""

    def __init__(self, app: "App", editor, row):
        super().__init__(app)
        self.app = app
        self.editor = editor
        self.row = row
        self.transient(app)        # keep it over the main window, centred there
        self.is_axis = isinstance(row, AxisRow)
        # _pending is a tagged tuple: ("button"/"hatbtn", bi, num, meta, conflict)
        # for action rows; ("axis"/"axishat", token) for axis rows.
        self._pending = None
        self._baseline = None
        self._after = None

        name = row._func_name() if self.is_axis else row.display
        self.title("Edit keybind")
        self.configure(bg=theme.PALETTE["bg"])
        self.resizable(False, False)
        self.grab_set()
        p = theme.PALETTE

        ttk.Label(self, text=name, font=("", 12, "bold"),
                  foreground=p["accent"]).pack(anchor="w", padx=16, pady=(14, 2))
        ttk.Label(self, text=f"Currently: {row.current_binding_text()}",
                  foreground=p["subtext"]).pack(anchor="w", padx=16)
        # Hats (POV) can be bound here too — in either the axis or button sections.
        prompt = ("Move an axis or a hat on either stick to bind it here"
                  if self.is_axis else
                  "Press a button or move a hat on either stick to bind it here")
        self.info = ttk.Label(self, text=prompt + ":", justify="left",
                              wraplength=380)
        self.info.pack(anchor="w", padx=16, pady=(10, 0))

        btns = ttk.Frame(self)
        btns.pack(fill="x", padx=16, pady=14)
        self.btn_bind = ttk.Button(btns, text="✓ Bind", command=self._commit,
                                   state="disabled")
        self.btn_bind.pack(side="left")
        self.btn_unbind = ttk.Button(btns, text="🗑 Unbind", command=self._unbind)
        self.btn_unbind.pack(side="left", padx=8)
        if not row.is_bound():
            self.btn_unbind.config(state="disabled")
        ttk.Button(btns, text="Cancel", command=self._close).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda e: self._close())
        self.bind("<Return>", lambda e: self._commit())
        # Centre once the window is realised (geometry set pre-map won't stick).
        self.after_idle(self._center_over_app)
        self._tick()

    def _center_over_app(self):
        """Pop up centred over the main app window."""
        try:
            self.update_idletasks()
            pw, ph = self.app.winfo_width(), self.app.winfo_height()
            px, py = self.app.winfo_rootx(), self.app.winfo_rooty()
            w = self.winfo_width()
            w = w if w > 1 else self.winfo_reqwidth()
            h = self.winfo_height()
            h = h if h > 1 else self.winfo_reqheight()
            x = px + max(0, (pw - w) // 2)
            y = py + max(0, (ph - h) // 3)   # a touch above dead-centre
            self.geometry(f"+{x}+{y}")
        except Exception:
            pass

    # -- listen for the new control -------------------------------------
    def _poll(self):
        """Read live joystick state directly so detection doesn't depend on the
        main loop's latest_poll updating while this modal dialog is up."""
        dm = getattr(self.app, "dm", None)
        try:
            if dm is not None and getattr(dm, "_initialized", False):
                poll = dm.poll()
                self.app.latest_poll = poll   # keep the rest of the UI fresh too
                return poll
        except Exception:
            pass
        return self.app.latest_poll or {}

    def _tick(self):
        try:
            poll = self._poll()
            self._tick_axis(poll) if self.is_axis else self._tick_button(poll)
        except Exception:
            pass
        self._after = self.after(POLL_MS, self._tick)

    def _tick_button(self, poll):
        # Detect a newly-pressed button OR a newly-deflected hat on ANY stick.
        # Per-device baseline so a device first seen after open still registers.
        if self._baseline is None:
            self._baseline = {}
        for d, s in poll.items():
            if d not in self._baseline:
                self._baseline[d] = (list(s.buttons), [tuple(h) for h in s.hats])
                continue
            bbase, hbase = self._baseline[d]
            for i in range(min(len(s.buttons), len(bbase))):
                if s.buttons[i] and not bbase[i]:
                    self._on_press(d, i + 1, is_hat=False)
                    return
            for i in range(min(len(s.hats), len(hbase))):
                cur = tuple(s.hats[i])
                if cur != hbase[i] and cur != (0, 0):
                    self._on_press(d, i + 1, is_hat=True)
                    return

    def _on_press(self, dev, num, is_hat):
        bi = self.editor._block_for_device(dev)
        if bi is None:
            # Fall back: match the pressed device's VID/PID to a stick block.
            st = (self.app.latest_poll or {}).get(dev)
            if st is not None:
                bi = next((i for i, m in enumerate(self.editor.blocks)
                           if m.get("vid") == st.vid and m.get("pid") == st.pid
                           and m.get("vid")), None)
        if bi is None:
            self.info.config(
                text="That stick isn't assigned to a device yet — pick it in the "
                     "Sticks panel at the top, then try again.")
            self._baseline = None
            return
        m = self.editor.blocks[bi]
        if is_hat:
            pressed = f"{m['label']} · {C.in_hat_label(f'GenericUSBController_Hat{num}')}"
        else:
            pressed = f"{m['label']} · {C.in_button_label(f'GenericUSBController_Button{num}')}"
        conflict = next((r for r in self.editor.button_rows
                         if r is not self.row and r.assigned_block == bi
                         and r.assigned_num == num
                         and bool(r.assigned_is_hat) == is_hat), None)
        self._pending = ("hatbtn" if is_hat else "button", bi, num, m, conflict)
        msg = f"Bind to:  {pressed}"
        if conflict:
            msg += (f"\n⚠ Currently used for '{conflict.display}'. "
                    "Binding here unbinds it there.")
        self.info.config(text=msg)
        self.btn_bind.config(state="normal")
        self._baseline = None      # let another press change the choice

    def _tick_axis(self, poll):
        # Move an axis (or a hat) on either stick to bind it to this function.
        m = self.editor.blocks[self.row.block_id]
        if self._baseline is None:
            self._baseline = {}
        for d, s in poll.items():
            if d not in self._baseline:
                self._baseline[d] = (list(s.axes), [tuple(h) for h in s.hats])
                continue
            abase, hbase = self._baseline[d]
            if len(abase) == len(s.axes) and s.axes:
                deltas = [abs(s.axes[i] - abase[i]) for i in range(len(s.axes))]
                best = max(range(len(deltas)), key=lambda i: deltas[i])
                if deltas[best] >= DETECT_AXIS_THRESHOLD:
                    token = C.default_in_axis_for_index(best)
                    self._pending = ("axis", token)
                    self.info.config(text=f"Bind to:  {m['label']} · {token}")
                    self.btn_bind.config(state="normal")
                    return
            for i in range(min(len(s.hats), len(hbase))):   # a hat can drive an axis
                cur = tuple(s.hats[i])
                if cur != hbase[i] and cur != (0, 0):
                    token = f"GenericUSBController_Hat{i + 1}"
                    self._pending = ("axishat", token)
                    self.info.config(
                        text=f"Bind to:  {m['label']} · {C.in_hat_label(token)}")
                    self.btn_bind.config(state="normal")
                    return

    # -- actions ---------------------------------------------------------
    def _commit(self):
        if self._pending is None:
            return
        kind = self._pending[0]
        if kind in ("axis", "axishat"):
            self.row._set_in(self._pending[1])
        elif kind == "button":
            _, bi, num, m, conflict = self._pending
            self.editor._apply_action(self.row, bi, num, m, conflict)
        elif kind == "hatbtn":
            _, bi, num, m, conflict = self._pending
            self.editor._apply_action_hat(self.row, bi, num, m, conflict)
        self._close()

    def _unbind(self):
        self.row.unbind() if self.is_axis else self.row.clear()
        self.editor._relayout()
        self._close()

    def _close(self):
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except Exception:
                pass
            self._after = None
        try:
            self.grab_release()
        except Exception:
            pass
        self.destroy()


# ---------------------------------------------------------------------------
# Device controls breakdown popup (lists every control on the selected stick)
# ---------------------------------------------------------------------------
class DeviceControlsDialog(tk.Toplevel):
    def __init__(self, parent: "App", state: DeviceState):
        super().__init__(parent)
        self.app = parent
        self._dev_index = state.index
        self._alive = True
        self.title("Controls on this device")
        self.configure(bg=theme.PALETTE["bg"])
        self.grab_set()
        p = theme.PALETTE

        ttk.Label(self, text=state.name, font=("", 12, "bold"),
                  foreground=p["accent"]).pack(anchor="w", padx=14, pady=(12, 0))
        ttk.Label(self, text=f"{state.vid_hex}/{state.pid_hex}  ·  "
                  f"{state.num_axes} axes · {state.num_buttons} buttons · "
                  f"{state.num_hats} hats", foreground=p["subtext"],
                  font=("", 8)).pack(anchor="w", padx=14)

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=12, pady=8)

        # --- left: visual of the stick with the buttons marked --------------
        left = ttk.Frame(body)
        left.pack(side="left", fill="y", padx=(0, 12))
        toprow = ttk.Frame(left)
        toprow.pack(fill="x")
        ttk.Label(toprow, text="Grip:").pack(side="left")
        self.layout_var = tk.StringVar(value=parent._layout_for(state))
        cb = ttk.Combobox(toprow, textvariable=self.layout_var, width=10,
                          values=stick_view.LAYOUT_NAMES, state="readonly")
        cb.pack(side="left", padx=4)
        cb.bind("<<ComboboxSelected>>",
                lambda e: self.diagram.set_layout(self.layout_var.get()))
        self.diagram = stick_view.StickVisual(left, layout=self.layout_var.get(),
                                              name_mode="vkb")
        self.diagram.pack()
        self.diagram.set_device(state)

        # --- right: full text breakdown of every control --------------------
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)
        txt = tk.Text(right, width=42, height=22, bg=p["field"], fg=p["text"],
                      relief="flat", highlightthickness=0, padx=10, pady=8,
                      wrap="none", font=("Consolas", 9))
        vsb = ttk.Scrollbar(right, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)

        txt.tag_configure("h", foreground=p["accent"], font=("", 9, "bold"))
        txt.insert("end", "AXES\n", "h")
        for a in range(state.num_axes):
            txt.insert("end", f"  axis {a:>2}   {C.default_in_axis_for_index(a)}\n")
        txt.insert("end", "\nBUTTONS\n", "h")
        for n in range(1, max(state.num_buttons, 0) + 1):
            txt.insert("end", f"  {C.in_button_label(f'GenericUSBController_Button{n}')}\n")
        if state.num_hats:
            txt.insert("end", "\nHATS / POV\n", "h")
            for n in range(1, state.num_hats + 1):
                txt.insert("end", f"  {C.in_hat_label(f'GenericUSBController_Hat{n}')}\n")
        txt.insert("end", "\nPress a control on the stick — its marker on the\n"
                          "left lights up so you can see which is which.\n")
        txt.configure(state="disabled")

        ttk.Button(self, text="Close", command=self._close).pack(
            side="bottom", pady=(0, 10))
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._tick()

    def _tick(self):
        """Live-highlight the diagram so pressing a control shows which it is."""
        if not self._alive:
            return
        st = self.app.latest_poll.get(self._dev_index)
        self.diagram.update_live(st)
        self.after(POLL_MS, self._tick)

    def _close(self):
        self._alive = False
        self.destroy()


# ---------------------------------------------------------------------------
# Keybind help popup (text breakdown + "watch gameplay" link)
# ---------------------------------------------------------------------------
class ActionHelpDialog(tk.Toplevel):
    def __init__(self, parent: "App", friendly: str, action_id: str, description: str):
        super().__init__(parent)
        self.title("Keybind info")
        self.configure(bg=theme.PALETTE["bg"])
        self.resizable(False, False)
        self.grab_set()
        self._action_id = action_id

        pad = {"padx": 16}
        ttk.Label(self, text=friendly, font=("", 13, "bold"),
                  foreground=theme.PALETTE["accent"]).pack(anchor="w", pady=(14, 0), **pad)
        ttk.Label(self, text=f"in-game action: {action_id}",
                  foreground=theme.PALETTE["subtext"], font=("", 8)).pack(
                      anchor="w", **pad)
        ttk.Separator(self, orient="horizontal").pack(fill="x", pady=8, **pad)
        ttk.Label(self, text=description or "No description available for this action yet.",
                  wraplength=380, justify="left").pack(anchor="w", **pad)

        btns = ttk.Frame(self)
        btns.pack(fill="x", padx=16, pady=14)
        ttk.Button(btns, text="▶ Watch gameplay (opens browser)",
                   command=self._watch).pack(side="left")
        ttk.Button(btns, text="Close", command=self.destroy).pack(side="right")

    def _watch(self):
        try:
            webbrowser.open(gamebindings.clip_search_url(self._action_id))
        except Exception as exc:
            messagebox.showerror("Couldn't open browser", str(exc), parent=self)


# ---------------------------------------------------------------------------
# Preset dialog
# ---------------------------------------------------------------------------
class PresetDialog(tk.Toplevel):
    def __init__(self, parent: App, states: List[DeviceState], on_ok):
        super().__init__(parent)
        self.title("Build HOSAS preset")
        self.configure(bg=theme.PALETTE["bg"])
        self.on_ok = on_ok
        self.resizable(False, False)
        self.grab_set()

        labels = [f"[{s.index}] {s.name} ({s.vid_hex}/{s.pid_hex})" for s in states]
        self._states = states
        self._labels = labels

        ttk.Label(self, text="Right stick → Joystick (torso aim):").grid(
            row=0, column=0, sticky="w", padx=10, pady=(12, 4))
        self.joy_var = tk.StringVar(value=labels[0])
        ttk.Combobox(self, textvariable=self.joy_var, values=labels, width=46,
                     state="readonly").grid(row=0, column=1, padx=10, pady=(12, 4))

        ttk.Label(self, text="Left stick → Throttle (movement):").grid(
            row=1, column=0, sticky="w", padx=10, pady=4)
        self.thr_var = tk.StringVar(value=labels[1] if len(labels) > 1 else "(none)")
        ttk.Combobox(self, textvariable=self.thr_var,
                     values=labels + ["(none)"], width=46,
                     state="readonly").grid(row=1, column=1, padx=10, pady=4)

        note = ("Tip: 'wiggle to identify' in the main window to confirm which\n"
                "physical stick is which before choosing.")
        ttk.Label(self, text=note, foreground=theme.PALETTE["subtext"]).grid(
            row=2, column=0, columnspan=2, sticky="w", padx=10, pady=(4, 8))

        btns = ttk.Frame(self)
        btns.grid(row=3, column=0, columnspan=2, pady=10)
        ttk.Button(btns, text="Build", command=self._ok).pack(side="left", padx=6)
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="left", padx=6)

    def _index_of(self, label: str) -> Optional[int]:
        if label == "(none)" or label not in self._labels:
            return None
        return self._states[self._labels.index(label)].index

    def _ok(self):
        joy = self._index_of(self.joy_var.get())
        thr = self._index_of(self.thr_var.get())
        if joy is None:
            messagebox.showinfo("Pick a stick", "Choose a Joystick device.")
            return
        if joy == thr:
            messagebox.showinfo("Same device",
                                "Joystick and Throttle can't be the same device.")
            return
        self.destroy()
        self.on_ok(joy, thr)


# ---------------------------------------------------------------------------
# Calibration wizard
# ---------------------------------------------------------------------------
CALIB_THRESHOLD = 0.30  # min peak deflection to accept an axis capture


class CalibrationWizard(tk.Toplevel):
    """Guided axis calibration: for each virtual OutAxis slot, ask the user to
    move the physical control they want, watch which axis actually moves the
    most, and record it. Removes the 'which physical axis index is this?' guess.

    Buttons and hats are filled in 1:1 (like the HOSAS preset); the wizard
    focuses on axes, which are the genuinely confusing part.
    """

    def __init__(self, parent: App, states: List[DeviceState], on_ok):
        super().__init__(parent)
        self.app = parent
        self.on_ok = on_ok
        self.title("Axis calibration wizard")
        self.configure(bg=theme.PALETTE["bg"])
        self.resizable(False, False)
        self.grab_set()

        self._states = states
        self._labels = [f"[{s.index}] {s.name} ({s.vid_hex}/{s.pid_hex})" for s in states]

        # captured: out-axis slot -> detected physical axis index
        self.assignments: Dict[int, Optional[int]] = {}
        self.step = 0
        self.num_slots = 0
        self.baseline: List[float] = []
        self.peak: List[float] = []

        # --- setup row --------------------------------------------------
        top = ttk.Frame(self)
        top.pack(fill="x", padx=12, pady=(12, 4))
        ttk.Label(top, text="Device:").grid(row=0, column=0, sticky="w")
        self.dev_var = tk.StringVar(value=self._labels[0])
        cb_dev = ttk.Combobox(top, textvariable=self.dev_var, values=self._labels,
                              width=44, state="readonly")
        cb_dev.grid(row=0, column=1, sticky="w", padx=6)
        cb_dev.bind("<<ComboboxSelected>>", lambda e: self._reset_capture())

        ttk.Label(top, text="Send to:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.target_var = tk.StringVar(value=C.TARGET_JOYSTICK)
        ttk.Combobox(top, textvariable=self.target_var, values=C.TARGETS,
                     width=20, state="readonly").grid(
                         row=1, column=1, sticky="w", padx=6, pady=(6, 0))

        # --- instruction + live readout ---------------------------------
        self.instr = ttk.Label(self, text="", font=("", 10, "bold"),
                               wraplength=460, justify="left")
        self.instr.pack(anchor="w", padx=12, pady=(10, 4))

        self.detected_lbl = ttk.Label(self, text="", foreground=theme.PALETTE["ok"],
                                      font=("", 9, "bold"))
        self.detected_lbl.pack(anchor="w", padx=12)

        self.live_lbl = ttk.Label(self, text="", font=("Consolas", 9), justify="left")
        self.live_lbl.pack(anchor="w", padx=12, pady=(6, 4))

        self.progress_lbl = ttk.Label(self, text="", foreground=theme.PALETTE["subtext"])
        self.progress_lbl.pack(anchor="w", padx=12)

        # --- buttons ----------------------------------------------------
        btns = ttk.Frame(self)
        btns.pack(fill="x", padx=12, pady=12)
        self.btn_capture = ttk.Button(btns, text="Capture", command=self._capture)
        self.btn_capture.pack(side="left")
        ttk.Button(btns, text="Skip axis", command=self._skip).pack(side="left", padx=6)
        self.btn_finish = ttk.Button(btns, text="Finish", command=self._finish)
        self.btn_finish.pack(side="right")
        ttk.Button(btns, text="Cancel", command=self._cancel).pack(side="right", padx=6)

        self._alive = True
        self._reset_capture()
        self._tick()

    # -- helpers ---------------------------------------------------------
    def _current_device(self) -> Optional[DeviceState]:
        label = self.dev_var.get()
        if label not in self._labels:
            return None
        return self._states[self._labels.index(label)]

    def _reset_capture(self):
        dev = self._current_device()
        self.assignments.clear()
        self.step = 0
        self.num_slots = min(dev.num_axes, presets.MAX_OUT_AXES) if dev else 0
        self.baseline = []
        self.peak = []
        self.detected_lbl.config(text="")
        self._begin_step()

    def _begin_step(self):
        self.detected_lbl.config(text="")
        live = self.app.latest_poll.get(self._dev_index()) if self._dev_index() is not None else None
        axes = live.axes if live else []
        self.baseline = list(axes)
        self.peak = [0.0] * len(axes)
        self._update_instr()

    def _dev_index(self) -> Optional[int]:
        dev = self._current_device()
        return dev.index if dev else None

    def _update_instr(self):
        if self.step >= self.num_slots:
            self.instr.config(
                text="All axis slots done. Click Finish to apply, or Skip/Capture "
                     "to revisit. You can fine-tune everything afterwards.")
            self.progress_lbl.config(text=f"{len(self._assigned())}/{self.num_slots} axes captured")
            return
        target = self.target_var.get()
        out_axis = C.preset_axis_order(target)[self.step]
        self.instr.config(
            text=f"Step {self.step + 1} of {self.num_slots}: move the control you want "
                 f"for  {C.axis_label(out_axis)}  to full deflection, then Capture.")
        self.progress_lbl.config(text=f"{len(self._assigned())}/{self.num_slots} axes captured")

    def _assigned(self) -> Dict[int, int]:
        return {k: v for k, v in self.assignments.items() if v is not None}

    # -- live tick -------------------------------------------------------
    def _tick(self):
        if not self._alive:
            return
        live = self.app.latest_poll.get(self._dev_index()) if self._dev_index() is not None else None
        if live and live.axes:
            if len(self.baseline) != len(live.axes):
                self.baseline = list(live.axes)
                self.peak = [0.0] * len(live.axes)
            lines = []
            for i, v in enumerate(live.axes):
                delta = abs(v - (self.baseline[i] if i < len(self.baseline) else 0.0))
                if i < len(self.peak):
                    self.peak[i] = max(self.peak[i], delta)
                mark = " *moved*" if i < len(self.peak) and self.peak[i] >= CALIB_THRESHOLD else ""
                lines.append(f"axis {i:>2} {_bar(v)} {v:+.2f}  Δpeak {self.peak[i] if i < len(self.peak) else 0:.2f}{mark}")
            self.live_lbl.config(text="\n".join(lines))
        else:
            self.live_lbl.config(text="(no live data — move the stick; Refresh devices "
                                      "in the main window if blank)")
        self.after(POLL_MS, self._tick)

    # -- actions ---------------------------------------------------------
    def _capture(self):
        if self.step >= self.num_slots:
            return
        if not self.peak:
            return
        best = max(range(len(self.peak)), key=lambda i: self.peak[i])
        if self.peak[best] < CALIB_THRESHOLD:
            messagebox.showinfo(
                "Move it further",
                f"No axis moved more than {CALIB_THRESHOLD:.0%}. Move the control "
                "to full deflection and try Capture again.", parent=self)
            return
        # Avoid assigning the same physical axis to two slots.
        for slot, idx in self.assignments.items():
            if idx == best and slot != self.step:
                if not messagebox.askyesno(
                    "Axis already used",
                    f"Physical axis {best} is already mapped to "
                    f"{C.preset_axis_order(self.target_var.get())[slot]}. Use it here too?",
                    parent=self):
                    return
        self.assignments[self.step] = best
        in_axis = C.default_in_axis_for_index(best)
        self.detected_lbl.config(
            text=f"✓ captured physical axis {best}  →  {in_axis}")
        self.step += 1
        self._begin_step()

    def _skip(self):
        if self.step >= self.num_slots:
            return
        self.assignments[self.step] = None
        self.step += 1
        self._begin_step()

    def _finish(self):
        dev = self._current_device()
        if dev is None:
            messagebox.showinfo("Pick a device", "Choose a device first.", parent=self)
            return
        assigned = self._assigned()
        if not assigned:
            messagebox.showinfo("Nothing captured",
                                "Capture at least one axis before finishing.",
                                parent=self)
            return
        target = self.target_var.get()
        # Start from the preset (gives buttons + hats + sensible defaults),
        # then overwrite the axes with the calibrated assignments.
        block = presets.build_block(dev, target)
        out_axes = C.preset_axis_order(target)
        axes: List[AxisBinding] = []
        for slot in sorted(assigned):
            phys = assigned[slot]
            in_axis = C.default_in_axis_for_index(phys)
            # Centred, non-inverted (centre = stop, forward = forward). Tick
            # Invert on the row if a control runs the wrong way.
            axes.append(AxisBinding(
                in_axis=in_axis,
                out_axis=out_axes[slot],
                invert=False,
                offset=-0.5,
                deadzone_min=-presets.DEFAULT_DEADZONE,
                deadzone_max=presets.DEFAULT_DEADZONE,
                map_to_deadzone=False,
            ))
        block.axes = axes
        self._alive = False
        self.destroy()
        self.on_ok(block)

    def _cancel(self):
        self._alive = False
        self.destroy()


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _num(value: float) -> str:
    if value == 0:
        value = 0.0
    s = f"{value:.6f}".rstrip("0")
    if s.endswith("."):
        s += "0"
    return s


def _to_float(text: str, default: float) -> float:
    try:
        return float(text)
    except (ValueError, TypeError):
        return default


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
