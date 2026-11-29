"""Maya-side orchestration of a whole Deadlock model swap (what the panel's wizard calls).

    import_hero("necro", ws)                       -> group "necro_hero"  (decompiled hero, LOD0 meshes, one skeleton)
    import_custom_model(path, hero_group)          -> group "<model>_custom" fitted onto the hero
    swap(custom_group, hero_group, "valvebiped_to_deadlock") -> group "necro_swap" (skinned to the hero skeleton)
    validate_swap(swap_group)                      -> [(severity, message, components)]
    build_mod(swap_group, "my_mod", install=False) -> BuildResult (DMX + vmats + vmdl + compile + vpk [+ install])

Everything runs in mayapy as well, so it can be tested and scripted without the GUI.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import traceback

from maya import cmds

from .. import fitting
from .. import scene as S
from ..formats import dmx_model
from ..pipeline import materials as mat_mod
from ..pipeline.materials import sanitize_name
from . import exporter, importer, materials_export, skeleton_fit, skin_tools, validate

__all__ = ["WorkflowError", "BuildResult", "import_hero", "hero_info", "hero_root_joint", "hero_skeleton",
           "list_hero_meshes", "default_replace_meshes", "fit_custom_to_hero", "import_custom_model",
           "adopt_meshes", "swap", "swap_legacy", "SWAP_MODES", "find_group", "list_available_heroes", "validate_swap", "build_mod", "load_custom_scene"]

fit_custom_to_hero = fitting.fit_custom_to_hero

WEAPON_WORDS = ("weapon",)
ATTR_CODE, ATTR_WS, ATTR_VMDL, ATTR_DIR = "s2_hero_codename", "s2_workspace", "s2_vmdl", "s2_hero_dir"
ATTR_MESH = "s2_hero_mesh"
SWAP_MODES = ("fit_skeleton", "legacy")     # "legacy" = re-pose the model onto the hero (old behaviour)
_LOADERS = {".dmx": ("dmx_model", "load_scene"), ".smd": ("smd", "read_smd"), ".mdl": ("mdl", "load_scene")}


ATTR_BONE_MAP = "s2_bone_map"        # JSON {custom bone: hero bone} used for this custom model


def bone_map_for(custom_group, hero_group, preset="valvebiped_to_deadlock"):
    """Bone map for a custom group: the one stored at import, else the preset or a map guessed from the names of
    the model's own skeleton (Blender / Mixamo / other rigs)."""
    preset_map = skin_tools.load_bone_map(preset) if isinstance(preset, str) else dict(preset or {})
    if custom_group and cmds.objExists(custom_group) and cmds.attributeQuery(ATTR_BONE_MAP, node=custom_group,
                                                                               exists=True):
        try:
            m = json.loads(cmds.getAttr(custom_group + "." + ATTR_BONE_MAP) or "{}")
            if m:
                return m
        except ValueError:
            pass
    src = _src_root_of([m for m in _mesh_transforms_under(_long(custom_group))
                        if exporter.find_skin_cluster(m)]) if custom_group else None
    if not src or not hero_group:
        return preset_map
    from .. import bonemap_guess
    from .importer import get_s2_name
    sk = exporter.collect_skeleton(exporter.skeleton_joints([src]))
    for b in sk.bones:
        b.name = bonemap_guess.clean_name(b.name)
    hero_names = [b.name for b in hero_skeleton(hero_group).bones]
    m, kind = bonemap_guess.best_map(sk, hero_names, preset_map)
    if kind == "guessed":
        # keys must match the Maya joints: map clean names back to the joints' own names
        back = {bonemap_guess.clean_name(get_s2_name(j)): get_s2_name(j)
                for j in exporter.skeleton_joints([src])}
        m = {back.get(k, k): v for k, v in m.items()}
        _set_str(custom_group, ATTR_BONE_MAP, json.dumps(m))
    return m


class WorkflowError(RuntimeError):
    pass


# --------------------------------------------------------------------------- small helpers
def _say(log, msg):
    if log:
        log(str(msg))


def _step(progress, frac, text):
    if progress:
        progress(frac, text)


def _set_str(node, attr, value):
    if not cmds.attributeQuery(attr, node=node, exists=True):
        cmds.addAttr(node, longName=attr, dataType="string")
    cmds.setAttr("%s.%s" % (node, attr), value, type="string")


def _get_str(node, attr, default=""):
    if cmds.objExists(node) and cmds.attributeQuery(attr, node=node, exists=True):
        return cmds.getAttr("%s.%s" % (node, attr)) or default
    return default


def _png_has_alpha(path):
    """True when the image at ``path`` has real (non-opaque) alpha pixels; unreadable formats -> True."""
    if not path or not os.path.isfile(path):
        return False
    try:
        from .materials_export import image_alpha_info
        return bool(image_alpha_info(path)[0])
    except Exception:
        return True


def _set_flag(node, attr, value):
    if not cmds.attributeQuery(attr, node=node, exists=True):
        cmds.addAttr(node, longName=attr, attributeType="bool")
    cmds.setAttr("%s.%s" % (node, attr), bool(value))


def short_code(codename):
    """``"hero_necro"`` / ``"necro"`` -> ``"necro"``."""
    c = (codename or "").strip()
    return c[5:] if c.lower().startswith("hero_") else c


def _long(node):
    r = cmds.ls(node, long=True)
    if not r:
        raise WorkflowError("node not found: %s" % node)
    return r[0]


def _mesh_transforms_under(group):
    out = []
    for s in cmds.listRelatives(group, allDescendents=True, type="mesh", fullPath=True) or []:
        if cmds.getAttr(s + ".intermediateObject"):
            continue
        t = cmds.listRelatives(s, parent=True, fullPath=True)[0]
        if t not in out:
            out.append(t)
    return out


def _joints_under(group):
    return cmds.listRelatives(group, allDescendents=True, type="joint", fullPath=True) or []


def _roots(joints):
    js = set(joints)
    out = []
    for j in joints:
        p = cmds.listRelatives(j, parent=True, fullPath=True)
        if not p or p[0] not in js:
            out.append(j)
    return out


# --------------------------------------------------------------------------- hero
def hero_info(hero_group):
    """``{codename, workspace, vmdl, hero_dir, vmdl_rel, group}`` stored on a hero/swap group (or {})."""
    g = _long(hero_group)
    code = _get_str(g, ATTR_CODE)
    if not code:
        return {}
    hero_dir = _get_str(g, ATTR_DIR)
    vmdl = _get_str(g, ATTR_VMDL)
    rel = os.path.relpath(vmdl, hero_dir).replace("\\", "/") if vmdl and hero_dir else ""
    return {"codename": code, "workspace": _get_str(g, ATTR_WS), "vmdl": vmdl, "hero_dir": hero_dir,
            "vmdl_rel": rel, "group": g}


def _require_info(group):
    info = hero_info(group)
    if not info:
        raise WorkflowError("%s is not a hero/swap group made by Source2 Tools (missing %s)." % (group, ATTR_CODE))
    return info


def hero_root_joint(hero_group):
    js = _joints_under(_long(hero_group))
    if not js:
        raise WorkflowError("%s contains no joints." % hero_group)
    return _roots(js)[0]


def hero_skeleton(hero_group):
    """The hero skeleton read back from the Maya joints as a ``scene.Skeleton`` (Source space)."""
    joints = exporter.skeleton_joints([hero_root_joint(hero_group)])
    return exporter.collect_skeleton(joints)


def _find_vmdl(hero_dir, code):
    models = os.path.join(hero_dir, "models")
    if not os.path.isdir(models):
        return ""
    loose = ""
    for dp, _dn, fns in os.walk(models):
        if os.path.basename(dp) != code:
            continue
        if "%s.vmdl" % code in fns:
            return os.path.join(dp, "%s.vmdl" % code)
        # some heroes ship as <code>_wip.vmdl (Rem: familiar_wip.vmdl)
        cand = sorted(f for f in fns if f.endswith(".vmdl") and f.startswith(code + "_") and "_lod" not in f)
        if cand and not loose:
            loose = os.path.join(dp, cand[0])
    return loose


def _hero_workspace_dir(workspace_root, code):
    return os.path.join(workspace_root, code, "decompiled")


def default_replace_meshes(names):
    """LOD0 mesh names to replace by default: everything except weapons/props."""
    return [n for n in names if not any(w in n.lower() for w in WEAPON_WORDS)]


_BODY_BONE = re.compile(r"^(root|pelvis|hip|spine|chest|neck|head|jaw|eye|brow|lip|mouth|cheek|nose|tongue|ear|"
                        r"tail|clavicle|scapula|shoulder|arm|elbow|hand|finger|thumb|leg|knee|ankle|ball|foot|toe|"
                        r"hat|hair|cloth|clothes|skirt|coat|cape|belt|breast|belly|eyelid|lid)s?(?![a-z])", re.I)


def prop_meshes(hero_group):
    """vmdl names of the hero meshes that are props (ability items, weapons ...): mostly skinned to bones that
    are not body bones, e.g. Rem's ``pillow_*`` / ``balloon_*``.  Needs the hero imported in the scene."""
    import maya.api.OpenMaya as om
    import maya.api.OpenMayaAnim as oma
    from .importer import get_s2_name, sel_obj, sel_path
    sums = {}
    if not hero_group or not cmds.objExists(hero_group):
        return set()
    for m in _mesh_transforms_under(_long(hero_group)):
        sc = exporter.find_skin_cluster(m)
        if not sc:
            continue
        try:
            fn = oma.MFnSkinCluster(sel_obj(sc))
            infl = [get_s2_name(dp.fullPathName()) for dp in fn.influenceObjects()]
            shape = cmds.listRelatives(m, shapes=True, noIntermediate=True, fullPath=True)[0]
            weights, n = fn.getWeights(sel_path(shape), om.MObject())
        except Exception:  # noqa: BLE001
            continue
        tot = [0.0] * n
        for k, w in enumerate(weights):
            tot[k % n] += w
        key = _get_str(m, ATTR_MESH, m.split("|")[-1])       # one vmdl mesh can be several Maya meshes
        acc = sums.setdefault(key, [0.0, 0.0])
        acc[0] += sum(w for w, name in zip(tot, infl) if _BODY_BONE.match(name))
        acc[1] += sum(tot)
    return {k for k, (body, total) in sums.items() if total > 0 and body / total < 0.5}


WEAPON_BONE = "weapon"


def swap_has_weapon(swap_group=None):
    """True when the swapped model carries its own weapon (a mesh skinned to the hero's ``weapon`` bone, see
    ``skeleton_fit.attach_as_weapon``): then the hero's weapon meshes are replaced by default."""
    from .importer import get_s2_name
    swap_group = swap_group or find_group("swap")
    if not swap_group or not cmds.objExists(swap_group):
        return False
    for m in _mesh_transforms_under(_long(swap_group)):
        sc = exporter.find_skin_cluster(m)
        if not sc:
            continue
        flat, n, infl, nv = skin_tools.read_weights(sc, m)
        for c, j in enumerate(infl):
            if get_s2_name(j) == WEAPON_BONE and any(flat[v * n + c] > 0.5 for v in range(nv)):
                return True
    return False


def default_replace_list(names, hero_group=None, swap_group=None):
    """Hero meshes replaced by default: everything but weapons and props, plus the weapons when the model brings
    its own (:func:`swap_has_weapon`)."""
    props = set()
    try:
        props = prop_meshes(hero_group)
    except Exception:  # noqa: BLE001
        pass
    out = [n for n in default_replace_meshes(names) if n not in props]
    try:
        own_weapon = swap_has_weapon(swap_group)
    except Exception:  # noqa: BLE001
        own_weapon = False
    if own_weapon:
        out += [n for n in names if n not in out and any(w in n.lower() for w in WEAPON_WORDS)]
    return out


def list_hero_meshes(codename, workspace_root, hero_group=None):
    """``[(vmdl mesh name, dmx filename, replace_by_default)]`` for the LOD0 render meshes of a decompiled hero.
    With ``hero_group`` (the imported hero), props found by :func:`prop_meshes` are not replaced by default; the
    weapon is when the swapped model carries its own (:func:`swap_has_weapon`)."""
    from ..pipeline import vmdl
    code = short_code(codename)
    path = _find_vmdl(_hero_workspace_dir(workspace_root, code), code)
    if not path:
        return []
    doc = vmdl.load(path)
    rows = [(n, f) for n, f in vmdl.list_render_meshes(doc) if vmdl.lod_of(n)[1] == 0]
    keep = set(default_replace_list([n for n, _f in rows], hero_group))
    return [(n, f, n in keep) for n, f in rows]


def import_hero(codename, workspace_root, deadlock_root=None, s2v=None, log=None, progress=None, force=False):
    """Decompile (cached) and import a hero into Maya.

    Group ``<codename>_hero`` gets every LOD0 render mesh listed by the hero's vmdl on ONE skeleton and the
    string attributes ``s2_hero_codename`` / ``s2_workspace`` / ``s2_vmdl`` / ``s2_hero_dir``.
    Returns dict(group, root, meshes, vmdl, codename, hero_dir, cached).
    """
    from ..formats import dmx_model as dm
    from ..pipeline import decompile, heroes, paths, vmdl

    code = short_code(codename)
    if not code:
        raise WorkflowError("No hero selected.")
    group = "%s_hero" % code
    if cmds.objExists(group):
        if not force:
            _say(log, "%s already in the scene (use force to re-import)" % group)
            info = hero_info(group)
            return {"group": _long(group), "root": hero_root_joint(group), "meshes": _mesh_transforms_under(group),
                    "vmdl": info.get("vmdl", ""), "codename": code, "hero_dir": info.get("hero_dir", ""),
                    "cached": True}
        cmds.delete(group)
    hero_dir = _hero_workspace_dir(workspace_root, code)
    vmdl_path = _find_vmdl(hero_dir, code)
    cached = bool(vmdl_path)
    if not vmdl_path:
        st = paths.Settings()
        dl = deadlock_root or st.deadlock_root()
        s2v = s2v or st.source2viewer()
        if not dl:
            raise WorkflowError("Deadlock folder not found (Setup tab).")
        hero = heroes.find_hero(heroes.list_heroes(dl, s2v, include_unreleased=True), code)
        if hero is None:
            raise WorkflowError("Hero %r not found in Deadlock." % codename)
        _step(progress, 0.02, "Decompiling %s (Source2Viewer, can take a minute)..." % hero.display_name)
        _say(log, "decompiling %s -> %s" % (hero.model_path, hero_dir))
        vmdl_path = decompile.decompile_hero_model(dl, hero.model_path, hero_dir, s2v)
    else:
        _say(log, "using cached decompile: %s" % vmdl_path)
    doc = vmdl.load(vmdl_path)
    rows = [(n, f) for n, f in vmdl.list_render_meshes(doc) if vmdl.lod_of(n)[1] == 0]
    if not rows:
        raise WorkflowError("The hero's vmdl lists no render meshes.")
    by_file = {}
    for n, f in rows:
        by_file.setdefault(f, []).append(n)
    first = True
    grp = None
    hero_root = ""
    imported = []
    n_files = len(by_file)
    for k, (fname, names) in enumerate(by_file.items()):
        _step(progress, 0.1 + 0.85 * k / float(n_files), "Importing %s (%d/%d)" % (os.path.basename(fname), k + 1, n_files))
        dmx = os.path.join(hero_dir, *fname.split("/"))
        if not os.path.isfile(dmx):
            _say(log, "WARNING: missing mesh file %s" % dmx)
            continue
        sc = dm.load_scene(dmx)
        opts = {"textures": False, "name": group}
        if first:
            res = importer.import_scene(sc, opts)
            grp = res["group"]
            hero_root = res["joints"][0] if res["joints"] else ""
        else:
            opts.update({"merge": True, "group": False, "merge_root": hero_root})
            res = importer.import_scene(sc, opts)
        first = False
        for tr in res["meshes"]:
            orig = tr.split("|")[-1]
            tr = cmds.rename(tr, orig if orig.startswith(code) else "%s_%s" % (code, orig))
            tr = _long(tr)
            _set_str(tr, ATTR_MESH, names[0])
            if grp and not tr.startswith(grp + "|"):
                tr = _long(cmds.parent(tr, grp)[0])
            imported.append(tr)
        _say(log, "%s: %d meshes" % (os.path.basename(fname), len(res["meshes"])))
    if grp is None:
        raise WorkflowError("No hero mesh could be imported.")
    for a, v in ((ATTR_CODE, code), (ATTR_WS, os.path.abspath(workspace_root)), (ATTR_VMDL, os.path.abspath(vmdl_path)),
                 (ATTR_DIR, os.path.abspath(hero_dir))):
        _set_str(grp, a, v)
    _step(progress, 1.0, "Hero imported")
    return {"group": grp, "root": hero_root_joint(grp), "meshes": imported, "vmdl": vmdl_path, "codename": code,
            "hero_dir": hero_dir, "cached": cached}


# --------------------------------------------------------------------------- custom model
def load_custom_scene(path, log=None):
    import importlib
    from . import maya_model_import
    ext = os.path.splitext(path)[1].lower()
    if ext in maya_model_import.MAYA_EXTS:
        return maya_model_import.load_scene(path, log=log)
    if ext not in _LOADERS:
        raise WorkflowError("Unsupported model format %r (use .mdl, .smd, .dmx, .fbx, .obj, .ma or .mb)." % ext)
    mod, fn = _LOADERS[ext]
    return getattr(importlib.import_module("source2_tools.formats." + mod), fn)(path)


def _resolve_source1_textures(scene, path, tex_dir, log=None):
    """Convert the VMT/VTF textures of an MDL's materials to PNG.  Returns ``{material index: vmt flags}``."""
    from ..formats import mdl, vmt
    flags = {}
    root = mdl._find_materials_root(path) if path.lower().endswith(".mdl") else None
    if not root:
        return flags
    for i, m in enumerate(scene.materials):
        p = m.path or ""
        rel = p[len("materials/"):] if p.lower().startswith("materials/") else p
        vp = os.path.join(root, *rel.split("/"))
        if not os.path.isfile(vp):
            _say(log, "WARNING: no VMT for material %s (%s)" % (m.name, p))
            continue
        try:
            m.textures = vmt.resolve_textures(vp, root, tex_dir)
            flags[i] = vmt.material_flags(vmt.read_vmt(vp))
        except Exception as e:
            _say(log, "WARNING: textures of %s failed: %s" % (m.name, e))
    return flags


def import_custom_model(path, hero_group, bone_map_name="valvebiped_to_deadlock", fit=True, log=None,
                        progress=None, rotate_z=None, name=None):
    """Load a ``.mdl`` / ``.smd`` / ``.dmx``, resolve its Source 1 textures, fit it to the hero and import it.

    Returns dict(group, root, meshes, joints, fit, scene).  ``group`` is ``<model>_custom``.
    """
    info = _require_info(hero_group)
    stem = sanitize_name(name or os.path.splitext(os.path.basename(path))[0])
    _step(progress, 0.05, "Reading %s" % os.path.basename(path))
    scene = load_custom_scene(path, log=log)
    tex_dir = os.path.join(info["workspace"], info["codename"], "textures", stem)
    _step(progress, 0.3, "Converting textures")
    flags = _resolve_source1_textures(scene, path, tex_dir, log)
    fit_res = None
    used_map = {}
    if fit:
        bm = skin_tools.load_bone_map(bone_map_name) if isinstance(bone_map_name, str) else bone_map_name
        if scene.skeleton.bones:
            from .. import bonemap_guess
            hero_names = [b.name for b in hero_skeleton(hero_group).bones]
            bm, kind = bonemap_guess.best_map(scene.skeleton, hero_names, bm)
            if kind == "guessed":
                _say(log, "fit: bones recognised by name: %d (%s)" % (
                    len(bm), ", ".join("%s>%s" % kv for kv in list(bm.items())[:12])))
            used_map = bm
            _step(progress, 0.45, "Fitting to the hero")
            fit_res = fitting.fit_custom_to_hero(scene, hero_skeleton(hero_group), bm, rotate_z=rotate_z)
            if fit_res.mirrored:
                used_map = fitting.swap_sides(used_map)
            for n in fit_res.notes:
                _say(log, "fit: " + n)
            _say(log, "fit: rotate %.1f deg, scale %.4f, offset (%.2f, %.2f)" % (
                fit_res.rotate_z, fit_res.scale, fit_res.translate[0], fit_res.translate[1]))
        else:
            _say(log, "model has no skeleton: not fitted")
    elif rotate_z is not None:
        S.transform_scene(scene, rotate_z_deg=rotate_z)
    _step(progress, 0.6, "Creating Maya nodes")
    res = importer.import_scene(scene, {"name": "%s_custom" % stem, "textures": True, "normal_maps": True})
    # per-shader overrides from the VMT flags (alpha test / no-cull)
    for i, sg in enumerate(res["materials"]):
        fl = flags.get(i)
        if not fl:
            continue
        shaders = cmds.ls(cmds.listConnections(sg + ".surfaceShader", source=True, destination=False) or [],
                          materials=True)
        color_tex = ""
        if i < len(scene.materials):
            color_tex = scene.materials[i].textures.get("color", "")
        for sh in shaders:
            # GMod VMTs often set $alphatest on materials whose texture has no alpha at all; alpha testing those
            # in Deadlock's pbr shader produces speckled holes, so only honour it when the texture has alpha.
            if (fl.get("alphatest") or fl.get("translucent")) and _png_has_alpha(color_tex):
                _set_flag(sh, "s2_alpha_test", True)
            if fl.get("nocull"):
                _set_flag(sh, "s2_double_sided", True)
    grp = res["group"]
    _set_str(grp, "s2_source", os.path.abspath(path))
    if fit and scene.skeleton.bones:
        _set_str(grp, ATTR_BONE_MAP, json.dumps(used_map))
    if fit_res is not None:
        _set_str(grp, "s2_fit", json.dumps({"rotate_z": fit_res.rotate_z, "scale": fit_res.scale,
                                            "translate": list(fit_res.translate)}))
    _step(progress, 1.0, "Custom model imported")
    root = res["joints"][0] if res["joints"] else ""
    return {"group": grp, "root": root, "meshes": res["meshes"], "joints": res["joints"], "fit": fit_res,
            "scene": scene}


def adopt_meshes(meshes, name=None):
    """Wrap meshes the artist already has in Maya into a ``<name>_custom`` group (parenting only)."""
    meshes = [m for m in (meshes or [])]
    if not meshes:
        raise WorkflowError("Select one or more meshes first.")
    shapes = exporter.gather_meshes(meshes, False)
    trs = []
    for s in shapes:
        t = cmds.listRelatives(s, parent=True, fullPath=True)[0]
        if t not in trs:
            trs.append(t)
    gname = "%s_custom" % sanitize_name(name or trs[0].split("|")[-1])
    grp = cmds.group(empty=True, name=gname)
    out = []
    for t in trs:
        out.append(_long(cmds.parent(t, grp)[0]))
    return {"group": _long(grp), "meshes": out}


# --------------------------------------------------------------------------- swap
def _src_root_of(meshes):
    infl = []
    for m in meshes:
        sc = exporter.find_skin_cluster(m)
        if sc:
            infl += cmds.ls(cmds.skinCluster(sc, query=True, influence=True) or [], long=True)
    if not infl:
        return None
    return exporter.skeleton_joints(infl[:1])[0]


def _material_dir(info, mod_slug):
    base = os.path.dirname(info["vmdl_rel"]).strip("/") or "models/heroes_wip/%s" % info["codename"]
    return "%s/materials/%s" % (base, mod_slug)


def _main_hero_mesh(hero_group):
    """Best skinned hero mesh to copy weights from for unskinned custom meshes (body = largest non-weapon)."""
    best, best_n = None, -1
    for m in _mesh_transforms_under(_long(hero_group)):
        nm = _get_str(m, ATTR_MESH, m.split("|")[-1]).lower()
        if any(w in nm for w in WEAPON_WORDS) or not exporter.find_skin_cluster(m):
            continue
        n = cmds.polyEvaluate(m, vertex=True)
        if n > best_n:
            best, best_n = m, n
    return best


def swap(custom_group, hero_group, bone_map="valvebiped_to_deadlock", meshes=None, mod_name=None, log=None,
         progress=None, hide_sources=True, mode="fit_skeleton", scale_model=True, bind_method="retarget"):
    """Model swap.  ``mode="fit_skeleton"`` (default): the custom mesh stays EXACTLY as
    authored, the HERO skeleton is copied to ``<codename>_fit`` and fitted onto the model (same bone names,
    hierarchy and order), the meshes are bound to it (``bind_method``: retarget / hero_transfer / auto) and
    grouped as ``<codename>_swap``.  ``scale_model`` uniformly scales the model to the hero's proportions first
    (recommended: in game the joints land at hero proportions).  ``mode="legacy"`` re-poses the model onto the
    hero skeleton (:func:`swap_legacy`).
    Returns dict(group, meshes, rotated (fitted joint names), fallbacks, materials, fit_root, fit_group, scale).
    """
    if mode not in SWAP_MODES:
        raise WorkflowError("unknown swap mode %r (use %s)" % (mode, ", ".join(SWAP_MODES)))
    if mode == "legacy":
        return swap_legacy(custom_group, hero_group, bone_map, meshes, mod_name, log, progress, hide_sources)
    return _swap_fit(custom_group, hero_group, bone_map, meshes, mod_name, log, progress, hide_sources,
                     scale_model, bind_method)


def _finish_swap(result_meshes, info, custom_group, hero_group, mod_name, hide_sources, log):
    code = info["codename"]
    grp = _long(cmds.group(result_meshes, name="%s_swap" % code))
    for a, v in ((ATTR_CODE, code), (ATTR_WS, info["workspace"]), (ATTR_VMDL, info["vmdl"]),
                 (ATTR_DIR, info["hero_dir"])):
        _set_str(grp, a, v)
    out_meshes = _mesh_transforms_under(grp)
    src_file = _get_str(custom_group, "s2_source")
    default_mod = os.path.splitext(os.path.basename(src_file))[0] if src_file else \
        custom_group.split("|")[-1].replace("_custom", "")
    slug = sanitize_name(mod_name or default_mod)
    _set_str(grp, "s2_mod_name", slug)
    shaders = materials_export.shaders_of_meshes(out_meshes)
    paths = materials_export.assign_material_paths(list(shaders), _material_dir(info, slug))
    _say(log, "tagged %d material(s): %s" % (len(paths), ", ".join(sorted(os.path.basename(p) for p in paths.values()))))
    if hide_sources:
        cmds.hide(custom_group)
        for m in _mesh_transforms_under(_long(hero_group)):
            cmds.hide(m)
    return grp, out_meshes, {materials_export.shader_material_name(s): p for s, p in paths.items()}


def _swap_fit(custom_group, hero_group, bone_map, meshes, mod_name, log, progress, hide_sources, scale_model,
              bind_method):
    info = _require_info(hero_group)
    bm = skin_tools.load_bone_map(bone_map) if isinstance(bone_map, str) else dict(bone_map or {})
    custom_group = _long(custom_group)
    hero_group = _long(hero_group)
    cmeshes = [_long(m) for m in meshes] if meshes else _mesh_transforms_under(custom_group)
    if not cmeshes:
        raise WorkflowError("%s contains no meshes." % custom_group)
    hero_joints = set(skin_tools.hierarchy(hero_root_joint(hero_group)))
    skinned, bare, on_hero = [], [], []
    for m in cmeshes:
        sc = exporter.find_skin_cluster(m)
        if not sc:
            bare.append(m)
            continue
        infl = set(cmds.ls(cmds.skinCluster(sc, query=True, influence=True) or [], long=True))
        (on_hero if infl and infl <= hero_joints else skinned).append(m)
    src_root = _src_root_of(skinned) if skinned else None

    factor = 1.0
    if scale_model and src_root:
        _step(progress, 0.1, "Scaling the model to the hero's proportions")
        factor = skeleton_fit.scale_model_to_hero(custom_group, hero_group, bm)
        _say(log, "scale model to hero: x%.4f" % factor)
        # scaling rebuilt the skins in place: the transforms are unchanged, so the lists stay valid
        src_root = _src_root_of(skinned)

    _step(progress, 0.25, "Creating the fit skeleton")
    fit = skeleton_fit.create_fit_skeleton(hero_group)
    fitted = []
    if src_root:
        _step(progress, 0.35, "Fitting the hero skeleton onto the model")
        res = skeleton_fit.auto_fit(fit["root"], src_root, bm)
        fitted = sorted(res["mapping"])
        _say(log, "fit skeleton: %d mapped joints placed on the model, %d placed relative to them" % (
            res["mapped"], res["unmapped"]))
    else:
        _say(log, "the model has no skeleton: the fit skeleton stays at the hero's proportions "
                  "(fit it by hand: Rig & Weights tab)")

    result, fallbacks = [], []
    if skinned:
        _step(progress, 0.55, "Binding to the fit skeleton (artist weights through the bone map)")
        r = skeleton_fit.bind_to_fit(skinned, fit["root"], "retarget", bm, hero_group)
        result += r["meshes"]
        fallbacks = r["fallbacks"]
    if on_hero:
        ident = {}
        for m in on_hero:
            sc = exporter.find_skin_cluster(m)
            for j in cmds.ls(cmds.skinCluster(sc, query=True, influence=True) or [], long=True):
                ident[importer.get_s2_name(j)] = importer.get_s2_name(j)
        r = skeleton_fit.bind_to_fit(on_hero, fit["root"], "retarget", ident, hero_group)
        result += r["meshes"]
    if bare:
        method = bind_method if bind_method in ("hero_transfer", "auto") else "hero_transfer"
        _step(progress, 0.75, "Binding unskinned meshes (%s)" % method)
        r = skeleton_fit.bind_to_fit(bare, fit["root"], method, bm, hero_group)
        result += r["meshes"]
        _say(log, "%d unskinned mesh(es) bound by %s" % (len(bare), method))
    if not result:
        raise WorkflowError("Nothing was bound.")
    grp, out_meshes, mats = _finish_swap(result, info, custom_group, hero_group, mod_name, hide_sources, log)
    _step(progress, 1.0, "Swap done")
    return {"group": grp, "meshes": out_meshes, "rotated": fitted, "fallbacks": fallbacks, "materials": mats,
            "fit_root": fit["root"], "fit_group": fit["group"], "scale": factor, "mode": "fit_skeleton"}


def swap_legacy(custom_group, hero_group, bone_map="valvebiped_to_deadlock", meshes=None, mod_name=None, log=None,
                progress=None, hide_sources=True):
    """LEGACY: retarget the custom model onto the hero skeleton and group the result as ``<codename>_swap``.
    The model's limbs are ROTATED into the hero's pose and that is baked into the mesh (changes its shape).

    * meshes skinned to a custom skeleton -> pose match + bake + bone-map weight retarget (originals untouched)
    * unskinned meshes -> bound to the hero skeleton, weights copied from the closest hero body surface
    * meshes already skinned to the hero skeleton are used as they are
    Shaders get ``s2_material_path`` = ``<hero model dir>/materials/<mod>/<name>.vmat``.
    Returns dict(group, meshes, rotated, fallbacks, materials).
    """
    info = _require_info(hero_group)
    code = info["codename"]
    bm = skin_tools.load_bone_map(bone_map) if isinstance(bone_map, str) else dict(bone_map or {})
    custom_group = _long(custom_group)
    cmeshes = [_long(m) for m in meshes] if meshes else _mesh_transforms_under(custom_group)
    if not cmeshes:
        raise WorkflowError("%s contains no meshes." % custom_group)
    hero_root = hero_root_joint(hero_group)
    hero_joints = set(skin_tools.hierarchy(hero_root))

    skinned, bare, on_hero = [], [], []
    for m in cmeshes:
        sc = exporter.find_skin_cluster(m)
        if not sc:
            bare.append(m)
            continue
        infl = set(cmds.ls(cmds.skinCluster(sc, query=True, influence=True) or [], long=True))
        (on_hero if infl and infl <= hero_joints else skinned).append(m)

    result_meshes, rotated, fallbacks = [], [], []
    if skinned:
        src_root = _src_root_of(skinned)
        _step(progress, 0.2, "Matching pose and retargeting weights")
        r = skin_tools.match_pose_to_skeleton(src_root, hero_root, bm, meshes=skinned, bake=True)
        result_meshes += r["meshes"]
        rotated = r["rotated"]
        fallbacks = sorted(set(str(f) for f in r["fallbacks"]))
        _say(log, "rotated %d joints; %d unmapped joints fell back to their parent" % (len(rotated), len(fallbacks)))
    if bare:
        donor = _main_hero_mesh(hero_group)
        if not donor:
            raise WorkflowError("The hero has no skinned body mesh to copy weights from.")
        for k, m in enumerate(bare):
            _step(progress, 0.5 + 0.3 * k / float(len(bare)), "Transferring weights to %s" % m.split("|")[-1])
            dup = cmds.duplicate(m, name=m.split("|")[-1] + "_retargeted")[0]
            dup = _long(dup)
            if cmds.listRelatives(dup, parent=True):
                dup = _long(cmds.parent(dup, world=True)[0])
            skin_tools.transfer_weights_closest(donor, dup)
            skin_tools.prune_and_normalize(dup, 4, 0.001)
            result_meshes.append(dup)
        _say(log, "%d unskinned mesh(es) bound to the hero (weights from %s)" % (len(bare), donor.split("|")[-1]))
    for m in on_hero:
        dup = _long(cmds.duplicate(m, name=m.split("|")[-1] + "_retargeted")[0])
        if cmds.listRelatives(dup, parent=True):
            dup = _long(cmds.parent(dup, world=True)[0])
        result_meshes.append(dup)
    if not result_meshes:
        raise WorkflowError("Nothing was retargeted.")

    grp = cmds.group(result_meshes, name="%s_swap" % code)
    grp = _long(grp)
    for a, v in ((ATTR_CODE, code), (ATTR_WS, info["workspace"]), (ATTR_VMDL, info["vmdl"]),
                 (ATTR_DIR, info["hero_dir"])):
        _set_str(grp, a, v)
    out_meshes = _mesh_transforms_under(grp)

    src_file = _get_str(custom_group, "s2_source")
    default_mod = os.path.splitext(os.path.basename(src_file))[0] if src_file else         custom_group.split("|")[-1].replace("_custom", "")
    slug = sanitize_name(mod_name or default_mod)
    _set_str(grp, "s2_mod_name", slug)
    shaders = materials_export.shaders_of_meshes(out_meshes)
    paths = materials_export.assign_material_paths(list(shaders), _material_dir(info, slug))
    _say(log, "tagged %d material(s): %s" % (len(paths), ", ".join(sorted(os.path.basename(p) for p in paths.values()))))
    if hide_sources:
        cmds.hide(custom_group)
        for m in _mesh_transforms_under(_long(hero_group)):
            cmds.hide(m)
    _step(progress, 1.0, "Swap done")
    return {"group": grp, "meshes": out_meshes, "rotated": rotated, "fallbacks": fallbacks,
            "materials": {materials_export.shader_material_name(s): p for s, p in paths.items()}}


def validate_swap(swap_group, max_influences=4):
    """Pre-export checks of every mesh in the swap group against the hero skeleton names."""
    info = _require_info(swap_group)
    hero = "%s_hero" % info["codename"]
    names = None
    if cmds.objExists(hero):
        names = [importer.get_s2_name(j) for j in _joints_under(_long(hero))]
    meshes = _mesh_transforms_under(_long(swap_group))
    issues = validate.validate_meshes(meshes, names, max_influences, selection=False)
    # a fitted skeleton must stay the hero's skeleton (names, hierarchy, order)
    if names is not None:
        hero_joints = set(_joints_under(_long(hero)))
        seen = set()
        for m in meshes:
            sc = exporter.find_skin_cluster(m)
            infl = cmds.ls(cmds.skinCluster(sc, query=True, influence=True) or [], long=True) if sc else []
            if not infl:
                continue
            root = exporter.skeleton_joints(infl[:1])[0]
            if root in seen or root in hero_joints:
                continue
            seen.add(root)
            for e in skeleton_fit.validate_fit_skeleton(root, _long(hero)):
                issues.append((validate.ERROR, e, [root]))
    return issues


# --------------------------------------------------------------------------- build
class BuildResult(object):
    def __init__(self):
        self.ok = False
        self.mod_dir = ""
        self.addon = ""
        self.vmdl_rel = ""
        self.dmx_rel = ""
        self.materials = []
        self.vpk = ""
        self.installed = ""
        self.compiled = 0
        self.failed = 0
        self.errors = []
        self.warnings = []
        self.log = []
        self.replaced = []

    def __repr__(self):
        return "BuildResult(ok=%s, vpk=%r, installed=%r, errors=%d)" % (self.ok, self.vpk, self.installed,
                                                                         len(self.errors))


def _copy_workspace(src, dst, skip_files, log=None):
    """Copy the decompiled hero workspace, skipping DMX files in ``skip_files`` (content-relative)."""
    skip = set(f.lower() for f in skip_files)
    n = 0
    for dp, _dn, fns in os.walk(src):
        rel_dir = os.path.relpath(dp, src)
        for fn in fns:
            rel = fn if rel_dir == "." else os.path.join(rel_dir, fn).replace("\\", "/")
            if rel.replace("\\", "/").lower() in skip:
                continue
            d = os.path.join(dst, rel_dir, fn)
            s = os.path.join(dp, fn)
            if not os.path.isdir(os.path.dirname(d)):
                os.makedirs(os.path.dirname(d))
            shutil.copyfile(s, d)
            n += 1
    return n


def build_mod(swap_group, mod_name, replace_meshes=None, install=False, log=None, progress=None, settings=None):
    """Export -> materials -> vmdl -> compile -> pack (-> install).  Never raises: see ``BuildResult.ok/errors``.

    ``replace_meshes``: vmdl LOD0 mesh names to replace (default: every LOD0 mesh except weapons).  The first
    one (preferring the mesh named like the hero) receives the exported body, the others are removed; LODs share.
    """
    from ..pipeline import compile as s2compile
    from ..pipeline import package, paths, vmdl

    res = BuildResult()

    def say(msg):
        res.log.append(str(msg))
        _say(log, msg)

    try:
        t0 = time.time()
        st = settings or paths.Settings()
        info = _require_info(swap_group)
        code = info["codename"]
        slug = sanitize_name(mod_name)
        if not mod_name or not slug:
            raise WorkflowError("Enter a mod name.")
        dl, cs2 = st.deadlock_root(), st.cs2_root()
        if not dl or not cs2:
            raise WorkflowError("Deadlock / CS2 folders not found (Setup tab).")
        mod_dir = os.path.join(info["workspace"], code, "mod_%s" % slug)
        res.mod_dir = mod_dir
        res.addon = "dlmaya_%s_%s" % (code, slug)
        s2compile.check_addon_name(res.addon)
        meshes = _mesh_transforms_under(_long(swap_group))
        if not meshes:
            raise WorkflowError("%s contains no meshes." % swap_group)

        src_doc = vmdl.load(info["vmdl"])
        rows = [(n, f) for n, f in vmdl.list_render_meshes(src_doc) if vmdl.lod_of(n)[1] == 0]
        all_names = [n for n, _f in rows]
        if replace_meshes is None:
            replace_meshes = default_replace_list(all_names, find_group("hero"), swap_group)
        repl = [n for n in replace_meshes if n in all_names]
        if not repl:
            raise WorkflowError("No hero mesh selected for replacement.")
        main = code if code in repl else repl[0]
        others = [n for n in repl if n != main]
        res.replaced = list(repl)
        vmdl_rel = info["vmdl_rel"]
        res.vmdl_rel = vmdl_rel
        hero_rel_dir = os.path.dirname(vmdl_rel)
        dmx_rel = "%s/%s_%s.dmx" % (hero_rel_dir, code, slug)
        res.dmx_rel = dmx_rel

        if os.path.isdir(mod_dir):
            shutil.rmtree(mod_dir, ignore_errors=True)
        os.makedirs(mod_dir)

        _step(progress, 0.06, "Writing materials")
        mat_dir = _material_dir(info, slug)
        written = materials_export.export_materials(meshes, mod_dir, mat_dir, log=say)
        res.materials = sorted(written.values())

        _step(progress, 0.1, "Validating")
        issues = validate_swap(swap_group)
        errs = [m for s_, m, _c in issues if s_ == validate.ERROR]
        for m in errs:
            res.warnings.append(m)
            say("VALIDATION ERROR: " + m)
        if errs:
            raise WorkflowError("%d validation error(s); fix them (step 4) before building:"
                                "%s" % (len(errs), "; ".join(errs[:8])))

        _step(progress, 0.12, "Exporting meshes to DMX")
        scene = exporter.export_scene(meshes=meshes, options={"selection": False})
        for w in getattr(scene, "warnings", []):
            say("export warning: " + w)
        dmx_path = os.path.join(mod_dir, *dmx_rel.split("/"))
        os.makedirs(os.path.dirname(dmx_path), exist_ok=True)
        dmx_model.save_scene(scene, dmx_path)
        say("exported %d mesh(es), %d verts, %d tris -> %s" % (
            len(scene.meshes), sum(len(m.positions) for m in scene.meshes), sum(len(m.faces) for m in scene.meshes),
            dmx_rel))

        _step(progress, 0.2, "Copying hero workspace")
        all_rows = vmdl.list_render_meshes(src_doc)
        drop = set(f for n, f in all_rows if vmdl.lod_of(n)[0] in repl)
        drop -= set(f for n, f in all_rows if vmdl.lod_of(n)[0] not in repl)   # still used by a kept mesh
        # paths in the vmdl are content-relative to the decompile root
        ncopied = _copy_workspace(info["hero_dir"], mod_dir, drop)
        say("copied %d workspace files (%d replaced mesh files skipped)" % (ncopied, len(drop)))

        _step(progress, 0.4, "Editing the vmdl")
        vp = os.path.join(mod_dir, *vmdl_rel.split("/"))
        doc = vmdl.load(vp)
        vmdl.replace_render_meshes(doc, {main: dmx_rel}, lods="share")
        rm = []
        for n in others:
            rm += [n] + vmdl.lod_variants(doc, n)
        if rm:
            vmdl.remove_render_meshes(doc, rm)
        vmdl.save(doc, vp)
        say("vmdl: %s -> %s; removed %s" % (main, dmx_rel, ", ".join(rm) or "nothing"))

        _step(progress, 0.5, "Compiling with resourcecompiler (this can take several minutes)...")
        say("compiling addon %s ..." % res.addon)
        cres = s2compile.compile_model(dl, cs2, mod_dir, vmdl_rel, addon=res.addon,
                                       custom_materials=res.materials, raise_on_error=False,
                                       check_meshes=[dmx_rel])
        res.compiled, res.failed = cres.compiled, cres.failed
        say("compile ok=%s compiled=%s failed=%s" % (cres.ok, cres.compiled, cres.failed))
        res.warnings += list(cres.warnings)
        if not cres.ok:
            res.errors += list(cres.errors) or ["resourcecompiler failed"]
            lp = os.path.join(mod_dir, "compile.log")
            try:
                with open(lp, "w", encoding="utf-8") as fh:
                    fh.write(cres.log)
                say("compile log: " + lp)
            except OSError:
                pass
            return res

        _step(progress, 0.85, "Packing VPK")
        ship = package.build_ship_list(cres.game_dir, cres.vmdl_c, cres.custom_outputs, dl)
        mod_id = "%s_%s" % (code, slug)
        addons = paths.deadlock_addons_dir(dl)
        pak_name = package.find_installed(dl, mod_id) or package.pick_pak_name(
            addons, st.get("pak_name") or "pak03_dir.vpk")
        res.vpk = package.build_vpk(ship, os.path.join(mod_dir, pak_name), mod_name=mod_id)
        say("VPK %s (%d files, %d bytes)" % (res.vpk, len(ship), os.path.getsize(res.vpk)))
        if install:
            _step(progress, 0.95, "Installing into Deadlock")
            changed, backup = package.ensure_addons_searchpath(dl)
            say("gameinfo.gi: %s" % ("patched to mount citadel/addons (backup %s)" % backup if changed
                                     else "addons search path already present"))
            records = dict(st.get("installed_paks") or {})
            res.installed = package.install_vpk(res.vpk, dl, name=pak_name, overwrite=True,
                                                record=records.get(pak_name), mod_name=mod_id)
            say("installed " + res.installed)
            rec = package.file_fingerprint(res.installed)
            rec["mod"] = mod_id
            records[pak_name] = rec
            st.set("installed_paks", records)
            try:
                st.save()
            except OSError as e:
                say("WARNING: could not save settings: %s" % e)
        res.ok = True
        say("build finished in %.0fs" % (time.time() - t0))
        _step(progress, 1.0, "Done")
    except Exception as e:  # noqa: BLE001 - reported to the caller / log view
        res.ok = False
        res.errors.append("%s: %s" % (type(e).__name__, e))
        res.errors.append(traceback.format_exc())
        say("ERROR: %s" % e)
        say(traceback.format_exc())
    return res


# --------------------------------------------------------------------------- scene / UI helpers
def find_group(kind):
    """Newest group of ``kind`` in the scene: ``"hero"`` (``*_hero``), ``"swap"`` (``*_swap``) or
    ``"custom"`` (``*_custom``).  Returns a long name or ``None``."""
    suffix = "_" + kind
    found = []
    for t in cmds.ls(type="transform", long=True) or []:
        short = t.split("|")[-1]
        if not short.endswith(suffix) and not re.search(re.escape(suffix) + r"\d*$", short):
            continue
        if kind in ("hero", "swap") and not cmds.attributeQuery(ATTR_CODE, node=t, exists=True):
            continue
        found.append(t)
    return found[-1] if found else None


def list_available_heroes(workspace_root, deadlock_root=None, s2v=None, include_unreleased=False, refresh=False):
    """``[(codename "necro", display name "Graves")]`` for the hero picker.

    Uses Deadlock's hero table; when Deadlock is not found, falls back to heroes already decompiled in the
    workspace.
    """
    from ..pipeline import heroes, paths
    st = paths.Settings()
    dl = deadlock_root or st.deadlock_root()
    out = []
    if dl:
        for h in heroes.list_heroes(dl, s2v or st.source2viewer(), include_unreleased=include_unreleased,
                                    refresh=refresh):
            out.append((h.short_name, h.display_name))
    if not out and os.path.isdir(workspace_root):
        for d in sorted(os.listdir(workspace_root)):
            if _find_vmdl(_hero_workspace_dir(workspace_root, d), d):
                out.append((d, d))
    return out
