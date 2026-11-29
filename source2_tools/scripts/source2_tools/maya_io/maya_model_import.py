"""Load models that Maya itself can read (.fbx, .obj, .ma, .mb) into the plugin's scene format.

The file is imported into a temporary namespace, fixed up, converted with the DMX exporter (so it goes through
exactly the same fitting / import path as .mdl / .smd / .dmx models), then removed again:

* textures whose path points to another computer (common in downloaded FBX files) are relinked by file name
  from the folders next to the model;
* meshes without a skin (props like a staff or a hat) are bound rigidly to the nearest joint of the model's
  skeleton, so they follow it;
* FBX name escapes are decoded (``armuFBXASC046l`` -> ``armu.l``).
"""
from __future__ import annotations

import os

from maya import cmds
import maya.api.OpenMaya as om

from .. import bonemap_guess
from .. import scene as S
from . import exporter, materials_export

MAYA_EXTS = {".fbx": "FBX", ".obj": "OBJ", ".ma": "mayaAscii", ".mb": "mayaBinary"}
_PLUGINS = {".fbx": "fbxmaya", ".obj": "objExport"}
_IMAGE_EXTS = (".png", ".tga", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".psd", ".dds", ".exr")


def _say(log, text):
    if log:
        log(text)


def _search_dirs(model_path):
    d = os.path.dirname(os.path.abspath(model_path))
    up = os.path.dirname(d)
    out = [d, os.path.join(d, "textures"), os.path.join(d, "Textures"), up, os.path.join(up, "textures"),
           os.path.join(up, "Textures")]
    return [p for p in out if os.path.isdir(p)]


def _find_image(name, model_path):
    """Find ``name`` (a file name) near the model: its folder, ./textures, ../textures, then a shallow walk."""
    low = name.lower()
    stem = os.path.splitext(low)[0]
    for d in _search_dirs(model_path):
        for f in os.listdir(d):
            if f.lower() == low:
                return os.path.join(d, f)
    root = os.path.dirname(os.path.dirname(os.path.abspath(model_path)))
    hits = []
    for dirpath, dirs, files in os.walk(root):
        if dirpath[len(root):].count(os.sep) >= 3:
            dirs[:] = []
        for f in files:
            fl = f.lower()
            if fl == low:
                return os.path.join(dirpath, f)
            if os.path.splitext(fl)[0] == stem and fl.endswith(_IMAGE_EXTS):
                hits.append(os.path.join(dirpath, f))
    return hits[0] if hits else ""


def relink_textures(file_nodes, model_path, log=None):
    """Point file nodes whose image is missing at a same-named image next to the model.  Returns count fixed."""
    fixed = 0
    for fn in file_nodes:
        p = cmds.getAttr(fn + ".fileTextureName") or ""
        if not p or os.path.isfile(p):
            continue
        hit = _find_image(os.path.basename(p.replace("\\", "/")), model_path)
        if hit:
            cmds.setAttr(fn + ".fileTextureName", hit.replace("\\", "/"), type="string")
            _say(log, "texture relinked: %s -> %s" % (os.path.basename(p), hit))
            fixed += 1
        else:
            _say(log, "WARNING: texture not found: %s" % p)
    return fixed


def _center(node):
    bb = cmds.exactWorldBoundingBox(node)
    return om.MVector((bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, (bb[2] + bb[5]) / 2)


def rigid_bind_props(mesh_transforms, log=None):
    """Bind unskinned meshes to the nearest joint of the skinned meshes' skeleton (100% to that one joint)."""
    skinned = [m for m in mesh_transforms if exporter.find_skin_cluster(m)]
    loose = [m for m in mesh_transforms if m not in skinned]
    if not skinned or not loose:
        return {}
    import maya.api.OpenMayaAnim as oma
    from .importer import sel_obj
    infl = [dp.fullPathName() for dp in
            oma.MFnSkinCluster(sel_obj(exporter.find_skin_cluster(skinned[0]))).influenceObjects()]
    joints = exporter.skeleton_joints(infl)
    out = {}
    for m in loose:
        c = _center(m)
        best = min(joints, key=lambda j: (om.MVector(*cmds.xform(j, q=True, ws=True, t=True)) - c).length())
        cmds.skinCluster(best, m, toSelectedBones=True, maximumInfluences=1, bindMethod=0, name="s2_prop_skin#")
        out[m] = best
        _say(log, "%s has no skin: attached to joint %s" % (m.split("|")[-1].split(":")[-1],
                                                             bonemap_guess.clean_name(best.split("|")[-1].split(":")[-1])))
    return out


def _strip_ns(name):
    return name.split("|")[-1].split(":")[-1]


def load_scene(path, log=None) -> S.Scene:
    """Read ``path`` with Maya's own importer and return a :class:`scene.Scene` (Source space)."""
    ext = os.path.splitext(path)[1].lower()
    if ext not in MAYA_EXTS:
        raise ValueError("not a Maya-readable model: %s" % path)
    if ext in _PLUGINS and not cmds.pluginInfo(_PLUGINS[ext], query=True, loaded=True):
        cmds.loadPlugin(_PLUGINS[ext], quiet=True)
    ns = "s2import"
    k = 1
    while cmds.namespace(exists=ns):
        k += 1
        ns = "s2import%d" % k
    before = set(cmds.ls(long=True))
    # the FBX importer ignores the namespace flag: make the namespace current instead, so nothing clashes with
    # the hero already in the scene (both have a "head" joint, ...)
    cmds.namespace(add=ns)
    cur = cmds.namespaceInfo(currentNamespace=True, absoluteName=True)
    cmds.namespace(set=":" + ns)
    try:
        new = cmds.file(path, i=True, type=MAYA_EXTS[ext], ignoreVersion=True, returnNewNodes=True,
                        preserveReferences=False) or []
    finally:
        cmds.namespace(set=cur)
    new_long = [n for n in cmds.ls(long=True) if n not in before]
    try:
        relink_textures(cmds.ls(new, type="file") or [], path, log)
        shapes = [s for s in cmds.ls(new_long, type="mesh", long=True) or []
                  if not cmds.getAttr(s + ".intermediateObject")]
        meshes = []
        for s in shapes:
            t = cmds.listRelatives(s, parent=True, fullPath=True)[0]
            if t not in meshes:
                meshes.append(t)
        if not meshes:
            raise ValueError("%s contains no meshes" % os.path.basename(path))
        rigid_bind_props(meshes, log)
        scene = exporter.export_scene(meshes, {"selection": False, "current_pose": True})

        # colour / normal textures per material (the exporter only records names)
        by_name = {}
        for sh in materials_export.shaders_of_meshes(meshes):
            nm, _p = exporter._material_info(sh, sh)
            by_name[nm] = sh
        for mat in scene.materials:
            sh = by_name.get(mat.name)
            mat.name = _strip_ns(mat.name)
            if not sh:
                continue
            cf, _a = materials_export._file_of_attr(sh, materials_export.COLOR_ATTRS)
            if cf and materials_export.file_path(cf):
                mat.textures["color"] = materials_export.file_path(cf)
            try:
                nf = materials_export._normal_file(sh)
                nf = nf[0] if isinstance(nf, tuple) else nf
                if nf and materials_export.file_path(nf):
                    mat.textures["normal"] = materials_export.file_path(nf)
            except Exception:
                pass
        for b in scene.skeleton.bones:
            b.name = bonemap_guess.clean_name(_strip_ns(b.name))
        for m in scene.meshes:
            m.name = _strip_ns(m.name)
        for w in getattr(scene, "warnings", []) or []:
            if "no skinCluster" not in w and "bind pose" not in w:
                _say(log, w)
        return scene
    finally:
        try:
            cmds.namespace(removeNamespace=ns, deleteNamespaceContent=True)
        except Exception:
            leftovers = [n for n in new_long if cmds.objExists(n)]
            if leftovers:
                cmds.delete(leftovers)
