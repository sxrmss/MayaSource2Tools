"""GUI scenario: Textures & UVs tab on Graves + a GMod model (run with tools/maya_gui_run.py)."""
import os
import traceback

from maya import cmds

from source2_tools.maya_io import hero_workflow as hw
from source2_tools.maya_io import textures as tx
from source2_tools.ui import panel

WS = os.path.join(REPO, "build", "workspace")
MDL = os.path.join(REPO, "assets", "workshop_3708308652", "models", "sht", "syuki_fami.mdl")


def step(name, fn):
    try:
        r = fn()
        log("OK %s" % name)
        return r
    except Exception:
        log("FAIL %s\n%s" % (name, traceback.format_exc()))
        return None


def blast(name):
    """Offscreen render of the 3D viewport (independent of whatever window is on top)."""
    cmds.refresh(force=True)
    panels = cmds.getPanel(type="modelPanel") or []
    panel = [p for p in panels if cmds.modelEditor(p, q=True, activeView=True)] or panels[:1]
    path = os.path.join(OUT, name + ".png")
    base = os.path.join(OUT, name + "_pb")
    kw = dict(frame=[1], format="image", compression="png", filename=base, widthHeight=[1800, 1800], percent=100,
              viewer=False, showOrnaments=False, forceOverwrite=True)
    if panel:
        kw["editorPanelName"] = panel[0]
    res = cmds.playblast(**kw)
    log("playblast -> %r" % (res,))
    import glob
    from source2_tools.ui.qt import QtGui, QtCore
    for f in glob.glob(base + "*.png"):
        img = QtGui.QImage(f)
        # crop to the non-white content (+ margin) so the model fills the picture
        minx = miny = 10 ** 9
        maxx = maxy = -1
        for y in range(0, img.height(), 2):
            for x in range(0, img.width(), 2):
                c = img.pixelColor(x, y)
                if c.alpha() > 20 and (c.red() < 250 or c.green() < 250 or c.blue() < 250):
                    minx, maxx = min(minx, x), max(maxx, x)
                    miny, maxy = min(miny, y), max(maxy, y)
        if maxx > 0:
            m = 30
            r = QtCore.QRect(max(minx - m, 0), max(miny - m, 0), min(maxx - minx + 2 * m, img.width()),
                             min(maxy - miny + 2 * m, img.height()))
            img = img.copy(r)
        img.save(path, "PNG")
        os.remove(f)
        log("viewport %s" % path)
        break


def frame(nodes):
    cmds.select(nodes, replace=True)
    cmds.viewFit(fitFactor=0.9)
    cmds.select(clear=True)
    cmds.refresh(force=True)


panel_obj = panel.show_panel()
w = getattr(panel, "_panel", None) or panel_obj
hero = step("import hero", lambda: hw.import_hero("necro", WS, log=log))
if hero:
    w.state["hero_group"] = hero["group"]
custom = step("import custom", lambda: hw.import_custom_model(MDL, hero["group"], log=log))
if custom:
    w.state["custom_group"] = custom["group"]
cmds.modelEditor(cmds.getPanel(withFocus=True) or "modelPanel4", edit=True, displayTextures=True,
                 displayAppearance="smoothShaded")
for p in cmds.getPanel(type="modelPanel") or []:
    try:
        cmds.modelEditor(p, edit=True, displayTextures=True, displayAppearance="smoothShaded")
    except Exception:
        pass

tab = None
for i in range(w.tabs.count()):
    if w.tabs.tabText(i).replace("&&", "&") == "Textures & UVs":
        w.tabs.setCurrentIndex(i)
        tab = w.tabs.widget(i)
log("tab: %r" % tab)
w.resize(520, 900) if w.window() is w else None

res = step("hero textures", lambda: tx.load_hero_textures(hero["group"], log=log))
if res:
    log("hero textures: %d assigned, %d missing: %s" % (len(res["assigned"]), len(res["missing"]), res["missing"][:6]))
    log("example: %r" % (res["assigned"][:2],))

# materials page: custom model
cmds.select(custom["meshes"], replace=True)
tab.scope.setCurrentIndex(1)
tab.refresh()
tab.sub.setCurrentIndex(0)
shot("01_tab_materials", w)

# hero viewport (custom model hidden so the hero textures can be seen)
cmds.hide(custom["group"])
frame(hero["meshes"])
blast("02_viewport_hero_textured")
tab.sub.setCurrentIndex(1)
tab._find_hero()
shot("03_tab_hero_reference", w)

# custom model viewport
cmds.hide(hero["group"])
cmds.showHidden(custom["group"])
frame(custom["meshes"])
blast("04_viewport_custom_textured")

# UV editor
tab.sub.setCurrentIndex(2)
tab.table.selectRow(0)
tab._uv_editor()
cmds.refresh(force=True)
try:
    log("uv panels: %r" % (cmds.getPanel(scriptType="polyTexturePlacementPanel"),))
    log("uv windows: %r" % ([w_ for w_ in (cmds.lsUI(windows=True) or []) if "UV" in w_ or "exture" in w_],))
    log("workspaceControls: %r" % ([w_ for w_ in (cmds.lsUI(type="workspaceControl") or []) if "UV" in w_ or "exture" in w_],))
except Exception:
    log(traceback.format_exc())
try:
    from source2_tools.ui import qt
    uvw = None
    for nm in (cmds.getPanel(scriptType="polyTexturePlacementPanel") or []) + ["polyTexturePlacementPanel1Window", "UVEditor"]:
        uvw = qt.wrap_control(nm)
        if uvw is not None:
            log("uv widget via %s" % nm)
            break
    log("uv panel widget: %r window=%r" % (uvw, uvw.window() if uvw else None))
    if uvw is not None:
        win = uvw.window()
        log("UV editor window opened: %r" % win)
except Exception:
    log(traceback.format_exc())
shot("05_tab_uv", w)

# snapshot
tab.chk_all.setChecked(True)
tab.panel.run("UV snapshot", lambda: None)
files = []
try:
    out = os.path.join(OUT, "uv")
    for r in tab.rows[:2]:
        files.append(tx.uv_snapshot(r, out, 2048, True, "white"))
except Exception:
    log(traceback.format_exc())
log("snapshots: %r" % files)
try:
    from source2_tools.ui.qt import QtGui
    for k, f in enumerate(files[:2]):
        img = QtGui.QImage(f)
        bg = QtGui.QImage(img.size(), QtGui.QImage.Format_ARGB32)
        bg.fill(QtGui.QColor("#303030"))
        pp = QtGui.QPainter(bg)
        pp.drawImage(0, 0, img)
        pp.end()
        bg.scaled(1024, 1024).save(os.path.join(OUT, "05_uv_snapshot_%d.png" % k), "PNG")
except Exception:
    log(traceback.format_exc())

# checker
cmds.select(clear=True)
tab._toggle_checker_force = None
tx.checker_on(tab.all_shaders())
tab._refresh_checker_button()
frame(custom["meshes"])
blast("06_viewport_checker")
shot("06_tab_uv_checker", w)
tx.checker_off(tab.all_shaders())
tab._refresh_checker_button()

# checks
tab.sub.setCurrentIndex(3)
cmds.select(custom["meshes"], replace=True)
tab.refresh()
tab._check_all()
shot("07_tab_checks", w)
log("checks: %r" % [(i.code, i.level, i.count) for i in tab._check_items])
