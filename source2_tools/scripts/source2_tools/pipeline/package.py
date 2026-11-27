"""Collect compiled files, pack ``pakNN_dir.vpk`` and install into ``<Deadlock>/game/citadel/addons``.

What ships (ONLY):
  * the hero ``*.vmdl_c``
  * custom materials we compiled: ``*.vmat_c`` + their ``*.vtex_c``
What never ships: stub copies of original ``vmat_c`` (they are already in pak01), ``vnmskel_c`` /
``vnmclip_c`` / ``vnmgraph_c`` / ``vdata_c`` / ``vsnap_c`` and any other by-product of the CS2 compile.

Deadlock Mod Manager tracks its own files in ``addons/.dmm.json``; this module never touches that file
or any other mod's VPK (``uninstall`` only removes the exact file name it is given, and refuses names
that are not plain ``pakNN_dir.vpk``).
"""
from __future__ import annotations

import os
import re
import shutil
import time
from typing import Dict, Iterable, List, Optional, Tuple

from ..formats import vpk
from . import paths

SHIP_EXTENSIONS = (".vmdl_c", ".vmat_c", ".vtex_c")
NEVER_SHIP_EXTENSIONS = (".vnmskel_c", ".vnmclip_c", ".vnmgraph_c", ".vdata_c", ".vsnap_c", ".vanmgrph_c")
_PAK_RE = re.compile(r"(?:^|[_\-])pak(\d+)_dir\.vpk$", re.I)
_PLAIN_PAK_RE = re.compile(r"^pak\d{2}_dir\.vpk$", re.I)


class PackageError(RuntimeError):
    pass


# --------------------------------------------------------------------------- collecting
def game_relative(game_dir: str, path: str) -> str:
    rel = os.path.relpath(path, game_dir).replace("\\", "/")
    if rel.startswith(".."):
        raise PackageError("%s is not inside %s" % (path, game_dir))
    return rel.lower()


def build_ship_list(game_dir: str, vmdl_c: str, custom_outputs: Iterable[str] = (),
                    deadlock_root: Optional[str] = None, skip_existing_textures: bool = True) -> Dict[str, str]:
    """``{vpk path: source file}`` for the VPK.

    ``custom_outputs`` are the compiled custom ``vmat_c``/``vtex_c`` (``CompileResult.custom_outputs``).
    With ``deadlock_root`` given, textures that already exist byte-identically in pak01 under the same path
    (e.g. ``materials/default/*.vtex_c`` compiled as a dependency) are not shipped again.
    """
    files: Dict[str, str] = {}
    if not vmdl_c or not os.path.isfile(vmdl_c):
        raise PackageError("compiled model not found: %r" % (vmdl_c,))
    files[game_relative(game_dir, vmdl_c)] = vmdl_c
    reader = None
    if deadlock_root and skip_existing_textures:
        pak = paths.deadlock_pak01(deadlock_root)
        if os.path.isfile(pak):
            reader = vpk.VpkReader(pak)
    for p in custom_outputs:
        low = p.lower()
        if low.endswith(NEVER_SHIP_EXTENSIONS) or not low.endswith(SHIP_EXTENSIONS):
            continue
        rel = game_relative(game_dir, p)
        if reader is not None and rel.endswith(".vtex_c") and rel in reader:
            e = reader.entries[rel]
            if e.size == os.path.getsize(p) and e.crc == _crc_file(p):
                continue
        files[rel] = p
    return files


def _crc_file(path: str) -> int:
    import zlib
    with open(path, "rb") as f:
        return zlib.crc32(f.read()) & 0xFFFFFFFF


def stage_files(files: Dict[str, str], staging_dir: str) -> str:
    """Copy the ship list under ``staging_dir`` using game-relative paths (for inspection / --vpk_create)."""
    if os.path.isdir(staging_dir):
        shutil.rmtree(staging_dir)
    for vp, src in files.items():
        dst = os.path.join(staging_dir, *vp.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
    return staging_dir


def build_vpk(files: Dict[str, str], out_vpk: str) -> str:
    if not files:
        raise PackageError("nothing to pack")
    bad = [p for p in files if p.endswith(NEVER_SHIP_EXTENSIONS) or not p.endswith(SHIP_EXTENSIONS)]
    if bad:
        raise PackageError("refusing to pack non-shippable files: " + ", ".join(bad[:5]))
    vpk.write_vpk(out_vpk, files)
    problems = vpk.VpkReader(out_vpk).verify()
    if problems:
        raise PackageError("written VPK failed verification: " + "; ".join(problems[:3]))
    return out_vpk


# --------------------------------------------------------------------------- install
def used_pak_numbers(addons_dir: str) -> List[int]:
    nums = []
    if os.path.isdir(addons_dir):
        for fn in os.listdir(addons_dir):
            m = _PAK_RE.search(fn)
            if m:
                nums.append(int(m.group(1)))
    return sorted(nums)


def pick_pak_name(addons_dir: str, preferred: str = "pak03_dir.vpk") -> str:
    """``preferred`` if its number is unused, else the lowest unused number above it (then below)."""
    m = _PAK_RE.search(preferred)
    start = int(m.group(1)) if m else 3
    used = set(used_pak_numbers(addons_dir))
    for n in list(range(start, 100)) + list(range(1, start)):
        if n not in used:
            return "pak%02d_dir.vpk" % n
    raise PackageError("no free pakNN slot in " + addons_dir)


def install_vpk(vpk_path: str, deadlock_root: str, name: Optional[str] = None, overwrite: bool = False) -> str:
    """Copy a built VPK to ``<Deadlock>/game/citadel/addons/<name>`` (name defaults to a free pakNN)."""
    addons = paths.deadlock_addons_dir(deadlock_root)
    if not os.path.isdir(os.path.dirname(addons)):
        raise PackageError("Deadlock game folder not found: " + os.path.dirname(addons))
    os.makedirs(addons, exist_ok=True)
    name = name or pick_pak_name(addons)
    if not _PLAIN_PAK_RE.match(name):
        raise PackageError("VPK name must look like pak03_dir.vpk, got %r" % name)
    dst = os.path.join(addons, name)
    if os.path.exists(dst) and not overwrite:
        raise PackageError("%s already exists (pass overwrite=True to replace)" % dst)
    shutil.copyfile(vpk_path, dst)
    return dst


def uninstall(deadlock_root: str, name: str) -> bool:
    """Remove ``addons/<name>`` (a plain ``pakNN_dir.vpk`` only).  Returns whether a file was removed."""
    if not _PLAIN_PAK_RE.match(name):
        raise PackageError("refusing to remove %r (only plain pakNN_dir.vpk names are accepted)" % name)
    dst = os.path.join(paths.deadlock_addons_dir(deadlock_root), name)
    if os.path.isfile(dst):
        os.remove(dst)
        return True
    return False


def installed_paks(deadlock_root: str) -> List[str]:
    addons = paths.deadlock_addons_dir(deadlock_root)
    if not os.path.isdir(addons):
        return []
    return sorted(f for f in os.listdir(addons) if f.lower().endswith("_dir.vpk"))


def pack_and_install(deadlock_root: str, game_dir: str, vmdl_c: str, custom_outputs: Iterable[str],
                     work_dir: str, name: Optional[str] = None, overwrite: bool = False) -> Tuple[str, Dict[str, str]]:
    """Convenience: build the ship list, write the VPK in ``work_dir`` and install it.

    Returns ``(installed path, ship list)``.
    """
    files = build_ship_list(game_dir, vmdl_c, custom_outputs, deadlock_root)
    addons = paths.deadlock_addons_dir(deadlock_root)
    name = name or pick_pak_name(addons)
    built = build_vpk(files, os.path.join(work_dir, name))
    return install_vpk(built, deadlock_root, name, overwrite), files


# --------------------------------------------------------------------------- gameinfo.gi
_GAME_LINE = re.compile(r"^(\s*)Game(\s+)(\S+)\s*$")


def _searchpath_lines(lines: List[str]) -> Tuple[int, int]:
    start = end = -1
    for i, ln in enumerate(lines):
        if start < 0 and ln.strip().startswith("SearchPaths"):
            start = i
        elif start >= 0 and ln.strip() == "}":
            end = i
            break
    return start, end


def addons_searchpath_ok(gameinfo_text: str) -> bool:
    """True when ``Game citadel/addons`` appears before ``Game citadel`` inside SearchPaths."""
    lines = gameinfo_text.splitlines()
    s, e = _searchpath_lines(lines)
    if s < 0:
        return False
    addons_idx = citadel_idx = -1
    for i in range(s, e if e > 0 else len(lines)):
        m = _GAME_LINE.match(lines[i].split("//")[0])
        if not m:
            continue
        if m.group(3).lower() == "citadel/addons" and addons_idx < 0:
            addons_idx = i
        elif m.group(3).lower() == "citadel" and citadel_idx < 0:
            citadel_idx = i
    return addons_idx >= 0 and (citadel_idx < 0 or addons_idx < citadel_idx)


def check_addons_searchpath(deadlock_root: str) -> bool:
    try:
        with open(paths.deadlock_gameinfo(deadlock_root), "r", encoding="utf-8", errors="replace") as f:
            return addons_searchpath_ok(f.read())
    except OSError:
        return False


def patch_gameinfo_text(text: str) -> str:
    """Return ``text`` with ``Game citadel/addons`` (+ ``Mod``/``Write citadel`` when missing) inserted
    above the first ``Game citadel`` line of SearchPaths."""
    if addons_searchpath_ok(text):
        return text
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(nl)
    s, e = _searchpath_lines(lines)
    if s < 0:
        raise PackageError("SearchPaths block not found in gameinfo.gi")
    target = -1
    for i in range(s, e):
        m = _GAME_LINE.match(lines[i].split("//")[0])
        if m and m.group(3).lower() == "citadel":
            target = i
            break
    if target < 0:
        raise PackageError("'Game citadel' line not found in gameinfo.gi")
    m = _GAME_LINE.match(lines[target])
    indent, gap = m.group(1), m.group(2)
    have = {re.sub(r"\s+", " ", ln.split("//")[0].strip()).lower() for ln in lines[s:e]}
    new = [indent + "Game" + gap + "citadel/addons"]
    for key in ("Mod", "Write"):
        if "%s citadel" % key.lower() not in have:
            new.append(indent + key + " " * max(1, len("Game") + len(gap) - len(key)) + "citadel")
    lines[target:target] = new
    return nl.join(lines)


def ensure_addons_searchpath(deadlock_root: str) -> Tuple[bool, Optional[str]]:
    """Make sure gameinfo.gi mounts ``citadel/addons`` first.  Backs the file up before changing it.

    Returns ``(changed, backup path or None)``.  Valve overwrites gameinfo.gi on updates, so call this
    again after a game update.  (Deadlock Mod Manager users already have the entry.)
    """
    gi = paths.deadlock_gameinfo(deadlock_root)
    with open(gi, "r", encoding="utf-8", errors="replace", newline="") as f:
        text = f.read()
    if addons_searchpath_ok(text):
        return False, None
    patched = patch_gameinfo_text(text)
    backup = "%s.s2tools_%s.bak" % (gi, time.strftime("%Y%m%d_%H%M%S"))
    shutil.copyfile(gi, backup)
    with open(gi, "w", encoding="utf-8", newline="") as f:
        f.write(patched)
    return True, backup
