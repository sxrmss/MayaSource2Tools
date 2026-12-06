"""mayapy tests for the Source2 shelf commands (ui/commands.py), display helpers and the shelf description.

Imported by run_tests.py after maya.standalone is initialised.  The shelf / menu builders are no-ops in batch.
"""
import os
import re
import struct
import unittest

from maya import cmds

from source2_tools.maya_io import display, exporter
from source2_tools.ui import commands, menu, shelf

import rig_tests as rt
import synth

ICON_DIR = os.path.join(synth.ROOT, "source2_tools", "icons")


def _png_size(path):
    with open(path, "rb") as fh:
        head = fh.read(24)
    assert head[:8] == b"\x89PNG\r\n\x1a\n", path
    return struct.unpack(">II", head[16:24])


class ShelfDescriptionTests(unittest.TestCase):
    def test_builders_are_noops_in_batch(self):
        self.assertIsNone(shelf.build_shelf())
        self.assertFalse(shelf.remove_shelf())
        self.assertIsNone(shelf.save_shelf_file())
        self.assertIsNone(menu.build_menu())
        shelf.build_when_ready()      # must not raise
        from source2_tools.ui import update
        self.assertIsNone(update.check_on_startup())   # no network check in batch mode
        self.assertTrue(callable(menu.check_for_updates))

    def test_every_button_has_command_and_icons(self):
        names = [b.name for b in shelf.all_buttons()]
        self.assertEqual(len(names), len(set(names)))
        for b in shelf.all_buttons():
            for stmt in (b.cmd, b.dbl) + tuple(o.cmd for o in b.options):
                if not stmt:
                    continue
                m = re.match(r"c\.(\w+)\(", stmt)
                self.assertTrue(m, stmt)
                self.assertTrue(callable(getattr(commands, m.group(1), None)), stmt)
            self.assertEqual(_png_size(os.path.join(ICON_DIR, "source2_%s.png" % b.name)), (32, 32), b.name)
            self.assertEqual(_png_size(os.path.join(ICON_DIR, "source2_%s@2x.png" % b.name)), (64, 64), b.name)

    def test_layout_order_and_groups(self):
        self.assertEqual([g for g, _ in shelf.LAYOUT],
                         ["Setup", "Import", "Rig", "Weights", "Check", "Animate", "Build"])
        self.assertEqual([b.name for b in shelf.all_buttons()][:4], ["settings", "hub", "import_hero", "import_model"])

    def test_options_roundtrip(self):
        commands.set_bind_method("auto")
        self.assertEqual(commands.get_option("s2_bind_method"), "auto")
        commands.set_bind_method("retarget")
        commands.set_prune_threshold(0.05)
        self.assertAlmostEqual(commands.get_option("s2_prune_threshold"), 0.05)
        commands.set_prune_threshold(0.02)
        commands.set_option("s2_import_fit", 0)
        self.assertEqual(commands.get_option("s2_import_fit"), 0)
        commands.set_option("s2_import_fit", 1)


class CommandTests(unittest.TestCase):
    def setUp(self):
        cmds.file(new=True, force=True)
        self.hero = rt.make_hero()
        self.custom = rt.make_custom()

    def _fit_and_bind(self):
        r = commands.fit_skeleton()
        self.assertTrue(cmds.objExists(r["root"]))
        return r, commands.bind("retarget")

    def test_errors_are_raised_not_swallowed_in_batch(self):
        cmds.file(new=True, force=True)
        with self.assertRaises(commands.UserError):
            commands.fit_skeleton()
        with self.assertRaises(commands.UserError):
            commands.bind()
        with self.assertRaises(commands.UserError):
            commands.mirror_lr()

    def test_import_model_fbx_without_hero(self):
        # with no hero in the scene the MODEL button imports as authored; FBX must work there too, not only .mdl
        import tempfile
        cmds.file(new=True, force=True)
        if not cmds.pluginInfo("fbxmaya", query=True, loaded=True):
            cmds.loadPlugin("fbxmaya", quiet=True)
        path = os.path.join(tempfile.mkdtemp(prefix="s2t_fbx_"), "cube.fbx").replace("\\", "/")
        cmds.select(cmds.polyCube(name="fbxCube")[0])
        cmds.file(path, force=True, exportSelected=True, type="FBX export")
        cmds.file(new=True, force=True)
        self.assertIsNone(commands.hero_group(False))
        res = commands.import_model(path=path)
        self.assertEqual(len(res["meshes"]), 1)
        self.assertEqual(len(menu.import_path(path)["meshes"]), 1)

    def test_fit_skeleton_autofits(self):
        r = commands.fit_skeleton()
        self.assertTrue(r["created"])
        self.assertIsNotNone(r["fit"])
        self.assertGreater(r["fit"]["mapped"], 10)
        again = commands.fit_skeleton()
        self.assertFalse(again["created"])
        # create only
        cmds.delete(r["root"])
        only = commands.fit_skeleton(auto=False)
        self.assertIsNone(only["fit"])

    def test_bind_all_methods_and_validate(self):
        r, b = self._fit_and_bind()
        self.assertTrue(b["group"])
        self.assertEqual(b["method"], "retarget")
        self.assertTrue(commands.swap_group())
        for m in b["meshes"]:
            self.assertTrue(exporter.find_skin_cluster(m))
        issues = commands.validate(show=False)
        self.assertIsInstance(issues, list)
        self.assertFalse([i for i in issues if i[0] == "error" and "bone" in i[1].lower() and "hero" in i[1].lower()],
                         issues)
        commands.rebind()

    def test_bind_hero_transfer_and_auto(self):
        commands.fit_skeleton()
        for method in ("hero_transfer", "auto"):
            res = commands.bind(method)
            self.assertEqual(res["method"], method)
            self.assertTrue(res["meshes"])

    def test_mirror_reset_snap(self):
        r = commands.fit_skeleton()
        self.assertGreater(commands.mirror_lr(), 0)
        self.assertGreater(commands.mirror_rl(), 0)
        names = {j.split("|")[-1]: j for j in cmds.listRelatives(r["root"], allDescendents=True, type="joint",
                                                                 fullPath=True)}
        j = [n for n in names if n.startswith("head")][0]
        cmds.select(names[j], replace=True)
        self.assertEqual(commands.reset_joint(), [cmds.ls(names[j], long=True)[0]])
        cmds.select(names[j], replace=True)
        mesh = self.custom["meshes"][0]
        cmds.select(names[j], mesh + ".vtx[0:2]", replace=True)
        c = commands.snap_joint()
        self.assertEqual(len(c), 3)
        cmds.select(clear=True)
        with self.assertRaises(commands.UserError):
            commands.reset_joint()

    def test_weight_buttons(self):
        r, b = self._fit_and_bind()
        m = b["meshes"][0]
        cmds.select(m + ".vtx[0:5]", replace=True)
        self.assertEqual(commands.smooth_weights(), 6)
        self.assertEqual(len(commands.copy_weights()) > 0, True)
        cmds.select(m + ".vtx[6:8]", replace=True)
        commands.paste_weights()
        cmds.select(m, replace=True)
        commands.prune_weights(0.05)
        commands.prune_weights()
        commands.mirror_weights("L->R")
        commands.mirror_weights()
        cmds.select(m + ".vtx[0:3]", replace=True)
        commands.hammer_weights()
        cmds.select(clear=True)
        self.assertEqual(commands._skinned_mesh(), cmds.ls(m, long=True)[0])    # falls back to the swap group

    def test_bind_pose_button(self):
        commands.fit_skeleton()
        j = cmds.ls(type="joint")[0]
        cmds.select(j, replace=True)
        self.assertGreater(commands.bind_pose(), 0)
        cmds.select(clear=True)
        self.assertGreater(commands.bind_pose(), 0)

    def test_list_installed_mods_without_deadlock(self):
        self.assertIsInstance(commands.list_installed_mods(), list)


class HelperBoneTests(unittest.TestCase):
    def setUp(self):
        cmds.file(new=True, force=True)
        self.hero = rt.make_hero()

        # helpers that never skin: a named weapon target, and an unnamed joint at the origin far from its parent
        hand = self._by_name("hand_L")
        cmds.select(clear=True)
        self.extra = []
        for nm in ("weapon_target_extra", "mystery_bone"):
            j = cmds.joint(name=nm)
            j = cmds.parent(j, hand)[0]
            cmds.xform(j, worldSpace=True, translation=(0, 0, 0))
            self.extra.append(j)

    def _by_name(self, name):
        return [j for j in cmds.ls(type="joint", long=True) if j.split("|")[-1].endswith(name)][0]

    def test_classify_and_toggle(self):
        helpers = [h.split("|")[-1] for h in display.classify_helper_joints()]
        self.assertTrue(any("weapon_target_extra" in h for h in helpers), helpers)
        self.assertTrue(any("mystery_bone" in h for h in helpers), helpers)
        self.assertFalse(any(h.endswith("head") or "arm_upper" in h or h.endswith("pelvis") for h in helpers),
                         helpers)
        wj = self._by_name("weapon_target_extra")
        res = display.toggle_helper_bones()
        self.assertTrue(res["hidden"])
        self.assertEqual(cmds.getAttr(wj + ".drawStyle"), 2)
        self.assertEqual(cmds.getAttr(self._by_name("head") + ".drawStyle"), 0)
        res = display.toggle_helper_bones()
        self.assertFalse(res["hidden"])
        self.assertEqual(cmds.getAttr(wj + ".drawStyle"), 0)

    def test_skinned_joint_named_like_helper_is_kept(self):
        # a joint that skins vertices must never be hidden, even with a helper-like name
        j = self._by_name("hand_L")
        cmds.rename(j, "aim_hand_L")
        sc = exporter.find_skin_cluster(self.hero["meshes"][0])
        infl = cmds.ls(cmds.skinCluster(sc, query=True, influence=True), long=True)
        self.assertTrue(any(i.endswith("aim_hand_L") for i in infl))
        helpers = display.classify_helper_joints()
        self.assertFalse(any(h.endswith("aim_hand_L") for h in helpers))

    def test_hide_parks_on_parent_and_export_uses_real_position(self):
        wj = self._by_name("weapon_target_extra")
        hand = self._by_name("hand_L")
        real = cmds.xform(wj, query=True, worldSpace=True, translation=True)
        display.toggle_helper_bones()
        parked = cmds.xform(wj, query=True, worldSpace=True, translation=True)
        hand_p = cmds.xform(hand, query=True, worldSpace=True, translation=True)
        self.assertTrue(all(abs(a - b) < 1e-4 for a, b in zip(parked, hand_p)), (parked, hand_p))  # no long line
        sc = exporter.export_scene(meshes=self.hero["meshes"], options={"selection": False})
        bi = sc.skeleton.index("weapon_target_extra")
        self.assertGreaterEqual(bi, 0)
        from source2_tools.maya_io import convert
        wpos = sc.skeleton.world_transforms()[bi][0]
        m = convert.pos_to_maya(wpos)
        self.assertTrue(all(abs(a - b) < 1e-2 for a, b in zip(m, real)), (m, real))       # exported at real spot
        self.assertTrue(display.is_parked(wj))                                              # still hidden after export
        display.toggle_helper_bones()                                                       # show again
        back = cmds.xform(wj, query=True, worldSpace=True, translation=True)
        self.assertTrue(all(abs(a - b) < 1e-4 for a, b in zip(back, real)), (back, real))
        self.assertFalse(display.is_parked(wj))

    def test_bind_unparks_helpers_first(self):
        from source2_tools.maya_io import skin_tools
        wj = self._by_name("weapon_target_extra")
        real = cmds.xform(wj, query=True, worldSpace=True, translation=True)
        display.toggle_helper_bones()
        self.assertTrue(display.is_parked(wj))
        rec = skin_tools.capture_skin(self.hero["meshes"][0])
        skin_tools.remove_skin(self.hero["meshes"][0])
        skin_tools.restore_skin(self.hero["meshes"][0], rec)
        self.assertFalse(display.is_parked(wj))
        now = cmds.xform(wj, query=True, worldSpace=True, translation=True)
        self.assertTrue(all(abs(a - b) < 1e-4 for a, b in zip(now, real)), (now, real))

    def test_command_button(self):
        res = commands.hide_helper_bones()
        self.assertGreaterEqual(res["count"], 1)
        self.assertTrue(res["hidden"])


class IconScriptTests(unittest.TestCase):
    def test_script_exists(self):
        p = os.path.join(synth.ROOT, "tools", "make_icons.py")
        self.assertTrue(os.path.isfile(p))
        self.assertIn("def build_all", open(p, encoding="utf-8").read())
