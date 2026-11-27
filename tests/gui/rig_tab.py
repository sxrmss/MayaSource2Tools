"""GUI scenario: Graves + syuki_fami, fit the hero skeleton onto the model (no re-pose), bind, screenshot.

    python tools/maya_gui_run.py tests/gui/rig_tab.py --out research/gui/rig_tab
"""
import os
import time

from maya import cmds

from source2_tools.maya_io import hero_workflow as hw
from source2_tools.maya_io import skeleton_fit as sf
from source2_tools.maya_io import skin_tools
from source2_tools.ui import panel as panel_mod

MDL = os.path.join(REPO, "assets", "workshop_3708308652", "models", "sht", "syuki_fami.mdl")
WS = os.path.join(REPO, "build", "workspace")

p = panel_mod.show_panel()
hero = hw.import_hero("necro", WS, log=log)
custom = hw.import_custom_model(MDL, hero["group"], "valvebiped_to_deadlock", fit=True, log=log)
p.state["hero_group"], p.state["custom_group"] = hero["group"], custom["group"]
t0 = time.time()
res = hw.swap(custom["group"], hero["group"], mod_name="deathdevil", log=log)
p.state["swap_group"] = res["group"]
log("swap seconds %.1f scale %s" % (time.time() - t0, res["scale"]))
rows, txt = sf.fit_report(res["fit_root"], "valvebiped_to_deadlock", custom["root"])
log(txt[:1500])

# hero reference skeleton hidden, fit skeleton visible
cmds.hide(sf._root_joint_of_group(hero["group"]))
panel_name = cmds.getPanel(withFocus=True)
if not panel_name or "modelPanel" not in panel_name:
    panel_name = cmds.getPanel(type="modelPanel")[0]
cmds.modelEditor(panel_name, edit=True, displayAppearance="smoothShaded", displayTextures=True, joints=True,
                 jointXray=True, grid=False, polymeshes=True, displayLights="default", wireframeOnShaded=False)
cmds.select(clear=True)
cmds.setAttr("persp.focalLength", 50)


def view(name, pos, rot, target_h=110.0):
    cmds.xform("persp", worldSpace=True, translation=pos, rotation=rot)
    cmds.lookThru(panel_name, "persp")
    cmds.refresh(force=True)
    out = os.path.join(OUT, name + ".png")
    cmds.refresh(cv=True, fe="png", fn=out)
    log("viewport " + out)


def shots(tag):
    view(tag + "_front", (0, 120, 520), (0, 0, 0))
    view(tag + "_side", (520, 120, 0), (0, 90, 0))


# Rig tab screenshot
p.tabs.setCurrentIndex(p.tabs.count() - 1)
for i in range(p.tabs.count()):
    if p.tabs.tabText(i) == "Rig & Weights":
        p.tabs.setCurrentIndex(i)
shot("rig_tab", p)
shots("bind")

# close-up on the arm / hips
view("bind_front_close", (0, 150, 260), (0, 0, 0))

# pose test: rotate fitted joints
J = {sf.get_s2_name(j): j for j in sf.ordered_joints(res["fit_root"])}
for nm, ax, val in (("arm_upper_L", "rz", -45), ("arm_lower_L", "rx", -40), ("arm_upper_R", "rz", 45),
                    ("leg_upper_R", "rx", -50), ("leg_lower_R", "rx", 60), ("spine_1", "rx", 20), ("head", "ry", 25)):
    cmds.setAttr(J[nm] + "." + ax, val)
shots("pose")
view("pose_front_close", (0, 150, 300), (0, 0, 0))
done()
