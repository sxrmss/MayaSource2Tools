"""Viewport display helpers: hide/show the non-deforming helper bones.

Hero skeletons carry helper bones (weapon targets, props, IK targets, attach / aim helpers) that never skin a
vertex.  Many of them sit at the origin, so they draw long bone lines across the viewport.  ``classify_helper_joints``
finds them and ``toggle_helper_bones`` switches their ``drawStyle`` between *None* (2) and *Bone* (0).

Note (Maya 2027 / Viewport 2.0, verified): drawStyle None hides the helper's own joint, but the bone line a *visible
parent* draws to it still shows.  So hiding also "parks" the helper on its parent (see :func:`park`); the real
position is stored and always used by the exporter.
"""
from __future__ import annotations

import math
import re

from maya import cmds

HELPER_RE = re.compile(r"(weapon|prop|(^|[_.\s])ik($|[_.\s\d])|ik_|_ik|aim|attach|target|helper|pole|"
                       r"socket|hardpoint|muzzle|ctrl|offset|dummy|locator|fx_|_fx|camera)", re.IGNORECASE)
ORIGIN_RADIUS = 2.0       # cm: "positioned at the origin"
LONG_BONE = 20.0          # cm: a parent->child line this long from the origin looks like clutter
DRAW_NONE = 2
DRAW_BONE = 0


def _short(node):
    return node.split("|")[-1].split(":")[-1]


def skinned_joints(joints=None):
    """Set of long joint names that carry a non-zero weight in at least one skinCluster (models are often bound
    to every joint, so mere membership as an influence says nothing)."""
    out = set()
    for sc in cmds.ls(type="skinCluster") or []:
        try:
            infl = cmds.skinCluster(sc, query=True, weightedInfluence=True) or []
        except Exception:
            infl = cmds.skinCluster(sc, query=True, influence=True) or []
        out.update(cmds.ls(infl, long=True))
    return out


def _world(j):
    return cmds.xform(j, query=True, worldSpace=True, translation=True)


def _dist(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def classify_helper_joints(joints=None):
    """Return the long names of joints that are helpers: never influence a skin and (named like a helper, or
    sitting at the world origin with a long bone line to a far-away parent).  Joints that have deforming
    descendants are never helpers."""
    if joints is None:
        joints = cmds.ls(type="joint", long=True) or []
    else:
        joints = cmds.ls(joints, long=True, type="joint") or []
    skinned = skinned_joints()
    # a joint is "deforming" if it or any descendant skins
    deforming = set()
    for j in skinned:
        parts = j.split("|")
        for i in range(2, len(parts) + 1):
            deforming.add("|".join(parts[:i]))
    anyskin = bool(skinned)
    helpers = []
    for j in joints:
        if j in deforming:
            continue
        if is_parked(j):            # hidden earlier: no longer at the origin, but still a helper
            helpers.append(j)
            continue
        name = _short(j)
        named = bool(HELPER_RE.search(name))
        far = False
        par = cmds.listRelatives(j, parent=True, fullPath=True, type="joint")
        if par:
            try:
                p = _world(j)
                far = _dist(p, (0.0, 0.0, 0.0)) < ORIGIN_RADIUS and _dist(p, _world(par[0])) > LONG_BONE
            except Exception:
                far = False
        if named or far:
            helpers.append(j)
        elif not anyskin:
            continue
    return helpers


PARK_ATTR = "s2_park_t"


def helper_state(helpers):
    """True when every helper is currently hidden (drawStyle None)."""
    return bool(helpers) and all(cmds.getAttr(j + ".drawStyle") == DRAW_NONE for j in helpers)


def is_parked(j):
    return cmds.attributeQuery(PARK_ATTR, node=j, exists=True)


def park(joints):
    """Display-only: move helper joints onto their parent (translate 0) so the PARENT stops drawing a long bone line
    to them (a joint's bone line is drawn by its parent, so drawStyle on the helper alone can't hide it).  The real
    translate is kept in ``s2_park_t``; :func:`unpark` restores it and the exporter always writes the real value.
    These joints never skin a vertex and in game their positions come from the animations, so this changes nothing
    in the mod."""
    done = []
    for j in joints or []:
        if not cmds.objExists(j) or is_parked(j):
            continue
        try:
            t = cmds.getAttr(j + ".translate")[0]
            cmds.addAttr(j, longName=PARK_ATTR, attributeType="double3")
            for ax in "XYZ":
                cmds.addAttr(j, longName=PARK_ATTR + ax, attributeType="double", parent=PARK_ATTR)
            cmds.setAttr(j + "." + PARK_ATTR, t[0], t[1], t[2], type="double3")
            cmds.setAttr(j + ".translate", 0.0, 0.0, 0.0)
            done.append(j)
        except Exception:
            pass     # locked / connected translate: leave it where it is
    return done


def unpark(joints):
    done = []
    for j in joints or []:
        if not cmds.objExists(j) or not is_parked(j):
            continue
        t = cmds.getAttr(j + "." + PARK_ATTR)[0]
        try:
            cmds.setAttr(j + ".translate", t[0], t[1], t[2])
            cmds.deleteAttr(j + "." + PARK_ATTR)
            done.append(j)
        except Exception:
            pass
    return done


def unpark_all():
    """Restore every parked helper (e.g. before export).  Returns the list so it can be re-parked."""
    return unpark([j for j in (cmds.ls(type="joint", long=True) or []) if is_parked(j)])


def set_helper_bones(helpers, hidden):
    for j in helpers:
        try:
            cmds.setAttr(j + ".drawStyle", DRAW_NONE if hidden else DRAW_BONE)
        except Exception:
            pass     # locked / connected drawStyle: leave it alone
    # park parents before children is irrelevant (translate 0 is parent-relative); restore children last
    if hidden:
        park(helpers)
    else:
        unpark(list(reversed(helpers)))
    return len(helpers)


def toggle_helper_bones(joints=None):
    """Hide the helper bones, or show them again when they are all hidden.  Returns dict(count, hidden, names)."""
    helpers = classify_helper_joints(joints)
    if not helpers:
        return {"count": 0, "hidden": False, "names": []}
    hide = not helper_state(helpers)
    set_helper_bones(helpers, hide)
    return {"count": len(helpers), "hidden": hide, "names": [_short(j) for j in helpers]}
