"""GUI smoke test of an UNZIPPED RELEASE (run with S2_REPO=<unzipped release folder>):
plugin loads from the release, shelf builds, bundled Source2Viewer is found, a hero imports end to end."""
import os
import tempfile

from maya import cmds

import source2_tools
from source2_tools.pipeline import paths
from source2_tools.ui import commands, shelf


def check(cond, msg):
    log(("PASS " if cond else "FAIL ") + msg)


check(os.path.normcase(source2_tools.__file__).startswith(os.path.normcase(REPO)), "code loaded from release: %s" % source2_tools.__file__)
shelf.build_shelf(select=True)
check(shelf.shelf_exists(), "shelf built")
s2v = paths.find_source2viewer()
check(bool(s2v) and os.path.normcase(REPO) in os.path.normcase(s2v), "bundled Source2Viewer found: %s" % s2v)
check(bool(paths.find_deadlock()) and bool(paths.find_cs2()), "Deadlock + CS2 auto-detected")
ws = tempfile.mkdtemp(prefix="s2_release_ws_")
commands.workspace_dir = lambda: ws          # fresh workspace: forces a real decompile with the bundled CLI
res = commands.import_hero("necro", log=log)
check(bool(res) and cmds.objExists(res["group"]), "Import Hero necro with bundled tools")
shot("release_main")
