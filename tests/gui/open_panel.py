"""GUI scenario: open the Source2 panel and screenshot every tab (run with tools/maya_gui_run.py)."""
from source2_tools.ui import panel

p = panel.show_panel()
shot("00_main_window")
w = panel._panel if hasattr(panel, "_panel") else p
log("panel object: %r" % (w,))
if w is not None and hasattr(w, "tabs"):
    for i in range(w.tabs.count()):
        w.tabs.setCurrentIndex(i)
        shot("tab_%d_%s" % (i, w.tabs.tabText(i).replace(" ", "_")), w)
log("menus: %s" % cmds.window("MayaWindow", q=True, menuArray=True)[-4:])
