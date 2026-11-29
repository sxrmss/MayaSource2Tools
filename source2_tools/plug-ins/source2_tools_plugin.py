"""Source2 Tools for Maya - plug-in entry point (API 1.0 file translators + Source2 menu + shelf).

Registers (unique names, so they don't clash with other installed translators):
    "Source2 DMX"  .dmx  import + export
    "Source SMD"   .smd  import + export
    "Source1 MDL"  .mdl  import only
All real work is delegated to ``source2_tools.maya_io``; file parsing to ``source2_tools.formats``.
"""
from __future__ import print_function

import os
import sys
import traceback

import maya.OpenMaya as om1
import maya.OpenMayaMPx as ompx
from maya import cmds

PLUGIN_VENDOR = "Source2 Tools"


def _ensure_paths(plugin_dir=None):
    """Make ``source2_tools`` importable even when the plug-in is loaded without the .mod file."""
    try:
        here = plugin_dir or os.path.dirname(os.path.abspath(__file__))
    except NameError:  # Maya execs plug-in source without __file__ on some versions
        here = plugin_dir
    if not here:
        return
    scripts = os.path.normpath(os.path.join(here, "..", "scripts"))
    if os.path.isdir(scripts) and scripts not in sys.path:
        sys.path.insert(0, scripts)


_ensure_paths()

try:
    from source2_tools import __version__ as PLUGIN_VERSION
except ImportError:
    PLUGIN_VERSION = "0"


# --------------------------------------------------------------------------- loading helpers
def _format_loader(ext):
    """Return callable(path) -> scene.Scene for a file extension, or raise ImportError."""
    import importlib
    table = {
        ".dmx": ("source2_tools.formats.dmx_model", ("load_scene",)),
        ".smd": ("source2_tools.formats.smd", ("read_smd", "load_scene")),
        ".mdl": ("source2_tools.formats.mdl", ("load_scene",)),
    }
    mod_name, funcs = table[ext]
    mod = importlib.import_module(mod_name)
    for f in funcs:
        fn = getattr(mod, f, None)
        if fn:
            return fn
    raise ImportError("%s has none of %s" % (mod_name, funcs))


def _format_saver(ext):
    """Return callable(scene, path) for a file extension, or raise ImportError."""
    import importlib
    if ext == ".dmx":
        mod = importlib.import_module("source2_tools.formats.dmx_model")
        return lambda scene, path: mod.save_scene(scene, path)
    if ext == ".smd":
        mod = importlib.import_module("source2_tools.formats.smd")
        return lambda scene, path: mod.write_smd(path, scene)
    raise ImportError("no writer for " + ext)


def do_import(path, option_string):
    from source2_tools.maya_io import importer, parse_options
    ext = os.path.splitext(path)[1].lower()
    opts = parse_options(option_string)
    scene = _format_loader(ext)(path)
    if not opts.get("name"):
        opts["name"] = os.path.splitext(os.path.basename(path))[0]
    return importer.import_scene(scene, opts)


def do_export(path, option_string, selection_only):
    from source2_tools.maya_io import exporter, parse_options
    ext = os.path.splitext(path)[1].lower()
    opts = parse_options(option_string)
    opts["selection"] = bool(selection_only) or bool(opts.get("selection", False))
    scene = exporter.export_scene(None, opts)
    scene.source_path = path
    for w in getattr(scene, "warnings", []):
        om1.MGlobal.displayWarning("[Source2] " + w)
    _format_saver(ext)(scene, path)
    return scene


# --------------------------------------------------------------------------- translators
class _Base(ompx.MPxFileTranslator):
    NAME = ""
    EXT = ""
    CAN_READ = True
    CAN_WRITE = False
    OPTS_SCRIPT = ""
    DEFAULT_OPTS = ""

    def haveReadMethod(self):
        return self.CAN_READ

    def haveWriteMethod(self):
        return self.CAN_WRITE

    def canBeOpened(self):
        return False

    def defaultExtension(self):
        return self.EXT

    def filter(self):
        return "*." + self.EXT

    def identifyFile(self, fileObject, buf, size):
        if fileObject.fullName().lower().endswith("." + self.EXT):
            return ompx.MPxFileTranslator.kIsMyFileType
        return ompx.MPxFileTranslator.kNotMyFileType

    def reader(self, fileObject, optionString, accessMode):
        try:
            path = fileObject.expandedFullName().replace("\\", "/")
            do_import(path, optionString)
        except Exception:
            traceback.print_exc()
            om1.MGlobal.displayError("[Source2] import failed: %s" % traceback.format_exc().splitlines()[-1])
            raise

    def writer(self, fileObject, optionString, accessMode):
        try:
            path = fileObject.expandedFullName().replace("\\", "/")
            sel = accessMode == ompx.MPxFileTranslator.kExportActiveAccessMode
            do_export(path, optionString, sel)
        except Exception:
            traceback.print_exc()
            om1.MGlobal.displayError("[Source2] export failed: %s" % traceback.format_exc().splitlines()[-1])
            raise


class DmxTranslator(_Base):
    NAME = "Source2 DMX"
    EXT = "dmx"
    CAN_WRITE = True
    OPTS_SCRIPT = "Source2DmxTranslatorOpts"
    DEFAULT_OPTS = "skeleton=1;skin=1;merge=0;lock_normals=1;textures=1;selection=0"

    @classmethod
    def creator(cls):
        return ompx.asMPxPtr(cls())


class SmdTranslator(_Base):
    NAME = "Source SMD"
    EXT = "smd"
    CAN_WRITE = True
    OPTS_SCRIPT = "Source2SmdTranslatorOpts"
    DEFAULT_OPTS = "skeleton=1;skin=1;merge=0;lock_normals=1;textures=1;selection=0"

    @classmethod
    def creator(cls):
        return ompx.asMPxPtr(cls())


class MdlTranslator(_Base):
    NAME = "Source1 MDL"
    EXT = "mdl"
    OPTS_SCRIPT = "Source2MdlTranslatorOpts"
    DEFAULT_OPTS = "skeleton=1;skin=1;merge=0;lock_normals=1;textures=1"

    @classmethod
    def creator(cls):
        return ompx.asMPxPtr(cls())


TRANSLATORS = (DmxTranslator, SmdTranslator, MdlTranslator)


# --------------------------------------------------------------------------- lifecycle
def initializePlugin(mobject):
    plugin = ompx.MFnPlugin(mobject, PLUGIN_VENDOR, PLUGIN_VERSION, "Any")
    try:
        _ensure_paths(plugin.loadPath())
    except Exception:
        pass
    done = []
    try:
        for T in TRANSLATORS:
            plugin.registerFileTranslator(T.NAME, "", T.creator, T.OPTS_SCRIPT, T.DEFAULT_OPTS, True)
            done.append(T.NAME)
    except Exception:
        for n in reversed(done):
            try:
                plugin.deregisterFileTranslator(n)
            except Exception:
                pass
        raise
    try:
        from source2_tools.ui import menu
        menu.build_menu()
    except Exception:
        om1.MGlobal.displayWarning("[Source2] menu not built: %s" % traceback.format_exc().splitlines()[-1])
    try:
        from source2_tools.ui import shelf
        shelf.build_when_ready()
    except Exception:
        om1.MGlobal.displayWarning("[Source2] shelf not built: %s" % traceback.format_exc().splitlines()[-1])
    try:
        from source2_tools.ui import update
        update.check_on_startup()
    except Exception:
        pass


def uninitializePlugin(mobject):
    plugin = ompx.MFnPlugin(mobject)
    try:
        from source2_tools.ui import menu
        menu.remove_menu()
    except Exception:
        pass
    try:
        from source2_tools.ui import shelf
        shelf.remove_shelf()
    except Exception:
        pass
    try:
        from source2_tools.ui import windows
        windows.close_all()
    except Exception:
        pass
    try:
        from source2_tools.ui import panel
        panel.close_panel()
    except Exception:
        pass
    for T in TRANSLATORS:
        try:
            plugin.deregisterFileTranslator(T.NAME)
        except Exception as e:
            om1.MGlobal.displayError("[Source2] deregister %s failed: %s" % (T.NAME, e))
