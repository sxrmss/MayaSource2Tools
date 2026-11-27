"""Construct the wizard panel in a plain mayapy process (QApplication must exist BEFORE maya.standalone).

Run by run_tests.PanelTests in a subprocess; exits non-zero on failure."""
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

import synth  # noqa: E402,F401  (sets sys.path)
import maya.standalone  # noqa: E402

maya.standalone.initialize(name="python")
from maya import cmds  # noqa: E402

from source2_tools.ui import panel  # noqa: E402

w = panel.WizardPanel()
assert [w.tabs.tabText(i) for i in range(w.tabs.count())][:2] == ["Setup", "Model Swap"], "tabs"
w.show_issues([("error", "x", []), ("warning", "y", []), ("info", "z", [])])
assert w.list_issues.count() == 3
w.sync_from_scene()


def boom():
    raise RuntimeError("kaboom")


w.run("boom", boom)                        # a failing step is logged with its traceback, no exception
text = w.log_view.toPlainText()
assert "kaboom" in text and "Traceback" in text, text
w.on_swap()                                # no hero yet -> clear message, no crash
assert "Import a hero first" in w.log_view.toPlainText()
assert w.progress_bar.format() == "Ready"
w.set_progress(0.5, "half")
assert w.progress_bar.value() == 50
print("UI OK")
sys.stdout.flush()
os._exit(0)
