"""Headless-ish GUI smoke test: build the window, simulate devices, apply a
preset, exercise the live/poll paths, then close. Catches construction and
layout bugs without needing a human."""

import os
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mw5_vkb_mapper import app as appmod
from mw5_vkb_mapper.devices import DeviceState


def fake_states():
    return [
        DeviceState(0, "VKB Gladiator EVO R", "", 0x231D, 0x0200, 5, 20, 1),
        DeviceState(1, "VKB Gladiator EVO L", "", 0x231D, 0x0201, 5, 20, 1),
    ]


def main():
    try:
        a = appmod.App()
    except Exception:
        print("Tk could not start (no display?). Skipping GUI smoke.")
        traceback.print_exc()
        return 0

    errors = []
    try:
        # Inject fake devices (bypass pygame hardware). Do this and apply the
        # preset BEFORE any update() so the startup after(200ms) refresh — which
        # would re-enumerate real (absent) hardware — doesn't clobber our fakes.
        a.states = fake_states()
        a.device_tree.delete(*a.device_tree.get_children())
        for s in a.states:
            a.device_tree.insert("", "end", iid=str(s.index),
                                 text=f"[{s.index}] {s.name}",
                                 values=(f"{s.vid_hex}/{s.pid_hex}", s.num_axes, s.num_buttons))
        a._check_collisions()
        a.device_tree.selection_set("0")
        a._refresh_live_panel()

        # Apply HOSAS preset programmatically (force a known game for determinism
        # so action rows pre-fill from a known default map).
        a._game_key = "mercs"
        a._refresh_action_map()
        a._on_preset_chosen(0, 1)
        assert len(a.editors) == 1, "expected ONE combined editor (both sticks)"
        assert len(a._current_remap().blocks) == 2, "expected both stick blocks"
        # No separate hat section anymore — hats bind within the Axis/Button
        # sections, so preset hat defaults prefill onto their action rows.
        assert a.editors[0].hat_rows == [], "there should be no hat-row section"
        hat_actions = [r for r in a.editors[0].button_rows if r.assigned_is_hat]
        assert hat_actions, "preset hat defaults should prefill onto action rows"
        a.update_idletasks(); a.update()

        # Serialize what the GUI holds and re-parse it.
        remap = a._current_remap()
        text = remap.to_text()
        assert "START_BIND" in text
        # a hat-bound action serializes as a hat line
        assert "InButton=GenericUSBController_Hat1" in text, "hat line missing"
        from mw5_vkb_mapper.remap import RemapFile
        reparsed = RemapFile.parse(text)
        assert len(reparsed.blocks) == 2
        assert sum(len(b.hats) for b in reparsed.blocks) >= 1, "hat not round-tripped"
        # OutAxis dropdown labels (e.g. "(Torso Yaw)") must NOT leak into the file
        assert "OutAxis=Joystick_Axis" in text and "OutAxis=Throttle_Axis1" in text
        assert "(Torso" not in text and "Hat_1" in text, "labels leaked / hat token wrong"

        # Exercise live update with a fake poll snapshot (axes, buttons, hats).
        polled = {s.index: s for s in fake_states()}
        polled[0].axes = [0.5, -0.3, 0.0, 0.0, 0.0]
        polled[0].buttons = [True] + [False] * 19
        polled[0].hats = [(1, 0)]  # hat pushed right
        a.latest_poll = polled
        a._update_live_panel(polled)
        a.editors[0].update_live(polled)   # combined editor takes the full poll dict
        a.update_idletasks(); a.update()

        # Stick view: both layouts draw, accept a device, and light up live.
        from mw5_vkb_mapper import stick_view
        assert hasattr(a, "stick"), "stick visual not created"
        a.stick.set_device(polled[0])
        for name in stick_view.LAYOUT_NAMES:
            a.stick.set_layout(name)
            a.stick.update_live(polled[0])
            assert a.stick._items, f"{name} layout drew no markers"
            # When Pillow is available the actual device photo must load (not the
            # schematic fallback) — guards against assets going missing/misplaced.
            if stick_view.PIL_AVAILABLE:
                img = stick_view.LAYOUTS[name].image
                assert a.stick._load_photo(img) is not None, \
                    f"{name} photo '{img}' failed to load"
        a.stick.update_live(None)  # no-device reset path
        a.update_idletasks(); a.update()

        # Editable in-game action rebinding: rows carry an editable action with a
        # sensible default; the app builds the action map from the user's choices
        # (nothing is locked to a particular control).
        ed0 = a.editors[0]
        assert ed0.button_rows, "expected action rows"
        # Action rows are fixed/locked and ordered for flow — first is Fire Weapon
        # Group 1, pre-filled from the preset default to Joystick_Button1.
        r0 = ed0.button_rows[0]
        assert r0.action_id == "FireWeaponGroup1", f"unexpected first action {r0.action_id}"
        assert r0.display == "Fire Weapon Group 1"
        assert r0.assigned_num == 1 and r0.assigned_target == "Joystick", \
            f"expected prefill to Joystick_Button1, got {r0.assigned_target}/{r0.assigned_num}"
        m = a._build_action_map()
        assert m.get("FireWeaponGroup1") == ["Joystick_Button1"], m.get("FireWeaponGroup1")
        # Clearing an action's keybind removes it from the map (empty until set).
        r0.clear()
        assert r0.chosen_action() == "" and "FireWeaponGroup1" not in a._build_action_map()
        # ⓘ info button exists on each action row.
        assert hasattr(r0, "btn_help"), "missing info button"
        # Hover tooltip: every action row resolves an in-game description, and the
        # Tooltip pops a Toplevel with that text on mouse-over.
        assert "weapon group 1" in r0._help_text().lower(), r0._help_text()
        tip = appmod.Tooltip(r0.lbl_action, r0._help_text, delay=1)
        tip._show()
        a.update_idletasks(); a.update()
        assert tip._tip is not None and tip._tip.winfo_exists(), "tooltip did not appear"
        tip._hide()
        assert tip._tip is None, "tooltip did not hide"
        a.update_idletasks(); a.update()

        # Per-stick layout: selecting a device shows/saves its own layout, and the
        # two sticks are independent. (OT devices default to the OTA diagram.)
        # Inject explicit OT devices (the startup refresh may have replaced the
        # fakes with real hardware) and redirect settings to a temp dir.
        a.states = [
            DeviceState(0, "VKBsim Gladiator EVO OT R", "", 0x231D, 0x3200, 6, 20, 1),
            DeviceState(1, "VKBsim Gladiator EVO OT L", "", 0x231D, 0x3201, 6, 20, 1),
        ]
        a.device_tree.delete(*a.device_tree.get_children())
        for s in a.states:
            a.device_tree.insert("", "end", iid=str(s.index), text=s.name,
                                 values=(f"{s.vid_hex}/{s.pid_hex}", s.num_axes, s.num_buttons))
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = tmp
            try:
                a._stick_layouts = {}   # ignore any real saved layouts: test the default
                a.device_tree.selection_set("0"); a._refresh_live_panel()
                assert a.layout_var.get() == "OTA", "OT device should default to OTA"
                a.layout_var.set("Standard"); a._on_layout_changed()
                assert a._stick_layouts.get("0x3200") == "Standard"
                a.device_tree.selection_set("1"); a._refresh_live_panel()
                a.layout_var.set("OTA"); a._on_layout_changed()
                assert a._stick_layouts.get("0x3201") == "OTA"
                assert a._stick_layouts["0x3200"] == "Standard", "sticks independent"
            finally:
                if old is None:
                    del os.environ["LOCALAPPDATA"]
                else:
                    os.environ["LOCALAPPDATA"] = old

        # Device controls breakdown popup lists the controls for the selected stick.
        a.device_tree.selection_set("0"); a._refresh_live_panel()
        dc = appmod.DeviceControlsDialog(a, a.states[0])
        a.update_idletasks(); a.update(); dc.destroy()

        # Combined controls section + filter: one scroll holds axes, buttons and
        # hats; the filter narrows it.
        assert hasattr(ed0, "controls_scroll"), "expected one combined controls section"
        assert ed0.axis_rows and ed0.button_rows, "rows missing in combined section"
        ed0.filter_var.set("weapon"); ed0._apply_filter()
        a.update_idletasks(); a.update()
        vis = [r for r in ed0.button_rows if r.frame.winfo_ismapped()]
        assert 0 < len(vis) < len(ed0.button_rows), "filter should narrow the list"
        ed0.filter_var.set(""); ed0._apply_filter()
        a.update_idletasks(); a.update()

        # Detect: 🎯 then press a button -> pending (dev, num); editor resolves the
        # stick and applies on accept; an already-used button is detectable.
        brow = ed0.button_rows[5]
        ed0._begin_detect(brow)
        assert brow._listening, "detect should start listening"
        st = DeviceState(0, "x", "", 0x231D, 0x3200, 6, 20, 1); st.buttons = [False] * 20
        brow.detect({0: st})                                    # baseline
        st2 = DeviceState(0, "x", "", 0x231D, 0x3200, 6, 20, 1)
        st2.buttons = [False] * 20; st2.buttons[6] = True       # press button 7
        brow._confirm_cb = lambda r: None                       # skip the modal
        brow.detect({0: st2})
        assert not brow._listening and brow.pending == (0, 7), brow.pending
        # apply like the confirm dialog would (device 0 -> stick block 0)
        ed0._apply_action(brow, 0, 7, ed0.blocks[0], None)
        assert brow.assigned_num == 7 and brow._first_out() == "Joystick_Button7"
        # already-used detection: another action pressing the same button finds brow
        other = ed0.button_rows[6]
        conflict = next((r for r in ed0.button_rows
                         if r is not other and r.assigned_block == 0 and r.assigned_num == 7), None)
        assert conflict is brow, "should detect the button is already used"
        a.update_idletasks(); a.update()

        # No per-row ✕ button anymore; the keybind itself is clickable and opens a
        # popup to bind a new control or unbind this one.
        assert not hasattr(ed0.button_rows[0], "btn_clear"), "✕ should be removed"
        assert not hasattr(ed0.axis_rows[0], "btn_x"), "axis ✕ should be removed"
        ed0.blocks[0]["preview_index"] = 0     # so device->stick resolves
        krow = ed0.button_rows[8]
        dlg = appmod.RebindDialog(a, ed0, krow)
        a.update_idletasks(); a.update()
        dlg._on_press(0, 9, is_hat=False)      # press button 9 on stick 0
        assert dlg._pending is not None
        dlg._commit()                          # binds and closes
        assert krow.is_bound() and krow.assigned_num == 9 and not krow.assigned_is_hat
        a.update_idletasks(); a.update()
        # Unbind via the popup clears just this keybind (row stays).
        dlg2 = appmod.RebindDialog(a, ed0, krow)
        dlg2._unbind()
        assert not krow.is_bound() and krow.chosen_action() == ""
        a.update_idletasks(); a.update()

        # A HAT (POV) direction can be bound to a BUTTON action row -> serializes
        # as a hat binding ({target}_Hat_N), not a button.
        krow2 = ed0.button_rows[9]
        hdlg = appmod.RebindDialog(a, ed0, krow2)
        a.update_idletasks(); a.update()
        hdlg._on_press(0, 2, is_hat=True)      # move hat 2 on stick 0
        assert hdlg._pending and hdlg._pending[0] == "hatbtn"
        hdlg._commit()
        assert krow2.is_bound() and krow2.assigned_is_hat
        assert krow2._first_out().endswith("_Hat_2"), krow2._first_out()
        a.update_idletasks(); a.update()

        # A hat can also drive an AXIS row (bound as the axis input).
        au = ed0.axis_rows[0]
        adlg = appmod.RebindDialog(a, ed0, au)
        a.update_idletasks(); a.update()
        adlg._pending = ("axishat", "GenericUSBController_Hat1")
        adlg._commit()
        assert au.is_bound() and "Hat1" in au.in_axis.get()
        au.unbind()
        assert not au.is_bound() and au.to_binding() is None
        au._set_in("HOTAS_XAxis")              # re-bind for later assertions
        a.update_idletasks(); a.update()

        # Detection registers from the live poll (per-device baseline), and the
        # popup is centred over the app window.
        drow = ed0.button_rows[10]
        ddlg = appmod.RebindDialog(a, ed0, drow)
        a.update_idletasks(); a.update()
        if a.winfo_width() > 300:              # window is mapped/placed
            ax_cx = a.winfo_rootx() + a.winfo_width() // 2
            d_cx = ddlg.winfo_rootx() + ddlg.winfo_width() // 2
            assert abs(d_cx - ax_cx) < 120, f"popup not centred ({d_cx} vs {ax_cx})"

        def _poll(buttons=None):
            s = DeviceState(0, "x", "", 0x231D, 0x3200, 6, 20, 1)
            s.axes = [0.0] * 6; s.hats = [(0, 0)]
            s.buttons = buttons or [False] * 20
            return {0: s}
        ddlg._tick_button(_poll())             # capture baseline (nothing pressed)
        ddlg._tick_button(_poll([i == 4 for i in range(20)]))  # press button 5
        assert ddlg._pending and ddlg._pending[1:3] == (0, 5), \
            f"button not detected from poll: {ddlg._pending}"
        ddlg._close()
        a.update_idletasks(); a.update()

        # Axis rows mirror the button layout: a locked in-game FUNCTION label
        # (ⓘ + hover tooltip), the clickable keybind, kept Invert, and a deadzone
        # slider. There's no 🎯 set button. Joystick block rows carry Joystick_*.
        arow = ed0.axis_rows[0]
        assert arow.out_axis_token.startswith("Joystick_Axis"), arow.out_axis_token
        assert all(r.out_axis_token.startswith("Joystick_")
                   for r in ed0.axis_rows if r.block_id == 0)
        for attr in ("lbl_func", "live", "chk_inv", "sl_dz", "btn_help",
                     "lbl_assigned"):
            assert hasattr(arow, attr), f"axis row missing {attr}"
        assert not hasattr(arow, "btn_set"), "🎯 set button should be removed"
        # Sections are ordered Axis, Buttons with title headers (no hat section).
        assert list(ed0._section_headers) == ["Axis", "Buttons"]
        # deadzone slider drives the binding symmetrically
        arow.dz.set(0.1)
        b = arow.to_binding()
        assert b.deadzone_min == -0.1 and b.deadzone_max == 0.1, b
        assert b.out_axis == arow.out_axis_token  # offset/function preserved
        # hover tooltip resolves an in-game description for the function
        assert arow._help_text()
        # Axis rows now have the same little live light as the buttons: ● (green)
        # when the bound axis is deflected, ○ at rest.
        idx = appmod.INAXIS_TO_INDEX.get(arow.in_axis.get())
        if idx is not None:
            s = DeviceState(0, "x", "", 0x231D, 0x3200, 6, 20, 1)
            s.axes = [0.0] * 6
            s.axes[idx] = 0.9
            arow.update_live(s)
            assert str(arow.live.cget("text")) == "●", "axis light should light when moved"
            s.axes[idx] = 0.0
            arow.update_live(s)
            assert str(arow.live.cget("text")) == "○", "axis light off at rest"

        # Dark theme applied: clam theme, dark window + dark stick canvas.
        from tkinter import ttk as _ttk
        from mw5_vkb_mapper import theme
        assert _ttk.Style(a).theme_use() == "clam", "expected clam theme for dark mode"
        assert str(a.cget("bg")).lower() == theme.PALETTE["bg"].lower(), \
            "window background is not the dark palette colour"
        assert str(a.stick.canvas.cget("bg")).lower() == theme.PALETTE["surface"].lower(), \
            "stick canvas is not dark"
        # Cutout photos must carry transparency (white background removed).
        if stick_view.PIL_AVAILABLE:
            from PIL import Image
            for n in ("standard.png", "ota.png"):
                im = Image.open(os.path.join(stick_view.ASSETS_DIR, n))
                assert im.mode == "RGBA", f"{n} is not RGBA (no transparency)"
                alpha = im.getchannel("A")
                assert alpha.getextrema()[0] == 0, f"{n} has no transparent pixels"
        a.update_idletasks(); a.update()

        # Validation should pass for distinct PIDs.
        problems = a._validate(remap)
        assert not problems, f"unexpected validation problems: {problems}"

        # Construct the calibration wizard window and drive a capture without a
        # human: feed a fake poll where axis 2 is fully deflected, capture it.
        from mw5_vkb_mapper import presets
        from mw5_vkb_mapper import mw5_constants as C
        wiz = appmod.CalibrationWizard(a, fake_states(), lambda blk: None)
        a.latest_poll = {0: fake_states()[0]}
        a.latest_poll[0].axes = [0.0, 0.0, 0.0, 0.0, 0.0]  # at rest
        wiz._begin_step()       # baseline at rest
        a.latest_poll[0].axes = [0.0, 0.0, 0.99, 0.0, 0.0]  # now deflect axis 2
        wiz._tick()             # accumulate peak for axis 2
        wiz._capture()
        assert wiz.assignments.get(0) == 2, f"expected axis 2 captured, got {wiz.assignments}"
        wiz._cancel()
        a.update_idletasks(); a.update()

        # Exercise the calibration "finish" path: a captured block replaces the
        # matching device block in the current mapping.
        calib = presets.build_block(fake_states()[0], C.TARGET_JOYSTICK)
        calib.axes = calib.axes[:1]  # pretend the user only captured one axis
        a._on_calibrated(calib)
        assert len(a._current_remap().blocks) == 2, "calibration should replace, not add"
        a.update_idletasks(); a.update()

        # Exercise profiles save/load against a temp app-data dir.
        from mw5_vkb_mapper import profiles
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = tmp
            try:
                profiles.save_profile("SmokeTest", a._current_remap())
                a._refresh_profile_list()
                assert "SmokeTest" in a.cb_profile["values"], "profile not listed"
                a.profile_var.set("SmokeTest")
                a.load_profile()
                assert len(a._current_remap().blocks) == 2, "profile load restores blocks"
            finally:
                if old is None:
                    del os.environ["LOCALAPPDATA"]
                else:
                    os.environ["LOCALAPPDATA"] = old
        a.update_idletasks(); a.update()

        # Exercise auto-sync to a (fake) game folder end-to-end.
        import glob
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "MW5Clans", "Saved", "SavedHOTAS",
                                  "HOTASMappings.Remap")
            a._game_key = "clans"
            a.path_var.set(target)
            a._last_synced_text = None
            a.autosync_var.set(True)
            a._do_autosync(force=True)
            assert os.path.isfile(target), "auto-sync did not create the file"
            first = open(target, encoding="utf-8").read()
            assert "START_BIND" in first
            # change the mapping -> next sync rewrites and backs up the old file
            a.editors[0].blocks[0]["name_var"].set("Renamed Stick")
            a._do_autosync()
            after = open(target, encoding="utf-8").read()
            assert "Renamed Stick" in after, "auto-sync did not push the change"
            assert glob.glob(target + ".*.bak"), "auto-sync made no backup on rewrite"
            # eligibility guard: a block with no device must NOT be written
            a.editors[0].blocks[0]["vid"] = 0
            a.editors[0].blocks[0]["pid"] = 0
            assert a._autosync_eligible() is None, "should skip blocks with no device"
        a.update_idletasks(); a.update()

        # MechWarrior Online: switching games rebuilds the action rows to that
        # game's own keybind terms, and MWO connects + auto-syncs to its
        # CryEngine actionmaps.xml (a different file/format from MW5's .Remap).
        mw5_first = [r.action_id for r in a.editors[0].button_rows[:1]]
        assert mw5_first and mw5_first[0].startswith("FireWeaponGroup"), mw5_first
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("USERPROFILE")
            os.environ["USERPROFILE"] = tmp
            try:
                prof = os.path.join(tmp, "Saved Games", "MechWarrior Online",
                                    "Profiles", "Pilot")
                os.makedirs(prof)
                ap = os.path.join(prof, "actionmaps.xml")
                with open(ap, "w", encoding="utf-8") as fh:
                    fh.write('<ActionMaps version="39"><actionmap name="m">'
                             '<action name="m_wg1"><rebind device="keyboard" input="mouse1"/></action>'
                             '<action name="m_throttle100"><rebind device="keyboard" input="r"/></action>'
                             '<action name="joy_throttle"><rebind device="joystick" input="j0_slider0" index="2"/></action>'
                             '</actionmap></ActionMaps>')
                a._mwo_notice_shown = True            # suppress the modal popup
                a._refresh_games()
                lbl = next(l for l, g in a._game_label_map.items()
                           if g["key"] == "mwo")
                a.game_var.set(lbl)
                a._last_synced_text = None
                a._on_game_selected()
                assert a._engine() == "cryengine", "MWO should be CryEngine"
                ed = a.editors[0]
                ids = [r.action_id for r in ed.button_rows]
                # rebuilt to MWO's own terms; analog joy_* axis excluded from buttons
                assert ids == ["m_wg1", "m_throttle100"], \
                    f"rows not rebuilt to MWO terms: {ids}"
                assert ed.button_rows[0].chosen_action() == "Fire Weapon Group 1"
                # connected (profile folder exists) + bind + auto-sync to the file
                assert a._connection_present(), "MWO folder should read as connected"
                rows = {r.action_id: r for r in ed.button_rows}
                ed._apply_action(rows["m_wg1"], 0, 3, ed.blocks[0], None)  # stick0 btn3
                a.autosync_var.set(True)
                a._do_autosync(force=True)
                xml = open(ap, encoding="utf-8").read()
                # button 3 on stick 0 -> j0_button2 (zero-based), as a joystick rebind
                assert '<action name="m_wg1"><rebind device="keyboard" input="mouse1"/>' in xml, xml
                assert '<rebind device="joystick" input="j0_button2" index="1"/></action>' in xml, xml
                assert glob.glob(ap + ".*.bak"), "MWO sync made no backup"
            finally:
                if old is None:
                    del os.environ["USERPROFILE"]
                else:
                    os.environ["USERPROFILE"] = old
        a.update_idletasks(); a.update()

        # Exercise the collision banner packing path (identical VID/PID).
        a.states = [
            DeviceState(0, "VKB A", "", 0x231D, 0x0200, 5, 20, 1),
            DeviceState(1, "VKB B", "", 0x231D, 0x0200, 5, 20, 1),
        ]
        a._check_collisions()
        assert a.collision_lbl.winfo_manager() == "pack", "collision banner not shown"
        a.update_idletasks(); a.update()

        print("GUI smoke OK: tabs, preset, hats, serialize, live update, stick "
              "diagram (Standard/OTA), calibration, profiles, auto-sync, "
              "MWO connect+switch+sync, validation, collision banner")
    except Exception:
        errors.append(traceback.format_exc())
    finally:
        try:
            a.dm.quit()
        except Exception:
            pass
        a.destroy()

    if errors:
        print("\n".join(errors))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
