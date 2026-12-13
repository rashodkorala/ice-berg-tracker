"""Turn a picture into a two-colour dithered print, cobalt ink on paper, for the website.

The footer's print is made with this.

usage (from apps/api):
    uv run python scripts/dither_print.py IN OUT WIDTH [atkinson|bayer] [--crop W:H [--at X:Y]]
        [--local PERCENT] [--gamma G]

WIDTH is the output width in pixels; the height keeps the picture's proportions, or the W:H
proportions when --crop is given. The crop window is as large as the picture allows and, like
CSS object-position, --at places it: X and Y are the share of the spare width and height left
before the window, from 0 (left, top) to 1 (right, bottom). Without --at it is cut from the top
centre (0.5:0).

A photo with no sky is mostly midtones, which print as an even blue slab that swallows the
details. --local sharpens the picture over a 20 px radius by PERCENT, so a house stands out from
the grass around it, and --gamma below 1 lightens the midtones so less ink is printed.
Both are off by default.
"""

import argparse

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

INK = (31, 58, 158)  # field journal "ink", #1F3A9E
PAPER = (243, 238, 227)
BAYER_4 = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16 + 1 / 32


def atkinson(grey):
    """Atkinson error diffusion: spreads 6/8 of the error, which keeps highlights clean."""
    g = grey.copy()
    h, w = g.shape
    on = np.zeros_like(g, dtype=bool)
    for y in range(h):
        for x in range(w):
            old = g[y, x]
            new = 1.0 if old >= 0.5 else 0.0
            on[y, x] = new == 0.0
            e = (old - new) / 8
            for dy, dx in ((0, 1), (0, 2), (1, -1), (1, 0), (1, 1), (2, 0)):
                if 0 <= y + dy < h and 0 <= x + dx < w:
                    g[y + dy, x + dx] += e
    return on


def bayer(grey):
    h, w = grey.shape
    return grey < np.tile(BAYER_4, (h // 4 + 1, w // 4 + 1))[:h, :w]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("width", type=int)
    ap.add_argument("method", nargs="?", default="atkinson", choices=["atkinson", "bayer"])
    ap.add_argument("--crop", help="cut to these proportions, e.g. 3:2")
    ap.add_argument("--at", default="0.5:0", help="where the crop sits, X:Y from 0 to 1")
    ap.add_argument("--local", type=int, default=0, help="local contrast in percent, e.g. 80")
    ap.add_argument("--gamma", type=float, default=1.0, help="below 1 lightens midtones, e.g. 0.55")
    args = ap.parse_args()

    im = Image.open(args.src).convert("L")
    if args.crop:
        cw, ch = (float(n) for n in args.crop.split(":"))
        at_x, at_y = (float(n) for n in args.at.split(":"))
        if not (0 <= at_x <= 1 and 0 <= at_y <= 1):
            ap.error("--at X and Y must each be between 0 and 1")
        target_w, target_h = im.width, round(im.width * ch / cw)
        if target_h > im.height:
            target_w, target_h = round(im.height * cw / ch), im.height
        left = int((im.width - target_w) * at_x)
        top = int((im.height - target_h) * at_y)
        im = im.crop((left, top, left + target_w, top + target_h))
    im = im.resize((args.width, round(im.height * args.width / im.width)), Image.LANCZOS)
    if args.local:
        im = im.filter(ImageFilter.UnsharpMask(radius=20, percent=args.local, threshold=0))
    im = ImageOps.autocontrast(im, cutoff=1)
    im = ImageEnhance.Contrast(im).enhance(1.25)
    grey = (np.asarray(im, dtype=np.float32) / 255.0) ** args.gamma
    on = atkinson(grey) if args.method == "atkinson" else bayer(grey)
    # Two colours need one bit a pixel: a palette PNG is about half the size of an RGB one.
    printed = Image.fromarray(on.astype(np.uint8))
    printed.putpalette([*PAPER, *INK])
    printed.save(args.out, optimize=True, bits=1)
    print(f"{args.out}: {on.shape[1]} x {on.shape[0]}, {on.mean():.0%} ink")


if __name__ == "__main__":
    main()
