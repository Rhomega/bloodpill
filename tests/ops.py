"""ImageOps, ImageEnhance, unsharp masks, kernels, resizing from a box and palettes in gray, on small pictures beside Pillow. usage: ops.py seed rounds"""
import os
import random
import sys
import warnings

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import reference
from PIL import Image as P, ImageEnhance as PE, ImageFilter as PF, ImageOps as PO
from bloodpill import Image as B, ImageEnhance as BE, ImageFilter as BF, ImageOps as BO

warnings.simplefilter("ignore")
R = random.Random(int(sys.argv[1]))
n = bad = 0


def seen(f):
    try:
        out = f()
        return out.mode, out.size, out.tobytes(), bytes(out.getpalette() or b"") if out.mode == "P" else None
    except Exception as e:
        return type(e).__name__


def same(a, b, *what):
    """Is what BloodPill gave, `b`, what Pillow gave?"""
    global n, bad
    n += 1
    reference.note(a)
    if a != b and not reference.as_on_intel(b):
        bad += 1
        if bad < 8:
            print(*what, str(a)[:90], str(b)[:90])


SIZES = {"RGB": 3, "RGBA": 4, "L": 1, "LA": 2, "P": 1}
KERNELS = ["SHARPEN", "SMOOTH", "BLUR", "EDGE_ENHANCE", "FIND_EDGES", "EMBOSS", "CONTOUR", "DETAIL", "SMOOTH_MORE"]
for _ in range(int(sys.argv[2])):
    m, w, h = R.choice(["RGB", "L", "RGB", "RGBA", "LA", "1", "P"]), R.randrange(1, 60), R.randrange(1, 40)
    lo, hi = sorted((R.randrange(256), R.randrange(256)))
    some = [R.randrange(lo, hi + 1) for _ in range(R.choice([1, 2, 5, 300]))]
    data = R.randbytes((w + 7) // 8 * h) if m == "1" else bytes(R.choices(some, k=w * h * SIZES[m]))
    pal, md, clear = R.randbytes(R.choice([30, 768])), R.randbytes(w * h), R.choice([None, 3, R.randbytes(40)])

    def mk(M):
        im = M.frombytes(m, (w, h), data)
        if m == "P":
            im.putpalette(pal)
            if clear is not None:
                im.info["transparency"] = clear
        return im

    masked = R.choice([None, None, 1])
    cut, ig, tone = R.choice([0, 0, 2, (5, 10), (0, 40), 50, (99, 99), 1.5]), R.choice([None, None, 3, [0, 255, some[0]]]), R.random() < .3
    edge, bits, by, size, how = R.randrange(257), R.randrange(10), R.choice([0, .5, 1, 1.7, 3, -1]), (R.randint(1, 70), R.randint(1, 70)), R.randrange(6)
    colors, pts = [R.choice(["red", "#123456", (1, 200, 30), "white"]) for _ in range(2)] + [R.choice([None, "blue"])], sorted(R.randrange(256) for _ in range(3))
    sharp = R.choice([0, .5, 1, 2, 7.3]), R.choice([0, 50, 150, 500, -50]), R.choice([0, 3, 20, 255])
    bleed, mid, to, kernel = R.choice([0, 0, .1, .4, .7]), R.choice([(.5, .5), (0, 1), (.3, .9), (2, .5)]), R.choice(["L", "LA", "RGB", "RGBA"]), R.choice(KERNELS)
    x, y = R.choice([0, R.randint(0, w - 1), R.uniform(0, w - .01)]), R.choice([0, R.randint(0, h - 1), R.uniform(0, h - .01)])
    box = x, y, R.choice([w, R.uniform(x, w), R.randint(int(x), w + 1)]), R.choice([h, R.uniform(y, h)])
    for name, f in {
        "autocontrast": lambda M, O, E, F: O.autocontrast(mk(M), cut, ig, masked and M.frombytes("L", (w, h), md), tone), "equalize": lambda M, O, E, F: O.equalize(mk(M), masked and M.frombytes("L", (w, h), md)),
        "solarize": lambda M, O, E, F: O.solarize(mk(M), edge), "posterize": lambda M, O, E, F: O.posterize(mk(M), bits), "invert": lambda M, O, E, F: O.invert(mk(M)),
        "colorize": lambda M, O, E, F: O.colorize(mk(M), *colors, pts[0], pts[2], pts[1]), "scale": lambda M, O, E, F: O.scale(mk(M), by), "fit": lambda M, O, E, F: O.fit(mk(M), size, how, bleed, mid),
        "Sharpness": lambda M, O, E, F: E.Sharpness(mk(M)).enhance(by), "Color": lambda M, O, E, F: E.Color(mk(M)).enhance(by), "UnsharpMask": lambda M, O, E, F: mk(M).filter(F.UnsharpMask(*sharp)),
        "resize from a box": lambda M, O, E, F: mk(M).resize(size, how, box), "convert": lambda M, O, E, F: mk(M).convert(to), "kernel": lambda M, O, E, F: mk(M).filter(getattr(F, kernel)),
    }.items():
        same(seen(lambda: f(P, PO, PE, PF)), seen(lambda: f(B, BO, BE, BF)), name, m, (w, h), cut, ig, tone, edge, bits, by, size, how, colors, pts, sharp, bleed, mid, to, kernel, box)
print(f"ImageOps and the like: {n} checks, {bad} different")
sys.exit(bad > 0)
