"""The squint check of the Range's pictures: what does the eye find first?

A painter squints at a picture to see only its big shapes. This tool does the same to a picture of
the picture job (tests/tools_mac/jobs/range_look_shots.cjs): a small, blurred copy, and a map of
how much each place differs from what is round it (in value and in colour, at two sizes). The
places that differ most are where the eye lands. The job's report says where Boop, each goal's
board and the goal's sign are, so the tool can name what each of the first places is.

    python tests/tools_mac/squint.py REPORT.json --pictures DIR --out DIR

For each picture in the report's ``marks``: OUT/<name>_squint.png (the blurred copy, with a ring at
each of the first four places: 1 is the strongest) and a line with what the places are. OUT/squint.json
has the numbers. This is a measure of contrast, not of meaning: read the copies too.

It needs Pillow and numpy. It reads PNG files only and starts no browser.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

SMALL_W = 240  # the squint copy's width (pixels)
PAIRS = ((1.5, 6.0), (3.0, 12.0))  # centre and surround blur, in pixels of the small copy
BAND_FRAC = 0.1  # the page's bar at the top is not the picture
NEAR_BOOP = 0.055  # a place is "Boop" inside this share of the width from him
NEAR_GOAL = 0.075


def _blur(a: np.ndarray, sigma: float) -> np.ndarray:
    r = max(1, int(math.ceil(3 * sigma)))
    x = np.arange(-r, r + 1)
    k = np.exp(-(x * x) / (2 * sigma * sigma))
    k /= k.sum()
    pad = np.pad(a, ((r, r), (0, 0)), mode="edge")
    a = sum(k[i] * pad[i : i + a.shape[0], :] for i in range(2 * r + 1))
    pad = np.pad(a, ((0, 0), (r, r)), mode="edge")
    return sum(k[i] * pad[:, i : i + a.shape[1]] for i in range(2 * r + 1))


def salience(img: Image.Image, band: float = BAND_FRAC) -> np.ndarray:
    """How much each pixel of the small copy differs from what is round it (0 and up).

    ``band``: the share of the height that the page's bar takes at the top. The bar is not the
    picture: the rows under it stand in for it, so its edge is not a place that the eye finds."""
    h = round(SMALL_W * img.height / img.width)
    small = np.asarray(img.convert("RGB").resize((SMALL_W, h), Image.LANCZOS), dtype=np.float64) / 255.0
    top = min(h - 2, int(math.ceil(band * h)) + 1)
    small[:top] = small[top : top + 1]
    lin = np.where(small <= 0.04045, small / 12.92, ((small + 0.055) / 1.055) ** 2.4)
    r, g, b = lin[..., 0], lin[..., 1], lin[..., 2]
    luma = np.cbrt(0.2126 * r + 0.7152 * g + 0.0722 * b)  # a perceptual value
    rg = np.cbrt(r) - np.cbrt(g)
    by = 0.5 * (np.cbrt(r) + np.cbrt(g)) - np.cbrt(b)
    out = np.zeros_like(luma)
    for ch, wgt in ((luma, 1.0), (rg, 1.0), (by, 0.7)):
        for c, s in PAIRS:
            out += wgt * np.abs(_blur(ch, c) - _blur(ch, s))
    out[:top, :] = 0.0
    return out


def peaks(sal: np.ndarray, n: int = 4, apart: int = 16) -> list[tuple[int, int, float]]:
    """The ``n`` strongest places, no two nearer than ``apart`` pixels: [(x, y, strength)]."""
    s = sal.copy()
    yy, xx = np.mgrid[0 : s.shape[0], 0 : s.shape[1]]
    out = []
    for _ in range(n):
        i = int(np.argmax(s))
        y, x = divmod(i, s.shape[1])
        if s[y, x] <= 0:
            break
        out.append((x, y, float(s[y, x])))
        s[(xx - x) ** 2 + (yy - y) ** 2 < apart * apart] = 0.0
    return out


def name_of(x: float, y: float, marks: dict, width: int) -> str:
    """What stands at the picture's pixel (x, y): "boop", "goal", "sign" or "other"."""

    def near(p, frac):
        return p is not None and math.hypot(p[0] - x, p[1] - y) < frac * width

    if near(marks.get("boop"), NEAR_BOOP):
        return "boop"
    if any(near(g, NEAR_GOAL) for g in marks.get("goals") or []):
        return "goal"
    if near(marks.get("sign"), NEAR_BOOP):
        return "sign"
    return "other"


def squint_copy(img: Image.Image, found: list[dict], scale: float) -> Image.Image:
    h = round(SMALL_W * img.height / img.width)
    small = img.convert("RGB").resize((SMALL_W, h), Image.LANCZOS)
    arr = np.asarray(small, dtype=np.float64)
    arr = np.stack([_blur(arr[..., c], 1.6) for c in range(3)], axis=-1)
    big = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).resize((SMALL_W * 4, h * 4), Image.BICUBIC)
    d = ImageDraw.Draw(big)
    for k, f in enumerate(found):
        x = f["x"] / scale * 4
        y = f["y"] / scale * 4
        rr = 30
        d.ellipse((x - rr, y - rr, x + rr, y + rr), outline=(255, 255, 255), width=3)
        d.ellipse((x - rr - 3, y - rr - 3, x + rr + 3, y + rr + 3), outline=(0, 0, 0), width=2)
        d.text((x + rr + 5, y - rr), f"{k + 1} {f['what']}", fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
    return big


def check(path: Path, marks: dict) -> tuple[list[dict], Image.Image]:
    img = Image.open(path)
    f = marks.get("frame") or {}
    band = float(f["topM"]) / float(f["h"]) if f.get("topM") and f.get("h") else BAND_FRAC
    sal = salience(img, band)
    scale = img.width / SMALL_W
    found = []
    for x, y, v in peaks(sal):
        fx, fy = (x + 0.5) * scale, (y + 0.5) * scale
        found.append({"x": round(fx), "y": round(fy), "strength": round(v, 4), "what": name_of(fx, fy, marks, img.width)})
    return found, squint_copy(img, found, scale)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("report", type=Path, help="the picture job's report (look_all.json or TAG_look_all.json)")
    ap.add_argument("--pictures", type=Path, default=None, help="the folder with the pictures (default: the report's folder)")
    ap.add_argument("--out", type=Path, default=None, help="the folder for the squint copies (default: PICTURES/squint)")
    ap.add_argument("--only", default="", help="a part of the picture's name: check only these")
    args = ap.parse_args()
    rep = json.loads(args.report.read_text(encoding="utf-8"))
    pics = args.pictures or args.report.parent
    out = args.out or pics / "squint"
    out.mkdir(parents=True, exist_ok=True)
    tag = f"{rep['tag']}_" if rep.get("tag") else ""
    result = {}
    for name, marks in (rep.get("marks") or {}).items():
        if args.only and args.only not in name:
            continue
        src = pics / f"{tag}{name}.png"
        if not src.exists():
            continue
        found, copy = check(src, marks)
        copy.save(out / f"{tag}{name}_squint.png")
        order = [f["what"] for f in found]
        result[name] = {"first": order[:4], "places": found, "boop_px": marks.get("boopPx")}
        print(f"{name:18s} {' > '.join(order)}")
    (out / "squint.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
