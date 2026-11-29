"""mayapy tests for skeleton fitting + binding (maya_io/skeleton_fit.py, skin_tools weight tools).

Imported by run_tests.py after maya.standalone is initialised.  Synthetic hero + custom humanoid (Source space).
"""
import math
import tempfile
import unittest

import maya.api.OpenMaya as om
from maya import cmds

from source2_tools import scene as S
from source2_tools.maya_io import convert, exporter, importer, skeleton_fit as sf, skin_tools

# (name, parent, world position in Source space (x fwd, y left, z up), inches)
HERO = [
    ("root_motion", -1, (0, 0, 0)), ("pelvis", 0, (0, 0, 38)), ("spine_0", 1, (0, 0, 42)), ("spine_1", 2, (0, 0, 48)),
    ("spine_2", 3, (0, 0, 56)), ("neck_0", 4, (0, 0, 60)), ("head", 5, (0, 0, 64)), ("head_end", 6, (0, 0, 72)),
    ("clavicle_L", 4, (0, 2, 58)), ("arm_upper_L", 8, (0, 7, 58)), ("arm_upper_L_TWIST", 9, (0, 9.5, 53)),
    ("arm_lower_L", 9, (0, 12, 48)), ("hand_L", 11, (0, 16, 40)), ("hand_end_L", 12, (0, 17, 36)),
    ("clavicle_R", 4, (0, -2, 58)), ("arm_upper_R", 14, (0, -7, 58)), ("arm_upper_R_TWIST", 15, (0, -9.5, 53)),
    ("arm_lower_R", 15, (0, -12, 48)), ("hand_R", 17, (0, -16, 40)), ("hand_end_R", 18, (0, -17, 36)),
    ("leg_upper_L", 1, (0, 3, 36)), ("leg_lower_L", 20, (0, 3, 20)), ("ankle_L", 21, (0, 3, 4)),
    ("ball_L", 22, (4, 3, 1)), ("ball_end_L", 23, (8, 3, 1)),
    ("leg_upper_R", 1, (0, -3, 36)), ("leg_lower_R", 25, (0, -3, 20)), ("ankle_R", 26, (0, -3, 4)),
    ("ball_R", 27, (4, -3, 1)), ("ball_end_R", 28, (8, -3, 1)),
    ("weapon_target_hand_L", 12, (0, 0, 0)),
    ("weapon", 0, (0, 0, 0)),
]
# custom skeleton (ValveBiped names), T-pose, ~10% bigger
CUSTOM = [
    ("ValveBiped.Bip01_Pelvis", -1, (0, 0, 42)), ("ValveBiped.Bip01_Spine", 0, (0, 0, 46)),
    ("ValveBiped.Bip01_Spine1", 1, (0, 0, 53)), ("ValveBiped.Bip01_Spine2", 2, (0, 0, 62)),
    ("ValveBiped.Bip01_Neck1", 3, (0, 0, 66)), ("ValveBiped.Bip01_Head1", 4, (0, 0, 70)),
    ("ValveBiped.Bip01_L_Clavicle", 3, (0, 2, 64)), ("ValveBiped.Bip01_L_UpperArm", 6, (0, 8, 64)),
    ("ValveBiped.Bip01_L_Forearm", 7, (0, 22, 64)), ("ValveBiped.Bip01_L_Hand", 8, (0, 36, 64)),
    ("ValveBiped.Bip01_R_Clavicle", 3, (0, -2, 64)), ("ValveBiped.Bip01_R_UpperArm", 10, (0, -8, 64)),
    ("ValveBiped.Bip01_R_Forearm", 11, (0, -22, 64)), ("ValveBiped.Bip01_R_Hand", 12, (0, -36, 64)),
    ("ValveBiped.Bip01_L_Thigh", 0, (0, 4, 39)), ("ValveBiped.Bip01_L_Calf", 14, (0, 4, 22)),
    ("ValveBiped.Bip01_L_Foot", 15, (0, 4, 4)), ("ValveBiped.Bip01_L_Toe0", 16, (5, 4, 1)),
    ("ValveBiped.Bip01_R_Thigh", 0, (0, -4, 39)), ("ValveBiped.Bip01_R_Calf", 18, (0, -4, 22)),
    ("ValveBiped.Bip01_R_Foot", 19, (0, -4, 4)), ("ValveBiped.Bip01_R_Toe0", 20, (5, -4, 1)),
]
BM = {
    "ValveBiped.Bip01_Pelvis": "pelvis", "ValveBiped.Bip01_Spine": "spine_0", "ValveBiped.Bip01_Spine1": "spine_1",
    "ValveBiped.Bip01_Spine2": "spine_2", "ValveBiped.Bip01_Neck1": "neck_0", "ValveBiped.Bip01_Head1": "head",
    "ValveBiped.Bip01_L_Clavicle": "clavicle_L", "ValveBiped.Bip01_L_UpperArm": "arm_upper_L",
    "ValveBiped.Bip01_L_Forearm": "arm_lower_L", "ValveBiped.Bip01_L_Hand": "hand_L",
    "ValveBiped.Bip01_R_Clavicle": "clavicle_R", "ValveBiped.Bip01_R_UpperArm": "arm_upper_R",
    "ValveBiped.Bip01_R_Forearm": "arm_lower_R", "ValveBiped.Bip01_R_Hand": "hand_R",
    "ValveBiped.Bip01_L_Thigh": "leg_upper_L", "ValveBiped.Bip01_L_Calf": "leg_lower_L",
    "ValveBiped.Bip01_L_Foot": "ankle_L", "ValveBiped.Bip01_L_Toe0": "ball_L",
    "ValveBiped.Bip01_R_Thigh": "leg_upper_R", "ValveBiped.Bip01_R_Calf": "leg_lower_R",
    "ValveBiped.Bip01_R_Foot": "ankle_R", "ValveBiped.Bip01_R_Toe0": "ball_R",
}


def _skeleton(table):
    sk = S.Skeleton()
    for name, par, w in table:
        pw = table[par][2] if par >= 0 else (0, 0, 0)
        sk.bones.append(S.Bone(name, par, tuple(float(w[i] - pw[i]) for i in range(3))))
    return sk


def _mesh(table, name, skinned=True):
    """One small triangle fan per bone, weighted to the bone (+ blend with its parent)."""
    pos, faces, weights = [], [], []
    for bi, (_n, par, w) in enumerate(table):
        base = len(pos)
        for dx, dy, dz in ((1.0, 0.0, 0.0), (-0.5, 0.9, 0.0), (-0.5, -0.9, 0.0)):
            pos.append((w[0] + dx, w[1] + dy, w[2] + dz))
            weights.append([(bi, 0.7), (par, 0.3)] if par >= 0 else [(bi, 1.0)])
        faces.append((base, base + 1, base + 2))
    return S.Mesh(name=name, positions=pos, faces=faces, weights=weights if skinned else [])


def make_hero(code="tt"):
    from source2_tools.maya_io import hero_workflow as hw
    sc = S.Scene(skeleton=_skeleton(HERO), meshes=[_mesh(HERO, "body")], source_path="hero.dmx")
    res = importer.import_scene(sc, {"name": "%s_hero" % code, "textures": False})
    tmp = tempfile.mkdtemp()
    for a, v in ((hw.ATTR_CODE, code), (hw.ATTR_WS, tmp), (hw.ATTR_VMDL, tmp + "/x.vmdl"), (hw.ATTR_DIR, tmp)):
        hw._set_str(res["group"], a, v)
    return res


def make_custom(name="demo_custom", skinned=True):
    sc = S.Scene(skeleton=_skeleton(CUSTOM) if skinned else S.Skeleton(), meshes=[_mesh(CUSTOM, "cbody", skinned)],
                 source_path="c.dmx")
    return importer.import_scene(sc, {"name": name, "textures": False})


def wpos(j):
    return om.MVector(*cmds.xform(j, query=True, worldSpace=True, translation=True))


def points(m):
    sl = om.MSelectionList()
    sl.add(m)
    dp = sl.getDagPath(0)
    dp.extendToShape()
    return [(p.x, p.y, p.z) for p in om.MFnMesh(dp).getPoints(om.MSpace.kWorld)]


def close(a, b, tol=1e-3):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


class RigTests(unittest.TestCase):
    def setUp(self):
        cmds.file(new=True, force=True)
        self.hero = make_hero()
        self.custom = make_custom()
        self.hgroup = self.hero["group"]
        self.fit = sf.create_fit_skeleton(self.hgroup)
        self.src_root = self.custom["joints"][0]

    # ---- create
    def test_create_fit_skeleton_matches_hero(self):
        self.assertEqual(self.fit["group"].split("|")[-1], "tt_fit")
        hero_joints = sf.ordered_joints(self.hero["joints"][0])
        self.assertEqual(len(self.fit["joints"]), len(hero_joints))
        self.assertEqual([importer.get_s2_name(j) for j in self.fit["joints"]],
                         [importer.get_s2_name(j) for j in hero_joints])
        for hj, fj in zip(hero_joints, self.fit["joints"]):
            self.assertTrue(close(wpos(hj), wpos(fj), 1e-4), importer.get_s2_name(hj))
        self.assertEqual(sf.validate_fit_skeleton(self.fit["root"], self.hgroup), [])
        # the hero reference is untouched and the fit joints are separate nodes
        self.assertFalse(set(hero_joints) & set(self.fit["joints"]))
        self.assertEqual(sf.find_fit_root(self.hgroup), self.fit["root"])

    def test_validate_catches_missing_renamed_reparented(self):
        j = {importer.get_s2_name(x): x for x in self.fit["joints"]}
        cmds.setAttr(j["head_end"] + ".s2_name", "head_tip", type="string")
        errs = sf.validate_fit_skeleton(self.fit["root"], self.hgroup)
        self.assertTrue(any("head_end" in e for e in errs), errs)
        cmds.setAttr(j["head_end"] + ".s2_name", "head_end", type="string")
        cmds.delete(j["ball_end_L"])
        self.assertTrue(any("ball_end_L" in e and "missing" in e for e in sf.validate_fit_skeleton(self.fit["root"], self.hgroup)))
        self.fit = sf.create_fit_skeleton(self.hgroup)
        j = {importer.get_s2_name(x): x for x in self.fit["joints"]}
        cmds.parent(j["hand_end_L"], j["arm_lower_L"])
        self.assertTrue(any("parented" in e for e in sf.validate_fit_skeleton(self.fit["root"], self.hgroup)))

    # ---- auto fit
    def test_auto_fit_places_joints_on_source(self):
        res = sf.auto_fit(self.fit["root"], self.src_root, BM)
        self.assertEqual(res["mapped"], len(BM))
        fj = {importer.get_s2_name(x): x for x in sf.ordered_joints(self.fit["root"])}
        sj = {importer.get_s2_name(x): x for x in sf.ordered_joints(self.src_root)}
        for src, dst in BM.items():
            self.assertTrue(close(wpos(fj[dst]), wpos(sj[src]), 1e-3), dst)
        # root_motion stays at the origin; weapon target helper stays at the origin
        self.assertTrue(close(wpos(fj["root_motion"]), (0, 0, 0), 1e-4))
        self.assertTrue(close(wpos(fj["weapon_target_hand_L"]), (0, 0, 0), 1e-3))
        # twist bone keeps its fractional position along upper -> lower arm (here 0.5)
        a, b, t = wpos(fj["arm_upper_L"]), wpos(fj["arm_lower_L"]), wpos(fj["arm_upper_L_TWIST"])
        self.assertTrue(close((a + (b - a) * 0.5), t, 1e-3))
        # end bone sits beyond the hand along the same direction
        h, e = wpos(fj["hand_L"]), wpos(fj["hand_end_L"])
        self.assertGreater((e - h).length(), 0.0)
        dwj = sf.default_worlds(sf.ordered_joints(self.fit["root"]))
        ratio = (wpos(fj["hand_L"]) - wpos(fj["arm_lower_L"])).length() / (
            sf._pos(dwj[fj["hand_L"]]) - sf._pos(dwj[fj["arm_lower_L"]])).length()
        self.assertAlmostEqual((e - h).length() / (sf._pos(dwj[fj["hand_end_L"]]) - sf._pos(dwj[fj["hand_L"]])).length(),
                               ratio, 3)               # end bone keeps its length ratio
        # rotate stays 0 (the orientation lives in jointOrient), scale 1
        for j in fj.values():
            self.assertEqual(cmds.getAttr(j + ".rotate")[0], (0.0, 0.0, 0.0))
            self.assertTrue(close(cmds.getAttr(j + ".scale")[0], (1, 1, 1), 1e-6))
        self.assertEqual(sf.validate_fit_skeleton(self.fit["root"], self.hgroup), [])

    def test_auto_fit_keeps_hero_axis_convention(self):
        joints = sf.ordered_joints(self.fit["root"])
        dw = sf.default_worlds(joints)
        sf.auto_fit(self.fit["root"], self.src_root, BM)
        fj = {importer.get_s2_name(x): x for x in joints}
        idx = {j: i for i, j in enumerate(joints)}
        for parent, child in (("arm_upper_L", "arm_lower_L"), ("arm_lower_L", "hand_L"), ("leg_upper_R", "leg_lower_R"),
                              ("spine_1", "spine_2")):
            pj, cj = fj[parent], fj[child]
            local = (sf._pos(dw[cj]) - sf._pos(dw[pj])) * sf._quat(dw[pj]).asMatrix().inverse()
            new_dir = local * sf._quat(sf._wm(pj)).asMatrix()                # default aim carried by the new rotation
            want = wpos(cj) - wpos(pj)
            self.assertTrue(close(new_dir.normal(), want.normal(), 1e-3), (parent, child))
        del idx

    # ---- bind
    def test_bind_retarget_keeps_mesh_shape(self):
        orig = points(self.custom["meshes"][0])
        sf.auto_fit(self.fit["root"], self.src_root, BM)
        res = sf.bind_to_fit(self.custom["meshes"], self.fit["root"], "retarget", BM, self.hgroup)
        m = res["meshes"][0]
        self.assertTrue(exporter.find_skin_cluster(m))
        new = points(m)
        self.assertEqual(len(orig), len(new))
        for a, b in zip(orig, new):
            self.assertTrue(close(a, b, 1e-4))
        # joints now sit at the bind pose: at_bind check passes
        sc = exporter.find_skin_cluster(m)
        _bw, at_bind = exporter._bind_world_matrices(sc, None, None, 1e-3)
        self.assertTrue(at_bind)
        for j in cmds.skinCluster(sc, query=True, influence=True):
            self.assertIn("_fit", j)
        # weights: normalized, <= 4 influences
        flat, n, infl, nv = skin_tools.read_weights(sc, m)
        for v in range(nv):
            ws = [flat[v * n + c] for c in range(n)]
            self.assertAlmostEqual(sum(ws), 1.0, 4)
            self.assertLessEqual(sum(1 for x in ws if x > 1e-6), 4)
        # the original custom mesh is untouched (still skinned to its own skeleton)
        self.assertTrue(close(points(self.custom["meshes"][0])[0], orig[0], 1e-4))

    def test_pose_deforms_fitted_mesh(self):
        sf.auto_fit(self.fit["root"], self.src_root, BM)
        m = sf.bind_to_fit(self.custom["meshes"], self.fit["root"], "retarget", BM, self.hgroup)["meshes"][0]
        before = points(m)
        fj = {importer.get_s2_name(x): x for x in sf.ordered_joints(self.fit["root"])}
        cmds.setAttr(fj["arm_upper_L"] + ".rotateZ", 40)
        after = points(m)
        self.assertTrue(any(not close(a, b, 1e-2) for a, b in zip(before, after)))

    def test_hero_transfer_for_unskinned_mesh(self):
        bare = make_custom("bare_custom", skinned=False)
        sf.auto_fit(self.fit["root"], self.src_root, BM)
        orig = points(bare["meshes"][0])
        hero_before = {j: cmds.getAttr(j + ".jointOrient")[0] for j in self.hero["joints"]}
        res = sf.bind_to_fit(bare["meshes"], self.fit["root"], "hero_transfer", BM, self.hgroup)
        m = res["meshes"][0]
        sc = exporter.find_skin_cluster(m)
        self.assertTrue(sc)
        self.assertTrue(all("_fit" in j for j in cmds.skinCluster(sc, query=True, influence=True)))
        for a, b in zip(orig, points(m)):
            self.assertTrue(close(a, b, 1e-4))
        for j, v in hero_before.items():                       # hero pose restored
            self.assertEqual(cmds.getAttr(j + ".jointOrient")[0], v)
        flat, n, _i, nv = skin_tools.read_weights(sc, m)
        self.assertAlmostEqual(sum(flat[0:n]), 1.0, 4)

    def test_auto_bind(self):
        bare = make_custom("bare_custom", skinned=False)
        # give the mesh some area so the geodesic voxel bind has volume to work with
        cmds.polyCube(name="blob", w=20, h=60, d=10)
        cmds.move(0, 60, 0, "blob")
        cmds.makeIdentity("blob", apply=True, t=1)
        res = sf.bind_to_fit(["blob"], self.fit["root"], "auto", BM, self.hgroup)
        self.assertTrue(exporter.find_skin_cluster(res["meshes"][0]))
        del bare

    # ---- export
    def test_export_skeleton_is_fitted_bind_in_hero_order(self):
        from source2_tools.maya_io import hero_workflow as hw
        sf.auto_fit(self.fit["root"], self.src_root, BM)
        m = sf.bind_to_fit(self.custom["meshes"], self.fit["root"], "retarget", BM, self.hgroup)["meshes"][0]
        hero_names = [b.name for b in hw.hero_skeleton(self.hgroup).bones]
        fitted = {importer.get_s2_name(j): wpos(j) for j in sf.ordered_joints(self.fit["root"])}
        # even after the artist moves a joint (no longer at bind), the exporter writes the BIND pose
        fj = {importer.get_s2_name(x): x for x in sf.ordered_joints(self.fit["root"])}
        cmds.setAttr(fj["arm_upper_L"] + ".rotateZ", 33)
        sc = exporter.export_scene(meshes=[m], options={"selection": False})
        self.assertEqual([b.name for b in sc.skeleton.bones], hero_names)
        self.assertEqual(len(sc.skeleton.bones), len(HERO))
        worlds = [w[0] for w in sc.skeleton.world_transforms()]
        for b, w in zip(sc.skeleton.bones, worlds):
            exp = fitted[b.name]
            got = convert.pos_to_maya(w)
            self.assertTrue(close(got, (exp.x, exp.y, exp.z), 1e-2), b.name)
        par = {b.name: (sc.skeleton.bones[b.parent].name if b.parent >= 0 else None) for b in sc.skeleton.bones}
        hero_sk = hw.hero_skeleton(self.hgroup)
        hpar = {b.name: (hero_sk.bones[b.parent].name if b.parent >= 0 else None) for b in hero_sk.bones}
        self.assertEqual(par, hpar)

    def test_validate_swap_reports_broken_fit_skeleton(self):
        from source2_tools.maya_io import hero_workflow as hw
        res = hw.swap(self.custom["group"], self.hgroup, BM, mod_name="x")
        self.assertEqual(res["mode"], "fit_skeleton")
        issues = hw.validate_swap(res["group"])
        self.assertFalse([i for i in issues if i[0] == "error" and "Fit skeleton" in i[1]], issues)
        j = {importer.get_s2_name(x): x for x in sf.ordered_joints(res["fit_root"])}
        cmds.setAttr(j["head_end"] + ".s2_name", "renamed", type="string")
        issues = hw.validate_swap(res["group"])
        self.assertTrue(any(i[0] == "error" and "head_end" in i[1] for i in issues), issues)

    def test_swap_legacy_mode_still_works(self):
        from source2_tools.maya_io import hero_workflow as hw
        cmds.delete(self.fit["group"])
        res = hw.swap(self.custom["group"], self.hgroup, BM, mod_name="x", mode="legacy")
        self.assertEqual(res["group"].split("|")[-1], "tt_swap")
        self.assertFalse(cmds.objExists("tt_fit"))

    # ---- rebind
    def test_rebind_keeps_weights_and_shape(self):
        sf.auto_fit(self.fit["root"], self.src_root, BM)
        m = sf.bind_to_fit(self.custom["meshes"], self.fit["root"], "retarget", BM, self.hgroup)["meshes"][0]
        orig = points(m)
        sc = exporter.find_skin_cluster(m)
        flat0, n0, infl0, nv = skin_tools.read_weights(sc, m)
        w0 = [{infl0[c]: flat0[v * n0 + c] for c in range(n0) if flat0[v * n0 + c] > 1e-6} for v in range(nv)]
        fj = {importer.get_s2_name(x): x for x in sf.ordered_joints(self.fit["root"])}
        # the artist nudges a joint -> the mesh would deform; Rebind makes the new joint pose the bind pose
        cmds.move(0, 3, 0, fj["arm_lower_L"], relative=True, worldSpace=True)
        self.assertFalse(all(close(a, b, 1e-3) for a, b in zip(orig, points(m))))
        new_sc = sf.rebind_keep_weights(m)
        flat1, n1, infl1, nv1 = skin_tools.read_weights(new_sc, m)
        self.assertEqual(nv, nv1)
        for v in range(nv):
            w1 = {infl1[c]: flat1[v * n1 + c] for c in range(n1) if flat1[v * n1 + c] > 1e-6}
            self.assertEqual(set(w1), set(w0[v]))
            for k in w1:
                self.assertAlmostEqual(w1[k], w0[v][k], 4)
        for a, b in zip(orig, points(m)):
            self.assertTrue(close(a, b, 1e-3))
        _bw, at_bind = exporter._bind_world_matrices(new_sc, None, None, 1e-3)
        self.assertTrue(at_bind)

    # ---- manual helpers
    def test_mirror_fit_l_to_r(self):
        sf.auto_fit(self.fit["root"], self.src_root, BM)
        fj = {importer.get_s2_name(x): x for x in sf.ordered_joints(self.fit["root"])}
        cmds.move(1.5, 2.0, -1.0, fj["arm_lower_L"], relative=True, worldSpace=True)
        n = sf.mirror_fit(self.fit["root"], "L->R")
        self.assertGreater(n, 5)
        for l, r in (("arm_lower_L", "arm_lower_R"), ("hand_L", "hand_R"), ("leg_lower_L", "leg_lower_R"),
                     ("arm_upper_L_TWIST", "arm_upper_R_TWIST"), ("ball_end_L", "ball_end_R")):
            a, b = wpos(fj[l]), wpos(fj[r])
            self.assertTrue(close((-a.x, a.y, a.z), (b.x, b.y, b.z), 1e-3), (l, r))
        # R->L brings it back
        cmds.move(-2, 0, 0, fj["hand_R"], relative=True, worldSpace=True)
        sf.mirror_fit(self.fit["root"], "R->L")
        a, b = wpos(fj["hand_L"]), wpos(fj["hand_R"])
        self.assertTrue(close((-a.x, a.y, a.z), (b.x, b.y, b.z), 1e-3))

    def test_reset_joint_and_report(self):
        sf.auto_fit(self.fit["root"], self.src_root, BM)
        rows, text = sf.fit_report(self.fit["root"], BM, self.src_root)
        d = {r[0]: r for r in rows}
        self.assertGreater(d["hand_L"][1], 1.0)
        self.assertTrue(d["hand_L"][2])
        self.assertFalse(d["root_motion"][2])
        self.assertIn("hand_L", text)
        fj = {importer.get_s2_name(x): x for x in sf.ordered_joints(self.fit["root"])}
        sf.reset_all(self.fit["root"])
        for hj in sf.ordered_joints(self.hero["joints"][0]):
            self.assertTrue(close(wpos(hj), wpos(fj[importer.get_s2_name(hj)]), 1e-3))

    def test_snap_joint_to_selection_keeps_children(self):
        fj = {importer.get_s2_name(x): x for x in sf.ordered_joints(self.fit["root"])}
        cube = cmds.polyCube(name="snapcube", w=2, h=2, d=2)[0]
        cmds.move(5, 100, 3, cube)
        child_before = wpos(fj["hand_L"])
        cmds.select(fj["arm_lower_L"], replace=True)
        cmds.select(cube + ".vtx[0:7]", add=True)
        c = sf.snap_joint_to_selection()
        self.assertTrue(close(c, (5, 100, 3), 1e-3))
        self.assertTrue(close(wpos(fj["arm_lower_L"]), (5, 100, 3), 1e-3))
        self.assertTrue(close(wpos(fj["hand_L"]), child_before, 1e-3))

    def test_toggle_fit_mode_headless(self):
        self.assertIn(sf.toggle_fit_mode(True), (True, False))

    # ---- scale
    def test_scale_model_to_hero_uniform_keeps_weights(self):
        pts0 = points(self.custom["meshes"][0])
        sc = exporter.find_skin_cluster(self.custom["meshes"][0])
        flat0, n0, infl0, nv = skin_tools.read_weights(sc, self.custom["meshes"][0])
        s = sf.scale_model_to_hero(self.custom["group"], self.hgroup, BM)
        self.assertLess(s, 1.0)                              # the custom model is ~10% bigger
        self.assertGreater(s, 0.8)
        pts1 = points(self.custom["meshes"][0])
        # uniform about the ground below the pelvis: distances between points scale by exactly s
        for i, j in ((0, 5), (3, 40), (10, 20)):
            d0 = (om.MVector(*pts0[i]) - om.MVector(*pts0[j])).length()
            d1 = (om.MVector(*pts1[i]) - om.MVector(*pts1[j])).length()
            self.assertAlmostEqual(d1 / d0, s, 4)
        sc1 = exporter.find_skin_cluster(self.custom["meshes"][0])
        flat1, n1, infl1, nv1 = skin_tools.read_weights(sc1, self.custom["meshes"][0])
        self.assertEqual(nv, nv1)
        self.assertEqual(list(infl0), list(infl1))
        for a, b in zip(flat0, flat1):
            self.assertAlmostEqual(a, b, 4)
        # now at hero scale: the factor is ~1
        self.assertAlmostEqual(sf.scale_model_to_hero(self.custom["group"], self.hgroup, BM, apply=False), 1.0, 2)

    # ---- weight tools
    def _bound(self):
        sf.auto_fit(self.fit["root"], self.src_root, BM)
        m = sf.bind_to_fit(self.custom["meshes"], self.fit["root"], "retarget", BM, self.hgroup)["meshes"][0]
        return m, exporter.find_skin_cluster(m)

    def test_mirror_weights_copies_left_to_right(self):
        m, sc = self._bound()
        flat, n, infl, nv = skin_tools.read_weights(sc, m)
        pts = points(m)
        names = [importer.get_s2_name(j) for j in infl]
        left_vtx = [v for v in range(nv) if pts[v][0] > 1.0]
        right_vtx = [v for v in range(nv) if pts[v][0] < -1.0]
        self.assertTrue(left_vtx and right_vtx)
        # put every right-side vertex on the pelvis, then mirror the left side across
        ip = names.index("pelvis")
        out = list(flat)
        for v in right_vtx:
            for c in range(n):
                out[v * n + c] = 1.0 if c == ip else 0.0
        importer.set_all_weights(sc, m, out, n, nv)
        skin_tools.mirror_weights(m, "L->R")
        flat, n, infl, nv = skin_tools.read_weights(sc, m)
        names = [importer.get_s2_name(j) for j in infl]
        tops = [names[max(range(n), key=lambda c: flat[v * n + c])] for v in right_vtx]
        self.assertFalse([t for t in tops if t.endswith("_L")], tops)
        self.assertGreater(sum(1 for t in tops if t.endswith("_R")), 3)      # R joints received the mirrored weights

    def test_smooth_prune_copy_paste_lock_select(self):
        m, sc = self._bound()
        nvtx = cmds.polyEvaluate(m, vertex=True)
        flat, n, infl, nv = skin_tools.read_weights(sc, m)
        # smooth keeps weights normalized
        self.assertEqual(skin_tools.smooth_weights(m, [0, 1, 2], 1, 0.5), 3)
        flat, n, infl, nv = skin_tools.read_weights(sc, m)
        for v in range(nv):
            self.assertAlmostEqual(sum(flat[v * n:(v + 1) * n]), 1.0, 3)
        # copy/paste
        clip = skin_tools.copy_vertex_weights(m, [0, 1, 2])
        self.assertAlmostEqual(sum(clip.values()), 1.0, 4)
        skin_tools.paste_vertex_weights(m, [nvtx - 1, nvtx - 2])
        flat, n, infl, nv = skin_tools.read_weights(sc, m)
        got = {infl[c]: flat[(nvtx - 1) * n + c] for c in range(n) if flat[(nvtx - 1) * n + c] > 1e-6}
        for k, w in clip.items():
            self.assertAlmostEqual(got.get(k, 0.0), w, 3)
        # prune
        st = skin_tools.prune_small_weights(m, 0.4)
        self.assertEqual(st["vertices"], nvtx)
        # select influenced
        ids = skin_tools.select_influenced(m, infl[0], 0.01)
        self.assertTrue(ids)
        # lock
        skin_tools.lock_influence(infl[0], True)
        self.assertTrue(dict(skin_tools.list_influences(m))[infl[0]])
        skin_tools.lock_influence(infl[0], False)
        self.assertFalse(dict(skin_tools.list_influences(m))[infl[0]])

    def test_add_all_influences(self):
        m, _sc = self._bound()
        added = sf.add_all_influences(m, self.fit["root"])
        self.assertGreater(added, 0)
        infl = cmds.skinCluster(exporter.find_skin_cluster(m), query=True, influence=True)
        self.assertEqual(len(infl), len(HERO))

    # ---- hero proportions / weapon
    def _rigid_cube(self, name, at, joint):
        c = cmds.polyCube(name=name, width=0.2, height=0.2, depth=0.2)[0]
        cmds.move(at[0], at[1], at[2], c)
        cmds.makeIdentity(c, apply=True, translate=True)
        skin_tools.apply_vertex_weights(c, [[(joint, 1.0)]] * cmds.polyEvaluate(c, vertex=True), 1)
        return cmds.ls(c, long=True)[0]

    def test_match_hero_proportions_keeps_parts_joined(self):
        m, _sc = self._bound()
        fj = {importer.get_s2_name(x): x for x in sf.ordered_joints(self.fit["root"])}
        # rigid "upper arm" pieces: one at the shoulder, one at the elbow end of the upper arm
        start = self._rigid_cube("piece_start", wpos(fj["arm_upper_L"]), fj["arm_upper_L"])
        end = self._rigid_cube("piece_end", wpos(fj["arm_lower_L"]), fj["arm_upper_L"])
        hand = self._rigid_cube("piece_hand", wpos(fj["hand_L"]), fj["hand_L"])
        before = (wpos(fj["arm_lower_L"]) - wpos(fj["arm_upper_L"])).length()
        moved = sf.match_hero_proportions([m, start, end, hand], self.fit["root"])
        self.assertGreater(moved, 0)
        for j in fj.values():                                   # hero bone lengths
            t, _jo, _r = sf._default_values(j)
            self.assertTrue(close(cmds.getAttr(j + ".translate")[0], t, 1e-4), j)
        after = (wpos(fj["arm_lower_L"]) - wpos(fj["arm_upper_L"])).length()
        self.assertNotAlmostEqual(before, after, 2)
        center = lambda n: om.MVector(*[sum(p[i] for p in points(n)) / len(points(n)) for i in range(3)])
        # (the cubes' own corners get the stretch too, so their centres move by a hair)
        self.assertTrue(close(center(start), wpos(fj["arm_upper_L"]), 0.02))   # piece start stays on its joint
        self.assertTrue(close(center(end), wpos(fj["arm_lower_L"]), 0.02))     # ... and reaches the next joint
        self.assertTrue(close(center(hand), wpos(fj["hand_L"]), 1e-3))         # end bone parts follow rigidly
        for n in (m, start, end, hand):                                       # still skinned, at the bind pose
            self.assertTrue(exporter.find_skin_cluster(n), n)
        # rotating a joint now moves the parts together: the elbow end of the upper arm stays on the forearm joint
        cmds.rotate(0, 0, 40, fj["arm_upper_L"], relative=True)
        self.assertTrue(close(center(end), wpos(fj["arm_lower_L"]), 0.02))

    def test_attach_as_weapon(self):
        self._bound()
        fj = {importer.get_s2_name(x): x for x in sf.ordered_joints(self.fit["root"])}
        staff = cmds.polyCylinder(name="staff", radius=1, height=80)[0]
        hp = wpos(fj["hand_R"])
        cmds.move(hp.x - 10, hp.y + 5, hp.z, staff)            # held 5 cm below the middle of the staff
        cmds.makeIdentity(staff, apply=True, translate=True)
        wj = sf.attach_as_weapon([staff], self.fit["root"])
        self.assertEqual(importer.get_s2_name(wj), "weapon")
        sc = exporter.find_skin_cluster(staff)
        self.assertEqual([importer.get_s2_name(j) for j in cmds.skinCluster(sc, query=True, influence=True)],
                         ["weapon"])
        pts = points(staff)
        mid = [(min(p[i] for p in pts) + max(p[i] for p in pts)) / 2 for i in range(3)]
        w = wpos(wj)
        self.assertAlmostEqual(mid[0], w.x, 3)                 # the grip is on the weapon bone
        self.assertAlmostEqual(mid[2], w.z, 3)
        self.assertAlmostEqual(mid[1] - 5.0, w.y, 3)

    def test_match_hero_proportions_keeps_children_on_their_parent_part(self):
        # torso and sleeve only (the clavicle carries no weight): the sleeve must stay on the torso's edge even
        # though the hero's shoulder sits elsewhere
        self._bound()
        fj = {importer.get_s2_name(x): x for x in sf.ordered_joints(self.fit["root"])}
        shoulder = wpos(fj["arm_upper_L"])
        torso_edge = self._rigid_cube("torso_edge", shoulder, fj["spine_2"])
        sleeve = self._rigid_cube("sleeve", shoulder, fj["arm_upper_L"])
        head = self._rigid_cube("head_piece", wpos(fj["head"]), fj["head"])     # the torso stretches up to the head
        sf.match_hero_proportions([torso_edge, sleeve, head], self.fit["root"])
        center = lambda n: om.MVector(*[sum(p[i] for p in points(n)) / len(points(n)) for i in range(3)])
        self.assertTrue(close(center(torso_edge), center(sleeve), 0.02), (center(torso_edge), center(sleeve)))
