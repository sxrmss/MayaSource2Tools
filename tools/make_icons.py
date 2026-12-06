"""Generate the Source2 shelf icons (32x32 + @2x 64x64 PNG) into source2_tools/icons/.

    python tools/make_icons.py [--out DIR] [--sheet sheet.png]

Simple glyph + short text on a colored tile; one colour per group (Import blue, Rig orange, Weights green,
Check amber, Animate purple, Build red, Setup grey).  Drawn at 8x and downsampled for clean edges.  Needs Pillow.
"""
from __future__ import annotations

import argparse
import math
import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(HERE, "..", "source2_tools", "icons")

GROUP_COLORS = {
    "setup": "#66707c",
    "import": "#2f7fd6",
    "rig": "#e07a1f",
    "weights": "#2f9e55",
    "check": "#c59a10",
    "animate": "#8758cf",
    "build": "#d0453e",
}
WHITE = (255, 255, 255, 255)
BASE = 32
K = 8                      # supersampling: drawing happens on a 256x256 canvas

# name -> (group, text, glyph function name)
ICONS = {
    "settings": ("setup", "SET", "gear"),
    "hub": ("setup", "HUB", "hub"),
    "import_hero": ("import", "HERO", "person_down"),
    "import_model": ("import", "MODEL", "cube_down"),
    "hero_textures": ("import", "TEX", "checker"),
    "fit_skeleton": ("rig", "FIT", "skeleton"),
    "snap_joint": ("rig", "SNAP", "target"),
    "mirror_lr": ("rig", "L>R", "mirror_lr"),
    "mirror_rl": ("rig", "R>L", "mirror_rl"),
    "reset_joint": ("rig", "RESET", "undo"),
    "xray": ("rig", "XRAY", "eye"),
    "hide_helpers": ("rig", "HIDE", "bone_slash"),
    "bind": ("weights", "BIND", "link"),
    "rebind": ("weights", "REB", "refresh"),
    "paint": ("weights", "PAINT", "brush"),
    "mirror_weights": ("weights", "MIR", "mirror_w"),
    "smooth": ("weights", "SMTH", "wave"),
    "prune": ("weights", "PRUNE", "bars"),
    "hammer": ("weights", "HAM", "hammer"),
    "copy_weights": ("weights", "COPY", "copy"),
    "paste_weights": ("weights", "PASTE", "paste"),
    "validate": ("check", "VALID", "check"),
    "uv_snapshot": ("check", "UV", "uv"),
    "textures": ("check", "TEX", "image"),
    "animations": ("animate", "ANIM", "film"),
    "bind_pose": ("animate", "POSE", "tpose"),
    "build_mod": ("build", "BUILD", "package"),
    "installed_mods": ("build", "MODS", "list"),
}

_FONT_CANDIDATES = ("arialbd.ttf", "segoeuib.ttf", "tahomabd.ttf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf",
                    "LiberationSans-Bold.ttf")


def _font(px):
    for name in _FONT_CANDIDATES:
        for d in (r"C:\Windows\Fonts", "/usr/share/fonts/truetype/dejavu", "/Library/Fonts",
                  "/usr/share/fonts/truetype/liberation", ""):
            try:
                return ImageFont.truetype(os.path.join(d, name) if d else name, px)
            except Exception:
                continue
    return ImageFont.load_default()


def _hex(c, a=255):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4)) + (a,)


def _shade(rgba, f):
    return tuple(max(0, min(255, int(v * f))) for v in rgba[:3]) + (rgba[3],)


class Canvas(object):
    """Drawing in 32-unit coordinates on a K-times supersampled image."""

    def __init__(self, tile):
        self.tile = tile
        self.im = Image.new("RGBA", (BASE * K, BASE * K), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.im)

    def p(self, *pts):
        return [(x * K, y * K) for x, y in pts]

    def line(self, pts, w=1.6, fill=WHITE):
        pp = self.p(*pts)
        self.d.line(pp, fill=fill, width=int(w * K), joint="curve")
        r = w * K / 2.0
        for x, y in (pp[0], pp[-1]):
            self.d.ellipse((x - r, y - r, x + r, y + r), fill=fill)

    def circle(self, c, r, fill=WHITE, outline=None, w=1.4):
        x, y = c
        self.d.ellipse(((x - r) * K, (y - r) * K, (x + r) * K, (y + r) * K), fill=fill, outline=outline,
                       width=int(w * K))

    def ring(self, c, r, w=1.6, fill=WHITE):
        self.circle(c, r, fill=None, outline=fill, w=w)

    def rect(self, box, fill=WHITE, outline=None, w=1.4, radius=0.0):
        x0, y0, x1, y1 = [v * K for v in box]
        if radius:
            self.d.rounded_rectangle((x0, y0, x1, y1), radius=radius * K, fill=fill, outline=outline,
                                     width=int(w * K))
        else:
            self.d.rectangle((x0, y0, x1, y1), fill=fill, outline=outline, width=int(w * K))

    def poly(self, pts, fill=WHITE, outline=None, w=1.4):
        pp = self.p(*pts)
        self.d.polygon(pp, fill=fill)
        if outline:
            self.d.line(pp + [pp[0]], fill=outline, width=int(w * K), joint="curve")

    def arc(self, c, r, a0, a1, w=1.6, fill=WHITE):
        x, y = c
        self.d.arc(((x - r) * K, (y - r) * K, (x + r) * K, (y + r) * K), a0, a1, fill=fill, width=int(w * K))

    def arrow_head(self, tip, ang_deg, size=3.2, fill=WHITE):
        a = math.radians(ang_deg)
        tx, ty = tip
        l = (tx - size * math.cos(a - 0.5), ty - size * math.sin(a - 0.5))
        r = (tx - size * math.cos(a + 0.5), ty - size * math.sin(a + 0.5))
        self.poly([tip, l, r], fill=fill)

    def arrow(self, a, b, w=1.8, size=3.4):
        self.line([a, b], w=w)
        self.arrow_head(b, math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])), size)


# --------------------------------------------------------------------------- glyphs (area x 5..27, y 3..22)
def g_gear(c):
    cx, cy = 16, 12.5
    for i in range(8):
        a = math.radians(i * 45)
        x, y = cx + 7.4 * math.cos(a), cy + 7.4 * math.sin(a)
        c.line([(cx + 5 * math.cos(a), cy + 5 * math.sin(a)), (x, y)], w=3.0)
    c.circle((cx, cy), 6.0)
    c.circle((cx, cy), 2.6, fill=c.tile)


def g_hub(c):
    for x, y in ((6, 4), (16.5, 4), (6, 13.5), (16.5, 13.5)):
        c.rect((x, y, x + 9.5, y + 8.5), radius=1.5)


def _person(c, x, y, s=1.0):
    c.circle((x, y), 3.3 * s)
    c.d.pieslice(((x - 6.5 * s) * K, (y + 4.2 * s) * K, (x + 6.5 * s) * K, (y + 17 * s) * K), 180, 360, fill=WHITE)


def g_person_down(c):
    _person(c, 12.5, 8.2, 0.95)
    c.arrow((23.5, 5), (23.5, 18.5), w=2.2, size=4.0)


def _cube(c, cx, cy, s, fill=WHITE):
    top = [(cx, cy - s), (cx + s * 0.87, cy - s * 0.5), (cx, cy), (cx - s * 0.87, cy - s * 0.5)]
    left = [(cx - s * 0.87, cy - s * 0.5), (cx, cy), (cx, cy + s), (cx - s * 0.87, cy + s * 0.5)]
    right = [(cx + s * 0.87, cy - s * 0.5), (cx, cy), (cx, cy + s), (cx + s * 0.87, cy + s * 0.5)]
    c.poly(top, fill=fill)
    c.poly(left, fill=_shade(fill, 0.78))
    c.poly(right, fill=_shade(fill, 0.58))


def g_cube_down(c):
    _cube(c, 12.5, 10.5, 7.5)
    c.arrow((24, 5), (24, 18), w=2.2, size=4.0)


def g_checker(c):
    for i in range(4):
        for j in range(4):
            x, y = 6 + i * 5.2, 3.2 + j * 4.8
            c.rect((x, y, x + 5.2, y + 4.8), fill=WHITE if (i + j) % 2 == 0 else _shade(c.tile, 0.62))


def g_skeleton(c):
    pts = [(8, 20), (12, 12.5), (17, 14), (20, 7), (25, 5.5)]
    c.line(pts, w=1.8)
    for i, p in enumerate(pts):
        c.circle(p, 2.6 if i != 2 else 2.2)
        c.circle(p, 1.0, fill=c.tile)


def g_target(c):
    c.ring((13.5, 12), 6.8, w=1.5)
    c.line([(13.5, 2.5), (13.5, 7)], w=1.5)
    c.line([(13.5, 17), (13.5, 21.5)], w=1.5)
    c.line([(4, 12), (8.5, 12)], w=1.5)
    c.line([(18.5, 12), (23, 12)], w=1.5)
    c.circle((13.5, 12), 2.2)
    c.arrow((26.5, 19.5), (19.5, 14.5), w=1.6, size=3.2)


def g_mirror_lr(c, flip=False):
    c.line([(16, 3), (16, 21.5)], w=1.2, fill=_shade(WHITE, 0.8))
    solid = [(14, 5), (14, 20), (5.5, 20)]
    ghost = [(18, 5), (18, 20), (26.5, 20)]
    if flip:
        solid, ghost = [(32 - x, y) for x, y in solid], [(32 - x, y) for x, y in ghost]
        solid, ghost = ghost, solid
    # always: filled on the source side, outlined on the destination side
    src, dst = (solid, ghost) if not flip else (ghost, solid)
    c.poly(src, fill=WHITE)
    c.poly(dst, fill=None, outline=WHITE, w=1.5)


def g_mirror_rl(c):
    g_mirror_lr(c, flip=True)


def g_undo(c):
    c.arc((15, 12.5), 7.2, 30, 330, w=2.2)
    c.arrow_head((22.0, 10.0), 75, 5.0)


def g_eye(c):
    c.d.ellipse((4 * K, 6.5 * K, 28 * K, 18.5 * K), outline=WHITE, width=int(1.7 * K))
    c.circle((16, 12.5), 4.2)
    c.circle((16, 12.5), 1.7, fill=c.tile)


def g_bone_slash(c):
    c.line([(7, 19), (24, 6)], w=1.8)
    c.circle((7, 19), 3.0)
    c.circle((24, 6), 3.0)
    c.line([(5.5, 4), (26.5, 21)], w=2.4, fill=_hex("#ffffff"))
    c.line([(6.8, 3.2), (27.8, 20.2)], w=1.0, fill=c.tile)


def g_link(c):
    c.d.rounded_rectangle((4 * K, 5 * K, 17 * K, 14 * K), radius=4.5 * K, outline=WHITE, width=int(2.0 * K))
    c.d.rounded_rectangle((15 * K, 10 * K, 28 * K, 19 * K), radius=4.5 * K, outline=WHITE, width=int(2.0 * K))


def g_refresh(c):
    c.arc((16, 12.5), 7.2, 200, 340, w=2.1)
    c.arc((16, 12.5), 7.2, 20, 160, w=2.1)
    c.arrow_head((22.9, 10.4), 70, 4.6)
    c.arrow_head((9.1, 14.6), 250, 4.6)


def g_brush(c):
    c.line([(24, 3.5), (13.5, 14)], w=3.2)
    c.circle((11.5, 16), 3.4)
    c.line([(5, 21), (9, 19)], w=2.0, fill=_shade(WHITE, 0.8))


def g_mirror_w(c):
    c.d.pieslice((5 * K, 3.5 * K, 27 * K, 21.5 * K), 90, 270, fill=WHITE)
    c.d.pieslice((5 * K, 3.5 * K, 27 * K, 21.5 * K), 270, 450, fill=_shade(c.tile, 0.62))
    c.line([(16, 2.5), (16, 22.5)], w=1.2, fill=_shade(c.tile, 0.45))


def g_wave(c):
    pts = [(4 + i * 0.5, 12.5 - 6.5 * math.sin(i * 0.5 / 22.0 * 2 * math.pi * 1.0)) for i in range(0, 45)]
    c.line(pts, w=2.4)
    c.line([(4, 12.5), (27, 12.5)], w=1.0, fill=_shade(WHITE, 0.6))


def g_bars(c):
    for i, h in enumerate((16, 11, 7, 3)):
        x = 5.5 + i * 5.8
        c.rect((x, 21 - h, x + 4, 21), fill=WHITE if i < 3 else _shade(WHITE, 0.45))
    c.line([(4, 15.5), (28, 15.5)], w=1.0, fill=_hex("#ffe04a"))


def g_hammer(c):
    c.line([(8, 20.5), (18, 10)], w=2.8)
    c.poly([(14.5, 4.5), (24, 4.5 + 0.0), (27.5, 9.5), (19.5, 12.5), (13, 9)], fill=WHITE)


def g_copy(c):
    c.rect((5.5, 7, 17, 21), fill=None, outline=WHITE, w=1.6, radius=1.5)
    c.rect((12, 3, 25, 17.5), fill=_shade(c.tile, 1.0), outline=WHITE, w=1.6, radius=1.5)
    c.line([(15, 8), (22, 8)], w=1.2)
    c.line([(15, 11.5), (22, 11.5)], w=1.2)


def g_paste(c):
    c.rect((6, 5, 22, 21.5), fill=None, outline=WHITE, w=1.7, radius=2)
    c.rect((10.5, 2.5, 17.5, 7.5), fill=WHITE, radius=1.2)
    c.rect((17, 12, 27, 21.5), fill=c.tile, outline=WHITE, w=1.5, radius=1)
    c.line([(19.5, 16), (24.5, 16)], w=1.2)


def g_check(c):
    c.ring((16, 12.5), 8.6, w=1.8)
    c.line([(11.3, 12.8), (14.8, 16.5), (21.5, 8.5)], w=2.6)


def g_uv(c):
    c.rect((5.5, 3.5, 26.5, 21.5), fill=None, outline=WHITE, w=1.6)
    c.line([(5.5, 21.5), (26.5, 3.5)], w=1.3)
    c.line([(5.5, 21.5), (16, 5)], w=1.3)
    c.line([(16, 5), (26.5, 3.5)], w=1.3)
    c.line([(16, 5), (22, 21.5)], w=1.3)
    c.line([(5.5, 21.5), (22, 21.5)], w=1.3)


def g_image(c):
    c.rect((5, 4, 27, 21), fill=None, outline=WHITE, w=1.7, radius=1.5)
    c.circle((11, 9.5), 2.2)
    c.poly([(5.8, 20.2), (13, 12), (18, 17), (21, 14), (26.2, 20.2)], fill=WHITE)


def g_film(c):
    c.rect((4.5, 4, 27.5, 21), fill=None, outline=WHITE, w=1.6, radius=1.5)
    for i in range(4):
        c.rect((6.3 + i * 5.7, 5.4, 8.3 + i * 5.7, 7.2), fill=WHITE)
        c.rect((6.3 + i * 5.7, 17.8, 8.3 + i * 5.7, 19.6), fill=WHITE)
    c.poly([(13, 9), (13, 16), (20, 12.5)], fill=WHITE)


def g_tpose(c):
    c.circle((16, 6), 2.9)
    c.line([(5, 11), (27, 11)], w=2.2)
    c.line([(16, 9), (16, 16.5)], w=2.6)
    c.line([(16, 16.5), (11, 22)], w=2.2)
    c.line([(16, 16.5), (21, 22)], w=2.2)


def g_package(c):
    _cube(c, 16, 12, 9.0)
    c.line([(16, 3), (16, 21)], w=0.0001, fill=(0, 0, 0, 0))
    c.line([(12, 6.5), (20.5, 11.5)], w=1.6, fill=_hex("#ffd37a"))
    c.line([(16, 12), (16, 21)], w=1.6, fill=_hex("#ffd37a"))


def g_list(c):
    for i in range(3):
        y = 6.5 + i * 6.2
        c.circle((7, y), 1.7)
        c.line([(11.5, y), (26, y)], w=2.0)


GLYPHS = {n[2:]: f for n, f in globals().items() if n.startswith("g_")}


def draw_icon(name, size=256):
    group, text, glyph = ICONS[name]
    tile = _hex(GROUP_COLORS[group])
    c = Canvas(tile)
    # tile: rounded square with a subtle top highlight and darker border
    c.rect((1, 1, 31, 31), fill=_shade(tile, 0.62), radius=5.5)
    c.rect((1.6, 1.6, 30.4, 30.4), fill=tile, radius=5.0)
    c.d.rounded_rectangle((1.6 * K, 1.6 * K, 30.4 * K, 12 * K), radius=5.0 * K,
                          fill=tuple(min(255, int(v * 1.12)) for v in tile[:3]) + (255,))
    c.d.rectangle((1.6 * K, 9 * K, 30.4 * K, 22 * K), fill=tile)
    c.d.rounded_rectangle((1.6 * K, 1.6 * K, 30.4 * K, 30.4 * K), radius=5.0 * K, outline=_shade(tile, 0.75),
                          width=int(0.6 * K))
    GLYPHS[glyph](c)
    # text strip
    fpx = 7.4 * K
    font = _font(int(fpx))
    while True:
        bb = c.d.textbbox((0, 0), text, font=font)
        if (bb[2] - bb[0]) <= 27.5 * K or fpx < 4 * K:
            break
        fpx -= 0.4 * K
        font = _font(int(fpx))
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    tx = (BASE * K - tw) / 2 - bb[0]
    ty = 22.6 * K - bb[1] + (7.2 * K - th) / 2
    c.d.text((tx + 0.5 * K, ty + 0.5 * K), text, font=font, fill=_shade(tile, 0.45))
    c.d.text((tx, ty), text, font=font, fill=WHITE)
    return c.im.resize((size, size), Image.LANCZOS)


def build_all(out_dir=None):
    out_dir = os.path.abspath(out_dir or DEFAULT_OUT)
    os.makedirs(out_dir, exist_ok=True)
    files = []
    for name in ICONS:
        for size, suffix in ((32, ""), (64, "@2x")):
            p = os.path.join(out_dir, "source2_%s%s.png" % (name, suffix))
            draw_icon(name).resize((size, size), Image.LANCZOS).save(p)
            files.append(p)
    return files


def contact_sheet(path, zoom=4, cols=7):
    names = list(ICONS)
    rows = (len(names) + cols - 1) // cols
    cell = 32 * zoom + 16
    sheet = Image.new("RGBA", (cols * cell, rows * cell + 40), _hex("#444444"))
    d = ImageDraw.Draw(sheet)
    for i, n in enumerate(names):
        x, y = (i % cols) * cell + 8, (i // cols) * cell + 8
        sheet.alpha_composite(draw_icon(n).resize((32 * zoom, 32 * zoom), Image.NEAREST), (x, y))
    # a real-size strip (1x) on a shelf coloured bar
    d.rectangle((0, rows * cell, sheet.width, sheet.height), fill=_hex("#2b2b2b"))
    for i, n in enumerate(names):
        sheet.alpha_composite(draw_icon(n).resize((32, 32), Image.LANCZOS), (6 + i * 36, rows * cell + 4))
    sheet.save(path)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--sheet", default=None, help="also write a contact sheet PNG")
    a = ap.parse_args()
    files = build_all(a.out)
    print("wrote %d icons to %s" % (len(files), os.path.abspath(a.out)))
    if a.sheet:
        print("sheet", contact_sheet(a.sheet))


if __name__ == "__main__":
    main()
