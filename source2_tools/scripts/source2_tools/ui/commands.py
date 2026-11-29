"""Every Source2 button / menu item calls one of these plain functions (shelf, menu, script editor).

    import source2_tools.ui.commands as c;  c.fit_skeleton()

Rules: in the GUI an error shows a dialog and prints its traceback to the Script Editor (never silent); in batch
mode the traceback is printed and the exception re-raised so scripts and tests see it.  Heavy imports are lazy so
this module imports in plain ``mayapy`` too.  Options set from the shelf right-click menus live in optionVars
(``set_option`` / ``get_option``).
"""
from __future__ import annotations

import functools
import os
import traceback

from maya import cmds
import maya.api.OpenMaya as om

DEFAULT_MAP = "valvebiped_to_deadlock"
OPTIONS = {
    "s2_bind_method": ("retarget", ("retarget", "hero_transfer", "auto")),
    "s2_mirror_dir": ("L->R", ("L->R", "R->L")),
    "s2_prune_threshold": (0.02, None),
    "s2_import_fit": (1, None),          # Import Model: fit (rotate/scale/offset) to the hero
    "s2_fit_scale": (1, None),           # Fit Skeleton: also scale the model to the hero's proportions
    "s2_smooth_strength": (0.5, None),
    "s2_match_proportions": (1, None),   # Bind: give the model the hero's bone lengths (parts stay joined in game)
}


# --------------------------------------------------------------------------- plumbing
def _batch():
    return bool(cmds.about(batch=True))


def info(text):
    om.MGlobal.displayInfo("[Source2] " + str(text))


def warn(text):
    om.MGlobal.displayWarning("[Source2] " + str(text))


def notify(text, error=False):
    """Heads-up message: viewport message in the GUI, Script Editor line always."""
    (warn if error else info)(text)
    if not _batch():
        try:
            cmds.inViewMessage(amg=("<hl>Source2</hl>: %s" % text).replace("\n", "<br/>"), pos="midCenter",
                               fade=True, fadeStayTime=2400 if not error else 4500, alpha=0.9)
        except Exception:
            pass


def _dialog(title, text):
    if _batch():
        warn("%s: %s" % (title, text))
        return
    cmds.confirmDialog(title=title, message=text, button=["OK"], icon="warning")


class UserError(RuntimeError):
    """A problem the artist can fix (nothing selected, no hero ...): shown without a traceback dialog."""


def command(label):
    """Decorator for button functions: undo chunk-free error reporting that never fails silently."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except UserError as e:
                warn("%s: %s" % (label, e))
                if _batch():
                    raise
                _dialog(label, str(e))
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                if _batch():
                    raise
                _dialog(label, "%s: %s\n\nSee the Script Editor for details." % (type(e).__name__, e))
            return None
        wrapper.s2_label = label
        return wrapper
    return deco


def get_option(name):
    default = OPTIONS[name][0]
    try:
        if not cmds.optionVar(exists=name):
            return default
        v = cmds.optionVar(query=name)
    except Exception:
        return default
    return type(default)(v) if not isinstance(default, str) else str(v)


def set_option(name, value):
    default = OPTIONS[name][0]
    if isinstance(default, str):
        cmds.optionVar(stringValue=(name, str(value)))
    elif isinstance(default, float):
        cmds.optionVar(floatValue=(name, float(value)))
    else:
        cmds.optionVar(intValue=(name, int(value)))
    return value


class progress_scope(object):
    """Maya progress window around a long job (GUI only).  ``with progress_scope("x") as pr: f(progress=pr)``."""

    def __init__(self, title, enabled=True):
        self.title = title
        self.gui = enabled and not _batch()

    def __enter__(self):
        if self.gui:
            cmds.progressWindow(title=self.title, progress=0, status=self.title, isInterruptable=False)
        return self

    def __call__(self, frac, text=""):
        if self.gui:
            try:
                cmds.progressWindow(edit=True, progress=int(100 * max(0.0, min(1.0, frac or 0.0))),
                                    status=text or self.title)
            except Exception:
                pass
        if text:
            info(text)

    def __exit__(self, *a):
        if self.gui:
            cmds.progressWindow(endProgress=True)


def _hw():
    from ..maya_io import hero_workflow
    return hero_workflow


def _sf():
    from ..maya_io import skeleton_fit
    return skeleton_fit


def _st():
    from ..maya_io import skin_tools
    return skin_tools


def workspace_dir():
    from ..pipeline import paths
    ws = paths.Settings().get("workspace") or os.path.join(os.path.dirname(paths.default_settings_path()), "workspace")
    if not os.path.isdir(ws):
        os.makedirs(ws)
    return ws


# --------------------------------------------------------------------------- scene lookups
def hero_group(required=True):
    g = _hw().find_group("hero")
    if not g and required:
        raise UserError("Import a hero first (Import > Import Hero).")
    return g


def custom_group(required=True):
    g = _hw().find_group("custom")
    if not g and required:
        raise UserError("Import a model first (Import > Import Model), or select your meshes.")
    return g


def swap_group(required=True):
    g = _hw().find_group("swap")
    if not g and required:
        raise UserError("Nothing is bound yet: use Fit Skeleton, then Bind.")
    return g


def fit_root(required=True):
    h = hero_group(required)
    root = _sf().find_fit_root(h) if h else None
    if not root and required:
        raise UserError("No fit skeleton yet: press Fit Skeleton first.")
    return root


def _selected_mesh_transforms():
    out = []
    for s in cmds.ls(selection=True, long=True) or []:
        n = s.split(".")[0]
        if cmds.nodeType(n) == "mesh":
            n = cmds.listRelatives(n, parent=True, fullPath=True)[0]
        if cmds.nodeType(n) == "transform" and cmds.listRelatives(n, shapes=True, type="mesh") and n not in out:
            out.append(n)
    return out


def _skinned_mesh(required=True):
    """Selected mesh, else the first mesh of the swap group."""
    sel = _selected_mesh_transforms()
    if sel:
        return sel[0]
    sg = swap_group(False)
    if sg:
        ms = _hw()._mesh_transforms_under(sg)
        if ms:
            return ms[0]
    if required:
        raise UserError("Select the skinned mesh.")
    return None


def _source_root(custom):
    wf = _hw()
    trs = wf._mesh_transforms_under(custom)
    return wf._src_root_of([m for m in trs if wf.exporter.find_skin_cluster(m)])


# --------------------------------------------------------------------------- Setup
@command("Settings")
def settings(*_a):
    from . import windows
    return windows.show_settings()


@command("Source2 Hub")
def hub(*_a):
    from . import panel
    return panel.show_panel()


# --------------------------------------------------------------------------- Import
@command("Import Hero")
def import_hero_picker(*_a):
    """Open the small hero picker window."""
    from . import windows
    return windows.show_hero_picker()


@command("Import Hero")
def import_hero(code=None, log=None, progress=None, interactive=True):
    """Import hero ``code`` (e.g. ``necro``); without a code the picker window opens.  Returns the import dict."""
    if not code:
        return import_hero_picker()
    hw = _hw()
    if interactive and progress is None:
        with progress_scope("Import hero %s" % code) as pr:
            res = hw.import_hero(code, workspace_dir(), log=log or info, progress=pr)
    else:
        res = hw.import_hero(code, workspace_dir(), log=log or info, progress=progress)
    if interactive:
        notify("Imported %s (%d meshes)" % (res["group"].split("|")[-1], len(res["meshes"])))
    return res


@command("Import Model")
def import_model(path=None, fit=None, log=None, progress=None):
    """Import a .mdl/.smd/.dmx/.fbx/.obj/.ma/.mb.  With a hero in the scene and the 'Fit to hero' option the model is rotated /
    scaled / moved onto the hero; otherwise it is imported as authored.  Returns the import dict."""
    if path is None:
        r = cmds.fileDialog2(fileMode=1, caption="Import model", dialogStyle=2,
                             fileFilter="Models (*.mdl *.smd *.dmx *.fbx *.obj *.ma *.mb);;All files (*.*)")
        if not r:
            return None
        path = r[0]
    fit = bool(get_option("s2_import_fit")) if fit is None else bool(fit)
    hero = hero_group(False)
    if hero:
        with progress_scope("Import %s" % os.path.basename(path), enabled=progress is None) as pr:
            res = _hw().import_custom_model(path, hero, DEFAULT_MAP, fit=fit, log=log or info,
                                            progress=progress or pr)
        notify("Imported %s (%d meshes)" % (os.path.basename(path), len(res["meshes"])))
        return res
    from . import menu
    res = menu.import_path(path)
    notify("Imported %s (no hero in the scene: not fitted)" % os.path.basename(path))
    return res


@command("Hero Textures")
def hero_textures(log=None, normals=False):
    from ..maya_io import textures as tx
    hero = hero_group()
    with progress_scope("Hero textures"):
        res = tx.load_hero_textures(hero, normals=normals, log=log or info)
    notify("%d hero materials, %d shaders textured" % (res["vmats"], len(res["assigned"])))
    return res


# --------------------------------------------------------------------------- Rig
@command("Fit Skeleton")
def fit_skeleton(auto=True, scale=None, log=None):
    """Create the fit skeleton (a copy of the hero skeleton) and, when the model has a skeleton, auto-fit it."""
    sf = _sf()
    hero = hero_group()
    scale = bool(get_option("s2_fit_scale")) if scale is None else bool(scale)
    root = sf.find_fit_root(hero)
    created = False
    if not root:
        root = sf.create_fit_skeleton(hero)["root"]
        created = True
    res = None
    custom = custom_group(False)
    if auto and custom:
        src = _source_root(custom)
        if src:
            res = sf.auto_fit(root, src, _hw().bone_map_for(custom, hero, DEFAULT_MAP),
                              scale_model=custom if scale else None)
            (log or info)("auto-fit: %d mapped, %d placed relative; model scale x%.4f"
                          % (res["mapped"], res["unmapped"], res["scale"]))
        else:
            notify("The model has no skeleton: fit the joints by hand (Snap Joint).")
    elif auto:
        notify("No model imported yet: fit skeleton created, import a model and press Fit Skeleton again.")
    try:
        sf.toggle_fit_mode(True, hero)    # x-ray joints, hide the hero reference
    except Exception:
        pass
    cmds.select(root, replace=True)
    return {"root": root, "created": created, "fit": res}


@command("Snap Joint")
def snap_joint(*_a):
    c = _sf().snap_joint_to_selection()
    info("joint moved to %s" % (tuple(round(v, 2) for v in c),))
    return c


@command("Mirror Fit")
def mirror_fit(side="L->R", *_a):
    if not isinstance(side, str):
        side = "L->R"
    n = _sf().mirror_fit(fit_root(), side)
    notify("%d joints mirrored (%s)" % (n, side))
    return n


def mirror_lr(*_a):
    return mirror_fit("L->R")


def mirror_rl(*_a):
    return mirror_fit("R->L")


@command("Reset Joint")
def reset_joint(*_a, children=False):
    js = cmds.ls(selection=True, type="joint", long=True)
    if not js:
        raise UserError("Select a joint of the fit skeleton.")
    for j in js:
        _sf().reset_joint(j, children=children)
    return js


@command("X-Ray Joints")
def toggle_xray(*_a):
    state = _sf().toggle_fit_mode()
    info("x-ray joints %s" % ("on" if state else "off"))
    return state


@command("Hide Helper Bones")
def hide_helper_bones(*_a):
    """Toggle the draw style of non-deforming helper bones (weapon targets, props, IK / aim / attach helpers)."""
    from ..maya_io import display
    res = display.toggle_helper_bones()
    if not res["count"]:
        notify("No helper bones found.")
    else:
        notify("%d helper bones %s" % (res["count"], "hidden" if res["hidden"] else "shown"))
    return res


# --------------------------------------------------------------------------- Bind / weights
@command("Bind")
def bind(method=None, log=None):
    """Bind the model's meshes to the fit skeleton.  Method (shelf right-click): retarget / hero_transfer / auto."""
    sf, hw = _sf(), _hw()
    method = method if isinstance(method, str) else get_option("s2_bind_method")
    hero = hero_group()
    root = fit_root()
    custom = custom_group(False)
    if not custom:
        sel = [m for m in _selected_mesh_transforms()]
        if not sel:
            raise UserError("Import a model first, or select the meshes to bind.")
        custom = hw.adopt_meshes(sel)["group"]
    meshes = hw._mesh_transforms_under(custom)
    with progress_scope("Bind (%s)" % method):
        res = sf.bind_to_fit(meshes, root, method, hw.bone_map_for(custom, hero, DEFAULT_MAP), hero)
        grp, out = None, []
        if res["meshes"]:
            name = custom.split("|")[-1]
            name = name[:-len("_custom")] if name.endswith("_custom") else name
            grp, out, _m = hw._finish_swap(res["meshes"], hw.hero_info(hero), custom, hero, name or None, True,
                                           log or info)
            if get_option("s2_match_proportions"):
                moved = sf.match_hero_proportions(out or res["meshes"], root)
                (log or info)("bind: %d joints set to the hero's bone lengths, model reshaped to match" % moved)
    notify("Bound %d mesh(es) (%s)" % (len(res["meshes"]), res["method"]))
    return {"group": grp, "meshes": out or res["meshes"], "method": res["method"]}


@command("Match Hero Proportions")
def match_proportions(*_a):
    """Give the bound model the hero's bone lengths so its parts stay joined under the hero's animations."""
    sg = swap_group()
    if not sg:
        raise UserError("Bind the model first.")
    moved = _sf().match_hero_proportions(_hw()._mesh_transforms_under(sg), fit_root())
    notify("Model matched to the hero's bone lengths (%d joints moved)" % moved)
    return moved


@command("Use as Weapon")
def use_as_weapon(*_a):
    """Make the selected (bound) prop meshes the hero's weapon: held where the hero holds theirs."""
    sel = _selected_mesh_transforms()
    if not sel:
        raise UserError("Select your model's weapon / prop meshes (after BIND).")
    _sf().attach_as_weapon(sel, fit_root())
    notify("%d mesh(es) now replace the hero's weapon" % len(sel))
    return sel


@command("Rebind")
def rebind(*_a):
    sel = _selected_mesh_transforms()
    if sel:
        ms = sel
    else:
        sg = swap_group()
        ms = _hw()._mesh_transforms_under(sg)
    for m in ms:
        _sf().rebind_keep_weights(m)
    notify("Rebound %d mesh(es), weights kept" % len(ms))
    return ms


@command("Paint Weights")
def paint_weights(*_a):
    return _st().open_paint_weights(_skinned_mesh())


@command("Mirror Weights")
def mirror_weights(direction=None, *_a):
    direction = direction if isinstance(direction, str) else get_option("s2_mirror_dir")
    m = _skinned_mesh()
    _st().mirror_weights(m, direction)
    notify("Weights mirrored %s" % direction)
    return m


@command("Smooth Weights")
def smooth_weights(*_a):
    n = _st().smooth_weights(strength=get_option("s2_smooth_strength"))
    notify("Smoothed %d vertices" % n)
    return n


@command("Prune Weights")
def prune_weights(threshold=None, *_a):
    th = float(threshold) if isinstance(threshold, (int, float)) and not isinstance(threshold, bool) \
        else get_option("s2_prune_threshold")
    m = _skinned_mesh()
    _st().prune_small_weights(m, th)
    notify("Pruned weights below %.3f (max 4 influences)" % th)
    return m


@command("Hammer Weights")
def hammer_weights(*_a):
    return _st().hammer_weights()


@command("Copy Weights")
def copy_weights(*_a):
    r = _st().copy_vertex_weights()
    notify("%d influences copied" % len(r))
    return r


@command("Paste Weights")
def paste_weights(*_a):
    return _st().paste_vertex_weights()


# --------------------------------------------------------------------------- Check
@command("Validate")
def validate(show=True, *_a):
    """Validate the bound model (swap group) or, without one, the selected / non-hero meshes."""
    hw = _hw()
    from ..maya_io import validate as vmod
    sg = swap_group(False)
    if sg:
        issues = hw.validate_swap(sg)
    else:
        from ..maya_io import textures as tx
        meshes = _selected_mesh_transforms() or tx.resolve_meshes("auto")
        issues = vmod.validate_meshes(meshes, None, selection=False) if meshes else \
            [(vmod.ERROR, "Nothing to validate: select a mesh or import a model.", [])]
    info("validation:\n" + vmod.format_issues(issues))
    if show is not False and not _batch():
        from . import windows
        windows.show_validation(issues)
    return issues


@command("UV Snapshot")
def uv_snapshot(out_dir=None, size=2048, *_a):
    """Write a UV layout PNG per material of the model (selection, else swap / custom group) and open the folder."""
    from ..maya_io import textures as tx
    meshes = tx.resolve_meshes("auto")
    rows = tx.list_materials(meshes) if meshes else []
    if not rows:
        raise UserError("No materials to export: select a mesh or import a model.")
    out_dir = out_dir if isinstance(out_dir, str) else os.path.join(workspace_dir(), "uv_snapshots")
    files = [tx.uv_snapshot(r, out_dir, size) for r in rows]
    notify("%d UV snapshot(s) written to %s" % (len(files), out_dir))
    if not _batch():
        tx.open_folder(out_dir)
    return files


@command("Textures & UVs")
def textures_window(*_a):
    from . import windows
    return windows.show_tool("textures")


@command("Rig & Weights")
def rig_window(*_a):
    from . import windows
    return windows.show_tool("skeleton")


# --------------------------------------------------------------------------- Animate
@command("Animations")
def animations_window(*_a):
    from . import windows
    return windows.show_tool("animation")


@command("Bind Pose")
def bind_pose(*_a):
    """Remove the preview animation and put the skeleton (hero / fit / swap) back into its bind pose."""
    from ..maya_io import anim
    sel = cmds.ls(selection=True, type="joint", long=True)
    roots = [anim.joints_under(sel[0])[0]] if sel else [r for _l, r, _k in anim.find_skeletons()]
    if not roots:
        raise UserError("No skeleton in the scene.")
    n = sum(anim.go_to_bind(r) for r in roots)
    notify("%d joints back in the bind pose" % n)
    return n


# --------------------------------------------------------------------------- Build
@command("Build Mod")
def build_window(*_a):
    from . import windows
    return windows.show_build()


@command("Build Mod")
def build_mod(name, replace_meshes=None, install=False, log=None, progress=None):
    sg = swap_group()
    res = _hw().build_mod(sg, name, replace_meshes=replace_meshes, install=install, log=log or info,
                          progress=progress)
    if res.ok:
        (log or info)("BUILD OK: %s%s" % (res.vpk, ("  installed: " + res.installed) if res.installed else ""))
    else:
        (log or warn)("BUILD FAILED")
        for e in res.errors[:10]:
            (log or warn)(e)
    return res


def _paks():
    from ..pipeline import package, paths
    st = paths.Settings()
    dl = st.deadlock_root()
    return st, dl, package, paths


def list_installed_mods():
    """``[(pak file, mod name or "")]`` found in Deadlock's addons folder."""
    st, dl, package, paths = _paks()
    if not dl:
        return []
    addons = paths.deadlock_addons_dir(dl)
    return [(p, package.vpk_marker(os.path.join(addons, p)) or "") for p in package.installed_paks(dl)]


def uninstall_mod(name):
    st, dl, package, _paths = _paks()
    records = dict(st.get("installed_paks") or {})
    gone = package.uninstall(dl, name, record=records.get(name))
    if gone and name in records:
        del records[name]
        st.set("installed_paks", records)
        st.save()
    return gone


@command("Installed Mods")
def mods_window(*_a):
    from . import windows
    return windows.show_mods()


# --------------------------------------------------------------------------- shelf extras
def set_bind_method(method):
    set_option("s2_bind_method", method)
    info("bind method: " + method)


def set_match_proportions(on):
    set_option("s2_match_proportions", int(bool(on)))
    info("bind: match hero proportions " + ("on" if on else "off"))


def set_mirror_dir(direction):
    set_option("s2_mirror_dir", direction)
    info("mirror direction: " + direction)


def set_prune_threshold(value):
    set_option("s2_prune_threshold", float(value))
    info("prune threshold: %s" % value)
