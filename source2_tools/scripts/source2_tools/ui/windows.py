"""Small floating tool windows used by the Source2 shelf / menu.

``ToolWindow`` is a non-modal QDialog parented to the Maya main window.  It implements the *host API* that the tab
modules (``tab_skeleton`` / ``tab_animation`` / ``tab_textures``) expect from the docked panel
(``run`` / ``log`` / ``set_progress`` / ``state`` ...), so every tab can open on its own via ``show_tool(...)``.

Other windows: hero picker, validation list, build mod, installed mods, settings.  Only a list or a few fields
live here; everything the buttons *do* is in ``ui/commands.py``.
"""
from __future__ import annotations

import importlib
import traceback

from maya import cmds

from .qt import QtCore, QtGui, QtWidgets, Qt, isValid, maya_main_window

DEFAULT_MAP = "valvebiped_to_deadlock"
_windows = {}

TAB_WINDOWS = {
    "skeleton": ("Source2 - Rig & Weights", (480, 760)),
    "animation": ("Source2 - Animation", (520, 780)),
    "textures": ("Source2 - Textures & UVs", (820, 780)),
}


def _optvar_get(name):
    try:
        return cmds.optionVar(query=name) if cmds.optionVar(exists=name) else ""
    except Exception:
        return ""


class _MapCombo(QtWidgets.QComboBox):
    """Hidden bone-map picker so the tabs can call ``panel.cmb_map.currentText()``."""

    def __init__(self, parent=None):
        super(_MapCombo, self).__init__(parent)
        try:
            from ..maya_io import skin_tools
            names = skin_tools.list_bone_maps()
        except Exception:
            names = []
        for n in (names or [DEFAULT_MAP]):
            self.addItem(n)
        i = self.findText(DEFAULT_MAP)
        if i >= 0:
            self.setCurrentIndex(i)
        self.hide()


# --------------------------------------------------------------------------- base window
class ToolWindow(QtWidgets.QDialog):
    """Floating, non-modal window with a log + progress bar and the panel host API."""

    KEY = "tool"
    TITLE = "Source2"
    SIZE = (460, 560)
    LOG_HEIGHT = 90

    def __init__(self, parent=None):
        super(ToolWindow, self).__init__(parent or maya_main_window())
        self.setObjectName("Source2Tool_" + self.KEY)
        self.setWindowTitle(self.TITLE)
        self.setWindowFlags(Qt.Window | Qt.WindowCloseButtonHint | Qt.WindowMinimizeButtonHint | Qt.WindowMaximizeButtonHint)
        self.setModal(False)
        self.state = {"hero_group": "", "custom_group": "", "swap_group": "", "issues": []}
        self._busy = False
        self.cmb_map = _MapCombo(self)
        self.ed_mod = QtWidgets.QLineEdit(self)
        self.ed_mod.hide()
        self.lbl_swap = QtWidgets.QLabel(self)
        self.lbl_swap.hide()
        self.root_layout = QtWidgets.QVBoxLayout(self)
        self.root_layout.setContentsMargins(6, 6, 6, 6)
        self.body = QtWidgets.QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.root_layout.addLayout(self.body, 1)
        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Ready")
        self.root_layout.addWidget(self.progress_bar)
        self.log_view = QtWidgets.QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(3000)
        self.log_view.setFixedHeight(self.LOG_HEIGHT)
        self.root_layout.addWidget(self.log_view)
        self.resize(*self.SIZE)
        self._geo_restored = False

    # ---- geometry memory
    def _geo_var(self):
        return "s2_win_geo_" + self.KEY

    def _restore_geometry(self):
        txt = _optvar_get(self._geo_var())
        try:
            x, y, w, h = [int(v) for v in str(txt).split(",")]
        except Exception:
            self._center()
            return
        self.resize(max(w, 300), max(h, 200))
        scr = QtGui.QGuiApplication.screenAt(QtCore.QPoint(x + 20, y + 20)) or QtGui.QGuiApplication.primaryScreen()
        g = scr.availableGeometry()
        self.move(min(max(x, g.left()), max(g.left(), g.right() - 120)),
                  min(max(y, g.top()), max(g.top(), g.bottom() - 80)))

    def _center(self):
        p = self.parentWidget()
        if p is not None:
            c = p.frameGeometry().center()
            self.move(c.x() - self.width() // 2, c.y() - self.height() // 2)

    def _save_geometry(self):
        try:
            g = self.geometry()
            cmds.optionVar(stringValue=(self._geo_var(), "%d,%d,%d,%d" % (g.x(), g.y(), g.width(), g.height())))
        except Exception:
            pass

    def showEvent(self, e):
        if not self._geo_restored:
            self._geo_restored = True
            self._restore_geometry()
        super(ToolWindow, self).showEvent(e)

    def hideEvent(self, e):
        self._save_geometry()
        super(ToolWindow, self).hideEvent(e)

    def present(self):
        self.show()
        self.raise_()
        self.activateWindow()
        return self

    # ---- host API (same as panel.WizardPanel)
    def log(self, text):
        self.log_view.appendPlainText(str(text))
        self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())
        QtWidgets.QApplication.processEvents()

    def set_progress(self, frac, text=""):
        if frac is None:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(int(max(0.0, min(1.0, frac)) * 100))
        self.progress_bar.setFormat(text or "%p%")
        if text:
            self.log("... " + text)
        else:
            QtWidgets.QApplication.processEvents()

    def run(self, label, fn):
        """Busy cursor + progress bar; exceptions go to the log (with traceback) and the Script Editor."""
        if self._busy:
            self.log("Busy: wait for the current step to finish.")
            return None
        self._busy = True
        self.log("== " + label)
        self.set_progress(None, label)
        QtWidgets.QApplication.setOverrideCursor(Qt.WaitCursor)
        self.setEnabled(False)
        try:
            r = fn()
            self.log("done: " + label)
            return r
        except Exception as e:  # noqa: BLE001
            tb = traceback.format_exc()
            print(tb)
            self.log("ERROR: %s" % e)
            self.log(tb)
            return None
        finally:
            self.setEnabled(True)
            QtWidgets.QApplication.restoreOverrideCursor()
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
            self.progress_bar.setFormat("Ready")
            self._busy = False

    def sync_from_scene(self):
        try:
            from ..maya_io import hero_workflow as hw
            for key, kind in (("hero_group", "hero"), ("custom_group", "custom"), ("swap_group", "swap")):
                if not self.state[key] or not cmds.objExists(self.state[key]):
                    self.state[key] = hw.find_group(kind) or ""
        except Exception as e:  # noqa: BLE001
            self.log("scene sync: %s" % e)


# --------------------------------------------------------------------------- tab windows
class TabWindow(ToolWindow):
    """Hosts one of the ``ui/tab_<name>.py`` tabs in its own window."""

    def __init__(self, name):
        title, size = TAB_WINDOWS[name]
        self.KEY = "tab_" + name
        self.TITLE = title
        self.SIZE = size
        super(TabWindow, self).__init__()
        self.tab_name = name
        mod = importlib.import_module("source2_tools.ui.tab_" + name)
        self.sync_from_scene()
        self.tab = mod.build_tab(self)
        self.body.addWidget(self.tab, 1)


def show_tool(name):
    """Open (or raise) the floating window of a tab: ``"skeleton"`` (alias ``"rig"``), ``"animation"``, ``"textures"``."""
    name = {"rig": "skeleton"}.get(name, name)
    if name not in TAB_WINDOWS:
        raise KeyError("unknown tool window %r (use %s)" % (name, ", ".join(sorted(TAB_WINDOWS))))
    return _get("tab_" + name, lambda: TabWindow(name)).present()


def _get(key, factory):
    w = _windows.get(key)
    if w is None or not isValid(w):
        w = factory()
        _windows[key] = w
    return w


def close_all():
    for _k, w in list(_windows.items()):
        try:
            if isValid(w):
                w._save_geometry()
                w.close()
                w.deleteLater()
        except Exception:
            pass
    _windows.clear()


# --------------------------------------------------------------------------- hero picker
class HeroPickerWindow(ToolWindow):
    KEY = "hero_picker"
    TITLE = "Source2 - Import Hero"
    SIZE = (380, 520)

    def __init__(self):
        super(HeroPickerWindow, self).__init__()
        self.heroes = []
        self.ed_search = QtWidgets.QLineEdit()
        self.ed_search.setPlaceholderText("search heroes (name or codename) ...")
        self.ed_search.setClearButtonEnabled(True)
        self.lst = QtWidgets.QListWidget()
        self.chk_unreleased = QtWidgets.QCheckBox("Include unreleased heroes")
        row = QtWidgets.QHBoxLayout()
        self.btn_refresh = QtWidgets.QPushButton("Refresh list")
        self.btn_import = QtWidgets.QPushButton("Import")
        self.btn_import.setStyleSheet("font-weight: bold;")
        self.btn_import.setEnabled(False)
        row.addWidget(self.btn_refresh)
        row.addStretch(1)
        row.addWidget(self.btn_import)
        self.lbl = QtWidgets.QLabel("")
        self.body.addWidget(self.ed_search)
        self.body.addWidget(self.lst, 1)
        self.body.addWidget(self.chk_unreleased)
        self.body.addWidget(self.lbl)
        self.body.addLayout(row)
        self.ed_search.textChanged.connect(self.fill)
        self.lst.itemDoubleClicked.connect(lambda *_a: self.on_import())
        self.lst.currentItemChanged.connect(lambda *_a: self.btn_import.setEnabled(self.lst.currentItem() is not None))
        self.btn_import.clicked.connect(lambda *_a: self.on_import())
        self.btn_refresh.clicked.connect(lambda *_a: self.load(True))
        self.chk_unreleased.toggled.connect(lambda *_a: self.load(False))
        QtCore.QTimer.singleShot(0, lambda: self.load(False))

    def load(self, refresh):
        def go():
            from . import panel
            from ..maya_io import hero_workflow as hw
            self.heroes = hw.list_available_heroes(panel.workspace_dir(),
                                                   include_unreleased=self.chk_unreleased.isChecked(),
                                                   refresh=refresh)
            self.fill()
            if not self.heroes:
                self.lbl.setText("No heroes found. Set the Deadlock folder in Source2 > Settings.")
        self.run("list heroes", go)

    def fill(self, *_a):
        q = self.ed_search.text().strip().lower()
        self.lst.clear()
        for code, disp in self.heroes:
            label = "%s (%s)" % (disp, code) if disp != code else code
            if q and q not in label.lower():
                continue
            it = QtWidgets.QListWidgetItem(label)
            it.setData(Qt.UserRole, code)
            self.lst.addItem(it)
        if self.lst.count():
            self.lst.setCurrentRow(0)
        self.lbl.setText("%d heroes" % self.lst.count())

    def selected_code(self):
        it = self.lst.currentItem()
        return it.data(Qt.UserRole) if it else ""

    def on_import(self):
        code = self.selected_code()
        if not code:
            return

        def go():
            from . import commands
            res = commands.import_hero(code, log=self.log, progress=self.set_progress, interactive=False)
            if not res:
                self.lbl.setText("Import failed, see the log")
                return None
            self.lbl.setText("Imported %s" % res["group"].split("|")[-1])
            return res
        self.run("import hero " + code, go)


def show_hero_picker():
    return _get("hero_picker", HeroPickerWindow).present()


# --------------------------------------------------------------------------- validation
class ValidationWindow(ToolWindow):
    KEY = "validate"
    TITLE = "Source2 - Validate"
    SIZE = (520, 420)

    def __init__(self):
        super(ValidationWindow, self).__init__()
        self.log_view.hide()
        self.progress_bar.hide()
        self.lbl = QtWidgets.QLabel("")
        self.lst = QtWidgets.QListWidget()
        self.lst.setWordWrap(True)
        self.lst.itemClicked.connect(self.on_clicked)
        row = QtWidgets.QHBoxLayout()
        self.btn_rerun = QtWidgets.QPushButton("Validate again")
        self.btn_rerun.clicked.connect(lambda *_a: self.rerun())
        row.addWidget(self.btn_rerun)
        row.addStretch(1)
        self.body.addWidget(self.lbl)
        self.body.addWidget(self.lst, 1)
        self.body.addWidget(QtWidgets.QLabel("Click an issue to select the offending vertices / faces."))
        self.body.addLayout(row)

    def show_issues(self, issues):
        self.state["issues"] = issues
        self.lst.clear()
        for sev, msg, comps in issues:
            it = QtWidgets.QListWidgetItem("[%s] %s" % (sev.upper(), msg))
            it.setData(Qt.UserRole, list(comps))
            if sev == "error":
                it.setForeground(QtGui.QBrush(QtGui.QColor(230, 90, 90)))
            elif sev == "warning":
                it.setForeground(QtGui.QBrush(QtGui.QColor(225, 170, 50)))
            self.lst.addItem(it)
        n_err = sum(1 for i in issues if i[0] == "error")
        n_warn = sum(1 for i in issues if i[0] == "warning")
        if not issues:
            self.lst.addItem("No issues found.")
        self.lbl.setText("%d error(s), %d warning(s)" % (n_err, n_warn))

    def on_clicked(self, item):
        comps = item.data(Qt.UserRole) or []
        if comps:
            try:
                from ..maya_io import validate
                validate.select_components(comps)
            except Exception as e:  # noqa: BLE001
                print(traceback.format_exc())
                self.lbl.setText("select: %s" % e)

    def rerun(self):
        from . import commands
        commands.validate()


def show_validation(issues):
    w = _get("validate", ValidationWindow)
    w.show_issues(issues)
    return w.present()


# --------------------------------------------------------------------------- build mod
class BuildModWindow(ToolWindow):
    KEY = "build"
    TITLE = "Source2 - Build Mod"
    SIZE = (440, 600)
    LOG_HEIGHT = 170

    def __init__(self):
        super(BuildModWindow, self).__init__()
        self.lbl = QtWidgets.QLabel("")
        self.lbl.setWordWrap(True)
        self.ed_name = QtWidgets.QLineEdit("my_mod")
        form = QtWidgets.QFormLayout()
        form.addRow("Mod name:", self.ed_name)
        self.lst = QtWidgets.QListWidget()
        self.chk_install = QtWidgets.QCheckBox("Install into Deadlock after building")
        self.chk_install.setChecked(True)
        row = QtWidgets.QHBoxLayout()
        self.btn_refresh = QtWidgets.QPushButton("Refresh")
        self.btn_build = QtWidgets.QPushButton("Build")
        self.btn_build.setStyleSheet("font-weight: bold;")
        row.addWidget(self.btn_refresh)
        row.addStretch(1)
        row.addWidget(self.btn_build)
        self.body.addWidget(self.lbl)
        self.body.addLayout(form)
        self.body.addWidget(QtWidgets.QLabel("Hero meshes to replace:"))
        self.body.addWidget(self.lst, 1)
        self.body.addWidget(self.chk_install)
        self.body.addLayout(row)
        self.btn_refresh.clicked.connect(lambda *_a: self.refresh())
        self.btn_build.clicked.connect(lambda *_a: self.on_build())
        self.refresh()

    def refresh(self):
        self.sync_from_scene()
        self.lst.clear()
        sg = self.state.get("swap_group")
        if not sg or not cmds.objExists(sg):
            self.lbl.setText("No bound model in the scene yet: use Fit Skeleton + Bind first.")
            self.btn_build.setEnabled(False)
            return
        self.btn_build.setEnabled(True)
        self.lbl.setText("Swap group: %s" % sg.split("|")[-1])
        try:
            from ..maya_io import hero_workflow as hw
            info = hw.hero_info(sg)
            mod = hw._get_str(sg, "s2_mod_name")
            if mod and self.ed_name.text() in ("", "my_mod"):
                self.ed_name.setText(mod)
            for name, fn, default in hw.list_hero_meshes(info["codename"], info["workspace"], hw.find_group("hero")):
                it = QtWidgets.QListWidgetItem("%s   (%s)" % (name, fn.rsplit("/", 1)[-1]))
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked if default else Qt.Unchecked)
                it.setData(Qt.UserRole, name)
                self.lst.addItem(it)
        except Exception as e:  # noqa: BLE001
            print(traceback.format_exc())
            self.log("mesh list: %s" % e)

    def checked_meshes(self):
        return [self.lst.item(i).data(Qt.UserRole) for i in range(self.lst.count())
                if self.lst.item(i).checkState() == Qt.Checked]

    def on_build(self):
        def go():
            from . import commands
            return commands.build_mod(self.ed_name.text().strip(),
                                      self.checked_meshes() if self.lst.count() else None,
                                      self.chk_install.isChecked(), log=self.log, progress=self.set_progress)
        self.run("build mod", go)


def show_build():
    w = _get("build", BuildModWindow)
    w.refresh()
    return w.present()


# --------------------------------------------------------------------------- installed mods
class ModsWindow(ToolWindow):
    KEY = "mods"
    TITLE = "Source2 - Installed Mods"
    SIZE = (440, 360)
    LOG_HEIGHT = 60

    def __init__(self):
        super(ModsWindow, self).__init__()
        self.lst = QtWidgets.QListWidget()
        row = QtWidgets.QHBoxLayout()
        self.btn_refresh = QtWidgets.QPushButton("Refresh")
        self.btn_un = QtWidgets.QPushButton("Uninstall selected")
        row.addWidget(self.btn_refresh)
        row.addStretch(1)
        row.addWidget(self.btn_un)
        self.body.addWidget(QtWidgets.QLabel("Paks in Deadlock's addons folder (only Source2 Tools mods can be removed):"))
        self.body.addWidget(self.lst, 1)
        self.body.addLayout(row)
        self.btn_refresh.clicked.connect(lambda *_a: self.reload())
        self.btn_un.clicked.connect(lambda *_a: self.on_uninstall())
        self.reload()

    def reload(self):
        self.lst.clear()
        try:
            from . import commands
            for pak, mod in commands.list_installed_mods():
                it = QtWidgets.QListWidgetItem("%s  [%s]" % (pak, mod) if mod else "%s  (other mod)" % pak)
                it.setData(Qt.UserRole, pak)
                self.lst.addItem(it)
            if not self.lst.count():
                self.lst.addItem("(no paks installed)")
        except Exception as e:  # noqa: BLE001
            print(traceback.format_exc())
            self.lst.addItem("(%s)" % e)

    def on_uninstall(self):
        it = self.lst.currentItem()
        name = it.data(Qt.UserRole) if it else None
        if not name:
            self.log("Select an installed pak first.")
            return
        r = QtWidgets.QMessageBox.question(self, "Uninstall", "Remove %s from Deadlock addons?" % name)
        if r != QtWidgets.QMessageBox.Yes:
            return

        def go():
            from . import commands
            self.log("removed" if commands.uninstall_mod(name) else "not found")
            self.reload()
        self.run("uninstall", go)


def show_mods():
    w = _get("mods", ModsWindow)
    w.reload()
    return w.present()


# --------------------------------------------------------------------------- settings
class SettingsWindow(ToolWindow):
    KEY = "settings"
    TITLE = "Source2 - Settings"
    SIZE = (560, 290)
    LOG_HEIGHT = 70

    def __init__(self):
        super(SettingsWindow, self).__init__()
        grid = QtWidgets.QGridLayout()
        self.ed = {}
        for i, (key, label, is_dir) in enumerate((("deadlock_root", "Deadlock folder", True),
                                                  ("cs2_root", "CS2 folder (Workshop Tools)", True),
                                                  ("source2viewer", "Source2Viewer-CLI", False),
                                                  ("workspace", "Workspace folder", True))):
            grid.addWidget(QtWidgets.QLabel(label), i, 0)
            edit = QtWidgets.QLineEdit()
            btn = QtWidgets.QPushButton("...")
            btn.setFixedWidth(30)
            btn.clicked.connect(lambda *_a, e=edit, d=is_dir, t=label: self._browse(e, d, t))
            grid.addWidget(edit, i, 1)
            grid.addWidget(btn, i, 2)
            self.ed[key] = edit
        grid.setColumnStretch(1, 1)
        upd = QtWidgets.QHBoxLayout()
        self.cb_update = QtWidgets.QCheckBox("Check for updates when Maya starts")
        b3 = QtWidgets.QPushButton("Check now")
        b3.clicked.connect(lambda *_a: self.on_check_updates())
        upd.addWidget(self.cb_update)
        upd.addWidget(b3)
        upd.addStretch(1)
        row = QtWidgets.QHBoxLayout()
        b1 = QtWidgets.QPushButton("Auto-detect")
        b2 = QtWidgets.QPushButton("Save")
        b1.clicked.connect(lambda *_a: self.on_autodetect())
        b2.clicked.connect(lambda *_a: self.on_save())
        row.addWidget(b1)
        row.addWidget(b2)
        row.addStretch(1)
        self.body.addLayout(grid)
        self.body.addLayout(upd)
        self.body.addLayout(row)
        self.body.addStretch(1)
        self.load()

    def _browse(self, edit, is_dir, title):
        p = (QtWidgets.QFileDialog.getExistingDirectory(self, title, edit.text()) if is_dir
             else QtWidgets.QFileDialog.getOpenFileName(self, title, edit.text())[0])
        if p:
            edit.setText(p)

    def load(self):
        try:
            from . import panel
            st = panel.get_settings()
            for k, e in self.ed.items():
                e.setText(st.get(k) or "")
            self.cb_update.setChecked(bool(st.get("update_check", True)))
        except Exception as e:  # noqa: BLE001
            self.log(str(e))

    def on_autodetect(self):
        def go():
            from . import panel
            st = panel.get_settings()
            for k in ("deadlock_root", "cs2_root", "source2viewer"):
                st.set(k, "")
            found = {"deadlock_root": st.deadlock_root(), "cs2_root": st.cs2_root(),
                     "source2viewer": st.source2viewer()}
            for k, v in found.items():
                self.ed[k].setText(v or "")
            self.log("Deadlock: %s\nCS2: %s\nSource2Viewer: %s" % (found["deadlock_root"], found["cs2_root"],
                                                                   found["source2viewer"]))
        self.run("auto-detect", go)

    def on_save(self):
        def go():
            from . import panel
            st = panel.get_settings()
            for k, e in self.ed.items():
                st.set(k, e.text().strip())
            st.set("update_check", self.cb_update.isChecked())
            st.save()
            self.log("saved " + st.path)
        self.run("save settings", go)

    def on_check_updates(self):
        from . import update
        update.check_now()


def show_settings():
    w = _get("settings", SettingsWindow)
    w.load()
    return w.present()
