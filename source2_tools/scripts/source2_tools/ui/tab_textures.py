"""Panel tab "Textures & UVs": materials, hero reference textures, UV tools and pre-build checks.

Auto-loaded by ``ui/panel.py`` (``TITLE`` + ``build_tab(panel)``).  All Maya work is in ``maya_io/textures.py``.
"""
from __future__ import annotations

import os

from maya import cmds

from ..maya_io import materials_export as mx
from ..maya_io import textures as tx
from ..pipeline import texcheck
from ..pipeline.materials import sanitize_name
from .qt import QtCore, QtGui, QtWidgets, Qt

TITLE = "Textures & UVs"
THUMB = 56
IMG_FILTER = "Images (*.png *.tga *.jpg *.jpeg *.psd *.tif *.tiff *.bmp *.exr);;All files (*.*)"
LEVEL_COLOR = {"error": "#e0584f", "warn": "#e0a43a", "info": "#6aa6e0", "ok": "#6cbf6c"}
GROUP_TITLES = {"tex_alpha": "Alpha channel use", "tex_color": "Colour texture", "tex_normal": "Normal map",
                "tex_self-illum": "Self-illum mask", "tex_size_mismatch": "Size mismatch", "tex_none": "Flat colour"}
LEVEL_TEXT = {"error": "ERROR", "warn": "WARN", "info": "INFO", "ok": "OK"}


def build_tab(panel):
    return TexturesTab(panel)


# --------------------------------------------------------------------------- thumbnails
_thumb_cache = {}


def _placeholder(text, size, color="#555555"):
    pm = QtGui.QPixmap(size, size)
    pm.fill(QtGui.QColor("#2b2b2b"))
    p = QtGui.QPainter(pm)
    p.setPen(QtGui.QColor(color))
    p.drawRect(0, 0, size - 1, size - 1)
    p.setPen(QtGui.QColor("#aaaaaa" if color == "#555555" else color))
    f = p.font()
    f.setPointSize(8)
    p.setFont(f)
    p.drawText(QtCore.QRect(0, 0, size, size), Qt.AlignCenter | Qt.TextWordWrap, text)
    p.end()
    return pm


def thumbnail(path, size=THUMB):
    """Square pixmap preview of an image file; placeholders for none / missing / unreadable."""
    if not path:
        return _placeholder("none", size)
    if not os.path.isfile(path):
        return _placeholder("missing", size, "#e0584f")
    key = (path, os.path.getmtime(path), size)
    pm = _thumb_cache.get(key)
    if pm is not None:
        return pm
    img = QtGui.QImage(path)
    if img.isNull():
        img = _maya_image(path)
    if img is None or img.isNull():
        pm = _placeholder(os.path.splitext(path)[1].lstrip(".").upper(), size)
    else:
        if img.hasAlphaChannel():       # show the colour, on a checkerboard so cut-outs are visible
            bg = QtGui.QImage(img.size(), QtGui.QImage.Format_ARGB32)
            bg.fill(QtGui.QColor("#5a5a5a"))
            pp = QtGui.QPainter(bg)
            pp.drawImage(0, 0, img)
            pp.end()
            img = bg
        pm = QtGui.QPixmap.fromImage(img).scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    _thumb_cache[key] = pm
    return pm


def _maya_image(path):
    try:
        import maya.api.OpenMaya as om
        im = om.MImage()
        im.readFromFile(path)
        w, h = im.getSize()
        if im.depth() != 4:
            return None
        im.resize(min(w, 128), min(h, 128), False)
        w, h = im.getSize()
        import ctypes
        data = ctypes.string_at(im.pixels(), w * h * 4)
        img = QtGui.QImage(data, w, h, w * 4, QtGui.QImage.Format_RGBA8888)
        return img.copy().mirrored(False, True)
    except Exception:
        return None


# --------------------------------------------------------------------------- small widgets
class PathRow(QtWidgets.QWidget):
    """``[path field]`` with a row of small buttons underneath (narrow docked panels stay readable)."""

    def __init__(self, parent=None):
        super(PathRow, self).__init__(parent)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        self.edit = QtWidgets.QLineEdit()
        self.edit.setReadOnly(True)
        self.edit.setMinimumWidth(40)
        v.addWidget(self.edit)
        self.h = QtWidgets.QHBoxLayout()
        self.h.setContentsMargins(0, 0, 0, 0)
        self.h.setSpacing(3)
        v.addLayout(self.h)
        self.h.addStretch(1)

    def add_button(self, text, tip, cb):
        b = QtWidgets.QPushButton(text)
        b.setToolTip(tip)
        b.setAutoDefault(False)
        b.clicked.connect(lambda *_a: cb())
        self.h.insertWidget(self.h.count() - 1, b)
        return b

    def set_path(self, p, is_dir=False):
        self.edit.setText(p or "")
        self.edit.setToolTip(p or "")
        self.edit.setCursorPosition(0)
        ok = (not p) or is_dir or os.path.isfile(p)
        self.edit.setStyleSheet("" if ok else "QLineEdit { color: #e0584f; }")


class SliderSpin(QtWidgets.QWidget):
    """0..1 float: slider + spin box."""
    changed = QtCore.Signal(float)

    def __init__(self, parent=None):
        super(SliderSpin, self).__init__(parent)
        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        self.slider = QtWidgets.QSlider(Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.spin = QtWidgets.QDoubleSpinBox()
        self.spin.setRange(0.0, 1.0)
        self.spin.setDecimals(2)
        self.spin.setSingleStep(0.05)
        self.spin.setFixedWidth(78)
        h.addWidget(self.slider, 1)
        h.addWidget(self.spin)
        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)
        self._lock = False

    def _from_slider(self, v):
        if self._lock:
            return
        self._lock = True
        self.spin.setValue(v / 1000.0)
        self._lock = False
        self.changed.emit(v / 1000.0)

    def _from_spin(self, v):
        if self._lock:
            return
        self._lock = True
        self.slider.setValue(int(round(v * 1000)))
        self._lock = False
        self.changed.emit(v)

    def set_value(self, v):
        self._lock = True
        self.spin.setValue(v)
        self.slider.setValue(int(round(v * 1000)))
        self._lock = False


def _group(title, layout):
    g = QtWidgets.QGroupBox(title)
    g.setLayout(layout)
    return g


def _note(text):
    l = QtWidgets.QLabel(text)
    l.setWordWrap(True)
    l.setStyleSheet("color: #9a9a9a;")
    return l


def _open_file(path):
    try:
        os.startfile(path)  # noqa: S606
    except Exception:
        tx.open_folder(path)


# --------------------------------------------------------------------------- the tab
class TexturesTab(QtWidgets.QWidget):
    def __init__(self, panel):
        super(TexturesTab, self).__init__()
        self.panel = panel
        self.rows = []
        self.meshes = []
        self._loading = False
        self._check_items = []
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)

        top = QtWidgets.QHBoxLayout()
        top.addWidget(QtWidgets.QLabel("Meshes:"))
        self.scope = QtWidgets.QComboBox()
        for label, key in (("Auto (selection, else swap/custom group)", "auto"), ("Selection", "selection"),
                           ("Swap group", "swap"), ("Custom group", "custom"), ("Hero", "hero"),
                           ("Whole scene (no hero)", "other"), ("Whole scene", "scene")):
            self.scope.addItem(label, key)
        self.scope.currentIndexChanged.connect(lambda *_a: self.refresh())
        top.addWidget(self.scope, 1)
        b = QtWidgets.QPushButton("Refresh")
        b.setToolTip("Re-read the shaders of the chosen meshes from the scene")
        b.clicked.connect(lambda *_a: self.refresh())
        top.addWidget(b)
        outer.addLayout(top)
        self.lbl_scope = QtWidgets.QLabel("")
        self.lbl_scope.setStyleSheet("color: #9a9a9a;")
        outer.addWidget(self.lbl_scope)

        self.sub = QtWidgets.QTabWidget()
        outer.addWidget(self.sub, 1)
        self._build_materials()
        self._build_hero()
        self._build_uv()
        self._build_checks()

    # ---- helpers
    def log(self, msg):
        self.panel.log(msg)

    def _safe(self, label, fn):
        """Quick action: run, log errors (no busy lock)."""
        try:
            with tx.undo_chunk(label):
                return fn()
        except Exception as e:  # noqa: BLE001
            import traceback
            self.log("ERROR: %s: %s" % (label, e))
            self.log(traceback.format_exc())
            return None

    def showEvent(self, e):
        super(TexturesTab, self).showEvent(e)
        if not getattr(self, "_shown_once", False):
            self._shown_once = True
            self.refresh()

    def scope_key(self):
        k = self.scope.currentData()
        return k

    def current_rows(self):
        idx = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.rows[i] for i in idx if i < len(self.rows)]

    def all_shaders(self):
        return [r.shader for r in self.rows]

    # ======================================================================= materials page
    def _build_materials(self):
        page = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(page)
        v.setContentsMargins(4, 4, 4, 4)
        split = QtWidgets.QSplitter(Qt.Vertical)
        v.addWidget(split, 1)

        top = QtWidgets.QWidget()
        tv = QtWidgets.QVBoxLayout(top)
        tv.setContentsMargins(0, 0, 0, 0)
        self.table = QtWidgets.QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Color", "Normal", "Material"])
        self.table.setIconSize(QtCore.QSize(THUMB, THUMB))
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(THUMB + 8)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QtWidgets.QHeaderView.Fixed)
        hh.setSectionResizeMode(1, QtWidgets.QHeaderView.Fixed)
        hh.setSectionResizeMode(2, QtWidgets.QHeaderView.Stretch)
        self.table.setColumnWidth(0, THUMB + 26)
        self.table.setColumnWidth(1, THUMB + 34)
        self.table.setMinimumHeight(3 * (THUMB + 8) + 30)
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        tv.addWidget(self.table, 1)
        btns = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton("Select faces")
        b.setToolTip("Select every face that uses the highlighted material(s)")
        b.clicked.connect(lambda *_a: self._select_faces())
        btns.addWidget(b)
        b = QtWidgets.QPushButton("Assign new material to selected faces...")
        b.setToolTip("Make a new lambert + file node (named as you type) and assign it to the selected faces/objects")
        b.clicked.connect(lambda *_a: self._new_material())
        btns.addWidget(b, 1)
        tv.addLayout(btns)
        split.addWidget(top)

        # ---- details
        self.details = QtWidgets.QGroupBox("Material")
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QtWidgets.QWidget()
        scroll.setWidget(inner)
        dl = QtWidgets.QVBoxLayout(self.details)
        dl.setContentsMargins(4, 4, 4, 4)
        dl.addWidget(scroll)
        g = QtWidgets.QGridLayout(inner)
        g.setContentsMargins(2, 2, 2, 2)
        g.setColumnStretch(1, 1)
        r = 0

        def label(text, tip=""):
            l = QtWidgets.QLabel(text)
            l.setToolTip(tip)
            return l

        # name
        g.addWidget(label("Name"), r, 0)
        h = QtWidgets.QHBoxLayout()
        self.ed_name = QtWidgets.QLineEdit()
        self.ed_name.setToolTip("Material name. The game material file will be called <engine name>.vmat")
        self.ed_name.textChanged.connect(self._name_preview)
        self.ed_name.returnPressed.connect(self._rename)
        h.addWidget(self.ed_name, 1)
        b = QtWidgets.QPushButton("Rename")
        b.clicked.connect(lambda *_a: self._rename())
        h.addWidget(b)
        g.addLayout(h, r, 1)
        r += 1
        self.lbl_engine = QtWidgets.QLabel("")
        self.lbl_engine.setStyleSheet("color: #9a9a9a;")
        g.addWidget(self.lbl_engine, r, 1)
        r += 1
        # textures
        g.addWidget(label("Color texture", "Albedo image; its alpha channel is used for alpha test"), r, 0)
        self.row_color = PathRow()
        self.row_color.add_button("Browse", "Choose a colour image", self._browse_color)
        self.row_color.add_button("Reload", "Re-read the image from disk after saving it in Photoshop", self._reload)
        self.row_color.add_button("Folder", "Open the folder in Explorer", self._open_color_folder)
        self.btn_topng = self.row_color.add_button("To PNG", "Convert this image to PNG with Maya and use the PNG",
                                                   self._convert_color)
        g.addWidget(self.row_color, r, 1)
        r += 1
        g.addWidget(label("Normal map", "Tangent-space normal map (optional)"), r, 0)
        self.row_normal = PathRow()
        self.row_normal.add_button("Browse", "Choose a tangent-space normal map", self._browse_normal)
        self.row_normal.add_button("Clear", "Remove the normal map from this material", self._clear_normal)
        g.addWidget(self.row_normal, r, 1)
        r += 1
        sep = QtWidgets.QFrame()
        sep.setFrameShape(QtWidgets.QFrame.HLine)
        g.addWidget(sep, r, 0, 1, 2)
        r += 1
        g.addWidget(_note("Deadlock settings (stored on the shader as s2_* attributes, used when the mod is built)"),
                    r, 0, 1, 2)
        r += 1
        self.cb_alpha = QtWidgets.QComboBox()
        self.cb_alpha.addItem("Auto (texture alpha)", None)
        self.cb_alpha.addItem("Force on", True)
        self.cb_alpha.addItem("Force off", False)
        self.cb_alpha.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.cb_alpha.setToolTip("Auto = only when the colour texture has transparent pixels. Force on = cut holes where the "
                                 "colour texture's alpha is low (hair cards, leaves, lace). Force off = ignore alpha.")
        self.cb_alpha.currentIndexChanged.connect(lambda *_a: self._set("s2_alpha_test", self.cb_alpha.currentData()))
        g.addWidget(label("Alpha test", self.cb_alpha.toolTip()), r, 0)
        g.addWidget(self.cb_alpha, r, 1)
        r += 1
        self.chk_double = QtWidgets.QCheckBox("Double sided (render back faces)")
        self.chk_double.setToolTip("Cloth, capes, single-plane hair: show both sides of the faces")
        self.chk_double.toggled.connect(lambda v: self._set("s2_double_sided", bool(v)))
        g.addWidget(self.chk_double, r, 1)
        r += 1
        self.sl_rough = SliderSpin()
        self.sl_rough.changed.connect(lambda v: self._set("s2_roughness", v))
        g.addWidget(label("Roughness", "0 = mirror, 1 = matte"), r, 0)
        g.addWidget(self.sl_rough, r, 1)
        r += 1
        self.sl_metal = SliderSpin()
        self.sl_metal.changed.connect(lambda v: self._set("s2_metalness", v))
        g.addWidget(label("Metalness", "0 = skin/cloth, 1 = metal"), r, 0)
        g.addWidget(self.sl_metal, r, 1)
        r += 1
        h = QtWidgets.QHBoxLayout()
        self.btn_outline = QtWidgets.QPushButton("")
        self.btn_outline.setFixedWidth(60)
        self.btn_outline.setToolTip("Colour of the black-ish outline Deadlock draws around the model")
        self.btn_outline.clicked.connect(self._pick_outline)
        h.addWidget(self.btn_outline)
        h.addWidget(QtWidgets.QLabel("strength"))
        self.sl_outline = SliderSpin()
        self.sl_outline.changed.connect(lambda v: self._set("s2_outline_strength", v))
        self.sl_outline.setToolTip("0 = no outline on this material, 1 = full")
        h.addWidget(self.sl_outline, 1)
        g.addWidget(label("Outline", "Outline tint + strength"), r, 0)
        g.addLayout(h, r, 1)
        r += 1
        self.sl_rim = SliderSpin()
        self.sl_rim.changed.connect(lambda v: self._set("s2_rim_light", v))
        g.addWidget(label("Rim light", "Strength of the edge highlight"), r, 0)
        g.addWidget(self.sl_rim, r, 1)
        r += 1
        self.row_illum = PathRow()
        self.row_illum.add_button("Browse", "Emissive (glow) mask image: white = glows", self._browse_illum)
        self.row_illum.add_button("Clear", "No self-illumination", self._clear_illum)
        g.addWidget(label("Self-illum mask", "Emissive mask: white = glowing parts (eyes, runes)"), r, 0)
        g.addWidget(self.row_illum, r, 1)
        r += 1
        b = QtWidgets.QPushButton("Reset Deadlock settings to defaults")
        b.clicked.connect(lambda *_a: self._reset_settings())
        g.addWidget(b, r, 1)
        r += 1
        g.setRowStretch(r, 1)
        split.addWidget(self.details)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 4)
        split.setChildrenCollapsible(False)
        self.details.setMinimumHeight(260)
        self.sub.addTab(page, "Materials")
        self._set_details_enabled(False)

    # ---- table
    def refresh(self):
        keep = [r.shader for r in self.current_rows()]
        key = self.scope_key()
        try:
            scope = "other" if key == "other" else key
            self.meshes = tx.resolve_meshes("auto" if scope == "auto" else scope) if scope != "other" else \
                tx.resolve_meshes("other")
            self.rows = tx.list_materials(self.meshes)
        except Exception as e:  # noqa: BLE001
            self.meshes, self.rows = [], []
            self.log("Textures tab: %s" % e)
        self._fill_table(keep)
        n = len(self.meshes)
        self.lbl_scope.setText("%d mesh%s, %d material%s%s" % (
            n, "" if n == 1 else "es", len(self.rows), "" if len(self.rows) == 1 else "s",
            "" if n else "  -  nothing to show: select meshes or import a custom model first"))
        self._refresh_checker_button()

    def _fill_table(self, keep=()):
        self._loading = True
        t = self.table
        t.clearSelection()
        t.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            c = QtWidgets.QTableWidgetItem()
            c.setIcon(QtGui.QIcon(thumbnail(r.color_path)))
            c.setToolTip(r.color_path or "no colour texture (flat colour)")
            t.setItem(i, 0, c)
            n = QtWidgets.QTableWidgetItem()
            n.setIcon(QtGui.QIcon(thumbnail(r.normal_path)))
            n.setToolTip(r.normal_path or "no normal map")
            t.setItem(i, 1, n)
            tex = os.path.basename(r.color_path) if r.color_path else "no texture"
            m = QtWidgets.QTableWidgetItem("%s\n%s.vmat   %d faces\n%s" % (
                r.display_name, r.engine_name, r.face_count, tex))
            m.setToolTip("Shader %s\nEngine material: %s.vmat\nUsed by: %s" % (
                r.shader, r.engine_name, ", ".join(sorted(x.split("|")[-1] for x in r.meshes))))
            f = m.font()
            m.setFont(f)
            t.setItem(i, 2, m)
        self._loading = False
        sel = [i for i, r in enumerate(self.rows) if r.shader in keep] or ([0] if self.rows else [])
        for i in sel[:1]:
            t.selectRow(i)
        if not self.rows:
            self._on_row_selected()

    def _on_row_selected(self):
        if self._loading:
            return
        rows = self.current_rows()
        self._set_details_enabled(bool(rows))
        self._loading = True
        try:
            if not rows:
                self.details.setTitle("Material")
                self.ed_name.setText("")
                self.row_color.set_path("")
                self.row_normal.set_path("")
                self.row_illum.set_path("")
                return
            r = rows[0]
            extra = "" if len(rows) == 1 else "  (+%d more: settings apply to all selected)" % (len(rows) - 1)
            self.details.setTitle("Material: %s%s" % (r.display_name, extra))
            self.ed_name.setText(r.display_name)
            self.row_color.set_path(r.color_path)
            self.row_normal.set_path(r.normal_path)
            self.btn_topng.setEnabled(bool(r.color_path) and os.path.isfile(r.color_path)
                                      and not r.color_path.lower().endswith(".png"))
            s = r.settings
            d = texcheck.S2_SETTINGS
            self.cb_alpha.setCurrentIndex({None: 0, True: 1, False: 2}[s["s2_alpha_test"]])
            self.chk_double.setChecked(bool(s["s2_double_sided"]))
            self.sl_rough.set_value(s["s2_roughness"] if s["s2_roughness"] is not None else d["s2_roughness"][1])
            self.sl_metal.set_value(s["s2_metalness"] if s["s2_metalness"] is not None else d["s2_metalness"][1])
            self.sl_outline.set_value(s["s2_outline_strength"] if s["s2_outline_strength"] is not None
                                      else d["s2_outline_strength"][1])
            self.sl_rim.set_value(s["s2_rim_light"] if s["s2_rim_light"] is not None else d["s2_rim_light"][1])
            self._show_outline(s["s2_outline_tint"] or d["s2_outline_tint"][1])
            self.row_illum.set_path(s["s2_self_illum"] or "")
        finally:
            self._loading = False
        self._name_preview()

    def _set_details_enabled(self, on):
        self.details.setEnabled(on)

    def _name_preview(self, *_a):
        t = self.ed_name.text()
        self.lbl_engine.setText("game file: %s.vmat" % sanitize_name(t) if t.strip() else "")

    def _row_changed(self, shader=None):
        """Refresh the table texts/thumbnails after an edit, keeping the selection."""
        keep = [r.shader for r in self.current_rows()]
        if shader and shader not in keep:
            keep.append(shader)
        self.rows = tx.list_materials(self.meshes)
        self._fill_table(keep)
        self._on_row_selected()

    # ---- actions
    def _select_faces(self):
        rows = self.current_rows()
        if not rows:
            return
        n = self._safe("Select faces", lambda: tx.select_material_faces(rows))
        self.log("selected %s faces of %s" % (n, ", ".join(r.display_name for r in rows)))

    def _new_material(self):
        faces = tx.selected_faces()
        if not faces:
            QtWidgets.QMessageBox.information(self, TITLE, "Select some faces (or whole objects) in the viewport first.")
            return
        name, ok = QtWidgets.QInputDialog.getText(self, "New material", "Material name:", text="my_material")
        if not ok or not name.strip():
            return
        path, _f = QtWidgets.QFileDialog.getOpenFileName(self, "Color texture for %s (cancel = none)" % name,
                                                         self._start_dir(), IMG_FILTER)
        sh = self._safe("New material", lambda: tx.assign_new_material(name, faces, path or None))
        if sh:
            self.log("created %s (game file %s.vmat) on %d component group(s)" % (sh, sanitize_name(name), len(faces)))
            if not self.meshes:
                self.scope.setCurrentIndex(0)
            self.refresh()
            for i, r in enumerate(self.rows):
                if r.shader == sh:
                    self.table.selectRow(i)

    def _rename(self):
        rows = self.current_rows()
        if not rows or self._loading:
            return
        new = self.ed_name.text().strip()
        if not new or new == rows[0].display_name:
            return
        res = self._safe("Rename material", lambda: tx.rename_material(rows[0].shader, new))
        if res:
            self.log("renamed -> %s (game file %s.vmat)" % (res[0], res[1]))
            self._row_changed(res[0])

    def _start_dir(self):
        rows = self.current_rows()
        for r in rows:
            for p in (r.color_path, r.normal_path):
                if p and os.path.isdir(os.path.dirname(p)):
                    return os.path.dirname(p)
        try:
            return cmds.workspace(query=True, rootDirectory=True)
        except Exception:
            return ""

    def _browse_color(self):
        rows = self.current_rows()
        if not rows:
            return
        p, _f = QtWidgets.QFileDialog.getOpenFileName(self, "Color texture", self._start_dir(), IMG_FILTER)
        if p:
            self._safe("Set color texture", lambda: tx.set_color_texture(rows[0].shader, p))
            self._row_changed()

    def _reload(self):
        rows = self.current_rows()
        if rows:
            _thumb_cache.clear()
            self._safe("Reload textures", lambda: [tx.reload_texture(r.shader) for r in rows])
            self._row_changed()
            self.log("reloaded textures of %s" % ", ".join(r.display_name for r in rows))

    def _open_color_folder(self):
        rows = self.current_rows()
        if rows and not tx.open_folder(rows[0].color_path or self._start_dir()):
            self.log("no folder to open (no texture set)")

    def _convert_color(self):
        rows = self.current_rows()
        if not rows or not rows[0].color_path:
            return
        r = rows[0]

        def work():
            dst = tx.convert_to_png(r.color_path)
            tx.set_color_texture(r.shader, dst)
            return dst
        dst = self._safe("Convert to PNG", work)
        if dst:
            self.log("converted -> %s" % dst)
            self._row_changed()

    def _browse_normal(self):
        rows = self.current_rows()
        if not rows:
            return
        p, _f = QtWidgets.QFileDialog.getOpenFileName(self, "Normal map (tangent space)", self._start_dir(), IMG_FILTER)
        if p:
            self._safe("Set normal map", lambda: tx.set_normal_texture(rows[0].shader, p))
            self._row_changed()

    def _clear_normal(self):
        rows = self.current_rows()
        if rows:
            self._safe("Clear normal map", lambda: tx.clear_normal_texture(rows[0].shader))
            self._row_changed()

    def _browse_illum(self):
        p, _f = QtWidgets.QFileDialog.getOpenFileName(self, "Self-illumination mask", self._start_dir(), IMG_FILTER)
        if p:
            self._set("s2_self_illum", p)
            self.row_illum.set_path(p)

    def _clear_illum(self):
        self._set("s2_self_illum", None)
        self.row_illum.set_path("")

    # ---- settings
    def _set(self, attr, value):
        if self._loading:
            return
        rows = self.current_rows()
        if not rows:
            return

        def work():
            for r in rows:
                mx.set_s2_setting(r.shader, attr, value)
                r.settings[attr] = value
        self._safe("Set " + attr, work)

    def _show_outline(self, rgb):
        c = QtGui.QColor.fromRgbF(*[min(max(float(x), 0.0), 1.0) for x in rgb[:3]])
        self.btn_outline.setStyleSheet("QPushButton { background-color: %s; border: 1px solid #888; }" % c.name())
        self._outline_rgb = tuple(rgb[:3])

    def _pick_outline(self):
        cur = QtGui.QColor.fromRgbF(*[min(max(float(x), 0.0), 1.0) for x in getattr(self, "_outline_rgb", (0, 0, 0))])
        c = QtWidgets.QColorDialog.getColor(cur, self, "Outline tint")
        if c.isValid():
            rgb = (c.redF(), c.greenF(), c.blueF())
            self._show_outline(rgb)
            self._set("s2_outline_tint", rgb)

    def _reset_settings(self):
        rows = self.current_rows()
        if rows:
            self._safe("Reset settings", lambda: [mx.clear_s2_settings(r.shader) for r in rows])
            self._row_changed()

    # ======================================================================= hero page
    def _build_hero(self):
        page = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(page)
        v.setContentsMargins(6, 6, 6, 6)
        v.addWidget(_note("Show the hero's real textures on the imported hero meshes (and keep them as reference or as "
                          "a template to paint over). The textures come from your Deadlock install via Source2Viewer "
                          "and are cached in the workspace."))
        h = QtWidgets.QHBoxLayout()
        h.addWidget(QtWidgets.QLabel("Hero:"))
        self.ed_hero = QtWidgets.QLineEdit()
        self.ed_hero.setPlaceholderText("hero group in the scene (e.g. necro_hero) or codename")
        h.addWidget(self.ed_hero, 1)
        b = QtWidgets.QPushButton("Find")
        b.setToolTip("Use the hero group found in the scene")
        b.clicked.connect(lambda *_a: self._find_hero())
        h.addWidget(b)
        v.addLayout(h)
        self.chk_hero_normals = QtWidgets.QCheckBox("Also load the hero normal maps")
        v.addWidget(self.chk_hero_normals)
        h = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton("Load hero textures onto hero meshes")
        b.setToolTip("Extract the hero's materials/textures (first time takes a few seconds) and assign them")
        b.clicked.connect(lambda *_a: self._load_hero())
        h.addWidget(b, 1)
        b = QtWidgets.QPushButton("Open hero texture folder")
        b.setToolTip("Reference PNGs: copy/open them in Photoshop as templates")
        b.clicked.connect(lambda *_a: self._open_hero_folder())
        h.addWidget(b)
        v.addLayout(h)
        self.lbl_hero = QtWidgets.QLabel("")
        self.lbl_hero.setWordWrap(True)
        v.addWidget(self.lbl_hero)
        self.hero_list = QtWidgets.QListWidget()
        self.hero_list.setViewMode(QtWidgets.QListView.IconMode)
        self.hero_list.setIconSize(QtCore.QSize(96, 96))
        self.hero_list.setResizeMode(QtWidgets.QListView.Adjust)
        self.hero_list.setMovement(QtWidgets.QListView.Static)
        self.hero_list.setSpacing(6)
        self.hero_list.setWordWrap(True)
        self.hero_list.setToolTip("Double-click to open the PNG in your image editor")
        self.hero_list.itemDoubleClicked.connect(lambda it: _open_file(it.data(Qt.UserRole)))
        v.addWidget(self.hero_list, 1)
        self.sub.addTab(page, "Hero reference")

    def _hero_ref(self):
        t = self.ed_hero.text().strip()
        if t:
            return t
        self._find_hero()
        return self.ed_hero.text().strip()

    def _find_hero(self):
        from ..maya_io import hero_workflow as hw
        g = (self.panel.state.get("hero_group") or "") if hasattr(self.panel, "state") else ""
        if not g or not cmds.objExists(g):
            g = hw.find_group("hero") or ""
        self.ed_hero.setText(g.split("|")[-1] if g else "")
        if g:
            self._fill_hero_list(g)
        return g

    def _fill_hero_list(self, hero):
        self.hero_list.clear()
        try:
            files = tx.hero_texture_files(hero)
        except Exception:
            files = []
        for name, png in files:
            it = QtWidgets.QListWidgetItem(QtGui.QIcon(thumbnail(png, 96)), name)
            it.setData(Qt.UserRole, png)
            it.setToolTip(png)
            self.hero_list.addItem(it)

    def _load_hero(self):
        hero = self._hero_ref()
        if not hero:
            self.log("No hero in the scene: import a hero in the Model Swap tab first.")
            return

        def work():
            res = tx.load_hero_textures(hero, normals=self.chk_hero_normals.isChecked(), log=self.log)
            return res
        res = self.panel.run("Load hero textures", work)
        if res:
            self.lbl_hero.setText("%d hero materials, %d shaders textured%s.\nFolder: %s" % (
                res["vmats"], len(res["assigned"]),
                (", %d without a matching texture" % len(res["missing"])) if res["missing"] else "", res["folder"]))
            self._fill_hero_list(hero)
            self.refresh()

    def _open_hero_folder(self):
        hero = self._hero_ref()
        if not hero:
            return
        d = tx.hero_texture_dir(hero)
        if not tx.open_folder(d):
            self.log("Hero textures not extracted yet: press 'Load hero textures' first (%s)" % d)

    # ======================================================================= UV page
    def _build_uv(self):
        page = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(page)
        v.setContentsMargins(6, 6, 6, 6)
        b = QtWidgets.QPushButton("Open UV Editor on the selection")
        b.setToolTip("Selects the highlighted material's faces (or your current selection) and frames them")
        b.clicked.connect(lambda *_a: self._uv_editor())
        v.addWidget(b)

        g = QtWidgets.QGridLayout()
        g.setColumnStretch(1, 1)
        g.addWidget(QtWidgets.QLabel("Size"), 0, 0)
        self.cb_size = QtWidgets.QComboBox()
        for s in (1024, 2048, 4096):
            self.cb_size.addItem("%d x %d" % (s, s), s)
        self.cb_size.setCurrentIndex(1)
        g.addWidget(self.cb_size, 0, 1)
        self.chk_aa = QtWidgets.QCheckBox("Anti-alias")
        self.chk_aa.setChecked(True)
        g.addWidget(self.chk_aa, 1, 1)
        g.addWidget(QtWidgets.QLabel("Lines"), 2, 0)
        self.cb_line = QtWidgets.QComboBox()
        for k in ("white", "black", "red"):
            self.cb_line.addItem(k, k)
        g.addWidget(self.cb_line, 2, 1)
        g.addWidget(QtWidgets.QLabel("Folder"), 3, 0)
        self.row_out = PathRow()
        self.row_out.edit.setReadOnly(False)
        self.row_out.add_button("Browse", "Choose the output folder", self._browse_out)
        self.row_out.add_button("Open", "Open the folder", lambda: tx.open_folder(self.row_out.edit.text()))
        g.addWidget(self.row_out, 3, 1)
        self.chk_all = QtWidgets.QCheckBox("All materials of the scope (otherwise only the highlighted ones)")
        g.addWidget(self.chk_all, 4, 0, 1, 2)
        box = _group("UV snapshot (PNG for painting)", g)
        v.addWidget(box)
        b = QtWidgets.QPushButton("Export UV snapshot per material  (<material>_uv.png)")
        b.clicked.connect(lambda *_a: self._snapshot())
        v.addWidget(b)
        v.addWidget(_note("Only the 0..1 tile is exported. The PNG has transparent background and the UV wires on "
                          "top: use it as a layer template in Photoshop."))
        self.btn_checker = QtWidgets.QPushButton("Checker preview")
        self.btn_checker.setCheckable(True)
        self.btn_checker.setToolTip("Temporarily replace the colour textures with a checker to see UV stretching. "
                                    "Click again to restore your textures exactly.")
        self.btn_checker.setStyleSheet("QPushButton:checked { background-color: #b5651d; color: white; }")
        self.btn_checker.clicked.connect(self._toggle_checker)
        v.addWidget(self.btn_checker)
        self.lbl_checker = _note("Checker is off.")
        v.addWidget(self.lbl_checker)
        v.addStretch(1)
        self.sub.addTab(page, "UV tools")
        self._default_out()

    def _default_out(self):
        try:
            from . import panel as P
            d = os.path.join(P.workspace_dir(), "uv_snapshots")
        except Exception:
            d = os.path.join(os.path.expanduser("~"), "uv_snapshots")
        self.row_out.set_path(d, True)

    def _browse_out(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "UV snapshot folder", self.row_out.edit.text())
        if d:
            self.row_out.set_path(d, True)

    def _uv_editor(self):
        rows = self.current_rows()

        def work():
            if rows:
                tx.select_material_faces(rows)
            elif not cmds.ls(selection=True) and self.meshes:
                cmds.select(self.meshes, replace=True)
            return tx.open_uv_editor()
        self._safe("Open UV Editor", work)

    def _snapshot(self):
        rows = self.rows if self.chk_all.isChecked() else self.current_rows()
        if not rows:
            self.log("No materials to export: pick some in the Materials tab.")
            return
        out = self.row_out.edit.text().strip()
        size = self.cb_size.currentData()
        aa = self.chk_aa.isChecked()
        line = self.cb_line.currentData()

        def work():
            files = []
            for i, r in enumerate(rows):
                self.panel.set_progress(i / float(len(rows)), "UV snapshot %s" % r.engine_name)
                files.append(tx.uv_snapshot(r, out, size, aa, line))
            return files
        files = self.panel.run("UV snapshot", work)
        if files:
            for f in files:
                self.log("wrote " + f)
            self.last_snapshots = files

    def _toggle_checker(self, on):
        shaders = self.all_shaders()
        if not shaders:
            self.btn_checker.setChecked(False)
            self.log("No materials in scope.")
            return
        if on:
            n = self._safe("Checker on", lambda: tx.checker_on(shaders))
        else:
            n = self._safe("Checker off", lambda: tx.checker_off(shaders))
        self._refresh_checker_button()
        self.log("checker %s (%s materials)" % ("ON" if on else "off, textures restored", n))

    def _refresh_checker_button(self):
        try:
            on = tx.checker_active(self.all_shaders()) if self.rows else False
        except Exception:
            on = False
        self.btn_checker.blockSignals(True)
        self.btn_checker.setChecked(on)
        self.btn_checker.blockSignals(False)
        self.lbl_checker.setText("Checker is ON: textures are temporarily replaced (the build always uses your "
                                 "real textures)." if on else "Checker is off.")

    # ======================================================================= checks page
    def _build_checks(self):
        page = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(page)
        v.setContentsMargins(6, 6, 6, 6)
        h = QtWidgets.QHBoxLayout()
        for text, fn, tip in (("Check UVs", self._check_uvs, "No UVs, outside 0..1, flipped, zero area, overlaps, UV sets"),
                              ("Check textures", self._check_textures,
                               "Missing files, size, format, alpha use"),
                              ("Check all", self._check_all, "Both")):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda *_a, f=fn: f())
            h.addWidget(b)
        v.addLayout(h)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabels(["", "Check", "Faces"])
        self.tree.setRootIsDecorated(True)
        self.tree.setColumnWidth(0, 60)
        self.tree.header().setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        self.tree.itemSelectionChanged.connect(self._check_selected)
        self.tree.itemDoubleClicked.connect(lambda *_a: self._select_components())
        v.addWidget(self.tree, 1)
        self.txt_check = QtWidgets.QPlainTextEdit()
        self.txt_check.setReadOnly(True)
        self.txt_check.setMaximumHeight(90)
        v.addWidget(self.txt_check)
        h = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton("Select flagged faces")
        b.setToolTip("Select the faces of the highlighted result in the viewport (double-click does the same)")
        b.clicked.connect(lambda *_a: self._select_components())
        h.addWidget(b)
        self.lbl_summary = QtWidgets.QLabel("")
        h.addWidget(self.lbl_summary, 1)
        v.addLayout(h)
        self.sub.addTab(page, "Checks")

    def _scope_meshes(self):
        if not self.meshes:
            self.refresh()
        return self.meshes

    def _run_checks(self, uv, tex):
        meshes = self._scope_meshes()
        if not meshes:
            self.log("Nothing to check: select meshes or import a custom model.")
            return

        def work():
            out = []
            if uv:
                out += tx.check_uvs(meshes)
            if tex:
                out += tx.check_textures(meshes)
            return out
        items = self.panel.run("Check %s" % ("UVs + textures" if uv and tex else "UVs" if uv else "textures"), work)
        if items is None:
            return
        self._show_checks(items)

    def _check_uvs(self):
        self._run_checks(True, False)

    def _check_textures(self):
        self._run_checks(False, True)

    def _check_all(self):
        self._run_checks(True, True)

    def _show_checks(self, items):
        self._check_items = items
        self.tree.clear()
        counts = {}
        items = sorted(items, key=lambda i: (texcheck.level_rank(i.level), i.code))
        groups = {}
        for it in items:
            counts[it.level] = counts.get(it.level, 0) + 1
            if not it.items and it.shader and it.level != "ok":
                groups.setdefault((it.code, it.level), []).append(it)
        done = set()
        for it in items:
            key = (it.code, it.level)
            if key in groups and len(groups[key]) > 1:
                if key in done:
                    continue
                done.add(key)
                grp = groups[key]
                top = QtWidgets.QTreeWidgetItem([LEVEL_TEXT.get(it.level, it.level),
                                                 "%s  (%d materials)" % (GROUP_TITLES.get(it.code, it.code), len(grp)), ""])
                self._style_top(top, it)
                self.tree.addTopLevelItem(top)
                for g in grp:
                    ch = QtWidgets.QTreeWidgetItem(["", g.title, ""])
                    ch.setData(0, Qt.UserRole, g)
                    ch.setToolTip(1, g.message)
                    top.addChild(ch)
                continue
            top = QtWidgets.QTreeWidgetItem([LEVEL_TEXT.get(it.level, it.level), it.title,
                                             str(it.count) if it.count else ""])
            self._style_top(top, it)
            self.tree.addTopLevelItem(top)
            for shape, ids in sorted(it.items.items()):
                ch = QtWidgets.QTreeWidgetItem(["", shape.split("|")[-1], str(len(ids))])
                ch.setData(0, Qt.UserRole, (it, shape))
                top.addChild(ch)
            if it.items:
                top.setExpanded(len(it.items) <= 4)
        self.lbl_summary.setText("%d error, %d warning, %d info" % (counts.get("error", 0), counts.get("warn", 0),
                                                                    counts.get("info", 0)))
        for it in items:
            if it.level != "ok":
                self.log("[%s] %s%s" % (LEVEL_TEXT.get(it.level, it.level), it.title,
                                        (" (%d faces)" % it.count) if it.count else ""))

    def _style_top(self, top, it):
        top.setForeground(0, QtGui.QBrush(QtGui.QColor(LEVEL_COLOR.get(it.level, "#cccccc"))))
        top.setData(0, Qt.UserRole, it)
        top.setToolTip(1, it.message)

    def _check_selected(self):
        sel = self.tree.selectedItems()
        if sel:
            d = sel[0].data(0, Qt.UserRole)
            it = d[0] if isinstance(d, tuple) else d
            self.txt_check.setPlainText("%s\n%s" % (it.title, it.message))

    def _select_components(self):
        sel = self.tree.selectedItems()
        if not sel:
            return
        d = sel[0].data(0, Qt.UserRole)
        if isinstance(d, tuple):
            it, shape = d
            tmp = tx.CheckItem(it.code, it.level, it.title, items={shape: it.items[shape]})
            n = self._safe("Select flagged", lambda: tx.select_items([tmp]))
        else:
            n = self._safe("Select flagged", lambda: tx.select_items([d]))
        if n:
            self.log("selected %d flagged faces" % n)
        else:
            self.log("nothing to select for this result")
