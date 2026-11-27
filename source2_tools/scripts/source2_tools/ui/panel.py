"""Dockable Source2 Tools panel (workspaceControl): Setup / Hero / Model Swap / Export & Install.

Pipeline modules (paths, heroes, decompile, vmdl, compile, package) are imported lazily so the panel
still opens when one of them is missing.
"""
from __future__ import annotations

import importlib
import os
import traceback

from maya import cmds

from .qt import QtCore, QtWidgets, Qt

CONTROL = "Source2ToolsPanelWorkspaceControl"
TITLE = "Source2 Tools"
TABS = ["Setup", "Hero", "Model Swap", "Export & Install"]

_panel = None


# --------------------------------------------------------------------------- lazy pipeline access
def pipeline(name):
    """Import ``source2_tools.pipeline.<name>`` or raise ImportError with a friendly message."""
    try:
        return importlib.import_module("source2_tools.pipeline." + name)
    except ImportError as e:
        raise ImportError("pipeline.%s is not available (%s)" % (name, e))


def _find_callable(mod, names):
    for n in names:
        f = getattr(mod, n, None)
        if callable(f):
            return f
    raise ImportError("%s has none of: %s" % (mod.__name__, ", ".join(names)))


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
def _build_class():
    from maya.app.general.mayaMixin import MayaQWidgetDockableMixin

    class Source2Panel(MayaQWidgetDockableMixin, QtWidgets.QWidget):
        def __init__(self, parent=None):
            super(Source2Panel, self).__init__(parent=parent)
            self.setObjectName("Source2ToolsPanel")
            self.setWindowTitle(TITLE)
            self.state = {"hero": None, "hero_root": "", "src_root": "", "src_meshes": [], "hero_dir": ""}
            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(6, 6, 6, 6)
            self.tabs = QtWidgets.QTabWidget()
            lay.addWidget(self.tabs, 1)
            self.log_view = QtWidgets.QPlainTextEdit()
            self.log_view.setReadOnly(True)
            self.log_view.setMaximumBlockCount(5000)
            self.log_view.setMinimumHeight(90)
            lay.addWidget(self.log_view)
            self._build_setup()
            self._build_hero()
            self._build_swap()
            self._build_export()
            self.tabs.setCurrentIndex(0)

        # ---- shared helpers
        def log(self, text):
            self.log_view.appendPlainText(str(text))
            QtWidgets.QApplication.processEvents()

        def run(self, label, fn):
            self.log("== " + label)
            QtWidgets.QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                r = fn()
                self.log("done")
                return r
            except Exception as e:
                self.log("ERROR: %s" % e)
                self.log(traceback.format_exc())
                return None
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()

        def _path_row(self, grid, row, label, key, is_dir=True):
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
            self.ed_deadlock = self._path_row(grid, 0, "Deadlock folder", "deadlock_root")
            self.ed_cs2 = self._path_row(grid, 1, "CS2 folder (Workshop Tools)", "cs2_root")
            self.ed_s2v = self._path_row(grid, 2, "Source2Viewer-CLI", "source2viewer", is_dir=False)
            self.ed_ws = self._path_row(grid, 3, "Workspace folder", "workspace")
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

        # ---- Hero tab
        def _build_hero(self):
            w = QtWidgets.QWidget()
            v = QtWidgets.QVBoxLayout(w)
            top = QtWidgets.QHBoxLayout()
            self.ed_filter = QtWidgets.QLineEdit()
            self.ed_filter.setPlaceholderText("Filter heroes...")
            self.ed_filter.textChanged.connect(self.apply_hero_filter)
            self.chk_unreleased = QtWidgets.QCheckBox("Unreleased")
            b = QtWidgets.QPushButton("Refresh")
            b.clicked.connect(self.on_refresh_heroes)
            top.addWidget(self.ed_filter, 1)
            top.addWidget(self.chk_unreleased)
            top.addWidget(b)
            v.addLayout(top)
            self.list_heroes = QtWidgets.QListWidget()
            self.list_heroes.itemSelectionChanged.connect(self.on_hero_selected)
            v.addWidget(self.list_heroes, 2)
            b = QtWidgets.QPushButton("1. Decompile hero (Source2Viewer)")
            b.clicked.connect(self.on_decompile)
            v.addWidget(b)
            v.addWidget(QtWidgets.QLabel("Hero mesh files:"))
            self.list_meshes = QtWidgets.QListWidget()
            self.list_meshes.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
            v.addWidget(self.list_meshes, 1)
            b = QtWidgets.QPushButton("2. Import hero into scene")
            b.clicked.connect(self.on_import_hero)
            v.addWidget(b)
            self.tabs.addTab(w, "Hero")
            self._heroes = []

        def on_refresh_heroes(self):
            def go():
                st = get_settings()
                dl = st.deadlock_root()
                if not dl:
                    raise RuntimeError("Deadlock folder not set (Setup tab).")
                heroes = pipeline("heroes").list_heroes(dl, st.source2viewer(),
                                                        include_unreleased=self.chk_unreleased.isChecked(),
                                                        refresh=True)
                self._heroes = heroes
                self.apply_hero_filter()
                self.log("%d heroes" % len(heroes))
            self.run("list heroes", go)

        def apply_hero_filter(self, *_a):
            txt = self.ed_filter.text().lower()
            self.list_heroes.clear()
            for h in self._heroes:
                label = "%s  (%s)" % (h.display_name, h.short_name)
                if txt and txt not in label.lower():
                    continue
                it = QtWidgets.QListWidgetItem(label)
                it.setData(Qt.UserRole, h.codename)
                self.list_heroes.addItem(it)

        def selected_hero(self):
            it = self.list_heroes.currentItem()
            if not it:
                return None
            code = it.data(Qt.UserRole)
            for h in self._heroes:
                if h.codename == code:
                    return h
            return None

        def on_hero_selected(self):
            self.state["hero"] = self.selected_hero()

        def hero_out_dir(self, hero):
            return os.path.join(workspace_dir(), "heroes", hero.short_name)

        def on_decompile(self):
            def go():
                hero = self.selected_hero()
                if not hero:
                    raise RuntimeError("Select a hero first.")
                st = get_settings()
                out = self.hero_out_dir(hero)
                self.log("decompiling %s -> %s" % (hero.model_path, out))
                vmdl = pipeline("decompile").decompile_hero_model(st.deadlock_root(), hero.model_path, out,
                                                                  st.source2viewer())
                self.state["hero_dir"] = os.path.dirname(vmdl)
                self.state["hero_vmdl"] = vmdl
                self.state["hero_workdir"] = out
                self.fill_mesh_list(os.path.dirname(vmdl), hero.short_name)
                self.reload_targets()
            self.run("decompile hero", go)

        def fill_mesh_list(self, folder, short):
            self.list_meshes.clear()
            files = sorted(f for f in os.listdir(folder) if f.lower().endswith(".dmx") and "_lod" not in f.lower())
            main = None
            for f in files:
                it = QtWidgets.QListWidgetItem(f)
                it.setData(Qt.UserRole, os.path.join(folder, f))
                self.list_meshes.addItem(it)
                if f.lower() == "%s_%s.dmx" % (short, short):
                    main = it
            if main is not None:
                main.setSelected(True)

        def on_import_hero(self):
            def go():
                from . import menu
                items = self.list_meshes.selectedItems()
                if not items:
                    raise RuntimeError("Decompile a hero and select mesh file(s).")
                first = True
                for it in items:
                    res = menu.import_path(it.data(Qt.UserRole), {"merge": not first})
                    if first and res["joints"]:
                        self.state["hero_root"] = res["joints"][0]
                        self.lbl_hero_root.setText(res["joints"][0])
                    first = False
            self.run("import hero", go)

        # ---- Model Swap tab
        def _build_swap(self):
            w = QtWidgets.QWidget()
            v = QtWidgets.QVBoxLayout(w)
            g = QtWidgets.QGridLayout()
            g.addWidget(QtWidgets.QLabel("Hero root joint:"), 0, 0)
            self.lbl_hero_root = QtWidgets.QLabel("-")
            g.addWidget(self.lbl_hero_root, 0, 1)
            b = QtWidgets.QPushButton("Use selection")
            b.clicked.connect(lambda: self.set_root_from_selection("hero_root", self.lbl_hero_root))
            g.addWidget(b, 0, 2)
            g.addWidget(QtWidgets.QLabel("Custom root joint:"), 1, 0)
            self.lbl_src_root = QtWidgets.QLabel("-")
            g.addWidget(self.lbl_src_root, 1, 1)
            b = QtWidgets.QPushButton("Use selection")
            b.clicked.connect(lambda: self.set_root_from_selection("src_root", self.lbl_src_root))
            g.addWidget(b, 1, 2)
            g.addWidget(QtWidgets.QLabel("Bone map:"), 2, 0)
            self.cmb_map = QtWidgets.QComboBox()
            try:
                from ..maya_io import skin_tools
                self.cmb_map.addItems(skin_tools.list_bone_maps())
            except Exception:
                pass
            g.addWidget(self.cmb_map, 2, 1, 1, 2)
            v.addLayout(g)
            steps = [
                ("1. Import hero (Hero tab)", lambda: self.tabs.setCurrentIndex(1)),
                ("2. Import custom model...", self.on_import_custom),
                ("3. Align / scale custom skeleton to hero", self.on_align),
                ("4. Match pose + retarget weights", self.on_match_retarget),
                ("5. Validate", self.on_validate),
            ]
            for label, fn in steps:
                b = QtWidgets.QPushButton(label)
                b.clicked.connect(fn)
                v.addWidget(b)
            v.addStretch(1)
            self.tabs.addTab(w, "Model Swap")

        def set_root_from_selection(self, key, label):
            sel = [s for s in (cmds.ls(selection=True, long=True) or []) if cmds.nodeType(s) == "joint"]
            if not sel:
                self.log("Select a root joint first.")
                return
            self.state[key] = sel[0]
            label.setText(sel[0])

        def on_import_custom(self):
            def go():
                from . import menu
                path, _f = QtWidgets.QFileDialog.getOpenFileName(self, "Import custom model", "",
                                                                 "Models (*.dmx *.smd *.mdl)")
                if not path:
                    return
                res = menu.import_path(path)
                if res["joints"]:
                    self.state["src_root"] = res["joints"][0]
                    self.lbl_src_root.setText(res["joints"][0])
                self.state["src_meshes"] = res["meshes"]
            self.run("import custom model", go)

        def _need_roots(self):
            if not self.state["hero_root"] or not self.state["src_root"]:
                raise RuntimeError("Set both the hero root joint and the custom root joint.")
            from ..maya_io import skin_tools
            return skin_tools, skin_tools.load_bone_map(self.cmb_map.currentText() or "valvebiped_to_deadlock")

        def on_align(self):
            def go():
                st, bm = self._need_roots()
                f = st.align_source_to_target(self.state["src_root"], self.state["hero_root"], bm)
                self.log("scale factor %.4f" % f)
            self.run("align/scale", go)

        def on_match_retarget(self):
            def go():
                st, bm = self._need_roots()
                r = st.match_pose_to_skeleton(self.state["src_root"], self.state["hero_root"], bm,
                                              meshes=self.state["src_meshes"] or None)
                self.log("rotated %d joints, new meshes: %s" % (len(r["rotated"]), r["meshes"]))
                if r["fallbacks"]:
                    self.log("unmapped source joints (fell back to ancestors): %d" % len(set(r["fallbacks"])))
                if r["meshes"]:
                    cmds.select(r["meshes"], replace=True)
            self.run("match pose + retarget", go)

        def on_validate(self):
            def go():
                from ..maya_io import validate
                names = None
                if self.state["hero_root"]:
                    from ..maya_io import importer
                    root = self.state["hero_root"]
                    names = [importer.get_s2_name(j) for j in [root] + (
                        cmds.listRelatives(root, allDescendents=True, type="joint", fullPath=True) or [])]
                issues = validate.validate_meshes(None, names)
                self.show_issues(issues)
            self.run("validate", go)

        def show_issues(self, issues):
            from ..maya_io import validate
            self.issues = issues
            for sev, msg, comps in issues:
                self.log("[%s] %s" % (sev.upper(), msg))
            errs = [i for i in issues if i[0] == "error" and i[2]]
            if errs:
                validate.select_components(errs[0][2])
                self.log("selected components of the first error")

        # ---- Export & Install tab
        def _build_export(self):
            w = QtWidgets.QWidget()
            v = QtWidgets.QVBoxLayout(w)
            g = QtWidgets.QGridLayout()
            g.addWidget(QtWidgets.QLabel("Mod / addon name:"), 0, 0)
            self.ed_mod = QtWidgets.QLineEdit("dlmaya_mod")
            g.addWidget(self.ed_mod, 0, 1)
            g.addWidget(QtWidgets.QLabel("Replace hero mesh:"), 1, 0)
            self.cmb_target = QtWidgets.QComboBox()
            g.addWidget(self.cmb_target, 1, 1)
            b = QtWidgets.QPushButton("Reload")
            b.clicked.connect(self.reload_targets)
            g.addWidget(b, 1, 2)
            g.addWidget(QtWidgets.QLabel("Installed paks:"), 2, 0)
            self.cmb_paks = QtWidgets.QComboBox()
            g.addWidget(self.cmb_paks, 2, 1)
            b = QtWidgets.QPushButton("Refresh")
            b.clicked.connect(self.reload_paks)
            g.addWidget(b, 2, 2)
            self.chk_overwrite = QtWidgets.QCheckBox("Overwrite existing pak with the same name")
            g.addWidget(self.chk_overwrite, 3, 0, 1, 3)
            v.addLayout(g)
            steps = [
                ("1. Export selection -> replace hero mesh (DMX + .vmdl)", self.on_export_replace),
                ("2. Compile (resourcecompiler)", self.on_compile),
                ("3. Pack VPK + install into Deadlock", self.on_install),
                ("Uninstall selected pak", self.on_uninstall),
            ]
            for label, fn in steps:
                b = QtWidgets.QPushButton(label)
                b.clicked.connect(fn)
                v.addWidget(b)
            v.addStretch(1)
            self.tabs.addTab(w, "Export & Install")

        def _hero_ctx(self):
            vmdl = self.state.get("hero_vmdl")
            if not vmdl or not os.path.isfile(vmdl):
                raise RuntimeError("Decompile a hero first (Hero tab).")
            root = self.state["hero_workdir"]
            rel = os.path.relpath(vmdl, root).replace("\\", "/")
            return vmdl, root, rel

        def reload_targets(self):
            self.cmb_target.clear()
            try:
                vmdl, _root, _rel = self._hero_ctx()
                doc = pipeline("vmdl").load(vmdl)
                for name, fn in pipeline("vmdl").list_render_meshes(doc):
                    if "_lod" in name.lower():
                        continue
                    self.cmb_target.addItem("%s  (%s)" % (name, fn), (name, fn))
            except Exception as e:
                self.log("targets: %s" % e)

        def reload_paks(self):
            self.cmb_paks.clear()
            try:
                st = get_settings()
                for p in pipeline("package").installed_paks(st.deadlock_root()):
                    self.cmb_paks.addItem(p)
            except Exception as e:
                self.log("paks: %s" % e)

        def on_export_replace(self):
            def go():
                from . import menu
                vmdl_path, root, _rel = self._hero_ctx()
                data = self.cmb_target.currentData()
                if not data:
                    raise RuntimeError("Pick the hero mesh to replace (Reload).")
                name, old_file = data
                mod = self.ed_mod.text().strip() or "dlmaya_mod"
                new_rel = "%s/%s_%s.dmx" % (os.path.dirname(old_file).replace("\\", "/"), mod, name)
                menu.export_path(os.path.join(root, *new_rel.split("/")), selection=True)
                vm = pipeline("vmdl")
                backup = vmdl_path + ".orig"
                if not os.path.isfile(backup):
                    import shutil
                    shutil.copyfile(vmdl_path, backup)
                doc = vm.load(vmdl_path)
                done = vm.replace_render_meshes(doc, {name: new_rel}, lods="share")
                vm.save(doc, vmdl_path)
                self.log("vmdl updated: %s -> %s" % (done, new_rel))
            self.run("export + patch vmdl", go)

        def on_compile(self):
            def go():
                st = get_settings()
                _vmdl, root, rel = self._hero_ctx()
                req = st.require()
                res = pipeline("compile").compile_model(req["deadlock_root"], req["cs2_root"], root, rel,
                                                        addon=self.ed_mod.text().strip() or "dlmaya_mod")
                self.state["compile"] = res
                self.log(getattr(res, "log", "")[-3000:])
                self.log("compiled: %s" % getattr(res, "vmdl_c", None))
                for w in getattr(res, "warnings", []):
                    self.log("warning: " + w)
            self.run("compile", go)

        def on_install(self):
            def go():
                st = get_settings()
                res = self.state.get("compile")
                if res is None or not getattr(res, "vmdl_c", None):
                    raise RuntimeError("Compile first.")
                pk = pipeline("package")
                dl = st.deadlock_root()
                ok, msg = pk.ensure_addons_searchpath(dl)
                self.log("gameinfo.gi addons search path: %s %s" % ("ok" if ok else "FAILED", msg or ""))
                work = os.path.join(workspace_dir(st), "vpk")
                if not os.path.isdir(work):
                    os.makedirs(work)
                name = st.get("pak_name") or None
                dst, files = pk.pack_and_install(dl, res.game_dir, res.vmdl_c, res.custom_outputs, work,
                                                 name=name, overwrite=self.chk_overwrite.isChecked())
                self.log("installed %s (%d files)" % (dst, len(files)))
                self.reload_paks()
            self.run("pack + install", go)

        def on_uninstall(self):
            def go():
                st = get_settings()
                name = self.cmb_paks.currentText()
                if not name:
                    raise RuntimeError("Select an installed pak (Refresh).")
                r = QtWidgets.QMessageBox.question(self, "Uninstall", "Remove %s from Deadlock addons?" % name)
                if r != QtWidgets.QMessageBox.Yes:
                    return
                self.log("removed" if pipeline("package").uninstall(st.deadlock_root(), name) else "not found")
                self.reload_paks()
            self.run("uninstall", go)

    return Source2Panel


# --------------------------------------------------------------------------- public API
def show_panel(tab=None):
    """Create (or raise) the dockable panel and optionally switch tab by name."""
    global _panel
    if cmds.about(batch=True):
        raise RuntimeError("The panel needs the Maya GUI.")
    close_panel()
    cls = _build_class()
    _panel = cls()
    _panel.show(dockable=True, floating=True, area="right", width=420, height=640,
                uiScript="import source2_tools.ui.panel as p; p.restore()")
    if tab in TABS:
        _panel.tabs.setCurrentIndex(TABS.index(tab))
    return _panel


def restore():
    """uiScript hook used by Maya to rebuild the panel when restoring the layout."""
    global _panel
    from .qt import wrap_control
    cls = _build_class()
    _panel = cls()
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
