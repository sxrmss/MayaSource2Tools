"""Source2 Tools installer.

Inside Maya (drag-and-drop or ``install_in_maya()``): writes ``source2_tools.mod`` into the user's
``Documents/maya/modules`` folder, then loads the plug-in and turns on auto-load.

    dev mode   (default when run from a git checkout): the .mod points at this repo's source2_tools folder
    user mode  (mode="copy"): the module folder is copied to Documents/maya/modules/source2_tools first

Outside Maya:  python install.py [--copy] [--uninstall]
"""
from __future__ import print_function

import os
import shutil
import sys

MOD_NAME = "source2_tools"
PLUGIN_FILE = "source2_tools_plugin.py"

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_ROOT = os.path.dirname(HERE)           # .../source2_tools  (contains plug-ins, scripts, icons)


def _module_version():
    import re
    try:
        with open(os.path.join(MODULE_ROOT, "scripts", "source2_tools", "__init__.py")) as fh:
            return re.search(r'__version__\s*=\s*"([^"]+)"', fh.read()).group(1)
    except (OSError, AttributeError):
        return "0"


MOD_VERSION = _module_version()

_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "install", "tests", ".git")


def _documents_dir():
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            # CSIDL_PERSONAL = 5 (resolves OneDrive-redirected Documents)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                return buf.value
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def maya_modules_dir():
    """Version independent user modules folder: <Documents>/maya/modules."""
    try:
        from maya import cmds
        pref = cmds.internalVar(userPrefDir=True)          # .../maya/<ver>/prefs
        base = os.path.dirname(os.path.dirname(os.path.normpath(pref)))
        return os.path.join(base, "modules")
    except Exception:
        env = os.environ.get("MAYA_APP_DIR")
        base = env if env else os.path.join(_documents_dir(), "maya")
        return os.path.join(base, "modules")


def mod_text(module_path):
    p = module_path.replace("\\", "/")
    return ("+ %s %s %s\n"
            "MAYA_PLUG_IN_PATH +:= plug-ins\n"
            "MAYA_SCRIPT_PATH +:= scripts\n"
            "PYTHONPATH +:= scripts\n"
            "XBMLANGPATH +:= icons\n") % (MOD_NAME, MOD_VERSION, p)


def install_files(mode="dev", modules_dir=None):
    """Write the .mod (and copy the module in 'copy' mode).  Returns (mod_file, module_path)."""
    modules_dir = modules_dir or maya_modules_dir()
    if not os.path.isdir(modules_dir):
        os.makedirs(modules_dir)
    if mode == "copy":
        target = os.path.join(modules_dir, MOD_NAME)
        if os.path.abspath(target) != os.path.abspath(MODULE_ROOT):
            if os.path.isdir(target):
                shutil.rmtree(target)
            shutil.copytree(MODULE_ROOT, target, ignore=_IGNORE)
        module_path = target
    else:
        module_path = MODULE_ROOT
    mod_file = os.path.join(modules_dir, MOD_NAME + ".mod")
    with open(mod_file, "w") as fh:
        fh.write(mod_text(module_path))
    return mod_file, module_path


def uninstall_files(modules_dir=None):
    modules_dir = modules_dir or maya_modules_dir()
    removed = []
    mod_file = os.path.join(modules_dir, MOD_NAME + ".mod")
    if os.path.isfile(mod_file):
        os.remove(mod_file)
        removed.append(mod_file)
    copy = os.path.join(modules_dir, MOD_NAME)
    if os.path.isdir(copy) and os.path.abspath(copy) != os.path.abspath(MODULE_ROOT):
        shutil.rmtree(copy)
        removed.append(copy)
    return removed


def install_in_maya(mode=None, shelf=True):
    """Install from inside Maya: files, sys.path, load plug-in, autoload, and (``shelf=True``) the Source2 shelf
    tab saved as a real shelf file (``shelf_Source2.mel``) that the user can customise."""
    from maya import cmds
    import maya.api.OpenMaya as om
    if mode is None:
        mode = "dev" if os.path.isdir(os.path.join(os.path.dirname(MODULE_ROOT), ".git")) else "copy"
    if _plugin_known() and cmds.pluginInfo(PLUGIN_FILE, query=True, loaded=True):
        try:
            cmds.unloadPlugin(PLUGIN_FILE)
        except Exception:
            raise RuntimeError("Source2 Tools plug-in is loaded and cannot be unloaded; restart Maya and retry.")
    mod_file, module_path = install_files(mode)
    scripts = os.path.join(module_path, "scripts")
    plug = os.path.join(module_path, "plug-ins", PLUGIN_FILE)
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    # make the current session see the module without a restart
    cur = os.environ.get("MAYA_PLUG_IN_PATH", "")
    pdir = os.path.dirname(plug)
    if pdir not in cur.split(os.pathsep):
        os.environ["MAYA_PLUG_IN_PATH"] = pdir + (os.pathsep + cur if cur else "")
    cmds.loadPlugin(plug, quiet=True)
    cmds.pluginInfo(PLUGIN_FILE, edit=True, autoload=True)
    try:
        cmds.pluginInfo(savePluginPrefs=True)
    except Exception:
        pass
    msg = "Source2 Tools installed (%s mode).\nModule file: %s\nModule path: %s" % (mode, mod_file, module_path)
    om.MGlobal.displayInfo(msg)
    if not cmds.about(batch=True):
        cmds.confirmDialog(title="Source2 Tools", message=msg, button=["OK"])
    return mod_file


def uninstall_shelf():
    """Inside Maya: remove the Source2 shelf tab and its saved shelf file."""
    from source2_tools.ui import shelf as s2shelf
    s2shelf.remove_shelf()
    return s2shelf.delete_shelf_file()


def uninstall_in_maya():
    """Inside Maya: turn off auto-load, remove the shelf, the .mod file and the copied module folder.
    The plug-in stays loaded until Maya restarts (its files can't be unloaded mid-session reliably)."""
    from maya import cmds
    try:
        cmds.pluginInfo(PLUGIN_FILE, edit=True, autoload=False)
        cmds.pluginInfo(savePluginPrefs=True)
    except Exception:
        pass
    try:
        uninstall_shelf()
    except Exception:
        pass
    removed = uninstall_files()
    msg = "Source2 Tools removed. Restart Maya to finish.\n" + ("\n".join(removed) or "(no installed files found)")
    if not cmds.about(batch=True):
        cmds.confirmDialog(title="Source2 Tools", message=msg, button=["OK"])
    return removed


def _plugin_known():
    from maya import cmds
    return PLUGIN_FILE in (cmds.pluginInfo(query=True, listPlugins=True) or [])


def onMayaDroppedPythonFile(*_args):
    """Called by Maya when this .py file is dropped on the viewport."""
    install_in_maya()


if __name__ == "__main__":
    args = sys.argv[1:]
    unknown = [a for a in args if a not in ("--copy", "--uninstall")]
    if unknown:
        print(__doc__)
        sys.exit("unknown option(s): %s" % " ".join(unknown))
    if "--uninstall" in args:
        print("removed:", uninstall_files())
    else:
        print("installed:", install_files("copy" if "--copy" in args else "dev"))
