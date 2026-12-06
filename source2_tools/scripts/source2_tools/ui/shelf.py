"""The "Source2" shelf tab: the primary interface (icon buttons in workflow order).

``LAYOUT`` is the single description of the buttons; the Source2 menu (``ui/menu.py``) is generated from the same
table so shelf and menu always agree.  Every button runs ``source2_tools.ui.commands.<function>()``.

    build_shelf()          create / refresh the tab (no-op in batch mode)
    remove_shelf()         delete the tab (plug-in unload)
    save_shelf_file()      write ``shelf_Source2.mel`` into the user shelf folder so it can be customised
"""
from __future__ import annotations

import os
import traceback
from collections import namedtuple

from maya import cmds, mel

SHELF_NAME = "Source2"
VERSION = "v3"                      # docTag: bump when LAYOUT changes so old saved shelves are rebuilt
ICON_PREFIX = "source2_"
ICON_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "icons"))
CALL = "import source2_tools.ui.commands as c; "

# name, label, annotation, python statement, double click statement, options shown in the right-click menu
Btn = namedtuple("Btn", "name label tip cmd dbl options")
Btn.__new__.__defaults__ = (None, ())
# right-click item: label, python statement, optionVar it sets (radio item) or None, value of that option
Opt = namedtuple("Opt", "label cmd option value")
Opt.__new__.__defaults__ = (None, None)

LAYOUT = [
    ("Setup", [
        Btn("settings", "Settings", "Settings: Deadlock / CS2 / Source2Viewer paths and the workspace folder",
            "c.settings()"),
        Btn("hub", "Hub", "Source2 Hub: the optional docked panel with the full step-by-step wizard",
            "c.hub()"),
    ]),
    ("Import", [
        Btn("import_hero", "Import Hero", "Import Hero: pick a Deadlock hero from a searchable list and import it",
            "c.import_hero_picker()"),
        Btn("import_model", "Import Model",
            "Import Model: load a .fbx / .obj / .ma / .mb / .mdl / .smd / .dmx (right-click: fit it to the hero or import as authored)",
            "c.import_model()", None,
            (Opt("Fit to hero (auto rotate / scale / move)", "c.set_option('s2_import_fit', 1)", "s2_import_fit", 1),
             Opt("Import as authored", "c.set_option('s2_import_fit', 0)", "s2_import_fit", 0))),
        Btn("hero_textures", "Hero Textures",
            "Hero Textures: load the hero's reference textures onto the imported hero meshes",
            "c.hero_textures()"),
    ]),
    ("Rig", [
        Btn("fit_skeleton", "Fit Skeleton",
            "Fit Skeleton: copy the hero skeleton and auto-fit it into the model (the mesh is never re-posed)",
            "c.fit_skeleton()", "c.rig_window()",
            (Opt("Scale model to hero proportions (uniform)", "c.set_option('s2_fit_scale', 1)", "s2_fit_scale", 1),
             Opt("Keep the model size", "c.set_option('s2_fit_scale', 0)", "s2_fit_scale", 0),
             Opt("Create fit skeleton only (no auto-fit)", "c.fit_skeleton(auto=False)"),
             Opt("Open the Rig & Weights window", "c.rig_window()"))),
        Btn("snap_joint", "Snap Joint",
            "Snap Joint: select a fit joint, then add vertices / edges / faces: moves the joint to their center",
            "c.snap_joint()"),
        Btn("mirror_lr", "Mirror L>R", "Mirror the fitted left side onto the right side", "c.mirror_fit('L->R')"),
        Btn("mirror_rl", "Mirror R>L", "Mirror the fitted right side onto the left side", "c.mirror_fit('R->L')"),
        Btn("reset_joint", "Reset Joint", "Reset Joint: put the selected fit joint back to the hero default",
            "c.reset_joint()", None,
            (Opt("Reset joint and its children", "c.reset_joint(children=True)"),)),
        Btn("xray", "X-Ray Joints", "Toggle joint x-ray so the fit skeleton shows through the model",
            "c.toggle_xray()"),
        Btn("hide_helpers", "Hide Helper Bones",
            "Hide Helper Bones: toggle the draw style of non-deforming helper bones (weapon targets, props, IK, "
            "attach / aim helpers)", "c.hide_helper_bones()"),
    ]),
    ("Weights", [
        Btn("bind", "Bind", "Bind: bind the model to the fit skeleton (right-click: choose the method)",
            "c.bind()", "c.rig_window()",
            (Opt("Retarget the model's own weights (bone map)", "c.set_bind_method('retarget')", "s2_bind_method",
                 "retarget"),
             Opt("Hero transfer (copy weights from the posed hero)", "c.set_bind_method('hero_transfer')",
                 "s2_bind_method", "hero_transfer"),
             Opt("Auto (geodesic voxel, for unweighted meshes)", "c.set_bind_method('auto')", "s2_bind_method",
                 "auto"),
             Opt("Match the hero's bone lengths (parts stay joined in game)", "c.set_match_proportions(1)",
                 "s2_match_proportions", 1),
             Opt("Keep the model's own proportions", "c.set_match_proportions(0)", "s2_match_proportions", 0),
             Opt("Use selected meshes as the hero's weapon", "c.use_as_weapon()"))),
        Btn("rebind", "Rebind", "Rebind: after moving joints, rebuild the bind pose and keep the weights",
            "c.rebind()"),
        Btn("paint", "Paint Weights", "Paint Skin Weights tool on the selected mesh", "c.paint_weights()"),
        Btn("mirror_weights", "Mirror Weights", "Mirror skin weights across X=0 (right-click: direction)",
            "c.mirror_weights()", None,
            (Opt("Left to right (+X to -X)", "c.set_mirror_dir('L->R')", "s2_mirror_dir", "L->R"),
             Opt("Right to left (-X to +X)", "c.set_mirror_dir('R->L')", "s2_mirror_dir", "R->L"))),
        Btn("smooth", "Smooth", "Smooth the weights of the selected vertices", "c.smooth_weights()"),
        Btn("prune", "Prune", "Prune small weights, max 4 influences (right-click: threshold)", "c.prune_weights()",
            None,
            tuple(Opt("Threshold %s" % t, "c.set_prune_threshold(%s)" % t, "s2_prune_threshold", t)
                  for t in (0.005, 0.01, 0.02, 0.05, 0.1))),
        Btn("hammer", "Hammer", "Weight hammer: fix spikes on the selected vertices", "c.hammer_weights()"),
        Btn("copy_weights", "Copy Weights", "Copy the weights of the selected vertices (average)",
            "c.copy_weights()"),
        Btn("paste_weights", "Paste Weights", "Paste the copied weights onto the selected vertices",
            "c.paste_weights()"),
    ]),
    ("Check", [
        Btn("validate", "Validate", "Validate: check the model before export (click an issue to select it)",
            "c.validate()"),
        Btn("uv_snapshot", "UV Snapshot", "UV Snapshot: write a UV layout PNG per material", "c.uv_snapshot()"),
        Btn("textures", "Textures", "Textures & UVs: material table, hero textures, UV tools and checks",
            "c.textures_window()"),
    ]),
    ("Animate", [
        Btn("animations", "Animations", "Animations: browse the hero's clips and preview them on the skeleton",
            "c.animations_window()"),
        Btn("bind_pose", "Bind Pose", "Bind Pose: remove the preview animation and return to the bind pose",
            "c.bind_pose()"),
    ]),
    ("Build", [
        Btn("build_mod", "Build Mod", "Build Mod: export, compile, pack and install the mod",
            "c.build_window()"),
        Btn("installed_mods", "Installed Mods", "Installed Mods: list and uninstall the mods in Deadlock",
            "c.mods_window()"),
    ]),
]


def all_buttons():
    return [b for _g, bs in LAYOUT for b in bs]


# --------------------------------------------------------------------------- helpers
def _batch():
    return bool(cmds.about(batch=True))


def _mel(cmd):
    return getattr(mel, "ev" + "al")(cmd)


def top_level():
    try:
        return _mel("$s = $gShelfTopLevel")
    except Exception:
        return "ShelfLayout"


def shelf_exists():
    return bool(cmds.shelfLayout(SHELF_NAME, exists=True))


def icon_path(name, hires=False):
    return os.path.join(ICON_DIR, "%s%s%s.png" % (ICON_PREFIX, name, "@2x" if hires else ""))


def icon_ref(name):
    """Bare file name when the module's icons folder is on XBMLANGPATH (portable saved shelf), else full path."""
    p = icon_path(name)
    on_path = os.path.normcase(os.path.normpath(ICON_DIR)) in [
        os.path.normcase(os.path.normpath(d)) for d in os.environ.get("XBMLANGPATH", "").split(os.pathsep) if d]
    if on_path:
        return os.path.basename(p)
    return p.replace("\\", "/") if os.path.isfile(p) else "commandButton.png"


def statement(stmt):
    return CALL + stmt


def _current(option):
    from . import commands
    try:
        return commands.get_option(option)
    except Exception:
        return None


def same_value(a, b):
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return a == b


def add_options_menu(parent, options, radio_groups=None):
    """Add the right-click items of a button to ``parent`` (popupMenu or menu)."""
    groups = radio_groups if radio_groups is not None else {}
    for o in options:
        if o.option and o.option not in groups:
            groups[o.option] = cmds.radioMenuItemCollection(parent=parent)
    done_sep = False
    for o in options:
        if o.option:
            cmds.menuItem(parent=parent, label=o.label, radioButton=same_value(_current(o.option), o.value),
                          collection=groups[o.option], command=statement(o.cmd), sourceType="python")
        else:
            if not done_sep and any(x.option for x in options):
                cmds.menuItem(parent=parent, divider=True)
                done_sep = True
            cmds.menuItem(parent=parent, label=o.label, command=statement(o.cmd), sourceType="python")


def _clear(shelf):
    for ch in cmds.shelfLayout(shelf, query=True, childArray=True) or []:
        try:
            cmds.deleteUI(ch)
        except Exception:
            pass


def _needs_rebuild():
    for k in cmds.shelfLayout(SHELF_NAME, query=True, childArray=True) or []:
        try:
            if cmds.objectTypeUI(k) != "shelfButton":
                continue
            tag = cmds.shelfButton(k, query=True, docTag=True) or ""
            if tag.startswith("Source2:"):
                return tag != "Source2:" + VERSION
        except Exception:
            continue
    return True       # no Source2 button inside: rebuild


# --------------------------------------------------------------------------- public API
def build_shelf(force=False, select=None, save=False):
    """Create the ``Source2`` shelf tab (or refresh it when its layout version is outdated / ``force``).

    A tab that already exists (loaded from a saved shelf file after a Maya restart) is left alone when it is
    up to date, so nothing is duplicated and user customisations survive.  Returns the shelf name or None (batch).
    """
    if _batch():
        return None
    created = False
    if shelf_exists():
        if not force and not _needs_rebuild():
            if select:
                _select()
            return SHELF_NAME
        _clear(SHELF_NAME)
    else:
        cmds.shelfLayout(SHELF_NAME, parent=top_level())
        created = True
    for gi, (_g, buttons) in enumerate(LAYOUT):
        if gi:
            cmds.separator(parent=SHELF_NAME, style="shelf", horizontal=False, width=12, height=34)
        for b in buttons:
            kw = dict(parent=SHELF_NAME, label=b.label, annotation=b.tip, image1=icon_ref(b.name),
                      style="iconOnly", command=statement(b.cmd), sourceType="python",
                      docTag="Source2:" + VERSION, noDefaultPopup=True, width=34, height=34,
                      enableCommandRepeat=False)
            if b.dbl:
                kw["doubleClickCommand"] = statement(b.dbl)
            btn = cmds.shelfButton(**kw)
            if b.options:
                add_options_menu(cmds.popupMenu(parent=btn, button=3), b.options)
    if select or (select is None and created):
        _select()
    if save:
        save_shelf_file()
    return SHELF_NAME


def _select():
    try:
        cmds.tabLayout(top_level(), edit=True, selectTab=SHELF_NAME)
    except Exception:
        traceback.print_exc()


def remove_shelf():
    """Delete the tab (plug-in unload).  A saved shelf file is not touched."""
    if _batch():
        return False
    if shelf_exists():
        cmds.deleteUI(SHELF_NAME, layout=True)
        return True
    return False


def shelf_file_path(directory=None):
    d = directory or cmds.internalVar(userShelfDir=True)
    return os.path.join(d, "shelf_%s.mel" % SHELF_NAME)


def save_shelf_file(directory=None):
    """Write the current shelf as ``shelf_Source2.mel`` (the user can then customise it like any shelf)."""
    if _batch():
        return None
    if not shelf_exists():
        build_shelf()
    path = shelf_file_path(directory)
    d = os.path.dirname(path)
    if not os.path.isdir(d):
        os.makedirs(d)
    _mel('saveShelf "%s" "%s"' % (SHELF_NAME, path[:-4].replace("\\", "/")))
    return path


def delete_shelf_file(directory=None):
    p = shelf_file_path(directory)
    if os.path.isfile(p):
        os.remove(p)
        return p
    return None


def build_when_ready():
    """Plug-in load: build as soon as Maya's UI is idle (shelves may not exist yet during startup)."""
    if _batch():
        return
    import maya.utils

    def go():
        try:
            build_shelf()
        except Exception:
            print(traceback.format_exc())
            cmds.warning("[Source2] shelf not built, see the Script Editor")
    maya.utils.executeDeferred(go)
