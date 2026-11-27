"""Textures & UVs: material table data, texture assignment, hero reference textures, UV tools and checks.

Everything here is plain functions (no Qt) so it can be tested with mayapy; ``ui/tab_textures.py`` is the front end.

Shader settings the Deadlock build reads live on the shader as ``s2_*`` attributes (see
``materials_export.get_s2_settings`` / ``set_s2_setting``).
"""
from __future__ import annotations

import os
import re
import tempfile

import maya.api.OpenMaya as om
from maya import cmds, mel

from ..pipeline import texcheck
from ..pipeline.materials import sanitize_name
from . import importer, materials_export as mx

__all__ = ["resolve_meshes", "list_materials", "set_color_texture", "set_normal_texture", "clear_normal_texture",
           "reload_texture", "assign_new_material", "rename_material", "select_material_faces", "load_hero_textures",
           "hero_texture_dir", "open_folder", "open_uv_editor", "uv_snapshot", "checker_on", "checker_off",
           "checker_active", "check_uvs", "check_textures", "select_items", "convert_to_png", "CheckItem"]

COLOR_PLUGS = ("baseColor", "color", "diffuseColor", "base_color")
run_mel = getattr(mel, "eval")


# --------------------------------------------------------------------------- scope
def _mesh_shapes(node):
    """Non-intermediate mesh shapes (long names) of a transform / shape / group (all descendants)."""
    if not cmds.objExists(node):
        return []
    if cmds.nodeType(node) == "mesh":
        shapes = [node]
    else:
        shapes = cmds.listRelatives(node, allDescendents=True, type="mesh", fullPath=True) or []
    out = []
    for s in cmds.ls(shapes, long=True):
        if not cmds.getAttr(s + ".intermediateObject") and s not in out:
            out.append(s)
    return out


def _transform_of(shape):
    return (cmds.listRelatives(shape, parent=True, fullPath=True) or [shape])[0]


def resolve_meshes(scope="auto"):
    """Mesh transforms the tab works on.  ``scope``: ``auto`` (selection, else swap/custom group, else all
    non-hero meshes), ``selection``, ``swap``, ``custom``, ``hero`` or ``scene``."""
    def from_nodes(nodes):
        out = []
        for n in nodes:
            n = n.split(".")[0]
            for s in _mesh_shapes(n):
                t = _transform_of(s)
                if t not in out:
                    out.append(t)
        return out

    def group(kind):
        from . import hero_workflow as hw
        g = hw.find_group(kind)
        return from_nodes([g]) if g else []

    sel = cmds.ls(selection=True, long=True) or []
    if scope in ("auto", "selection"):
        r = from_nodes(sel)
        if r or scope == "selection":
            return r
    if scope in ("auto", "swap"):
        r = group("swap")
        if r or scope == "swap":
            return r
    if scope in ("auto", "custom"):
        r = group("custom")
        if r or scope == "custom":
            return r
    if scope == "hero":
        return group("hero")
    everything = from_nodes(cmds.ls(type="mesh", long=True) or [])
    if scope == "scene":
        return everything
    heroes = set(group("hero"))
    return [m for m in everything if m not in heroes]


# --------------------------------------------------------------------------- material table
_FACE_RE = re.compile(r"\.f\[(\d+)(?::(\d+))?\]$")


def _sg_faces(sg, shapes):
    """``{shape: [face ids]}`` of the faces of ``shapes`` assigned to ``sg``."""
    members = cmds.sets(sg, query=True) or []
    out = {}
    if not members:
        return out
    shapeset = set(shapes)
    for m in cmds.ls(members, long=True):
        base = m.split(".")[0]
        if "." in m:
            mt = _FACE_RE.search(m)
            shape = base
            if cmds.nodeType(base) == "transform":
                kids = _mesh_shapes(base)
                shape = kids[0] if kids else base
            if shape not in shapeset or not mt:
                continue
            a = int(mt.group(1))
            b = int(mt.group(2)) if mt.group(2) else a
            out.setdefault(shape, []).extend(range(a, b + 1))
        else:
            for s in (_mesh_shapes(base) if cmds.nodeType(base) != "mesh" else [base]):
                if s in shapeset:
                    out[s] = list(range(cmds.polyEvaluate(s, face=True)))
    return out


def raw_file_path(fnode):
    """File texture path of a file node as stored (also when the file is missing); checker backups resolved."""
    if not fnode or not cmds.objExists(fnode):
        return ""
    if cmds.attributeQuery("s2_checker_backup", node=fnode, exists=True):
        return cmds.getAttr(fnode + ".s2_checker_backup") or ""
    p = cmds.getAttr(fnode + ".fileTextureName") or ""
    return os.path.normpath(p) if p and os.path.isabs(p) else p


class MaterialRow(object):
    """One shader used by the scope: everything the table / detail panel shows."""

    def __init__(self, shader, sg, faces):
        self.shader = shader
        self.sg = sg
        self.faces = faces                                  # {shape: [face ids]}
        self.face_count = sum(len(v) for v in faces.values())
        self.color_file, _a = mx._file_of_attr(shader, mx.COLOR_ATTRS)
        self.color_path = raw_file_path(self.color_file) if self.color_file else ""
        self.normal_file, _p = mx._normal_file(shader)
        self.normal_path = raw_file_path(self.normal_file) if self.normal_file else ""
        self.settings = mx.get_s2_settings(shader)
        self.display_name = mx.shader_material_name(shader)
        self.engine_name = sanitize_name(self.display_name)

    @property
    def meshes(self):
        return [_transform_of(s) for s in self.faces]


def list_materials(meshes):
    """``[MaterialRow]`` for every surface shader used by ``meshes``."""
    shapes = []
    for m in meshes:
        shapes.extend(_mesh_shapes(m))
    rows = []
    seen = set()
    for shader in sorted(mx.shaders_of_meshes(meshes)):
        for sg in cmds.listConnections(shader + ".outColor", type="shadingEngine") or []:
            if sg in seen:
                continue
            faces = _sg_faces(sg, shapes)
            if faces:
                seen.add(sg)
                rows.append(MaterialRow(shader, sg, faces))
    return rows


class undo_chunk(object):
    """``with undo_chunk("name"):`` groups edits into one undo step."""

    def __init__(self, name):
        self.name = name

    def __enter__(self):
        cmds.undoInfo(openChunk=True, chunkName=self.name)

    def __exit__(self, *a):
        cmds.undoInfo(closeChunk=True)


# --------------------------------------------------------------------------- texture assignment
def _color_plug(shader):
    for a in COLOR_PLUGS:
        if cmds.attributeQuery(a, node=shader, exists=True):
            return "%s.%s" % (shader, a)
    raise RuntimeError("%s has no colour attribute" % shader)


def _nice(shader):
    return re.sub(r"[^0-9A-Za-z_]", "_", shader.split("|")[-1])


def _viewport_refresh():
    try:
        cmds.refresh(force=True)
    except Exception:
        pass


def set_color_texture(shader, path):
    """Point the shader's colour at ``path`` (creates the file node when there is none).  Updates the viewport."""
    checker_off([shader])
    path = (path or "").replace("\\", "/")
    f, _a = mx._file_of_attr(shader, mx.COLOR_ATTRS)
    if f and cmds.nodeType(f) == "file":
        cmds.setAttr(f + ".fileTextureName", path, type="string")
    else:
        f = importer._make_file_node(path)
        f = cmds.rename(f, "%s_color_file" % _nice(shader))
        cmds.connectAttr(f + ".outColor", _color_plug(shader), force=True)
    _viewport_refresh()
    return f


def set_normal_texture(shader, path):
    """Tangent-space normal map (file -> bump2d -> shader normalCamera)."""
    path = (path or "").replace("\\", "/")
    nf, _p = mx._normal_file(shader)
    if nf and cmds.nodeType(nf) == "file":
        cmds.setAttr(nf + ".fileTextureName", path, type="string")
        return nf
    f = importer._make_file_node(path, raw=True)
    f = cmds.rename(f, "%s_normal_file" % _nice(shader))
    bump = cmds.shadingNode("bump2d", asUtility=True, name="%s_bump" % _nice(shader))
    cmds.setAttr(bump + ".bumpInterp", 1)
    cmds.connectAttr(f + ".outAlpha", bump + ".bumpValue", force=True)
    cmds.connectAttr(bump + ".outNormal", shader + ".normalCamera", force=True)
    _viewport_refresh()
    return f


def _delete_with_place2d(node):
    p2d = (cmds.listConnections(node, type="place2dTexture") or []) if cmds.nodeType(node) == "file" else []
    cmds.delete(node)
    for p in p2d:
        if cmds.objExists(p) and not cmds.listConnections(p, source=False, destination=True):
            cmds.delete(p)


def clear_normal_texture(shader):
    """Disconnect the normal map (the bump2d + file nodes are removed)."""
    nf, _p = mx._normal_file(shader)
    up = cmds.listConnections(shader + ".normalCamera", source=True, destination=False) or []
    doomed = []
    for u in up:
        doomed.append(u)
        if cmds.nodeType(u) == "bump2d":
            doomed.extend(cmds.listConnections(u + ".bumpValue", source=True, destination=False) or [])
    if nf:
        doomed.append(nf)
    for n in dict.fromkeys(doomed):
        if cmds.objExists(n) and cmds.nodeType(n) in ("bump2d", "file", "aiNormalMap"):
            _delete_with_place2d(n)
    _viewport_refresh()


def reload_texture(shader):
    """Re-read the shader's colour (and normal) image from disk."""
    n = 0
    for f in (mx._file_of_attr(shader, mx.COLOR_ATTRS)[0], mx._normal_file(shader)[0]):
        if f and cmds.objExists(f) and cmds.nodeType(f) == "file":
            try:
                run_mel('AEfileTextureReloadCmd "%s.fileTextureName"' % f)
            except Exception:
                p = cmds.getAttr(f + ".fileTextureName")
                cmds.setAttr(f + ".fileTextureName", p, type="string")
            n += 1
    _viewport_refresh()
    return n


def convert_to_png(path, out_dir=None):
    """Convert any image Maya can read to PNG next to ``path`` (or in ``out_dir``).  Returns the new path."""
    im = om.MImage()
    im.readFromFile(path)
    out_dir = out_dir or os.path.dirname(path)
    dst = os.path.join(out_dir, os.path.splitext(os.path.basename(path))[0] + ".png")
    im.writeToFile(dst, "png")
    return dst


# --------------------------------------------------------------------------- materials
def _ranges(shape, kind, ids):
    """Compact ``shape.f[a:b]`` strings for unique ids."""
    ids = sorted(set(ids))
    out = []
    i = 0
    while i < len(ids):
        j = i
        while j + 1 < len(ids) and ids[j + 1] == ids[j] + 1:
            j += 1
        out.append("%s.%s[%d:%d]" % (shape, kind, ids[i], ids[j]) if j > i else "%s.%s[%d]" % (shape, kind, ids[i]))
        i = j + 1
    return out


def selected_faces():
    """``[component strings]`` for the selected faces (objects -> all their faces, vertices/edges -> faces)."""
    out = []
    for s in cmds.ls(selection=True, long=True) or []:
        if ".f[" in s:
            out.append(s)
        elif ".vtx[" in s or ".e[" in s:
            out.extend(cmds.polyListComponentConversion(s, toFace=True) or [])
        else:
            for sh in _mesh_shapes(s):
                out.append("%s.f[0:%d]" % (sh, cmds.polyEvaluate(sh, face=True) - 1))
    return out


def assign_new_material(name, faces=None, color_path=None):
    """Lambert + shading group named ``name`` (made unique) on ``faces`` (default: selected faces).

    Returns the shader.  ``s2_material_name`` records the artist's name; the engine name is its sanitized form.
    """
    faces = faces if faces is not None else selected_faces()
    if not faces:
        raise RuntimeError("Select some faces (or an object) first.")
    base = re.sub(r"[^0-9A-Za-z_]", "_", name.strip()) or "material"
    if base[0].isdigit():
        base = "m_" + base
    shader = cmds.shadingNode("lambert", asShader=True, name=base)
    sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=shader + "_SG")
    cmds.connectAttr(shader + ".outColor", sg + ".surfaceShader", force=True)
    cmds.sets(faces, edit=True, forceElement=sg)
    mx._set_str(shader, "s2_material_name", name.strip() or base)
    if color_path:
        set_color_texture(shader, color_path)
    return shader


def rename_material(shader, new_name):
    """Rename shader + shading group; ``s2_material_name`` (used for the engine .vmat name) follows.

    Returns ``(new shader name, engine name)``.
    """
    new_name = (new_name or "").strip()
    if not new_name:
        raise ValueError("Empty material name")
    sgs = cmds.listConnections(shader + ".outColor", type="shadingEngine") or []
    node = re.sub(r"[^0-9A-Za-z_]", "_", new_name)
    if node[0].isdigit():
        node = "m_" + node
    shader = cmds.rename(shader, node)
    for sg in sgs:
        if sg not in ("initialShadingGroup", "initialParticleSE"):
            cmds.rename(sg, shader + "_SG")
    mx._set_str(shader, "s2_material_name", new_name)
    return shader, sanitize_name(new_name)


def select_material_faces(rows, add=False):
    """Select the faces that use the material(s) of ``rows`` (``MaterialRow``s).  Returns the face count."""
    comps = []
    n = 0
    for r in rows:
        for shape, ids in r.faces.items():
            comps.extend(_ranges(shape, "f", ids))
            n += len(ids)
    if comps:
        cmds.select(comps, add=add, replace=not add)
    return n


# --------------------------------------------------------------------------- hero textures
def open_folder(path):
    """Show ``path`` (folder, or the folder of a file) in the OS file browser."""
    if not path:
        return False
    p = os.path.normpath(path)
    if os.path.isfile(p):
        p = os.path.dirname(p)
    if not os.path.isdir(p):
        return False
    if os.name == "nt":
        os.startfile(p)  # noqa: S606
    else:
        import subprocess
        import sys
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", p])
    return True


def _hero_group_info(hero):
    """``(codename, workspace, hero_dir, model_dir_rel, group or None)`` from a hero group or a codename."""
    from . import hero_workflow as hw
    if hero and cmds.objExists(hero):
        info = hw.hero_info(hero)
        if info:
            rel = info["vmdl_rel"].rsplit("/", 1)[0] if info.get("vmdl_rel") else "models/heroes_wip/%s" % info["codename"]
            return info["codename"], info["workspace"], info["hero_dir"], rel, info["group"]
    code = hw.short_code(hero)
    if not code:
        raise RuntimeError("No hero selected.")
    for t in cmds.ls("%s_hero*" % code, type="transform", long=True) or []:
        if hw.hero_info(t):
            return _hero_group_info(t)
    from ..ui import panel
    ws = panel.workspace_dir()
    return code, ws, os.path.join(ws, code, "decompiled"), "models/heroes_wip/%s" % code, None


def hero_texture_dir(hero):
    """Folder holding the hero's decompiled materials + PNG textures (may not exist yet)."""
    code, ws, _hd, _rel, _g = _hero_group_info(hero)
    return os.path.join(ws, code, "hero_materials")


def hero_texture_files(hero):
    """``[(material stem, color png path)]`` already extracted for ``hero``."""
    from ..pipeline import decompile
    out = []
    root = hero_texture_dir(hero)
    for dp, _dn, fns in os.walk(root):
        for fn in sorted(fns):
            if fn.endswith(".vmat"):
                tex = decompile.read_vmat_textures(os.path.join(dp, fn))
                col = tex.get("TextureColor1", "")
                png = os.path.join(root, *col.split("/"))
                if col.lower().endswith(".png") and os.path.isfile(png):
                    out.append((fn[:-5], png))
    return out


def _vmat_key(p):
    p = (p or "").replace("\\", "/").lower()
    for e in (".vmat_c", ".vmat"):
        if p.endswith(e):
            p = p[:-len(e)]
    return p.lstrip("/")


def _const_rgb(text):
    m = re.match(r"\s*\[\s*([-\d.eE]+)\s+([-\d.eE]+)\s+([-\d.eE]+)", text or "")
    return tuple(float(x) for x in m.groups()) if m else ()


def _meshes_of(group):
    out = []
    for s in _mesh_shapes(group):
        t = _transform_of(s)
        if t not in out:
            out.append(t)
    return out


def load_hero_textures(hero, deadlock_root=None, normals=False, force=False, log=None, shaders=None):
    """Give the imported hero meshes their real textures in the viewport.

    ``hero`` = hero group (``necro_hero``) or codename.  Hero materials are decompiled once
    (``decompile.decompile_materials`` -> ``<workspace>/<code>/hero_materials``) and every shader whose
    ``s2_material_path`` / ``s2_material_name`` matches a hero vmat gets its ``TextureColor1`` PNG (constant colours
    become the shader colour).  Returns dict(folder, assigned=[(shader, png)], missing=[shader], vmats=n).
    """
    from ..pipeline import decompile, paths
    say = log or (lambda _m: None)
    code, _ws, _hd, rel, group = _hero_group_info(hero)
    out_dir = hero_texture_dir(hero)
    vmats = []
    if os.path.isdir(out_dir) and not force:
        for dp, _dn, fns in os.walk(out_dir):
            vmats += [os.path.join(dp, f) for f in fns if f.endswith(".vmat")]
    if not vmats:
        dl = deadlock_root or paths.Settings().deadlock_root()
        if not dl:
            raise RuntimeError("Deadlock folder not found (Setup tab): cannot extract the hero's textures.")
        say("decompiling %s materials (Source2Viewer) ..." % code)
        vmats = decompile.decompile_materials(dl, [rel.rstrip("/") + "/materials/"], out_dir)
        if not vmats:
            raise RuntimeError("No materials found for %s under %s/materials/" % (code, rel))
    by_key = {}
    by_stem = {}
    for v in vmats:
        rp = os.path.relpath(v, out_dir).replace("\\", "/")
        by_key[_vmat_key(rp)] = v
        by_stem[os.path.splitext(os.path.basename(v))[0].lower()] = v
    if shaders is None:
        shaders = list(mx.shaders_of_meshes(_meshes_of(group) if group else resolve_meshes("hero")))
    assigned, missing = [], []
    for sh in shaders:
        key = _vmat_key(cmds.getAttr(sh + ".s2_material_path")) if cmds.attributeQuery(
            "s2_material_path", node=sh, exists=True) else ""
        v = by_key.get(key) or by_stem.get(mx.shader_material_name(sh).lower())
        if not v:
            missing.append(sh)
            continue
        tex = decompile.read_vmat_textures(v)
        col = tex.get("TextureColor1", "")
        png = os.path.join(out_dir, *col.split("/")) if col.lower().endswith((".png", ".tga")) else ""
        if png and os.path.isfile(png):
            set_color_texture(sh, png)
            mx._set_str(sh, "s2_hero_texture", png)
            assigned.append((sh, png))
        else:
            rgb = _const_rgb(col) or _const_rgb(tex.get("TextureNprTramsissiveColor1", ""))
            if rgb:
                try:
                    cmds.setAttr(sh + ".color", rgb[0], rgb[1], rgb[2], type="double3")
                except Exception:
                    pass
            missing.append(sh)
            continue
        nrm = tex.get("TextureNormal1", "")
        if normals and nrm.lower().endswith(".png") and os.path.isfile(os.path.join(out_dir, *nrm.split("/"))):
            set_normal_texture(sh, os.path.join(out_dir, *nrm.split("/")))
    _viewport_refresh()
    return {"folder": out_dir, "assigned": assigned, "missing": missing, "vmats": len(vmats)}


# --------------------------------------------------------------------------- viewport helpers: checker
def _checker_png():
    d = os.path.join(tempfile.gettempdir(), "source2_tools")
    p = os.path.join(d, "uv_checker_512.png")
    if not os.path.isfile(p):
        texcheck.write_checker_png(p, 512, 16)
    return p


def _temp_checker_of(shader):
    if cmds.objExists(shader) and cmds.attributeQuery("s2_checker_node", node=shader, exists=True):
        n = cmds.getAttr(shader + ".s2_checker_node")
        return n if n and cmds.objExists(n) else None
    return None


def _walk_to_file(node, depth=0):
    if depth > 6:
        return None
    t = cmds.nodeType(node)
    if t == "file":
        return node
    if t in mx._PASS_THROUGH:
        for up in cmds.listConnections(node, source=True, destination=False) or []:
            f = _walk_to_file(up, depth + 1)
            if f:
                return f
    return None


def _find_any_color_file(shader):
    """Like mx._file_of_attr but also returns the temporary checker file node."""
    for a in mx.COLOR_ATTRS:
        if cmds.attributeQuery(a, node=shader, exists=True):
            c = cmds.listConnections("%s.%s" % (shader, a), source=True, destination=False) or []
            if c:
                f = _walk_to_file(c[0])
                if f:
                    return f, a
    return None, None


def checker_active(shaders=None):
    """True when any of ``shaders`` (default: every shader in the scene) currently shows the checker."""
    for f in cmds.ls(type="file") or []:
        if cmds.attributeQuery("s2_checker_backup", node=f, exists=True) or \
                cmds.attributeQuery("s2_checker_temp", node=f, exists=True):
            if shaders is None:
                return True
            for sh in shaders:
                if cmds.objExists(sh) and _find_any_color_file(sh)[0] == f:
                    return True
    return False


def checker_on(shaders):
    """Swap the colour textures of ``shaders`` for a checker (restore exactly with :func:`checker_off`)."""
    png = _checker_png().replace("\\", "/")
    n = 0
    for sh in shaders:
        if not cmds.objExists(sh) or _temp_checker_of(sh):
            continue
        f, _a = _find_any_color_file(sh)
        if f:
            if cmds.attributeQuery("s2_checker_backup", node=f, exists=True):
                continue
            mx._set_str(f, "s2_checker_backup", cmds.getAttr(f + ".fileTextureName") or "")
            cmds.setAttr(f + ".fileTextureName", png, type="string")
            n += 1
        else:
            tmp = importer._make_file_node(png)
            tmp = cmds.rename(tmp, "s2_checker_%s" % _nice(sh))
            mx._set_str(tmp, "s2_checker_temp", "1")
            try:
                bak = cmds.getAttr(_color_plug(sh))[0]
                mx._set_str(sh, "s2_checker_color", " ".join("%.8g" % c for c in bak))
            except Exception:
                pass
            cmds.connectAttr(tmp + ".outColor", _color_plug(sh), force=True)
            mx._set_str(sh, "s2_checker_node", tmp)
            n += 1
    _viewport_refresh()
    return n


def checker_off(shaders=None):
    """Put the original textures / constant colours back.  ``shaders=None`` = everything in the scene."""
    n = 0
    for f in cmds.ls(type="file") or []:
        if cmds.attributeQuery("s2_checker_backup", node=f, exists=True):
            if shaders is not None:
                if not [sh for sh in shaders if cmds.objExists(sh) and _find_any_color_file(sh)[0] == f]:
                    continue
            cmds.setAttr(f + ".fileTextureName", cmds.getAttr(f + ".s2_checker_backup") or "", type="string")
            cmds.deleteAttr(f + ".s2_checker_backup")
            n += 1
    cands = shaders if shaders is not None else (cmds.ls(materials=True) or [])
    for sh in cands:
        if not cmds.objExists(sh) or not cmds.attributeQuery("s2_checker_node", node=sh, exists=True):
            continue
        tmp = _temp_checker_of(sh)
        try:
            plug = _color_plug(sh)
            if tmp:
                _delete_with_place2d(tmp)
            if cmds.attributeQuery("s2_checker_color", node=sh, exists=True):
                vals = [float(x) for x in cmds.getAttr(sh + ".s2_checker_color").split()]
                if len(vals) == 3 and not cmds.listConnections(plug, source=True, destination=False):
                    cmds.setAttr(plug, vals[0], vals[1], vals[2], type="double3")
                cmds.deleteAttr(sh + ".s2_checker_color")
        except Exception:
            pass
        cmds.deleteAttr(sh + ".s2_checker_node")
        n += 1
    for f in cmds.ls(type="file") or []:   # orphan temp checkers (shader deleted etc.)
        if cmds.attributeQuery("s2_checker_temp", node=f, exists=True) and \
                not cmds.listConnections(f + ".outColor", source=False, destination=True):
            cmds.delete(f)
    _viewport_refresh()
    return n


# --------------------------------------------------------------------------- UV editor / snapshot
def open_uv_editor(nodes=None):
    """Open the UV Editor and frame the selection (``nodes`` get selected first when given)."""
    if nodes:
        cmds.select(nodes, replace=True)
    cmds.TextureViewWindow()
    cmds.refresh(force=True)
    panel = "polyTexturePlacementPanel1"
    for fn in (lambda: cmds.textureWindow(panel, edit=True, frameSelected=True),
               lambda: cmds.textureWindow(panel, edit=True, imageDisplay=True)):
        try:
            fn()
        except Exception:
            pass
    return panel


LINE_COLORS = {"white": (255, 255, 255), "black": (0, 0, 0), "red": (255, 40, 40)}


def uv_snapshot(row, out_dir, size=2048, antialias=True, line_color="white"):
    """Write ``<engine material name>_uv.png`` with the UV layout of the faces using ``row``'s material.

    Returns the file path.  Only the 0..1 tile is exported (UVs outside are cut off).
    """
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "%s_uv.png" % row.engine_name).replace("\\", "/")
    comps = []
    for shape, ids in row.faces.items():
        comps.extend(_ranges(shape, "f", ids))
    old = cmds.ls(selection=True, long=True) or []
    try:
        cmds.select(comps, replace=True)
        r, g, b = LINE_COLORS.get(line_color, LINE_COLORS["white"])
        cmds.uvSnapshot(name=path, xResolution=int(size), yResolution=int(size), overwrite=True,
                        antiAliased=bool(antialias), fileFormat="png", redColor=r, greenColor=g, blueColor=b,
                        uMin=0.0, uMax=1.0, vMin=0.0, vMax=1.0)
    finally:
        try:
            cmds.select(old, replace=True) if old else cmds.select(clear=True)
        except Exception:
            pass
    if not os.path.isfile(path):
        raise RuntimeError("uvSnapshot wrote nothing for %s" % row.shader)
    return path


# --------------------------------------------------------------------------- checks
class CheckItem(object):
    """One finding.  ``items`` = ``{mesh shape: [face ids]}`` (empty for non-component findings)."""

    def __init__(self, code, level, title, message="", items=None, shader=None):
        self.code = code
        self.level = level
        self.title = title
        self.message = message
        self.items = items or {}
        self.shader = shader

    @property
    def count(self):
        return sum(len(v) for v in self.items.values())

    def __repr__(self):
        return "CheckItem(%s %s n=%d)" % (self.code, self.level, self.count)


def _uv_data(shape):
    """``(MFnMesh, us, vs, per-face uv-id lists, shell id per uv or None)`` for the first UV set."""
    sl = om.MSelectionList()
    sl.add(shape)
    fn = om.MFnMesh(sl.getDagPath(0))
    sets = fn.getUVSetNames()
    if not sets:
        return fn, [], [], [[] for _ in range(fn.numPolygons)], None
    name = sets[0]
    us, vs = fn.getUVs(name)
    counts, ids = fn.getAssignedUVs(name)
    faces = []
    k = 0
    for c in counts:
        faces.append(list(ids[k:k + c]))
        k += c
    try:
        _n, shells = fn.getUvShellsIds(name)
        shells = list(shells)
    except Exception:
        shells = None
    return fn, us, vs, faces, shells


def check_uvs(meshes, margin=1e-4):
    """UV checks for ``meshes``; returns ``[CheckItem]`` (one per check, level ``ok`` when clean)."""
    shapes = []
    for m in meshes:
        for s in _mesh_shapes(m):
            if s not in shapes:
                shapes.append(s)
    no_uv, outside, flipped, zero, multi = {}, {}, {}, {}, {}
    per_face = {}                                     # shader -> [(key, shell, polygon)]
    face_shader = {}
    for row in list_materials(meshes):
        for shape, ids in row.faces.items():
            for i in ids:
                face_shader[(shape, i)] = row.shader
    for shape in shapes:
        fn, us, vs, faces, shells = _uv_data(shape)
        if len(fn.getUVSetNames()) > 1:
            multi[shape] = []
        for fi, uvids in enumerate(faces):
            if not uvids:
                no_uv.setdefault(shape, []).append(fi)
                continue
            poly = [(us[i], vs[i]) for i in uvids]
            fl = texcheck.uv_face_flags(poly, margin=margin)
            if "outside" in fl:
                outside.setdefault(shape, []).append(fi)
            if "flipped" in fl:
                flipped.setdefault(shape, []).append(fi)
            if "zero" in fl:
                zero.setdefault(shape, []).append(fi)
            sh = face_shader.get((shape, fi))
            if sh is not None and "zero" not in fl:
                shell = (shape, shells[uvids[0]] if shells else 0)
                per_face.setdefault(sh, []).append(((shape, fi), shell, poly))
    overlaps = {}
    for sh, faces in per_face.items():
        for shape, fi in texcheck.overlapping_faces(faces):
            overlaps.setdefault(shape, []).append(fi)

    def mk(code, level, title, msg, items):
        items = {k: sorted(set(v)) for k, v in items.items()}
        if not any(items.values()):
            return CheckItem(code, "ok", title, "none found", {})
        return CheckItem(code, level, title, msg, items)

    out = [
        mk("no_uvs", "error", "Faces without UVs",
           "These faces have no UV coordinates: the texture is undefined there (black/stretched in game).", no_uv),
        mk("outside_0_1", "warn", "UVs outside 0..1",
           "Deadlock tiles textures fine, but painting in Photoshop expects the 0..1 tile; UV snapshots cut these off.",
           outside),
        mk("flipped", "info", "Mirrored UV faces (negative area)",
           "Normal for symmetric models that share texture space between both halves. Only a concern for text/decals "
           "or if the normal map shading looks inverted on one side.",
           flipped),
        mk("zero_area", "warn", "Zero-area UV faces",
           "UV faces collapsed to a line/point: they show a single texel.", zero),
        mk("overlap", "info", "Overlapping UV shells (same material)",
           "Overlapping shells share texels (OK for mirrored/tiled parts, bad for unique painting). Approximate check.",
           overlaps),
    ]
    if multi:
        names = ", ".join("%s (%s)" % (k.split("|")[-1], ", ".join(cmds.polyUVSet(k, query=True, allUVSets=True) or []))
                          for k in multi)
        out.append(CheckItem("multi_uv_sets", "info", "Multiple UV sets",
                             "Only the first UV set (map1 / UV0) is used for the colour texture: %s" % names, {}))
    else:
        out.append(CheckItem("multi_uv_sets", "ok", "Multiple UV sets", "each mesh has a single UV set", {}))
    return out


def _flat_color(sh):
    try:
        return "%.2f %.2f %.2f" % tuple(cmds.getAttr(_color_plug(sh))[0])
    except Exception:
        return "grey"


def _alpha_items(row, path, info):
    sh = row.shader
    real, _cutout = mx.image_alpha_info(path)
    forced = row.settings.get("s2_alpha_test")
    mat, _w = mx.material_from_shader(sh)
    base = "%s: " % sh
    exp = ("Alpha test cuts pixels where the colour texture's alpha channel is low (leaves, hair cards, lace). "
           "Without it the alpha channel is ignored.")
    if mat.alpha_test and not real:
        return [CheckItem("tex_alpha", "warn", base + "alpha test is on but the colour texture has no transparent pixels",
                          exp + " Here nothing would be cut: turn alpha test off (or paint the alpha).", shader=sh)]
    if mat.alpha_test:
        return [CheckItem("tex_alpha", "info", base + "alpha test on (%s): colour alpha cuts the mesh" % (
            "forced" if forced else "automatic"), exp, shader=sh)]
    if real:
        return [CheckItem("tex_alpha", "info", base + "colour texture has alpha that is NOT used (alpha test off)",
                          exp + " If this alpha is a cut-out mask, switch alpha test to 'Force on'; if it is a "
                          "gloss/spec channel, ignore this.", shader=sh)]
    if info.get("alpha"):
        return [CheckItem("tex_alpha", "info", base + "alpha channel present but fully opaque", exp, shader=sh)]
    return []


def check_textures(meshes):
    """Texture checks (missing files, size, format, alpha use) for every shader of ``meshes``."""
    out = []
    for row in list_materials(meshes):
        sh = row.shader
        slots = [("color", row.color_file, row.color_path), ("normal", row.normal_file, row.normal_path)]
        if row.settings.get("s2_self_illum"):
            slots.append(("self-illum", True, row.settings["s2_self_illum"]))
        sizes = {}
        for role, fnode, p in slots:
            if role == "normal" and not fnode:
                continue
            if role == "color" and not fnode:
                out.append(CheckItem("tex_none", "info", "%s: no colour texture" % sh,
                                     "the material uses a flat colour (%s)" % _flat_color(sh), shader=sh))
                continue
            info = texcheck.image_info(p) if p and os.path.isfile(p) else {}
            if p and os.path.isfile(p) and not info.get("width"):
                try:
                    im = om.MImage()
                    im.readFromFile(p)
                    info["width"], info["height"] = im.getSize()
                except Exception:
                    pass
            if info.get("width"):
                sizes[role] = (info["width"], info["height"])
            for lvl, msg in texcheck.texture_issues(p, info, role):
                out.append(CheckItem("tex_" + role, lvl, "%s: %s" % (sh, msg), shader=sh))
            if role == "color" and p and os.path.isfile(p):
                out.extend(_alpha_items(row, p, info))
        if "color" in sizes and "normal" in sizes and sizes["color"] != sizes["normal"]:
            out.append(CheckItem("tex_size_mismatch", "info", "%s: colour %dx%d vs normal %dx%d" % (
                (sh,) + sizes["color"] + sizes["normal"]), "different sizes work, but same-size maps are normal practice",
                shader=sh))
    if not out:
        out.append(CheckItem("tex_ok", "ok", "Textures", "no texture problems found"))
    return out


def select_items(items, add=False):
    """Select the components of ``CheckItem``s (faces).  Returns the number selected."""
    comps = []
    n = 0
    for it in items:
        for shape, ids in it.items.items():
            comps.extend(_ranges(shape, "f", ids))
            n += len(ids)
    if comps:
        cmds.select(comps, add=add, replace=not add)
    return n
