"""GUI scenario: the Source2 shelf tab, every pop-up window, and a mini end-to-end using only the button functions.

    python tools/maya_gui_run.py tests/gui/shelf.py --out research/gui/shelf

Screenshots: shelf_main (whole Maya window), shelf_zoom (2x crop of the shelf), win_* (each window), e2e_* (viewport).
"""
import os
import time

from maya import cmds

from source2_tools.ui import commands, qt, shelf, windows
from source2_tools.ui.qt import QtWidgets

MDL = os.path.join(REPO, "assets", "workshop_3708308652", "models", "sht", "syuki_fami.mdl")
WS = os.path.join(REPO, "build", "workspace")
if os.path.isdir(os.path.join(WS, "necro")):
    commands.workspace_dir = lambda: WS          # reuse the cached decompile instead of the user's settings folder


def settle(n=15):
    for _ in range(n):
        QtWidgets.QApplication.processEvents()
        time.sleep(0.04)
    cmds.refresh(force=True)


def check(cond, msg):
    log(("PASS " if cond else "FAIL ") + msg)
    return cond


def viewport(name):
    panel = cmds.getPanel(withFocus=True)
    if not panel or "modelPanel" not in panel:
        panel = cmds.getPanel(type="modelPanel")[0]
    settle(10)
    out = os.path.join(OUT, name + ".png")
    cmds.refresh(cv=True, fe="png", fn=out)
    log("viewport " + out)
    return panel


# ---------------------------------------------------------------- 1. shelf tab
shelf.build_shelf(select=True)
settle()
top = shelf.top_level()
check(shelf.shelf_exists(), "Source2 shelf exists")
check(cmds.tabLayout(top, query=True, selectTab=True) == "Source2", "Source2 tab is selected")
btns = [b for b in (cmds.shelfLayout("Source2", query=True, childArray=True) or [])
        if cmds.objectTypeUI(b) == "shelfButton"]
check(len(btns) == len(shelf.all_buttons()), "%d shelf buttons (expected %d)" % (len(btns), len(shelf.all_buttons())))
shelf.build_shelf()      # second call must not duplicate
check(len(cmds.shelfLayout("Source2", query=True, childArray=True) or []) > 0
      and len([t for t in cmds.tabLayout(top, query=True, childArray=True) if t == "Source2"]) == 1, "no duplicate tab")

shot("shelf_main")
sh_widget = qt.wrap_control(top)
pm = sh_widget.grab()
pm.save(os.path.join(OUT, "shelf_crop.png"), "PNG")
pm2 = pm.scaled(pm.width() * 2, pm.height() * 2, qt.Qt.KeepAspectRatio, qt.Qt.FastTransformation)
pm2.save(os.path.join(OUT, "shelf_zoom.png"), "PNG")
log("shelf widget size %dx%d" % (pm.width(), pm.height()))

# the saved-shelf path: write the shelf file to a scratch folder and make sure the file is produced
p = shelf.save_shelf_file(os.path.join(OUT, "shelf_file"))
check(bool(p) and os.path.isfile(p), "shelf file saved: %s" % p)

# ---------------------------------------------------------------- 2. hero picker (before anything is imported)
w = commands.import_hero_picker()
settle(30)
w.ed_search.setText("gra")
settle()
shot("win_hero_picker", w)
check(w.lst.count() >= 1, "hero picker lists %d hero(es) for 'gra'" % w.lst.count())
w.ed_search.setText("")
w.close()

# ---------------------------------------------------------------- 3. mini end-to-end
res = commands.import_hero("necro", log=log)
check(bool(res) and cmds.objExists(res["group"]), "Import Hero necro")
try:
    commands.hero_textures(log=log)
except Exception as e:  # noqa: BLE001
    log("hero textures skipped: %s" % e)
res = commands.import_model(MDL, fit=True, log=log)
check(bool(res) and len(res["meshes"]) > 0, "Import Model syuki_fami (%d meshes)" % len(res["meshes"]))
r = commands.fit_skeleton(log=log)
check(bool(r) and cmds.objExists(r["root"]) and r["fit"] is not None, "Fit Skeleton (auto-fit %s)" % (r and r["fit"] and r["fit"]["mapped"]))
b = commands.bind("retarget", log=log)
check(bool(b) and bool(b["group"]) and len(b["meshes"]) > 0, "Bind retarget -> %s" % (b and b["group"]))

# viewport setup
panel = cmds.getPanel(withFocus=True)
if not panel or "modelPanel" not in panel:
    panel = cmds.getPanel(type="modelPanel")[0]
cmds.modelEditor(panel, edit=True, displayAppearance="smoothShaded", displayTextures=True, joints=True, jointXray=True,
                 grid=False, polymeshes=True, displayLights="default", wireframeOnShaded=False)
cmds.select(b["meshes"] + [r["root"]], replace=True)
cmds.viewFit(fitFactor=0.9)
cmds.select(clear=True)
cmds.setAttr("persp.focalLength", 50)
cmds.lookThru(panel, "persp")
viewport("e2e_before_hide")

hh = commands.hide_helper_bones()
check(hh["count"] > 0 and hh["hidden"], "Hide Helper Bones: %d hidden: %s" % (hh["count"], ", ".join(hh["names"][:12])))
for n in ("weapon_target_hand_L_fit", "weapon_target_hand_L"):
    log("drawStyle %s = %s" % (n, cmds.getAttr(n + ".drawStyle")))
viewport("e2e_helpers_hidden")
issues = commands.validate(show=True)
log("validate: %s" % "; ".join("[%s] %s" % (s, m) for s, m, _c in issues))
settle(10)
shot("win_validate", windows._windows["validate"])
hh2 = commands.hide_helper_bones()
check(not hh2["hidden"], "Hide Helper Bones toggles back")
commands.hide_helper_bones()

# ---------------------------------------------------------------- 4. the other windows
for key, fn in (("animation", commands.animations_window), ("textures", commands.textures_window),
                ("rig", commands.rig_window), ("build", commands.build_window), ("mods", commands.mods_window),
                ("settings", commands.settings)):
    try:
        win = fn()
        settle(20)
        shot("win_" + key, win)
        check(win.isVisible(), "window %s opens (%dx%d)" % (key, win.width(), win.height()))
    except Exception:
        import traceback
        log("FAIL window %s\n%s" % (key, traceback.format_exc()))

# the Hub (docked panel) still works from the shelf
try:
    hub = commands.hub()
    settle(20)
    shot("win_hub", hub)
except Exception:
    import traceback
    log("FAIL hub\n%s" % traceback.format_exc())

shot("shelf_main_end")
windows.close_all()
