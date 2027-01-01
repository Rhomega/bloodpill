"""Random resizes through bloodpill and Pillow, which must agree byte for byte. usage: resizes.py seed rounds
Every tenth round is a chain of resizes of long, thin pictures, which tries many scales quickly. BLOODPILL_NO_AVX512=1 checks the ordinary code."""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image as P
import reference
from bloodpill import Image as B, _native

R = random.Random(int(sys.argv[1]))
n = bad = 0


def check(a, b, *what):
    global n, bad
    n += 1
    reference.note(b)
    if a.tobytes() != b.tobytes() and not reference.as_on_intel(a):
        bad += 1
        if bad < 8:
            print(*what, max(abs(p - q) for p, q in zip(a.tobytes(), b.tobytes())))


for i in range(int(sys.argv[2])):
    if i % 10 == 9:
        m = R.choice(["RGB", "L"])
        size = (R.randint(1, 1200), R.randint(1, 5))
        d = R.randbytes(size[0] * size[1] * len(m))
        x, y = B.frombytes(m, size, d), P.frombytes(m, size, d)
        if R.random() < .4:
            x, y = x.transpose(4), y.transpose(4)
        for _ in range(6):
            across = x.size[0] >= x.size[1] or R.random() < .2
            to = (R.randint(1, 3000), R.randint(1, 5)) if across else (R.randint(1, 5), R.randint(1, 3000))
            f = R.randint(1, 5)
            check(x.resize(to, f), y.resize(to, f), m, x.size, to, f)
        continue
    big = i % 40 == 0
    w, h = (R.randrange(1, 2200), R.randrange(1, 900)) if big else (R.randrange(1, 160), R.randrange(1, 120))
    t = (R.randrange(1, 1700), R.randrange(1, 900)) if big else (R.randrange(1, 200), R.randrange(1, 150))
    if R.random() < .15:
        t = (w, t[1])
    elif R.random() < .15:
        t = (t[0], h)
    m, f, box = R.choice(["RGB", "RGBA", "L", "LA"]), R.choice([0, 1, 2, 3, 4, 5]), None
    if R.random() < .3:
        a, b = R.uniform(0, w * .6), R.uniform(0, h * .6)
        box = (a, b, R.uniform(a + .1, w), R.uniform(b + .1, h))
        if R.random() < .5:  # edges where whole weights of zero turn up
            box = tuple(int(v * 8) / 8 for v in box)
        if R.random() < .3:  # steps in round eighths, as when a picture is cut to fit
            c, e = (min(R.randint(1, 16) / 8, v / u) for u, v in zip(t, (w, h)))
            a, b = ((v - u * k) * R.choice([0, .5, 1]) for u, v, k in zip(t, (w, h), (c, e)))
            box = (a, b, min(a + t[0] * c, w), min(b + t[1] * e, h))
    size = w * h * {"RGB": 3, "RGBA": 4, "L": 1, "LA": 2}[m]
    d = R.randbytes(size) if R.randrange(3) else R.randbytes(size).translate(bytes([0] * 128 + [255] * 128))
    try:
        y = P.frombytes(m, (w, h), d).resize(t, f, box=box)
    except ValueError:  # a box with nothing in it
        continue
    check(B.frombytes(m, (w, h), d).resize(t, f, box=box), y, m, (w, h), t, f, box)
print(f"resizes, AVX-512 {'on' if _native.wider() else 'off'}: {n - bad} same, {bad} different")
sys.exit(bad > 0)
