"""Skeleton fitting: move the HERO skeleton into the custom model instead of re-posing the model.

    fit_root = create_fit_skeleton("necro_hero")["root"]     # copy of the hero skeleton, same 196 bones
    auto_fit(fit_root, custom_root, bone_map)                # joints onto the model's anatomy
    ... manual touch-ups: snap_joint_to_selection / mirror_fit / reset_joint ...
    bind_to_fit(meshes, fit_root, "retarget")                # mesh stays EXACTLY as authored

Why this is right: in Deadlock the runtime joint positions
come from the hero's animations; the model's bind pose only defines the vertex -> bone binding.  So the fitted
skeleton (same names, hierarchy and order as the hero) is exported as the bind pose and the mesh is never
re-posed.  Joints keep the hero's axis convention: a fitted joint is the hero joint rotated by the minimal
rotation that aims its bone at the new child position (rotate stays 0, the rotation lives in jointOrient).

Maya space (Y up, cm).  Every fit joint carries ``s2_name`` (the hero bone name; the node is called
``<hero name>_fit``) and ``s2_default`` (hero local translate / orient, used by reset_joint and fit_report).
"""
from __future__ import annotations

import json
import math
import re

import maya.api.OpenMaya as om
from maya import cmds

from . import exporter, skin_tools
from .importer import get_s2_name, maya_name

ATTR_NAME, ATTR_NODE = "s2_name", "s2_name_node"
ATTR_DEFAULT = "s2_default"          # json {"t": [...], "jo": [...], "r": [...]} hero local values
ATTR_FIT_HERO = "s2_fit_hero"        # on the fit group: long name of the hero group it was copied from
ATTR_CODE = "s2_hero_codename"
_COPY_ATTRS = ("s2_hero_codename", "s2_workspace", "s2_vmdl", "s2_hero_dir")
FIT_SUFFIX = "_fit"
FIT_COLOR = 18                       # light blue override color for the fit joints
__all__ = ["FitError", "create_fit_skeleton", "auto_fit", "scale_model_to_hero", "snap_joint_to_selection",
           "mirror_fit", "reset_joint", "reset_all", "toggle_fit_mode", "fit_report", "validate_fit_skeleton",
           "find_fit_root", "bind_to_fit", "rebind_keep_weights", "ordered_joints", "default_worlds",
           "add_all_influences", "match_hero_proportions", "attach_as_weapon", "BIND_METHODS"]

BIND_METHODS = ("retarget", "hero_transfer", "auto")


class FitError(RuntimeError):
    pass


# --------------------------------------------------------------------------- small helpers
def _long(node):
    r = cmds.ls(node, long=True)
    if not r:
        raise FitError("node not found: %s" % node)
    return r[0]


def _short(j):
    return j.split("|")[-1]


def _children(j):
    return cmds.listRelatives(j, children=True, type="joint", fullPath=True) or []


def _parent_joint(j):
    p = cmds.listRelatives(j, parent=True, fullPath=True, type="joint")
    return p[0] if p else None


def ordered_joints(root):
    """``root`` + every descendant joint, parent first, children in Maya order (the exporter's order)."""
    root = _long(root)
    out, stack = [], [root]
    while stack:
        j = stack.pop()
        out.append(j)
        stack.extend(reversed(_children(j)))
    return out


def _joints_under_group(group):
    return cmds.listRelatives(_long(group), allDescendents=True, type="joint", fullPath=True) or []


def _root_joint_of_group(group):
    js = _joints_under_group(group)
    if not js:
        raise FitError("%s contains no joints." % group)
    jset = set(js)
    for j in js:
        p = cmds.listRelatives(j, parent=True, fullPath=True)
        if not p or p[0] not in jset:
            return j
    raise FitError("no root joint under %s" % group)


def _get_str(node, attr, default=""):
    if cmds.objExists(node) and cmds.attributeQuery(attr, node=node, exists=True):
        return cmds.getAttr("%s.%s" % (node, attr)) or default
    return default


def _set_str(node, attr, value):
    if not cmds.attributeQuery(attr, node=node, exists=True):
        cmds.addAttr(node, longName=attr, dataType="string")
    cmds.setAttr("%s.%s" % (node, attr), value, type="string")


def _wm(j):
    return om.MMatrix(cmds.xform(j, query=True, worldSpace=True, matrix=True))


def _pos(m):
    return om.MVector(m[12], m[13], m[14])


def _quat(m):
    return om.MTransformationMatrix(m).rotation(asQuaternion=True)


def _compose(q, p):
    tm = om.MTransformationMatrix()
    tm.setRotation(q)
    tm.setTranslation(om.MVector(p), om.MSpace.kTransform)
    return tm.asMatrix()


def _arc(a, b):
    """Shortest-arc quaternion taking direction ``a`` to ``b`` (identity for degenerate input)."""
    la, lb = a.length(), b.length()
    if la < 1e-9 or lb < 1e-9:
        return om.MQuaternion()
    return om.MQuaternion(a / la, b / lb)


def _set_local_from_world(j, wm, parent_wm):
    """Set translate / jointOrient (rotate 0) of ``j`` so its world matrix becomes ``wm``."""
    local = wm * parent_wm.inverse() if parent_wm is not None else wm
    tm = om.MTransformationMatrix(local)
    t = tm.translation(om.MSpace.kTransform)
    e = tm.rotation(asQuaternion=False)
    cmds.setAttr(j + ".translate", t.x, t.y, t.z)
    cmds.setAttr(j + ".rotate", 0.0, 0.0, 0.0)
    cmds.setAttr(j + ".jointOrient", math.degrees(e.x), math.degrees(e.y), math.degrees(e.z))


def _parent_world(j):
    p = cmds.listRelatives(j, parent=True, fullPath=True)
    if not p:
        return om.MMatrix()
    return _wm(p[0])


def _local_matrix(t, jo, r=(0.0, 0.0, 0.0)):
    rjo = om.MEulerRotation(*[math.radians(x) for x in jo]).asMatrix()
    rr = om.MEulerRotation(*[math.radians(x) for x in r]).asMatrix()
    tm = om.MTransformationMatrix(rr * rjo)
    tm.setTranslation(om.MVector(*t), om.MSpace.kTransform)
    return tm.asMatrix()


def _default_values(j):
    """Hero local values of a fit joint (stored at creation); falls back to the current values."""
    raw = _get_str(j, ATTR_DEFAULT)
    if raw:
        try:
            d = json.loads(raw)
            return list(d["t"]), list(d["jo"]), list(d.get("r", [0.0, 0.0, 0.0]))
        except (ValueError, KeyError):
            pass
    return (list(cmds.getAttr(j + ".translate")[0]), list(cmds.getAttr(j + ".jointOrient")[0]),
            list(cmds.getAttr(j + ".rotate")[0]))


def default_worlds(joints):
    """``{joint: MMatrix}`` hero-default world matrices of the (parent first) fit ``joints``."""
    out = {}
    for j in joints:
        t, jo, r = _default_values(j)
        local = _local_matrix(t, jo, r)
        p = cmds.listRelatives(j, parent=True, fullPath=True)
        if p and p[0] in out:
            out[j] = local * out[p[0]]
        elif p:
            out[j] = local * _wm(p[0])
        else:
            out[j] = local
    return out


def _name_index(joints):
    return {get_s2_name(j): j for j in joints}


def _side_info(name):
    """(side 0/1/2, other-type string) from the ``L`` / ``R`` token of a bone name."""
    toks = name.split("_")
    for i, t in enumerate(toks):
        if t in ("L", "R"):
            return (1 if t == "L" else 2), "_".join(toks[:i] + toks[i + 1:])
    return 0, name


def _mirror_name(name):
    toks = name.split("_")
    hit = [i for i, t in enumerate(toks) if t in ("L", "R")]
    if len(hit) != 1:
        return None
    toks[hit[0]] = "R" if toks[hit[0]] == "L" else "L"
    return "_".join(toks)


# --------------------------------------------------------------------------- create
def hero_codename(hero_group):
    c = _get_str(_long(hero_group), ATTR_CODE)
    if c:
        return c
    n = _short(_long(hero_group))
    return n[:-5] if n.endswith("_hero") else n


def find_fit_root(hero_group=None, codename=None):
    """Root joint of the fit skeleton (``<codename>_fit`` group) or None."""
    code = codename or (hero_codename(hero_group) if hero_group else None)
    cands = []
    if code and cmds.objExists("%s_fit" % code):
        cands.append(_long("%s_fit" % code))
    else:
        for t in cmds.ls(type="transform", long=True) or []:
            if _short(t).endswith("_fit") and cmds.attributeQuery(ATTR_FIT_HERO, node=t, exists=True):
                cands.append(t)
    for g in cands:
        try:
            return _root_joint_of_group(g)
        except FitError:
            continue
    return None


def hero_group_of(fit_root):
    """The hero group a fit skeleton was copied from (``s2_fit_hero`` on its group) or None."""
    cur = _long(fit_root)
    while cur:
        if cmds.attributeQuery(ATTR_FIT_HERO, node=cur, exists=True):
            h = cmds.getAttr(cur + "." + ATTR_FIT_HERO)
            return _long(h) if h and cmds.objExists(h) else None
        p = cmds.listRelatives(cur, parent=True, fullPath=True)
        cur = p[0] if p else None
    return None


def create_fit_skeleton(hero_group, name=None, replace=True):
    """Copy the hero skeleton into group ``<codename>_fit``: same bones, hierarchy and order; the hero stays as
    the untouched reference.  Joints are named ``<hero name>_fit`` and keep ``s2_name`` = the hero bone name.

    Returns dict(group, root, joints, codename).
    """
    hero_group = _long(hero_group)
    code = hero_codename(hero_group)
    gname = name or "%s_fit" % code
    if cmds.objExists(gname):
        if not replace:
            raise FitError("%s already exists" % gname)
        cmds.delete(gname)
    hero_root = _root_joint_of_group(hero_group)
    grp = _long(cmds.group(empty=True, name=gname))
    for a in _COPY_ATTRS:
        v = _get_str(hero_group, a)
        if v:
            _set_str(grp, a, v)
    _set_str(grp, ATTR_FIT_HERO, hero_group)
    new_of = {}
    out = []
    for hj in ordered_joints(hero_root):
        nm = get_s2_name(hj)
        par = _parent_joint(hj)
        parent = new_of.get(par) if par else grp
        j = cmds.createNode("joint", name=maya_name(nm, "joint") + FIT_SUFFIX, parent=parent)
        j = _long(cmds.ls(j, long=True)[0] if isinstance(j, str) else j)
        for attr in ("translate", "rotate", "jointOrient", "scale"):
            cmds.setAttr("%s.%s" % (j, attr), *cmds.getAttr("%s.%s" % (hj, attr))[0])
        for attr in ("rotateOrder", "radius", "segmentScaleCompensate"):
            try:
                cmds.setAttr("%s.%s" % (j, attr), cmds.getAttr("%s.%s" % (hj, attr)))
            except Exception:
                pass
        _set_str(j, ATTR_NAME, nm)
        _set_str(j, ATTR_NODE, _short(j))
        _set_str(j, ATTR_DEFAULT, json.dumps({"t": list(cmds.getAttr(j + ".translate")[0]),
                                              "jo": list(cmds.getAttr(j + ".jointOrient")[0]),
                                              "r": list(cmds.getAttr(j + ".rotate")[0])}))
        side, other = _side_info(nm)
        try:                                     # joint labels: Maya's mirror/copy weights match L/R by label
            cmds.setAttr(j + ".side", side)
            cmds.setAttr(j + ".type", 18)
            cmds.setAttr(j + ".otherType", other, type="string")
        except Exception:
            pass
        cmds.setAttr(j + ".overrideEnabled", 1)
        cmds.setAttr(j + ".overrideColor", FIT_COLOR)
        new_of[hj] = j
        out.append(j)
    return {"group": grp, "root": out[0], "joints": out, "codename": code}


# --------------------------------------------------------------------------- scale
def _skinned_meshes_under(group):
    out = []
    for s in cmds.listRelatives(group, allDescendents=True, type="mesh", fullPath=True) or []:
        if cmds.getAttr(s + ".intermediateObject"):
            continue
        t = cmds.listRelatives(s, parent=True, fullPath=True)[0]
        if t not in out:
            out.append(t)
    return out


def _source_root_of(meshes):
    infl = []
    for m in meshes:
        sc = exporter.find_skin_cluster(m)
        if sc:
            infl += cmds.ls(cmds.skinCluster(sc, query=True, influence=True) or [], long=True)
    return exporter.skeleton_joints(infl[:1])[0] if infl else None


def compute_model_scale(custom_group, hero_group, bone_map=None):
    """Uniform scale factor (least squares on the heights of the mapped core joints) and the source root."""
    from .. import fitting
    bm = skin_tools.load_bone_map(bone_map) if isinstance(bone_map, str) or bone_map is None else dict(bone_map)
    src_root = _source_root_of(_skinned_meshes_under(_long(custom_group)))
    if not src_root:
        raise FitError("%s has no skinned meshes (no skeleton to measure)." % custom_group)
    src = exporter.collect_skeleton(exporter.skeleton_joints([src_root]))
    hero = exporter.collect_skeleton(ordered_joints(_root_joint_of_group(hero_group)))
    fit = fitting.compute_fit(src, hero, bm, rotate_z=0.0)
    return float(fit.scale), src_root, fit


def scale_model_to_hero(custom_group, hero_group, bone_map=None, apply=True):
    """Uniformly scale the custom model (mesh AND its skeleton, about the ground below its pelvis) so its mapped
    joint heights match the hero's.  Never non-uniform, never re-poses; skin weights are kept (the skin is
    rebuilt at the scaled bind pose).  Returns the scale factor (1.0 = nothing to do).
    """
    custom_group = _long(custom_group)
    factor, src_root, _fit = compute_model_scale(custom_group, hero_group, bone_map)
    if not apply or abs(factor - 1.0) < 1e-4:
        return factor
    meshes = _skinned_meshes_under(custom_group)
    pv = _pos(_wm(src_root))
    pivot = om.MPoint(pv.x, 0.0, pv.z)
    records = []
    for m in meshes:
        if exporter.find_skin_cluster(m):
            records.append((m, skin_tools.capture_skin(m)))
            skin_tools.remove_skin(m)
    for m in meshes:                            # scale the (now unbound) shapes about the pivot, in world space
        for s in cmds.listRelatives(m, shapes=True, type="mesh", fullPath=True, noIntermediate=True) or []:
            dp = om.MSelectionList()
            dp.add(s)
            fn = om.MFnMesh(dp.getDagPath(0))
            pts = fn.getPoints(om.MSpace.kWorld)
            fn.setPoints(om.MPointArray([om.MPoint(pivot + (p - pivot) * factor) for p in pts]), om.MSpace.kWorld)
    root = _long(src_root)
    p = _pos(_wm(root))
    q = pivot + (om.MPoint(p) - pivot) * factor
    cmds.xform(root, worldSpace=True, translation=(q.x, q.y, q.z))
    for j in ordered_joints(root)[1:]:
        t = cmds.getAttr(j + ".translate")[0]
        cmds.setAttr(j + ".translate", t[0] * factor, t[1] * factor, t[2] * factor)
    for m, rec in records:
        skin_tools.restore_skin(m, rec)
    prev = float(_get_str(custom_group, "s2_model_scale", "1.0") or 1.0)
    _set_str(custom_group, "s2_model_scale", repr(prev * factor))
    return factor


# --------------------------------------------------------------------------- auto fit
def _lower_index(joints):
    idx = {}
    for j in joints:
        nm = get_s2_name(j)
        idx.setdefault(nm.lower(), j)
        idx.setdefault(maya_name(nm).lower(), j)
    return idx


def resolve_mapping(fit_root, source_root, bone_map):
    """``{fit joint: source joint}`` for every hero bone of ``bone_map`` found in both skeletons."""
    fit_idx = _lower_index(ordered_joints(fit_root))
    out = {}
    lowmap = {}
    for k, v in (bone_map or {}).items():
        if v:
            lowmap[k.lower()] = v
            lowmap.setdefault(maya_name(k).lower(), v)
    for sj in ordered_joints(source_root):
        for key in skin_tools._keys_for(sj):
            tgt = lowmap.get(key)
            if not tgt:
                continue
            fj = fit_idx.get(tgt.lower()) or fit_idx.get(maya_name(tgt).lower())
            if fj and fj not in out:
                out[fj] = sj
                break
    return out


_AIM_PRIORITY = ("middle", "spine", "neck")


def _mapped_descendants(j, mapped):
    out = []
    for c in _children(j):
        if c in mapped:
            out.append(c)
        else:
            out += _mapped_descendants(c, mapped)
    return out


def _pick_aim(j, mapped, D):
    cands = _mapped_descendants(j, mapped)
    if not cands:
        return None
    if len(cands) == 1:
        return cands[0]
    for word in _AIM_PRIORITY:
        for c in cands:
            if word in get_s2_name(c).lower():
                return c
    return min(cands, key=lambda c: (D[c] - D[j]).length())


def auto_fit(fit_root, source_root, bone_map, scale_model=None):
    """Place the hero joints of ``fit_root`` onto the custom skeleton ``source_root`` (see module docstring).

    * every hero joint that ``bone_map`` ({source name: hero name}) maps goes to the world position of its
      source joint and is aimed at its mapped child with the MINIMAL rotation (hero axis convention kept);
    * every other joint (twist, helpers, end bones, fingers' meta, eyes, jaw, hair, earrings, backpack, cloth,
      props ...) is placed relative to its nearest mapped ancestor: the hero's default offset, rotated and
      scaled with that ancestor's segment (so twist bones keep their fractional position along the segment,
      end bones their length ratio, fingers/cloth their parent-relative offset);
    * root-level joints stay where the hero has them (root_motion at the origin), unless they sit exactly on a
      mapped joint (weaponPivot, IK targets) in which case they follow it.

    ``scale_model``: optional custom group to scale uniformly to the hero first (:func:`scale_model_to_hero`).
    Returns dict(mapped, unmapped, mapping {hero: source}, scale).
    """
    fit_root = _long(fit_root)
    source_root = _long(source_root)
    scale = 1.0
    if scale_model:
        hero = hero_group_of(fit_root)
        if hero is None:
            raise FitError("fit skeleton has no hero reference to scale to")
        scale = scale_model_to_hero(scale_model, hero, bone_map)
    bm = skin_tools.load_bone_map(bone_map) if isinstance(bone_map, str) else dict(bone_map or {})
    joints = ordered_joints(fit_root)
    mapping = resolve_mapping(fit_root, source_root, bm)
    if len(mapping) < 2:
        raise FitError("the bone map matches fewer than 2 joints of the custom skeleton (%d)." % len(mapping))
    dw = default_worlds(joints)
    D = {j: _pos(dw[j]) for j in joints}
    mapped = set(mapping)
    F = {j: _pos(_wm(sj)) for j, sj in mapping.items()}

    # --- frames (rotation Q, scale r) of the mapped joints
    frame = {}
    for j in joints:
        if j not in mapped:
            continue
        aim = _pick_aim(j, mapped, D)
        if aim is not None and (F[aim] - F[j]).length() > 1e-6 and (D[aim] - D[j]).length() > 1e-6:
            frame[j] = (_arc(D[aim] - D[j], F[aim] - F[j]), (F[aim] - F[j]).length() / (D[aim] - D[j]).length())
            continue
        a = _parent_joint(j)
        while a is not None and a not in mapped:
            a = _parent_joint(a)
        if a is not None and (F[j] - F[a]).length() > 1e-6 and (D[j] - D[a]).length() > 1e-6:
            frame[j] = (_arc(D[j] - D[a], F[j] - F[a]), (F[j] - F[a]).length() / (D[j] - D[a]).length())
        else:
            frame[j] = (om.MQuaternion(), 1.0)

    # --- unmapped joints follow their anchor (nearest mapped ancestor / snapped root-level joint)
    anchor = {}
    ident = (om.MQuaternion(), 1.0)
    for j in joints:
        if j in mapped:
            anchor[j] = j
            continue
        p = _parent_joint(j)
        if D[j].length() < 1.0:                      # world-origin helpers (weapon targets, props): stay put
            F[j] = D[j]
            frame[j] = ident
            anchor[j] = j
            continue
        if p is None or p not in anchor:
            near = None
            for m in mapped:
                if (D[m] - D[j]).length() < 0.5 and (near is None or (D[m] - D[j]).length() < (D[near] - D[j]).length()):
                    near = m
            if near is not None:
                F[j] = F[near]
                anchor[j] = near
                continue
            F[j] = D[j]
            frame[j] = ident
            anchor[j] = j
            continue
        a = anchor[p]
        if a == p and p not in mapped and p not in frame:     # self-anchored root-level joint
            frame[p] = ident
        q, r = frame[a]
        F[j] = F[a] + (D[j] - D[a]).rotateBy(q) * r
        anchor[j] = a

    # --- orientations + write
    W = {}
    for j in joints:
        q, _r = frame.get(anchor[j], ident)
        m_def = om.MTransformationMatrix(dw[j]).rotation(asQuaternion=True).asMatrix()
        m_new = m_def * q.asMatrix()
        tm = om.MTransformationMatrix(m_new)
        tm.setTranslation(om.MVector(F[j]), om.MSpace.kTransform)
        W[j] = tm.asMatrix()
        p = _parent_joint(j)
        pw = W[p] if p else _parent_world(j)
        _set_local_from_world(j, W[j], pw)
    return {"mapped": len(mapped), "unmapped": len(joints) - len(mapped),
            "mapping": {get_s2_name(j): _short(s) for j, s in mapping.items()}, "scale": scale}


# --------------------------------------------------------------------------- manual helpers
def _children_world(j):
    return {c: _wm(c) for c in _children(j)}


def move_joint_keep_children(j, new_pos, new_quat=None):
    """Put joint ``j`` at world ``new_pos`` (optionally with a new world rotation) WITHOUT moving its children:
    every child's local transform is recomputed so its world matrix stays."""
    j = _long(j)
    kids = _children_world(j)
    wm = _wm(j)
    q = new_quat if new_quat is not None else _quat(wm)
    new = _compose(q, om.MVector(*new_pos))
    _set_local_from_world(j, new, _parent_world(j))
    for c, cw in kids.items():
        _set_local_from_world(c, cw, new)


def _selection_center():
    sel = cmds.ls(selection=True, flatten=True, long=True) or []
    comps = [s for s in sel if ".vtx[" in s or ".e[" in s or ".f[" in s or ".map[" in s]
    if not comps:
        raise FitError("Select vertices, edges or faces on the model first.")
    verts = cmds.polyListComponentConversion(comps, toVertex=True)
    verts = cmds.ls(verts, flatten=True, long=True)
    pts = [cmds.xform(v, query=True, worldSpace=True, translation=True) for v in verts]
    n = float(len(pts))
    return (sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n, sum(p[2] for p in pts) / n), len(verts)


def snap_joint_to_selection(joint=None, keep_children=True, aim=True):
    """Move ``joint`` (default: the selected joint) to the center of the selected vertices / edges / faces.

    ``keep_children``: children stay where they are;
    ``aim``: re-aim the joint and its parent at their children with the minimal rotation.
    Returns the new world position.
    """
    if joint is None:
        js = cmds.ls(selection=True, type="joint", long=True)
        if not js:
            raise FitError("Select the joint to move (then add the vertices to the selection).")
        joint = js[0]
    joint = _long(joint)
    center, _n = _selection_center()
    p = _parent_joint(joint)
    old_pos = _pos(_wm(joint))
    aim_c = _aim_child(joint)
    old_child = _pos(_wm(aim_c)) if aim_c else None
    parent_aims_here = bool(p and _aim_child(p) == joint)
    p_pos = _pos(_wm(p)) if p else None
    move_joint_keep_children(joint, center)
    if aim:
        cv = om.MVector(*center)
        if parent_aims_here:
            _rotate_keep_children(p, _arc(old_pos - p_pos, cv - p_pos))
        if aim_c:
            _rotate_keep_children(joint, _arc(old_child - old_pos, old_child - cv))
    cmds.select(joint, replace=True)
    return center


def _aim_child(j):
    """Main child of ``j``: the child whose default offset is longest (hero bones point at their main child)."""
    best, bl = None, -1.0
    for c in _children(j):
        t = _default_values(c)[0]
        ln = math.sqrt(t[0] ** 2 + t[1] ** 2 + t[2] ** 2)
        if ln > bl:
            best, bl = c, ln
    return best


def _rotate_keep_children(j, q):
    """Rotate joint ``j`` about its own position by world-space quaternion ``q``; children keep their world matrix."""
    wj = _wm(j)
    kids = _children_world(j)
    tm = om.MTransformationMatrix(_quat(wj).asMatrix() * q.asMatrix())
    tm.setTranslation(_pos(wj), om.MSpace.kTransform)
    nw = tm.asMatrix()
    _set_local_from_world(j, nw, _parent_world(j))
    for k, kw in kids.items():
        _set_local_from_world(k, kw, nw)


def reset_joint(joint, children=False):
    """Back to the hero default local transform (position relative to the parent + orientation)."""
    for j in ([_long(joint)] + (ordered_joints(joint)[1:] if children else [])):
        t, jo, r = _default_values(j)
        cmds.setAttr(j + ".translate", *t)
        cmds.setAttr(j + ".jointOrient", *jo)
        cmds.setAttr(j + ".rotate", *r)
    return joint


def reset_all(fit_root):
    return reset_joint(fit_root, children=True)


def mirror_fit(fit_root=None, side="L->R"):
    """Mirror the fitted joint positions and orientations across X=0 (Maya space) using the ``_L`` / ``_R``
    bone-name pairs (``side="L->R"`` copies the left side onto the right, ``"R->L"`` the opposite).  Hero
    defaults decide each target joint's own axis convention (the fitted DELTA is mirrored).  Returns #joints."""
    if fit_root is None:
        fit_root = find_fit_root(None, None)
        if fit_root is None:
            raise FitError("no fit skeleton in the scene")
    fit_root = _long(fit_root)
    joints = ordered_joints(fit_root)
    idx = _name_index(joints)
    dw = default_worlds(joints)
    src_side = "L" if side.upper().startswith("L") else "R"
    S = om.MMatrix([-1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])
    n = 0
    for j in joints:                                            # parent first
        nm = get_s2_name(j)
        toks = nm.split("_")
        if toks.count(src_side) != 1:
            continue
        other = _mirror_name(nm)
        dst = idx.get(other) if other else None
        if dst is None:
            continue
        w_src = _wm(j)
        delta = _quat(dw[j]).asMatrix().inverse() * _quat(w_src).asMatrix()     # world delta from the hero default
        delta_m = S * delta * S
        pos = _pos(w_src)
        new_pos = om.MVector(-pos.x, pos.y, pos.z)
        rot = _quat(dw[dst]).asMatrix() * delta_m
        tm = om.MTransformationMatrix(rot)
        tm.setTranslation(new_pos, om.MSpace.kTransform)
        nw = tm.asMatrix()
        _set_local_from_world(dst, nw, _parent_world(dst))
        n += 1
    return n


def toggle_fit_mode(enable=None, hero_group=None):
    """Joint x-ray in every viewport (so the fitted skeleton shows through the model); the hero reference
    skeleton/meshes are hidden while fitting.  ``enable=None`` toggles.  Returns the new state."""
    panels = cmds.getPanel(type="modelPanel") or []
    if enable is None:
        enable = not any(cmds.modelEditor(p, query=True, jointXray=True) for p in panels) if panels else True
    for p in panels:
        try:
            cmds.modelEditor(p, edit=True, jointXray=bool(enable), joints=True)
        except Exception:
            pass
    if hero_group and cmds.objExists(hero_group):
        try:
            cmds.setAttr(_long(hero_group) + ".visibility", 0 if enable else 1)
        except Exception:
            pass
    return bool(enable)


def fit_report(fit_root, bone_map=None, source_root=None, min_dist=1e-3):
    """Per joint distance (cm) hero default -> fitted world position.  Returns (rows, text) where rows are
    ``(hero name, distance, mapped)`` sorted by name; ``mapped`` only when ``bone_map`` + ``source_root`` given."""
    fit_root = _long(fit_root)
    joints = ordered_joints(fit_root)
    dw = default_worlds(joints)
    mapped = set()
    if bone_map is not None and source_root:
        bm = skin_tools.load_bone_map(bone_map) if isinstance(bone_map, str) else dict(bone_map)
        mapped = set(resolve_mapping(fit_root, source_root, bm))
    rows = []
    for j in joints:
        d = (_pos(_wm(j)) - _pos(dw[j])).length()
        rows.append((get_s2_name(j), d, j in mapped))
    rows.sort(key=lambda r: r[0])
    moved = [r for r in rows if r[1] > min_dist]
    lines = ["Fit report: %d joints, %d moved, %d mapped" % (len(rows), len(moved), len(mapped))]
    for nm, d, m in sorted(moved, key=lambda r: -r[1]):
        lines.append("  %-28s %7.2f cm%s" % (nm, d, "   (mapped)" if m else ""))
    return rows, "\n".join(lines)


# --------------------------------------------------------------------------- validation
def validate_fit_skeleton(fit_root, hero_group):
    """Errors (list of str) when the fit skeleton differs from the hero's: missing / renamed / extra /
    reparented bones or a different bone order (the exported DMX skeleton must equal the hero's)."""
    errs = []
    hero = ordered_joints(_root_joint_of_group(hero_group))
    fit = ordered_joints(fit_root)
    hnames = [get_s2_name(j) for j in hero]
    fnames = [get_s2_name(j) for j in fit]
    hs, fs = set(hnames), set(fnames)
    for n in hnames:
        if n not in fs:
            errs.append("Fit skeleton: hero bone '%s' is missing or renamed." % n)
    for n in fnames:
        if n not in hs:
            errs.append("Fit skeleton: bone '%s' does not exist in the hero (renamed or extra)." % n)
    if errs:
        return errs
    hpar = {get_s2_name(j): (get_s2_name(_parent_joint(j)) if _parent_joint(j) else None) for j in hero}
    for j in fit:
        p = _parent_joint(j)
        pn = get_s2_name(p) if p else None
        nm = get_s2_name(j)
        if hpar[nm] != pn:
            errs.append("Fit skeleton: '%s' is parented to '%s' but the hero parents it to '%s'." % (nm, pn, hpar[nm]))
    if not errs and hnames != fnames:
        errs.append("Fit skeleton: bone order differs from the hero's.")
    return errs


# --------------------------------------------------------------------------- binding
def _clean_copy(m, suffix="_retargeted"):
    """World-space, history-free duplicate of mesh transform ``m`` (the authored shape, unskinned)."""
    short = _short(m)
    dup = _long(cmds.duplicate(m, name=short + suffix)[0])
    for s in cmds.listRelatives(dup, shapes=True, fullPath=True) or []:
        if cmds.getAttr(s + ".intermediateObject"):
            cmds.delete(s)
    for a in ("tx", "ty", "tz", "rx", "ry", "rz", "sx", "sy", "sz"):
        try:
            cmds.setAttr("%s.%s" % (dup, a), lock=False)
        except Exception:
            pass
    if cmds.listRelatives(dup, parent=True):
        dup = _long(cmds.parent(dup, world=True)[0])
    cmds.makeIdentity(dup, apply=True, translate=True, rotate=True, scale=True, normal=0)
    cmds.delete(dup, constructionHistory=True)
    return _long(dup)


def _hero_donor_mesh(hero_group):
    best, bn = None, -1
    for s in cmds.listRelatives(hero_group, allDescendents=True, type="mesh", fullPath=True) or []:
        if cmds.getAttr(s + ".intermediateObject"):
            continue
        t = cmds.listRelatives(s, parent=True, fullPath=True)[0]
        nm = (_get_str(t, "s2_hero_mesh") or _short(t)).lower()
        if "weapon" in nm or not exporter.find_skin_cluster(t):
            continue
        n = cmds.polyEvaluate(t, vertex=True)
        if n > bn:
            best, bn = t, n
    return best


def transfer_weights_from_posed_hero(meshes, fit_root, hero_group, max_influences=4):
    """Pose the hero reference skeleton onto the fitted joints (the hero mesh deforms onto the model), then give
    every vertex of ``meshes`` the weights of the closest point of the posed hero body (blended over that
    face's vertices).  The hero pose is restored.  Returns ``{mesh: per_vertex [[(fit joint, w)]]}``."""
    donor = _hero_donor_mesh(hero_group)
    if not donor:
        raise FitError("The hero has no skinned body mesh to copy weights from.")
    hero_joints = ordered_joints(_root_joint_of_group(hero_group))
    fit_idx = _name_index(ordered_joints(fit_root))
    attrs = ("translate", "rotate", "jointOrient", "scale")
    saved = {j: {a: cmds.getAttr("%s.%s" % (j, a))[0] for a in attrs} for j in hero_joints}
    result = {}
    try:
        for hj in hero_joints:
            fj = fit_idx.get(get_s2_name(hj))
            if not fj:
                continue
            for a in attrs:
                cmds.setAttr("%s.%s" % (hj, a), *cmds.getAttr("%s.%s" % (fj, a))[0])
        sc = exporter.find_skin_cluster(donor)
        flat, n, infl, nv = skin_tools.read_weights(sc, donor)
        infl_fit = [fit_idx.get(get_s2_name(j)) for j in infl]
        sel = om.MSelectionList()
        sel.add(skin_tools._shape_of(donor))
        dfn = om.MFnMesh(sel.getDagPath(0))
        for m in meshes:
            sl = om.MSelectionList()
            sl.add(skin_tools._shape_of(m))
            mfn = om.MFnMesh(sl.getDagPath(0))
            pts = mfn.getPoints(om.MSpace.kWorld)
            per_vertex = []
            cache = {}
            for p in pts:
                cp, face = dfn.getClosestPoint(p, om.MSpace.kWorld)
                vids = cache.get(face)
                if vids is None:
                    vids = list(dfn.getPolygonVertices(face))
                    cache[face] = vids
                dpts = [dfn.getPoint(v, om.MSpace.kWorld) for v in vids]
                inv = [1.0 / (max((dp - cp).length(), 1e-6) ** 2) for dp in dpts]
                tot = sum(inv)
                acc = {}
                for v, wv in zip(vids, inv):
                    base = v * n
                    for c in range(n):
                        x = flat[base + c]
                        if x > 0.0 and infl_fit[c]:
                            acc[infl_fit[c]] = acc.get(infl_fit[c], 0.0) + x * wv / tot
                pr = skin_tools._prune_vertex(list(acc.items()), max_influences, 1e-3)
                if not pr and acc:
                    pr = [(max(acc.items(), key=lambda t: t[1])[0], 1.0)]
                per_vertex.append(pr)
            result[m] = per_vertex
    finally:
        for hj, vals in saved.items():
            for a, v in vals.items():
                cmds.setAttr("%s.%s" % (hj, a), *v)
    return result


_NON_DEFORM = re.compile(r"(_helper|_AIM|_TWIST|NOTWIST|IKTARGET|^attach|weapon|^prop_|^root_motion|scapulaAim|_end(_|$)|"
                         r"_tag|^jar|^muzzle|bracelet|backpack)", re.I)


def deform_joints(fit_root):
    """Fit joints that make sense as skin influences for an automatic bind (no helpers / props / end bones)."""
    return [j for j in ordered_joints(fit_root) if not _NON_DEFORM.search(get_s2_name(j))]


def _auto_bind(mesh, fit_root, max_influences=4):
    joints = deform_joints(fit_root)
    last = None
    for method in (3, 2, 0):                 # geodesic voxel -> heat map -> closest distance
        try:
            return cmds.skinCluster(joints, mesh, toSelectedBones=True, bindMethod=method, skinMethod=0,
                                    maximumInfluences=int(max_influences), obeyMaxInfluences=True,
                                    normalizeWeights=1, name=_short(mesh) + "_skinCluster")[0]
        except Exception as e:  # noqa: BLE001
            last = e
            old = exporter.find_skin_cluster(mesh)
            if old:
                cmds.skinCluster(old, edit=True, unbind=True)
    raise FitError("automatic bind failed: %s" % last)


def bind_to_fit(meshes, fit_root, method="retarget", bone_map="valvebiped_to_deadlock", hero_group=None,
                max_influences=4, copy=True):
    """Bind meshes to the fitted skeleton WITHOUT touching the authored shape.

    * ``"retarget"``: the artist's weights from the model's own skeleton, summed through ``bone_map``.  The fitted
      joints already sit where the source joints are, so the skin is simply rebuilt on a copy of the mesh
      (bind pose = fitted pose).  Meshes without a skin fall back to ``"hero_transfer"``.
    * ``"hero_transfer"``: the hero reference skeleton is posed to the fitted joints so the hero body deforms
      onto the model; its weights are copied by closest point.  The hero pose is restored.
    * ``"auto"``: Maya's geodesic-voxel / heat-map bind on the deform joints (for unweighted meshes).

    ``copy=True`` makes ``<mesh>_retargeted`` copies (the originals stay as the authored reference).  Max 4
    influences, normalized.  Returns dict(meshes, skins, method, fallbacks).
    """
    if method not in BIND_METHODS:
        raise FitError("unknown bind method %r (use one of %s)" % (method, ", ".join(BIND_METHODS)))
    fit_root = _long(fit_root)
    bm = skin_tools.load_bone_map(bone_map) if isinstance(bone_map, str) else dict(bone_map or {})
    trs = []
    for m in meshes:
        t = skin_tools._transform_of(m)
        if t not in trs:
            trs.append(t)
    out, skins, fallbacks = [], [], []
    used = {}
    transfer = []
    for m in trs:
        sc = exporter.find_skin_cluster(m)
        if method == "retarget" and sc:
            pv, _jm, fb = skin_tools.compute_retargeted_weights(sc, m, bm, fit_root, max_influences)
            fallbacks += list(fb)
            tgt = _clean_copy(m) if copy else m
            if not copy:
                skin_tools.remove_skin(m)
            skins.append(skin_tools.apply_vertex_weights(tgt, pv, max_influences))
            out.append(tgt)
        elif method == "auto":
            tgt = _clean_copy(m) if copy else m
            if exporter.find_skin_cluster(tgt):
                skin_tools.remove_skin(tgt)
            skins.append(_auto_bind(tgt, fit_root, max_influences))
            out.append(tgt)
        else:
            transfer.append(m)
    if transfer:
        hero_group = hero_group or hero_group_of(fit_root)
        if hero_group is None:
            raise FitError("hero_transfer needs the hero group (pass hero_group=...)")
        targets = [_clean_copy(m) if copy else m for m in transfer]
        pvs = transfer_weights_from_posed_hero(targets, fit_root, hero_group, max_influences)
        for tgt in targets:
            if exporter.find_skin_cluster(tgt):
                skin_tools.remove_skin(tgt)
            skins.append(skin_tools.apply_vertex_weights(tgt, pvs[tgt], max_influences))
            out.append(tgt)
    return {"meshes": out, "skins": skins, "method": method, "fallbacks": sorted(set(str(f) for f in fallbacks))}


def rebind_keep_weights(mesh, max_influences=4):
    """"Rebind (keep weights)": after joints were moved, rebuild the skin (bindPreMatrix / bind pose = the joints' CURRENT
    pose) keeping every weight.  The mesh returns to its authored shape.  Returns the new skinCluster."""
    m = skin_tools._transform_of(mesh)
    rec = skin_tools.capture_skin(m)
    skin_tools.remove_skin(m)
    return skin_tools.restore_skin(m, rec, max_influences)


def match_hero_proportions(meshes, fit_root):
    """Give the bound model the hero's bone lengths, so its parts stay joined in game.

    In Deadlock every joint lands where the hero's animation clips put it, so a joint fitted further from (or closer
    to) its parent than the hero's own joint pulls apart (or squashes) the parts around it.  This puts every fit joint
    back at the hero's distance from its parent (keeping the fitted orientations) and reshapes the meshes to match:
    each skinned part follows its joint and is stretched along its bone up to the next weighted joint, so neighbouring
    parts keep touching.  The fitted pose must be the bind pose (it is right after BIND / REB).  The skins are rebuilt
    with the same weights at the new joint positions.  Returns the number of joints that moved.
    """
    fit_root = _long(fit_root)
    skin_tools._unpark_helpers()
    joints = ordered_joints(fit_root)
    trs = []
    for m in meshes:
        t = skin_tools._transform_of(m)
        if t not in trs and exporter.find_skin_cluster(t):
            trs.append(t)
    if not trs:
        raise FitError("no skinned meshes to reshape: bind the model first")
    fw = {j: _wm(j) for j in joints}
    # target pose: the fitted orientations with the hero's local translations (what the game does at runtime)
    tw = {}
    for j in joints:
        t, _jo, _r = _default_values(j)
        jo = cmds.getAttr(j + ".jointOrient")[0]
        r = cmds.getAttr(j + ".rotate")[0]
        local = _local_matrix(t, jo, r)
        p = _parent_joint(j)
        tw[j] = local * (tw[p] if p in tw else _parent_world(j))

    recs = {m: skin_tools.capture_skin(m) for m in trs}
    weighted = set()
    for rec in recs.values():
        n = rec["n"]
        for c, j in enumerate(rec["influences"]):
            if any(rec["flat"][v * n + c] > 1e-4 for v in range(rec["nv"])):
                weighted.add(j)
    F = {j: _pos(fw[j]) for j in joints}
    seg = {}           # joint -> (inverse fit world, local end now, local end after)
    for j in joints:
        inv = fw[j].inverse()
        e = _pick_aim(j, weighted, F) if j in weighted else None
        if e is None:
            seg[j] = (inv, None, None)
            continue
        d = om.MVector(om.MPoint(F[e]) * inv)
        d2 = om.MVector(om.MPoint(_pos(tw[e])) * tw[j].inverse())
        seg[j] = (inv, d, d2) if d.length() > 1e-6 else (inv, None, None)

    # where a part starts it must stay on the part it hangs from: when the chain between them has unweighted joints
    # (a clavicle between the torso and a sleeve) or branches off (legs off the pelvis), the hero's joint can sit
    # elsewhere than where the parent part carries the fitted joint.  The part's start is shifted onto its parent
    # part, fading out towards its far end (so the far end still meets the next joint).
    shift = {}

    def _carry(j, p):
        inv, d, d2 = seg[j]
        l = om.MVector(p * inv)
        k = 0.0
        if d is not None:
            k = max(0.0, min(1.0, (l * d) / (d * d)))
            l += (d2 - d) * k
        return om.MVector(om.MPoint(l) * tw[j]) + shift.get(j, om.MVector()) * (1.0 - k)

    for j in joints:
        if j not in weighted:
            continue
        a = _parent_joint(j)
        while a is not None and a not in weighted:
            a = _parent_joint(a)
        if a is not None:
            shift[j] = _carry(a, om.MPoint(F[j])) - _pos(tw[j])

    new_points = {}
    for m, rec in recs.items():
        sel = om.MSelectionList()
        sel.add(skin_tools._shape_of(m))
        mfn = om.MFnMesh(sel.getDagPath(0))
        pts = mfn.getPoints(om.MSpace.kWorld)
        n = rec["n"]
        infl = rec["influences"]
        out = om.MPointArray()
        for v in range(rec["nv"]):
            p = pts[v]
            acc = om.MVector()
            tot = 0.0
            for c in range(n):
                w = rec["flat"][v * n + c]
                j = infl[c]
                if w <= 0.0 or j not in seg:
                    continue
                acc += _carry(j, p) * w
                tot += w
            out.append(om.MPoint(acc / tot) if tot > 0 else p)
        new_points[m] = out

    moved = 0
    for m in trs:
        skin_tools.remove_skin(m)
    for j in joints:
        t, _jo, _r = _default_values(j)
        if (om.MVector(*cmds.getAttr(j + ".translate")[0]) - om.MVector(*t)).length() > 1e-4:
            moved += 1
        cmds.setAttr(j + ".translate", *t)
    for m in trs:
        sel = om.MSelectionList()
        sel.add(skin_tools._shape_of(m))
        om.MFnMesh(sel.getDagPath(0)).setPoints(new_points[m], om.MSpace.kWorld)
        skin_tools.restore_skin(m, recs[m])
    return moved


def _grip_point(meshes, hand_pos):
    """Where a hand holds a stick-like prop: the point of its long axis (bounding box) nearest to ``hand_pos``."""
    bb = cmds.exactWorldBoundingBox(meshes)
    lo, hi = om.MVector(bb[0], bb[1], bb[2]), om.MVector(bb[3], bb[4], bb[5])
    c = (lo + hi) * 0.5
    ext = hi - lo
    axis = max(range(3), key=lambda i: ext[i])
    g = om.MVector(c)
    g[axis] = max(lo[axis], min(hi[axis], hand_pos[axis]))
    return g


def attach_as_weapon(meshes, fit_root, hand="hand_R", grip=None):
    """Make ``meshes`` (a staff, a sword ...) the hero's weapon: moved so the grip sits on the hero's ``weapon`` bone
    (where the hero's own weapon is held) and skinned 100% to it, so the game puts it in the hero's weapon hand.
    ``grip``: world position on the prop to hold it by (default: the point of its long axis nearest the fitted
    ``hand`` joint).  The hero's weapon mesh is then replaced by default at Build.  Returns the weapon joint."""
    fit_root = _long(fit_root)
    idx = _name_index(ordered_joints(fit_root))
    wj = idx.get("weapon")
    if not wj:
        raise FitError("this hero has no 'weapon' bone")
    trs = []
    for m in meshes:
        t = skin_tools._transform_of(m)
        if t not in trs:
            trs.append(t)
    if not trs:
        raise FitError("select the prop's meshes")
    for t in trs:
        if exporter.find_skin_cluster(t):
            skin_tools.remove_skin(t)
    if grip is None:
        hj = idx.get(hand)
        hp = _pos(_wm(hj)) if hj else om.MVector()
        grip = _grip_point(trs, hp)
    delta = _pos(_wm(wj)) - om.MVector(*grip)
    for t in trs:
        cmds.move(delta.x, delta.y, delta.z, t + ".vtx[*]", relative=True, worldSpace=True)
        nv = cmds.polyEvaluate(t, vertex=True)
        skin_tools.apply_vertex_weights(t, [[(wj, 1.0)]] * nv, 1)
    return wj


def add_all_influences(mesh, fit_root, lock_weight=True):
    """Add every fit joint as a (zero weight) influence so the artist can paint onto any bone."""
    m = skin_tools._transform_of(mesh)
    sc = exporter.find_skin_cluster(m)
    if not sc:
        raise FitError("%s has no skinCluster" % mesh)
    have = set(cmds.ls(cmds.skinCluster(sc, query=True, influence=True) or [], long=True))
    add = [j for j in ordered_joints(fit_root) if j not in have]
    if add:
        cmds.skinCluster(sc, edit=True, addInfluence=add, weight=0.0, lockWeights=False)
    return len(add)
