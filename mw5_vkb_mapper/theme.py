"""Dark theme for the app.

Tk's native ttk themes (vista/xpnative) ignore most colour options, so we
switch to the fully restyleable ``clam`` theme and configure every widget
class we use. ``PALETTE`` is exposed so plain ``tk`` widgets (canvases, the
collision banner) can match.
"""

from __future__ import annotations

from tkinter import ttk

# Dark palette (VKB blue accent).
PALETTE = {
    "bg": "#1e1f22",        # window / notebook gutter
    "surface": "#2b2d31",   # panels, frames, labels
    "surface2": "#33363c",  # buttons, tabs, headings
    "field": "#1b1c1f",     # entries, combobox fields, tree rows
    "text": "#e6e6e6",
    "subtext": "#9aa0a6",
    "border": "#3a3d44",
    "accent": "#4978bc",    # VKB blue
    "accent_text": "#ffffff",
    "ok": "#3fb950",
    "danger": "#f85149",
}


def apply(root) -> dict:
    """Apply the dark theme to ``root`` and return the palette."""
    p = PALETTE
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass

    root.configure(bg=p["bg"])
    # Popup listboxes (combobox dropdowns) are classic tk widgets.
    root.option_add("*TCombobox*Listbox.background", p["field"])
    root.option_add("*TCombobox*Listbox.foreground", p["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", p["accent"])
    root.option_add("*TCombobox*Listbox.selectForeground", p["accent_text"])

    style.configure(".", background=p["surface"], foreground=p["text"],
                    fieldbackground=p["field"], bordercolor=p["border"],
                    lightcolor=p["surface"], darkcolor=p["surface"],
                    troughcolor=p["bg"], focuscolor=p["accent"],
                    insertcolor=p["text"], arrowcolor=p["text"])

    style.configure("TFrame", background=p["surface"])
    style.configure("TLabel", background=p["surface"], foreground=p["text"])
    style.configure("TLabelframe", background=p["surface"], bordercolor=p["border"])
    style.configure("TLabelframe.Label", background=p["surface"],
                    foreground=p["subtext"])

    style.configure("TButton", background=p["surface2"], foreground=p["text"],
                    bordercolor=p["border"], padding=(8, 3))
    style.map("TButton",
              background=[("pressed", p["accent"]), ("active", p["accent"])],
              foreground=[("pressed", p["accent_text"]),
                          ("active", p["accent_text"])])

    style.configure("TCheckbutton", background=p["surface"], foreground=p["text"])
    style.map("TCheckbutton", background=[("active", p["surface"])],
              indicatorcolor=[("selected", p["accent"])])

    style.configure("TEntry", fieldbackground=p["field"], foreground=p["text"],
                    bordercolor=p["border"], insertcolor=p["text"])

    style.configure("TCombobox", fieldbackground=p["field"], foreground=p["text"],
                    background=p["surface2"], bordercolor=p["border"],
                    arrowcolor=p["text"])
    style.map("TCombobox",
              fieldbackground=[("readonly", p["field"])],
              foreground=[("readonly", p["text"])],
              background=[("readonly", p["surface2"])])

    style.configure("Treeview", background=p["field"], fieldbackground=p["field"],
                    foreground=p["text"], bordercolor=p["border"])
    style.map("Treeview", background=[("selected", p["accent"])],
              foreground=[("selected", p["accent_text"])])
    style.configure("Treeview.Heading", background=p["surface2"],
                    foreground=p["subtext"], bordercolor=p["border"])
    style.map("Treeview.Heading", background=[("active", p["surface2"])])

    style.configure("TNotebook", background=p["bg"], bordercolor=p["border"])
    style.configure("TNotebook.Tab", background=p["surface2"],
                    foreground=p["subtext"], bordercolor=p["border"],
                    padding=(10, 4))
    style.map("TNotebook.Tab",
              background=[("selected", p["surface"])],
              foreground=[("selected", p["text"])])

    style.configure("Horizontal.TScale", background=p["surface"],
                    troughcolor=p["field"], bordercolor=p["border"],
                    lightcolor=p["accent"], darkcolor=p["accent"])

    style.configure("TPanedwindow", background=p["bg"])
    style.configure("TSeparator", background=p["border"])
    style.configure("TScrollbar", background=p["surface2"],
                    troughcolor=p["bg"], bordercolor=p["border"],
                    arrowcolor=p["text"])

    return p
