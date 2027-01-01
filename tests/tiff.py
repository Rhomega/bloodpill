"""TIFF and BMP files of every kind, some damaged, opened beside Pillow, and TIFF files saved, which have to be the same bytes. usage: tiff.py seed rounds"""
import io
import os
import random
import sys
import warnings

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import reference
from PIL import Image as P
from bloodpill import Image as B, _pillow

warnings.simplefilter("ignore")
R = random.Random(int(sys.argv[1]))
n = bad = 0


def look(M, data):
    try:
        im = M.open(io.BytesIO(data))
        before = im.format, im.mode, im.size, str(im.info)
        return before, im.mode, im.size, im.tobytes(), bytes(im.getpalette()) if im.mode == "P" else None, str(im.info)
    except Exception as e:
        return "refused", type(e).__name__


for _ in range(int(sys.argv[2])):
    m, size, f, o = R.choice(["RGB", "L", "RGBA", "P", "1", "CMYK", "LA", "I;16", "F"]), (R.randint(1, 80), R.randint(1, 60)), io.BytesIO(), {}
    im = P.new(m, size) if m in ("F", "CMYK") else P.frombytes(m, size, R.randbytes(size[0] * size[1] * {"RGB": 3, "RGBA": 4, "LA": 2, "I;16": 2}.get(m, 1) if m != "1" else (size[0] + 7) // 8 * size[1]))
    if m == "P":
        im.putpalette(R.randbytes(3 * R.choice([2, 3, 16, 200, 256])))
    kind = R.choice(["TIFF", "TIFF", "BMP"])
    if kind == "TIFF":
        o = {k: v for k, v in (("compression", R.choice([None, None, "raw", "tiff_lzw", "tiff_deflate", "packbits"])), ("dpi", R.choice([None, (72, 72), (200, 300), (96.5, 300)])),
                               ("description", R.choice([None, None, None, "hello"])), ("strip_size", R.choice([None, None, None, 100, 1000]))) if v is not None}
    try:
        im.save(f, kind, **o)
    except (OSError, ValueError):
        continue
    data = f.getvalue()
    if kind == "TIFF" and m not in ("F", "CMYK"):
        ours, g = B.frombytes(m, size, im.tobytes()), io.BytesIO()
        if m == "P":
            ours.putpalette(im.getpalette())
        ours.save(g, kind, **o)
        n += 1
        if g.getvalue() != data:
            bad += 1
            print("saved", m, size, o)
    if R.random() < .3:
        data = bytearray(data)
        if R.random() < .5:
            del data[R.randrange(20, len(data) + 1):]
        else:
            data[R.randrange(min(len(data), 200))] = R.randrange(256)
        data = bytes(data)
    a, b = look(P, data), look(B, data)
    n += 1
    if a != b and not a[0] == b[0] == "refused":
        bad += 1
        if bad < 8:
            print(kind, m, size, o, [v if v[0] == "refused" else (v[0], len(v[3]), v[5]) for v in (a, b)])
# What BloodPill saves without compression it also opens by itself.
_pillow._found, was = None, _pillow._found
for m in ("1", "L", "LA", "P", "RGB", "RGBA"):
    im, f = B.frombytes(m, (40, 30), R.randbytes(40 * 30 * len(m) if m not in ("1", "P") else 1200 if m == "P" else 150)), io.BytesIO()
    im.save(f, "TIFF")
    n += 1
    try:
        same = B.open(io.BytesIO(f.getvalue())).tobytes() == im.tobytes()
    except Exception as e:
        same = False
        print("without Pillow", m, repr(e))
    bad += not same
_pillow._found = was
print(f"TIFF and BMP: {n} checks, {bad} different")
sys.exit(bad > 0)
