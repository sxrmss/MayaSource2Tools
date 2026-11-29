"""GUI scenario: the screenshots used by README.md (one per feature, real workflow on Graves + a GMod model).

    python tools/maya_gui_run.py tests/gui/readme_shots.py --out research/gui/readme
    python tools/readme_images.py research/gui/readme       # resize / compress into images/
"""
import glob
import os
import time
import traceback

from maya import cmds

from source2_tools.maya_io import textures as tx
from source2_tools.ui import commands, qt, shelf, windows
from source2_tools.ui.qt import QtCore, QtGui, QtWidgets

# Rem (familiar) <- a free low-poly FBX character (assets/pink_deltarune, not in the repo)
HERO = "familiar"
MDL = os.path.join(REPO, "assets", "pink_deltarune", "source", "deltarune pink.fbx")
WS = os.path.join(REPO, "build", "workspace")
if os.path.isdir(os.path.join(WS, HERO)):
    commands.workspace_dir = lambda: WS


def settle(n=15):
    for _ in range(n):
        QtWidgets.QApplication.processEvents()
        time.sleep(0.04)
    cmds.refresh(force=True)


def step(name, fn):
    try:
        r = fn()
        log("OK   %s" % name)
        return r
    except Exception:
        log("FAIL %s\n%s" % (name, traceback.format_exc()))
        return None


def _sanitise(w):
    """Screenshots go into the public README: hide local folders / user names in line edits."""
    import re
    for ed in w.findChildren(QtWidgets.QLineEdit):
        t = ed.text()
        if ":\\" in t or ":/" in t:
            t = t.replace("/", "\\")
            t = re.sub(r"^.*\\build\\workspace", r"%APPDATA%\\source2_tools\\workspace", t)
            t = re.sub(r"^[A-Za-z]:\\Users\\[^\\]+\\AppData\\Roaming", r"%APPDATA%", t)
            t = re.sub(r"^[A-Za-z]:\\Users\\[^\\]+", r"%USERPROFILE%", t)
            ed.setText(t)


def win_shot(name, w, size=None):
    if size:
        w.resize(*size)
    settle(20)
    _sanitise(w)
    settle(5)
    shot(name, w)


def model_panel():
    panels = cmds.getPanel(type="modelPanel") or []
    act = [p for p in panels if cmds.modelEditor(p, q=True, activeView=True)]
    return (act or panels)[0]


def view(joints=False, xray=False, textures=True):
    cmds.modelEditor(model_panel(), edit=True, displayAppearance="smoothShaded", displayTextures=textures,
                     joints=joints, jointXray=xray, grid=False, displayLights="default", wireframeOnShaded=False,
                     locators=False, nurbsCurves=False, manipulators=False, selectionHiliteDisplay=False)


def frame(nodes, rot=(-4, 28, 0)):
    cmds.setAttr("persp.rotate", *rot)
    cmds.setAttr("persp.focalLength", 50)
    cmds.select(nodes, replace=True)
    cmds.viewFit("persp", fitFactor=0.92)
    cmds.select(clear=True)
    cmds.refresh(force=True)


def blast(name, size=1600, keep_selection=False):
    """Offscreen render of the 3D viewport, cropped to the model (background = gradient, sampled per row)."""
    if not keep_selection:
        cmds.select(clear=True)
    cmds.refresh(force=True)
    base = os.path.join(OUT, name + "_pb")
    cmds.playblast(frame=[cmds.currentTime(q=True)], format="image", compression="png", filename=base,
                   widthHeight=[size, size], percent=100, viewer=False, showOrnaments=False, forceOverwrite=True,
                   editorPanelName=model_panel())
    for f in glob.glob(base + "*.png"):
        img = QtGui.QImage(f)
        minx = miny = 10 ** 9
        maxx = maxy = -1
        for y in range(0, img.height(), 3):
            bgc = img.pixelColor(2, y)
            for x in range(0, img.width(), 3):
                c = img.pixelColor(x, y)
                if abs(c.red() - bgc.red()) + abs(c.green() - bgc.green()) + abs(c.blue() - bgc.blue()) > 24:
                    minx, maxx = min(minx, x), max(maxx, x)
                    miny, maxy = min(miny, y), max(maxy, y)
        if maxx > 0:
            m = 40
            img = img.copy(QtCore.QRect(max(minx - m, 0), max(miny - m, 0), maxx - minx + 2 * m, maxy - miny + 2 * m))
        img.save(os.path.join(OUT, name + ".png"), "PNG")
        os.remove(f)
        log("blast %s" % name)
        break


# ------------------------------------------------------------------ shelf
shelf.build_shelf(select=True)
settle()
top = shelf.top_level()
pm = qt.wrap_control(top).grab()
pm.save(os.path.join(OUT, "shelf.png"), "PNG")

# ------------------------------------------------------------------ import hero
w = commands.import_hero_picker()
settle(30)
w.ed_search.setText("rem")
win_shot("hero_picker", w)
w.close()
hero = step("import hero", lambda: commands.import_hero(HERO, log=log))
step("hero textures", lambda: commands.hero_textures(log=log))
view()
frame([hero["group"]])
blast("hero_imported")

# ------------------------------------------------------------------ import your model (next to the hero)
custom = step("import model", lambda: commands.import_model(MDL, fit=True, log=log))


def cull_outline_shells():
    for sh in cmds.ls(type="mesh", long=True) or []:
        if "border" in sh.lower():
            cmds.setAttr(sh + ".backfaceCulling", 3)


cull_outline_shells()
cmds.setAttr(hero["group"] + ".translateX", -70)
frame([hero["group"], custom["group"]], rot=(-4, 0, 0))
blast("model_next_to_hero")
cmds.setAttr(hero["group"] + ".translateX", 0)
cmds.hide(hero["group"])

# ------------------------------------------------------------------ fit skeleton
fit = step("fit skeleton", lambda: commands.fit_skeleton(log=log))
step("hide helpers", commands.hide_helper_bones)
view(joints=True, xray=True)
cmds.modelEditor(model_panel(), edit=True, xray=True)
frame([custom["group"]])
blast("skeleton_fitted")
cmds.modelEditor(model_panel(), edit=True, xray=False)
rw = step("rig window", commands.rig_window)
if rw:
    win_shot("rig_window", rw, (600, 1050))

# ------------------------------------------------------------------ bind + weights
b = step("bind", lambda: commands.bind("retarget", log=log))
cull_outline_shells()
view()
def weight_heatmap(meshes, pick):
    """Duplicate the skinned meshes with vertex colours = weight of one joint (blue 0 -> red 1)."""
    import maya.api.OpenMaya as om
    import maya.api.OpenMayaAnim as oma
    dups, joint = [], None
    for m in meshes:
        sc = cmds.ls(cmds.listHistory(m) or [], type="skinCluster")
        if not sc:
            continue
        infs = cmds.skinCluster(sc[0], q=True, influence=True) or []
        cand = [i for i in infs if pick(i)]
        sel = om.MSelectionList()
        sel.add(sc[0])
        fn = oma.MFnSkinCluster(sel.getDependNode(0))
        shape = cmds.listRelatives(m, shapes=True, noIntermediate=True, fullPath=True)[0]
        sel.add(shape)
        dag = sel.getDagPath(1)
        n = om.MFnMesh(dag).numVertices
        comp = om.MFnSingleIndexedComponent().create(om.MFn.kMeshVertComponent)
        om.MFnSingleIndexedComponent(comp).setCompleteData(n)
        w = [0.0] * n
        if cand:
            joint = cand[0]
            idx = infs.index(cand[0])
            w = list(fn.getWeights(dag, comp, idx))
        d = cmds.duplicate(m, name=m.split("|")[-1] + "_heat")[0]
        cmds.delete(d, constructionHistory=True)
        cols = []
        for v in w:
            v = max(0.0, min(1.0, v))
            cols.append(om.MColor((min(1.0, 2 * v), 1.0 - abs(2 * v - 1.0) * 0.6 if v > 0.02 else 0.05,
                                   max(0.0, 1.0 - 2 * v) if v > 0.02 else 0.35)))
        dsel = om.MSelectionList()
        dsel.add(d)
        om.MFnMesh(dsel.getDagPath(0)).setVertexColors(cols, list(range(n)))
        cmds.showHidden(d)
        cmds.setAttr(d + ".displayColors", 1)
        dups.append(d)
    return dups, joint


try:
    cmds.hide(b["meshes"])
    dups, jn = weight_heatmap(b["meshes"], lambda j: j.split("|")[-1].lower() in ("head", "head_fit"))
    log("heatmap joint %s on %d meshes" % (jn, len(dups)))
    view(textures=False)
    cmds.modelEditor(model_panel(), edit=True, displayLights="flat")
    frame(dups, rot=(-4, 0, 0))
    blast("weights_heatmap")
    cmds.delete(dups)
    cmds.showHidden(b["meshes"])
except Exception:
    log("FAIL weights\n" + traceback.format_exc())
view()

# ------------------------------------------------------------------ the staff becomes Rem's weapon
staff = [m for m in b["meshes"] if m.split("|")[-1].lower().startswith("staff")]
if staff:
    cmds.select(staff, replace=True)
    step("use as weapon", commands.use_as_weapon)
    cmds.select(clear=True)
body = [m for m in b["meshes"] if m not in staff]

# ------------------------------------------------------------------ animations
aw = step("anim window", commands.animations_window)
try:
    tab = aw.tab
    tab.refresh_targets()
    settle()
    log("anim targets: %s" % [t[0] for t in tab._targets])
    for want in ("swap", "fit"):
        hit = [i for i, t in enumerate(tab._targets) if t[2] == want]
        if hit:
            tab.cmb_target.setCurrentIndex(hit[0])
            break
    names = [tab.lst.item(r).data(0x100) for r in range(tab.lst.count())]
    log("clips: %d, e.g. %s" % (len(names), names[:40]))
    run = next((n for n in names if n.endswith("run_n") and not n.startswith("ability")), None) or         next((n for n in names if n.endswith("run_n")), None) or next(n for n in names if "run" in n)
    abils = [n for n in names if n.startswith("ability") and "start" not in n and "crouch" not in n
             and "run" not in n]

    def load(clip):
        tab.ed_filter.setText(clip)
        settle()
        for r in range(tab.lst.count()):
            if tab.lst.item(r).data(0x100) == clip:
                tab.lst.setCurrentRow(r)
        tab.load_selected()
        settle(20)
        return tab._loaded_name == clip

    for clip, frac, nm in ((run, 0.35, "anim_run"), (None, 0.5, "anim_ability")):
        if clip is None:                      # some ability clips have no bone animation: take the first that works
            clip = next((c for c in abils[:12] if load(c)), None)
            log("ability clip: %s" % clip)
        else:
            load(clip)
        n = int(cmds.playbackOptions(q=True, max=True))
        cmds.currentTime(1 + int((n - 1) * frac))
        frame(b["meshes"])
        blast(nm)
    tab.ed_filter.setText("")
    win_shot("anim_window", aw, (600, 1000))
    commands.bind_pose()
except Exception:
    log("FAIL anim\n" + traceback.format_exc())

# ------------------------------------------------------------------ textures & UVs
tw = step("textures window", commands.textures_window)
try:
    tab = tw.tab
    cmds.select(b["meshes"], replace=True)
    tab.refresh()
    tab.sub.setCurrentIndex(0)
    if tab.table.rowCount():
        tab.table.selectRow(0)
    win_shot("textures_window", tw)
    tab.sub.setCurrentIndex(2)
    win_shot("textures_uv_page", tw)
    cmds.select(clear=True)
    view()
    if staff:                                  # in the bind pose the weapon waits at the hero's feet
        cmds.hide(staff)
    frame(body)
    blast("model_textured")
    if staff:
        cmds.showHidden(staff)
    tx.checker_on(tab.all_shaders())
    blast("uv_checker")
    tx.checker_off(tab.all_shaders())
    snaps = []
    for r in tab.rows:
        snaps.append(tx.uv_snapshot(r, os.path.join(OUT, "uv"), 1024, True, "white"))
    log("uv snapshots: %s" % [os.path.basename(f) for f in snaps])
    for k, f in enumerate(snaps):
        img = QtGui.QImage(f)
        bg = QtGui.QImage(img.size(), QtGui.QImage.Format_ARGB32)
        bg.fill(QtGui.QColor("#2b2b2b"))
        p = QtGui.QPainter(bg)
        p.drawImage(0, 0, img)
        p.end()
        bg.save(os.path.join(OUT, "uv_snapshot_%d.png" % k), "PNG")
    tab.sub.setCurrentIndex(3)
    tab._check_all()
    win_shot("textures_checks_page", tw)
except Exception:
    log("FAIL textures\n" + traceback.format_exc())

# ------------------------------------------------------------------ validate / build / mods / settings
step("validate", lambda: commands.validate(show=True))
vw = windows._windows.get("validate")
if vw:
    win_shot("validate_window", vw)
for key, fn in (("build_window", commands.build_window), ("settings_window", commands.settings)):
    ww = step(key, fn)
    if ww:
        if key == "settings_window":
            step("auto-detect", ww.on_autodetect)
        win_shot(key, ww)
windows.close_all()
