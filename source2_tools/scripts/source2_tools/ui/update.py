"""Update dialogs: a quiet daily check when Maya starts, and Source2 menu -> Check for updates.

Network work runs on a background thread; every dialog is shown on Maya's main thread.
The download and file swap are in ``source2_tools.pipeline.updater``.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import threading
import time
import traceback
import webbrowser

from maya import cmds
import maya.api.OpenMaya as om
import maya.utils

from .. import __version__
from ..pipeline import paths, updater

TITLE = "Source2 Tools update"
NOTES_MAX = 700


def _log(text):
    om.MGlobal.displayInfo("[Source2] " + text)


def _notes(rel):
    n = rel.get("notes") or ""
    return n if len(n) <= NOTES_MAX else n[:NOTES_MAX].rsplit("\n", 1)[0] + "\n..."


def check_on_startup():
    """Called when the plug-in loads.  Checks GitHub at most once a day, in the background, and only for
    installed copies (not in batch mode or a git checkout).  Turn it off in SET."""
    if cmds.about(batch=True) or os.environ.get("S2_NO_UPDATE_CHECK") or updater.is_dev_checkout():
        return None
    st = paths.Settings()
    if not updater.should_check(st):
        return None

    def work():
        try:
            rel = updater.check()
        except updater.UpdateError as e:
            _deferred(_log, "update check skipped: %s" % e)
            return
        except Exception:  # noqa: BLE001 - never let a background check break Maya startup
            return
        _deferred(_after_auto_check, rel)

    t = threading.Thread(target=work, name="source2_update_check", daemon=True)
    t.start()
    return t


def _deferred(fn, *args):
    maya.utils.executeDeferred(lambda: fn(*args))


def _after_auto_check(rel):
    st = paths.Settings()
    st.set("update_last_check", time.time())
    st.save()
    if updater.wants(rel, st):
        prompt(rel)


def check_now(*_a):
    """Menu / SET button: check right away and always say what was found."""
    cmds.waitCursor(state=True)
    try:
        rel = updater.check()
    except updater.UpdateError as e:
        rel = e
    finally:
        cmds.waitCursor(state=False)
    if isinstance(rel, updater.UpdateError):
        cmds.confirmDialog(title=TITLE, message=str(rel), button=["OK"])
        return None
    st = paths.Settings()
    st.set("update_last_check", time.time())
    st.save()
    if not rel:
        cmds.confirmDialog(title=TITLE, message="You're on the latest version (%s)." % __version__, button=["OK"])
        return None
    return prompt(rel)


def prompt(rel):
    """Ask what to do with a newer release: update now, read the notes, skip it, or later."""
    msg = "Source2 Tools %s is out (you have %s)." % (rel["version"], __version__)
    if rel.get("notes"):
        msg += "\n\nWhat's new:\n" + _notes(rel)
    buttons = ["Update now", "Release page", "Skip this version", "Later"]
    r = cmds.confirmDialog(title=TITLE, message=msg, button=buttons, defaultButton="Update now",
                           cancelButton="Later", dismissString="Later")
    if r == "Update now":
        return install(rel)
    if r == "Release page" and rel.get("page"):
        webbrowser.open(rel["page"])
    elif r == "Skip this version":
        st = paths.Settings()
        st.set("update_skip", rel["version"])
        st.save()
    return None


def install(rel):
    """Download and install ``rel``, then ask for a Maya restart.  Returns the new version or ``None``."""
    if updater.is_dev_checkout():
        cmds.confirmDialog(title=TITLE, button=["OK"],
                           message="This copy runs from a git checkout (%s).\nUpdate it with git instead."
                                   % paths.MODULE_ROOT)
        return None
    tmp = tempfile.mkdtemp(prefix="s2_dl_")
    cmds.progressWindow(title=TITLE, status="Downloading %s..." % rel["version"], progress=0, maxValue=100,
                        isInterruptable=False)
    try:
        zp = updater.download(rel, tmp, progress=lambda f: cmds.progressWindow(edit=True, progress=int(f * 100)))
        cmds.progressWindow(edit=True, status="Installing...", progress=100)
        version = updater.apply_update(zp)
    except updater.UpdateError as e:
        cmds.progressWindow(endProgress=True)
        cmds.confirmDialog(title=TITLE, message=str(e), button=["OK"])
        return None
    except Exception:  # noqa: BLE001
        cmds.progressWindow(endProgress=True)
        traceback.print_exc()
        cmds.confirmDialog(title=TITLE, button=["OK"],
                           message="The update failed. The details are in the Script Editor.")
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    cmds.progressWindow(endProgress=True)
    st = paths.Settings()
    st.set("update_skip", "")
    st.save()
    _log("updated to %s (old files kept in %s.previous)" % (version, paths.MODULE_ROOT))
    cmds.confirmDialog(title=TITLE, button=["OK"],
                       message="Updated to %s.\nRestart Maya to start using it." % version)
    return version
