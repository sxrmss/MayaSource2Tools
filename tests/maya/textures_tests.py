"""mayapy tests for the Textures & UVs tools (loaded by run_tests.py after maya.standalone is up)."""
import os
import struct
import tempfile
import unittest
import zlib

from maya import cmds


def _write_png(path, w=4, h=4, alpha_fn=None):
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


def approx(a, b, tol):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


class TexturesTests(unittest.TestCase):
    def setUp(self):
        cmds.file(new=True, force=True)
        self.tmp = tempfile.mkdtemp()
        from source2_tools.maya_io import textures, materials_export
        self.tx, self.mx = textures, materials_export

    def _plane(self, name="plane"):
        t = cmds.polyPlane(name=name, subdivisionsX=2, subdivisionsY=2, axis=(0, 1, 0), width=1, height=1)[0]
        return t, cmds.listRelatives(t, shapes=True, fullPath=True)[0]

    def _by_code(self, items):
        return {i.code: i for i in items}

    def _assign(self, t, name):
        sh = cmds.shadingNode("lambert", asShader=True, name=name)
        sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=name + "SG")
        cmds.connectAttr(sh + ".outColor", sg + ".surfaceShader")
        cmds.sets(t, edit=True, forceElement=sg)
        return sh

    def test_uv_checks_flipped_outside_zero_missing(self):
        t, shape = self._plane()
        base = self._by_code(self.tx.check_uvs([t]))
        for code in ("no_uvs", "flipped", "outside_0_1", "zero_area", "multi_uv_sets"):
            self.assertEqual(base[code].level, "ok", code)
        cmds.polyFlipUV("%s.f[0]" % t, flipType=0, local=True, usePivot=False)
        cmds.polyEditUV(cmds.polyListComponentConversion("%s.f[1]" % t, toUV=True), u=3.0, v=0.0)
        cmds.polyEditUV(cmds.polyListComponentConversion("%s.f[2]" % t, toUV=True), scaleU=0.0, scaleV=0.0,
                        pivotU=0.5, pivotV=0.5)
        cmds.polyMapDel("%s.f[3]" % t)
        res = self._by_code(self.tx.check_uvs([t]))
        self.assertEqual(res["no_uvs"].items[shape], [3])
        self.assertEqual(res["no_uvs"].level, "error")
        self.assertIn(1, res["outside_0_1"].items[shape])
        self.assertIn(0, res["flipped"].items[shape])
        self.assertIn(2, res["zero_area"].items[shape])
        self.assertEqual(self.tx.select_items([res["no_uvs"]]), 1)
        self.assertEqual(cmds.ls(selection=True, flatten=True), [t + ".f[3]"])

    def test_uv_overlap_and_multiple_sets(self):
        a, _s = self._plane("a")
        cmds.polyMapCut("%s.e[:]" % a)
        res = self._by_code(self.tx.check_uvs([a]))
        self.assertEqual(res["overlap"].level, "ok")
        f3 = cmds.polyListComponentConversion("%s.f[3]" % a, toUV=True)
        f0 = cmds.polyListComponentConversion("%s.f[0]" % a, toUV=True)
        uv3 = cmds.polyEditUV(f3, query=True)
        uv0 = cmds.polyEditUV(f0, query=True)
        cmds.polyEditUV(f0, u=uv3[0] - uv0[0] + 0.01, v=uv3[1] - uv0[1] + 0.01, relative=True)
        res = self._by_code(self.tx.check_uvs([a]))
        self.assertEqual(res["overlap"].level, "info")
        self.assertTrue(res["overlap"].count >= 2)
        cmds.polyUVSet(a, create=True, uvSet="uvSet2")
        self.assertEqual(self._by_code(self.tx.check_uvs([a]))["multi_uv_sets"].level, "info")

    def test_texture_checks(self):
        t, _s = self._plane()
        sh = self._assign(t, "texMat")
        f = _file_node(os.path.join(self.tmp, "gone.png"))
        cmds.connectAttr(f + ".outColor", sh + ".color")
        items = self.tx.check_textures([t])
        self.assertTrue(any(i.level == "error" and "missing" in i.title for i in items))
        p = _write_png(os.path.join(self.tmp, "npot.png"), 6, 4, alpha_fn=lambda x, y: 0 if x < 3 else 255)
        cmds.setAttr(f + ".fileTextureName", p.replace("\\", "/"), type="string")
        items = self.tx.check_textures([t])
        self.assertTrue(any("power-of-two" in i.title for i in items))
        self.assertTrue(any(i.code == "tex_alpha" and "alpha test on" in i.title for i in items))
        self.mx.set_s2_setting(sh, "s2_alpha_test", False)
        items = self.tx.check_textures([t])
        self.assertTrue(any(i.code == "tex_alpha" and "NOT used" in i.title for i in items))
        opaque = _write_png(os.path.join(self.tmp, "opaque.png"), 4, 4)
        cmds.setAttr(f + ".fileTextureName", opaque.replace("\\", "/"), type="string")
        self.mx.set_s2_setting(sh, "s2_alpha_test", True)
        items = self.tx.check_textures([t])
        self.assertTrue(any(i.code == "tex_alpha" and i.level == "warn" for i in items))

    def test_settings_flow_into_hero_material(self):
        sh = cmds.shadingNode("lambert", asShader=True, name="flow")
        mat, _w = self.mx.material_from_shader(sh)
        self.assertAlmostEqual(mat.roughness, 0.75)
        self.assertAlmostEqual(mat.metalness, 0.0)
        self.assertEqual(tuple(mat.outline_tint), (0.05, 0.03, 0.05))
        self.assertAlmostEqual(mat.outline_mask, 0.85)
        self.assertAlmostEqual(mat.rim_light, 0.15)
        self.assertFalse(mat.alpha_test or mat.double_sided or mat.self_illum)
        mask = _write_png(os.path.join(self.tmp, "glow.png"))
        for k, v in (("s2_roughness", 0.2), ("s2_metalness", 0.9), ("s2_outline_tint", (0.5, 0.25, 0.125)),
                     ("s2_outline_strength", 0.4), ("s2_rim_light", 0.6), ("s2_double_sided", True),
                     ("s2_self_illum", mask)):
            self.mx.set_s2_setting(sh, k, v)
        got = self.mx.get_s2_settings(sh)
        self.assertIsNone(got["s2_alpha_test"])
        self.assertEqual(got["s2_double_sided"], True)
        mat, _w = self.mx.material_from_shader(sh)
        self.assertAlmostEqual(mat.roughness, 0.2)
        self.assertAlmostEqual(mat.metalness, 0.9)
        self.assertTrue(approx(mat.outline_tint, (0.5, 0.25, 0.125), 1e-5))
        self.assertAlmostEqual(mat.outline_mask, 0.4, places=5)
        self.assertAlmostEqual(mat.rim_light, 0.6, places=5)
        self.assertTrue(mat.double_sided)
        self.assertEqual(os.path.normcase(mat.self_illum), os.path.normcase(os.path.normpath(mask)))
        self.mx.set_s2_setting(sh, "s2_roughness", None)
        self.assertAlmostEqual(self.mx.material_from_shader(sh)[0].roughness, 0.75)
        self.mx.clear_s2_settings(sh)
        self.assertTrue(all(v is None for v in self.mx.get_s2_settings(sh).values()))

    def test_settings_written_to_vmat(self):
        t, _s = self._plane()
        sh = self._assign(t, "vm")
        self.mx.set_s2_setting(sh, "s2_roughness", 0.1)
        self.mx.set_s2_setting(sh, "s2_outline_tint", (1.0, 0.0, 0.0))
        out = os.path.join(self.tmp, "c")
        rel = self.mx.export_materials([t], out, "models/heroes_wip/zz/materials/m")[sh]
        txt = open(os.path.join(out, *rel.split("/"))).read()
        self.assertIn('"TextureRoughness1"\t"[0.1 0.1 0.1 0]"', txt)
        self.assertIn('"g_vSolidOutlineTint"\t"[1 0 0 0]"', txt)

    def test_alpha_auto_vs_forced(self):
        opaque = _write_png(os.path.join(self.tmp, "o.png"))
        cut = _write_png(os.path.join(self.tmp, "k.png"), alpha_fn=lambda x, y: 0 if x < 2 else 255)
        sh = cmds.shadingNode("lambert", asShader=True)
        f = _file_node(opaque)
        cmds.connectAttr(f + ".outColor", sh + ".color")
        self.assertFalse(self.mx.material_from_shader(sh)[0].alpha_test)
        self.mx.set_s2_setting(sh, "s2_alpha_test", True)
        m, w = self.mx.material_from_shader(sh)
        self.assertTrue(m.alpha_test)
        self.assertTrue(any("no transparent pixels" in x for x in w))
        cmds.setAttr(f + ".fileTextureName", cut.replace("\\", "/"), type="string")
        self.mx.set_s2_setting(sh, "s2_alpha_test", None)
        self.assertTrue(self.mx.material_from_shader(sh)[0].alpha_test)
        self.mx.set_s2_setting(sh, "s2_alpha_test", False)
        self.assertFalse(self.mx.material_from_shader(sh)[0].alpha_test)

    def test_material_table_assign_rename_select(self):
        t, _s = self._plane()
        cmds.select("%s.f[0:1]" % t)
        sh = self.tx.assign_new_material("Face Skin!")
        self.assertEqual(cmds.getAttr(sh + ".s2_material_name"), "Face Skin!")
        by = {r.shader: r for r in self.tx.list_materials([t])}
        self.assertEqual(by[sh].engine_name, "face_skin")
        self.assertEqual(by[sh].face_count, 2)
        self.assertEqual(sum(r.face_count for r in by.values()), 4)
        sh2, eng = self.tx.rename_material(sh, "Arm Plate")
        self.assertEqual(eng, "arm_plate")
        self.assertTrue(cmds.objExists("Arm_Plate_SG"))
        r = [x for x in self.tx.list_materials([t]) if x.shader == sh2][0]
        self.assertEqual(r.engine_name, "arm_plate")
        self.assertEqual(self.tx.select_material_faces([r]), 2)
        self.assertEqual(sorted(cmds.ls(selection=True, flatten=True)), [t + ".f[0]", t + ".f[1]"])
        col = _write_png(os.path.join(self.tmp, "c.png"))
        nrm = _write_png(os.path.join(self.tmp, "n.png"))
        f1 = self.tx.set_color_texture(sh2, nrm)
        f2 = self.tx.set_color_texture(sh2, col)
        self.assertEqual(f1, f2)
        self.tx.set_normal_texture(sh2, nrm)
        r = [x for x in self.tx.list_materials([t]) if x.shader == sh2][0]
        self.assertTrue(r.color_path.endswith("c.png") and r.normal_path.endswith("n.png"))
        mat, _w = self.mx.material_from_shader(sh2)
        self.assertTrue(mat.color.endswith("c.png") and mat.normal.endswith("n.png"))
        self.tx.clear_normal_texture(sh2)
        r = [x for x in self.tx.list_materials([t]) if x.shader == sh2][0]
        self.assertEqual(r.normal_path, "")

    def test_checker_toggle_restores_exactly(self):
        col = _write_png(os.path.join(self.tmp, "c.png"))
        a = cmds.shadingNode("lambert", asShader=True, name="withTex")
        cmds.connectAttr(_file_node(col) + ".outColor", a + ".color")
        b = cmds.shadingNode("lambert", asShader=True, name="flat")
        cmds.setAttr(b + ".color", 0.25, 0.5, 0.75, type="double3")
        fnode = cmds.listConnections(a + ".color", source=True)[0]
        before = cmds.getAttr(fnode + ".fileTextureName")
        self.assertFalse(self.tx.checker_active([a, b]))
        self.assertEqual(self.tx.checker_on([a, b]), 2)
        self.assertTrue(self.tx.checker_active([a, b]))
        self.assertIn("uv_checker", cmds.getAttr(fnode + ".fileTextureName"))
        self.assertTrue(self.mx.material_from_shader(a)[0].color.endswith("c.png"))
        self.assertEqual(self.mx.material_from_shader(b)[0].color, "")
        self.tx.checker_off([a, b])
        self.assertFalse(self.tx.checker_active())
        self.assertEqual(cmds.getAttr(fnode + ".fileTextureName"), before)
        self.assertFalse(cmds.listConnections(b + ".color", source=True))
        self.assertTrue(approx(cmds.getAttr(b + ".color")[0], (0.25, 0.5, 0.75), 1e-6))

    def test_uv_snapshot(self):
        t, _s = self._plane()
        rows = self.tx.list_materials([t])
        path = self.tx.uv_snapshot(rows[0], os.path.join(self.tmp, "uv"), size=256, antialias=True)
        self.assertTrue(path.endswith("_uv.png"))
        self.assertTrue(os.path.getsize(path) > 100)

    def test_tab_constructs(self):
        import subprocess
        import sys
        here = os.path.dirname(os.path.abspath(__file__))
        r = subprocess.run([sys.executable, os.path.join(here, "tab_check.py")], capture_output=True, text=True,
                           timeout=300)
        out = (r.stdout or "") + (r.stderr or "")
        if "SKIP:" in out:
            self.skipTest(out.strip())
        self.assertEqual(r.returncode, 0, out[-2000:])
        self.assertIn("TAB OK", out)
