"""Arcs, chords, slices and points, and pasting through a mask, on small pictures beside Pillow. usage: drawing.py seed rounds"""
import os
import random
import sys
import warnings

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import reference
from PIL import Image as P, ImageDraw as PD
from bloodpill import Image as B, ImageDraw as BD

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


SIZES = {"L": 1, "1": 1, "P": 1, "LA": 2, "RGB": 3, "RGBA": 4}


def pair(m, size):
    data = R.randbytes(size[0] * size[1] * SIZES[m])
    if m == "1":
        return [M.frombytes("L", size, bytes(255 * (v & 1) for v in data)).convert("1") for M in (P, B)]
    return [M.frombytes(m, size, data) for M in (P, B)]


for _ in range(int(sys.argv[2])):
    m, size = R.choice(list(SIZES)), (R.randint(1, 70), R.randint(1, 70))
    ims = pair(m, size)
    if R.random() < .6:
        dm = "RGBA" if m == "RGB" and R.random() < .3 else m

        def color():
            if R.random() < .25:
                return None
            if m not in ("P", "1") and R.random() < .3:
                return R.choice(["red", "#12345678", "blue"])
            return R.randrange(256) if m in ("L", "P", "1") else tuple(R.randrange(256) for _ in range(SIZES[dm]))

        def at():
            return R.choice([R.randint(-20, 90), R.uniform(-20, 90)])

        x, y, across, down = at(), at(), *(R.choice([0, 1, R.uniform(0, 80), R.randint(0, 60)]) for _ in range(2))
        box = (x, y, x + across, y + down) if R.random() < .9 else [(x, y), (x + across, y + down)]
        angles = [R.choice([0, 90, 180, 270, 360, -90, R.randint(-800, 800), R.uniform(-400, 400)]) for _ in range(2)]
        kind, c, edge, wide = R.choice(["arc", "chord", "pieslice", "point"]), color(), color(), R.choice([0, 1, 1, 2, 3, 7, R.randint(0, 60)])
        pts = R.choice([(3, 4), [(at(), at()) for _ in range(R.randint(0, 5))], [at() for _ in range(R.randint(0, 6))]])

        def done(i):
            d = (PD, BD)[i].Draw(ims[i], dm)
            if kind == "point":
                d.point(pts, c)
            elif kind == "arc":
                d.arc(box, *angles, c, wide)
            else:
                getattr(d, kind)(box, *angles, c, edge, wide)
            return ims[i]
        what = kind, m, dm, size, box, angles, c, edge, wide, pts
    else:
        over = R.randint(1, 70), R.randint(1, 70)
        top, mask, spot = pair(m, over), pair(R.choice(["L", "1"]), over), (R.randint(-30, 60), R.randint(-30, 60))
        c = None if R.random() < .5 else R.randrange(256) if m in "L1P" else tuple(R.randrange(256) for _ in range(SIZES[m]))

        def done(i):
            ims[i].paste(top[i] if c is None else c, spot if c is None else (*spot, spot[0] + over[0], spot[1] + over[1]), mask[i])
            return ims[i]
        what = "paste", m, size, over, spot, c, mask[0].mode
    same(seen(lambda: done(0)), seen(lambda: done(1)), *what)
print(f"drawing and pasting: {n} checks, {bad} different")
sys.exit(bad > 0)
