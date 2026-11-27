"""Synthetic Scene builders for the mayapy tests (no game files needed)."""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SCRIPTS = os.path.join(ROOT, "source2_tools", "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from source2_tools import scene as S  # noqa: E402


def qaxis(axis, deg):
    h = math.radians(deg) / 2.0
    s = math.sin(h)
    return (axis[0] * s, axis[1] * s, axis[2] * s, math.cos(h))


def make_scene(bone_names=None, material_names=("spine", "skin_body")):
    """3-bone chain (Z-up inches) + 2-quad strip with per-corner normals/uvs/weights, 2 materials."""
    bn = bone_names or ["ValveBiped.Bip01_Pelvis", "spine", "ValveBiped.Bip01_Head1"]
    sk = S.Skeleton(bones=[
        S.Bone(bn[0], -1, (0.0, 0.0, 38.0), qaxis((0, 0, 1), 20)),
        S.Bone(bn[1], 0, (0.0, 0.0, 5.0), qaxis((1, 0, 0), 30)),
        S.Bone(bn[2], 1, (1.0, 0.0, 10.0), qaxis((0, 1, 0), -15)),
    ])
    positions = [(-2, -2, 38), (-2, 2, 38), (-2, -2, 43), (-2, 2, 43), (-2, -2, 53), (-2, 2, 53)]
    positions = [(float(x), float(y), float(z)) for x, y, z in positions]
    faces = [(0, 1, 3, 2), (2, 3, 5, 4)]
    normals = [(-1, 0, 0), (-0.6, 0.8, 0), (-0.6, 0.8, 0), (-1, 0, 0),
               (-0.8, 0, 0.6), (0, 0.6, 0.8), (0, 0.6, 0.8), (-0.8, 0, 0.6)]
    normals = [tuple(c / math.sqrt(sum(x * x for x in n)) for c in n) for n in normals]
    uvs = [(0.0, 0.0), (1.0, 0.0), (1.0, 0.5), (0.0, 0.5), (0.0, 0.5), (1.0, 0.5), (1.0, 1.0), (0.0, 1.0)]
    weights = [[(0, 1.0)], [(0, 0.7), (1, 0.3)], [(0, 0.5), (1, 0.5)], [(1, 0.25), (2, 0.75)],
               [(1, 0.1), (2, 0.5), (0, 0.4)], [(2, 1.0)]]
    mesh = S.Mesh(name="body", positions=positions, faces=faces, face_materials=[0, 1], normals=normals,
                  uvs=uvs, weights=weights)
    sc = S.Scene(skeleton=sk, meshes=[mesh],
                 materials=[S.Material(material_names[0], "materials/%s.vmat" % material_names[0]),
                            S.Material(material_names[1], "materials/%s.vmat" % material_names[1])],
                 source_path="synth.dmx")
    return sc


def make_grid_scene(nbones=196, nverts_side=190, name="big"):
    """Large performance scene: NxN vertex grid quad mesh bound to a bone chain with 2-4 weights each."""
    bones = []
    for i in range(nbones):
        bones.append(S.Bone("bone_%d" % i, i - 1 if i else -1, (0.0, 0.0, 1.0 if i else 0.0)))
    n = nverts_side
    positions = [(float(x), float(y), 0.0) for y in range(n) for x in range(n)]
    faces = []
    for y in range(n - 1):
        for x in range(n - 1):
            a = y * n + x
            faces.append((a, a + 1, a + n + 1, a + n))
    normals = [(0.0, 0.0, 1.0)] * (4 * len(faces))
    uvs = [(0.0, 0.0)] * (4 * len(faces))
    weights = []
    for v in range(len(positions)):
        b = v % (nbones - 3)
        weights.append([(b, 0.4), (b + 1, 0.3), (b + 2, 0.2), (b + 3, 0.1)])
    mesh = S.Mesh(name=name, positions=positions, faces=faces, face_materials=[0] * len(faces),
                  normals=normals, uvs=uvs, weights=weights)
    return S.Scene(skeleton=S.Skeleton(bones=bones), meshes=[mesh], materials=[S.Material("mat")])
