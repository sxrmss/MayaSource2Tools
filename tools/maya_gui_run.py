"""Run a one-shot scenario inside the real Maya GUI and collect Qt screenshots of the UI.

    python tools/maya_gui_run.py <scenario.py> [--out DIR] [--timeout 600] [--keep-open]

The scenario is a python file executed inside GUI Maya (deferred until the UI is up). It gets these globals:
    REPO, OUT            repo root / output folder
    shot(name, widget=None)   save a PNG of the Maya main window (or a given QWidget) to OUT/<name>.png
    log(text)            append to OUT/log.txt
    done()               finish: Maya quits (unless --keep-open)
If the scenario returns without calling done(), done() is called automatically (unless it set KEEP_RUNNING=True,
e.g. while waiting on timers).  Exceptions are written to OUT/log.txt and Maya quits.
No network ports, no userSetup: Maya is started with -script pointing at a generated MEL bootstrap.
"""
import argparse
import os
import subprocess
import sys
import time

REPO = os.environ.get("S2_REPO") or os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
MAYA = os.environ.get("S2_MAYA_EXE", r"C:\Program Files\Autodesk\Maya2027\bin\maya.exe")

BOOT = r'''
import os, sys, traceback, runpy
import maya.cmds as cmds
import maya.utils
REPO = r"{repo}"
OUT = r"{out}"
KEEP_OPEN = {keep}
sys.path.insert(0, os.path.join(REPO, "source2_tools", "scripts"))

def log(text):
    with open(os.path.join(OUT, "log.txt"), "a", encoding="utf-8") as fh:
        fh.write(str(text) + "\n")

def _main_window():
    from source2_tools.ui import qt
    return qt.maya_main_window()

def shot(name, widget=None):
    from source2_tools.ui.qt import QtWidgets
    QtWidgets.QApplication.processEvents()
    cmds.refresh(force=True)
    w = widget or _main_window()
    pm = w.grab()
    path = os.path.join(OUT, name + ".png")
    pm.save(path, "PNG")
    log("shot " + path)
    return path

_finished = [False]
def done():
    if _finished[0]:
        return
    _finished[0] = True
    open(os.path.join(OUT, "DONE"), "w").write("done")
    if not KEEP_OPEN:
        cmds.evalDeferred(lambda: cmds.quit(force=True), lowestPriority=True)

def _run():
    try:
        cmds.loadPlugin(os.path.join(REPO, "source2_tools", "plug-ins", "source2_tools_plugin.py"), quiet=True)
        g = {{"REPO": REPO, "OUT": OUT, "shot": shot, "log": log, "done": done, "cmds": cmds}}
        res = runpy.run_path(r"{scenario}", init_globals=g)
        if not res.get("KEEP_RUNNING"):
            done()
    except Exception:
        log("SCENARIO ERROR\n" + traceback.format_exc())
        done()

maya.utils.executeDeferred(_run)
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario")
    ap.add_argument("--out", default=None)
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--keep-open", action="store_true")
    a = ap.parse_args()
    scenario = os.path.abspath(a.scenario)
    out = os.path.abspath(a.out or os.path.join(REPO, "research", "gui", os.path.splitext(os.path.basename(scenario))[0]))
    os.makedirs(out, exist_ok=True)
    for f in ("DONE", "log.txt"):
        if os.path.exists(os.path.join(out, f)):
            os.remove(os.path.join(out, f))
    boot_py = os.path.join(out, "_boot.py")
    with open(boot_py, "w", encoding="utf-8") as fh:
        fh.write(BOOT.format(repo=REPO, out=out, scenario=scenario, keep=bool(a.keep_open)))
    boot_mel = os.path.join(out, "_boot.mel")
    with open(boot_mel, "w", encoding="utf-8") as fh:
        fh.write('python("import runpy; runpy.run_path(r\'%s\')");\n' % boot_py.replace("\\", "/"))
    t0 = time.time()
    p = subprocess.Popen([MAYA, "-noAutoloadPlugins", "-script", boot_mel.replace("\\", "/")])
    try:
        while time.time() - t0 < a.timeout:
            if os.path.exists(os.path.join(out, "DONE")) and not a.keep_open:
                try:
                    p.wait(timeout=60)
                except subprocess.TimeoutExpired:
                    p.kill()
                break
            if p.poll() is not None:
                break
            time.sleep(2)
        else:
            print("TIMEOUT: killing Maya")
            p.kill()
    finally:
        if p.poll() is None and not a.keep_open:
            p.kill()
    print("elapsed %.0fs  out=%s" % (time.time() - t0, out))
    log = os.path.join(out, "log.txt")
    if os.path.exists(log):
        print(open(log, encoding="utf-8").read()[-4000:])


if __name__ == "__main__":
    main()
