"""Plain pytest: the shelf icon generator exists, runs and writes 32x32 + @2x 64x64 PNGs."""
import importlib.util
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "tools", "make_icons.py")


def test_script_exists():
    assert os.path.isfile(SCRIPT)


def test_icons_generate(tmp_path):
    pytest.importorskip("PIL")
    spec = importlib.util.spec_from_file_location("make_icons", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    files = mod.build_all(str(tmp_path))
    assert len(files) == 2 * len(mod.ICONS)
    from PIL import Image
    for f in files:
        size = 64 if f.endswith("@2x.png") else 32
        assert Image.open(f).size == (size, size), f


def test_shipped_icons_match_shelf_layout():
    spec = importlib.util.spec_from_file_location("make_icons", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    pytest.importorskip("PIL")
    spec.loader.exec_module(mod)
    for name in mod.ICONS:
        assert os.path.isfile(os.path.join(ROOT, "source2_tools", "icons", "source2_%s.png" % name))
