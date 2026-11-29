"""Build the tester/creator release zip.

    python tools/build_release.py [--no-s2v] [--publish]

--publish uploads the zip as GitHub release v<version> (needs the gh CLI, logged in).  Installed copies of the
plug-in find it through their update check.  Bump __version__ in source2_tools/scripts/source2_tools/__init__.py
first: the updater only offers versions newer than the installed one.

Output: dist/Source2Tools_Maya_v<version>.zip containing
    Source2Tools_Maya_v<version>/
        README.md + images/       (the creator guide)
        source2_tools/            (the Maya module: plug-ins, scripts, icons, install, bin/Source2Viewer-CLI)
"""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
MODULE = os.path.join(REPO, "source2_tools")
S2V = os.path.join(REPO, "tools", "Source2Viewer-CLI")
SKIP_DIRS = {"__pycache__", ".pytest_cache"}
SKIP_EXT = {".pyc", ".pyo"}
sys.path.insert(0, os.path.join(MODULE, "scripts"))
from source2_tools.pipeline.updater import GITHUB_REPO  # noqa: E402


def version():
    txt = open(os.path.join(MODULE, "scripts", "source2_tools", "__init__.py"), encoding="utf-8").read()
    return re.search(r'__version__\s*=\s*"([^"]+)"', txt).group(1)


def copy_module(dst):
    for dirpath, dirs, files in os.walk(MODULE):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        rel = os.path.relpath(dirpath, MODULE)
        for f in files:
            if os.path.splitext(f)[1].lower() in SKIP_EXT:
                continue
            out = os.path.join(dst, rel, f)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            shutil.copy2(os.path.join(dirpath, f), out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-s2v", action="store_true", help="don't bundle Source2Viewer-CLI")
    ap.add_argument("--publish", action="store_true", help="create GitHub release v<version> with the zip")
    ap.add_argument("--notes", default="", help="release notes (markdown) for --publish; default: generated")
    a = ap.parse_args()
    ver = version()
    name = "Source2Tools_Maya_v%s" % ver
    stage = os.path.join(REPO, "build", "release", name)
    if os.path.isdir(stage):
        shutil.rmtree(stage)
    copy_module(os.path.join(stage, "source2_tools"))
    if not a.no_s2v:
        exe = os.path.join(S2V, "Source2Viewer-CLI.exe")
        if not os.path.isfile(exe):
            sys.exit("Source2Viewer-CLI.exe not found in %s (or pass --no-s2v)" % S2V)
        bin_dir = os.path.join(stage, "source2_tools", "bin")
        os.makedirs(bin_dir, exist_ok=True)
        for f in os.listdir(S2V):
            if f.lower().endswith((".exe", ".dll", ".txt")):
                shutil.copy2(os.path.join(S2V, f), os.path.join(bin_dir, f))
    shutil.copy2(os.path.join(REPO, "README.md"), os.path.join(stage, "README.md"))
    shutil.copytree(os.path.join(REPO, "images"), os.path.join(stage, "images"))

    os.makedirs(os.path.join(REPO, "dist"), exist_ok=True)
    out = os.path.join(REPO, "dist", name + ".zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for dirpath, _dirs, files in os.walk(stage):
            for f in files:
                p = os.path.join(dirpath, f)
                z.write(p, os.path.relpath(p, os.path.dirname(stage)))
    h = hashlib.sha256(open(out, "rb").read()).hexdigest()
    print("built %s (%.1f MB) sha256 %s" % (out, os.path.getsize(out) / 1e6, h))
    if a.publish:
        publish(ver, out, a.notes)


def publish(ver, zip_path, notes=""):
    tag = "v" + ver
    if subprocess.run(["gh", "release", "view", tag, "--repo", GITHUB_REPO], capture_output=True).returncode == 0:
        sys.exit("release %s already exists on %s; bump __version__ first" % (tag, GITHUB_REPO))
    cmd = ["gh", "release", "create", tag, zip_path, "--repo", GITHUB_REPO, "--title", "Source2 Tools " + ver]
    cmd += ["--notes", notes] if notes else ["--generate-notes"]
    subprocess.run(cmd, check=True)
    print("published %s on %s" % (tag, GITHUB_REPO))


if __name__ == "__main__":
    main()
