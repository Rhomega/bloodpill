"""ImageChops beside Pillow: every pair of levels, then small pictures of every kind and of different sizes. usage: chops.py seed rounds"""
import os
import random
import sys
import warnings

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import reference
from PIL import Image as P, ImageChops as PC
from bloodpill import Image as B, ImageChops as BC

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


low, high = bytes(i & 255 for i in range(65536)), bytes(i >> 8 for i in range(65536))
for name in ("screen", "soft_light", "hard_light", "overlay", "add_modulo", "subtract_modulo", "add", "subtract", "multiply", "difference", "lighter", "darker"):
    for more in ((), (2.0,), (2, 10), (.5, -30), (3.7, 5), (1, 7), (-2, 3)) if name in ("add", "subtract") else ((),):
        same(*(seen(lambda: getattr(C, name)(M.frombytes("L", (256, 256), low), M.frombytes("L", (256, 256), high), *more)) for M, C in ((P, PC), (B, BC))), name, more)
SIZES = {"RGB": 3, "RGBA": 4, "L": 1, "LA": 2, "P": 1, "HSV": 3, "I;16": 2}
for _ in range(int(sys.argv[2])):
    m, w, h = R.choice(["RGB", "RGBA", "L", "LA", "1", "P", "HSV", "I;16"]), R.randrange(1, 70), R.randrange(1, 20)
    w2 = w if R.random() < .8 else R.randrange(1, 40)
    one, two = (R.randbytes((v + 7) // 8 * h if m == "1" else v * h * SIZES[m]) for v in (w, w2))
    for name in ("screen", "soft_light", "hard_light", "overlay", "add_modulo", "subtract_modulo", "logical_and", "logical_or", "logical_xor", "difference", "add", "lighter"):
        same(*(seen(lambda: getattr(C, name)(M.frombytes(m, (w, h), one), M.frombytes(m, (w2, h), two))) for M, C in ((P, PC), (B, BC))), name, m, (w, h), w2)
    by = R.randrange(-99, 99), R.choice([None, R.randrange(-50, 50)])
    same(*(seen(lambda: C.offset(M.frombytes(m, (w, h), one), *by)) for M, C in ((P, PC), (B, BC))), "offset", m, (w, h), by)
    same(*(seen(lambda: C.invert(M.frombytes(m, (w, h), one))) for M, C in ((P, PC), (B, BC))), "invert", m, (w, h))
print(f"ImageChops: {n} checks, {bad} different")
sys.exit(bad > 0)
