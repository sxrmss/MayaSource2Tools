"""mayapy tests for FBX / OBJ model import and hero prop detection (loaded by run_tests.py)."""
import os
import shutil
import tempfile
import unittest

from maya import cmds


def _skinned_cube(name, joints, pos=(0, 0, 0)):
    m = cmds.polyCube(name=name, width=4, height=4, depth=4)[0]
    cmds.move(pos[0], pos[1], pos[2], m)
    cmds.skinCluster(joints, m, toSelectedBones=True, maximumInfluences=2)
    return m


class ImportTests(unittest.TestCase):
    def setUp(self):
        cmds.file(new=True, force=True)

    def _make_fbx(self, folder):
        """Blender-style rig: FBX-escaped names, skeleton under a x100 scaled group, a loose prop near the right hand,
        a colour texture whose stored path points to a folder that does not exist."""
        cmds.loadPlugin("fbxmaya", quiet=True)
        grp = cmds.group(empty=True, name="skeleton")
        cmds.select(clear=True)
        hips = cmds.joint(name="spine", position=(0, 1, 0))
        cmds.joint(name="head", position=(0, 1.6, 0))
        cmds.select(hips)
        cmds.joint(name="armuFBXASC046r", position=(-0.3, 1.4, 0))
        hand = cmds.joint(name="handFBXASC046r", position=(-0.7, 1.4, 0))
        cmds.parent(hips, grp)
        cmds.setAttr(grp + ".scale", 100, 100, 100)
        body = cmds.polyCube(name="body", width=60, height=160, depth=30)[0]
        cmds.move(0, 100, 0, body)
        cmds.skinCluster(["spine", "head", "armuFBXASC046r", "handFBXASC046r"], body, toSelectedBones=True)
        staff = cmds.polyCylinder(name="staff", radius=2, height=80)[0]
        hp = cmds.xform(hand, q=True, ws=True, t=True)
        cmds.move(hp[0] - 5, hp[1], hp[2], staff)
        tex_dir = os.path.join(folder, "textures")
        os.makedirs(tex_dir)
        from textures_tests import _write_png
        _write_png(os.path.join(tex_dir, "palette.png"))
        sh = cmds.shadingNode("lambert", asShader=True, name="pal_mat")
        f = cmds.shadingNode("file", asTexture=True)
        cmds.setAttr(f + ".fileTextureName", "C:/Users/someone_else/blender/palette.png", type="string")
        cmds.connectAttr(f + ".outColor", sh + ".color")
        sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name="pal_SG")
        cmds.connectAttr(sh + ".outColor", sg + ".surfaceShader")
        cmds.sets(body, staff, edit=True, forceElement=sg)
        path = os.path.join(folder, "model.fbx").replace("\\", "/")
        cmds.select(clear=True)
        cmds.file(path, force=True, exportAll=True, type="FBX export")
        return path

    def test_fbx_scene_import(self):
        from source2_tools.maya_io import maya_model_import as mmi
        tmp = tempfile.mkdtemp(prefix="s2_fbx_")
        try:
            path = self._make_fbx(tmp)
            cmds.file(new=True, force=True)
            cmds.select(clear=True)
            cmds.joint(name="head")                 # a hero joint with the same name is already in the scene
            msgs = []
            sc = mmi.load_scene(path, log=msgs.append)
            names = [b.name for b in sc.skeleton.bones]
            self.assertIn("armu.r", names)          # FBX escapes decoded
            self.assertIn("hand.r", names)
            self.assertEqual(len(names), 4, names)  # only the model's own skeleton
            w = {b.name: p[0] for b, p in zip(sc.skeleton.bones, sc.skeleton.world_transforms())}
            self.assertGreater(abs(w["hand.r"][1] - w["armu.r"][1]), 10.0)   # parent group scale kept (inches)
            staff = [m for m in sc.meshes if m.name.startswith("staff")][0]
            self.assertTrue(staff.weights and all(staff.weights))           # loose prop bound to a joint
            self.assertTrue(any("staff" in t and "hand.r" in t for t in msgs), msgs)
            tex = [m.textures.get("color", "") for m in sc.materials]
            self.assertTrue(any(t and os.path.isfile(t) and t.lower().startswith(tmp.lower()) for t in tex), tex)
            self.assertFalse(cmds.ls("s2import*:*"), "temporary nodes left behind")
            self.assertEqual(len(cmds.ls(type="joint")), 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_prop_meshes(self):
        from source2_tools.maya_io import hero_workflow as hw
        grp = cmds.group(empty=True, name="hero_hero")
        cmds.select(clear=True)
        sp = cmds.joint(name="spine_0")
        cmds.joint(name="pillow_0", position=(5, 0, 0))
        cmds.select(clear=True)
        cmds.joint(name="balloon_a_0", position=(-5, 0, 0))
        for nm, js in (("body", [sp]), ("pillow", ["pillow_0"]), ("balloon", ["balloon_a_0"])):
            m = _skinned_cube(nm, js)
            cmds.parent(m, grp)
            hw._set_str(cmds.ls(grp + "|" + nm, long=True)[0], hw.ATTR_MESH, nm)
        self.assertEqual(hw.prop_meshes(grp), {"pillow", "balloon"})


class OldMayaApiTests(unittest.TestCase):
    """Maya 2023 has no maya.api.OpenMayaAnim.MFnIkJoint: joints must be built and read without it."""

    def setUp(self):
        cmds.file(new=True, force=True)

    def test_joints_without_mfnikjoint(self):
        import math
        import maya.api.OpenMaya as om
        import maya.api.OpenMayaAnim as oma
        from source2_tools import scene
        from source2_tools.maya_io import convert, importer
        s, c = math.sin(math.radians(20)), math.cos(math.radians(20))
        sk = scene.Skeleton([scene.Bone("pelvis", -1, (0, 0, 40), (0, 0, s, c)),
                             scene.Bone("spine_0", 0, (0, 0, 10), (s, 0, 0, c))])
        saved = oma.__dict__.pop("MFnIkJoint", None)
        try:
            paths = importer.create_joints(sk)
            for b, p in zip(sk.bones, paths):
                self.assertEqual(cmds.nodeType(p), "joint")
                want = om.MQuaternion(*convert.quat_to_maya(b.rotation)).normal()
                got = importer.joint_orient(p)
                self.assertTrue(got.isEquivalent(want, 1e-5) or got.isEquivalent(want.negateIt(), 1e-5), (p, got))
                t = cmds.getAttr(p + ".translate")[0]
                for a, e in zip(t, convert.pos_to_maya(b.position)):
                    self.assertAlmostEqual(a, e, places=4)
            self.assertEqual(cmds.listRelatives(paths[1], parent=True, fullPath=True)[0], paths[0])
            self.assertEqual(cmds.getAttr(paths[0] + ".rotate")[0], (0.0, 0.0, 0.0))
        finally:
            if saved is not None:
                setattr(oma, "MFnIkJoint", saved)
