"""The "Source2" main menu.  Every action is a plain function so it also works from the script editor."""
from __future__ import annotations

import importlib
import os
import traceback

from maya import cmds
import maya.api.OpenMaya as om

MENU_NAME = "Source2ToolsMainMenu"
LABEL = "Source2"
MAIN_WINDOW = "MayaWindow"

_LOADERS = {".dmx": ("dmx_model", "load_scene"), ".smd": ("smd", "read_smd"), ".mdl": ("mdl", "load_scene")}


# --------------------------------------------------------------------------- helpers
def _msg(text):
    om.MGlobal.displayInfo("[Source2] " + text)


def _warn(text):
    om.MGlobal.displayWarning("[Source2] " + text)


def _dialog(title, text):
    if cmds.about(batch=True):
        _warn("%s: %s" % (title, text))
        return
    cmds.confirmDialog(title=title, message=text, button=["OK"])


def _guard(fn):
    def wrapper(*_a):
        try:
            return fn()
        except ImportError as e:
            _dialog("Source2", "A required module is missing:\n%s" % e)
        except Exception as e:
            traceback.print_exc()
            _dialog("Source2", "%s: %s" % (fn.__name__, e))
    wrapper.__name__ = fn.__name__
    return wrapper


def _selected_meshes():
    from ..maya_io import exporter
    return exporter.gather_meshes(None, True)


def _file_dialog(mode, caption, filt):
    r = cmds.fileDialog2(fileMode=mode, caption=caption, fileFilter=filt, dialogStyle=2)
    return r[0] if r else None


def _sel_mesh_and_joint():
    sel = cmds.ls(selection=True, long=True) or []
    joints = [s for s in sel if cmds.nodeType(s) == "joint"]
    return _selected_meshes(), joints


# --------------------------------------------------------------------------- actions
def import_path(path, options=None):
    """Load a DMX/SMD/MDL file and import it.  Returns the importer result dict."""
    from ..maya_io import importer
    ext = os.path.splitext(path)[1].lower()
    mod, fn = _LOADERS[ext]
    scene = getattr(importlib.import_module("source2_tools.formats." + mod), fn)(path)
    opts = {"name": os.path.splitext(os.path.basename(path))[0]}
    opts.update(options or {})
    res = importer.import_scene(scene, opts)
    _msg("imported %s: %d joints, %d meshes in %.1fs" % (os.path.basename(path), len(res["joints"]),
                                                          len(res["meshes"]), res["seconds"]))
    return res


def import_model_file():
    path = _file_dialog(1, "Import model", "Source models (*.dmx *.smd *.mdl);;All files (*.*)")
    return import_path(path) if path else None


def import_hero():
    from . import panel
    panel.show_panel(tab="Model Swap")


def _with_progress(title, fn):
    """Run ``fn(progress, log)`` with a Maya progress window (never a silent freeze)."""
    gui = not cmds.about(batch=True)

    def progress(frac, text=""):
        if gui and cmds.progressWindow(query=True, isCancelled=None) is not None:
            cmds.progressWindow(edit=True, progress=int(100 * frac), status=text or title)

    if gui:
        cmds.progressWindow(title=title, progress=0, status=title, isInterruptable=False)
    try:
        return fn(progress, _msg)
    finally:
        if gui:
            cmds.progressWindow(endProgress=True)


def _workspace():
    from . import panel
    return panel.workspace_dir()


def _hero_group():
    from ..maya_io import hero_workflow as hw
    g = hw.find_group("hero")
    if not g:
        raise RuntimeError("Import a hero first (Source2 > Model Swap > 1. Import hero).")
    return g


def swap_import_custom():
    """Step 2: pick a .mdl/.smd/.dmx, fit it to the hero and import it."""
    from ..maya_io import hero_workflow as hw
    hero = _hero_group()
    path = _file_dialog(1, "Import custom model", "Source models (*.mdl *.smd *.dmx);;All files (*.*)")
    if not path:
        return None
    return _with_progress("Import custom model", lambda pr, lg: hw.import_custom_model(
        path, hero, "valvebiped_to_deadlock", fit=True, log=lg, progress=pr))


def swap_use_selected():
    """Step 2 (alternative): treat the selected meshes as the custom model."""
    from ..maya_io import hero_workflow as hw
    _hero_group()
    res = hw.adopt_meshes(cmds.ls(selection=True, long=True) or [])
    _msg("custom group %s with %d mesh(es)" % (res["group"], len(res["meshes"])))
    return res


def swap_retarget():
    """Step 3: pose match + weight retarget with the valvebiped bone map."""
    from ..maya_io import hero_workflow as hw
    hero = _hero_group()
    custom = hw.find_group("custom")
    if not custom:
        raise RuntimeError("Import a custom model first (step 2).")
    return _with_progress("Retarget", lambda pr, lg: hw.swap(custom, hero, "valvebiped_to_deadlock", log=lg,
                                                              progress=pr))


def swap_validate():
    from ..maya_io import hero_workflow as hw
    sg = hw.find_group("swap")
    if not sg:
        raise RuntimeError("Run the retarget step first.")
    issues = hw.validate_swap(sg)
    _msg("validation: " + "; ".join("[%s] %s" % (s.upper(), m) for s, m, _c in issues))
    if not cmds.about(batch=True):
        from . import panel
        panel.show_validation(issues)
    return issues


def importer_name(joint):
    from ..maya_io import importer
    return importer.get_s2_name(joint)


def export_path(path, selection=True):
    from ..maya_io import exporter, validate
    from ..formats import dmx_model
    from ..maya_io import hero_workflow as hw
    hero = hw.find_group("hero")
    names = [importer_name(j) for j in hw._joints_under(hero)] if hero else None
    issues = validate.validate_meshes(None, names, selection=selection)
    if validate.has_errors(issues):
        _warn("Validation found errors (export continues):\n" + validate.format_issues(issues))
    scene = exporter.export_scene(None, {"selection": selection})
    for w in getattr(scene, "warnings", []):
        _warn(w)
    dmx_model.save_scene(scene, path)
    _msg("exported %s (%d bones, %d meshes)" % (path, len(scene.skeleton.bones), len(scene.meshes)))
    return scene


def export_dmx():
    path = _file_dialog(0, "Export DMX", "DMX (*.dmx)")
    if not path:
        return None
    if not path.lower().endswith(".dmx"):
        path += ".dmx"
    return export_path(path)


def bind_to_hero():
    from ..maya_io import skin_tools
    meshes, joints = _sel_mesh_and_joint()
    if not meshes or not joints:
        return _dialog("Bind to hero skeleton", "Select mesh(es) and then the hero root joint.")
    for m in meshes:
        skin_tools.bind_to_skeleton(m, joints[0], 4)
    _msg("bound %d mesh(es)" % len(meshes))


def retarget_weights():
    from ..maya_io import skin_tools
    meshes, joints = _sel_mesh_and_joint()
    if not meshes or not joints:
        return _dialog("Retarget weights", "Select the skinned mesh(es), then the destination root joint.")
    bm = skin_tools.load_bone_map("valvebiped_to_deadlock")
    for m in meshes:
        r = skin_tools.retarget_weights_by_bone_map(m, bm, joints[0])
        _msg("%s retargeted: %d influences, %d unmapped joints fell back to ancestors"
             % (m, len(r["influences"]), len(r["fallbacks"])))


def copy_weights_from_hero():
    from ..maya_io import skin_tools
    sel = cmds.ls(selection=True, long=True) or []
    if len(sel) < 2:
        return _dialog("Copy weights", "Select the skinned hero mesh first, then the target mesh.")
    skin_tools.transfer_weights_closest(sel[0], sel[1])
    _msg("weights copied")


def prune_to_4():
    from ..maya_io import skin_tools
    meshes = _selected_meshes()
    if not meshes:
        return _dialog("Prune", "Select a skinned mesh.")
    for m in meshes:
        r = skin_tools.prune_and_normalize(m, 4, 0.001)
        _msg("%s: %d/%d vertices changed" % (m, r["changed"], r["vertices"]))


def go_to_bind_pose():
    from ..maya_io import skin_tools
    skin_tools.go_to_bind_pose()


def validate_selection():
    from ..maya_io import validate
    issues = validate.validate_meshes()
    _msg("validation:\n" + validate.format_issues(issues))
    if not cmds.about(batch=True):
        from . import panel
        panel.show_validation(issues)
    return issues


def build_mod():
    from . import panel
    panel.show_panel(tab="Model Swap")


def settings():
    from . import panel
    panel.show_panel(tab="Setup")


def about():
    from .. import __version__
    _dialog("About Source2 Tools", "Source2 Tools for Maya %s\nModding Deadlock (Source 2) from Maya." % __version__)


# --------------------------------------------------------------------------- menu
def _item(label, fn, parent):
    return cmds.menuItem(label=label, command=_guard(fn), parent=parent)


def build_menu():
    """Create the main menu; no-op in batch/standalone mode.  Returns the menu name or None."""
    if cmds.about(batch=True):
        return None
    remove_menu()
    m = cmds.menu(MENU_NAME, label=LABEL, parent=MAIN_WINDOW, tearOff=True)
    sub = cmds.menuItem(label="Import", subMenu=True, parent=m, tearOff=True)
    _item("Hero from Deadlock...", import_hero, sub)
    _item("DMX / SMD / MDL file...", import_model_file, sub)
    sub = cmds.menuItem(label="Model Swap", subMenu=True, parent=m, tearOff=True)
    _item("1. Import hero...", import_hero, sub)
    _item("2. Import custom model (auto-fit)...", swap_import_custom, sub)
    _item("2. Use selected meshes as custom model", swap_use_selected, sub)
    _item("3. Match pose and retarget weights", swap_retarget, sub)
    _item("4. Validate swap", swap_validate, sub)
    _item("5. Build mod...", build_mod, sub)
    sub = cmds.menuItem(label="Export", subMenu=True, parent=m, tearOff=True)
    _item("Export DMX...", export_dmx, sub)
    sub = cmds.menuItem(label="Skin", subMenu=True, parent=m, tearOff=True)
    _item("Bind to hero skeleton", bind_to_hero, sub)
    _item("Retarget weights by bone map", retarget_weights, sub)
    _item("Copy weights from hero mesh", copy_weights_from_hero, sub)
    _item("Prune to 4 influences", prune_to_4, sub)
    _item("Go to bind pose", go_to_bind_pose, sub)
    cmds.menuItem(divider=True, parent=m)
    _item("Validate", validate_selection, m)
    cmds.menuItem(divider=True, parent=m)
    _item("Settings...", settings, m)
    _item("About", about, m)
    return m


def remove_menu():
    if cmds.about(batch=True):
        return
    if cmds.menu(MENU_NAME, exists=True):
        cmds.deleteUI(MENU_NAME, menu=True)
