"""Animation tab: preview the hero's real Deadlock animations on the hero / fitted / swapped skeleton.

Clips are the hero's NM clips (+ a few DMX anims), exported on demand with Source2Viewer-CLI as glTF and cached in
``<workspace>/<codename>/anims/`` (``pipeline.anim_export``); baking onto the joints is ``maya_io.anim``.
"""
from __future__ import annotations

import os
import tempfile
import time

from maya import cmds

from .qt import QtCore, QtGui, QtWidgets, Qt

TITLE = "Animation"

TIP_GAME = ("Game-accurate: the joints take the clip's translations AND rotations. In Deadlock the joint positions\n"
            "at runtime come from the animations, so your fitted skeleton lands at the hero's proportions exactly\n"
            "like in the game - use this to see how the weights will really deform.")
TIP_ROT = ("Rotation only: every joint keeps ITS OWN bone length (your fitted skeleton's proportions); bone directions\n"
           "and rotations follow the clip. Shows the artist's fit, but not what the game will do.")
TIP_STRIP = "Hold the root_motion bone still so the character animates in place (run cycles stay on the spot)."


class AnimationTab(QtWidgets.QWidget):
    def __init__(self, panel):
        super(AnimationTab, self).__init__()
        self.panel = panel
        self._clips = []
        self._targets = []
        self._anim = None          # last loaded NamedAnimation
        self._code = ""
        self._loaded_name = ""
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)

        # ---- target
        box = QtWidgets.QGroupBox("1. Skeleton to animate")
        g = QtWidgets.QGridLayout(box)
        self.cmb_target = QtWidgets.QComboBox()
        self.cmb_target.setToolTip("Hero skeleton (<codename>_hero), your fitted skeleton (<codename>_fit) or the "
                                   "swapped model (<codename>_swap) found in the scene.")
        self.btn_refresh = QtWidgets.QPushButton("Refresh")
        self.ed_code = QtWidgets.QLineEdit()
        self.ed_code.setPlaceholderText("hero codename, e.g. necro")
        g.addWidget(self.cmb_target, 0, 0)
        g.addWidget(self.btn_refresh, 0, 1)
        g.addWidget(QtWidgets.QLabel("Hero clips of:"), 1, 0)
        g.addWidget(self.ed_code, 1, 1)
        lay.addWidget(box)

        # ---- clips
        box = QtWidgets.QGroupBox("2. Clips")
        v = QtWidgets.QVBoxLayout(box)
        self.ed_filter = QtWidgets.QLineEdit()
        self.ed_filter.setPlaceholderText("search clips (idle, run, ability, melee ...)")
        self.ed_filter.setClearButtonEnabled(True)
        self.lst = QtWidgets.QListWidget()
        self.lst.setMinimumHeight(150)
        self.lbl_count = QtWidgets.QLabel("")
        row = QtWidgets.QHBoxLayout()
        self.btn_load = QtWidgets.QPushButton("Load selected clip")
        self.btn_load.setStyleSheet("font-weight: bold;")
        self.btn_reload = QtWidgets.QPushButton("Reload list")
        row.addWidget(self.btn_load, 1)
        row.addWidget(self.btn_reload)
        v.addWidget(self.ed_filter)
        v.addWidget(self.lst)
        v.addWidget(self.lbl_count)
        v.addLayout(row)
        lay.addWidget(box, 1)

        # ---- options
        box = QtWidgets.QGroupBox("3. Options")
        v = QtWidgets.QVBoxLayout(box)
        self.rb_game = QtWidgets.QRadioButton("Game-accurate (clip translations + rotations)")
        self.rb_rot = QtWidgets.QRadioButton("Rotation only (keep my bone lengths)")
        self.rb_game.setChecked(True)
        self.rb_game.setToolTip(TIP_GAME)
        self.rb_rot.setToolTip(TIP_ROT)
        self.chk_strip = QtWidgets.QCheckBox("Strip root motion (play in place)")
        self.chk_strip.setToolTip(TIP_STRIP)
        v.addWidget(self.rb_game)
        v.addWidget(self.rb_rot)
        v.addWidget(self.chk_strip)
        lay.addWidget(box)

        # ---- playback
        box = QtWidgets.QGroupBox("4. Playback")
        v = QtWidgets.QVBoxLayout(box)
        row = QtWidgets.QHBoxLayout()
        self.btn_play = QtWidgets.QPushButton("Play")
        self.btn_stop = QtWidgets.QPushButton("Stop")
        self.chk_loop = QtWidgets.QCheckBox("Loop")
        self.chk_loop.setChecked(True)
        self.cmb_speed = QtWidgets.QComboBox()
        for label, val in (("0.25x", 0.25), ("0.5x", 0.5), ("1x (real time)", 1.0), ("2x", 2.0)):
            self.cmb_speed.addItem(label, val)
        self.cmb_speed.setCurrentIndex(2)
        row.addWidget(self.btn_play)
        row.addWidget(self.btn_stop)
        row.addWidget(self.chk_loop)
        row.addWidget(QtWidgets.QLabel("Speed"))
        row.addWidget(self.cmb_speed)
        v.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        self.sld = QtWidgets.QSlider(Qt.Horizontal)
        self.sld.setRange(1, 1)
        self.lbl_frame = QtWidgets.QLabel("frame 1")
        self.lbl_frame.setMinimumWidth(90)
        row.addWidget(self.sld, 1)
        row.addWidget(self.lbl_frame)
        v.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        self.btn_clear = QtWidgets.QPushButton("Clear animation")
        self.btn_bind = QtWidgets.QPushButton("Bind pose")
        self.btn_blast = QtWidgets.QPushButton("Playblast preview")
        self.btn_clear.setToolTip("Delete the baked animation curves and return the joints to the bind pose.")
        self.btn_bind.setToolTip("Bind pose: stored bind translations, rotate = 0 (removes the baked animation).")
        row.addWidget(self.btn_clear)
        row.addWidget(self.btn_bind)
        row.addWidget(self.btn_blast)
        v.addLayout(row)
        self.lbl_status = QtWidgets.QLabel("No clip loaded.")
        self.lbl_status.setWordWrap(True)
        v.addWidget(self.lbl_status)
        lay.addWidget(box)

        # ---- signals
        self.btn_refresh.clicked.connect(self.refresh_targets)
        self.cmb_target.currentIndexChanged.connect(self._target_changed)
        self.ed_code.editingFinished.connect(self.reload_clips)
        self.btn_reload.clicked.connect(lambda: self.reload_clips(refresh=True))
        self.ed_filter.textChanged.connect(self._apply_filter)
        self.lst.itemDoubleClicked.connect(lambda _i: self.load_selected())
        self.btn_load.clicked.connect(self.load_selected)
        self.rb_game.toggled.connect(self._options_changed)
        self.chk_strip.toggled.connect(self._options_changed)
        self.btn_play.clicked.connect(self.play)
        self.btn_stop.clicked.connect(self.stop)
        self.chk_loop.toggled.connect(self._apply_playback_options)
        self.cmb_speed.currentIndexChanged.connect(self._apply_playback_options)
        self.sld.valueChanged.connect(self._slider_moved)
        self.btn_clear.clicked.connect(self.clear)
        self.btn_bind.clicked.connect(self.bind_pose)
        self.btn_blast.clicked.connect(self.playblast)

        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._sync_slider)
        self._timer.start()
        self.refresh_targets()

    # ------------------------------------------------------------------ helpers
    def _anim_mod(self):
        from ..maya_io import anim
        return anim

    def _export_mod(self):
        from ..pipeline import anim_export
        return anim_export

    def _workspace(self):
        from . import panel as pm
        root = self.current_root()
        if root:
            for node in self._ancestors(root):
                if cmds.attributeQuery("s2_workspace", node=node, exists=True):
                    v = cmds.getAttr(node + ".s2_workspace")
                    if v:
                        return v
        return pm.workspace_dir()

    @staticmethod
    def _ancestors(node):
        parts = node.split("|")
        return ["|".join(parts[:i]) for i in range(len(parts), 1, -1)]

    def current_root(self):
        i = self.cmb_target.currentIndex()
        if 0 <= i < len(self._targets):
            r = self._targets[i][1]
            if cmds.objExists(r):
                return r
        return ""

    def _codename_of(self, root):
        for node in self._ancestors(root):
            if cmds.attributeQuery("s2_hero_codename", node=node, exists=True):
                v = cmds.getAttr(node + ".s2_hero_codename")
                if v:
                    return v[5:] if v.startswith("hero_") else v
        for node in self._ancestors(root)[1:]:
            short = node.split("|")[-1]
            for suf in ("_hero", "_fit", "_swap"):
                if short.endswith(suf):
                    return short[:-len(suf)]
        return ""

    # ------------------------------------------------------------------ targets / clips
    def refresh_targets(self):
        keep = self.current_root()
        try:
            self._targets = self._anim_mod().find_skeletons()
        except Exception as e:  # noqa: BLE001
            self.panel.log("animation: %s" % e)
            self._targets = []
        self.cmb_target.blockSignals(True)
        self.cmb_target.clear()
        for label, root, _kind in self._targets:
            self.cmb_target.addItem(label, root)
        idx = 0
        for i, (_l, root, _k) in enumerate(self._targets):
            if root == keep:
                idx = i
        # prefer the fitted skeleton when there is one, otherwise the hero
        if not keep:
            for i, (_l, _r, kind) in enumerate(self._targets):
                if kind == "hero":
                    idx = i
        self.cmb_target.setCurrentIndex(idx if self._targets else -1)
        self.cmb_target.blockSignals(False)
        self._target_changed()

    def _target_changed(self, *_a):
        root = self.current_root()
        code = self._codename_of(root) if root else ""
        if code and code != self.ed_code.text().strip():
            self.ed_code.setText(code)
            self.reload_clips()
        elif not self._clips:
            self.reload_clips()

    def reload_clips(self, refresh=False):
        code = self.ed_code.text().strip()
        self.lst.clear()
        self._clips = []
        if not code:
            self.lbl_count.setText("Import a hero first (Model Swap tab) or type the hero codename.")
            return
        try:
            from . import panel as pm
            ws = self._workspace()
            dl = pm.get_settings().deadlock_root()
            self._clips = self._export_mod().list_clips(code, ws, dl, refresh=refresh)
        except Exception as e:  # noqa: BLE001
            self.lbl_count.setText("Could not list clips: %s" % e)
            return
        self._apply_filter()

    def _apply_filter(self, *_a):
        txt = self.ed_filter.text().strip().lower()
        words = txt.split()
        self.lst.clear()
        ws = self._workspace() if self._clips else ""
        ae = self._export_mod() if self._clips else None
        shown = 0
        for c in self._clips:
            nm = c.name.lower()
            if words and not all(w in nm for w in words):
                continue
            cached = os.path.isfile(ae.clip_cache_path(self.ed_code.text().strip(), c.name, ws))
            it = QtWidgets.QListWidgetItem(("* " if cached else "  ") + c.name)
            it.setData(Qt.UserRole, c.name)
            it.setToolTip("%s clip%s" % ("NM" if c.kind == "nm" else "DMX", " (cached)" if cached else " (exported on load)"))
            self.lst.addItem(it)
            shown += 1
        self.lbl_count.setText("%d of %d clips   (* = already exported)" % (shown, len(self._clips)))

    def selected_clip(self):
        it = self.lst.currentItem()
        return it.data(Qt.UserRole) if it else ""

    # ------------------------------------------------------------------ actions
    def _mode(self):
        return "game" if self.rb_game.isChecked() else "rotation_only"

    def load_selected(self):
        name = self.selected_clip()
        root = self.current_root()
        if not root:
            self.panel.log("Animation: no skeleton in the scene. Import the hero first (Model Swap tab).")
            return
        if not name:
            self.panel.log("Animation: select a clip first.")
            return
        code = self.ed_code.text().strip()

        def work():
            ws = self._workspace()
            from . import panel as pm
            st = pm.get_settings()
            t0 = time.time()
            a = self._export_mod().load_clip(code, name, ws, st.deadlock_root(), st.source2viewer(),
                                             progress=self.panel.set_progress)
            t1 = time.time()
            self._anim = a
            self._loaded_name = name
            res = self._apply(a, root)
            self.panel.log("clip %s: %d frames @ %g fps, %d joints keyed (%d animated) - export/read %.1fs, bake %.1fs"
                           % (name, len(a.frames), a.fps, res["joints"], res["animated"], t1 - t0, time.time() - t1))
            return res

        res = self.panel.run("Load clip %s" % name, work)
        if res is not None:
            self._after_apply()
            self._apply_filter()

    def _apply(self, a, root):
        res = self._anim_mod().apply_animation(a, root, mode=self._mode(), strip_root_motion=self.chk_strip.isChecked(),
                                               progress=self.panel.set_progress)
        self._apply_playback_options()
        return res

    def _after_apply(self):
        a = self._anim
        if a is None:
            return
        lo = int(cmds.playbackOptions(q=True, min=True))
        hi = int(cmds.playbackOptions(q=True, max=True))
        self.sld.blockSignals(True)
        self.sld.setRange(lo, hi)
        self.sld.setValue(int(cmds.currentTime(q=True)))
        self.sld.blockSignals(False)
        self.lbl_status.setText("%s: %d frames @ %g fps (%.2fs)   mode: %s" % (
            self._loaded_name, len(a.frames), a.fps, a.duration,
            "game-accurate" if self._mode() == "game" else "rotation only"))
        self._sync_slider()

    def _options_changed(self, *_a):
        root = self.current_root()
        if self._anim is None or not root or self.panel._busy:
            return
        try:
            self._apply(self._anim, root)
            self._after_apply()
        except Exception as e:  # noqa: BLE001
            self.panel.log("ERROR: %s" % e)

    def _apply_playback_options(self, *_a):
        cmds.playbackOptions(loop="continuous" if self.chk_loop.isChecked() else "once",
                             playbackSpeed=float(self.cmb_speed.currentData() or 1.0), maxPlaybackSpeed=1)

    def play(self):
        self._apply_playback_options()
        cmds.play(forward=True)

    def stop(self):
        cmds.play(state=False)

    def _slider_moved(self, v):
        cmds.play(state=False)
        cmds.currentTime(v)
        self.lbl_frame.setText("frame %d" % v)

    def _sync_slider(self):
        try:
            t = int(round(cmds.currentTime(q=True)))
        except Exception:  # noqa: BLE001
            return
        if self.sld.value() != t and self.sld.minimum() <= t <= self.sld.maximum():
            self.sld.blockSignals(True)
            self.sld.setValue(t)
            self.sld.blockSignals(False)
        self.lbl_frame.setText("frame %d / %d" % (t, self.sld.maximum()))

    def clear(self):
        root = self.current_root()
        if root:
            self.stop()
            self._anim_mod().clear_animation(root)
            self._anim = None
            self.lbl_status.setText("Animation cleared (bind pose).")

    def bind_pose(self):
        root = self.current_root()
        if root:
            self.stop()
            self._anim_mod().go_to_bind(root)
            self._anim = None
            self.lbl_status.setText("Bind pose.")

    def playblast(self):
        if self._anim is None:
            self.panel.log("Animation: load a clip first.")
            return
        out = os.path.join(tempfile.gettempdir(), "source2_tools_preview")
        os.makedirs(out, exist_ok=True)
        path = os.path.join(out, "anim_" + "".join(c if c.isalnum() else "_" for c in self._loaded_name))

        def work():
            lo = cmds.playbackOptions(q=True, min=True)
            hi = cmds.playbackOptions(q=True, max=True)
            fmts = cmds.playblast(q=True, format=True) or []
            kw = dict(startTime=lo, endTime=hi, forceOverwrite=True, percent=100, quality=90, offScreen=True,
                      viewer=False, showOrnaments=False, widthHeight=(960, 720), clearCache=True)
            if "qt" in fmts:
                kw.update(format="qt", compression="H.264", filename=path + ".mov")
            elif "avi" in fmts:
                kw.update(format="avi", compression="none", filename=path + ".avi")
            else:
                kw.update(format="image", compression="png", filename=path)
            res = cmds.playblast(**kw)
            return res

        res = self.panel.run("Playblast", work)
        if res:
            folder = os.path.dirname(res.split("#")[0]) if "#" in res else res
            target = res if os.path.isfile(res) else folder
            self.panel.log("playblast: %s" % res)
            try:
                os.startfile(target)  # noqa: S606 (Windows)
            except Exception as e:  # noqa: BLE001
                self.panel.log("could not open %s: %s" % (target, e))


def build_tab(panel):
    return AnimationTab(panel)
