"""Make a labelled grid from preview renders: python contact_sheet.py <preview_dir> <out.png>"""
import os, sys
from PIL import Image, ImageDraw
d, out = sys.argv[1], sys.argv[2]
cams = ["front", "threequarter", "side", "back"]
labels = {1: "swap bind", 2: "swap stress pose", 3: "Graves bind", 4: "Graves stress pose"}
W, H = 450, 600
sheet = Image.new("RGB", (W * 4, H * len(cams)), "white")
dr = ImageDraw.Draw(sheet)
for r, c in enumerate(cams):
    for f in range(1, 5):
        p = os.path.join(d, c, "f.%d.png" % f)
        if os.path.exists(p):
            sheet.paste(Image.open(p).convert("RGB").resize((W, H)), ((f - 1) * W, r * H))
        dr.text(((f - 1) * W + 8, r * H + 8), "%s / %s" % (c, labels[f]), fill="black")
sheet.save(out)
