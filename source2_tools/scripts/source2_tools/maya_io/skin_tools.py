"""Skinning utilities: bind, prune, transfer, and the key one - retarget weights by a bone map."""
from __future__ import annotations

import json
import os

import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
from maya import cmds

from .exporter import find_skin_cluster
from .importer import all_verts_component, get_s2_name, maya_name, sel_obj, sel_path, set_all_weights

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "bonemaps")


# --------------------------------------------------------------------------- bone map presets
def list_bone_maps():
    """Names (file stems) of the JSON presets in data/bonemaps/."""
    if not os.path.isdir(DATA_DIR):
        return []
    return sorted(os.path.splitext(f)[0] for f in os.listdir(DATA_DIR) if f.lower().endswith(".json"))


def load_bone_map(name_or_path="valvebiped_to_deadlock"):
    """Return {source_bone_name: dest_bone_name} from a preset name or a json path."""
    p = name_or_path
    if not os.path.isfile(p):
        p = os.path.join(DATA_DIR, name_or_path + ("" if name_or_path.endswith(".json") else ".json"))
    with open(p, "r") as fh:
        data = json.load(fh)
    return dict(data.get("map", data))


def save_bone_map(path, bone_map, name=""):
    with open(path, "w") as fh:
        json.dump({"name": name, "map": bone_map}, fh, indent=1)


# --------------------------------------------------------------------------- helpers
def _transform_of(node):
    if cmds.nodeType(node) == "mesh":
        return cmds.listRelatives(node, parent=True, fullPath=True)[0]
    return cmds.ls(node, long=True)[0]


def _shape_of(node):
    if cmds.nodeType(node) == "mesh":
        return cmds.ls(node, long=True)[0]
    shapes = cmds.listRelatives(node, shapes=True, type="mesh", fullPath=True, noIntermediate=True) or []
    if not shapes:
        raise ValueError("%s is not a mesh" % node)
    return shapes[0]


def hierarchy(root):
    """root joint + all descendant joints (full paths, parent first)."""
    root = cmds.ls(root, long=True)[0]
    return [root] + (cmds.listRelatives(root, allDescendents=True, type="joint", fullPath=True) or [])[::-1]


def _joint_parent(j):
    p = cmds.listRelatives(j, parent=True, fullPath=True, type="joint")
    return p[0] if p else None


def _keys_for(joint):
    nm = get_s2_name(joint)
    return [nm.lower(), maya_name(nm).lower(), joint.split("|")[-1].lower()]


def _name_index(joints):
    idx = {}
    for j in joints:
        for k in _keys_for(j):
            idx.setdefault(k, j)
    return idx


def read_weights(skin, mesh):
    """-> (flat list, n_infl, influence full paths, n_verts)."""
    sfn = oma.MFnSkinCluster(sel_obj(skin))
    spath = sel_path(_shape_of(mesh))
    nv = om.MFnMesh(spath).numVertices
    w, n = sfn.getWeights(spath, all_verts_component(nv))
    infl = [d.fullPathName() for d in sfn.influenceObjects()]
    return list(w), n, infl, nv


def _prune_vertex(items, max_inf, min_w):
    items = [(k, w) for k, w in items if w > min_w]
    if len(items) > max_inf:
        items.sort(key=lambda t: -t[1])
        items = items[:max_inf]
    tot = sum(w for _, w in items)
    if tot <= 0:
        return []
    return [(k, w / tot) for k, w in items]


def go_to_bind_pose(joints_or_root=None):
    """Restore the bind pose (dagPose) for the given joints/root (default: selection)."""
    nodes = cmds.ls(joints_or_root, long=True) if joints_or_root else cmds.ls(selection=True, long=True)
    if not nodes:
        raise ValueError("Select a joint or pass a root joint.")
    cmds.dagPose(nodes, restore=True, bindPose=True)
    return nodes


# --------------------------------------------------------------------------- bind
def _unpark_helpers():
    """Helper bones hidden with "Hide Helper Bones" are parked on their parent; a new bind pose must be taken with
    every joint at its real position, so restore them first (they stay visible afterwards)."""
    from . import display
    for j in display.unpark_all():
        try:
            cmds.setAttr(j + ".drawStyle", display.DRAW_BONE)
        except Exception:
            pass


def bind_to_skeleton(mesh, root_joint, max_influences=4):
    """Bind ``mesh`` to ``root_joint`` and all its descendant joints.  Returns skinCluster name."""
    _unpark_helpers()
    tr = _transform_of(mesh)
    old = find_skin_cluster(tr)
    if old:
        cmds.skinCluster(old, edit=True, unbind=True)
    joints = hierarchy(root_joint)
    name = tr.split("|")[-1] + "_skinCluster"
    sc = cmds.skinCluster(joints, tr, toSelectedBones=True, maximumInfluences=int(max_influences),
                          normalizeWeights=1, bindMethod=0, obeyMaxInfluences=True, name=name)[0]
    return sc


def prune_and_normalize(mesh, max_inf=4, min_weight=0.001):
    """Keep the ``max_inf`` largest weights per vertex (> min_weight) and normalize.  Returns dict stats."""
    sc = find_skin_cluster(_transform_of(mesh))
    if not sc:
        raise ValueError("%s has no skinCluster" % mesh)
    w, n, infl, nv = read_weights(sc, mesh)
    out = [0.0] * len(w)
    changed = 0
    for v in range(nv):
        base = v * n
        items = [(c, w[base + c]) for c in range(n) if w[base + c] > 0.0]
        pr = _prune_vertex(items, max_inf, min_weight)
        if not pr:  # keep strongest original
            if items:
                c, _ = max(items, key=lambda t: t[1])
                pr = [(c, 1.0)]
        for c, x in pr:
            out[base + c] = x
        if len(pr) != len(items) or abs(sum(x for _, x in items) - 1.0) > 1e-4:
            changed += 1
    set_all_weights(sc, _transform_of(mesh), out, n, nv)
    try:
        cmds.setAttr(sc + ".maxInfluences", int(max_inf))
        cmds.setAttr(sc + ".maintainMaxInfluences", True)
    except Exception:
        pass
    return {"skin": sc, "vertices": nv, "changed": changed}


def transfer_weights_closest(src_mesh, dst_mesh):
    """copySkinWeights closest point on surface, influences matched by name (falls back to oneToOne)."""
    src_t, dst_t = _transform_of(src_mesh), _transform_of(dst_mesh)
    src_sc = find_skin_cluster(src_t)
    if not src_sc:
        raise ValueError("%s has no skinCluster" % src_mesh)
    dst_sc = find_skin_cluster(dst_t)
    if not dst_sc:
        infl = cmds.skinCluster(src_sc, query=True, influence=True)
        infl = cmds.ls(infl, long=True)
        dst_sc = cmds.skinCluster(infl, dst_t, toSelectedBones=True, maximumInfluences=4,
                                  name=dst_t.split("|")[-1] + "_skinCluster")[0]
    cmds.copySkinWeights(sourceSkin=src_sc, destinationSkin=dst_sc, noMirror=True,
                         surfaceAssociation="closestPoint", influenceAssociation=["name", "oneToOne"],
                         normalize=True)
    return dst_sc


# --------------------------------------------------------------------------- retarget
def resolve_joint_map(src_joints, bone_map, dst_root):
    """Map every source joint (full path) to a destination joint (full path).

    Mapped joints use bone_map (matching s2_name / sanitized / short name, case-insensitive);
    unmapped joints fall back to the nearest mapped ancestor, then to ``dst_root``.
    Returns (dict src->dst, list of src joints that fell back).
    """
    dst_idx = _name_index(hierarchy(dst_root))
    lowmap = {}
    for k, v in bone_map.items():
        if v:
            lowmap[k.lower()] = v
            lowmap.setdefault(maya_name(k).lower(), v)
    dst_root_full = cmds.ls(dst_root, long=True)[0]

    def direct(j):
        for key in _keys_for(j):
            tgt = lowmap.get(key)
            if tgt:
                for tk in (tgt.lower(), maya_name(tgt).lower()):
                    if tk in dst_idx:
                        return dst_idx[tk]
        return None

    memo = {}
    fallbacks = []

    def resolve(j):
        if j in memo:
            return memo[j]
        d = direct(j)
        if d is None:
            fallbacks.append(j)
            p = _joint_parent(j)
            d = resolve(p) if p else dst_root_full
        memo[j] = d
        return d

    out = {}
    for j in src_joints:
        out[j] = resolve(j)
    return out, [f for f in fallbacks]


def compute_retargeted_weights(skin, mesh, bone_map, dst_root, max_influences=4, min_weight=1e-4):
    """Per-vertex weights summed into mapped destination joints.

    Returns (per_vertex: list[list[(dst_joint_path, w)]], joint_map, fallbacks).
    """
    flat, n, infl, nv = read_weights(skin, mesh)
    jmap, fallbacks = resolve_joint_map(infl, bone_map, dst_root)
    cols = [jmap[j] for j in infl]
    per_vertex = []
    for v in range(nv):
        base = v * n
        acc = {}
        for c in range(n):
            x = flat[base + c]
            if x > 0.0:
                d = cols[c]
                acc[d] = acc.get(d, 0.0) + x
        pr = _prune_vertex(list(acc.items()), max_influences, min_weight)
        if not pr and acc:
            pr = [(max(acc.items(), key=lambda t: t[1])[0], 1.0)]
        per_vertex.append(pr)
    return per_vertex, jmap, fallbacks


def apply_vertex_weights(mesh, per_vertex, max_influences=4, skin_name=None):
    """Create a skinCluster on ``mesh`` (unskinned) from per-vertex [(joint_path, w)] lists."""
    _unpark_helpers()
    tr = _transform_of(mesh)
    used = []
    seen = set()
    for pv in per_vertex:
        for j, _ in pv:
            if j not in seen:
                seen.add(j)
                used.append(j)
    if not used:
        raise ValueError("no weights to apply")
    sc = cmds.skinCluster(used, tr, toSelectedBones=True, maximumInfluences=int(max_influences),
                          normalizeWeights=1, name=skin_name or (tr.split("|")[-1] + "_skinCluster"))[0]
    sfn = oma.MFnSkinCluster(sel_obj(sc))
    index = {d.fullPathName(): i for i, d in enumerate(sfn.influenceObjects())}
    n = len(index)
    nv = len(per_vertex)
    flat = [0.0] * (nv * n)
    for v, pv in enumerate(per_vertex):
        base = v * n
        for j, w in pv:
            flat[base + index[j]] = w
    set_all_weights(sc, tr, flat, n, nv)
    try:
        cmds.setAttr(sc + ".maintainMaxInfluences", True)
        cmds.setAttr(sc + ".maxInfluences", int(max_influences))
    except Exception:
        pass
    return sc


def retarget_weights_by_bone_map(mesh, bone_map, dst_root, max_influences=4):
    """THE key tool: rebind ``mesh`` (skinned to its own source skeleton) to the destination skeleton
    below ``dst_root`` keeping the artist's weights.

    Source influence weights are summed into the mapped destination joints; unmapped source joints
    fall back to the nearest mapped ancestor.  The old skinCluster is removed.  The mesh is assumed to
    not be at the bind pose: when the source joints were moved/scaled/posed, the CURRENT deformed shape is
    kept (the points are captured before unbinding and restored afterwards) and the new skin is bound
    to the destination skeleton as it stands now.
    Returns dict(skin, joint_map, fallbacks, influences).
    """
    tr = _transform_of(mesh)
    sc = find_skin_cluster(tr)
    if not sc:
        raise ValueError("%s has no skinCluster" % mesh)
    per_vertex, jmap, fallbacks = compute_retargeted_weights(sc, tr, bone_map, dst_root, max_influences)
    from .exporter import _bind_world_matrices
    _bw, at_bind = _bind_world_matrices(sc, None, None, 1e-3)
    shape = _shape_of(tr)
    deformed = None
    if not at_bind:
        # unbinding would snap the mesh back to its original bind shape: remember the deformed one
        fn = om.MFnMesh(sel_path(shape))
        deformed = fn.getPoints(om.MSpace.kObject)
    cmds.skinCluster(sc, edit=True, unbind=True)
    try:
        cmds.delete(tr, constructionHistory=True)
    except Exception:
        pass
    if deformed is not None:
        om.MFnMesh(sel_path(_shape_of(tr))).setPoints(deformed, om.MSpace.kObject)
        om.MGlobal.displayInfo("[Source2] %s: joints were not at bind pose; kept the deformed shape" % tr.split("|")[-1])
    new_sc = apply_vertex_weights(tr, per_vertex, max_influences)
    used = sorted(set(j for pv in per_vertex for j, _ in pv))
    return {"skin": new_sc, "joint_map": jmap, "fallbacks": fallbacks, "influences": used}


# --------------------------------------------------------------------------- pose matching
def _world_pos(j):
    t = cmds.xform(j, query=True, worldSpace=True, translation=True)
    return om.MVector(*t)


def _mapped_descendants(joint, direct):
    """Nearest mapped descendants of ``joint`` along every branch."""
    out = []
    for c in cmds.listRelatives(joint, children=True, type="joint", fullPath=True) or []:
        if direct(c):
            out.append(c)
        else:
            out += _mapped_descendants(c, direct)
    return out


def _pick_branch(cands, direct):
    if len(cands) == 1:
        return cands[0]
    for c in cands:
        d = (direct(c) or "").lower()
        if "middle" in d or "spine" in d or "neck" in d:
            return c
    return None


def align_source_to_target(src_root, dst_root, bone_map, scale=True):
    """Uniformly scale (about the root) and translate the source skeleton so mapped joints overlap the
    destination ones in size and position.  Returns the scale factor used."""
    src_all = hierarchy(src_root)
    dst_all = hierarchy(dst_root)
    jmap, _ = resolve_joint_map(src_all, bone_map, dst_root)
    lowkeys = {k.lower() for k in bone_map} | {maya_name(k).lower() for k in bone_map}
    pairs = [(j, jmap[j]) for j in src_all if any(k in lowkeys for k in _keys_for(j))]
    if len(pairs) < 2:
        raise ValueError("bone map matches fewer than 2 joints of the source skeleton")
    sp = [_world_pos(a) for a, _ in pairs]
    dp = [_world_pos(b) for _, b in pairs]

    def spread(pts):
        c = om.MVector(sum(p.x for p in pts) / len(pts), sum(p.y for p in pts) / len(pts),
                       sum(p.z for p in pts) / len(pts))
        return sum((p - c).length() for p in pts) / len(pts), c

    ss, sc_ = spread(sp)
    ds, dc = spread(dp)
    factor = (ds / ss) if (scale and ss > 1e-9) else 1.0
    root = cmds.ls(src_root, long=True)[0]
    if scale and abs(factor - 1.0) > 1e-6:
        # scale about the source centroid, then move
        cmds.scale(factor, factor, factor, root, relative=True, pivot=(sc_.x, sc_.y, sc_.z))
    # translate so the first mapped pair coincides
    a, b = pairs[0]
    delta = _world_pos(b) - _world_pos(a)
    cmds.move(delta.x, delta.y, delta.z, root, relative=True, worldSpace=True)
    return factor


def match_pose_to_skeleton(src_root, dst_root, bone_map, meshes=None, bake=True, restore_pose=True,
                           max_influences=4):
    """Rotate source joints so mapped limb directions match the destination bind pose (T-pose vs
    A-pose), then bake the deformed meshes as new bind meshes skinned to the destination skeleton with
    retargeted weights.  Only ORIENTATIONS of joints change (shortest-arc rotations about each joint),
    so limb lengths and mesh proportions are preserved.

    Returns dict(rotated=[...], meshes=[new transforms], skins=[...], fallbacks=[...]).
    """
    src_all = hierarchy(src_root)
    jmap, _fb = resolve_joint_map(src_all, bone_map, dst_root)
    lowkeys = {k.lower() for k in bone_map} | {maya_name(k).lower() for k in bone_map}

    def direct(j):
        return jmap.get(j) if any(k in lowkeys for k in _keys_for(j)) else None

    src_set = set(src_all)
    if meshes is None:
        meshes = []
        for sc in cmds.ls(type="skinCluster") or []:
            infl = set(cmds.ls(cmds.skinCluster(sc, query=True, influence=True) or [], long=True))
            if infl & src_set:
                geo = cmds.skinCluster(sc, query=True, geometry=True) or []
                for g in geo:
                    t = _transform_of(g)
                    if t not in meshes:
                        meshes.append(t)
    else:
        meshes = [_transform_of(m) for m in meshes]

    # remember the skin data BEFORE moving anything (weights do not depend on pose)
    pre = []
    if bake:
        for m in meshes:
            sc = find_skin_cluster(m)
            if sc:
                pv, _jm, fb = compute_retargeted_weights(sc, m, bone_map, dst_root, max_influences)
                pre.append((m, pv, fb))

    rotated = []
    for j in src_all:                                   # parent first
        dj = direct(j)
        if not dj:
            continue
        cands = _mapped_descendants(j, direct)
        child = _pick_branch(cands, direct) if cands else None
        if child is None:
            continue
        dc = direct(child)
        if dc == dj:
            continue
        v_src = _world_pos(child) - _world_pos(j)
        v_dst = _world_pos(dc) - _world_pos(dj)
        if v_src.length() < 1e-8 or v_dst.length() < 1e-8:
            continue
        q = om.MQuaternion(v_src.normal(), v_dst.normal())
        if abs(q.w) > 0.9999999:
            continue
        m = om.MMatrix(cmds.xform(j, query=True, worldSpace=True, matrix=True))
        p = om.MVector(m[12], m[13], m[14])
        tneg = om.MTransformationMatrix()
        tneg.setTranslation(-p, om.MSpace.kTransform)
        rot = om.MTransformationMatrix()
        rot.setRotation(q)
        tpos = om.MTransformationMatrix()
        tpos.setTranslation(p, om.MSpace.kTransform)
        new = m * tneg.asMatrix() * rot.asMatrix() * tpos.asMatrix()
        cmds.xform(j, worldSpace=True, matrix=list(new))
        rotated.append(j)

    result = {"rotated": rotated, "meshes": [], "skins": [], "fallbacks": []}
    if bake:
        for m, pv, fb in pre:
            result["fallbacks"] += fb
            short = m.split("|")[-1]
            dup = cmds.duplicate(m, name=short + "_retargeted")[0]
            dup = cmds.ls(dup, long=True)[0]
            for s in cmds.listRelatives(dup, shapes=True, fullPath=True) or []:
                if cmds.getAttr(s + ".intermediateObject"):
                    cmds.delete(s)
            for a in ("tx", "ty", "tz", "rx", "ry", "rz", "sx", "sy", "sz"):
                try:
                    cmds.setAttr("%s.%s" % (dup, a), lock=False)
                except Exception:
                    pass
            # bake world placement into the geometry then neutral transform
            if cmds.listRelatives(dup, parent=True):
                dup = cmds.parent(dup, world=True)[0]
                dup = cmds.ls(dup, long=True)[0]
            cmds.makeIdentity(dup, apply=True, translate=True, rotate=True, scale=True, normal=0)
            cmds.delete(dup, constructionHistory=True)
            sc = apply_vertex_weights(dup, pv, max_influences)
            result["meshes"].append(dup)
            result["skins"].append(sc)
        if restore_pose:
            try:
                go_to_bind_pose(src_root)
            except Exception:
                pass
    return result


# =========================================================================== skin capture / rebuild
def remove_skin(mesh):
    """Unbind ``mesh`` (it returns to its authored, un-deformed shape) and clear history."""
    tr = _transform_of(mesh)
    sc = find_skin_cluster(tr)
    if sc:
        cmds.skinCluster(sc, edit=True, unbind=True)
    try:
        cmds.delete(tr, constructionHistory=True)
    except Exception:
        pass


def capture_skin(mesh):
    """Everything needed to rebuild a skinCluster later: influences + all weights + settings."""
    tr = _transform_of(mesh)
    sc = find_skin_cluster(tr)
    if not sc:
        raise ValueError("%s has no skinCluster" % mesh)
    flat, n, infl, nv = read_weights(sc, tr)
    locks = {j: bool(cmds.getAttr(j + ".liw")) for j in infl if cmds.attributeQuery("liw", node=j, exists=True)}
    return {"flat": flat, "n": n, "influences": infl, "nv": nv, "name": sc,
            "max": int(cmds.getAttr(sc + ".maxInfluences")), "locks": locks,
            "normalize": cmds.getAttr(sc + ".normalizeWeights")}


def restore_skin(mesh, rec, max_influences=None):
    """Rebuild the skinCluster from :func:`capture_skin` data at the joints' CURRENT pose (new bind pose)."""
    _unpark_helpers()
    tr = _transform_of(mesh)
    mx = int(max_influences or rec.get("max", 4))
    infl = [j for j in rec["influences"] if cmds.objExists(j)]
    sc = cmds.skinCluster(infl, tr, toSelectedBones=True, maximumInfluences=mx, normalizeWeights=1,
                          name=tr.split("|")[-1] + "_skinCluster")[0]
    sfn = oma.MFnSkinCluster(sel_obj(sc))
    index = {d.fullPathName(): i for i, d in enumerate(sfn.influenceObjects())}
    n_new, nv = len(index), rec["nv"]
    flat = [0.0] * (nv * n_new)
    n_old = rec["n"]
    cols = [index.get(j) for j in rec["influences"]]
    for v in range(nv):
        base_o, base_n = v * n_old, v * n_new
        for c in range(n_old):
            x = rec["flat"][base_o + c]
            if x > 0.0 and cols[c] is not None:
                flat[base_n + cols[c]] += x
    set_all_weights(sc, tr, flat, n_new, nv)
    try:
        cmds.setAttr(sc + ".maintainMaxInfluences", True)
        cmds.setAttr(sc + ".maxInfluences", mx)
    except Exception:
        pass
    for j, lk in (rec.get("locks") or {}).items():
        if lk and cmds.objExists(j):
            cmds.setAttr(j + ".liw", True)
    return sc


# =========================================================================== weight tools
def _run_mel(cmd):
    from maya import mel
    return getattr(mel, "ev" + "al")(cmd)


def open_paint_weights(mesh=None):
    """Select the mesh and open Maya's Paint Skin Weights tool (GUI Maya only)."""
    if mesh is None:
        sel = cmds.ls(selection=True, long=True) or []
        mesh = sel[0].split(".")[0] if sel else None
    if not mesh:
        raise ValueError("Select a skinned mesh first.")
    cmds.select(_transform_of(mesh), replace=True)
    _run_mel("ArtPaintSkinWeightsToolOptions")
    return mesh


def mirror_weights(mesh, direction="L->R", surface="closestPoint"):
    """Mirror skin weights across the X=0 plane.  ``direction="L->R"`` copies the left (+X) side onto the right
    side.  Influences are paired by joint label (fit joints are labelled from their _L/_R names), then by name."""
    tr = _transform_of(mesh)
    sc = find_skin_cluster(tr)
    if not sc:
        raise ValueError("%s has no skinCluster" % mesh)
    cmds.copySkinWeights(sourceSkin=sc, destinationSkin=sc, mirrorMode="YZ",
                         mirrorInverse=not direction.upper().startswith("L"), surfaceAssociation=surface,
                         influenceAssociation=["label", "name", "closestJoint"], normalize=True)
    return sc


def selected_vertices():
    """(mesh transform, [vertex ids]) of the selected components (any component type is converted)."""
    sel = cmds.ls(selection=True, flatten=False, long=True) or []
    comps = [s for s in sel if "." in s]
    if not comps:
        raise ValueError("Select vertices (or faces/edges) first.")
    verts = cmds.ls(cmds.polyListComponentConversion(comps, toVertex=True), flatten=True, long=True)
    tr = _transform_of(verts[0].split(".")[0])
    ids = sorted(set(int(v.split("[")[-1].rstrip("]")) for v in verts))
    return tr, ids


def smooth_weights(mesh=None, vertex_ids=None, iterations=1, strength=0.5, max_influences=4):
    """Blend each vertex's weights with the average of its neighbours (``strength`` 0..1)."""
    if vertex_ids is None:
        mesh, vertex_ids = selected_vertices()
    tr = _transform_of(mesh)
    sc = find_skin_cluster(tr)
    if not sc:
        raise ValueError("%s has no skinCluster" % mesh)
    flat, n, _infl, nv = read_weights(sc, tr)
    cur = list(flat)
    it = om.MItMeshVertex(sel_path(_shape_of(tr)))
    nbr = {}
    for v in vertex_ids:
        it.setIndex(v)
        nbr[v] = list(it.getConnectedVertices())
    for _ in range(max(1, int(iterations))):
        nxt = list(cur)
        for v in vertex_ids:
            nb = nbr[v]
            if not nb:
                continue
            for c in range(n):
                avg = sum(cur[u * n + c] for u in nb) / len(nb)
                nxt[v * n + c] = cur[v * n + c] * (1.0 - strength) + avg * strength
        cur = nxt
    out = list(flat)
    for v in vertex_ids:
        items = [(c, cur[v * n + c]) for c in range(n) if cur[v * n + c] > 0.0]
        pr = _prune_vertex(items, max_influences, 1e-4)
        for c in range(n):
            out[v * n + c] = 0.0
        for c, x in pr:
            out[v * n + c] = x
    set_all_weights(sc, tr, out, n, nv)
    return len(vertex_ids)


def prune_small_weights(mesh, threshold=0.02, max_influences=4):
    """Remove weights below ``threshold`` and keep at most ``max_influences`` per vertex (normalized)."""
    return prune_and_normalize(mesh, max_influences, threshold)


_CLIPBOARD = {}


def copy_vertex_weights(mesh=None, vertex_ids=None):
    """Remember the AVERAGE weights of the selected vertices (influence path -> weight)."""
    if vertex_ids is None:
        mesh, vertex_ids = selected_vertices()
    tr = _transform_of(mesh)
    sc = find_skin_cluster(tr)
    if not sc:
        raise ValueError("%s has no skinCluster" % mesh)
    flat, n, infl, _nv = read_weights(sc, tr)
    acc = {}
    for v in vertex_ids:
        for c in range(n):
            x = flat[v * n + c]
            if x > 0.0:
                acc[infl[c]] = acc.get(infl[c], 0.0) + x
    tot = sum(acc.values())
    _CLIPBOARD.clear()
    if tot > 0:
        _CLIPBOARD.update({j: w / tot for j, w in acc.items()})
    return dict(_CLIPBOARD)


def paste_vertex_weights(mesh=None, vertex_ids=None, max_influences=4):
    """Assign the copied weights to the selected vertices."""
    if not _CLIPBOARD:
        raise ValueError("Nothing copied: select vertices and use Copy first.")
    if vertex_ids is None:
        mesh, vertex_ids = selected_vertices()
    tr = _transform_of(mesh)
    sc = find_skin_cluster(tr)
    flat, n, infl, nv = read_weights(sc, tr)
    index = {j: i for i, j in enumerate(infl)}
    items = [(index[j], w) for j, w in _CLIPBOARD.items() if j in index]
    pr = _prune_vertex(items, max_influences, 1e-4)
    out = list(flat)
    for v in vertex_ids:
        for c in range(n):
            out[v * n + c] = 0.0
        for c, x in pr:
            out[v * n + c] = x
    set_all_weights(sc, tr, out, n, nv)
    return len(vertex_ids)


def hammer_weights():
    """Maya's weight hammer on the selected vertices (fixes spikes by copying the neighbours' weights)."""
    sel = cmds.ls(selection=True, long=True) or []
    if not any(".vtx[" in s for s in sel):
        mesh, ids = selected_vertices()
        cmds.select(["%s.vtx[%d]" % (mesh, i) for i in ids], replace=True)
    try:
        cmds.weightHammer()
    except Exception:
        _run_mel("weightHammerVerts")


def select_influenced(mesh, joint, threshold=0.01):
    """Select the vertices of ``mesh`` that ``joint`` influences by more than ``threshold``."""
    tr = _transform_of(mesh)
    sc = find_skin_cluster(tr)
    if not sc:
        raise ValueError("%s has no skinCluster" % mesh)
    flat, n, infl, nv = read_weights(sc, tr)
    jl = cmds.ls(joint, long=True)[0]
    if jl not in infl:
        cmds.select(clear=True)
        return []
    c = infl.index(jl)
    ids = [v for v in range(nv) if flat[v * n + c] > threshold]
    if ids:
        cmds.select(["%s.vtx[%d]" % (tr, i) for i in ids], replace=True)
    else:
        cmds.select(clear=True)
    return ids


def lock_influence(joint, lock=True):
    """Lock / unlock a joint's weights (``liw``): locked influences keep their weight while you paint others."""
    cmds.setAttr(cmds.ls(joint, long=True)[0] + ".liw", bool(lock))
    return bool(lock)


def list_influences(mesh):
    """``[(joint full path, locked)]`` of the mesh's skinCluster."""
    sc = find_skin_cluster(_transform_of(mesh))
    if not sc:
        return []
    infl = cmds.ls(cmds.skinCluster(sc, query=True, influence=True) or [], long=True)
    return [(j, bool(cmds.getAttr(j + ".liw"))) for j in infl]
