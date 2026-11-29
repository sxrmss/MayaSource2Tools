"""Copy the README screenshots into images/ (resized + compressed).

    python tools/maya_gui_run.py tests/gui/readme_shots.py --out research/gui/readme
    python tools/readme_images.py research/gui/readme [--ingame build/rem_pink/ingame]
"""
import argparse
import os

from PIL import Image

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
OUT = os.path.join(REPO, "images")

# source name -> (output name, max width)
SHOTS = {
    "hero_picker.png": ("hero_picker.png", 380),
    "hero_imported.png": ("hero_imported.png", 420),
    "model_next_to_hero.png": ("model_next_to_hero.png", 760),
    "skeleton_fitted.png": ("skeleton_fitted.png", 480),
    "rig_window.png": ("rig_window.png", 420),
    "weights_heatmap.png": ("weights_heatmap.png", 760),
    "anim_window.png": ("anim_window.png", 420),
    "anim_run.png": ("anim_run.png", 380),
    "anim_ability.png": ("anim_ability.png", 380),
    "textures_window.png": ("textures_window.png", 560),
    "textures_uv_page.png": ("textures_uv_page.png", 560),
    "textures_checks_page.png": ("textures_checks_page.png", 560),
    "model_textured.png": ("model_textured.png", 420),
    "validate_window.png": ("validate_window.png", 520),
    "build_window.png": ("build_window.png", 440),
    "settings_window.png": ("settings_window.png", 560),
}
# in-game captures: (source, output, crop box as fractions l,t,r,b)
INGAME = [
    ("pink_rem4_front_full.png", "ingame_close.png", (0.36, 0.40, 0.80, 1.0)),
    ("pink_rem4_back.png", "ingame_back.png", (0.15, 0.45, 0.59, 1.0)),
]


def save(img, name, width):
    if img.width > width:
        img = img.resize((width, round(img.height * width / img.width)), Image.LANCZOS)
    path = os.path.join(OUT, name)
    if name.startswith("ingame"):
        path = os.path.splitext(path)[0] + ".jpg"
        img.convert("RGB").save(path, quality=85, optimize=True)
    else:
        img.convert("RGB").quantize(256, method=Image.Quantize.MEDIANCUT).save(path, optimize=True)
    print("%-28s %4dx%-4d %6.0f KB" % (os.path.basename(path), img.width, img.height, os.path.getsize(path) / 1024))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("shots")
    ap.add_argument("--ingame", default=os.path.join(REPO, "build", "rem_pink", "ingame"))
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    # shelf: buttons row only (the tab row above lists the user's other shelves)
    sh = Image.open(os.path.join(a.shots, "shelf.png"))
    sh = sh.crop((0, 40, min(sh.width, 2110), sh.height))
    save(sh, "shelf.png", 1400)
    for src, (dst, w) in SHOTS.items():
        p = os.path.join(a.shots, src)
        if os.path.isfile(p):
            save(Image.open(p), dst, w)
        else:
            print("missing", src)
    for src, dst, (l, t, r, b) in INGAME:
        p = os.path.join(a.ingame, src)
        if os.path.isfile(p):
            im = Image.open(p)
            im = im.crop((int(l * im.width), int(t * im.height), int(r * im.width), int(b * im.height)))
            save(im, dst, 900)


if __name__ == "__main__":
    main()
