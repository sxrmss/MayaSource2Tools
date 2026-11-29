"""Bake a hero animation clip (``formats.gltf.NamedAnimation``, Source space) onto Maya joints.

    apply_animation(anim, root_joint, mode="game", strip_root_motion=False)
    clear_animation(root_joint)      # delete the animation curves and restore the bind pose
    go_to_bind(root_joint)           # same as clear_animation (bind pose = stored translations, rotate 0)

Why "game" mode exists: in Deadlock the joint positions at runtime come from the animation clips (translations AND
rotations), the model's bind pose only defines the vertex binding.  ``mode="game"`` therefore sets the clip's
translations (the joints land at the hero's proportions, exactly like in the game); ``mode="rotation_only"`` keeps
each joint's own (e.g. fitted) bone LENGTHS (bone directions and rotations follow the clip; bones directly under the
root are placed like the clip, scaled to the skeleton's size) - shows the artist's fit.

Joints are found by their Source name (``importer.get_s2_name``) below ``root_joint``, so this works on the
imported hero skeleton as well as on a fitted ``<codename>_fit`` skeleton whose bind pose / jointOrient differ:
the clip's local rotation is the joint's TOTAL local orientation, so ``rotate = inverse(jointOrient) * clipRot``
(Maya order: matrix = rotate * jointOrient, so the orientation quaternion is ``jointOrient * rotate``).
"""
from __future__ import annotations

import math

import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
from maya import cmds

from . import convert, importer

ATTR_BIND_T = "s2_bind_t"        # string "x y z" (cm): translation at the time of the first animation bake
ATTR_ANIM = "s2_anim_name"       # on the root joint: name of the baked clip
_EPS_T = 1e-5      # cm
_EPS_R = 1e-6      # radians

_ROT_ORDERS = {0: om.MEulerRotation.kXYZ, 1: om.MEulerRotation.kYZX, 2: om.MEulerRotation.kZXY,
               3: om.MEulerRotation.kXZY, 4: om.MEulerRotation.kYXZ, 5: om.MEulerRotation.kZYX}


# --------------------------------------------------------------------------- joint lookup
def joints_under(root):
    """Root joint (long path) followed by all descendant joints."""
    root = cmds.ls(root, long=True)[0]
    return [root] + (cmds.listRelatives(root, allDescendents=True, type="joint", fullPath=True) or [])[::-1]


def find_joint_map(root):
    """``{lower-case source name: joint long path}`` for every joint under ``root``."""
    out = {}
    for j in joints_under(root):
        out.setdefault(importer.get_s2_name(j).lower(), j)
    return out


def find_skeletons():
    """Skeletons in the scene that can be animated: ``[(label, root joint long path, kind)]`` with kind
    ``hero`` / ``fit`` / ``swap`` / ``skeleton`` (found by ``s2_hero_codename`` groups and ``*_fit`` names)."""
    found, seen = [], set()

    def top_joint(group):
        js = cmds.listRelatives(group, allDescendents=True, type="joint", fullPath=True) or []
        if not js:
            return None
        js = sorted(js, key=lambda p: p.count("|"))
        return js[0]

    for t in cmds.ls(type="transform", long=True) or []:
        short = t.split("|")[-1]
        kind = None
        for suf in ("hero", "fit", "swap"):
            if short == "%s" % suf or short.endswith("_" + suf) or _ends_numbered(short, "_" + suf):
                kind = suf
                break
        if kind is None:
            continue
        if kind != "fit" and not cmds.attributeQuery("s2_hero_codename", node=t, exists=True):
            continue
        if cmds.nodeType(t) == "joint":
            # every joint of a fitted skeleton is named *_fit: only its top joint is a skeleton
            if cmds.listRelatives(t, parent=True, type="joint"):
                continue
            j = t
        else:
            j = top_joint(t)
        if j and j not in seen:
            seen.add(j)
            found.append(("%s  (%s)" % (short, kind), j, kind))
    if not found:
        for j in cmds.ls(type="joint", long=True) or []:
            if j.count("|") == 1 or cmds.listRelatives(j, parent=True, type="joint") is None:
                if j not in seen:
                    seen.add(j)
                    found.append((j.split("|")[-1] + "  (skeleton)", j, "skeleton"))
    return found


def _ends_numbered(short, suffix):
    import re
    return re.search(re.escape(suffix) + r"\d+$", short) is not None


# --------------------------------------------------------------------------- bind pose bookkeeping
def _set_str(node, attr, value):
    if not cmds.attributeQuery(attr, node=node, exists=True):
        cmds.addAttr(node, longName=attr, dataType="string")
    cmds.setAttr("%s.%s" % (node, attr), value, type="string")


def _remember_bind(joint):
    if not cmds.attributeQuery(ATTR_BIND_T, node=joint, exists=True):
        t = cmds.getAttr(joint + ".translate")[0]
        _set_str(joint, ATTR_BIND_T, "%.9g %.9g %.9g" % t)


def _bind_translation(joint):
    if cmds.attributeQuery(ATTR_BIND_T, node=joint, exists=True):
        try:
            v = cmds.getAttr(joint + "." + ATTR_BIND_T).split()
            return tuple(float(x) for x in v)
        except (ValueError, TypeError):
            pass
    return None


_ANIM_ATTRS = ("translateX", "translateY", "translateZ", "rotateX", "rotateY", "rotateZ")


def _delete_curves(joint):
    curves = []
    for a in _ANIM_ATTRS:
        c = cmds.listConnections("%s.%s" % (joint, a), type="animCurve", source=True, destination=False) or []
        curves.extend(c)
    if curves:
        cmds.delete(list(dict.fromkeys(curves)))


def clear_animation(root, restore_bind=True):
    """Delete the animation curves of all joints below ``root`` and put them back into the bind pose."""
    js = joints_under(root)
    for j in js:
        _delete_curves(j)
    if restore_bind:
        for j in js:
            _restore_bind(j)
    if cmds.attributeQuery(ATTR_ANIM, node=js[0], exists=True):
        cmds.setAttr(js[0] + "." + ATTR_ANIM, "", type="string")
    return len(js)


def _restore_bind(joint):
    bt = _bind_translation(joint)
    for a in ("rotateX", "rotateY", "rotateZ"):
        try:
            cmds.setAttr("%s.%s" % (joint, a), 0)
        except RuntimeError:
            pass
    if bt is not None:
        try:
            cmds.setAttr(joint + ".translate", *bt)
        except RuntimeError:
            pass


def go_to_bind(root):
    """Bind pose: bind translations, rotate = 0 (animation curves are removed)."""
    return clear_animation(root, restore_bind=True)


# --------------------------------------------------------------------------- baking
def _qmul(a, b):
    """Hamilton product (apply b first); quaternions (x, y, z, w)."""
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def _qconj(q):
    return (-q[0], -q[1], -q[2], q[3])


def _fps_unit(fps):
    table = {15: "game", 24: "film", 25: "pal", 30: "ntsc", 48: "show", 50: "palf", 60: "ntscf"}
    r = int(round(fps))
    return table.get(r) if abs(fps - r) < 1e-3 else None


def set_time_range(anim, start_frame=1, set_fps=True):
    """Set the scene fps (when it is a Maya preset) and playback/animation range from ``anim``."""
    unit = _fps_unit(anim.fps)
    if set_fps and unit:
        cmds.currentUnit(time=unit, updateAnimation=False)
    n = len(anim.frames)
    end = start_frame + max(n - 1, 0)
    cmds.playbackOptions(min=start_frame, max=end, animationStartTime=start_frame, animationEndTime=end)
    cmds.currentTime(start_frame)
    return start_frame, end


def _make_curve(plug, times, values, curve_type):
    fn = oma.MFnAnimCurve()
    fn.create(plug, curve_type)
    ta = om.MTimeArray()
    for t in times:
        ta.append(om.MTime(t, om.MTime.uiUnit()))
    fn.addKeys(ta, om.MDoubleArray(values), oma.MFnAnimCurve.kTangentLinear, oma.MFnAnimCurve.kTangentLinear)
    return fn


def _is_const(vals, eps):
    v0 = vals[0]
    for v in vals:
        if abs(v - v0) > eps:
            return False
    return True


def _unroll(angles_by_frame):
    """Remove 2*pi jumps per axis (list of (x, y, z) radians)."""
    out = [angles_by_frame[0]]
    for e in angles_by_frame[1:]:
        p = out[-1]
        cur = []
        for k in range(3):
            v = e[k]
            d = v - p[k]
            v -= round(d / (2 * math.pi)) * 2 * math.pi
            cur.append(v)
        out.append(tuple(cur))
    return out


def apply_animation(anim, root_joint, mode="game", strip_root_motion=False, start_frame=1,
                    set_range=True, set_fps=True, root_bone_names=("root_motion",), progress=None):
    """Bake ``anim`` onto the joints below ``root_joint``.  Returns a stats dict.

    mode               "game" = clip translations + rotations (hero proportions, like in Deadlock);
                       "rotation_only" = the skeleton's own bone lengths kept, rotations/directions from the clip.
    strip_root_motion  hold the root-motion bone(s) at their first-frame translation (play in place).
    Joints that are not keyed by the clip keep their current values.
    """
    if mode not in ("game", "rotation_only"):
        raise ValueError("mode must be 'game' or 'rotation_only'")
    if not anim.frames:
        raise ValueError("animation %r has no frames" % anim.name)
    names = getattr(anim, "bones", None)
    if not names:
        raise ValueError("animation %r carries no bone names (use formats.gltf / dmx_anim loaders)" % anim.name)
    jmap = find_joint_map(root_joint)
    nframes = len(anim.frames)
    if set_range:
        set_time_range(anim, start_frame, set_fps)
    cmds.undoInfo(openChunk=True)
    try:
        # work on the clip's own time base: key times are frames in the (possibly just changed) UI unit
        times = [start_frame + i for i in range(nframes)]
        roots = {n.lower() for n in root_bone_names}
        stats = {"joints": 0, "animated": 0, "keys": 0, "frames": nframes, "skipped": []}
        sel = om.MSelectionList()
        joint_items = []
        for bi, bname in enumerate(names):
            j = jmap.get(bname.lower())
            if j is None:
                if any(bi in fr.transforms for fr in anim.frames[:1]):
                    stats["skipped"].append(bname)
                continue
            if any(bi not in fr.transforms for fr in anim.frames):
                continue
            joint_items.append((bi, bname, j))
        total = len(joint_items)
        binds = {}
        ratio = 1.0
        if mode == "rotation_only":
            num = den = 0.0
            for bi, bname, j in joint_items:
                _remember_bind(j)
                bt = _bind_translation(j) or (0.0, 0.0, 0.0)
                binds[bi] = bt
                par = anim.parents[bi] if getattr(anim, "parents", None) else -1
                if bname.lower() in roots or (par >= 0 and names[par].lower() in roots):
                    continue
                cl = math.sqrt(sum(c * c for c in convert.pos_to_maya(anim.frames[0].transforms[bi][0])))
                if cl > 1e-6:
                    num += math.sqrt(sum(c * c for c in bt))
                    den += cl
            ratio = num / den if den > 1e-9 else 1.0
        for n, (bi, bname, j) in enumerate(joint_items):
            if progress and n % 20 == 0:
                progress(n / float(max(total, 1)), "Keying joints %d/%d" % (n, total))
            _delete_curves(j)
            _remember_bind(j)
            sel.clear()
            sel.add(j)
            dag = sel.getDagPath(0)
            fn = om.MFnTransform(dag)
            ik = oma.MFnIkJoint(dag)
            o = ik.orientation().asQuaternion()
            jo_inv = _qconj((o.x, o.y, o.z, o.w))
            order = _ROT_ORDERS.get(int(fn.rotationOrder()) - 1, om.MEulerRotation.kXYZ)
            is_root = bname.lower() in roots
            # --- rotation
            eul = []
            for fr in anim.frames:
                p, q = fr.transforms[bi]
                qm = convert.quat_to_maya(q)
                r = _qmul(jo_inv, qm)
                e = om.MQuaternion(r[0], r[1], r[2], r[3]).normal().asEulerRotation()
                if e.order != order:
                    e.reorderIt(order)
                eul.append((e.x, e.y, e.z))
            eul = _unroll(eul)
            # --- translation
            do_t = True
            tr = [convert.pos_to_maya(fr.transforms[bi][0]) for fr in anim.frames]
            if mode == "rotation_only":
                par = anim.parents[bi] if getattr(anim, "parents", None) else -1
                if is_root:
                    bt = binds[bi]
                    tr = [bt] * nframes
                elif par >= 0 and names[par].lower() in roots:
                    # hips etc.: the clip's placement relative to the root, scaled to the skeleton's size
                    tr = [(t[0] * ratio, t[1] * ratio, t[2] * ratio) for t in tr]
                else:
                    # keep the skeleton's own bone length, follow the clip's direction
                    bl = math.sqrt(sum(c * c for c in binds[bi]))
                    out = []
                    for t in tr:
                        n = math.sqrt(t[0] * t[0] + t[1] * t[1] + t[2] * t[2])
                        k = bl / n if n > 1e-9 else 0.0
                        out.append((t[0] * k, t[1] * k, t[2] * k) if n > 1e-9 else binds[bi])
                    tr = out
            if is_root and strip_root_motion:
                tr = [tr[0]] * nframes
            animated = False
            for k, axis in enumerate("XYZ"):
                vals = [e[k] for e in eul]
                plug = ik.findPlug("rotate" + axis, False)
                if _is_const(vals, _EPS_R):
                    plug.setDouble(vals[0])
                else:
                    _make_curve(plug, times, vals, oma.MFnAnimCurve.kAnimCurveTA)
                    stats["keys"] += nframes
                    animated = True
            if do_t:
                for k, axis in enumerate("XYZ"):
                    vals = [t[k] for t in tr]
                    plug = ik.findPlug("translate" + axis, False)
                    if _is_const(vals, _EPS_T):
                        plug.setDouble(vals[0])
                    else:
                        _make_curve(plug, times, vals, oma.MFnAnimCurve.kAnimCurveTL)
                        stats["keys"] += nframes
                        animated = True
            stats["joints"] += 1
            stats["animated"] += 1 if animated else 0
        # joints of the skeleton that the clip does not key: leave as they are
        root = cmds.ls(root_joint, long=True)[0]
        _set_str(root, ATTR_ANIM, anim.name)
        if progress:
            progress(1.0, "Animation applied")
    finally:
        cmds.undoInfo(closeChunk=True)
    cmds.currentTime(start_frame)
    return stats
