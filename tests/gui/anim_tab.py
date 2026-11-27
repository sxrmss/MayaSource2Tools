"""GUI scenario: import Graves, use the Animation tab to load clips and screenshot the viewport at several frames.

    python tools\\maya_gui_run.py tests\\gui\\anim_tab.py --out research\\gui\\anim_tab
"""
import os
import time
import traceback

from maya import cmds
from source2_tools.ui import panel as pm
from source2_tools.ui.qt import QtWidgets
from source2_tools.maya_io import hero_workflow as hw, anim

CODE = "necro"
CLIPS = os.environ.get("S2_ANIM_CLIPS", "weapon_stand_idle,weapon_run_n,ability_gravestone,melee_hit").split(",")
FRAMES = 3


def pump(n=5):
    for _ in range(n):
        QtWidgets.QApplication.processEvents()


def frame_camera(distance=330, height=110, azim=35):
    import math
    cam = "persp"
    a = math.radians(azim)
    cmds.setAttr(cam + ".translate", math.sin(a) * distance, height + 30, math.cos(a) * distance)
    cmds.viewPlace  # noqa: B018 (keeps flake quiet)
    aim = cmds.spaceLocator(name="_aim")[0]
    cmds.xform(aim, ws=True, t=(0, height, 0))
    c = cmds.aimConstraint(aim, cam, aimVector=(0, 0, -1), upVector=(0, 1, 0), worldUpType="vector",
                           worldUpVector=(0, 1, 0))
    cmds.delete(c)
    cmds.delete(aim)
    cmds.setAttr(cam + ".focalLength", 35)


def setup_viewport():
    panel = cmds.getPanel(withFocus=True)
    if not panel or cmds.getPanel(typeOf=panel) != "modelPanel":
        panel = cmds.getPanel(type="modelPanel")[0]
    cmds.modelEditor(panel, edit=True, displayAppearance="smoothShaded", displayTextures=True, grid=True,
                     displayLights="default", joints=False, jointXray=False, nurbsCurves=False, locators=False)
    return panel


def vp_shot(name, panel, w=900, h=900):
    """Viewport capture through playblast of the current frame (reliable for GL viewports)."""
    t = cmds.currentTime(q=True)
    path = os.path.join(OUT, name)
    cmds.playblast(frame=[t], format="image", compression="png", completeFilename=path + ".png", viewer=False,
                   forceOverwrite=True, showOrnaments=False, percent=100, widthHeight=(w, h), offScreen=False,
                   editorPanelName=panel)
    log("vp " + path + ".png")


try:
    p = pm.show_panel()
    pump(20)
    ws = pm.workspace_dir()
    t0 = time.time()
    res = hw.import_hero(CODE, ws, log=log)
    log("import_hero %.1fs group=%s root=%s" % (time.time() - t0, res["group"], res["root"]))
    try:
        from source2_tools.maya_io import textures
        tr = textures.load_hero_textures(res["group"], log=log)
        log("textures: %s assigned, %s missing" % (len(tr.get("assigned", [])), len(tr.get("missing", []))))
    except Exception:
        log("textures failed (continuing untextured):\n" + traceback.format_exc())
    vp = setup_viewport()
    frame_camera()
    cmds.refresh(force=True)

    w = pm._panel if getattr(pm, "_panel", None) is not None else p
    tab = None
    for i in range(w.tabs.count()):
        if w.tabs.tabText(i) == "Animation":
            w.tabs.setCurrentIndex(i)
            tab = w.tabs.widget(i)
    log("animation tab: %r" % (tab,))
    tab.refresh_targets()
    pump()
    log("targets: %s" % [t[0] for t in tab._targets])
    log("clips listed: %d" % len(tab._clips))
    pm_w = tab.window()
    pm_w.resize(520, 1000)
    pump()
    shot("00_tab", pm_w)
    vp_shot("00_bind", vp)

    for name in CLIPS:
        tab.ed_filter.setText(name)
        pump()
        # select the exact item
        for r in range(tab.lst.count()):
            if tab.lst.item(r).data(0x100) == name:
                tab.lst.setCurrentRow(r)
        assert tab.selected_clip() == name, (name, tab.selected_clip())
        t0 = time.time()
        tab.load_selected()
        pump(10)
        n = int(cmds.playbackOptions(q=True, max=True))
        log("== %s loaded in %.1fs, frames 1..%d, fps unit %s" % (name, time.time() - t0, n, cmds.currentUnit(q=True, time=True)))
        w.tabs.setCurrentWidget(tab)
        pump(10)
        shot("tab_%s" % name, pm_w)
        for k in range(FRAMES):
            f = 1 + int(round(k * (n - 1) / float(max(FRAMES - 1, 1))))
            cmds.currentTime(f)
            cmds.refresh(force=True)
            vp_shot("%s_f%03d" % (name, f), vp)
    # rotation-only mode on the last clip + strip root motion
    tab.rb_rot.setChecked(True)
    pump(10)
    cmds.currentTime(1 + (n - 1) // 2)
    vp_shot("%s_rotation_only" % CLIPS[-1], vp)
    tab.rb_game.setChecked(True)
    pump(10)
    # playback + playblast smoke
    tab.play()
    time.sleep(0.5)
    pump(10)
    tab.stop()
    log("played to frame %s" % cmds.currentTime(q=True))
    tab.bind_pose()
    pump()
    cmds.currentTime(1)
    vp_shot("99_after_bind_pose", vp)
    log("curves after bind: %d" % len(cmds.ls(type="animCurve") or []))
except Exception:
    log("SCENARIO ERROR\n" + traceback.format_exc())
