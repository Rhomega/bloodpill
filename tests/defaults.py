"""Drawing without naming a color, in every kind of picture, and cutting pictures to fit, beside Pillow. usage: defaults.py seed rounds"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import reference
from PIL import Image as P, ImageDraw as PD, ImageOps as PO
from bloodpill import Image as B, ImageDraw as BD, ImageOps as BO

R = random.Random(int(sys.argv[1]))
n = bad = 0


def check(mine, theirs, *what):
    """Runs both; BloodPill's has to work and give what Pillow's gives."""
    global n, bad
    n += 1
    want = theirs()
    reference.note(want)
    try:
        got = mine()
    except Exception as e:
        got = repr(e)
    if type(got) is str or got.tobytes() != want.tobytes() and not reference.as_on_intel(got):
        bad += 1
        if bad < 8:
            print(*what, got if type(got) is str else "")


SHAPES = {
    "line": lambda d: d.line((2, 3, 30, 22)),
    "wide line": lambda d: d.line((2, 3, 30, 22), width=5),
    "joined line": lambda d: d.line((2, 3, 30, 22, 8, 25), width=7, joint="curve"),
    "point": lambda d: d.point((5, 6, 7, 8)),
    "rectangle": lambda d: d.rectangle((3, 4, 30, 20)),
    "wide rectangle": lambda d: d.rectangle((3, 4, 30, 20), width=3),
    "ellipse": lambda d: d.ellipse((3, 4, 30, 20)),
    "circle": lambda d: d.circle((15, 12), 9),
    "polygon": lambda d: d.polygon((3, 4, 30, 8, 12, 25)),
    "wide polygon": lambda d: d.polygon((3, 4, 30, 8, 12, 25), width=3),
    "regular polygon": lambda d: d.regular_polygon((15, 12, 9), 5),
    "rounded rectangle": lambda d: d.rounded_rectangle((3, 4, 30, 24), 5),
    "some round corners": lambda d: d.rounded_rectangle((3, 4, 30, 24), 5, corners=(True, False, True, False)),
    "arc": lambda d: d.arc((3, 4, 30, 24), 20, 200),
    "chord": lambda d: d.chord((3, 4, 30, 24), 20, 200),
    "slice": lambda d: d.pieslice((3, 4, 30, 24), 20, 200),
}
MODES = [("L", 90, None), ("1", 255, None), ("P", 90, None), ("LA", (90, 120), None), ("RGB", (90, 80, 70), None), ("RGBA", (90, 80, 70, 60), None), ("RGB", (90, 80, 70), "RGBA")]


def drawn(M, D, mode, paper, on, shape):
    im = M.new(mode, (40, 30), paper)
    shape(D.Draw(im, on))
    return im


for mode, paper, on in MODES:
    for name, shape in SHAPES.items():
        check(lambda: drawn(B, BD, mode, paper, on, shape), lambda: drawn(P, PD, mode, paper, on, shape), name, mode, on or "")
# Letters differ from Pillow's by design, so here the color alone is compared: the one that Pillow uses when none is named.
for mode, paper, ink in (("L", 90, 0), ("1", 255, 0), ("P", 90, 0), ("RGB", (90, 80, 70), (255, 255, 255))):
    plain, named = (drawn(B, BD, mode, paper, None, lambda d: d.text((3, 4), "Blue", **k)) for k in ({}, {"fill": ink}))
    n += 1
    if plain.tobytes() != named.tobytes() or plain.tobytes() == B.new(mode, (40, 30), paper).tobytes():
        bad += 1
        print("text", mode)
colors = n

for _ in range(int(sys.argv[2])):
    m, size, to = R.choice(["RGB", "RGBA", "L"]), (R.randint(5, 120), R.randint(5, 120)), (R.randint(50, 400), R.randint(50, 400))
    f, at, data = R.choice([1, 2, 3, 4, 5]), R.choice([(.5, .5), (0, 0), (R.random(), R.random())]), R.randbytes(size[0] * size[1] * len(m))
    check(lambda: BO.fit(B.frombytes(m, size, data), to, f, centering=at), lambda: PO.fit(P.frombytes(m, size, data), to, f, centering=at), "fit", m, size, to, f, at)
print(f"drawing without a color: {colors} checks, cutting to fit: {n - colors} checks, {bad} different")
sys.exit(bad > 0)
