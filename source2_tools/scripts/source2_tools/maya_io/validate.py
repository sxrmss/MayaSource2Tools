"""Pre-export validation.  Every check returns/extends a list of (severity, message, components)."""
from __future__ import annotations

import json
import os

import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
from maya import cmds

from .exporter import find_skin_cluster, gather_meshes, _bind_world_matrices
from .importer import get_s2_name, maya_name, sel_obj, sel_path

ERROR, WARNING, INFO = "error", "warning", "info"


def load_hero_bone_names(hero_skeleton):
    """Accept None, a list/set of names, a dict {"bones": [...]} / {name: ...}, a scene.Skeleton, or a json path."""
    if hero_skeleton is None:
        return None
    if isinstance(hero_skeleton, str):
        with open(hero_skeleton, "r") as fh:
            hero_skeleton = json.load(fh)
    if hasattr(hero_skeleton, "bones"):
        return set(b.name.lower() for b in hero_skeleton.bones)
    if isinstance(hero_skeleton, dict):
        if "bones" in hero_skeleton:
            hero_skeleton = hero_skeleton["bones"]
        else:
            hero_skeleton = list(hero_skeleton.keys())
    out = set()
    for b in hero_skeleton:
        out.add((b["name"] if isinstance(b, dict) else b).lower())
    return out


def _vtx(shape, ids, limit=5000):
    t = shape
    return ["%s.vtx[%d]" % (t, i) for i in ids[:limit]]


def validate_meshes(meshes=None, hero_skeleton=None, max_influences=4, selection=True,
                    weight_tol=1e-3):
    """Run all pre-export checks.  Returns list of (severity, message, components)."""
    issues = []
    try:
        shapes = gather_meshes(meshes, selection)
    except Exception as e:  # noqa: BLE001 - ExportError: nothing selected
        return [(ERROR, str(e), [])]
    if not shapes:
        return [(ERROR, "Nothing to validate: select a mesh.", [])]
    hero_names = load_hero_bone_names(hero_skeleton)
    for sh in shapes:
        tr = cmds.listRelatives(sh, parent=True, fullPath=True)[0]
        label = tr.split("|")[-1]
        fn = om.MFnMesh(sel_path(sh))
        nv, nf = fn.numVertices, fn.numPolygons

        # --- UVs
        if fn.numUVs() == 0:
            issues.append((ERROR, "%s: mesh has no UVs" % label, [sh]))
        else:
            counts, _ids = fn.getAssignedUVs()
            bad = [i for i, c in enumerate(counts) if c == 0]
            if bad:
                issues.append((ERROR, "%s: %d faces have no UVs" % (label, len(bad)),
                               ["%s.f[%d]" % (sh, i) for i in bad[:5000]]))

        # --- topology
        for flag, msg, comp in (("nonManifoldVertices", "non-manifold vertices", "vtx"),
                                ("nonManifoldEdges", "non-manifold edges", "e"),
                                ("laminaFaces", "lamina faces", "f")):
            try:
                res = cmds.polyInfo(sh, **{flag: True}) if flag != "nonManifoldEdges" else \
                    cmds.polyInfo(sh, nonManifoldEdges=True)
            except Exception:
                res = None
            if res:
                comps = []
                for line in res:
                    comps += [x for x in line.replace(":", " ").split() if x.isdigit()]
                if comps:
                    issues.append((WARNING if flag == "laminaFaces" else ERROR,
                                   "%s: %d %s" % (label, len(comps), msg),
                                   ["%s.%s[%s]" % (sh, comp, c) for c in comps[:5000]]))

        # --- materials
        shaders, face_sg = fn.getConnectedShaders(0)
        names = [om.MFnDependencyNode(s).name() for s in shaders]
        none_faces = [i for i, s in enumerate(face_sg) if s < 0]
        if none_faces or not names:
            issues.append((ERROR, "%s: %d faces have no material" % (label, len(none_faces) or nf),
                           ["%s.f[%d]" % (sh, i) for i in none_faces[:5000]]))
        for sgn in shaders:
            sgname = om.MFnDependencyNode(sgn).name()
            for surf in cmds.listConnections(sgname + ".surfaceShader", source=True, destination=False) or []:
                path = ""
                if cmds.attributeQuery("s2_material_path", node=surf, exists=True):
                    path = cmds.getAttr(surf + ".s2_material_path") or ""
                if not path.lower().endswith(".vmat"):
                    issues.append((ERROR, "%s: material %s has no .vmat path (s2_material_path=%r); the compile "
                                   "would fail. Run the swap step or Build, which assign one." % (label, surf, path),
                                   [sh]))
        if none_faces or not names:
            pass
        elif names == ["initialShadingGroup"]:
            issues.append((WARNING, "%s: only the default material is assigned" % label, [sh]))

        # --- skin
        sc = find_skin_cluster(sh)
        if not sc:
            issues.append((ERROR, "%s: no skinCluster (bind the mesh to the hero skeleton)" % label, [sh]))
            continue
        sfn = oma.MFnSkinCluster(sel_obj(sc))
        infl = [d.fullPathName() for d in sfn.influenceObjects()]
        if hero_names is not None:
            missing = []
            for j in infl:
                nm = get_s2_name(j)
                if nm.lower() not in hero_names and maya_name(nm).lower() not in hero_names:
                    missing.append(nm)
            if missing:
                issues.append((ERROR, "%s: %d influences are not in the hero skeleton: %s"
                               % (label, len(missing), ", ".join(missing[:8]) + (" ..." if len(missing) > 8 else "")),
                               infl and [j for j in infl if get_s2_name(j) in missing]))
        comp = om.MFnSingleIndexedComponent()
        cobj = comp.create(om.MFn.kMeshVertComponent)
        comp.setCompleteData(nv)
        w, n = sfn.getWeights(sel_path(sh), cobj)
        many, unnorm, zero = [], [], []
        for v in range(nv):
            base = v * n
            cnt = 0
            tot = 0.0
            for c in range(n):
                x = w[base + c]
                if x > 1e-6:
                    cnt += 1
                    tot += x
            if tot <= 1e-6:
                zero.append(v)
            else:
                if cnt > max_influences:
                    many.append(v)
                if abs(tot - 1.0) > weight_tol:
                    unnorm.append(v)
        if many:
            issues.append((ERROR, "%s: %d vertices have more than %d influences" % (label, len(many), max_influences),
                           _vtx(sh, many)))
        if unnorm:
            issues.append((ERROR, "%s: %d vertices have unnormalized weights" % (label, len(unnorm)), _vtx(sh, unnorm)))
        if zero:
            issues.append((ERROR, "%s: %d vertices have no weights" % (label, len(zero)), _vtx(sh, zero)))

        # --- bind pose
        _bw, at_bind = _bind_world_matrices(sc, None, None, 1e-3)
        if not at_bind:
            issues.append((WARNING, "%s: skeleton is not at the bind pose (use Skin > Go to bind pose)" % label,
                           [j for j in infl]))
        issues.append((INFO, "%s: %d verts, %d faces, %d influences" % (label, nv, nf, len(infl)), []))
    return issues


def select_components(components):
    """Select the offending components of one issue."""
    comps = [c for c in components if cmds.objExists(c.split(".")[0])]
    if comps:
        cmds.select(comps, replace=True)
    return len(comps)


def format_issues(issues):
    return "\n".join("[%s] %s" % (s.upper(), m) for s, m, _c in issues)


def has_errors(issues):
    return any(s == ERROR for s, _m, _c in issues)
