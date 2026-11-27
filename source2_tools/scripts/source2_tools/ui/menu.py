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
    panel.show_panel(tab="Hero")


def export_path(path, selection=True):
    from ..maya_io import exporter, validate
    from ..formats import dmx_model
    issues = validate.validate_meshes(None, None, selection=selection)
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
    panel.show_panel(tab="Export & Install")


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
    _item("Build Mod...", build_mod, m)
    cmds.menuItem(divider=True, parent=m)
    _item("Settings...", settings, m)
    _item("About", about, m)
    return m


def remove_menu():
    if cmds.about(batch=True):
        return
    if cmds.menu(MENU_NAME, exists=True):
        cmds.deleteUI(MENU_NAME, menu=True)
