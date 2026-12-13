"""Turn a picture into a two-colour dithered print, cobalt ink on paper, for the website.

The footer's harbour print and the landing page's three page samples are made with this.

usage (from apps/api):
    uv run python scripts/dither_print.py IN OUT WIDTH [atkinson|bayer] [--crop W:H]

WIDTH is the output width in pixels; the height keeps the picture's proportions, or the W:H
proportions when --crop is given (cut from the top centre, where a page's title sits).
"""

import argparse

import numpy as np
from PIL import Image, ImageEnhance, ImageOps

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
    ap.add_argument("--crop", help="cut to these proportions from the top centre, e.g. 3:2")
    args = ap.parse_args()

    im = Image.open(args.src).convert("L")
    if args.crop:
        cw, ch = (float(n) for n in args.crop.split(":"))
        target_h = round(im.width * ch / cw)
        if target_h <= im.height:
            im = im.crop((0, 0, im.width, target_h))
        else:
            target_w = round(im.height * cw / ch)
            left = (im.width - target_w) // 2
            im = im.crop((left, 0, left + target_w, im.height))
    im = im.resize((args.width, round(im.height * args.width / im.width)), Image.LANCZOS)
    im = ImageOps.autocontrast(im, cutoff=1)
    im = ImageEnhance.Contrast(im).enhance(1.25)
    grey = np.asarray(im, dtype=np.float32) / 255.0
    on = atkinson(grey) if args.method == "atkinson" else bayer(grey)
    rgb = np.where(on[..., None], np.array(INK, np.uint8), np.array(PAPER, np.uint8))
    Image.fromarray(rgb.astype(np.uint8)).save(args.out, optimize=True)
    print(f"{args.out}: {on.shape[1]} x {on.shape[0]}, {on.mean():.0%} ink")


if __name__ == "__main__":
    main()
