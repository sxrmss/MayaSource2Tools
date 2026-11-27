"""Maya shaders -> :class:`pipeline.materials.HeroMaterial`.

Works on ordinary artist scenes (lambert / blinn / phong / standardSurface / aiStandardSurface /
usdPreviewSurface), not only imported Source models.  For every shader we look for

* a colour image: a ``file`` node (possibly behind colour-correct / reverse / multiply utilities)
  connected to ``color`` / ``baseColor`` / ``diffuseColor``;
* a tangent-space normal map: ``bump2d`` (bump interpolation "tangent space normals", or a file name
  that says ``normal``), ``aiNormalMap`` or a file wired straight into the normal input;
* transparency: a connected ``transparency`` / ``opacity`` => alpha test; otherwise a colour image
  whose alpha channel looks like a cut-out mask (mostly 0 or 255);
* emission: a file on ``incandescence`` / ``emissionColor`` => self illumination mask;
* constants: ``metalness`` / ``specularRoughness`` of standardSurface, constant colour when no image.

Per-shader overrides (attributes on the shader, edited in the "Textures & UVs" tab, see
``pipeline.texcheck.S2_SETTINGS``): ``s2_alpha_test`` (absent = automatic, 0/1 = forced),
``s2_double_sided``, ``s2_roughness``, ``s2_metalness``, ``s2_outline_tint`` (color),
``s2_outline_strength``, ``s2_rim_light``, ``s2_self_illum`` (emissive mask path),
``s2_material_path``/``s2_material_name``.
"""
from __future__ import annotations

import os
import re
import shutil

from maya import cmds

from ..pipeline import materials as mat_mod
from ..pipeline.materials import HeroMaterial, sanitize_name
from ..pipeline.texcheck import S2_SETTINGS

__all__ = ["material_from_shader", "assign_material_paths", "shaders_of_meshes", "shader_material_name", "export_materials",
           "image_alpha_info", "get_s2_settings", "set_s2_setting", "clear_s2_settings", "file_path"]

COLOR_ATTRS = ("baseColor", "color", "diffuseColor", "base_color")
NORMAL_ATTRS = ("normalCamera", "normal")
OPACITY_ATTRS = ("opacity", "transparency", "geometryOpacity", "cutoutOpacity")
EMIT_ATTRS = ("emissionColor", "emission_color", "incandescence", "emissiveColor")
GOOD_EXT = (".png", ".tga", ".jpg", ".jpeg", ".psd", ".tif", ".tiff")
_PASS_THROUGH = {"colorCorrect", "gammaCorrect", "reverse", "multiplyDivide", "blendColors", "remapColor",
                 "colorBalance", "colorComposite", "layeredTexture", "aiColorCorrect", "aiMultiply", "aiImage",
                 "luminance", "clamp", "colorConstant", "aiColorConvert", "aiGamma", "aiComplement"}


# --------------------------------------------------------------------------- graph helpers
def _upstream(plug):
    c = cmds.listConnections(plug, source=True, destination=False, plugs=False) or []
    return c[0] if c else None


def _has_attr(node, attr):
    return cmds.attributeQuery(attr, node=node, exists=True)


def _find_file(node, depth=0, seen=None):
    """Follow ``node`` upstream through simple utility nodes until a ``file`` node is found."""
    if not node:
        return None
    seen = seen if seen is not None else set()
    if node in seen or depth > 6:
        return None
    seen.add(node)
    t = cmds.nodeType(node)
    if t == "file" and _has_attr(node, "s2_checker_temp"):
        return None                       # viewport checker preview, never exported
    if t == "file" or t == "aiImage":
        return node
    if t in _PASS_THROUGH:
        for up in cmds.listConnections(node, source=True, destination=False) or []:
            f = _find_file(up, depth + 1, seen)
            if f:
                return f
    return None


def _file_of_attr(shader, attrs):
    for a in attrs:
        if _has_attr(shader, a):
            f = _find_file(_upstream("%s.%s" % (shader, a)))
            if f:
                return f, a
    return None, None


def file_path(fnode):
    """Absolute, existing image path of a file node (or '')."""
    if cmds.nodeType(fnode) == "aiImage":
        p = cmds.getAttr(fnode + ".filename") or ""
    elif _has_attr(fnode, "s2_checker_backup"):
        p = cmds.getAttr(fnode + ".s2_checker_backup") or ""      # checker preview active: use the real texture
    else:
        p = cmds.getAttr(fnode + ".fileTextureName") or ""
        try:
            if cmds.getAttr(fnode + ".uvTilingMode"):
                p = cmds.getAttr(fnode + ".computedFileTextureNamePattern") or p
        except Exception:
            pass
    if not p:
        return ""
    if not os.path.isabs(p):
        try:
            q = cmds.workspace(expandName=p)
            if os.path.isfile(q):
                return os.path.normpath(q)
            q = os.path.join(cmds.workspace(query=True, rootDirectory=True), p)
            if os.path.isfile(q):
                return os.path.normpath(q)
        except Exception:
            pass
    return os.path.normpath(p) if os.path.isfile(p) else ""


def image_alpha_info(path):
    """(has_alpha_channel_values, cutout_like).  ``cutout_like`` = a meaningful share of transparent pixels
    and few semi-transparent ones, i.e. the alpha is a mask rather than a gloss/specular map."""
    try:
        import ctypes
        import maya.api.OpenMaya as om
        im = om.MImage()
        im.readFromFile(path)
        w, h = im.getSize()
        if im.depth() != 4 or w * h == 0:
            return False, False
        data = ctypes.string_at(im.pixels(), w * h * 4)
    except Exception:
        return False, False
    a = data[3::4][::5]
    n = len(a) or 1
    low = sum(1 for x in a if x < 128) / float(n)
    mid = sum(1 for x in a if 16 <= x <= 240) / float(n)
    return (low > 0.0 or mid > 0.0), (low >= 0.005 and mid < 0.25)


def _is_tangent_normal_map(bump, fnode, path):
    try:
        if cmds.getAttr(bump + ".bumpInterp") == 1:
            return True
    except Exception:
        pass
    base = os.path.basename(path).lower()
    return bool(re.search(r"(^|[_\-.])(n|nrm|nor|norm|normal|normalmap|bump)([_\-.]|$)", base))


def _normal_file(shader):
    for a in NORMAL_ATTRS:
        if not _has_attr(shader, a):
            continue
        up = _upstream("%s.%s" % (shader, a))
        if not up:
            continue
        t = cmds.nodeType(up)
        if t == "bump2d":
            f = _find_file(_upstream(up + ".bumpValue"))
            if f:
                p = file_path(f)
                if p and _is_tangent_normal_map(up, f, p):
                    return f, p
            continue
        if t in ("aiNormalMap", "normalMap"):
            for plug in ("input", "color", "normalMap"):
                if _has_attr(up, plug):
                    f = _find_file(_upstream("%s.%s" % (up, plug)))
                    if f:
                        return f, file_path(f)
            continue
        f = _find_file(up)
        if f:
            return f, file_path(f)
    return None, ""


def _const_color(shader):
    for a in COLOR_ATTRS:
        if _has_attr(shader, a) and not _upstream("%s.%s" % (shader, a)):
            try:
                v = cmds.getAttr("%s.%s" % (shader, a))
                if isinstance(v, list) and v and isinstance(v[0], tuple):
                    return tuple(float(c) for c in v[0][:3])
            except Exception:
                pass
    return ()


def _const_float(shader, attr, default):
    if _has_attr(shader, attr) and not _upstream("%s.%s" % (shader, attr)):
        try:
            return float(cmds.getAttr("%s.%s" % (shader, attr)))
        except Exception:
            pass
    return default


def _prepare_image(path, out_dir):
    """Return a path with an extension the compiler reads, converting exotic formats to PNG."""
    ext = os.path.splitext(path)[1].lower()
    if ext in GOOD_EXT:
        return path
    try:
        import maya.api.OpenMaya as om
        im = om.MImage()
        im.readFromFile(path)
        os.makedirs(out_dir, exist_ok=True)
        dst = os.path.join(out_dir, os.path.splitext(os.path.basename(path))[0] + ".png")
        im.writeToFile(dst, "png")
        return dst
    except Exception:
        return path


# --------------------------------------------------------------------------- public API
def shader_material_name(shader):
    """Original material name of a shader (``s2_material_name`` attr or the node name)."""
    if _has_attr(shader, "s2_material_name"):
        v = cmds.getAttr(shader + ".s2_material_name")
        if v:
            return v
    n = shader.split("|")[-1].split(":")[-1]
    return n[:-4] if n.endswith("_mat") and len(n) > 4 else n


def _flag_attr(shader, attr):
    if _has_attr(shader, attr):
        try:
            return bool(cmds.getAttr("%s.%s" % (shader, attr)))
        except Exception:
            pass
    return None


def _float_attr(shader, attr):
    if _has_attr(shader, attr):
        try:
            return float(cmds.getAttr("%s.%s" % (shader, attr)))
        except Exception:
            pass
    return None


def _color_attr(shader, attr):
    if _has_attr(shader, attr):
        try:
            v = cmds.getAttr("%s.%s" % (shader, attr))
            if isinstance(v, list) and v and isinstance(v[0], tuple):
                return tuple(float(c) for c in v[0][:3])
        except Exception:
            pass
    return None


def get_s2_settings(shader):
    """``{attr: value-or-None}`` for every ``s2_*`` setting (``None`` = not set on this shader = automatic/default)."""
    out = {}
    for attr, (kind, _d, _lo, _hi) in S2_SETTINGS.items():
        if kind == "bool":
            out[attr] = _flag_attr(shader, attr)
        elif kind == "float":
            out[attr] = _float_attr(shader, attr)
        elif kind == "color":
            out[attr] = _color_attr(shader, attr)
        else:
            v = cmds.getAttr("%s.%s" % (shader, attr)) if _has_attr(shader, attr) else None
            out[attr] = v or None
    return out


def set_s2_setting(shader, attr, value):
    """Write one setting (``value=None`` removes the attribute again = automatic/default)."""
    if attr not in S2_SETTINGS:
        raise KeyError(attr)
    kind, _d, lo, hi = S2_SETTINGS[attr]
    plug = "%s.%s" % (shader, attr)
    if value is None or (kind == "path" and not value):
        if _has_attr(shader, attr):
            cmds.deleteAttr(plug)
        return
    if kind == "bool":
        if not _has_attr(shader, attr):
            cmds.addAttr(shader, longName=attr, attributeType="bool")
        cmds.setAttr(plug, bool(value))
    elif kind == "float":
        if not _has_attr(shader, attr):
            cmds.addAttr(shader, longName=attr, attributeType="double", minValue=lo, maxValue=hi,
                         defaultValue=_d)
        cmds.setAttr(plug, min(max(float(value), lo), hi))
    elif kind == "color":
        if not _has_attr(shader, attr):
            cmds.addAttr(shader, longName=attr, usedAsColor=True, attributeType="float3")
            for ch in "RGB":
                cmds.addAttr(shader, longName=attr + ch, attributeType="float", parent=attr)
        cmds.setAttr(plug, float(value[0]), float(value[1]), float(value[2]), type="float3")
    else:
        _set_str(shader, attr, str(value).replace("\\", "/"))


def clear_s2_settings(shader):
    """Remove every ``s2_*`` override (alpha test, double sided, roughness, ... back to automatic)."""
    for attr in S2_SETTINGS:
        set_s2_setting(shader, attr, None)



def material_from_shader(shader, name=None, image_dir=None):
    """Build a :class:`HeroMaterial` from a Maya shader.  Returns ``(material, warnings)``."""
    warnings = []
    mat = HeroMaterial(name=name or sanitize_name(shader_material_name(shader)))
    image_dir = image_dir or os.path.join(cmds.internalVar(userTmpDir=True), "s2_converted")

    cf, _a = _file_of_attr(shader, COLOR_ATTRS)
    color_has_alpha = cutout = False
    if cf:
        p = file_path(cf)
        if p:
            mat.color = _prepare_image(p, image_dir)
            color_has_alpha, cutout = image_alpha_info(p)
        else:
            warnings.append("%s: colour texture is missing on disk (%s)" % (
                shader, cmds.getAttr(cf + ".fileTextureName") if cmds.nodeType(cf) == "file" else cf))
    if not mat.color:
        mat.color_value = _const_color(shader)
        if not mat.color_value:
            warnings.append("%s: no colour texture; using a grey placeholder" % shader)

    nf, npth = _normal_file(shader)
    if nf and npth:
        mat.normal = _prepare_image(npth, image_dir)

    s2 = get_s2_settings(shader)
    ef, _ea = _file_of_attr(shader, EMIT_ATTRS)
    if s2["s2_self_illum"]:
        sp = s2["s2_self_illum"]
        if os.path.isfile(sp):
            mat.self_illum = _prepare_image(os.path.normpath(sp), image_dir)
        else:
            warnings.append("%s: self-illum mask is missing on disk (%s)" % (shader, sp))
    elif ef and file_path(ef):
        mat.self_illum = _prepare_image(file_path(ef), image_dir)

    # transparency: connection to opacity / transparency
    connected = False
    for a in OPACITY_ATTRS:
        if _has_attr(shader, a) and _upstream("%s.%s" % (shader, a)):
            connected = True
            break
    override = s2["s2_alpha_test"]
    mat.alpha_test = override if override is not None else (connected or (bool(mat.color) and cutout))
    if mat.alpha_test and not mat.color:
        mat.alpha_test = False
        warnings.append("%s: transparency without a colour texture ignored" % shader)
    elif override and mat.color and not color_has_alpha:
        warnings.append("%s: alpha test is forced on but the colour texture has no transparent pixels" % shader)
    mat.double_sided = bool(s2["s2_double_sided"])

    mat.metalness = min(max(_const_float(shader, "metalness", 0.0), 0.0), 1.0)
    rough = _const_float(shader, "specularRoughness", None)
    if rough is None:
        rough = _const_float(shader, "roughness", None)
    if rough is not None:
        mat.roughness = min(max(rough, 0.0), 1.0)
    # explicit Deadlock settings win over whatever the Maya shader type happens to offer
    if s2["s2_roughness"] is not None:
        mat.roughness = s2["s2_roughness"]
    if s2["s2_metalness"] is not None:
        mat.metalness = s2["s2_metalness"]
    if s2["s2_outline_tint"] is not None:
        mat.outline_tint = tuple(s2["s2_outline_tint"])
    if s2["s2_outline_strength"] is not None:
        mat.outline_mask = s2["s2_outline_strength"]
    if s2["s2_rim_light"] is not None:
        mat.rim_light = s2["s2_rim_light"]
    return mat, warnings


def shaders_of_meshes(meshes):
    """``{shader: [mesh transforms]}`` for every surface shader assigned to ``meshes``."""
    out = {}
    for m in meshes:
        shapes = cmds.listRelatives(m, shapes=True, fullPath=True, noIntermediate=True) or (
            [m] if cmds.nodeType(m) == "mesh" else [])
        for sg in sorted(set(cmds.listConnections(shapes, type="shadingEngine") or [])):
            for sh in cmds.ls(cmds.listConnections(sg + ".surfaceShader", source=True, destination=False) or [],
                              materials=True):
                out.setdefault(sh, [])
                if m not in out[sh]:
                    out[sh].append(m)
    return out


def _set_str(node, attr, value):
    if not _has_attr(node, attr):
        cmds.addAttr(node, longName=attr, dataType="string")
    cmds.setAttr("%s.%s" % (node, attr), value, type="string")


def assign_material_paths(shaders, material_dir_rel):
    """Set ``s2_material_path`` = ``<dir>/<sanitized name>.vmat`` on every shader (unique stems).

    Returns ``{shader: content-relative vmat path}``.
    """
    material_dir_rel = material_dir_rel.replace("\\", "/").strip("/")
    used = {}
    out = {}
    for sh in sorted(shaders):
        base = stem = sanitize_name(shader_material_name(sh))
        k = 2
        while stem in used and used[stem] != sh:
            stem = "%s_%d" % (base, k)
            k += 1
        used[stem] = sh
        rel = "%s/%s.vmat" % (material_dir_rel, stem)
        _set_str(sh, "s2_material_path", rel)
        out[sh] = rel
    return out


def export_materials(meshes, content_root, material_dir_rel, log=None):
    """Write one ``.vmat`` (+ copied images) per shader used by ``meshes`` into ``content_root``.

    Each shader's ``s2_material_path`` attribute is set to the written content-relative path.
    Returns ``{shader: content-relative vmat path}``.  Warnings go to ``log`` (callable) if given.
    """
    log = log or (lambda _m: None)
    material_dir_rel = material_dir_rel.replace("\\", "/").strip("/")
    shaders = shaders_of_meshes(meshes)
    planned = assign_material_paths(list(shaders), material_dir_rel)
    written = {}
    tmp = os.path.join(content_root, "_converted_textures")
    for sh in sorted(shaders):
        stem = os.path.splitext(planned[sh].rsplit("/", 1)[-1])[0]
        mat, warns = material_from_shader(sh, name=stem, image_dir=tmp)
        for w in warns:
            log("WARNING: " + w)
        rel = mat_mod.write_vmat(mat, content_root, material_dir_rel)
        assert rel == planned[sh], (rel, planned[sh])
        written[sh] = rel
        log("material %s -> %s%s%s" % (sh, rel, " [alpha test]" if mat.alpha_test else "",
                                      " [normal]" if mat.normal else ""))
    if os.path.isdir(tmp):
        shutil.rmtree(tmp, ignore_errors=True)
    return written
