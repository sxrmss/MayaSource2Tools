"""Scene -> Maya: joints, meshes, materials, skinCluster.  Uses API 2.0 for speed."""
from __future__ import annotations

import os
import re
import time

import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
from maya import cmds

from . import convert, parse_options

DEFAULT_OPTIONS = {
    "skeleton": True,          # create joints
    "meshes": True,            # create meshes
    "skin": True,              # bind meshes to joints
    "merge": False,            # reuse already-existing joints matched by s2_name/name
    "merge_root": "",          # with merge: only look for joints under this root joint (else the whole scene)
    "group": True,             # group everything under a transform named after the model
    "name": "",                # group name (default: from scene.source_path)
    "lock_normals": True,      # keep imported custom normals (False -> unlock)
    "textures": True,          # file nodes for Material.textures["color"]
    "normal_maps": False,
    "shader": "lambert",       # or "standardSurface"
    "max_influences": 4,
    "bind_all_joints": False,  # bind to every joint, not just the used influences
    "verbose": False,
}

_ILLEGAL = re.compile(r"[^A-Za-z0-9_]")


def maya_name(name, default="node"):
    """Make a legal Maya node name (dots, spaces, ':' ... -> '_')."""
    n = _ILLEGAL.sub("_", name or "")
    if not n:
        n = default
    if n[0].isdigit():
        n = "_" + n
    return n


def _log(opts, msg):
    if opts.get("verbose"):
        om.MGlobal.displayInfo("[Source2] " + msg)


def sel_obj(name):
    sl = om.MSelectionList()
    sl.add(name)
    return sl.getDependNode(0)


def sel_path(name):
    sl = om.MSelectionList()
    sl.add(name)
    return sl.getDagPath(0)


def _set_str_attr(node, attr, value):
    if not cmds.attributeQuery(attr, node=node, exists=True):
        cmds.addAttr(node, longName=attr, dataType="string")
    cmds.setAttr("%s.%s" % (node, attr), value, type="string")


def get_s2_name(joint):
    """Original (Source) bone name of a joint.

    The ``s2_name`` attribute is only trusted while it still matches the node's current short name
    (``s2_name_node``, recorded at import, equals the short name; legacy scenes: ``maya_name(s2_name)``
    equals it); a duplicated or renamed joint keeps a stale attribute, so then the current node name wins.
    """
    short = joint.split("|")[-1].split(":")[-1]
    try:
        if cmds.attributeQuery("s2_name", node=joint, exists=True):
            v = cmds.getAttr(joint + ".s2_name")
            if v and cmds.attributeQuery("s2_name_node", node=joint, exists=True):
                if cmds.getAttr(joint + ".s2_name_node") == short:
                    return v
            elif v and maya_name(v, "joint") == short:
                return v
    except Exception:
        pass
    return short


# --------------------------------------------------------------------------- joints
def existing_joint_index(root=None):
    """lower-case name (s2_name, sanitized s2_name, short name) -> joint full path.

    ``root``: restrict the lookup to this joint and its descendants (so a merge never binds to the joints of
    another skeleton in the scene).
    """
    idx = {}
    if root:
        root = cmds.ls(root, long=True)[0]
        joints = [root] + (cmds.listRelatives(root, allDescendents=True, type="joint", fullPath=True) or [])[::-1]
    else:
        joints = cmds.ls(type="joint", long=True) or []
    for j in joints:
        nm = get_s2_name(j)
        idx.setdefault(nm.lower(), j)
        idx.setdefault(maya_name(nm).lower(), j)
        idx.setdefault(j.split("|")[-1].lower(), j)
    return idx


_JO = ("jointOrientX", "jointOrientY", "jointOrientZ")


def new_joint(parent, name, translate, orient):
    """Create a joint under ``parent`` (MObject, kNullObj = world) with local ``translate`` (MVector) and
    ``orient`` (MQuaternion) as its jointOrient.  Returns the MObject.

    Uses plain DAG / plug calls: ``maya.api.OpenMayaAnim.MFnIkJoint`` only exists in newer Maya releases."""
    mod = om.MDagModifier()
    obj = mod.createNode("joint", parent)
    mod.doIt()
    fn = om.MFnTransform(obj)
    fn.setName(name)
    fn.setTranslation(translate, om.MSpace.kTransform)
    e = orient.asEulerRotation()          # jointOrient is always XYZ order
    for attr, v in zip(_JO, (e.x, e.y, e.z)):
        fn.findPlug(attr, False).setMAngle(om.MAngle(v))
    return obj


def joint_orient(node):
    """jointOrient of a joint (MObject / MDagPath / name) as an MQuaternion."""
    if isinstance(node, str):
        node = sel_obj(node)
    fn = om.MFnDependencyNode(node.node() if isinstance(node, om.MDagPath) else node)
    x, y, z = (fn.findPlug(a, False).asMAngle().asRadians() for a in _JO)
    return om.MEulerRotation(x, y, z, om.MEulerRotation.kXYZ).asQuaternion()


def create_joints(skeleton, parent_obj=None, merge=False, merge_root=None):
    """Create joints for ``skeleton`` (scene.Skeleton).  Returns list of full dag path strings
    (index == bone index)."""
    n = len(skeleton.bones)
    paths = [None] * n
    objs = [None] * n
    new_idx = []
    existing = existing_joint_index(merge_root) if merge else {}
    root_parent = parent_obj if parent_obj is not None else om.MObject.kNullObj
    for i, b in enumerate(skeleton.bones):
        if merge:
            hit = existing.get(b.name.lower()) or existing.get(maya_name(b.name).lower())
            if hit:
                paths[i] = hit
                objs[i] = sel_obj(hit)
                continue
        par = root_parent if b.parent < 0 else (objs[b.parent] or root_parent)
        jobj = new_joint(par, maya_name(b.name, "joint"), om.MVector(*convert.pos_to_maya(b.position)),
                         om.MQuaternion(*convert.quat_to_maya(b.rotation)).normal())
        objs[i] = jobj
        paths[i] = om.MDagPath.getAPathTo(jobj).fullPathName()
        new_idx.append(i)
    for i in new_idx:
        _set_str_attr(paths[i], "s2_name", skeleton.bones[i].name)
        # node name at creation: lets get_s2_name tell a stale copy (duplicate/rename) from a name Maya made unique
        _set_str_attr(paths[i], "s2_name_node", paths[i].split("|")[-1])
    return paths


# --------------------------------------------------------------------------- materials
_P2D_CONNECT = [
    "coverage", "translateFrame", "rotateFrame", "mirrorU", "mirrorV", "stagger", "wrapU", "wrapV",
    "repeatUV", "offset", "rotateUV", "noiseUV", "vertexUvOne", "vertexUvTwo", "vertexUvThree",
    "vertexCameraOne",
]


def _make_file_node(path, raw=False):
    f = cmds.shadingNode("file", asTexture=True, isColorManaged=True)
    p2d = cmds.shadingNode("place2dTexture", asUtility=True)
    for a in _P2D_CONNECT:
        cmds.connectAttr("%s.%s" % (p2d, a), "%s.%s" % (f, a), force=True)
    cmds.connectAttr(p2d + ".outUV", f + ".uvCoord", force=True)
    cmds.connectAttr(p2d + ".outUvFilterSize", f + ".uvFilterSize", force=True)
    cmds.setAttr(f + ".fileTextureName", path.replace("\\", "/"), type="string")
    if raw:
        try:
            cmds.setAttr(f + ".colorSpace", "Raw", type="string")
        except Exception:
            pass
    return f


def create_material(mat, opts, taken_names=()):
    """Create shader + shading group for scene.Material.  Returns shading group name.

    A shader whose name equals an existing node (e.g. a joint) would be renamed by Maya, so such
    materials get a ``_mat`` suffix; the original is kept in ``s2_material_name``/``s2_material_path``.
    """
    base = maya_name(mat.name, "material")
    shader_name = base
    if base in taken_names or cmds.objExists(base):
        shader_name = base + "_mat"
    kind = opts.get("shader", "lambert")
    shader = cmds.shadingNode(kind, asShader=True, name=shader_name)
    sg_name = base + "_SG"
    if cmds.objExists(sg_name):
        sg_name = shader + "_SG"
    sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=sg_name)
    cmds.connectAttr(shader + ".outColor", sg + ".surfaceShader", force=True)
    _set_str_attr(shader, "s2_material_path", mat.path or mat.name)
    _set_str_attr(shader, "s2_material_name", mat.name)
    tex = getattr(mat, "textures", None) or {}
    if opts.get("textures", True):
        color = tex.get("color")
        if color and os.path.isfile(color):
            try:
                f = _make_file_node(color)
                cmds.connectAttr(f + ".outColor",
                                 shader + (".baseColor" if kind == "standardSurface" else ".color"), force=True)
            except Exception as e:
                om.MGlobal.displayWarning("texture hookup failed for %s: %s" % (mat.name, e))
        normal = tex.get("normal")
        if opts.get("normal_maps") and normal and os.path.isfile(normal):
            try:
                f = _make_file_node(normal, raw=True)
                bump = cmds.shadingNode("bump2d", asUtility=True)
                cmds.setAttr(bump + ".bumpInterp", 1)
                cmds.connectAttr(f + ".outAlpha", bump + ".bumpValue", force=True)
                cmds.connectAttr(bump + ".outNormal", shader + ".normalCamera", force=True)
            except Exception as e:
                om.MGlobal.displayWarning("normal map hookup failed for %s: %s" % (mat.name, e))
    return sg


# --------------------------------------------------------------------------- mesh
def _dedup_uvs(uvs):
    cache = {}
    us, vs, ids = [], [], []
    for uv in uvs:
        key = (round(uv[0], 6), round(uv[1], 6))
        i = cache.get(key)
        if i is None:
            i = len(us)
            cache[key] = i
            us.append(float(uv[0]))
            vs.append(float(uv[1]))
        ids.append(i)
    return us, vs, ids


def create_mesh(mesh, parent_obj=None, opts=None):
    """Create one Maya mesh from scene.Mesh.  Returns (transform_path, shape_path)."""
    opts = opts or {}
    pts = om.MPointArray([om.MPoint(*p) for p in convert.positions_to_maya(mesh.positions)])
    counts = om.MIntArray([len(f) for f in mesh.faces])
    conn = om.MIntArray([v for f in mesh.faces for v in f])
    tfn = om.MFnTransform()
    tobj = tfn.create(parent_obj if parent_obj is not None else om.MObject.kNullObj)
    tfn.setName(maya_name(mesh.name, "mesh"))
    mfn = om.MFnMesh()
    sobj = mfn.create(pts, counts, conn, parent=tobj)
    om.MFnDagNode(sobj).setName(tfn.name() + "Shape")
    spath = om.MDagPath.getAPathTo(sobj)
    tpath = om.MDagPath.getAPathTo(tobj)

    if mesh.uvs:
        us, vs, ids = _dedup_uvs(mesh.uvs)
        mfn.setUVs(om.MFloatArray(us), om.MFloatArray(vs))
        mfn.assignUVs(counts, om.MIntArray(ids))
    for set_name, uvs in (mesh.extra_uvs or {}).items():
        if not uvs:
            continue
        nm = mfn.createUVSet(maya_name(set_name, "uvSet"))
        us, vs, ids = _dedup_uvs(uvs)
        mfn.setUVs(om.MFloatArray(us), om.MFloatArray(vs), nm)
        mfn.assignUVs(counts, om.MIntArray(ids), nm)

    if mesh.normals:
        face_ids = om.MIntArray([fi for fi, f in enumerate(mesh.faces) for _ in f])
        nrm = om.MVectorArray([om.MVector(*n) for n in convert.normals_to_maya(mesh.normals)])
        try:
            mfn.setFaceVertexNormals(nrm, face_ids, conn, om.MSpace.kObject)
            if not opts.get("lock_normals", True):
                cmds.polyNormalPerVertex(spath.fullPathName(), unFreezeNormal=True)
        except Exception as e:
            om.MGlobal.displayWarning("could not set normals on %s: %s" % (mesh.name, e))
    return tpath.fullPathName(), spath.fullPathName()


def assign_materials(shape_path, mesh, sg_names):
    """sg_names: shading group names aligned with Scene.materials."""
    spath = sel_path(shape_path)
    if not mesh.face_materials or not sg_names:
        cmds.sets(shape_path, edit=True, forceElement="initialShadingGroup")
        return
    by_mat = {}
    for fi, mi in enumerate(mesh.face_materials):
        by_mat.setdefault(mi, []).append(fi)
    for mi, faces in by_mat.items():
        if mi < 0 or mi >= len(sg_names):
            continue
        comp = om.MFnSingleIndexedComponent()
        cobj = comp.create(om.MFn.kMeshPolygonComponent)
        comp.addElements(om.MIntArray(faces))
        sl = om.MSelectionList()
        sl.add((spath, cobj))
        om.MFnSet(sel_obj(sg_names[mi])).addMembers(sl)


# --------------------------------------------------------------------------- skin
def all_verts_component(nv):
    comp = om.MFnSingleIndexedComponent()
    cobj = comp.create(om.MFn.kMeshVertComponent)
    comp.setCompleteData(nv)
    return cobj


def set_all_weights(skin_name, mesh_path, flat, n_inf, nv):
    """One setWeights call for every vertex and every influence (normalizeWeights off meanwhile)."""
    sfn = oma.MFnSkinCluster(sel_obj(skin_name))
    spath = sel_path(mesh_path)
    spath.extendToShape()
    mask = om.MIntArray(list(range(n_inf)))
    prev = cmds.getAttr(skin_name + ".normalizeWeights")
    cmds.setAttr(skin_name + ".normalizeWeights", 0)
    try:
        sfn.setWeights(spath, all_verts_component(nv), mask, om.MDoubleArray(flat), False)
    finally:
        cmds.setAttr(skin_name + ".normalizeWeights", prev)


def bind_skin(mesh_transform, joint_paths, mesh, bone_to_joint, opts):
    """Create skinCluster on ``mesh_transform`` and set ALL weights with a single setWeights call.

    joint_paths: joints to bind (influences); bone_to_joint: scene bone index -> joint path.
    """
    max_inf = int(opts.get("max_influences", 4))
    name = mesh_transform.split("|")[-1] + "_skinCluster"
    sc = cmds.skinCluster(joint_paths, mesh_transform, toSelectedBones=True, maximumInfluences=max_inf,
                          normalizeWeights=1, name=name)[0]
    sfn = oma.MFnSkinCluster(sel_obj(sc))
    infl = sfn.influenceObjects()
    index = {}
    for i, dp in enumerate(infl):
        index[dp.fullPathName()] = i
    n_inf = len(infl)
    nv = len(mesh.positions)
    cols = [index.get(jp) if jp else None for jp in bone_to_joint]
    flat = [0.0] * (nv * n_inf)
    for v, vw in enumerate(mesh.weights):
        base = v * n_inf
        acc = {}
        tot = 0.0
        for bi, w in vw:
            c = cols[bi] if 0 <= bi < len(cols) else None
            if c is None or w <= 0.0:
                continue
            acc[c] = acc.get(c, 0.0) + w
            tot += w
        if tot <= 0.0:
            flat[base] = 1.0
            continue
        inv = 1.0 / tot
        for c, w in acc.items():
            flat[base + c] = w * inv
    set_all_weights(sc, mesh_transform, flat, n_inf, nv)
    try:
        cmds.setAttr(sc + ".maintainMaxInfluences", True)
        cmds.setAttr(sc + ".maxInfluences", max_inf)
    except Exception:
        pass
    return sc


# --------------------------------------------------------------------------- driver
def import_scene(scene, options=None):
    """Create Maya nodes for ``scene``.

    Returns dict(group, joints, meshes, skins, materials, seconds).
    """
    t0 = time.time()
    opts = dict(DEFAULT_OPTIONS)
    opts.update(parse_options(options) if options else {})
    result = {"group": None, "joints": [], "meshes": [], "skins": [], "materials": [], "seconds": 0.0}

    name = opts.get("name") or os.path.splitext(os.path.basename(scene.source_path or ""))[0] or "source2_model"
    parent_obj = None
    if opts.get("group", True):
        gfn = om.MFnTransform()
        parent_obj = gfn.create()
        gfn.setName(maya_name(name, "source2_model"))
        result["group"] = om.MDagPath.getAPathTo(parent_obj).fullPathName()

    joint_paths = []
    if (opts.get("skeleton") or opts.get("merge")) and scene.skeleton.bones:
        joint_paths = create_joints(scene.skeleton, parent_obj, merge=bool(opts.get("merge")),
                                    merge_root=opts.get("merge_root") or None)
        result["joints"] = joint_paths
        _log(opts, "joints: %d (%.2fs)" % (len(joint_paths), time.time() - t0))

    if opts.get("meshes", True):
        sg_names = []
        if scene.materials:
            taken = set(j.split("|")[-1] for j in (cmds.ls(type="joint") or []))
            for m in scene.materials:
                sg_names.append(create_material(m, opts, taken))
            result["materials"] = sg_names
        for mesh in scene.meshes:
            tpath, spath = create_mesh(mesh, parent_obj, opts)
            assign_materials(spath, mesh, sg_names)
            result["meshes"].append(tpath)
            if mesh.weights and joint_paths and opts.get("skin", True):
                used = set()
                for vw in mesh.weights:
                    for bi, w in vw:
                        if w > 0:
                            used.add(bi)
                if opts.get("bind_all_joints"):
                    infl = [p for p in joint_paths if p]
                else:
                    infl = [joint_paths[i] for i in sorted(used) if 0 <= i < len(joint_paths) and joint_paths[i]]
                if not infl:
                    infl = [p for p in joint_paths if p][:1]
                sc = bind_skin(tpath, infl, mesh, joint_paths, opts)
                result["skins"].append(sc)
            elif mesh.parent_bone >= 0 and joint_paths and joint_paths[mesh.parent_bone]:
                cmds.parent(tpath, joint_paths[mesh.parent_bone])
            _log(opts, "mesh %s done (%.2fs)" % (mesh.name, time.time() - t0))
    result["seconds"] = time.time() - t0
    return result
