"""Maya -> Scene: gather skinned meshes + skeleton, triangulate, per-corner normals/UVs, weights."""
from __future__ import annotations

import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
from maya import cmds

from .. import scene as S
from . import convert, parse_options
from .importer import get_s2_name, sel_obj, sel_path

DEFAULT_OPTIONS = {
    "selection": True,        # only selected meshes (False = every mesh in the scene)
    "max_influences": 4,
    "min_weight": 1e-4,
    "triangulate": True,
    "bind_tolerance": 1e-3,   # cm, joint-vs-bindPre tolerance for the "at bind pose" check
    "current_pose": False,    # True: the pose in the scene IS the bind pose (deformed mesh + current joints);
                              # used for downloaded FBX files whose stored bind pose is in another unit / space
    "name": "",
}

BAD_JOINT_PREFIX = ("|",)


class ExportError(RuntimeError):
    pass


# --------------------------------------------------------------------------- lookup helpers
def find_skin_cluster(mesh):
    """First skinCluster driving ``mesh`` (transform or shape); None when unskinned."""
    hist = cmds.listHistory(mesh, pruneDagObjects=True) or []
    for n in hist:
        if cmds.nodeType(n) == "skinCluster":
            return n
    return None


def _mesh_shapes(nodes):
    out = []
    for n in nodes:
        if cmds.nodeType(n) == "mesh":
            shapes = [n]
        else:
            shapes = cmds.listRelatives(n, allDescendents=True, type="mesh", fullPath=True) or []
        for s in shapes:
            if cmds.getAttr(s + ".intermediateObject"):
                continue
            if s not in out:
                out.append(s)
    return out


def gather_meshes(meshes=None, selection=True):
    """Resolve to list of (non-intermediate) mesh shape full paths.

    ``selection=True`` uses the current selection and raises :class:`ExportError` when no mesh is selected;
    only ``selection=False`` means "every mesh in the scene"."""
    if meshes:
        return _mesh_shapes(cmds.ls(meshes, long=True))
    if selection:
        shapes = _mesh_shapes(cmds.ls(selection=True, long=True) or [])
        if not shapes:
            raise ExportError("Nothing selected: select the mesh(es) first "
                              "(selection=False exports every mesh in the scene).")
        return shapes
    return _mesh_shapes(cmds.ls(type="mesh", long=True) or [])


def _is_joint(path):
    return cmds.nodeType(path) == "joint"


def _joint_parent(path):
    p = cmds.listRelatives(path, parent=True, fullPath=True)
    if p and _is_joint(p[0]):
        return p[0]
    return None


def skeleton_joints(influences):
    """All joints under the root(s) of the given influences, parent-first (DFS).  Returns list of paths."""
    roots = []
    for j in influences:
        cur = j
        while True:
            p = _joint_parent(cur)
            if p is None:
                break
            cur = p
        if cur not in roots:
            roots.append(cur)
    out = []

    def walk(j):
        out.append(j)
        for c in cmds.listRelatives(j, children=True, type="joint", fullPath=True) or []:
            walk(c)

    for r in roots:
        walk(r)
    return out


def _mat(m):
    return om.MMatrix(m)


def _bind_world_matrices(skin, joints, influences_idx, bind_tol):
    """bind-pose world matrix per joint; returns (list[MMatrix], at_bind_pose: bool)."""
    sfn = oma.MFnSkinCluster(sel_obj(skin))
    plug = sfn.findPlug("bindPreMatrix", False)
    infl_paths = sfn.influenceObjects()
    bind = {}
    at_bind = True
    for dp in infl_paths:
        idx = sfn.indexForInfluenceObject(dp)
        try:
            el = plug.elementByLogicalIndex(idx)
            inv = om.MFnMatrixData(el.asMObject()).matrix()
        except Exception:
            continue
        bw = inv.inverse()
        path = dp.fullPathName()
        bind[path] = bw
        cur = dp.inclusiveMatrix()
        for a in range(4):
            for b in range(4):
                if abs(cur[a * 4 + b] - bw[a * 4 + b]) > bind_tol:
                    at_bind = False
    return bind, at_bind


def _no_scale(m):
    """``m`` with scale / shear removed (rotation + translation kept)."""
    t = om.MTransformationMatrix(m)
    t.setScale((1.0, 1.0, 1.0), om.MSpace.kTransform)
    t.setShear((0.0, 0.0, 0.0), om.MSpace.kTransform)
    return t.asMatrix()


def collect_skeleton(joints, bind_world=None):
    """Build scene.Skeleton from joint paths (parent-first).  ``bind_world``: path -> MMatrix override
    for influences; other joints use their local matrix chained onto the parent's bind world.
    Returns (skeleton, list of joint paths aligned with bones)."""
    bind_world = bind_world or {}
    skel = S.Skeleton()
    index = {}
    worlds = {}
    nworlds = {}
    used_names = set()
    for j in joints:
        dp = sel_path(j)
        par = _joint_parent(j)
        parent_idx = index.get(par, -1) if par else -1
        if j in bind_world:
            w = bind_world[j]
        else:
            if par is not None and par in worlds:
                local = om.MFnTransform(dp).transformation().asMatrix()
                w = local * worlds[par]
            else:
                w = dp.inclusiveMatrix()
        worlds[j] = w
        # scale-free world matrices, so a scaled parent group (e.g. x100 from a Blender FBX) lands in the joint
        # positions instead of being dropped at the root
        nw = _no_scale(w)
        nworlds[j] = nw
        if parent_idx >= 0:
            local = nw * nworlds[par].inverse()
        else:
            local = nw
        pos, rot = convert.matrix_to_source(local)
        name = get_s2_name(j)
        base, k = name, 1
        while name in used_names:
            k += 1
            name = "%s_%d" % (base, k)
        used_names.add(name)
        index[j] = len(skel.bones)
        skel.bones.append(S.Bone(name=name, parent=parent_idx, position=pos, rotation=rot))
    return skel


def _shader_for_sg(sg_obj):
    sg = om.MFnDependencyNode(sg_obj).name()
    srcs = cmds.listConnections(sg + ".surfaceShader", source=True, destination=False) or []
    return srcs[0] if srcs else None


def _material_info(shader, sg_name):
    name = shader or sg_name
    path = ""
    if shader:
        if cmds.attributeQuery("s2_material_name", node=shader, exists=True):
            name = cmds.getAttr(shader + ".s2_material_name") or shader
        elif name.endswith("_mat"):
            name = name[:-4]
        if cmds.attributeQuery("s2_material_path", node=shader, exists=True):
            path = cmds.getAttr(shader + ".s2_material_path") or ""
    return name, path


def skin_input_shape(skin):
    """Full path of the mesh shape feeding ``skin`` (the intermediate Orig shape), found by walking the
    ``inputGeometry`` connections upstream from the skinCluster (through blendShape/tweak/groupParts nodes).
    Returns None when no upstream mesh exists.  Uses real connections, never short names."""
    cur = skin
    for _ in range(64):
        src = None
        for attr in ("input[0].inputGeometry", "inputGeometry"):
            try:
                sl = om.MSelectionList()
                sl.add("%s.%s" % (cur, attr))
                plug = sl.getPlug(0)
            except Exception:
                continue
            s = plug.source()
            if not s.isNull:
                src = s.node()
                break
        if src is None:
            return None
        if src.hasFn(om.MFn.kMesh):
            try:
                return om.MDagPath.getAPathTo(src).fullPathName()
            except Exception:
                return None
        cur = om.MFnDependencyNode(src).name()
    return None


def _export_mesh(shape, skin, infl_to_bone, opts, scene, use_orig, warnings):
    """Return scene.Mesh (Maya space -> Source space) for one mesh shape."""
    tpath = cmds.listRelatives(shape, parent=True, fullPath=True)[0]
    mesh_name = tpath.split("|")[-1]
    src_shape = shape
    if use_orig and skin:
        orig = skin_input_shape(skin)
        if orig:
            src_shape = orig
    dp = sel_path(src_shape)
    fn = om.MFnMesh(dp)
    world = dp.inclusiveMatrix() if not use_orig else sel_path(tpath).inclusiveMatrix()
    ident = world == om.MMatrix()

    pts = fn.getPoints(om.MSpace.kObject)
    positions = []
    for p in pts:
        q = p if ident else om.MPoint(p) * world
        positions.append(convert.pos_to_source((q.x, q.y, q.z)))

    face_counts, face_conn = fn.getVertices()
    tri_counts, tri_verts = fn.getTriangles()
    nface = fn.numPolygons

    # normals per face-vertex
    n_counts, n_ids = fn.getNormalIds()
    nrm_arr = fn.getNormals(om.MSpace.kObject)
    # uvs
    # UV0 = map1 (or the first set); every other non-empty set goes to extra_uvs in set order
    set_names = [n for n in fn.getUVSetNames() if fn.numUVs(n)]
    primary = "map1" if "map1" in set_names else (set_names[0] if set_names else None)
    ordered = ([primary] if primary else []) + [n for n in set_names if n != primary]
    uv_data = []
    for sname in ordered:
        ua, va = fn.getUVs(sname)
        cnt, ids = fn.getAssignedUVs(sname)
        uv_data.append((ua, va, cnt, ids))
    uv_pos_list = [0] * len(uv_data)
    extra_names = ordered[1:]
    extra_lists = [[] for _ in extra_names]

    # material per face
    shaders, face_sg = fn.getConnectedShaders(0)
    mat_for_sg = []
    for sg_obj in shaders:
        shader = _shader_for_sg(sg_obj)
        mname, mpath = _material_info(shader, om.MFnDependencyNode(sg_obj).name())
        mat_for_sg.append(scene.material_index(mname, mpath))
    default_mat = None

    # world rotation for normals (inverse-transpose ~ rotation for uniform scale)
    rot_world = None if ident else world

    faces, f_mats, normals, uvs = [], [], [], []
    corner = 0
    tri_pos = 0
    for f in range(nface):
        n = face_counts[f]
        fverts = list(face_conn[corner:corner + n])
        # local corner ids for each corner of this polygon
        cnorm = [nrm_arr[n_ids[corner + k]] for k in range(n)]
        cuvs = []
        for si, (ua, va, cnt, ids) in enumerate(uv_data):
            up = uv_pos_list[si]
            if cnt[f] == n:
                cuvs.append([(ua[ids[up + k]], va[ids[up + k]]) for k in range(n)])
            else:
                cuvs.append([(0.0, 0.0)] * n)
            uv_pos_list[si] = up + cnt[f]
        cuv = cuvs[0] if cuvs else [(0.0, 0.0)] * n
        sg_i = face_sg[f]
        if 0 <= sg_i < len(mat_for_sg):
            mi = mat_for_sg[sg_i]
        else:
            if default_mat is None:
                default_mat = scene.material_index("default")
            mi = default_mat
        nt = tri_counts[f]
        tris = []
        for t in range(nt):
            tv = tri_verts[tri_pos + 3 * t: tri_pos + 3 * t + 3]
            tris.append(tv)
        tri_pos += 3 * nt
        for tv in tris:
            loc = []
            used = set()
            for vid in tv:
                k = 0
                for kk in range(n):
                    if fverts[kk] == vid and kk not in used:
                        k = kk
                        break
                used.add(k)
                loc.append(k)
            faces.append((tv[0], tv[1], tv[2]))
            f_mats.append(mi)
            for k in loc:
                nv = cnorm[k]
                if rot_world is not None:
                    nv = om.MVector(nv.x, nv.y, nv.z).transformAsNormal(world)
                    nv.normalize()
                normals.append(convert.normal_to_source((nv.x, nv.y, nv.z)))
                uvs.append(cuv[k])
                for ei in range(len(extra_lists)):
                    extra_lists[ei].append(cuvs[ei + 1][k])
        corner += n

    mesh = S.Mesh(name=mesh_name, positions=positions, faces=faces, face_materials=f_mats,
                  normals=normals, uvs=uvs)
    for nm, lst in zip(extra_names, extra_lists):
        mesh.extra_uvs[nm] = lst

    # weights
    if skin:
        sfn = oma.MFnSkinCluster(sel_obj(skin))
        mpath = sel_path(shape)
        nv = len(positions)
        comp = om.MFnSingleIndexedComponent()
        cobj = comp.create(om.MFn.kMeshVertComponent)
        comp.setCompleteData(nv)
        w, n_inf = sfn.getWeights(mpath, cobj)
        max_inf = int(opts.get("max_influences", 4))
        min_w = float(opts.get("min_weight", 1e-4))
        cols = [infl_to_bone.get(dp.fullPathName()) for dp in sfn.influenceObjects()]
        pruned = 0
        weights = []
        for v in range(nv):
            base = v * n_inf
            vw = []
            for c in range(n_inf):
                x = w[base + c]
                if x > min_w and cols[c] is not None:
                    vw.append((cols[c], x))
            if len(vw) > max_inf:
                vw.sort(key=lambda t: -t[1])
                vw = vw[:max_inf]
                pruned += 1
            tot = sum(x for _, x in vw)
            if tot <= 0.0:
                vw = [(0, 1.0)]
                warnings.append("%s: vertex %d has no weights, bound to bone 0" % (mesh_name, v))
            else:
                vw = [(b, x / tot) for b, x in vw]
            weights.append(vw)
        mesh.weights = weights
        if pruned:
            warnings.append("%s: %d vertices had more than %d influences (pruned)" % (mesh_name, pruned, max_inf))
    return mesh


def export_scene(meshes=None, options=None):
    """Gather selected (or all) skinned meshes into a ``scene.Scene`` (Source space).

    ``scene.warnings`` (list of str) is attached as an attribute for the caller.
    Helper bones parked by "Hide Helper Bones" are exported at their real (stored) position.
    """
    from . import display
    parked = display.unpark_all()
    try:
        return _export_scene(meshes, options)
    finally:
        display.park(parked)


def _export_scene(meshes=None, options=None):
    opts = dict(DEFAULT_OPTIONS)
    opts.update(parse_options(options) if options else {})
    shapes = gather_meshes(meshes, opts.get("selection", True))
    if not shapes:
        raise ExportError("No meshes to export (select a mesh or pass meshes=[...]).")
    scene = S.Scene()
    scene.warnings = []
    warnings = scene.warnings

    skins = {}
    all_infl = []
    for sh in shapes:
        sc = find_skin_cluster(sh)
        skins[sh] = sc
        if sc:
            sfn = oma.MFnSkinCluster(sel_obj(sc))
            for dp in sfn.influenceObjects():
                p = dp.fullPathName()
                if p not in all_infl:
                    all_infl.append(p)
        else:
            warnings.append("%s has no skinCluster; exported unweighted" % sh.split("|")[-2])

    bind_world = {}
    at_bind = True
    tol = float(opts.get("bind_tolerance", 1e-3))
    for sh, sc in skins.items():
        if not sc or opts.get("current_pose"):
            continue
        bw, ab = _bind_world_matrices(sc, all_infl, None, tol)
        at_bind = at_bind and ab
        for k, v in bw.items():
            bind_world.setdefault(k, v)
    if not at_bind:
        warnings.append("Skeleton is not at bind pose; exporting the bind pose stored in the skinCluster "
                        "(bindPreMatrix) and the undeformed (Orig) mesh.")
    joints = skeleton_joints(all_infl) if all_infl else []
    infl_to_bone = {}
    if joints:
        scene.skeleton = collect_skeleton(joints, bind_world)
        for i, j in enumerate(joints):
            infl_to_bone[j] = i
    for sh in shapes:
        scene.meshes.append(_export_mesh(sh, skins[sh], infl_to_bone, opts, scene, not at_bind, warnings))
    scene.source_path = opts.get("name") or ""
    return scene
