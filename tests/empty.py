"""Pictures and sizes of nothing at all, beside Pillow: the same picture or the same kind of error. usage: empty.py"""
import itertools
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image as P, ImageOps as PO
from bloodpill import Image as B, ImageOps as BO

n = bad = 0
for m, s, z in itertools.product(("L", "RGB", "RGBA", "LA", "1", "P"), itertools.product((0, 1, 3, 200), (0, 1, 2, 300)), itertools.product((0, 1, 7, 90), (0, 1, 5))):
    for how in ("contain", "cover", "fit", "pad", "resize", "resize 0"):
        got = []
        for X, Y in ((P, PO), (B, BO)):
            im = X.new(m, s, 1 if m in "L1P" else (1, 2, 3, 4)[:len(m)])
            try:
                out = im.resize(z, 0 if how[-1] == "0" else None) if how[:6] == "resize" else getattr(Y, how)(im, z)
                got.append((out.mode, out.size, out.tobytes()))
            except Exception as e:
                got.append(type(e).__name__)
        n += 1
        if got[0] != got[1]:
            bad += 1
            if bad < 8:
                print(how, m, s, z, *(g if type(g) is str else g[:2] for g in got))
print(f"empty pictures: {n} checks, {bad} different")
sys.exit(bad > 0)
