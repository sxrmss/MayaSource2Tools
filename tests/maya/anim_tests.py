"""mayapy tests for maya_io/anim.py (imported by run_tests.py after maya.standalone is initialised)."""
import math
import random
import time
import unittest

import maya.api.OpenMaya as om
from maya import cmds

from source2_tools import scene as S
from source2_tools.formats.gltf import NamedAnimation
from source2_tools.maya_io import anim, convert, importer


def _rand_quat(rng, mx=1.0):
    ax = [rng.uniform(-1, 1) for _ in range(3)]
    n = math.sqrt(sum(a * a for a in ax)) or 1.0
    ang = rng.uniform(-mx, mx) * math.pi
    s = math.sin(ang / 2)
    return S.quat_normalize((ax[0] / n * s, ax[1] / n * s, ax[2] / n * s, math.cos(ang / 2)))


def _skeleton(rng, n):
    names = ["root_motion", "pelvis", "spine_0", "spine_1", "arm_L", "hand_L", "leg_R", "foot_R"][:n]
    parents = [-1, 0, 1, 2, 3, 4, 1, 6][:n]
    sk = S.Skeleton()
    for nm, p in zip(names, parents):
        sk.bones.append(S.Bone(nm, p, (rng.uniform(-5, 5), rng.uniform(-5, 5), rng.uniform(0, 10)), _rand_quat(rng)))
    return sk


def _make_anim(rng, sk, nframes, name="t"):
    a = NamedAnimation(name=name, fps=30.0, bones=[b.name for b in sk.bones], parents=[b.parent for b in sk.bones],
                       duration=(nframes - 1) / 30.0)
    for _f in range(nframes):
        fr = S.AnimFrame()
        for i, b in enumerate(sk.bones):
            pos = (b.position[0] + rng.uniform(-1, 1), b.position[1] + rng.uniform(-1, 1),
                   b.position[2] + rng.uniform(-1, 1))
            fr.transforms[i] = (pos, _rand_quat(rng))
        a.frames.append(fr)
    return a


def _expected_world(sk, a, frame):
    tmp = S.Skeleton([S.Bone(b.name, b.parent, a.frames[frame].transforms[i][0], a.frames[frame].transforms[i][1])
                      for i, b in enumerate(sk.bones)])
    return tmp.world_transforms()


def _maya_world(joint):
    m = om.MMatrix(cmds.xform(joint, q=True, ws=True, matrix=True))
    t = om.MTransformationMatrix(m)
    tr = t.translation(om.MSpace.kWorld)
    q = t.rotation(asQuaternion=True)
    return (tr.x, tr.y, tr.z), (q.x, q.y, q.z, q.w)


class AnimTests(unittest.TestCase):
    def setUp(self):
        cmds.file(new=True, force=True)
        cmds.currentUnit(time="film")
        self.rng = random.Random(7)
        self.sk = _skeleton(self.rng, 8)
        res = importer.import_scene(S.Scene(skeleton=self.sk), {"meshes": False, "skin": False})
        self.joints = res["joints"]
        self.root = self.joints[0]

    def _check_world(self, a, frame, tol_p=1e-3, tol_q=1e-5, rotation_only=False):
        cmds.currentTime(1 + frame)
        exp = _expected_world(self.sk, a, frame)
        for i, b in enumerate(self.sk.bones):
            mp, mq = _maya_world(self.joints[i])
            ep, eq = exp[i]
            if not rotation_only:
                self.assertTrue(all(abs(x - y) < tol_p for x, y in zip(mp, convert.pos_to_maya(ep))),
                                "%s f%d pos %s != %s" % (b.name, frame, mp, convert.pos_to_maya(ep)))
            d = abs(sum(x * y for x, y in zip(mq, convert.quat_to_maya(eq))))
            self.assertAlmostEqual(d, 1.0, delta=tol_q, msg="%s f%d rot" % (b.name, frame))

    def test_game_mode_world_space(self):
        a = _make_anim(self.rng, self.sk, 6)
        st = anim.apply_animation(a, self.root, mode="game")
        self.assertEqual(st["joints"], 8)
        self.assertEqual(cmds.playbackOptions(q=True, min=True), 1)
        self.assertEqual(cmds.playbackOptions(q=True, max=True), 6)
        self.assertEqual(cmds.currentUnit(q=True, time=True), "ntsc")
        for f in range(6):
            self._check_world(a, f)

    def test_rotate_order(self):
        for j in self.joints:
            cmds.setAttr(j + ".rotateOrder", 5)  # zyx
        a = _make_anim(self.rng, self.sk, 5)
        anim.apply_animation(a, self.root, mode="game")
        for f in range(5):
            self._check_world(a, f)

    def test_rotation_only_keeps_bone_lengths(self):
        a = _make_anim(self.rng, self.sk, 4)
        bind = {j: cmds.getAttr(j + ".translate")[0] for j in self.joints}
        anim.apply_animation(a, self.root, mode="rotation_only")
        for f in range(4):
            cmds.currentTime(1 + f)
            for i, j in enumerate(self.joints):
                t = cmds.getAttr(j + ".translate")[0]
                if i == 0:
                    self.assertTrue(all(abs(x - y) < 1e-5 for x, y in zip(t, bind[j])))
                elif self.sk.bones[i].parent > 0:   # not a child of the root: bind length kept
                    ln = math.sqrt(sum(x * x for x in t))
                    bl = math.sqrt(sum(x * x for x in bind[j]))
                    self.assertAlmostEqual(ln, bl, places=4)
            self._check_world(a, f, rotation_only=True)

    def test_strip_root_motion(self):
        a = _make_anim(self.rng, self.sk, 5)
        anim.apply_animation(a, self.root, mode="game", strip_root_motion=True)
        t0 = cmds.getAttr(self.root + ".translate", time=1)[0]
        for f in range(1, 5):
            t = cmds.getAttr(self.root + ".translate", time=1 + f)[0]
            self.assertTrue(all(abs(x - y) < 1e-6 for x, y in zip(t, t0)))

    def test_clear_and_bind(self):
        a = _make_anim(self.rng, self.sk, 4)
        bind = {j: cmds.getAttr(j + ".translate")[0] for j in self.joints}
        anim.apply_animation(a, self.root)
        self.assertTrue(cmds.ls(type="animCurve"))
        anim.clear_animation(self.root)
        self.assertFalse(cmds.ls(type="animCurve"))
        for j in self.joints:
            self.assertTrue(all(abs(x - y) < 1e-5 for x, y in zip(cmds.getAttr(j + ".translate")[0], bind[j])))
            self.assertTrue(all(abs(x) < 1e-9 for x in cmds.getAttr(j + ".rotate")[0]))
        anim.apply_animation(a, self.root)
        self._check_world(a, 2)
        anim.go_to_bind(self.root)
        self.assertFalse(cmds.ls(type="animCurve"))

    def test_fit_skeleton_with_different_bind(self):
        """Other bind translations / jointOrients: game mode still lands exactly on the clip pose."""
        cmds.delete(self.root)
        fit = _skeleton(random.Random(99), 8)
        res = importer.import_scene(S.Scene(skeleton=fit), {"meshes": False, "skin": False})
        self.joints = res["joints"]
        a = _make_anim(self.rng, self.sk, 4)
        anim.apply_animation(a, res["joints"][0], mode="game")
        for f in range(4):
            self._check_world(a, f)

    def test_performance_196_bones_60_frames(self):
        cmds.file(new=True, force=True)
        rng = random.Random(3)
        sk = S.Skeleton()
        for i in range(196):
            sk.bones.append(S.Bone("b%d" % i, -1 if i == 0 else (i - 1 if i % 7 else max(0, i - 5)),
                                   (1.0, rng.uniform(-1, 1), 0.0), _rand_quat(rng, 0.2)))
        res = importer.import_scene(S.Scene(skeleton=sk), {"meshes": False, "skin": False})
        a = _make_anim(rng, sk, 60)
        t = time.time()
        anim.apply_animation(a, res["joints"][0])
        dt = time.time() - t
        print("apply 196 bones x 60 frames: %.2fs" % dt)
        self.assertLess(dt, 5.0)

    def test_find_skeletons(self):
        grp = cmds.group(self.root, name="necro_hero")
        cmds.addAttr(grp, longName="s2_hero_codename", dataType="string")
        cmds.setAttr(grp + ".s2_hero_codename", "necro", type="string")
        found = anim.find_skeletons()
        self.assertTrue(found and found[0][2] == "hero")

    def test_find_skeletons_fit_lists_only_top_joint(self):
        # every joint of a fitted skeleton ends in _fit: the browser must offer the skeleton once, not per joint
        cmds.select(clear=True)
        top = cmds.joint(name="pelvis_fit")
        cmds.joint(name="spine_0_fit")
        cmds.joint(name="neck_0_fit")
        cmds.select(clear=True)
        fits = [f for f in anim.find_skeletons() if f[2] == "fit"]
        self.assertEqual([f[1].split("|")[-1] for f in fits], ["pelvis_fit"])
        cmds.delete(top)
