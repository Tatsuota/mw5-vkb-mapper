"""Tests for the .Remap serializer/parser, GUID decoding and presets.

Run:  python -m pytest    (or)    python tests/test_remap.py
These tests do not require pygame or any hardware.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mw5_vkb_mapper import mw5_constants as C  # noqa: E402
from mw5_vkb_mapper import presets  # noqa: E402
from mw5_vkb_mapper import profiles  # noqa: E402
from mw5_vkb_mapper import settings as appsettings  # noqa: E402
from mw5_vkb_mapper.devices import DeviceState, find_collisions, vid_pid_from_guid  # noqa: E402
from mw5_vkb_mapper.remap import (  # noqa: E402
    AxisBinding,
    BindBlock,
    ButtonBinding,
    HatBinding,
    RemapFile,
)


def test_number_formatting():
    a = AxisBinding(in_axis="HOTAS_YAxis", out_axis="Throttle_Axis1",
                    invert=True, offset=0.5, deadzone_min=-0.08, deadzone_max=0.08,
                    map_to_deadzone=True)
    line = a.to_line()
    assert "Offset=0.5" in line
    assert "DeadZoneMin=-0.08" in line
    assert "Invert=TRUE" in line
    assert "MapToDeadZone=TRUE" in line
    # zero collapses to 0.0 (not -0.0)
    z = AxisBinding(in_axis="HOTAS_XAxis", out_axis="Joystick_Axis1", offset=0.0)
    assert "Offset=0.0" in z.to_line()


def test_block_serialization_matches_spec():
    block = BindBlock(
        name="THRUSTMASTER TWCS Throttle", vid=0x044F, pid=0xB687,
        buttons=[ButtonBinding("GenericUSBController_Button1", ["Throttle_Button1"])],
        axes=[AxisBinding("HOTAS_ZAxis", "Throttle_Axis1", invert=True,
                          offset=0.5, deadzone_min=-0.08, deadzone_max=0.08,
                          map_to_deadzone=True)],
    )
    text = block.to_text()
    assert text.splitlines()[0] == "START_BIND"
    assert "NAME: THRUSTMASTER TWCS Throttle" in text
    assert "VID: 0x044F" in text
    assert "PID: 0xB687" in text
    assert ("BUTTON: InButton=GenericUSBController_Button1, "
            "OutButtons=Throttle_Button1") in text
    assert ("AXIS: InAxis=HOTAS_ZAxis, OutAxis=Throttle_Axis1, Invert=TRUE, "
            "Offset=0.5, DeadZoneMin=-0.08, DeadZoneMax=0.08, "
            "MapToDeadZone=TRUE") in text


def test_multi_outbutton_join():
    b = ButtonBinding("GenericUSBController_Button5",
                      ["Joystick_Button5", "Joystick_Button6"])
    assert "OutButtons=Joystick_Button5+Joystick_Button6" in b.to_line()


def test_roundtrip_parse_serialize():
    original = RemapFile(blocks=[
        BindBlock(
            name="VKB Right", vid=0x231D, pid=0x0200,
            buttons=[ButtonBinding("GenericUSBController_Button2",
                                   ["Joystick_Button2"])],
            axes=[AxisBinding("HOTAS_XAxis", "Joystick_Axis1", offset=-0.5,
                              deadzone_min=-0.05, deadzone_max=0.05)],
        ),
        BindBlock(
            name="VKB Left", vid=0x231D, pid=0x0201,
            buttons=[ButtonBinding("GenericUSBController_Button1",
                                   ["Throttle_Button1"])],
            axes=[AxisBinding("HOTAS_YAxis", "Throttle_Axis1", invert=True,
                              offset=0.5)],
        ),
    ])
    text = original.to_text()
    parsed = RemapFile.parse(text)
    assert len(parsed.blocks) == 2
    assert parsed.blocks[0].name == "VKB Right"
    assert parsed.blocks[0].vid == 0x231D
    assert parsed.blocks[1].pid == 0x0201
    assert parsed.blocks[1].axes[0].invert is True
    assert abs(parsed.blocks[1].axes[0].offset - 0.5) < 1e-9
    # serialize again -> identical text (stable round-trip)
    assert parsed.to_text() == text


def test_parse_tolerates_blank_and_partial_lines():
    text = (
        "START_BIND\n"
        "NAME: Stick\n"
        "VID: 0x231D\n"
        "PID: 0x0200\n"
        "\n"
        "AXIS: InAxis=HOTAS_XAxis, OutAxis=Joystick_Axis1, Offset=-0.5\n"
    )
    rf = RemapFile.parse(text)
    assert len(rf.blocks) == 1
    ax = rf.blocks[0].axes[0]
    assert ax.in_axis == "HOTAS_XAxis"
    # missing fields fall back to defaults
    assert ax.invert is False
    assert ax.deadzone_min == 0.0


def test_vid_pid_from_guid():
    # Xbox 360 controller GUID: vendor 0x045E, product 0x028E
    guid = "030000005e0400008e02000010010000"
    assert vid_pid_from_guid(guid) == (0x045E, 0x028E)
    assert vid_pid_from_guid("") == (0, 0)
    assert vid_pid_from_guid("short") == (0, 0)


def test_find_collisions():
    states = [
        DeviceState(0, "VKB A", "", 0x231D, 0x0200, 4, 20, 1),
        DeviceState(1, "VKB B", "", 0x231D, 0x0200, 4, 20, 1),  # same -> collide
        DeviceState(2, "Pedals", "", 0x044F, 0x0404, 3, 0, 0),
    ]
    cols = find_collisions(states)
    assert (0x231D, 0x0200) in cols
    assert (0x044F, 0x0404) not in cols


def test_preset_throttle_axes_centered_not_inverted():
    # Throttle axis is centred (centre = stop) and NOT inverted, so pushing the
    # stick forward = forward throttle and back = reverse. Flip Invert per-row if
    # a particular stick reads the other way.
    state = DeviceState(0, "VKB Left", "", 0x231D, 0x0201, 4, 20, 1)
    block = presets.build_block(state, C.TARGET_THROTTLE)
    assert block.vid == 0x231D and block.pid == 0x0201
    for a in block.axes:
        assert a.out_axis.startswith("Throttle_")
        assert a.invert is False
        assert abs(a.offset - (-0.5)) < 1e-9   # centred, not inverted
    assert all(b.out_buttons[0].startswith("Throttle_") for b in block.buttons)
    assert len(block.buttons) == 20  # capped


def test_preset_joystick_defaults():
    state = DeviceState(0, "VKB Right", "", 0x231D, 0x0200, 3, 12, 1)
    block = presets.build_block(state, C.TARGET_JOYSTICK)
    assert len(block.axes) == 3
    assert all(a.out_axis.startswith("Joystick_") for a in block.axes)
    x = next(a for a in block.axes if a.in_axis == "HOTAS_XAxis")
    assert x.invert is False
    assert abs(x.offset - (-0.5)) < 1e-9
    assert len(block.buttons) == 12


def test_all_constant_lists_nonempty():
    assert "HOTAS_XAxis" in C.ALLOWED_IN_AXES
    assert "GenericUSBController_Button35" in C.ALLOWED_IN_BUTTONS
    assert "GenericUSBController_Hat1" in C.ALLOWED_IN_HATS
    assert "Joystick_Axis5" in C.ALLOWED_OUT_AXES
    assert "Throttle_Axis5" in C.ALLOWED_OUT_AXES
    assert "Joystick_Button20" in C.ALLOWED_OUT_BUTTONS
    assert "Throttle_DPad4_Right" in C.ALLOWED_OUT_BUTTONS
    assert "Joystick_Hat_1" in C.ALLOWED_OUT_HATS   # underscore: matches game
    assert "Throttle_DPad4_Right" in C.ALLOWED_OUT_HATS
    # hats are no longer mixed into the plain-button list
    assert "GenericUSBController_Hat1" not in C.ALLOWED_IN_BUTTONS


def test_hat_serialization_and_routing():
    block = BindBlock(
        name="VKB Right", vid=0x231D, pid=0x0200,
        buttons=[ButtonBinding("GenericUSBController_Button1", ["Joystick_Button1"])],
        hats=[HatBinding("GenericUSBController_Hat1", ["Joystick_Hat1"])],
        axes=[AxisBinding("HOTAS_XAxis", "Joystick_Axis1")],
    )
    text = block.to_text()
    # hats serialize as BUTTON lines
    assert ("BUTTON: InButton=GenericUSBController_Hat1, "
            "OutButtons=Joystick_Hat1") in text
    # ...and parse back into the hats list, not buttons
    parsed = RemapFile.parse(text).blocks[0]
    assert len(parsed.buttons) == 1
    assert len(parsed.hats) == 1
    assert parsed.hats[0].in_hat == "GenericUSBController_Hat1"
    assert parsed.hats[0].out_buttons == ["Joystick_Hat1"]
    # full round-trip stable
    assert parsed.to_text() == text


def test_preset_generates_hats():
    state = DeviceState(0, "VKB Right", "", 0x231D, 0x0200, 3, 12, 2)
    block = presets.build_block(state, C.TARGET_JOYSTICK)
    assert len(block.hats) == 2
    assert block.hats[0].in_hat == "GenericUSBController_Hat1"
    assert block.hats[0].out_buttons == ["Joystick_Hat_1"]  # underscore


def test_profiles_save_list_load_delete():
    with tempfile.TemporaryDirectory() as tmp:
        old = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = tmp
        try:
            assert profiles.list_profiles() == []
            rf = RemapFile(blocks=[
                BindBlock(name="VKB Right", vid=0x231D, pid=0x0200,
                          axes=[AxisBinding("HOTAS_XAxis", "Joystick_Axis1")]),
            ])
            profiles.save_profile("Combat", rf)
            assert "Combat" in profiles.list_profiles()
            assert profiles.profile_exists("Combat")
            loaded = profiles.load_profile("Combat")
            assert loaded.blocks[0].name == "VKB Right"
            assert loaded.blocks[0].vid == 0x231D
            # name sanitization: unsafe chars become safe, still round-trips
            profiles.save_profile("My/Bad:Name", rf)
            assert "My_Bad_Name" in profiles.list_profiles()
            assert profiles.delete_profile("Combat") is True
            assert "Combat" not in profiles.list_profiles()
            assert profiles.delete_profile("Nope") is False
        finally:
            if old is None:
                del os.environ["LOCALAPPDATA"]
            else:
                os.environ["LOCALAPPDATA"] = old


def test_detect_games_present_and_remap_flags():
    with tempfile.TemporaryDirectory() as tmp:
        old = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = tmp
        try:
            # Clans installed with a remap; Mercenaries not installed at all.
            clans_hotas = os.path.join(tmp, "MW5Clans", "Saved", "SavedHOTAS")
            os.makedirs(clans_hotas)
            with open(os.path.join(clans_hotas, C.REMAP_FILENAME), "w") as fh:
                fh.write("START_BIND\nNAME: x\nVID: 0x0001\nPID: 0x0002\n")
            games = {g["key"]: g for g in C.detect_games()}
            assert games["clans"]["present"] is True
            assert games["clans"]["has_remap"] is True
            assert games["mercs"]["present"] is False
            assert games["mercs"]["has_remap"] is False
            # path helpers point inside the right game folder
            assert games["clans"]["remap_path"].endswith(
                os.path.join("MW5Clans", "Saved", "SavedHOTAS", C.REMAP_FILENAME))
        finally:
            if old is None:
                del os.environ["LOCALAPPDATA"]
            else:
                os.environ["LOCALAPPDATA"] = old


def test_axis_function_order_and_labels():
    # Aim stick: X(0)->Yaw(Axis2), Y(1)->Pitch(Axis1), twist(2)->Legs(Axis3).
    assert C.preset_axis_order(C.TARGET_JOYSTICK)[:3] == [
        "Joystick_Axis2", "Joystick_Axis1", "Joystick_Axis3"]
    # Throttle stick: primary axis -> Throttle_Axis1 (the throttle function).
    assert C.preset_axis_order(C.TARGET_THROTTLE)[0] == "Throttle_Axis1"
    # labels expose the function for the dropdowns; spares stay raw
    assert "Torso Yaw" in C.axis_label("Joystick_Axis2")
    assert C.axis_label("Joystick_Axis4") == "Joystick_Axis4"
    # the raw token is recoverable from the label
    assert C.axis_label("Throttle_Axis1").split("  ")[0] == "Throttle_Axis1"


def test_preset_axis_assignment_matches_game_functions():
    joy = presets.build_block(
        DeviceState(0, "R", "", 0x231D, 0x3200, 3, 20, 1), C.TARGET_JOYSTICK)
    by_in = {a.in_axis: a.out_axis for a in joy.axes}
    assert by_in["HOTAS_XAxis"] == "Joystick_Axis2"   # yaw
    assert by_in["HOTAS_YAxis"] == "Joystick_Axis1"   # pitch
    thr = presets.build_block(
        DeviceState(0, "L", "", 0x231D, 0x3201, 3, 20, 1), C.TARGET_THROTTLE)
    # the throttle's first axis drives Throttle_Axis1 (the actual throttle)
    assert thr.axes[0].out_axis == "Throttle_Axis1"


def test_vkb_button_name_labels_roundtrip():
    # Friendly VKB names shown in the UI, but the raw token is recoverable.
    assert C.in_button_label("GenericUSBController_Button1") == "B1 · Trigger (1st stage)"
    assert C.in_button_token("B1 · Trigger (1st stage)") == "GenericUSBController_Button1"
    # buttons beyond the named set still get a clean short label (not generic)
    assert C.in_button_label("GenericUSBController_Button25") == "B25"
    assert C.in_button_token("B25") == "GenericUSBController_Button25"
    # hats too
    assert C.in_hat_label("GenericUSBController_Hat1").startswith("H1 · ")
    assert C.in_hat_token(C.in_hat_label("GenericUSBController_Hat2")) == \
        "GenericUSBController_Hat2"
    # every offered label round-trips back to a valid token
    for lbl in C.ALLOWED_IN_BUTTON_LABELS:
        assert C.in_button_token(lbl) in C.ALLOWED_IN_BUTTONS


def test_action_display_names_match_ingame_wording():
    from mw5_vkb_mapper import gamebindings as gb
    # curated, in-game-matching labels
    assert gb.display_name("FireWeaponGroup1") == "Fire Weapon Group 1"
    assert gb.display_name("TargetNearestHostileToCrosshair") == \
        "Target Nearest Enemy Under Reticle"
    assert gb.display_name("ActivateJumpJets") == "Jump Jets"
    # humanizer fallback for anything not curated (keeps acronyms/digits sane)
    assert gb.display_name("SomeNewActionXYZ2") == "Some New Action XYZ 2"


def test_action_help_text_and_clip_url():
    from mw5_vkb_mapper import gamebindings as gb
    # curated description
    assert "jump jets" in gb.help_text("ActivateJumpJets").lower()
    # dynamic descriptions for the numbered families
    assert "weapon group 3" in gb.help_text("FireWeaponGroup3").lower()
    assert "30%" in gb.help_text("SetThrottleTo30")
    # unknown -> empty (popup falls back to a generic message)
    assert gb.help_text("TotallyUnknownAction") == ""
    # clip search URL points at YouTube with the friendly name
    url = gb.clip_search_url("ActivateJumpJets")
    assert url.startswith("https://www.youtube.com/results?search_query=")
    assert "MechWarrior" in url and "Jump" in url


def test_hosas_profile_binds_all_buttons_and_reverse_map():
    from mw5_vkb_mapper import gamebindings as gb
    prof = gb.GAME_PROFILES["mercs"]
    keys = {k for ks in prof.hosas_default.values() for k in ks}
    # every physical button on both sticks (1-20) gets an action
    for n in range(1, 21):
        assert f"Joystick_Button{n}" in keys, f"Joystick_Button{n} unbound"
        assert f"Throttle_Button{n}" in keys, f"Throttle_Button{n} unbound"
    # reverse map resolves a key back to its action (for the editor labels)
    rmap = gb.reverse_map("mercs")
    assert rmap["Joystick_Button1"] == "FireWeaponGroup1"
    assert rmap["Throttle_Button1"] == "ActivateJumpJets"
    # Unknown/auto-detected games fall back to the shared HOSAS default (not empty)
    assert gb.reverse_map("")["Joystick_Button1"] == "FireWeaponGroup1"


def test_gamebindings_apply_only_joystick_section():
    from mw5_vkb_mapper import gamebindings as gb
    line = (
        'InputTypeToActionKeyMap=('
        '(Keyboard_Mouse, (ActionKeyMaps=('
        '(ActionName="FireWeaponGroup1",BoundedKeys=((Key=One)))))),'
        '(Joystick, (ActionKeyMaps=('
        '(ActionName="FireWeaponGroup1"),'
        '(ActionName="ActivateJumpJets",BoundedKeys=((Key=Joystick_Button9)))))))\n'
        'JoystickSensitivityX=0.3\n'
    )
    new, changed, missing = gb.apply_to_text(
        line, {"FireWeaponGroup1": ["Joystick_Button1"],
               "ActivateJumpJets": ["Throttle_Button1"],
               "Nonexist": ["X"]})
    # Joystick section updated
    js = new[new.find("(Joystick,"):]
    assert '(ActionName="FireWeaponGroup1",BoundedKeys=((Key=Joystick_Button1)))' in js
    assert '(ActionName="ActivateJumpJets",BoundedKeys=((Key=Throttle_Button1)))' in js
    # Keyboard_Mouse section untouched (still bound to One)
    kbd = new[new.find("Keyboard_Mouse"):new.find("(Joystick,")]
    assert '(ActionName="FireWeaponGroup1",BoundedKeys=((Key=One)))' in kbd
    assert set(changed) == {"FireWeaponGroup1", "ActivateJumpJets"}
    assert missing == ["Nonexist"]
    # other settings line preserved
    assert "JoystickSensitivityX=0.3" in new


def test_gamebindings_list_actions_reads_file_then_falls_back():
    from mw5_vkb_mapper import gamebindings as gb
    with tempfile.TemporaryDirectory() as tmp:
        old = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = tmp
        try:
            # No game settings yet -> static fallback list is returned
            fallback = gb.list_actions("mercs")
            assert "FireWeaponGroup1" in fallback
            # With a settings file, the live action names are read out of it
            cfg = os.path.join(tmp, "MW5Mercs", "Saved", "Config", "WindowsNoEditor")
            os.makedirs(cfg)
            with open(os.path.join(cfg, "GameUserSettings.ini"), "w") as fh:
                fh.write('InputTypeToActionKeyMap=('
                         '(Joystick, (ActionKeyMaps=('
                         '(ActionName="CustomAction"),'
                         '(ActionName="CinematicsThing"),'
                         '(ActionName="FireWeaponGroup1")))))\n')
            live = gb.list_actions("mercs")
            assert "CustomAction" in live
            assert "CinematicsThing" not in live   # cinematic clutter filtered
        finally:
            if old is None:
                del os.environ["LOCALAPPDATA"]
            else:
                os.environ["LOCALAPPDATA"] = old


def test_gamebindings_apply_bindings_writes_and_backs_up():
    from mw5_vkb_mapper import gamebindings as gb
    with tempfile.TemporaryDirectory() as tmp:
        old = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = tmp
        try:
            cfgdir = os.path.join(tmp, "MW5Mercs", "Saved", "Config", "WindowsNoEditor")
            os.makedirs(cfgdir)
            gus = os.path.join(cfgdir, "GameUserSettings.ini")
            with open(gus, "w", encoding="utf-8") as fh:
                fh.write('[/Script/MechWarrior.MWSavedGameUserSettings]\n'
                         'InputTypeToActionKeyMap=('
                         '(Keyboard_Mouse, (ActionKeyMaps=((ActionName="X")))),'
                         '(Joystick, (ActionKeyMaps=('
                         '(ActionName="FireWeaponGroup1")))))\n')
            assert gb.gus_path("mercs") == gus
            res = gb.apply_bindings("mercs")
            assert "FireWeaponGroup1" in res["changed"]
            assert res["backup"] and os.path.isfile(res["backup"])
            out = open(gus, encoding="utf-8").read()
            assert "Key=Joystick_Button1" in out
        finally:
            if old is None:
                del os.environ["LOCALAPPDATA"]
            else:
                os.environ["LOCALAPPDATA"] = old


def test_detect_games_autodiscovers_new_mw_title():
    from mw5_vkb_mapper import gamebindings as gb
    with tempfile.TemporaryDirectory() as tmp:
        old = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = tmp
        try:
            # A brand-new MechWarrior UE title we don't hardcode.
            cfg = os.path.join(tmp, "MW5Future", "Saved", "Config", "WindowsNoEditor")
            os.makedirs(cfg)
            os.makedirs(os.path.join(tmp, "MW5Future", "Saved", "SavedHOTAS"))
            with open(os.path.join(cfg, "GameUserSettings.ini"), "w") as fh:
                fh.write('InputTypeToActionKeyMap=((Joystick, (ActionKeyMaps=('
                         '(ActionName="FireWeaponGroup1")))))\n')
            # Our own app folder must NOT be mistaken for a game.
            os.makedirs(os.path.join(tmp, "mw5-vkb-mapper", "profiles"))

            keys = {g["key"]: g for g in C.detect_games()}
            assert "MW5Future" in keys, "new MW title not auto-detected"
            assert keys["MW5Future"]["present"] is True
            assert "mw5-vkb-mapper" not in keys, "own app folder wrongly detected"
            # known games still listed even though absent here
            assert "mercs" in keys and "clans" in keys
            # generic game resolves config + a sensible default map
            assert C.game_appdir("MW5Future") == "MW5Future"
            assert gb.gus_path("MW5Future") is not None
            assert gb.default_button_map("MW5Future")  # non-empty
            assert gb.game_name("MW5Future") == "MW5Future"
        finally:
            if old is None:
                del os.environ["LOCALAPPDATA"]
            else:
                os.environ["LOCALAPPDATA"] = old


def test_mwo_listed_as_cryengine_game():
    # MWO is always offered as a choice, flagged CryEngine (different system),
    # pointing at its actionmaps.xml; detection keys off Saved Games.
    games = {g["key"]: g for g in C.detect_games()}
    assert "mwo" in games, "MechWarrior Online should be a choosable game"
    assert games["mwo"]["engine"] == "cryengine"
    assert games["mwo"]["remap_path"].endswith("actionmaps.xml")
    assert C.engine_for("mwo") == "cryengine"
    assert C.engine_for("mercs") == "ue"
    with tempfile.TemporaryDirectory() as tmp:
        old = os.environ.get("USERPROFILE")
        os.environ["USERPROFILE"] = tmp
        try:
            assert C.mwo_present() is False
            prof = os.path.join(tmp, "Saved Games", "MechWarrior Online",
                                "Profiles", "Pilot")
            os.makedirs(prof)
            with open(os.path.join(prof, "actionmaps.xml"), "w") as fh:
                fh.write("<actionmaps/>")
            assert C.mwo_present() is True
            assert C.mwo_config_path().endswith(os.path.join("Pilot", "actionmaps.xml"))
        finally:
            if old is None:
                del os.environ["USERPROFILE"]
            else:
                os.environ["USERPROFILE"] = old


def test_mwo_actionmaps_writer():
    from mw5_vkb_mapper import mwo
    # Real MWO format: <action> with <rebind device="joystick" input="jN_buttonM">
    # (zero-based tokens, index="1" for buttons).
    xml = (
        '<ActionMaps version="39">\n'
        ' <actionmap name="mechwarrior">\n'
        '  <action name="m_wg1"><rebind device="joystick" input="j1_button4" index="1"/></action>\n'
        '  <action name="m_wg2"><rebind device="keyboard" input="mouse2"/></action>\n'
        '  <action name="m_wg3"/>\n'
        '  <action name="m_throttle100"><rebind device="keyboard" input="r"/></action>\n'
        ' </actionmap>\n'
        '</ActionMaps>\n')
    assert mwo.parse_actions(xml) == ["m_wg1", "m_wg2", "m_wg3", "m_throttle100"]
    # 0-based stick, 1-based physical button -> jN_button(M-1)
    assert mwo.js_button_token(0, 1) == "j0_button0"
    assert mwo.js_button_token(1, 5) == "j1_button4"

    mapping = {"m_wg1": "j0_button0", "m_wg2": "j0_button1", "m_wg3": "j1_button2",
               "nope": "j0_button9"}
    new, changed, missing = mwo.apply_to_text(xml, mapping)
    assert set(changed) == {"m_wg1", "m_wg2", "m_wg3"}
    assert missing == ["nope"]
    # existing joystick rebind: input replaced in place
    assert '<action name="m_wg1"><rebind device="joystick" input="j0_button0" index="1"/></action>' in new
    # had only a keyboard rebind -> joystick rebind added, keyboard kept
    assert '<action name="m_wg2"><rebind device="keyboard" input="mouse2"/>' in new
    assert '<rebind device="joystick" input="j0_button1" index="1"/></action>' in new
    # self-closing action -> expanded with a joystick rebind
    assert '<action name="m_wg3"><rebind device="joystick" input="j1_button2" index="1"/></action>' in new
    # untouched action preserved byte-for-byte
    assert '<action name="m_throttle100"><rebind device="keyboard" input="r"/></action>' in new

    # full apply: backup made, file written, requires an existing file
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "actionmaps.xml")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(xml)
        res = mwo.apply_bindings({"m_wg1": "j0_button0"}, p)
        assert res["changed"] == ["m_wg1"] and res["backup"]
        assert os.path.isfile(res["backup"])
        with open(p, encoding="utf-8") as fh:
            assert 'input="j0_button0"' in fh.read()
        try:
            mwo.apply_bindings({"x": "j0_button0"}, os.path.join(tmp, "missing.xml"))
            assert False, "should require an existing file"
        except FileNotFoundError:
            pass


def test_mwo_curated_vocabulary_and_preset():
    from mw5_vkb_mapper import mwo, gamebindings as gb
    # No file -> curated fallback list (buttons only, no joy_* axes), in-game labels.
    assert "m_wg1" in mwo.fallback_actions()
    assert all(not a.startswith("joy_") for a in mwo.fallback_actions())
    assert gb.display_name("m_wg1") == "Fire Weapon Group 1"
    assert gb.display_name("m_turnleft") == "Turn Left"
    # A bundled HOSAS layout exists and references real weapon-group ids.
    preset = mwo.hosas_default()
    assert preset["m_wg1"] == (0, 1) and "m_wg6" in preset


def test_mwo_list_actions_reads_from_actionmaps():
    from mw5_vkb_mapper import gamebindings as gb
    with tempfile.TemporaryDirectory() as tmp:
        old = os.environ.get("USERPROFILE")
        os.environ["USERPROFILE"] = tmp
        try:
            prof = os.path.join(tmp, "Saved Games", "MechWarrior Online",
                                "Profiles", "Pilot")
            os.makedirs(prof)
            with open(os.path.join(prof, "actionmaps.xml"), "w") as fh:
                fh.write('<ActionMaps><action name="alpha"/>'
                         '<action name="bravo" joystick=""/></ActionMaps>')
            assert gb.list_actions("mwo") == ["alpha", "bravo"]
            assert gb.ordered_actions("mwo") == ["alpha", "bravo"]
            assert gb.default_button_map("mwo") == {}   # no prefill for MWO
        finally:
            if old is None:
                del os.environ["USERPROFILE"]
            else:
                os.environ["USERPROFILE"] = old


def test_settings_roundtrip_and_defaults():
    with tempfile.TemporaryDirectory() as tmp:
        old = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = tmp
        try:
            # No file yet -> defaults
            s = appsettings.load()
            assert s["game_key"] is None and s["autosync"] is False
            appsettings.save({"game_key": "clans", "custom_path": None,
                              "autosync": True,
                              "stick_layouts": {"0x3200": "Standard", "0x3201": "OTA"}})
            s2 = appsettings.load()
            assert s2["game_key"] == "clans"
            assert s2["autosync"] is True
            # per-stick layouts persist (left/right independent)
            assert s2["stick_layouts"] == {"0x3200": "Standard", "0x3201": "OTA"}
            # unknown keys ignored, missing keys fall back to defaults
            appsettings.save({"autosync": True})
            assert appsettings.load()["game_key"] is None
        finally:
            if old is None:
                del os.environ["LOCALAPPDATA"]
            else:
                os.environ["LOCALAPPDATA"] = old


if __name__ == "__main__":
    import traceback

    funcs = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in funcs:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception:
            failed += 1
            print(f"FAIL {fn.__name__}")
            traceback.print_exc()
    print(f"\n{len(funcs) - failed}/{len(funcs)} passed")
    sys.exit(1 if failed else 0)
