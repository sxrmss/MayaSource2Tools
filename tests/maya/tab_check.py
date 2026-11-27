"""Construct the Textures & UVs tab inside the real panel (subprocess of textures_tests; QApplication first)."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    from PySide6 import QtWidgets
except ImportError:
    try:
        from PySide2 import QtWidgets
    except ImportError:
        print("SKIP: no Qt binding")
        sys.exit(0)
app = QtWidgets.QApplication([])
import synth  # noqa: E402,F401
import maya.standalone  # noqa: E402

maya.standalone.initialize(name="python")
from maya import cmds  # noqa: E402

from source2_tools.ui import panel  # noqa: E402

w = panel.WizardPanel()
titles = [w.tabs.tabText(i).replace("&&", "&") for i in range(w.tabs.count())]
assert "Textures & UVs" in titles, titles
tab = w.tabs.widget(titles.index("Textures & UVs"))
t = cmds.polyPlane(name="p", subdivisionsX=2, subdivisionsY=2)[0]
cmds.select(t)
tab.refresh()
assert tab.table.rowCount() == 1, tab.table.rowCount()
tab.table.selectRow(0)
tab._set("s2_roughness", 0.3)
assert abs(cmds.getAttr(tab.current_rows()[0].shader + ".s2_roughness") - 0.3) < 1e-6
tab._check_all()
assert tab.tree.topLevelItemCount() >= 6, tab.tree.topLevelItemCount()
print("TAB OK")
sys.stdout.flush()
os._exit(0)
