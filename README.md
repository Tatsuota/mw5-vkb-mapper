# MW5 VKB HOSAS Mapper

*Built with [Claude Code](https://claude.com/claude-code).*

![MW5 VKB HOSAS Mapper screenshot](docs/screenshot.png)

## Download

Grab the latest Windows build from the **[Releases page](../../releases/latest)**:

- **`MW5-VKB-Mapper.exe`** — standalone, no Python required. Double-click to run.

See **Running** below for source-based options.

---

A Windows desktop app for setting up a **VKB Gladiator EVO HOSAS** (Hands-On-Stick-And-Stick,
i.e. two joysticks) in **MechWarrior 5: Mercenaries**.

MechWarrior 5 doesn't bind joysticks through its options menu directly — it reads a text file
called **`HOTASMappings.Remap`**. This app reads your two physical VKB sticks, lets you map their
axes and buttons with live feedback, and writes a correctly-formatted `HOTASMappings.Remap` for you
(with automatic backups).

---

## How MW5 joystick binding actually works (important)

MW5 has a **two-stage** input system, and this app handles stage 1:

1. **`HOTASMappings.Remap`** (this app) maps each *physical* device input to one of two
   *virtual* devices the game understands:
   - **`Joystick_*`** — virtual device #1
   - **`Throttle_*`** — virtual device #2
2. **In-game controls menu** — you then bind those virtual axes/buttons (e.g. `Joystick Axis 1`)
   to actual game actions (Throttle, Turn, Torso Yaw, Torso Pitch, fire groups, etc.).

So for a HOSAS you route **one stick → `Joystick_*`** and the **other stick → `Throttle_*`**, save
the file, then assign them to `'Mech controls inside MechWarrior 5.

---

## The HOSAS gotcha: two identical sticks

MW5 matches bindings by **VID/PID** (USB Vendor + Product ID). Two identical VKB Gladiators ship
with the **same VID/PID**, so the game *cannot tell them apart*.

**Fix (VKB-specific):** VKB lets you change a stick's Product ID in firmware.
1. Open **VKBDevCfg** (VKB's configuration tool).
2. Select **one** of the two sticks.
3. Change its **Product ID / device number** so it differs from the other stick.
4. Reconnect, and click **Refresh devices** in this app.

This app shows a red warning banner whenever it detects two controllers sharing a VID/PID.

---

## Requirements

- Windows 10/11
- Python 3.10+ (with Tkinter, which is included in the standard python.org installer)
- `pygame` and `Pillow` (installed automatically by `scripts\run.bat` from `scripts\requirements.txt`)

## Running

**Standalone app (recommended):** double-click **`scripts\build_exe.bat`** once (or run
`python scripts\build.py`) to produce **`MW5-VKB-Mapper.exe`** — a single windowed executable
(with its own icon) you can run on its own, with **no console window and no `run.bat`**. Build it
once, then just run the `.exe`.

**Install as an app:** double-click the top-level **`Install MW5 VKB Mapper.bat`** to copy the
built exe into a per-user install directory (`%LOCALAPPDATA%\Programs\MW5 VKB Mapper`, no admin
rights needed) and create **Desktop** and **Start Menu** shortcuts named "MW5 VKB Mapper" — no
Python required on the target machine afterward. Run `scripts\build_exe.bat` first if
`MW5-VKB-Mapper.exe` doesn't exist yet. A matching "Uninstall MW5 VKB Mapper" Start Menu entry
removes the install directory and shortcuts.

**From source:** double-click **`scripts\run.bat`**. On first run it creates a local virtual
environment and installs dependencies, then launches the app (a console window stays open).

**Manual:**
```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r scripts\requirements.txt
.venv\Scripts\python -m mw5_vkb_mapper
```

## Using the app

1. Connect both VKB sticks. Click **↻ Refresh devices**. Both should appear in the left panel
   (no red banner — see the HOSAS gotcha above if there is one).
2. Select a device and **wiggle each axis / press each button** — the live panel shows you exactly
   which physical axis index and button number moves, so you know what you're mapping. Each button
   row is labelled with its **VKB control name** (Trigger, A1 Red Button, Coolie Hat…) instead of a
   generic number, with an **ⓘ** info icon on the left for a description (see below). These names are
   the standard VKB Gladiator EVO grip defaults — confirm with the live dot and adjust if your grip
   differs.
3. Click **HOSAS preset…** and choose which stick is **Joystick** (torso aim) and which is
   **Throttle** (movement). This auto-builds a sensible two-stick mapping — axes, buttons,
   **and hats**.
   - Or click **Calibrate…** for a guided, no-guesswork setup (see below).
4. There's **one combined editor for both sticks** (no per-stick tabs). At the top, the **Sticks**
   panel binds each block to a physical device (each shows its `R`/`L` tag and whether it feeds
   `Joystick_*` or `Throttle_*`). Below is a single list where every row reads **in-game action /
   function first, then the HOSAS control it's assigned from**, tagged with the stick:

   ```
   [🎯] [R] Fire Weapon Group 1   ←   B1 · Trigger (1st stage)   Joystick_Button1  [ⓘ] [✕]
   [🎯] [R] Torso Yaw (Axis2)     ←   HOTAS_XAxis   [Invert] [Off] [DZ] …          [✕]
   [🎯] [L] Throttle (Axis1)      ←   HOTAS_YAxis   [Invert] …                      [✕]
   ```

   **Buttons are action-first.** The list is a fixed, **keybinding-ordered** set of in-game actions
   (weapons → movement → 'Mech systems → targeting → view → lance). The **action name is a locked
   label** (no dropdown), and the **keybind on the right is empty until you set it**:
   - **Click the keybind** to open a small popup: **press a button (or move a hat) on either stick to
     bind it here**, or click **🗑 Unbind** to clear just that keybind. It **warns if that button is
     already used** by another action. (There's no ✕ side-button and no 🎯 set button — binding and
     unbinding both live in the clickable keybind box.)
   - The assigned keybind shows the **stick (R / L)** and the named control, e.g. `R · B1 · Trigger`.
   - There's **no "what the game calls it" column** — the app handles the virtual mapping for you.
   - **ⓘ** shows what the action does in the cockpit — and just **hovering** the action name (or its
     keybind) pops the same in-game description as a tooltip, on every keybind row (buttons + hats),
     for both MW5 and MWO actions.

   The editor is split into two titled sections in order — **Axis** and **Buttons** — that share the
   same aligned columns (`ⓘ · name · live · keybind`) so the whole list flows evenly. There's **no 🎯
   set button**: you bind by **clicking the keybind** itself. That keybind is a **boxed, blacked-out
   cell with centred text** so it stands out and sits evenly between its neighbours. The small **live
   dot lights up** when you press/move the matching physical control, so you can see which keybind it's
   on. Over-long names are elided with `…` (full name on hover). **Hats (POV) have no section of their
   own** — bind a hat direction wherever you want it: move it on an **Axis** row to use it as that
   axis, or press it on a **Button** row to bind it to that in-game action (it's written as a hat
   binding). The list
   scrolls **vertically only — never a horizontal scrollbar** — and the window enforces a minimum
   width (and pins the splitter) so **every control, including the axis deadzone sliders, is always
   fully on screen** without sliding. Scrolling is smoothed and the live indicators pause briefly
   while you scroll so nothing tears.

   **Axes use the same layout as the buttons**: the in-game **function** is a fixed label on the left
   (Torso Yaw, Torso Pitch, Throttle…) with an **ⓘ** and **hover tooltip** explaining it; you set the
   physical axis by **clicking its keybind** then moving the stick. Each axis row has the **same little
   live light** as the buttons — it turns green when you move that axis, so you can tell which is which.
   **Invert** is kept, and the **deadzone is a slider** (centring offset is preserved from the preset).
   A **Filter** box narrows the list; **Add to:** picks which stick new axis rows go to.
5. Click **Save .Remap**. By default it writes to
   `%LOCALAPPDATA%\MW5Mercs\Saved\SavedHOTAS\HOTASMappings.Remap` and backs up any existing file.
6. Launch MW5 → Controls → bind the virtual `Joystick`/`Throttle` axes & buttons to game actions.

## Calibration wizard

Click **Calibrate…** to build (or update) a device's axis mapping by *moving the stick*
instead of guessing axis indices:

1. Pick the device and whether it sends to **Joystick** or **Throttle**.
2. For each virtual axis slot, the wizard asks you to push the control you want there to full
   deflection, then click **Capture**. It watches which physical axis actually moved the most
   and records it (so you never have to read raw axis numbers).
3. **Skip axis** leaves a slot unmapped; **Finish** applies the result, replacing any existing
   block for that device. Buttons and hats are filled in 1:1, and the usual throttle-Y
   inversion is applied automatically.

Calibration needs `pygame` (live input). Everything it produces is still fully editable
afterwards in the tab.

## Connecting to the game & auto-sync

The **Game** bar auto-detects installed MechWarrior titles and writes the HOTAS file straight
into the right folder — no manual path juggling:

- The dropdown lists each detected game with its status: **✓ connected**, **✓ found (no file yet)**,
  or **— not found**:
  - **MechWarrior 5: Mercenaries** → `%LOCALAPPDATA%\MW5Mercs\Saved\SavedHOTAS\`
  - **MechWarrior 5: Clans** → `%LOCALAPPDATA%\MW5Clans\Saved\SavedHOTAS\` *(same .Remap format)*
  - **Any other MechWarrior title** is **auto-detected** — any `%LOCALAPPDATA%\MW*` /
    `*MechWarrior*` folder with a `Saved` tree shows up on its own (with its own keybinds, action
    list read from that game, and a sensible default layout), so a future MW5 game just works.
  - **MechWarrior Online** is supported via its own **CryEngine** path. MWO stores binds in
    `…\Saved Games\MechWarrior Online\Profiles\<you>\actionmaps.xml` (a different file/format from the
    MW5 titles), and the app **connects to that folder and syncs straight into it** — the same
    workflow as the MW5 games:
    - **Full action list with in-game names.** When your `actionmaps.xml` exists, the list is read
      **straight from it** (exactly MWO's own commands, analog `joy_*` axes excluded). When it
      doesn't, a **curated MWO list** is shown using MWO's Controls-menu wording (Fire Weapon Group
      1–6, Toggle Chain Fire, Jump Jets, Override Shutdown, Target Under Reticle, Night Vision…).
    - **Bundled HOSAS layout.** MWO ships no HOSAS preset, so one is built in — applying the HOSAS
      preset pre-binds weapon groups and key commands across your two sticks (you can rebind freely).
    - **Auto-sync** (or Apply / Save) writes each bound action as a
      `<rebind device="joystick" input="jN_buttonM" index="1"/>` child (zero-based, e.g. stick 1
      button 3 → `j0_button2`) **surgically** — only those actions change, keyboard binds are kept, a
      timestamped `.bak` is made first, and MWO must be **closed** (it rewrites the file on exit).
      Requires the profile to exist (launch MWO once).
    - *Note:* MWO **axes** (throttle, torso yaw/pitch) use its analog `joy_*` actions — set those in
      MWO's in-game joystick options; this app syncs MWO **buttons**.
  - or **Custom path…** to point anywhere.
- **Switching games re-reads that game's own keybind terms.** MW5 (`FireWeaponGroup1`…) and MWO
  (`fire_weapon1`…) name commands differently, so changing the Game dropdown rebuilds the action
  list from the selected game; bindings carry over by name where the same action exists.
- Pick a game and the **File** box updates to that game's `HOTASMappings.Remap`. Hit **↻** to
  re-scan (e.g. after installing a game). The status light shows **● Connected** when the target
  folder exists, **○ Folder not found** otherwise.

Tick **Auto-sync to game** and the program writes your mapping to the connected folder
**automatically whenever you change it** (checked ~1.5 s, only when something actually changed),
so the in-game HOTAS bindings stay up to date without clicking Save. It backs up any existing
file once per session before the first overwrite, and skips writing while a tab still has no
device selected. Your game choice and the auto-sync toggle are remembered between launches
(`%LOCALAPPDATA%\mw5-vkb-mapper\settings.json`).

> You still bind the virtual `Joystick`/`Throttle` axes to game **actions** in MW5's controls
> menu (stage 2); auto-sync keeps stage 1 — the physical→virtual `HOTASMappings.Remap` — current.

## In-game button commands (stage 2, per game)

The `.Remap` only routes physical → virtual (`Joystick_*` / `Throttle_*`). What each virtual
input *does* in the cockpit lives in the game's **`GameUserSettings.ini`**. The editor lets you
**rebind every control to any in-game action, right in the program** — then **Apply button
commands →** writes your choices into the **connected game's** settings.

- The **"In-game action"** column on each button/hat row is an **editable dropdown** listing every
  action the connected game supports (read live from its settings, so Mercenaries and Clans each
  show their own). Pick whatever you want — **nothing is locked to a particular control**, and any
  two controls can share an action.
- Actions are shown with their **in-game control-menu names** ("Fire Weapon Group 1", "Target
  Nearest Enemy Under Reticle", "Jump Jets"…), not the raw internal ids, so they match what you
  see in MW5. (Curated in [`gamebindings.py`](mw5_vkb_mapper/gamebindings.py); unlisted ones are
  auto-spaced from the id.)
- **Hover** any keybind row (the action name or its assigned control) to get a tooltip with a **short
  breakdown of what that action does in the cockpit** — on every button and hat row, for MW5 *and* MWO
  actions. Or click the **ⓘ** icon (on the **left** of each row) for the same breakdown as a popup,
  plus a **▶ Watch gameplay** button that opens a clip of the move in your browser. (Embedded video
  isn't possible in the app, so the button links to real gameplay footage instead.)
- Axes, buttons and hats live in **one combined Controls list** per stick (not separate sections),
  with a **filter box** to narrow it and a **🎯 Detect** button per row to assign a control by
  moving/pressing it. The window opens at a **large size (sized to your screen, not maximized)** so
  the whole list is visible.
- A sensible HOSAS default is pre-selected for all 20 buttons per stick + hats (fire groups, jump
  jets, MASC, weapon select, zoom, targeting, center torso/legs, lance commands…) — change any of
  it. Set a control to **`(none)`** to leave it unbound.
- **Apply button commands →** writes exactly the map you built (only the Joystick action map is
  touched; the file is backed up; **close the game first** — it rewrites the file on exit).

- Each game has its **own command profile** ([`gamebindings.py`](mw5_vkb_mapper/gamebindings.py)) —
  Mercenaries and Clans expose different action names, and any action a game doesn't have is
  reported and skipped.
- Only the **Joystick** action map is rewritten; your keyboard/gamepad binds and everything else
  in the file are left untouched, and the file is **backed up** first.
- **Close the game before applying** — MW5 overwrites `GameUserSettings.ini` on exit.

Axes are handled by the `.Remap`: the game reads fixed virtual axes, so the OutAxis dropdown
shows each one's job — **`Joystick_Axis1` = Torso Pitch, `Axis2` = Torso Yaw, `Axis3` = Leg turn,
`Throttle_Axis1` = Throttle**. The HOSAS preset and calibration target these automatically.

## Stick diagram (Standard / OTA)

The left panel shows an **actual photo** of the selected stick with a marker over each
mapped control. Each marker is labelled to match the **in-game** name — `Btn N` / `Hat N`,
i.e. the `Button N` / `Hat N` MW5 shows you when binding. **Press a control and its marker
lights up green**, so you can confirm which physical input is which while you choose keybinds.

Use the **Layout (this stick)** dropdown to switch between:

- **Standard** — the VKB Gladiator NXT EVO flight grip.
- **OTA** — the Omni Throttle Adapter grip (when a stick is set up as a throttle).

The layout is **per stick** (the left and right sticks can use different grips) and is
**remembered between sessions** — selecting a device shows its own saved layout (OT devices
default to OTA). Click **▤ Controls list** for a popup that pairs a **visual of the stick** — the
photo with each control marked by its **VKB name** (Trig, Red, A2, POV…) — with the full text list
of every axis/button/hat. **Press a control and its marker lights up**, so you can see exactly
which physical button is which.

The photos live in [`mw5_vkb_mapper/assets/`](mw5_vkb_mapper/assets) (`standard.png`, `ota.png`),
are **background-removed (transparent PNGs)** so the stick floats cleanly on the dark UI, and are
loaded with Pillow. Marker positions are best-effort placements over the photo — the live
highlight is the source of truth, and both the photos and the coordinate tables in
[`stick_view.py`](mw5_vkb_mapper/stick_view.py) are easy to swap/tweak (e.g. drop in a photo of
your own grip). If Pillow or an image is missing, the view falls back to a simple schematic so
the app still runs.

> Device photos are VKB product images, included locally for control identification.

## Dark mode

The whole app uses a dark theme (`clam`-based ttk styling in
[`theme.py`](mw5_vkb_mapper/theme.py), VKB-blue accent). The stick photos are cut out to
transparency so they sit on the dark panels with no white box around them.

## Profiles

Use the **Profile** bar to keep several complete mappings around (e.g. *Combat*, *Scouting*)
and switch between them:

- **Save as…** stores the current mapping as a named profile.
- **Load** restores a profile into the editor.
- **Delete** removes one.

Profiles live in `%LOCALAPPDATA%\mw5-vkb-mapper\profiles` — **separate from the live game file**.
Loading a profile only fills the editor; click **Save .Remap** to actually push it to MW5.

## Analog tuning notes

- Axes report **0.0 → 1.0**; the game wants centre = 0, so axes use **`Offset = -0.5`** (centre = 0).
- All axes default to **`Invert = FALSE`** — for the throttle this means **push forward = forward,
  pull back = reverse, centre = stop**. If a particular control runs the wrong way, tick **`Invert`**
  on its row (and flip its offset sign to keep it centred).
- **DeadZoneMin/Max** suppress input near centre (handy for twist drift). The preset uses a small
  ±0.05 zone — set both to 0 to disable.
- **MapToDeadZone** = output starts from 0 just outside the dead zone instead of jumping.

## Suggested HOSAS layout

The HOSAS preset assigns OutAxis numbers in physical-axis order (axis 0 → `*_Axis1`,
axis 1 → `*_Axis2`, …). On a typical stick that gives:

| Stick | Physical axis | OutAxis (preset) | Bind in-game to |
|-------|---------------|------------------|-----------------|
| Right (`Joystick`) | X | `Joystick_Axis1` | Torso Yaw (turn torso L/R) |
| Right (`Joystick`) | Y | `Joystick_Axis2` | Torso Pitch (look up/down) |
| Right (`Joystick`) | Twist | `Joystick_Axis3` | *(optional)* |
| Left (`Throttle`) | X | `Throttle_Axis1` | Turn (legs L/R) |
| Left (`Throttle`) | Y | `Throttle_Axis2` | Throttle (fwd/reverse) — tick `Invert` if backwards |
| Left (`Throttle`) | Twist | `Throttle_Axis3` | *(optional)* |

The exact OutAxis number doesn't matter to the game — you decide what each one *does*
when you bind it in MW5's controls menu. Use the live bars to confirm which physical
motion drives which axis, and re-point the `InAxis` dropdown if your stick's order differs.

## Project layout

```
mw5_vkb_mapper/
  __main__.py        # python -m mw5_vkb_mapper entry point
  app.py             # Tkinter GUI (incl. hat rows, calibration wizard, profile bar)
  devices.py         # pygame enumeration + live polling, VID/PID, collisions
  remap.py           # HOTASMappings.Remap data model + parse/serialize (axes, buttons, hats)
  presets.py         # HOSAS default mapping generator
  profiles.py        # named mapping profiles (save/load/list/delete)
  gamebindings.py    # writes in-game button→action commands (GameUserSettings.ini), per game
  settings.py        # persisted connection settings (chosen game, auto-sync)
  stick_view.py      # photo stick view (Standard/OTA) with live highlighting
  theme.py           # dark-mode ttk styling + palette
  assets/            # transparent device photos (standard.png, ota.png)
  mw5_constants.py   # valid token lists + file paths; multi-game detection
tests/test_remap.py  # unit tests (no hardware / pygame needed)
tests/smoke_gui.py   # headless-ish GUI smoke test (builds window, exercises features)
docs/                # sample_HOTASMappings.Remap reference file
scripts/
  run_app.py         # PyInstaller entry point
  build.py           # headless PyInstaller build script (used by build_exe.bat)
  build_exe.bat       # thin wrapper: build the standalone windowed exe (with icon)
  install.ps1         # installer: copies the built exe + creates Desktop/Start Menu shortcuts
  run.bat             # dev-from-source launcher
  requirements.txt
Install MW5 VKB Mapper.bat  # top-level: double-clickable wrapper for scripts\install.ps1
```

## Tests

```powershell
.venv\Scripts\python -m pytest        # or: python tests/test_remap.py
```

## Notes & limitations

- The InAxis name for each physical axis is a best-effort default (pygame doesn't expose the raw
  HID usage). Use the live bars to verify, and change the dropdown if needed.
- Hats are stored in the `.Remap` as ordinary `BUTTON` lines (`InButton=GenericUSBController_HatN`);
  the app gives them their own **Hats / POV** section and routes them to `*_HatN` by default. PGI's
  hat/POV output naming is slightly inconsistent, so if a single `*_Hat*` output doesn't behave,
  switch the OutButtons to directional `*_DPad*` tokens (joined with `+`).
- MW5's `.Remap` format only supports `Invert`, `Offset`, `DeadZoneMin/Max` and `MapToDeadZone`
  per axis — it has **no response-curve/sensitivity field**, and the game silently ignores unknown
  keys. For non-linear (expo) curves, set them in VKBDevCfg firmware instead; the game then sees
  the already-shaped axis motion.
- Format and valid tokens are based on Piranha Games' official *MW5 HOTAS Remapping
  Documentation*.
