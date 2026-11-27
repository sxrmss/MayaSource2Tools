"""Rig & Weights tab: fit the hero skeleton onto the model, bind, and weight tools.

Loaded by ``panel._build_extra_tabs``.  All actions go through ``panel.run`` so errors land in the log.
"""
from __future__ import annotations

from maya import cmds

from .qt import Qt, QtGui, QtWidgets

TITLE = "Rig & Weights"


def _wf():
    from ..maya_io import hero_workflow
    return hero_workflow


def _sf():
    from ..maya_io import skeleton_fit
    return skeleton_fit


def _st():
    from ..maya_io import skin_tools
    return skin_tools


class SkeletonTab(QtWidgets.QScrollArea):
    def __init__(self, panel):
        super(SkeletonTab, self).__init__()
        self.panel = panel
        self.setWidgetResizable(True)
        body = QtWidgets.QWidget()
        self.setWidget(body)
        v = QtWidgets.QVBoxLayout(body)
        self._build_fit(v)
        self._build_bind(v)
        self._build_weights(v)
        v.addStretch(1)

    # ---- helpers
    def _box(self, parent, title):
        box = QtWidgets.QGroupBox(title)
        lay = QtWidgets.QVBoxLayout(box)
        parent.addWidget(box)
        return lay

    def _btn(self, text, fn, tip="", layout=None):
        b = QtWidgets.QPushButton(text)
        if tip:
            b.setToolTip(tip)
        b.clicked.connect(lambda *_: fn())
        if layout is not None:
            layout.addWidget(b)
        return b

    def _row(self, parent, *buttons):
        row = QtWidgets.QHBoxLayout()
        for text, fn, tip in buttons:
            self._btn(text, fn, tip, row)
        parent.addLayout(row)

    def _hero(self):
        g = self.panel.state.get("hero_group", "")
        if not g or not cmds.objExists(g):
            self.panel.sync_from_scene()
            g = self.panel.state.get("hero_group", "")
        if not g or not cmds.objExists(g):
            raise RuntimeError("Import a hero first (Model Swap tab, step 1).")
        return g

    def _custom(self):
        g = self.panel.state.get("custom_group", "")
        if not g or not cmds.objExists(g):
            self.panel.sync_from_scene()
            g = self.panel.state.get("custom_group", "")
        if not g or not cmds.objExists(g):
            raise RuntimeError("Import a custom model first (Model Swap tab, step 2).")
        return g

    def _fit_root(self):
        root = _sf().find_fit_root(self._hero())
        if not root:
            raise RuntimeError("No fit skeleton yet: press 'Create fit skeleton'.")
        return root

    def _bone_map(self):
        return self.panel.cmb_map.currentText() or "valvebiped_to_deadlock"

    def _source_root(self):
        wf = _wf()
        trs = wf._mesh_transforms_under(self._custom())
        return wf._src_root_of([m for m in trs if wf.exporter.find_skin_cluster(m)])

    def _sel_mesh(self):
        sel = cmds.ls(selection=True, long=True) or []
        for s in sel:
            n = s.split(".")[0]
            if cmds.nodeType(n) == "transform" and cmds.listRelatives(n, shapes=True, type="mesh"):
                return n
            if cmds.nodeType(n) == "mesh":
                return cmds.listRelatives(n, parent=True, fullPath=True)[0]
        grp = self.panel.state.get("swap_group", "")
        if grp and cmds.objExists(grp):
            ms = _wf()._mesh_transforms_under(grp)
            if ms:
                return ms[0]
        raise RuntimeError("Select the skinned mesh.")

    def _sel_joint(self):
        js = cmds.ls(selection=True, type="joint", long=True)
        if not js:
            raise RuntimeError("Select a joint of the fit skeleton.")
        return js[0]

    # ---- fit
    def _build_fit(self, v):
        l = self._box(v, "Fit skeleton (the model is never re-posed)")
        l.addWidget(QtWidgets.QLabel(
            "Copy the hero skeleton (same bones, same names) and fit it into your model; the mesh stays exactly as authored."))
        self.chk_scale = QtWidgets.QCheckBox("Scale model to hero proportions (uniform)")
        self.chk_scale.setChecked(True)
        self.chk_scale.setToolTip("In game the joints land at the hero's proportions, so a uniformly scaled model "
                                  "stretches less.  Never non-uniform.")
        l.addWidget(self.chk_scale)
        self.lbl_scale = QtWidgets.QLabel("")
        l.addWidget(self.lbl_scale)
        self._row(l, ("Create fit skeleton", self.on_create, "Duplicate the hero skeleton to <codename>_fit."),
                  ("Auto-fit", self.on_auto_fit, "Place the fit joints onto the model's skeleton through the bone map."),
                  ("Scale model", self.on_scale, "Uniformly scale the model (about the ground) to the hero's proportions."))
        self._row(l, ("Snap joint to selection", self.on_snap,
                      "Select the joint, then add vertices/edges/faces: moves the joint to their center."),
                  ("Reset joint", self.on_reset, "Back to the hero default."))
        self._row(l, ("Mirror L -> R", lambda: self.on_mirror("L->R"), "Copy the fitted left side onto the right."),
                  ("Mirror R -> L", lambda: self.on_mirror("R->L"), ""))
        self._row(l, ("X-ray joints", self.on_xray, "Show the joints through the mesh (fit mode)."),
                  ("Fit report", self.on_report, "Distance each joint moved from the hero default."))

    def on_create(self):
        def go():
            res = _sf().create_fit_skeleton(self._hero())
            self.panel.log("fit skeleton: %s (%d joints)" % (res["group"], len(res["joints"])))
            cmds.select(res["root"], replace=True)
        self.panel.run("create fit skeleton", go)

    def on_auto_fit(self):
        def go():
            sf = _sf()
            hero = self._hero()
            root = sf.find_fit_root(hero) or sf.create_fit_skeleton(hero)["root"]
            src = self._source_root()
            if not src:
                raise RuntimeError("The custom model has no skeleton to fit to: fit by hand (snap joint).")
            res = sf.auto_fit(root, src, self._bone_map(),
                              scale_model=self._custom() if self.chk_scale.isChecked() else None)
            self.lbl_scale.setText("model scale x%.4f" % res["scale"])
            self.panel.log("auto-fit: %d mapped, %d placed relative; scale x%.4f" % (
                res["mapped"], res["unmapped"], res["scale"]))
        self.panel.run("auto-fit skeleton", go)

    def on_scale(self):
        def go():
            f = _sf().scale_model_to_hero(self._custom(), self._hero(), self._bone_map())
            self.lbl_scale.setText("model scale x%.4f" % f)
            self.panel.log("model scaled x%.4f (uniform)" % f)
        self.panel.run("scale model to hero", go)

    def on_snap(self):
        self.panel.run("snap joint to selection", lambda: self.panel.log("moved to %s" % (_sf().snap_joint_to_selection(),)))

    def on_reset(self):
        self.panel.run("reset joint", lambda: _sf().reset_joint(self._sel_joint()))

    def on_mirror(self, side):
        self.panel.run("mirror fit " + side, lambda: self.panel.log("%d joints mirrored" % _sf().mirror_fit(self._fit_root(), side)))

    def on_xray(self):
        self.panel.run("x-ray joints", lambda: self.panel.log("x-ray %s" % _sf().toggle_fit_mode()))

    def on_report(self):
        def go():
            src = None
            try:
                src = self._source_root()
            except Exception:
                pass
            _rows, text = _sf().fit_report(self._fit_root(), self._bone_map(), src)
            self.panel.log(text)
        self.panel.run("fit report", go)

    # ---- bind
    def _build_bind(self, v):
        l = self._box(v, "Bind")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Method:"))
        self.cmb_method = QtWidgets.QComboBox()
        self.cmb_method.addItem("Retarget model weights (bone map)", "retarget")
        self.cmb_method.addItem("Transfer from posed hero", "hero_transfer")
        self.cmb_method.addItem("Automatic (geodesic voxel)", "auto")
        row.addWidget(self.cmb_method, 1)
        l.addLayout(row)
        self._row(l, ("Bind to fit skeleton", self.on_bind, "Bind copies of the model's meshes to the fitted skeleton."),
                  ("Rebind (keep weights)", self.on_rebind,
                   "After moving joints: rebuild the bind pose at the current joint pose, keeping the weights."))

    def on_bind(self):
        def go():
            sf = _sf()
            hero = self._hero()
            root = self._fit_root()
            wf = _wf()
            custom = self._custom()
            meshes = wf._mesh_transforms_under(custom)
            res = sf.bind_to_fit(meshes, root, self.cmb_method.currentData(), self._bone_map(), hero)
            self.panel.state["swap_group"] = ""
            if res["meshes"]:
                info = wf.hero_info(hero)
                grp, out, _m = wf._finish_swap(res["meshes"], info, custom, hero, self.panel.ed_mod.text().strip() or None,
                                               True, self.panel.log)
                self.panel.state["swap_group"] = grp
                self.panel.lbl_swap.setText("Swap group: %s (%d meshes)" % (grp.split("|")[-1], len(out)))
            self.panel.log("bound %d mesh(es) (%s)" % (len(res["meshes"]), res["method"]))
        self.panel.run("bind to fit skeleton", go)

    def on_rebind(self):
        def go():
            sel = cmds.ls(selection=True, long=True) or []
            ms = [self._sel_mesh()] if sel else _wf()._mesh_transforms_under(self.panel.state["swap_group"])
            for m in ms:
                _sf().rebind_keep_weights(m)
            self.panel.log("rebound %d mesh(es)" % len(ms))
        self.panel.run("rebind keep weights", go)

    # ---- weights
    def _build_weights(self, v):
        l = self._box(v, "Weights")
        self._row(l, ("Paint weights", lambda: self.panel.run("paint weights", lambda: _st().open_paint_weights(self._sel_mesh())), ""),
                  ("Hammer", lambda: self.panel.run("weight hammer", _st().hammer_weights), "Selected vertices."))
        self._row(l, ("Mirror weights L->R", lambda: self.panel.run("mirror weights", lambda: _st().mirror_weights(self._sel_mesh(), "L->R")), ""),
                  ("R->L", lambda: self.panel.run("mirror weights", lambda: _st().mirror_weights(self._sel_mesh(), "R->L")), ""))
        self._row(l, ("Smooth", lambda: self.panel.run("smooth weights", lambda: _st().smooth_weights()), "Selected vertices."),
                  ("Prune small", lambda: self.panel.run("prune weights", lambda: _st().prune_small_weights(self._sel_mesh(), 0.02)),
                   "Remove weights below 0.02, max 4 influences."))
        self._row(l, ("Copy vertex weights", lambda: self.panel.run("copy weights", lambda: self.panel.log("%d influences copied" % len(_st().copy_vertex_weights()))),
                      "Average of the selected vertices."),
                  ("Paste", lambda: self.panel.run("paste weights", lambda: _st().paste_vertex_weights()), ""))
        row = QtWidgets.QHBoxLayout()
        self._btn("Refresh joint list", self.fill_joints, "Influences of the selected mesh.", row)
        self._btn("Select influenced verts", self.on_select_influenced, "", row)
        self._btn("Toggle lock", self.on_toggle_lock, "Lock/unlock the weights of the highlighted joint.", row)
        l.addLayout(row)
        self.list_joints = QtWidgets.QListWidget()
        self.list_joints.setMinimumHeight(140)
        l.addWidget(self.list_joints)

    def fill_joints(self):
        def go():
            self.list_joints.clear()
            self._joint_mesh = self._sel_mesh()
            for j, lk in _st().list_influences(self._joint_mesh):
                it = QtWidgets.QListWidgetItem(("[locked] " if lk else "") + _wf().importer.get_s2_name(j))
                it.setData(Qt.UserRole, j)
                if lk:
                    it.setForeground(QtGui.QBrush(QtGui.QColor(215, 160, 40)))
                self.list_joints.addItem(it)
        self.panel.run("list influences", go)

    def _cur_joint(self):
        it = self.list_joints.currentItem()
        if not it:
            raise RuntimeError("Pick a joint in the list.")
        return it.data(Qt.UserRole)

    def on_select_influenced(self):
        def go():
            ids = _st().select_influenced(getattr(self, "_joint_mesh", None) or self._sel_mesh(), self._cur_joint())
            self.panel.log("%d vertices" % len(ids))
        self.panel.run("select influenced vertices", go)

    def on_toggle_lock(self):
        def go():
            j = self._cur_joint()
            _st().lock_influence(j, not cmds.getAttr(j + ".liw"))
        self.panel.run("toggle lock", go)
        self.fill_joints()


def build_tab(panel):
    return SkeletonTab(panel)
