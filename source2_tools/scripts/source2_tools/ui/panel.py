"""Dockable Source2 Tools panel: a Setup tab and the numbered "Model Swap" wizard.

    [1] pick a hero -> Import hero
    [2] Import custom model (.mdl/.smd/.dmx, auto-fit) -- or use meshes already selected in Maya
    [3] bone map -> Fit skeleton & bind (hero skeleton is fitted onto your model; the mesh is not re-posed)
    [4] Validate (click an issue to select the offending components)
    [5] Build mod: name, hero meshes to replace, Install checkbox, Build + log; installed paks / uninstall

The wizard logic lives in ``maya_io.hero_workflow`` (also usable from scripts); this module is only UI.
:class:`WizardPanel` is a plain QWidget so it can be created in any QApplication (tests); the dockable
Maya wrapper is built lazily in :func:`_build_class`.
"""
from __future__ import annotations

import importlib
import os
import traceback

from maya import cmds

from .qt import QtCore, QtGui, QtWidgets, Qt

CONTROL = "Source2ToolsPanelWorkspaceControl"
TITLE = "Source2 Tools"
TABS = ["Setup", "Model Swap"]
_TAB_ALIASES = {"Hero": "Model Swap", "Export & Install": "Model Swap", "Import": "Model Swap"}

_panel = None


# --------------------------------------------------------------------------- lazy access
def pipeline(name):
    """Import ``source2_tools.pipeline.<name>`` or raise ImportError with a friendly message."""
    try:
        return importlib.import_module("source2_tools.pipeline." + name)
    except ImportError as e:
        raise ImportError("pipeline.%s is not available (%s)" % (name, e))


def workflow():
    from ..maya_io import hero_workflow
    return hero_workflow


def get_settings():
    return pipeline("paths").Settings()


def workspace_dir(settings=None):
    settings = settings or get_settings()
    ws = settings.get("workspace") or os.path.join(os.path.dirname(pipeline("paths").default_settings_path()),
                                                   "workspace")
    if not os.path.isdir(ws):
        os.makedirs(ws)
    return ws


# --------------------------------------------------------------------------- the widget
class WizardPanel(QtWidgets.QWidget):
    """Setup tab + numbered model swap wizard + log/progress."""

    def __init__(self, parent=None):
        super(WizardPanel, self).__init__(parent)
        self.setObjectName("Source2ToolsPanel")
        self.setWindowTitle(TITLE)
        self.state = {"hero_group": "", "custom_group": "", "swap_group": "", "issues": []}
        self._busy = False
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.tabs = QtWidgets.QTabWidget()
        lay.addWidget(self.tabs, 1)
        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("Ready")
        lay.addWidget(self.progress_bar)
        self.log_view = QtWidgets.QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        self.log_view.setMinimumHeight(110)
        lay.addWidget(self.log_view)
        self._build_setup()
        self._build_wizard()
        self._build_extra_tabs()
        self.tabs.setCurrentIndex(0)

    # Extra tabs live in their own modules: ui/tab_<name>.py exposing
    #   TITLE = "..."  and  build_tab(panel) -> QWidget
    # (``panel`` gives access to panel.run / panel.log / panel.set_progress / panel.state).
    EXTRA_TABS = ("skeleton", "textures", "animation")

    def _build_extra_tabs(self):
        import importlib
        for name in self.EXTRA_TABS:
            try:
                mod = importlib.import_module("source2_tools.ui.tab_" + name)
            except ImportError as e:
                if ("tab_" + name) not in str(e):
                    self.log("tab %s failed to import: %s" % (name, e))
                continue
            except Exception as e:  # noqa: BLE001 - one broken tab must not break the whole panel
                self.log("tab %s failed to import: %s\n%s" % (name, e, traceback.format_exc()))
                continue
            try:
                self.tabs.addTab(mod.build_tab(self), getattr(mod, "TITLE", name.title()).replace("&", "&&"))  # "&&": literal ampersand, not a mnemonic
            except Exception as e:  # noqa: BLE001
                self.log("tab %s failed: %s\n%s" % (name, e, traceback.format_exc()))

    # ---- shared helpers
    def log(self, text):
        self.log_view.appendPlainText(str(text))
        self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())
        QtWidgets.QApplication.processEvents()

    def set_progress(self, frac, text=""):
        """Progress callback: ``frac`` 0..1 (or None for a busy bar)."""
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
        """Run ``fn`` with a busy cursor + progress bar; exceptions go to the log with their traceback."""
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
        except Exception as e:  # noqa: BLE001 - shown to the artist
            self.log("ERROR: %s" % e)
            self.log(traceback.format_exc())
            return None
        finally:
            self.setEnabled(True)
            QtWidgets.QApplication.restoreOverrideCursor()
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
            self.progress_bar.setFormat("Ready")
            self._busy = False

    def _path_row(self, grid, row, label, is_dir=True):
        grid.addWidget(QtWidgets.QLabel(label), row, 0)
        edit = QtWidgets.QLineEdit()
        btn = QtWidgets.QPushButton("...")
        btn.setMaximumWidth(30)
        grid.addWidget(edit, row, 1)
        grid.addWidget(btn, row, 2)

        def browse():
            if is_dir:
                p = QtWidgets.QFileDialog.getExistingDirectory(self, label, edit.text())
            else:
                p, _f = QtWidgets.QFileDialog.getOpenFileName(self, label, edit.text())
            if p:
                edit.setText(p)
        btn.clicked.connect(browse)
        return edit

    # ---- Setup tab
    def _build_setup(self):
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        grid = QtWidgets.QGridLayout()
        self.ed_deadlock = self._path_row(grid, 0, "Deadlock folder")
        self.ed_cs2 = self._path_row(grid, 1, "CS2 folder (Workshop Tools)")
        self.ed_s2v = self._path_row(grid, 2, "Source2Viewer-CLI", is_dir=False)
        self.ed_ws = self._path_row(grid, 3, "Workspace folder")
        v.addLayout(grid)
        row = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton("Auto-detect")
        b.clicked.connect(self.on_autodetect)
        s = QtWidgets.QPushButton("Save")
        s.clicked.connect(self.on_save_settings)
        row.addWidget(b)
        row.addWidget(s)
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(1)
        self.tabs.addTab(w, "Setup")
        self.load_settings_into_ui()

    def load_settings_into_ui(self):
        try:
            st = get_settings()
        except ImportError as e:
            self.log(str(e))
            return
        self.ed_deadlock.setText(st.get("deadlock_root") or "")
        self.ed_cs2.setText(st.get("cs2_root") or "")
        self.ed_s2v.setText(st.get("source2viewer") or "")
        self.ed_ws.setText(st.get("workspace") or "")

    def on_autodetect(self):
        def go():
            st = get_settings()
            st.set("deadlock_root", "")
            st.set("cs2_root", "")
            st.set("source2viewer", "")
            dl, cs, s2v = st.deadlock_root(), st.cs2_root(), st.source2viewer()
            self.ed_deadlock.setText(dl or "")
            self.ed_cs2.setText(cs or "")
            self.ed_s2v.setText(s2v or "")
            self.log("Deadlock: %s\nCS2: %s\nSource2Viewer: %s" % (dl, cs, s2v))
        self.run("auto-detect", go)

    def on_save_settings(self):
        def go():
            st = get_settings()
            st.set("deadlock_root", self.ed_deadlock.text().strip())
            st.set("cs2_root", self.ed_cs2.text().strip())
            st.set("source2viewer", self.ed_s2v.text().strip())
            st.set("workspace", self.ed_ws.text().strip())
            st.save()
            self.log("saved " + st.path)
        self.run("save settings", go)

    # ---- Model Swap wizard
    def _box(self, parent_layout, title):
        box = QtWidgets.QGroupBox(title)
        lay = QtWidgets.QVBoxLayout(box)
        parent_layout.addWidget(box)
        return lay

    def _build_wizard(self):
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        body = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(body)
        scroll.setWidget(body)

        # [1] hero
        l = self._box(v, "1  Hero")
        row = QtWidgets.QHBoxLayout()
        self.cmb_hero = QtWidgets.QComboBox()
        self.cmb_hero.setMinimumWidth(160)
        self.chk_unreleased = QtWidgets.QCheckBox("Unreleased")
        b = QtWidgets.QPushButton("Refresh")
        b.clicked.connect(lambda: self.on_refresh_heroes(True))
        row.addWidget(self.cmb_hero, 1)
        row.addWidget(self.chk_unreleased)
        row.addWidget(b)
        l.addLayout(row)
        self.btn_import_hero = QtWidgets.QPushButton("Import hero")
        self.btn_import_hero.setToolTip("Decompiles the hero (cached) and imports its LOD0 meshes + skeleton.")
        self.btn_import_hero.clicked.connect(self.on_import_hero)
        l.addWidget(self.btn_import_hero)
        self.lbl_hero = QtWidgets.QLabel("No hero imported.")
        l.addWidget(self.lbl_hero)

        # [2] custom model
        l = self._box(v, "2  Custom model")
        self.chk_fit = QtWidgets.QCheckBox("Auto-fit to hero (facing, scale, position)")
        self.chk_fit.setChecked(True)
        l.addWidget(self.chk_fit)
        row = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton("Import file (.mdl / .smd / .dmx)...")
        b.clicked.connect(self.on_import_custom)
        b2 = QtWidgets.QPushButton("Use selected meshes")
        b2.setToolTip("For models already in Maya: skinned to any skeleton (pick the bone map in step 3) "
                      "or unskinned (weights are copied from the hero).")
        b2.clicked.connect(self.on_use_selected)
        row.addWidget(b)
        row.addWidget(b2)
        l.addLayout(row)
        self.lbl_custom = QtWidgets.QLabel("No custom model yet.")
        l.addWidget(self.lbl_custom)

        # [3] retarget
        l = self._box(v, "3  Fit the hero skeleton to the model and bind")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Bone map:"))
        self.cmb_map = QtWidgets.QComboBox()
        try:
            from ..maya_io import skin_tools
            self.cmb_map.addItems(skin_tools.list_bone_maps())
        except Exception as e:  # noqa: BLE001
            self.log("bone maps: %s" % e)
        row.addWidget(self.cmb_map, 1)
        l.addLayout(row)
        self.chk_legacy = QtWidgets.QCheckBox("Legacy: re-pose the model onto the hero instead")
        self.chk_legacy.setToolTip("Old behaviour: rotates the model's limbs into the hero's pose and bakes it into the mesh.")
        l.addWidget(self.chk_legacy)
        self.btn_retarget = QtWidgets.QPushButton("Fit skeleton && bind")
        self.btn_retarget.setToolTip("Copies the hero skeleton, fits it onto your model (uniform scale to hero "
                                     "proportions first), binds with your weights. Fine-tune in the Rig && Weights tab.")
        self.btn_retarget.clicked.connect(self.on_swap)
        l.addWidget(self.btn_retarget)
        self.lbl_swap = QtWidgets.QLabel("Not retargeted yet.")
        l.addWidget(self.lbl_swap)

        # [4] validate
        l = self._box(v, "4  Validate")
        b = QtWidgets.QPushButton("Validate")
        b.clicked.connect(self.on_validate)
        l.addWidget(b)
        self.list_issues = QtWidgets.QListWidget()
        self.list_issues.setMinimumHeight(90)
        self.list_issues.itemClicked.connect(self.on_issue_clicked)
        l.addWidget(self.list_issues)

        # [5] build
        l = self._box(v, "5  Build mod")
        g = QtWidgets.QGridLayout()
        g.addWidget(QtWidgets.QLabel("Mod name:"), 0, 0)
        self.ed_mod = QtWidgets.QLineEdit("my_mod")
        g.addWidget(self.ed_mod, 0, 1)
        l.addLayout(g)
        l.addWidget(QtWidgets.QLabel("Hero meshes to replace (the first one receives your model, the rest are removed):"))
        self.list_replace = QtWidgets.QListWidget()
        self.list_replace.setMinimumHeight(90)
        l.addWidget(self.list_replace)
        self.chk_install = QtWidgets.QCheckBox("Install to Deadlock")
        l.addWidget(self.chk_install)
        self.btn_build = QtWidgets.QPushButton("Build mod")
        self.btn_build.clicked.connect(self.on_build)
        l.addWidget(self.btn_build)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Installed paks:"))
        self.cmb_paks = QtWidgets.QComboBox()
        row.addWidget(self.cmb_paks, 1)
        b = QtWidgets.QPushButton("Refresh")
        b.clicked.connect(self.reload_paks)
        row.addWidget(b)
        b = QtWidgets.QPushButton("Uninstall")
        b.clicked.connect(self.on_uninstall)
        row.addWidget(b)
        l.addLayout(row)
        v.addStretch(1)
        self.tabs.addTab(scroll, "Model Swap")
        self._heroes = []
        self._pak_load_deferred()

    def _pak_load_deferred(self):
        QtCore.QTimer.singleShot(0, self._initial_load)

    def _initial_load(self):
        # populate the hero list (cached after the first run) and the pak list without raising into Qt
        try:
            self.on_refresh_heroes(False)
        except Exception as e:  # noqa: BLE001
            self.log("hero list: %s" % e)
        try:
            self.reload_paks()
        except Exception:
            pass
        self.sync_from_scene()

    # ---- scene sync
    def sync_from_scene(self):
        """Pick up groups that already exist in the scene (after opening a saved file)."""
        try:
            hw = workflow()
            for key, kind in (("hero_group", "hero"), ("custom_group", "custom"), ("swap_group", "swap")):
                if not self.state[key] or not cmds.objExists(self.state[key]):
                    self.state[key] = hw.find_group(kind) or ""
            if self.state["hero_group"]:
                self.lbl_hero.setText("Hero group: %s" % self.state["hero_group"].split("|")[-1])
                self.fill_replace_list()
            if self.state["custom_group"]:
                self.lbl_custom.setText("Custom group: %s" % self.state["custom_group"].split("|")[-1])
            if self.state["swap_group"]:
                self.lbl_swap.setText("Swap group: %s" % self.state["swap_group"].split("|")[-1])
                mod = hw._get_str(self.state["swap_group"], "s2_mod_name")
                if mod and self.ed_mod.text() in ("", "my_mod"):
                    self.ed_mod.setText(mod)
        except Exception as e:  # noqa: BLE001
            self.log("scene sync: %s" % e)

    # ---- step 1
    def on_refresh_heroes(self, refresh=True):
        def go():
            hw = workflow()
            st = get_settings()
            self._heroes = hw.list_available_heroes(workspace_dir(st), include_unreleased=self.chk_unreleased.isChecked(),
                                                    refresh=refresh)
            self.cmb_hero.clear()
            for code, disp in self._heroes:
                self.cmb_hero.addItem("%s (%s)" % (disp, code) if disp != code else code, code)
            self.log("%d heroes" % len(self._heroes))
        if refresh:
            self.run("list heroes", go)
        else:
            go()

    def selected_hero_code(self):
        return self.cmb_hero.currentData() or ""

    def on_import_hero(self):
        def go():
            code = self.selected_hero_code()
            if not code:
                raise RuntimeError("Pick a hero first (Refresh needs the Deadlock folder from the Setup tab).")
            st = get_settings()
            res = workflow().import_hero(code, workspace_dir(st), log=self.log, progress=self.set_progress)
            self.state["hero_group"] = res["group"]
            self.lbl_hero.setText("Imported %s: %d meshes%s" % (res["group"].split("|")[-1], len(res["meshes"]),
                                                                " (cached decompile)" if res["cached"] else ""))
            self.fill_replace_list()
        self.run("import hero", go)

    # ---- step 2
    def _need_hero(self):
        g = self.state["hero_group"]
        if not g or not cmds.objExists(g):
            self.sync_from_scene()
            g = self.state["hero_group"]
        if not g or not cmds.objExists(g):
            raise RuntimeError("Import a hero first (step 1).")
        return g

    def on_import_custom(self):
        path, _f = QtWidgets.QFileDialog.getOpenFileName(self, "Import custom model", "",
                                                         "Models (*.mdl *.smd *.dmx);;All files (*.*)")
        if not path:
            return

        def go():
            hero = self._need_hero()
            res = workflow().import_custom_model(path, hero, self.cmb_map.currentText() or "valvebiped_to_deadlock",
                                                 fit=self.chk_fit.isChecked(), log=self.log,
                                                 progress=self.set_progress)
            self.state["custom_group"] = res["group"]
            self.lbl_custom.setText("Custom group: %s (%d meshes)" % (res["group"].split("|")[-1], len(res["meshes"])))
            if not self.ed_mod.text().strip() or self.ed_mod.text() == "my_mod":
                self.ed_mod.setText(os.path.splitext(os.path.basename(path))[0])
        self.run("import custom model", go)

    def on_use_selected(self):
        def go():
            self._need_hero()
            sel = cmds.ls(selection=True, long=True) or []
            res = workflow().adopt_meshes(sel)
            self.state["custom_group"] = res["group"]
            self.lbl_custom.setText("Custom group: %s (%d meshes from the selection)" % (
                res["group"].split("|")[-1], len(res["meshes"])))
            if self.ed_mod.text() == "my_mod":
                self.ed_mod.setText(res["group"].split("|")[-1].replace("_custom", ""))
        self.run("use selected meshes", go)

    # ---- step 3
    def on_swap(self):
        def go():
            hero = self._need_hero()
            cg = self.state["custom_group"]
            if not cg or not cmds.objExists(cg):
                raise RuntimeError("Import a custom model or use selected meshes first (step 2).")
            res = workflow().swap(cg, hero, self.cmb_map.currentText() or "valvebiped_to_deadlock",
                                  mod_name=self.ed_mod.text().strip() or None, log=self.log,
                                  progress=self.set_progress,
                                  mode="legacy" if self.chk_legacy.isChecked() else "fit_skeleton")
            self.state["swap_group"] = res["group"]
            self.lbl_swap.setText("Swap group: %s (%d meshes, %d joints fitted/rotated)" % (
                res["group"].split("|")[-1], len(res["meshes"]), len(res["rotated"])))
            if res["fallbacks"]:
                self.log("%d source joints are not in the bone map (their weights went to the parent)" %
                         len(res["fallbacks"]))
            cmds.select(res["meshes"], replace=True)
        self.run("fit skeleton and bind", go)

    # ---- step 4
    def _need_swap(self):
        g = self.state["swap_group"]
        if not g or not cmds.objExists(g):
            self.sync_from_scene()
            g = self.state["swap_group"]
        if not g or not cmds.objExists(g):
            raise RuntimeError("Run step 3 first (no swap group in the scene).")
        return g

    def on_validate(self):
        def go():
            issues = workflow().validate_swap(self._need_swap())
            self.show_issues(issues)
        self.run("validate", go)

    def show_issues(self, issues):
        self.state["issues"] = issues
        self.list_issues.clear()
        for sev, msg, comps in issues:
            it = QtWidgets.QListWidgetItem("[%s] %s" % (sev.upper(), msg))
            it.setData(Qt.UserRole, list(comps))
            if sev == "error":
                it.setForeground(QtGui.QBrush(QtGui.QColor(220, 70, 70)))
            elif sev == "warning":
                it.setForeground(QtGui.QBrush(QtGui.QColor(215, 160, 40)))
            self.list_issues.addItem(it)
        n_err = sum(1 for i in issues if i[0] == "error")
        self.log("validation: %d error(s), %d warning(s)" % (n_err, sum(1 for i in issues if i[0] == "warning")))

    def on_issue_clicked(self, item):
        comps = item.data(Qt.UserRole) or []
        if comps:
            try:
                from ..maya_io import validate
                validate.select_components(comps)
            except Exception as e:  # noqa: BLE001
                self.log("select: %s" % e)

    # ---- step 5
    def fill_replace_list(self):
        self.list_replace.clear()
        g = self.state["hero_group"]
        if not g:
            return
        try:
            info = workflow().hero_info(g)
            for name, fn, default in workflow().list_hero_meshes(info["codename"], info["workspace"],
                                                                    workflow().find_group("hero")):
                it = QtWidgets.QListWidgetItem("%s   (%s)" % (name, fn.rsplit("/", 1)[-1]))
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked if default else Qt.Unchecked)
                it.setData(Qt.UserRole, name)
                self.list_replace.addItem(it)
        except Exception as e:  # noqa: BLE001
            self.log("mesh list: %s" % e)

    def checked_meshes(self):
        return [self.list_replace.item(i).data(Qt.UserRole) for i in range(self.list_replace.count())
                if self.list_replace.item(i).checkState() == Qt.Checked]

    def on_build(self):
        def go():
            sg = self._need_swap()
            name = self.ed_mod.text().strip()
            if not name:
                raise RuntimeError("Enter a mod name.")
            meshes = self.checked_meshes() if self.list_replace.count() else None
            res = workflow().build_mod(sg, name, replace_meshes=meshes, install=self.chk_install.isChecked(),
                                       log=self.log, progress=self.set_progress)
            if res.ok:
                self.log("BUILD OK: %s%s" % (res.vpk, "  installed: " + res.installed if res.installed else ""))
            else:
                self.log("BUILD FAILED")
                for e in res.errors[:10]:
                    self.log(e)
            self.reload_paks()
        self.run("build mod", go)

    def reload_paks(self):
        self.cmb_paks.clear()
        st = get_settings()
        dl = st.deadlock_root()
        if not dl:
            return
        pk = pipeline("package")
        addons = pipeline("paths").deadlock_addons_dir(dl)
        for p in pk.installed_paks(dl):
            mod = pk.vpk_marker(os.path.join(addons, p))
            self.cmb_paks.addItem("%s  [%s]" % (p, mod) if mod else "%s  (other mod)" % p, p)

    def on_uninstall(self):
        name = self.cmb_paks.currentData()
        if not name:
            self.log("Select an installed pak (Refresh).")
            return
        r = QtWidgets.QMessageBox.question(self, "Uninstall", "Remove %s from Deadlock addons?" % name)
        if r != QtWidgets.QMessageBox.Yes:
            return

        def go():
            st = get_settings()
            records = dict(st.get("installed_paks") or {})
            gone = pipeline("package").uninstall(st.deadlock_root(), name, record=records.get(name))
            if gone and name in records:
                del records[name]
                st.set("installed_paks", records)
                st.save()
            self.log("removed" if gone else "not found")
            self.reload_paks()
        self.run("uninstall", go)


def _build_class():
    from maya.app.general.mayaMixin import MayaQWidgetDockableMixin

    class Source2Panel(MayaQWidgetDockableMixin, WizardPanel):
        pass

    return Source2Panel


# --------------------------------------------------------------------------- public API
def show_panel(tab=None):
    """Create (or raise) the dockable panel and optionally switch tab by name."""
    global _panel
    if cmds.about(batch=True):
        raise RuntimeError("The panel needs the Maya GUI.")
    tab = _TAB_ALIASES.get(tab, tab)
    if _panel is not None and _is_alive(_panel):
        # reuse the open panel: its state (hero/custom/swap groups, log, ...) must survive menu clicks
        try:
            cmds.workspaceControl(CONTROL, edit=True, restore=True)
        except Exception:
            _panel.show()
        if tab in TABS:
            _panel.tabs.setCurrentIndex(TABS.index(tab))
        _panel.sync_from_scene()
        return _panel
    close_panel()
    cls = _build_class()
    _panel = cls()
    _panel.show(dockable=True, floating=True, area="right", width=460, height=760,
                uiScript="import source2_tools.ui.panel as p; p.restore()")
    if tab in TABS:
        _panel.tabs.setCurrentIndex(TABS.index(tab))
    return _panel


def _is_alive(widget):
    try:
        from .qt import isValid
        return bool(isValid(widget)) and bool(cmds.workspaceControl(CONTROL, query=True, exists=True))
    except Exception:
        return False


def restore():
    """uiScript hook used by Maya to rebuild the panel when restoring the layout."""
    global _panel
    from .qt import add_widget_to_current_parent, wrap_control
    cls = _build_class()
    _panel = cls()
    if not add_widget_to_current_parent(_panel):      # not inside a uiScript: legacy fallback
        ctrl = wrap_control(CONTROL)
        if ctrl is not None and ctrl.layout() is not None:
            ctrl.layout().addWidget(_panel)
    return _panel


def close_panel():
    global _panel
    try:
        if cmds.workspaceControl(CONTROL, query=True, exists=True):
            cmds.deleteUI(CONTROL)
    except Exception:
        pass
    _panel = None


def show_validation(issues):
    p = _panel if _panel is not None else show_panel(tab="Model Swap")
    p.show_issues(issues)
