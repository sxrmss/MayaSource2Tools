"""Fit a custom model's skeleton onto a hero skeleton (pure math, no Maya).

Source 1 models usually face -Y, Deadlock heroes face +X.  :func:`fit_custom_to_hero` detects the
facing direction of both skeletons from their left/right bone pairs (falling back to foot->toe
directions), then computes

* a rotation about +Z that makes the custom model face the way the hero does,
* a uniform scale (least squares on the heights of the mapped core joints), applied about the
  ground so the feet stay at z=0,
* a horizontal translation that puts the custom pelvis over the hero pelvis.

Nothing is reshaped; the result is a rigid + uniform-scale placement (see
``scene.transform_scene``).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from . import scene as S

__all__ = ["FitResult", "side_pairs", "facing_angle", "detect_rotation", "compute_fit", "fit_custom_to_hero"]

# destination (hero) joints whose heights drive the uniform scale fit
CORE_DST = ("pelvis", "spine_1", "spine_2", "spine_3", "neck_0", "head", "leg_upper_L", "leg_upper_R",
            "leg_lower_L", "leg_lower_R", "arm_upper_L", "arm_upper_R")
_CORE_WORDS = ("thigh", "calf", "leg", "upper", "clavicle", "shoulder", "foot", "ankle", "hand", "eye", "arm", "knee")
_SPLIT = re.compile(r"[._\s\-:]+")


@dataclass
class FitResult:
    rotate_z: float = 0.0                   # degrees about +Z, applied before scale/translate
    scale: float = 1.0
    translate: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    notes: List[str] = field(default_factory=list)
    joints_used: List[Tuple[str, str]] = field(default_factory=list)   # (custom joint, hero joint) of the scale fit


# --------------------------------------------------------------------------- facing
def _side_key(name: str):
    """``("L", key)`` / ``("R", key)`` / ``None``: side token of a bone name and the name with it removed."""
    toks = [t for t in _SPLIT.split(name) if t]
    # CamelCase prefixes: LeftArm / RightHand
    if len(toks) == 1:
        m = re.match(r"^(Left|Right)(.+)$", toks[0])
        if m:
            return ("L" if m.group(1) == "Left" else "R"), m.group(2).lower()
    for i, t in enumerate(toks):
        tl = t.lower()
        side = "L" if tl in ("l", "left") else "R" if tl in ("r", "right") else None
        if side:
            return side, "_".join(x.lower() for j, x in enumerate(toks) if j != i)
    return None


def side_pairs(skel: S.Skeleton) -> List[Tuple[int, int]]:
    """``[(left bone index, right bone index)]`` found by mirrored names."""
    left: Dict[str, int] = {}
    right: Dict[str, int] = {}
    for i, b in enumerate(skel.bones):
        sk = _side_key(b.name)
        if not sk:
            continue
        (left if sk[0] == "L" else right).setdefault(sk[1], i)
    return [(left[k], right[k]) for k in left if k in right]


def _toe_vectors(skel: S.Skeleton, world) -> List[Tuple[float, float]]:
    out = []
    for i, b in enumerate(skel.bones):
        n = b.name.lower()
        if b.parent >= 0 and ("toe" in n or "ball" in n) and "toe" not in skel.bones[b.parent].name.lower():
            a, p = world[i], world[b.parent]
            out.append((a[0] - p[0], a[1] - p[1]))
    return out


def facing_angle(skel: S.Skeleton) -> Optional[Tuple[float, str]]:
    """Facing direction of ``skel`` as an angle in degrees about +Z (0 = +X, 90 = +Y, -90 = -Y), plus a
    note on how it was derived.  Left is assumed to be 90 deg counter-clockwise from facing (true for
    Source 1 and Source 2 rigs).  ``None`` when neither side pairs nor toes are found."""
    world = [w[0] for w in skel.world_transforms()]
    pairs = side_pairs(skel)
    core = [(l, r) for l, r in pairs if any(w in skel.bones[l].name.lower() for w in _CORE_WORDS)]
    use = core if len(core) >= 2 else pairs
    lx = ly = 0.0
    for l, r in use:
        lx += world[l][0] - world[r][0]
        ly += world[l][1] - world[r][1]
    lateral = None
    if math.hypot(lx, ly) > 1e-4:
        lateral = math.degrees(math.atan2(ly, lx)) - 90.0
    tv = _toe_vectors(skel, world)
    tx, ty = sum(v[0] for v in tv), sum(v[1] for v in tv)
    toes = math.degrees(math.atan2(ty, tx)) if tv and math.hypot(tx, ty) > 1e-4 else None
    if lateral is not None and toes is not None:
        d = abs((lateral - toes + 180.0) % 360.0 - 180.0)
        if d > 135.0:
            return toes, "foot direction (left/right pairs disagree: %.0f deg apart)" % d
        return lateral, "left/right bone pairs"
    if lateral is not None:
        return lateral, "left/right bone pairs"
    if toes is not None:
        return toes, "foot direction"
    return None


def _norm180(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


def detect_rotation(src: S.Skeleton, dst: S.Skeleton, snap_deg: float = 5.0) -> Tuple[Optional[float], str]:
    """Rotation about +Z (degrees) that turns ``src`` to face the way ``dst`` does; ``(None, why)`` if unknown."""
    fs, fd = facing_angle(src), facing_angle(dst)
    if fs is None:
        return None, "could not detect the custom model's facing"
    dst_angle = fd[0] if fd else 0.0           # heroes face +X
    rot = _norm180(dst_angle - fs[0])
    snapped = round(rot / 90.0) * 90.0
    if abs(rot - snapped) <= snap_deg:
        rot = _norm180(snapped)
    return rot, "facing from %s (custom %.0f deg, hero %.0f deg)" % (fs[1], fs[0], dst_angle)


# --------------------------------------------------------------------------- scale / offset
def _lookup(skel: S.Skeleton, name: str) -> int:
    i = skel.index(name)
    if i >= 0:
        return i
    low = name.lower().replace(".", "_")
    for k, b in enumerate(skel.bones):
        if b.name.lower().replace(".", "_") == low:
            return k
    return -1


def _mapped_pairs(src: S.Skeleton, dst: S.Skeleton, bone_map: Optional[Dict[str, str]]):
    """[(src index, dst index, src name, dst name)] for every custom bone that has a hero counterpart."""
    out = []
    if bone_map:
        for sname, dname in bone_map.items():
            si, di = _lookup(src, sname), _lookup(dst, dname)
            if si >= 0 and di >= 0:
                out.append((si, di, src.bones[si].name, dst.bones[di].name))
    else:
        for si, b in enumerate(src.bones):
            di = _lookup(dst, b.name)
            if di >= 0:
                out.append((si, di, b.name, dst.bones[di].name))
    return out


def compute_fit(src: S.Skeleton, dst: S.Skeleton, bone_map: Optional[Dict[str, str]] = None,
                rotate_z: Optional[float] = None) -> FitResult:
    """Rotation / scale / translation placing ``src`` over ``dst`` (see module docstring)."""
    res = FitResult()
    if rotate_z is None:
        rot, why = detect_rotation(src, dst)
        if rot is None:
            rot = 0.0
            res.notes.append(why + "; assuming it already faces like the hero")
        else:
            res.notes.append(why)
        rotate_z = rot
    else:
        res.notes.append("rotation given: %.1f deg" % rotate_z)
    res.rotate_z = float(rotate_z)

    sw = [w[0] for w in src.world_transforms()]
    dw = [w[0] for w in dst.world_transforms()]
    pairs = _mapped_pairs(src, dst, bone_map)
    core = [p for p in pairs if p[3] in CORE_DST]
    use = core if len(core) >= 3 else pairs
    num = den = 0.0
    for si, di, sn, dn in use:
        zs, zd = sw[si][2], dw[di][2]
        num += zs * zd
        den += zs * zs
        res.joints_used.append((sn, dn))
    if den > 1e-9 and num > 0:
        res.scale = num / den
    else:
        res.notes.append("no usable joint heights; scale left at 1")

    # horizontal pelvis alignment
    pel = [p for p in pairs if p[3].lower() == "pelvis"] or [p for p in pairs if "pelvis" in p[3].lower()]
    if pel:
        si, di = pel[0][0], pel[0][1]
    elif pairs:
        si, di = pairs[0][0], pairs[0][1]
    else:
        si = di = -1
    if si >= 0:
        q = S.euler_to_quat(0.0, res.rotate_z, 0.0)
        sp = S.quat_rotate(q, sw[si])
        dp = dw[di]
        res.translate = (dp[0] - sp[0] * res.scale, dp[1] - sp[1] * res.scale, 0.0)
    else:
        res.notes.append("no mapped joints: not translated")
    return res


def apply_fit(scene: S.Scene, fit: FitResult) -> S.Scene:
    return S.transform_scene(scene, rotate_z_deg=fit.rotate_z, scale=fit.scale, translate=fit.translate)


def fit_custom_to_hero(scene: S.Scene, hero_scene, bone_map: Optional[Dict[str, str]] = None,
                       rotate_z: Optional[float] = None, apply: bool = True) -> FitResult:
    """Detect facing, fit scale + pelvis position, and (``apply=True``) transform ``scene`` in place.

    ``hero_scene`` may be a ``scene.Scene`` or a ``scene.Skeleton``.  ``rotate_z`` forces the rotation
    (degrees); ``None`` auto-detects it.
    """
    dst = hero_scene.skeleton if hasattr(hero_scene, "skeleton") else hero_scene
    fit = compute_fit(scene.skeleton, dst, bone_map, rotate_z)
    if apply:
        apply_fit(scene, fit)
    return fit
