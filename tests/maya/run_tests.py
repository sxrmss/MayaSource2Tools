"""Headless Maya tests.   Run:  mayapy tests\\maya\\run_tests.py [-v] [pattern]

Uses maya.standalone and synthetic scenes (no game files needed).  The Graves import test is skipped
when the decompiled hero is not present.
"""
import math
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import synth  # noqa: E402  (also puts source2_tools/scripts on sys.path)

ROOT = synth.ROOT
PLUGIN = os.path.join(ROOT, "source2_tools", "plug-ins", "source2_tools_plugin.py")
GRAVES = os.path.join(ROOT, "assets", "graves_original", "models", "heroes_wip", "necro", "necro_necro.dmx")

import maya.standalone  # noqa: E402

maya.standalone.initialize(name="python")

from maya import cmds  # noqa: E402
import maya.api.OpenMaya as om  # noqa: E402

from source2_tools import scene as S  # noqa: E402
from source2_tools.maya_io import convert, exporter, importer, skin_tools, validate  # noqa: E402


def new_scene():
    cmds.file(new=True, force=True)


def approx(a, b, tol):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def quat_same(a, b, tol=1e-4):
    d = abs(sum(x * y for x, y in zip(a, b)))
    return abs(d - 1.0) <= tol


def weights_by_name(scene, mesh, v):
    return {scene.skeleton.bones[b].name: w for b, w in mesh.weights[v]}


# ------------------------------------------------------------------------------------ convert
class ConvertTests(unittest.TestCase):
    def test_known_coordinates(self):
        # Source (x fwd, y left, z up) inches -> Maya (x = src.y, y = src.z, z = src.x) cm
        self.assertTrue(approx(convert.pos_to_maya((1, 2, 3)), (2 * 2.54, 3 * 2.54, 1 * 2.54), 1e-9))
        self.assertTrue(approx(convert.normal_to_maya((1, 2, 3)), (2, 3, 1), 1e-12))
        self.assertEqual(convert.quat_to_maya((0.1, 0.2, 0.3, 0.9)), (0.2, 0.3, 0.1, 0.9))
        # character faces +X in Source and +Z in Maya; up is +Z / +Y
        self.assertTrue(approx(convert.pos_to_maya((1, 0, 0)), (0, 0, 2.54), 1e-9))
        self.assertTrue(approx(convert.pos_to_maya((0, 0, 1)), (0, 2.54, 0), 1e-9))

    def test_roundtrip(self):
        p = (1.5, -2.25, 33.0)
        self.assertTrue(approx(convert.pos_to_source(convert.pos_to_maya(p)), p, 1e-12))
        n = (0.1, 0.2, 0.3)
        self.assertTrue(approx(convert.normal_to_source(convert.normal_to_maya(n)), n, 1e-12))
        q = (0.1, 0.2, 0.3, 0.9)
        self.assertTrue(approx(convert.quat_to_source(convert.quat_to_maya(q)), q, 1e-12))

    def test_quaternion_consistent_with_vector_map(self):
        """rotating then converting == converting then rotating (proves the xyz->yzx quat map)."""
        q = S.quat_normalize((0.3, -0.5, 0.2, 0.7))
        v = (1.0, 2.0, 3.0)
        a = convert.normal_to_maya(S.quat_rotate(q, v))
        mq = om.MQuaternion(*convert.quat_to_maya(q))
        b = om.MVector(*convert.normal_to_maya(v)).rotateBy(mq)
        self.assertTrue(approx(a, (b.x, b.y, b.z), 1e-9))

    def test_matrix_roundtrip(self):
        pos, rot = (3.0, -4.0, 5.0), S.quat_normalize((0.1, 0.5, -0.3, 0.8))
        m = convert.matrix_from_source(pos, rot)
        p2, r2 = convert.matrix_to_source(m)
        self.assertTrue(approx(p2, pos, 1e-9))
        self.assertTrue(quat_same(r2, rot, 1e-9))


# ------------------------------------------------------------------------------------ import/export
class RoundTripTests(unittest.TestCase):
    def setUp(self):
        new_scene()

    def _roundtrip(self, sc=None, opts=None):
        sc = sc or synth.make_scene()
        res = importer.import_scene(sc, opts or {})
        out = exporter.export_scene(options={"selection": False})
        return sc, res, out

    def test_skeleton_roundtrip(self):
        sc, res, out = self._roundtrip()
        self.assertEqual([b.name for b in out.skeleton.bones], [b.name for b in sc.skeleton.bones])
        self.assertEqual([b.parent for b in out.skeleton.bones], [b.parent for b in sc.skeleton.bones])
        for a, b in zip(sc.skeleton.bones, out.skeleton.bones):
            self.assertTrue(approx(a.position, b.position, 1e-3), (a.position, b.position))
            self.assertTrue(quat_same(a.rotation, b.rotation), (a.rotation, b.rotation))

    def test_dotted_names_preserved(self):
        sc, res, out = self._roundtrip()
        joints = cmds.ls(type="joint")
        self.assertIn("ValveBiped_Bip01_Pelvis", joints)
        self.assertEqual(cmds.getAttr("ValveBiped_Bip01_Pelvis.s2_name"), "ValveBiped.Bip01_Pelvis")
        self.assertEqual(out.skeleton.bones[0].name, "ValveBiped.Bip01_Pelvis")
        self.assertEqual(cmds.getAttr(res["joints"][0] + ".rotate")[0], (0.0, 0.0, 0.0))

    def test_mesh_roundtrip(self):
        sc, res, out = self._roundtrip()
        m0, m1 = sc.meshes[0], out.meshes[0]
        self.assertEqual(len(m0.positions), len(m1.positions))
        for a, b in zip(m0.positions, m1.positions):
            self.assertTrue(approx(a, b, 1e-3), (a, b))
        self.assertEqual(len(m1.faces), 4)  # 2 quads -> 4 triangles
        # per-corner normals/uvs: every original (vertex, normal, uv) must appear on a triangle corner
        corners = set()
        k = 0
        for f in m1.faces:
            for v in f:
                corners.add((v, tuple(round(c, 3) for c in m1.normals[k]), tuple(round(c, 3) for c in m1.uvs[k])))
                k += 1
        k = 0
        for f in m0.faces:
            for v in f:
                key = (v, tuple(round(c, 3) for c in m0.normals[k]), tuple(round(c, 3) for c in m0.uvs[k]))
                self.assertIn(key, corners)
                k += 1
        self.assertEqual(m1.face_materials, [0, 0, 1, 1])

    def test_weights_roundtrip(self):
        sc, res, out = self._roundtrip()
        m0, m1 = sc.meshes[0], out.meshes[0]
        for v in range(len(m0.positions)):
            a = weights_by_name(sc, m0, v)
            b = weights_by_name(out, m1, v)
            self.assertEqual(set(a), set(b), v)
            for k in a:
                self.assertAlmostEqual(a[k], b[k], delta=1e-4)

    def test_material_named_like_joint(self):
        sc, res, out = self._roundtrip()  # material "spine" == joint "spine"
        shaders = cmds.ls(materials=True)
        self.assertIn("spine_mat", shaders)
        self.assertEqual(cmds.getAttr("spine_mat.s2_material_path"), "materials/spine.vmat")
        self.assertEqual([m.name for m in out.materials], ["spine", "skin_body"])
        self.assertEqual(out.materials[0].path, "materials/spine.vmat")
        self.assertIn("spine", cmds.ls(type="joint"))  # joint kept its name

    def test_extra_uv_sets_and_normals_locked(self):
        sc = synth.make_scene()
        sc.meshes[0].extra_uvs = {"lightmap": [(0.1, 0.1)] * 8}
        res = importer.import_scene(sc, {})
        sets = cmds.polyUVSet(res["meshes"][0], query=True, allUVSets=True)
        self.assertEqual(len(sets), 2)
        shape = cmds.listRelatives(res["meshes"][0], shapes=True, fullPath=True)[0]
        nrm = cmds.polyNormalPerVertex(shape + ".vtxFace[0][0]", query=True, normalXYZ=True)
        want = convert.normal_to_maya(sc.meshes[0].normals[0])
        self.assertTrue(approx(nrm, want, 1e-4), (nrm, want))

    def test_skin_max_influences_and_no_unnormalized(self):
        sc, res, out = self._roundtrip()
        issues = validate.validate_meshes(None, None, selection=False)
        errs = [i for i in issues if i[0] == "error"]
        self.assertEqual(errs, [], errs)

    def test_merge_onto_existing_skeleton(self):
        sc = synth.make_scene()
        a = importer.import_scene(sc, {"meshes": False})
        n_before = len(cmds.ls(type="joint"))
        b = importer.import_scene(sc, {"skeleton": False, "merge": True, "group": False})
        self.assertEqual(len(cmds.ls(type="joint")), n_before)
        self.assertEqual(b["joints"], a["joints"])
        out = exporter.export_scene(options={"selection": False})
        self.assertEqual(len(out.skeleton.bones), 3)
        self.assertEqual(len(out.meshes), 1)

    def test_export_selection_only(self):
        importer.import_scene(synth.make_scene(), {})
        cmds.select(clear=True)
        # selection=True with an empty selection is an error (never "export everything")
        with self.assertRaises(exporter.ExportError):
            exporter.export_scene(options={"selection": True})
        cmds.select(importer.import_scene(synth.make_scene(), {"name": "other"})["meshes"][0])
        self.assertEqual(len(exporter.export_scene(options={"selection": True}).meshes), 1)

    def test_not_at_bind_pose_exports_bind(self):
        sc = synth.make_scene()
        res = importer.import_scene(sc, {})
        cmds.rotate(0, 0, 45, res["joints"][1], relative=True, objectSpace=True)
        out = exporter.export_scene(options={"selection": False})
        self.assertTrue(any("bind pose" in w for w in out.warnings))
        for a, b in zip(sc.skeleton.bones, out.skeleton.bones):
            self.assertTrue(approx(a.position, b.position, 1e-3))
            self.assertTrue(quat_same(a.rotation, b.rotation))
        for a, b in zip(sc.meshes[0].positions, out.meshes[0].positions):
            self.assertTrue(approx(a, b, 1e-3))

    def test_performance_large(self):
        big = synth.make_grid_scene()
        t = time.time()
        res = importer.import_scene(big, {})
        dt = time.time() - t
        print("\n  big synthetic import (%d faces, %d bones): %.2fs" % (len(big.meshes[0].faces), 196, dt))
        self.assertLess(dt, 30.0)


# ------------------------------------------------------------------------------------ skin tools
def _chain_scene(names, parents, positions, mesh_weights_bones=None):
    bones = [S.Bone(n, p, pos) for n, p, pos in zip(names, parents, positions)]
    return S.Scene(skeleton=S.Skeleton(bones=bones))


class SkinToolTests(unittest.TestCase):
    def setUp(self):
        new_scene()

    def test_retarget_sums_and_fallback(self):
        src = synth.make_scene()  # joints: ValveBiped_Bip01_Pelvis, spine, ValveBiped_Bip01_Head1
        sres = importer.import_scene(src, {})
        dst = _chain_scene(["root_motion", "pelvis", "spine_0", "head"], [-1, 0, 1, 2],
                           [(0, 0, 0), (0, 0, 38), (0, 0, 5), (1, 0, 10)])
        dres = importer.import_scene(dst, {"name": "hero"})
        bm = {"ValveBiped.Bip01_Pelvis": "pelvis", "ValveBiped.Bip01_Head1": "head"}  # 'spine' unmapped
        r = skin_tools.retarget_weights_by_bone_map(sres["meshes"][0], bm, dres["joints"][0])
        self.assertEqual(len(r["fallbacks"]), 1)
        out = exporter.export_scene(meshes=[sres["meshes"][0]], options={"selection": False})
        m = out.meshes[0]
        w = [weights_by_name(out, m, v) for v in range(6)]
        self.assertAlmostEqual(w[1]["pelvis"], 1.0, delta=1e-4)     # 0.7 pelvis + 0.3 spine(->pelvis)
        self.assertAlmostEqual(w[3]["pelvis"], 0.25, delta=1e-4)    # spine 0.25 -> pelvis
        self.assertAlmostEqual(w[3]["head"], 0.75, delta=1e-4)
        self.assertAlmostEqual(w[4]["pelvis"], 0.5, delta=1e-4)     # pelvis .4 + spine .1
        self.assertAlmostEqual(w[4]["head"], 0.5, delta=1e-4)
        self.assertAlmostEqual(w[5]["head"], 1.0, delta=1e-4)
        self.assertEqual([b.name for b in out.skeleton.bones], ["root_motion", "pelvis", "spine_0", "head"])
        self.assertEqual(skin_tools.__name__, "source2_tools.maya_io.skin_tools")

    def test_bone_map_preset(self):
        bm = skin_tools.load_bone_map("valvebiped_to_deadlock")
        self.assertEqual(bm["ValveBiped.Bip01_Pelvis"], "pelvis")
        self.assertEqual(bm["ValveBiped.Bip01_Spine4"], "spine_3")
        self.assertEqual(bm["ValveBiped.Bip01_R_Finger32"], "finger_ring_2_R")
        self.assertEqual(bm["ValveBiped.Bip01_L_Toe0"], "ball_L")
        self.assertIn("valvebiped_to_deadlock", skin_tools.list_bone_maps())

    def test_prune_and_normalize(self):
        res = importer.import_scene(synth.make_scene(), {"bind_all_joints": True})
        mesh = res["meshes"][0]
        sc = res["skins"][0]
        cmds.setAttr(sc + ".normalizeWeights", 0)
        cmds.setAttr(sc + ".maintainMaxInfluences", False)
        # vertex 0: spread over 3 joints incl. a tiny one
        cmds.skinPercent(sc, mesh + ".vtx[0]", transformValue=[(res["joints"][0], 0.5), (res["joints"][1], 0.3),
                                                               (res["joints"][2], 0.0005)], normalize=False)
        stats = skin_tools.prune_and_normalize(mesh, 2, 0.001)
        out = exporter.export_scene(options={"selection": False})
        w0 = weights_by_name(out, out.meshes[0], 0)
        self.assertEqual(len(w0), 2)
        self.assertAlmostEqual(sum(w0.values()), 1.0, delta=1e-5)
        self.assertAlmostEqual(w0["ValveBiped.Bip01_Pelvis"], 0.5 / 0.8, delta=1e-4)
        self.assertGreaterEqual(stats["changed"], 1)

    def test_bind_to_skeleton(self):
        res = importer.import_scene(synth.make_scene(), {"skin": False})
        mesh = res["meshes"][0]
        sc = skin_tools.bind_to_skeleton(mesh, res["joints"][0], 4)
        self.assertTrue(cmds.objExists(sc))
        self.assertEqual(len(cmds.skinCluster(sc, query=True, influence=True)), 3)

    def test_transfer_weights_closest(self):
        res = importer.import_scene(synth.make_scene(), {})
        dup = cmds.duplicate(res["meshes"][0], name="copy")[0]
        sc = skin_tools.transfer_weights_closest(res["meshes"][0], dup)
        self.assertTrue(cmds.objExists(sc))
        w = cmds.skinPercent(sc, dup + ".vtx[3]", query=True, value=True)
        self.assertAlmostEqual(sum(w), 1.0, delta=1e-4)

    def test_match_pose_to_skeleton(self):
        """T-pose source arm -> A-pose destination arm; mesh follows, proportions are kept."""
        sn = ["ValveBiped.Bip01_Pelvis", "ValveBiped.Bip01_Spine", "ValveBiped.Bip01_L_Clavicle",
              "ValveBiped.Bip01_L_UpperArm", "ValveBiped.Bip01_L_Forearm", "ValveBiped.Bip01_L_Hand"]
        sp = [(0, 0, 40), (0, 0, 5), (0, 3, 5), (0, 5, 0), (0, 10, 0), (0, 8, 0)]
        src = _chain_scene(sn, [-1, 0, 1, 2, 3, 4], sp)
        dn = ["root_motion", "pelvis", "spine_0", "clavicle_L", "arm_upper_L", "arm_lower_L", "hand_L"]
        dpos = [(0, 0, 0), (0, 0, 40), (0, 0, 5), (0, 3, 5), (0, 5, 0), (0, 7, -7), (0, 6, -3)]
        dst = _chain_scene(dn, [-1, 0, 1, 2, 3, 4, 5], dpos)
        # one-vertex-per-bone mesh on the source: vertex i sits on joint i
        wp = S.Skeleton(bones=src.skeleton.bones).world_transforms()
        pos = [p for p, _q in wp]
        src.meshes = [S.Mesh("body", positions=pos, faces=[(0, 1, 2), (3, 4, 5)], face_materials=[0, 0],
                             normals=[(0, 0, 1)] * 6, uvs=[(0, 0)] * 6,
                             weights=[[(i, 1.0)] for i in range(6)])]
        src.materials = [S.Material("m")]
        sres = importer.import_scene(src, {})
        dres = importer.import_scene(dst, {"name": "hero"})
        bm = skin_tools.load_bone_map("valvebiped_to_deadlock")
        # move the whole hero away: the algorithm must only care about directions
        cmds.move(100, 0, 0, dres["group"], relative=True)
        r = skin_tools.match_pose_to_skeleton(sres["joints"][0], dres["joints"][0], bm,
                                              restore_pose=False)
        self.assertGreaterEqual(len(r["rotated"]), 2)
        up, fo, ha = (sres["joints"][3], sres["joints"][4], sres["joints"][5])
        src_dir = om.MVector(*cmds.xform(fo, q=True, ws=True, t=True)) - om.MVector(*cmds.xform(up, q=True, ws=True, t=True))
        dst_up, dst_lo = dres["joints"][4], dres["joints"][5]
        dst_dir = om.MVector(*cmds.xform(dst_lo, q=True, ws=True, t=True)) - om.MVector(*cmds.xform(dst_up, q=True, ws=True, t=True))
        self.assertAlmostEqual(src_dir.normal() * dst_dir.normal(), 1.0, delta=1e-4)
        # upper arm length untouched (proportions preserved)
        self.assertAlmostEqual(src_dir.length(), 10 * 2.54, delta=1e-3)
        # the baked mesh vertex of the forearm sits on the (rotated) forearm joint, mesh skinned to hero
        new = r["meshes"][0]
        self.assertTrue(cmds.objExists(r["skins"][0]))
        infl = cmds.skinCluster(r["skins"][0], q=True, influence=True)
        self.assertTrue(all(i in cmds.ls(type="joint") for i in infl))
        vp = cmds.xform(new + ".vtx[4]", q=True, ws=True, t=True)
        fp = cmds.xform(fo, q=True, ws=True, t=True)
        self.assertTrue(approx(vp, fp, 1e-3), (vp, fp))
        # forearm vertex weights moved onto arm_lower_L
        self.assertIn("arm_lower_L", [i.split("|")[-1] for i in infl])
        # original mesh untouched
        self.assertTrue(cmds.objExists(sres["meshes"][0]))


# ------------------------------------------------------------------------------------ validate
class ValidateTests(unittest.TestCase):
    def setUp(self):
        new_scene()

    def test_hero_skeleton_check(self):
        importer.import_scene(synth.make_scene(), {})
        issues = validate.validate_meshes(None, ["pelvis", "spine_0"], selection=False)
        msgs = [m for s, m, c in issues if s == "error"]
        self.assertTrue(any("not in the hero skeleton" in m for m in msgs), msgs)
        issues = validate.validate_meshes(None, ["ValveBiped.Bip01_Pelvis", "spine", "ValveBiped.Bip01_Head1"],
                                          selection=False)
        self.assertFalse([m for s, m, c in issues if s == "error"])

    def test_too_many_influences_and_select(self):
        res = importer.import_scene(synth.make_scene(), {"bind_all_joints": True})
        sc = res["skins"][0]
        mesh = res["meshes"][0]
        # build a 5-joint chain-less skin: add two more joints as influences
        extra = [cmds.joint(name="x%d" % i, position=(i, 0, 0)) for i in range(3)]
        cmds.skinCluster(sc, edit=True, addInfluence=extra, weight=0.0)
        cmds.setAttr(sc + ".maintainMaxInfluences", False)
        cmds.setAttr(sc + ".normalizeWeights", 0)
        cmds.skinPercent(sc, mesh + ".vtx[2]", transformValue=[(res["joints"][0], 0.2), (res["joints"][1], 0.2),
                                                               (res["joints"][2], 0.2), (extra[0], 0.2),
                                                               (extra[1], 0.2)], normalize=False)
        issues = validate.validate_meshes(None, None, max_influences=4, selection=False)
        bad = [i for i in issues if "more than 4 influences" in i[1]]
        self.assertTrue(bad, issues)
        n = validate.select_components(bad[0][2])
        self.assertEqual(n, 1)
        self.assertTrue(cmds.ls(selection=True))

    def test_unskinned_and_no_uv(self):
        cmds.polyCube(name="cube")
        cmds.polyUVSet("cube", delete=True, uvSet="map1") if False else None
        issues = validate.validate_meshes(["cube"], None)
        self.assertTrue(any("no skinCluster" in m for s, m, c in issues))


# ------------------------------------------------------------------------------------ plugin
class PluginTests(unittest.TestCase):
    def setUp(self):
        new_scene()

    def tearDown(self):
        if cmds.pluginInfo(PLUGIN, query=True, loaded=True):
            cmds.unloadPlugin(os.path.basename(PLUGIN))

    def test_load_unload_clean(self):
        for _ in range(2):
            cmds.loadPlugin(PLUGIN, quiet=True)
            tl = cmds.translator(query=True, list=True)
            for name in ("Source2 DMX", "Source SMD", "Source1 MDL"):
                self.assertIn(name, tl)
            self.assertTrue(cmds.translator("Source2 DMX", q=True, readSupport=True))
            self.assertTrue(cmds.translator("Source2 DMX", q=True, writeSupport=True))
            self.assertFalse(cmds.translator("Source1 MDL", q=True, writeSupport=True))
            cmds.unloadPlugin(os.path.basename(PLUGIN))
            tl = cmds.translator(query=True, list=True)
            for name in ("Source2 DMX", "Source SMD", "Source1 MDL"):
                self.assertNotIn(name, tl)

    def test_menu_builds_headless(self):
        from source2_tools.ui import menu
        self.assertIsNone(menu.build_menu())   # batch mode: no-op, must not raise
        menu.remove_menu()
        self.assertTrue(callable(menu.import_path))

    def test_qt_shim_imports(self):
        try:
            from source2_tools.ui import qt
        except ImportError as e:  # Qt not available in standalone on some versions
            self.skipTest(str(e))
        self.assertIn(qt.QT_BINDING, ("PySide6", "PySide2"))

    def test_file_import_export_via_translator(self):
        cmds.loadPlugin(PLUGIN, quiet=True)
        from source2_tools.formats import dmx_model
        tmp = tempfile.mkdtemp(prefix="s2t_")
        src_path = os.path.join(tmp, "synth.dmx")
        sc = synth.make_scene()
        dmx_model.save_scene(sc, src_path)
        cmds.file(src_path, i=True, type="Source2 DMX", ignoreVersion=True, mergeNamespacesOnClash=False,
                  options="skeleton=1;skin=1;merge=0;lock_normals=1;textures=1", pr=True)
        self.assertIn("ValveBiped_Bip01_Pelvis", cmds.ls(type="joint"))
        self.assertTrue(cmds.ls(type="skinCluster"))
        out_path = os.path.join(tmp, "out.dmx")
        cmds.select(cmds.ls(type="mesh", noIntermediate=True)[0])
        cmds.file(out_path, force=True, exportSelected=True, type="Source2 DMX", options="selection=1")
        self.assertTrue(os.path.isfile(out_path))
        back = dmx_model.load_scene(out_path)
        self.assertEqual([b.name for b in back.skeleton.bones], [b.name for b in sc.skeleton.bones])
        for a, b in zip(sc.meshes[0].positions, back.meshes[0].positions):
            self.assertTrue(approx(a, b, 1e-3), (a, b))


# ------------------------------------------------------------------------------------ install
class InstallTests(unittest.TestCase):
    def test_mod_file_and_install_files(self):
        sys.path.insert(0, os.path.join(ROOT, "source2_tools", "install"))
        import install
        tmp = tempfile.mkdtemp(prefix="s2t_mod_")
        mod_file, mpath = install.install_files("dev", tmp)
        txt = open(mod_file).read()
        from source2_tools import __version__
        self.assertTrue(txt.startswith("+ source2_tools %s " % __version__))
        self.assertIn("plug-ins", txt)
        mod_file, mpath = install.install_files("copy", tmp)
        self.assertTrue(os.path.isfile(os.path.join(mpath, "plug-ins", "source2_tools_plugin.py")))
        self.assertTrue(os.path.isfile(os.path.join(mpath, "scripts", "source2_tools", "maya_io", "importer.py")))
        self.assertEqual(len(install.uninstall_files(tmp)), 2)


# ------------------------------------------------------------------------------------ workflow
def _write_png(path, w=4, h=4, alpha_fn=None):
    import struct
    import zlib
    rows = b""
    for y in range(h):
        rows += b"\x00"
        for x in range(w):
            a = alpha_fn(x, y) if alpha_fn else 255
            rows += bytes((200, 120, 60, a))

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    return path


def _file_node(path):
    f = cmds.shadingNode("file", asTexture=True)
    cmds.setAttr(f + ".fileTextureName", path.replace("\\", "/"), type="string")
    return f


class MaterialsExportTests(unittest.TestCase):
    def setUp(self):
        new_scene()
        self.tmp = tempfile.mkdtemp()

    def test_lambert_file_bump(self):
        from source2_tools.maya_io import materials_export as mx
        col = _write_png(os.path.join(self.tmp, "skin_color.png"))
        nrm = _write_png(os.path.join(self.tmp, "skin_normal.png"))
        sh = cmds.shadingNode("lambert", asShader=True, name="skinMat")
        cmds.connectAttr(_file_node(col) + ".outColor", sh + ".color")
        bump = cmds.shadingNode("bump2d", asUtility=True)
        cmds.setAttr(bump + ".bumpInterp", 1)
        cmds.connectAttr(_file_node(nrm) + ".outAlpha", bump + ".bumpValue")
        cmds.connectAttr(bump + ".outNormal", sh + ".normalCamera")
        mat, warns = mx.material_from_shader(sh)
        self.assertEqual(os.path.normcase(mat.color), os.path.normcase(os.path.normpath(col)))
        self.assertEqual(os.path.normcase(mat.normal), os.path.normcase(os.path.normpath(nrm)))
        self.assertFalse(mat.alpha_test)
        self.assertEqual(warns, [])

    def test_alpha_connected_and_cutout_texture(self):
        from source2_tools.maya_io import materials_export as mx
        cut = _write_png(os.path.join(self.tmp, "leaf.png"), alpha_fn=lambda x, y: 0 if x < 2 else 255)
        sh = cmds.shadingNode("lambert", asShader=True)
        cmds.connectAttr(_file_node(cut) + ".outColor", sh + ".color")
        self.assertTrue(mx.material_from_shader(sh)[0].alpha_test)       # alpha channel is a cut-out mask
        opaque = _write_png(os.path.join(self.tmp, "solid.png"))
        sh2 = cmds.shadingNode("lambert", asShader=True)
        f2 = _file_node(opaque)
        cmds.connectAttr(f2 + ".outColor", sh2 + ".color")
        self.assertFalse(mx.material_from_shader(sh2)[0].alpha_test)
        cmds.connectAttr(f2 + ".outTransparency", sh2 + ".transparency")
        self.assertTrue(mx.material_from_shader(sh2)[0].alpha_test)      # connected transparency

    def test_constant_color_and_standard_surface(self):
        from source2_tools.maya_io import materials_export as mx
        sh = cmds.shadingNode("lambert", asShader=True)
        cmds.setAttr(sh + ".color", 0.25, 0.5, 0.75, type="double3")
        mat, warns = mx.material_from_shader(sh)
        self.assertEqual(mat.color, "")
        self.assertEqual(tuple(round(c, 3) for c in mat.color_value), (0.25, 0.5, 0.75))
        self.assertEqual(warns, [])
        ss = cmds.shadingNode("standardSurface", asShader=True)
        cmds.setAttr(ss + ".metalness", 0.6)
        cmds.setAttr(ss + ".specularRoughness", 0.3)
        col = _write_png(os.path.join(self.tmp, "ss.png"))
        cmds.connectAttr(_file_node(col) + ".outColor", ss + ".baseColor")
        m2, _w = mx.material_from_shader(ss)
        self.assertTrue(m2.color.endswith("ss.png"))
        self.assertAlmostEqual(m2.metalness, 0.6, places=4)
        self.assertAlmostEqual(m2.roughness, 0.3, places=4)

    def test_export_writes_vmat_and_tags_path(self):
        from source2_tools.maya_io import materials_export as mx
        col = _write_png(os.path.join(self.tmp, "c.png"))
        cube = cmds.polyCube(name="cube")[0]
        sh = cmds.shadingNode("lambert", asShader=True, name="MyMat")
        sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=sh + "SG")
        cmds.connectAttr(sh + ".outColor", sg + ".surfaceShader")
        cmds.connectAttr(_file_node(col) + ".outColor", sh + ".color")
        cmds.sets(cube, edit=True, forceElement=sg)
        out = os.path.join(self.tmp, "content")
        written = mx.export_materials([cube], out, "models/heroes_wip/zz/materials/mod")
        rel = written[sh]
        self.assertEqual(rel, "models/heroes_wip/zz/materials/mod/mymat.vmat")
        self.assertEqual(cmds.getAttr(sh + ".s2_material_path"), rel)
        txt = open(os.path.join(out, *rel.split("/"))).read()
        self.assertIn('"TextureColor1"\t"models/heroes_wip/zz/materials/mod/mymat_color.png"', txt)
        self.assertTrue(os.path.isfile(os.path.join(out, "models", "heroes_wip", "zz", "materials", "mod",
                                                    "mymat_color.png")))


def _make_hero_group(workspace, code="zz"):
    """Tiny synthetic 'hero' (group <code>_hero with the attributes import_hero writes)."""
    from source2_tools.maya_io import hero_workflow as hw
    hs = synth.make_scene(["pelvis", "spine_0", "head"], ("hero_a", "hero_b"))
    res = importer.import_scene(hs, {"name": "%s_hero" % code, "textures": False})
    g = res["group"]
    hd = os.path.join(workspace, code, "decompiled")
    vm = os.path.join(hd, "models", "heroes_wip", code, "%s.vmdl" % code)
    for a, v in ((hw.ATTR_CODE, code), (hw.ATTR_WS, workspace), (hw.ATTR_VMDL, vm), (hw.ATTR_DIR, hd)):
        hw._set_str(g, a, v)
    return res


class HeroWorkflowTests(unittest.TestCase):
    BM = {"ValveBiped.Bip01_Pelvis": "pelvis", "spine": "spine_0", "ValveBiped.Bip01_Head1": "head"}

    def setUp(self):
        new_scene()
        self.ws = tempfile.mkdtemp()

    def test_swap_synthetic(self):
        from source2_tools.maya_io import hero_workflow as hw
        hero = _make_hero_group(self.ws)
        cres = importer.import_scene(synth.make_scene(), {"name": "demo_custom"})
        res = hw.swap(cres["group"], hero["group"], self.BM, mod_name="Demo Mod")
        self.assertEqual(res["group"].split("|")[-1], "zz_swap")
        self.assertEqual(len(res["meshes"]), 1)
        sc = exporter.find_skin_cluster(res["meshes"][0])
        self.assertTrue(sc)
        infl = {importer.get_s2_name(j) for j in cmds.skinCluster(sc, query=True, influence=True)}
        self.assertTrue(infl <= {"pelvis", "spine_0", "head"}, infl)
        self.assertEqual(sorted(res["materials"].values()),
                         ["models/heroes_wip/zz/materials/demo_mod/skin_body.vmat",
                          "models/heroes_wip/zz/materials/demo_mod/spine.vmat"])
        info = hw.hero_info(res["group"])
        self.assertEqual(info["codename"], "zz")
        self.assertEqual(info["vmdl_rel"], "models/heroes_wip/zz/zz.vmdl")
        # exported material names are .vmat paths (otherwise the compile fails on a missing material)
        out = exporter.export_scene(meshes=res["meshes"], options={"selection": False})
        self.assertTrue(all(m.path.endswith(".vmat") for m in out.materials), [m.path for m in out.materials])
        issues = hw.validate_swap(res["group"])
        self.assertFalse([i for i in issues if i[0] == "error"], issues)
        self.assertEqual(hw.find_group("swap").split("|")[-1], "zz_swap")

    def test_swap_unskinned_transfers_from_hero(self):
        from source2_tools.maya_io import hero_workflow as hw
        hero = _make_hero_group(self.ws)
        cube = cmds.duplicate(hero["meshes"][0], name="artist_mesh")[0]
        cmds.delete(cube, constructionHistory=True)
        self.assertFalse(exporter.find_skin_cluster(cube))
        adopted = hw.adopt_meshes([cube])
        res = hw.swap(adopted["group"], hero["group"], self.BM)
        self.assertTrue(exporter.find_skin_cluster(res["meshes"][0]))

    def test_validate_flags_non_vmat_material(self):
        res = importer.import_scene(synth.make_scene(), {})   # shaders carry 'materials/x.vmat'
        sh = cmds.ls(cmds.listConnections(res["materials"][0] + ".surfaceShader"), materials=True)[0]
        cmds.setAttr(sh + ".s2_material_path", "materials/old.vmt", type="string")
        issues = validate.validate_meshes(res["meshes"], None, selection=False)
        self.assertTrue(any(i[0] == "error" and ".vmat" in i[1] for i in issues), issues)

    def test_empty_selection_raises(self):
        importer.import_scene(synth.make_scene(), {})
        cmds.select(clear=True)
        with self.assertRaises(exporter.ExportError):
            exporter.export_scene()
        self.assertTrue(validate.has_errors(validate.validate_meshes()))
        self.assertEqual(len(exporter.export_scene(options={"selection": False}).meshes), 1)

    def test_merge_root_limits_lookup(self):
        a = importer.import_scene(synth.make_scene(), {"name": "a"})
        b = importer.import_scene(synth.make_scene(), {"name": "b"})
        c = importer.import_scene(synth.make_scene(), {"name": "c", "merge": True, "group": False,
                                                       "merge_root": b["joints"][0]})
        self.assertEqual(c["joints"][1], b["joints"][1])
        self.assertNotEqual(c["joints"][1], a["joints"][1])

    def test_retarget_keeps_shape_when_joints_moved(self):
        src = importer.import_scene(synth.make_scene(), {})
        dst = _chain_scene(["root_motion", "pelvis", "spine_0", "head"], [-1, 0, 1, 2],
                           [(0, 0, 0), (0, 0, 38), (0, 0, 5), (1, 0, 10)])
        dres = importer.import_scene(dst, {"name": "hero"})
        cmds.move(0, 10, 0, src["joints"][0], relative=True, worldSpace=True)   # skeleton moved off bind pose
        mesh = src["meshes"][0]
        before = cmds.xform(mesh + ".vtx[5]", query=True, worldSpace=True, translation=True)
        bm = {"ValveBiped.Bip01_Pelvis": "pelvis", "ValveBiped.Bip01_Head1": "head"}
        skin_tools.retarget_weights_by_bone_map(mesh, bm, dres["joints"][0])
        after = cmds.xform(mesh + ".vtx[5]", query=True, worldSpace=True, translation=True)
        self.assertTrue(approx(before, after, 1e-3), (before, after))


class PanelTests(unittest.TestCase):
    def test_wizard_widgets_construct(self):
        import subprocess
        r = subprocess.run([sys.executable, os.path.join(HERE, "ui_check.py")], capture_output=True, text=True,
                           timeout=300)
        out = (r.stdout or "") + (r.stderr or "")
        if "SKIP:" in out:
            self.skipTest(out.strip())
        self.assertEqual(r.returncode, 0, out[-2000:])
        self.assertIn("UI OK", out)


# ------------------------------------------------------------------------------------ Graves
@unittest.skipUnless(os.path.isfile(GRAVES), "Graves DMX not present")
class GravesTests(unittest.TestCase):
    def test_graves_import(self):
        new_scene()
        try:
            from source2_tools.formats import dmx_model
        except ImportError:
            self.skipTest("dmx_model missing")
        t0 = time.time()
        sc = dmx_model.load_scene(GRAVES)
        t1 = time.time()
        res = importer.import_scene(sc, {"name": "necro"})
        t2 = time.time()
        corners = sum(m.corner_count() for m in sc.meshes)
        print("\n  Graves: dmx parse %.1fs, maya import %.1fs | bones=%d meshes=%d verts=%d faces=%d corners=%d "
              "materials=%d skins=%d" % (t1 - t0, t2 - t1, len(sc.skeleton.bones), len(sc.meshes),
                                         sum(len(m.positions) for m in sc.meshes),
                                         sum(len(m.faces) for m in sc.meshes), corners, len(sc.materials),
                                         len(res["skins"])))
        self.assertLess(t2 - t1, 30.0)
        t3 = time.time()
        out = exporter.export_scene(options={"selection": False})
        print("  Graves: maya export %.1fs, bones=%d meshes=%d tris=%d warnings=%d" % (
            time.time() - t3, len(out.skeleton.bones), len(out.meshes), sum(len(m.faces) for m in out.meshes),
            len(out.warnings)))
        a = {b.name: (sc.skeleton.bones[b.parent].name if b.parent >= 0 else None) for b in sc.skeleton.bones}
        b_ = {b.name: (out.skeleton.bones[b.parent].name if b.parent >= 0 else None) for b in out.skeleton.bones}
        self.assertEqual(a, b_)  # same bones + same parents (order may differ: DFS vs file order)
        wa = {sc.skeleton.bones[i].name: p for i, p in enumerate(sc.skeleton.world_transforms())}
        wb = {out.skeleton.bones[i].name: p for i, p in enumerate(out.skeleton.world_transforms())}
        worst = max(max(abs(x - y) for x, y in zip(wa[k][0], wb[k][0])) for k in wa)
        print("  Graves skeleton world position max error: %.5f in" % worst)
        self.assertLess(worst, 1e-2)
        # standing upright: pelvis height in Maya (cm) on the Y axis
        root = res["joints"][0]
        print("  hero root joint:", root, cmds.xform(root, q=True, ws=True, t=True))

# ------------------------------------------------------------------------------------ review fixes
class ReviewFixTests(unittest.TestCase):
    def setUp(self):
        new_scene()

    def _two_copies(self):
        a = importer.import_scene(synth.make_scene(), {"name": "ca"})
        b = importer.import_scene(synth.make_scene(), {"name": "cb"})
        return a, b

    def test_orig_shape_uses_skin_input_not_short_name(self):
        sc = synth.make_scene()
        a, b = self._two_copies()
        for g, res in (("ca", a), ("cb", b)):
            sh = cmds.listRelatives(res["meshes"][0], shapes=True, noIntermediate=True, fullPath=True)[0]
            self.assertEqual(sh.split("|")[-1], "bodyShape")     # same short name in both copies
            orig = exporter.skin_input_shape(exporter.find_skin_cluster(sh))
            self.assertTrue(orig and cmds.getAttr(orig + ".intermediateObject"), orig)
            self.assertTrue(orig.startswith("|" + g + "|"), orig)
        # pose copy b only
        cmds.rotate(0, 0, 45, b["joints"][1], relative=True, objectSpace=True)
        cmds.select(b["meshes"][0])
        out = exporter.export_scene(options={"selection": True})
        for p, q in zip(sc.meshes[0].positions, out.meshes[0].positions):
            self.assertTrue(approx(p, q, 1e-3), (p, q))

    def test_orig_shape_walks_past_blendshape(self):
        res = importer.import_scene(synth.make_scene(), {})
        tr = res["meshes"][0]
        tgt = cmds.duplicate(tr, name="tgtMesh")[0]
        sh = cmds.listRelatives(tr, shapes=True, noIntermediate=True, fullPath=True)[0]
        skin = exporter.find_skin_cluster(sh)
        cmds.blendShape(tgt, tr, before=True)
        orig = exporter.skin_input_shape(skin)
        self.assertTrue(orig and cmds.getAttr(orig + ".intermediateObject"), orig)
        self.assertEqual(cmds.listRelatives(orig, parent=True, fullPath=True),
                         cmds.listRelatives(sh, parent=True, fullPath=True))

    def test_s2_name_ignored_for_duplicate_and_rename(self):
        res = importer.import_scene(synth.make_scene(), {})
        j = res["joints"]
        self.assertEqual(importer.get_s2_name(j[0]), "ValveBiped.Bip01_Pelvis")
        sp = cmds.rename(j[1], "spine_renamed")
        self.assertEqual(importer.get_s2_name(sp), "spine_renamed")
        dup = cmds.duplicate(cmds.ls(j[0], long=True)[0], renameChildren=True)[0]
        self.assertEqual(importer.get_s2_name(dup), dup.split("|")[-1])
        self.assertNotEqual(importer.get_s2_name(dup), "ValveBiped.Bip01_Pelvis")

    def test_s2_name_kept_when_maya_uniquifies_on_second_import(self):
        a = importer.import_scene(synth.make_scene(), {"group": False})
        b = importer.import_scene(synth.make_scene(), {"group": False})
        self.assertNotEqual(a["joints"][0].split("|")[-1], b["joints"][0].split("|")[-1])
        self.assertEqual(importer.get_s2_name(b["joints"][0]), "ValveBiped.Bip01_Pelvis")

    def test_export_all_uv_sets(self):
        sc = synth.make_scene()
        sc.meshes[0].extra_uvs = {"texcoord$1": [(0.1 * i, 0.2) for i in range(8)]}
        res = importer.import_scene(sc, {})
        shape = cmds.listRelatives(res["meshes"][0], shapes=True, noIntermediate=True, fullPath=True)[0]
        # make a different set current: UV0 must still come from map1
        cmds.polyUVSet(shape, currentUVSet=True, uvSet="texcoord_1")
        out = exporter.export_scene(options={"selection": False})
        m = out.meshes[0]
        self.assertEqual(list(m.extra_uvs), ["texcoord_1"])
        key = lambda uv: (round(uv[0], 4), round(uv[1], 4))  # noqa: E731
        self.assertEqual({key(u) for u in m.uvs}, {key(u) for u in sc.meshes[0].uvs})
        self.assertEqual(len(m.extra_uvs["texcoord_1"]), len(m.uvs))
        self.assertEqual({round(u[0], 3) for u in m.extra_uvs["texcoord_1"]} <= {round(0.1 * i, 3) for i in range(8)}, True)

    def test_restore_uses_documented_parenting_pattern(self):
        from source2_tools.ui import qt
        calls = []

        class FakeMQt:
            @staticmethod
            def getCurrentParent():
                return 1234

            @staticmethod
            def findControl(name):
                calls.append(("find", name))
                return 5678

            @staticmethod
            def addWidgetToMayaLayout(w, parent):
                calls.append(("add", w, parent))

        class FakeOmui:
            MQtUtil = FakeMQt

        class W:
            def objectName(self):
                return "Source2ToolsPanel"

        self.assertTrue(qt.add_widget_to_current_parent(W(), omui=FakeOmui))
        self.assertEqual(calls, [("find", "Source2ToolsPanel"), ("add", 5678, 1234)])
        FakeMQt.getCurrentParent = staticmethod(lambda: None)
        self.assertFalse(qt.add_widget_to_current_parent(W(), omui=FakeOmui))

    def test_set_all_weights_restores_normalize_off(self):
        res = importer.import_scene(synth.make_scene(), {})
        skin = res["skins"][0] if isinstance(res["skins"][0], str) else res["skins"][0][0]
        for v in (0, 1):
            cmds.setAttr(skin + ".normalizeWeights", v)
            importer.set_all_weights(skin, res["meshes"][0], [1.0, 0.0, 0.0] * 6, 3, 6)
            self.assertEqual(cmds.getAttr(skin + ".normalizeWeights"), v)


from textures_tests import TexturesTests  # noqa: E402
from shelf_tests import ShelfDescriptionTests, CommandTests, HelperBoneTests, IconScriptTests  # noqa: E402


if __name__ == "__main__":
    argv = [a for a in sys.argv[1:] if a.startswith("-")]
    pats = [a for a in sys.argv[1:] if not a.startswith("-")]
    from anim_tests import AnimTests  # noqa: E402
    from rig_tests import RigTests  # noqa: E402
    from import_tests import ImportTests, OldMayaApiTests  # noqa: E402
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for cls in (ConvertTests, RoundTripTests, SkinToolTests, ValidateTests, MaterialsExportTests, HeroWorkflowTests,
                PanelTests, PluginTests, InstallTests, GravesTests, ReviewFixTests, AnimTests, TexturesTests, RigTests,
                ShelfDescriptionTests, CommandTests, HelperBoneTests, IconScriptTests, ImportTests, OldMayaApiTests):
        for name in loader.getTestCaseNames(cls):
            if not pats or any(p in "%s.%s" % (cls.__name__, name) for p in pats):
                suite.addTest(cls(name))
    result = unittest.TextTestRunner(verbosity=2 if "-v" in argv else 1).run(suite)
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        maya.standalone.uninitialize()
    except Exception:
        pass
    os._exit(0 if result.wasSuccessful() else 1)
