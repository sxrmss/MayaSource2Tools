"""Source (Z-up, inches) <-> Maya (Y-up, cm) conversion.  THE only place that does it.

Cyclic axis permutation (determinant +1, so no winding flip, no mirroring):
    maya = (src.y, src.z, src.x) * 2.54          src = (maya.z, maya.x, maya.y) / 2.54
Normals: same permutation, no scale.  Quaternions (x, y, z, w): (x, y, z, w)_src -> (y, z, x, w)_maya.
Plain python (no maya import) except the matrix helpers which import lazily.
"""
from __future__ import annotations

import math

INCH_TO_CM = 2.54
CM_TO_INCH = 1.0 / 2.54


# ----------------------------------------------------------------------------- positions
def pos_to_maya(p):
    return (p[1] * INCH_TO_CM, p[2] * INCH_TO_CM, p[0] * INCH_TO_CM)


def pos_to_source(p):
    return (p[2] * CM_TO_INCH, p[0] * CM_TO_INCH, p[1] * CM_TO_INCH)


# ----------------------------------------------------------------------------- directions
def normal_to_maya(n):
    return (n[1], n[2], n[0])


def normal_to_source(n):
    return (n[2], n[0], n[1])


# ----------------------------------------------------------------------------- rotations
def quat_to_maya(q):
    return (q[1], q[2], q[0], q[3])


def quat_to_source(q):
    return (q[2], q[0], q[1], q[3])


# ----------------------------------------------------------------------------- bulk helpers
def positions_to_maya(ps):
    s = INCH_TO_CM
    return [(p[1] * s, p[2] * s, p[0] * s) for p in ps]


def positions_to_source(ps):
    s = CM_TO_INCH
    return [(p[2] * s, p[0] * s, p[1] * s) for p in ps]


def normals_to_maya(ns):
    return [(n[1], n[2], n[0]) for n in ns]


def normals_to_source(ns):
    return [(n[2], n[0], n[1]) for n in ns]


# ----------------------------------------------------------------------------- matrices (need maya)
def matrix_from_source(pos, quat):
    """Source local (pos inches, quat xyzw) -> Maya MMatrix (cm)."""
    import maya.api.OpenMaya as om
    mp = pos_to_maya(pos)
    mq = quat_to_maya(quat)
    t = om.MTransformationMatrix()
    t.setRotation(om.MQuaternion(*mq))
    t.setTranslation(om.MVector(*mp), om.MSpace.kTransform)
    return t.asMatrix()


def matrix_to_source(m):
    """Maya MMatrix -> (pos inches, quat xyzw) in Source space (scale discarded)."""
    import maya.api.OpenMaya as om
    t = om.MTransformationMatrix(m)
    tr = t.translation(om.MSpace.kTransform)
    q = t.rotation(asQuaternion=True)
    q.normalizeIt()
    return (pos_to_source((tr.x, tr.y, tr.z)), quat_to_source((q.x, q.y, q.z, q.w)))
