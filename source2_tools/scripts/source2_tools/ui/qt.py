"""PySide6 (Maya 2025+) / PySide2 (Maya 2023-2024) shim."""
from __future__ import annotations

try:  # Maya 2025+ (Qt 6)
    from PySide6 import QtCore, QtGui, QtWidgets
    from shiboken6 import wrapInstance, isValid
    QT_BINDING = "PySide6"
except ImportError:  # Maya 2023 / 2024 (Qt 5)
    from PySide2 import QtCore, QtGui, QtWidgets
    from shiboken2 import wrapInstance, isValid
    QT_BINDING = "PySide2"

# QAction moved from QtWidgets to QtGui in Qt6
QAction = getattr(QtGui, "QAction", None) or QtWidgets.QAction
Signal = QtCore.Signal
Slot = QtCore.Slot
Qt = QtCore.Qt


def maya_main_window():
    """The Maya main window as a QWidget (None when running without GUI)."""
    try:
        import maya.OpenMayaUI as omui
        ptr = omui.MQtUtil.mainWindow()
        if ptr is None:
            return None
        return wrapInstance(int(ptr), QtWidgets.QWidget)
    except Exception:
        return None


def exec_dialog(dlg):
    """Run a modal dialog (exec_ in PySide2, exec in PySide6)."""
    fn = getattr(dlg, "exec", None) or getattr(dlg, "exec_")
    return fn()


def wrap_control(name, base=None):
    """Wrap a Maya UI control by name into a QWidget."""
    import maya.OpenMayaUI as omui
    ptr = omui.MQtUtil.findControl(name)
    if ptr is None:
        return None
    return wrapInstance(int(ptr), base or QtWidgets.QWidget)


def add_widget_to_current_parent(widget, omui=None):
    """Documented uiScript-restore pattern: parent ``widget`` into the layout Maya is currently building
    (``MQtUtil.getCurrentParent``) via ``MQtUtil.addWidgetToMayaLayout``.  Returns True on success."""
    if omui is None:
        import maya.OpenMayaUI as omui
    parent = omui.MQtUtil.getCurrentParent()
    if parent is None:
        return False
    ptr = omui.MQtUtil.findControl(widget.objectName())
    if ptr is None:
        ptr = _widget_ptr(widget)
    if ptr is None:
        return False
    omui.MQtUtil.addWidgetToMayaLayout(int(ptr), int(parent))
    return True


def _widget_ptr(widget):
    try:
        try:
            from shiboken6 import getCppPointer
        except ImportError:
            from shiboken2 import getCppPointer
        return getCppPointer(widget)[0]
    except Exception:
        return None
