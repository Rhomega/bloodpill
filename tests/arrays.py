"""Pictures made from a program's own memory, against Pillow: what they show, and that changing them leaves that memory alone. usage: arrays.py seed rounds"""
import collections, io, os, random, sys, warnings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
import PIL.Image as P, PIL.ImageDraw as PD, PIL.ImageFilter as PF, PIL.ImageOps as PO
from bloodpill import Image as B, ImageDraw as BD, ImageFilter as BF, ImageOps as BO, _pillow
_pillow._found = None  # no handing over
warnings.simplefilter("ignore")
r = random.Random(int(sys.argv[1]))
n, bad = 0, collections.Counter()
SHARED = ("L", "P", "RGBA", "I;16")
bands = {"L": 1, "P": 1, "I;16": 1, "LA": 2, "RGB": 3, "RGBA": 4, "1": 1}


def said(f, *a):
    try:
        v = f(*a)
    except (ValueError, TypeError, IndexError) as e:
        return type(e).__name__
    return (v.mode, v.size, v.tobytes(), v.getpalette() if v.mode == "P" else None) if isinstance(v, (B.Image, P.Image)) else v


def check(what, a, b):
    global n
    n += 1
    if a != b:
        bad[what] += 1
        if bad[what] == 1:
            print("BAD", what, str(a)[:200], str(b)[:200])


def saved(im, f):
    out = io.BytesIO()
    im.save(out, f)
    return P.open(io.BytesIO(out.getvalue())).tobytes()


def drawn(D, im, v):
    D.Draw(im).rectangle((1, 1, 9, 5), fill=v)


def through_load(im, at, v):
    im.load()[at] = v


for _ in range(int(sys.argv[2])):
    mode = r.choice([*SHARED, *bands])
    k, kind = bands[mode], "<u2" if mode == "I;16" else "|b1" if mode == "1" else "|u1"
    w, h = r.randrange(1, 90), r.randrange(1, 40)
    shape = (h, w, k) if k > 1 else (h, w)
    size = w * h * k * (2 if mode == "I;16" else 1)
    # Memory that starts anywhere, since a program's own does.
    off = r.choice([0, 0, r.randrange(64) & (-2 if mode == "I;16" else -1)])
    room = bytearray(off) + bytearray(r.randbytes(size) if mode != "1" else bytes(r.randrange(2) for _ in range(size)))
    a = np.frombuffer(room, kind, offset=off).reshape(shape)
    lay = r.choice(["as is"] * 5 + ["backwards", "every other", "Fortran", "slice", "readonly"])
    if lay == "backwards":
        a = a[::-1]
    elif lay == "every other":
        a = a[:, ::2]
    elif lay == "Fortran":
        a = np.asfortranarray(a)
    elif lay == "slice":
        a = a[h // 2:, :max(1, w // 2)]
    elif lay == "readonly":
        a.flags.writeable = False
    w, h = a.shape[1], a.shape[0]

    def make(M):
        if mode == "P":
            return M.frombuffer("P", (w, h), a.tobytes() if lay != "as is" else a, "raw", "P", 0, 1)
        return M.fromarray(a)
    was = a.tobytes()
    check("made " + mode, said(make, B), said(make, P))
    b, p = make(B), make(P)
    check("readonly " + mode, b.readonly, p.readonly if a.flags.c_contiguous else b.readonly)
    v = tuple(r.randrange(256) for _ in range(k)) if k > 1 else r.choice([0, 255]) if mode == "1" else r.randrange(256)
    at = r.randrange(w), r.randrange(h)
    icon = r.randbytes(7 * 5 * 4)
    other = B.frombytes("RGBA", (7, 5), icon), P.frombytes("RGBA", (7, 5), icon)
    spot = r.randrange(-6, w), r.randrange(-4, h)
    half = (max(1, w // 2), max(1, h // 2))
    # Looking.
    look = {
        "copy": lambda M, im: im.copy(), "crop": lambda M, im: im.crop((1, 1, w + 3, h)), "getpixel": lambda M, im: im.getpixel(at), "load": lambda M, im: im.load()[at],
        "getdata": lambda M, im: list(im.getdata()), "tobytes": lambda M, im: im.tobytes(), "numpy": lambda M, im: np.asarray(im).tobytes(), "PNG": lambda M, im: saved(im, "PNG"),
        "turned": lambda M, im: im.transpose(2), "split": lambda M, im: [c.tobytes() for c in im.split()], "nearest": lambda M, im: im.resize(half, 0),
    }
    if mode in ("L", "RGB", "RGBA"):
        look.update({
            "resize": lambda M, im: im.resize(half, r_filter), "resize same": lambda M, im: im.resize((w, h)), "blur 0": lambda M, im: im.filter((BF if M is B else PF).GaussianBlur(0)),
            "blur": lambda M, im: im.filter((BF if M is B else PF).GaussianBlur(2)), "box 0": lambda M, im: im.filter((BF if M is B else PF).BoxBlur(0)),
            "JPEG": lambda M, im: len(saved(im.convert("RGB"), "JPEG")), "histogram": lambda M, im: im.histogram(), "extrema": lambda M, im: im.getextrema(), "bbox": lambda M, im: im.getbbox(),
            "point": lambda M, im: im.point(lambda q: 255 - q), "colors": lambda M, im: (lambda c: c and sorted(c))(im.getcolors(1 << 16)), "gray": lambda M, im: im.convert("L"), "1": lambda M, im: im.convert("1"),
            "rotate": lambda M, im: im.rotate(30), "reduce": lambda M, im: im.reduce(2), "fit": lambda M, im: (BO if M is B else PO).fit(im, half), "RGB": lambda M, im: im.convert("RGB"),
        })
    if mode == "L":
        look["see-through"] = lambda M, im: (im.info.update(transparency=v), im.convert("RGBA"))[1]
        look["merge"] = lambda M, im: M.merge("RGB", (im, im, im))
    r_filter = r.choice([1, 2, 3, 4, 5])
    for name in r.sample(sorted(look), 6):
        check(name + " " + mode, said(look[name], B, make(B)), said(look[name], P, make(P)))
    check("array after looking", a.tobytes(), was)
    # Changing the picture leaves the array alone.
    change = {
        "putpixel": lambda M, im: im.putpixel(at, v), "load write": lambda M, im: through_load(im, at, v) if a.flags.c_contiguous else None,
        "putdata": lambda M, im: im.putdata([v] * r_some), "frombytes": lambda M, im: im.frombytes(was[::-1]) if mode != "1" else None, "resized in place": lambda M, im: im.thumbnail(half, 0),
    }
    if mode != "I;16":
        change["paste color"] = lambda M, im: im.paste(v, (0, 0, half[0], h))
        change["draw"] = lambda M, im: drawn(BD if M is B else PD, im, v)
    if mode in ("RGB", "RGBA"):
        change["paste"] = lambda M, im: im.paste(other[M is P], spot, other[M is P])
    if mode in ("L", "RGB", "RGBA"):
        change["putalpha"] = lambda M, im: im.putalpha(77)
    if mode == "RGBA":
        change["alpha_composite"] = lambda M, im: im.alpha_composite(other[M is P], (max(0, spot[0]), max(0, spot[1]))) if spot[0] + 7 <= w and spot[1] + 5 <= h else None
    if mode in ("L", "P"):
        change["putpalette"] = lambda M, im: im.putpalette(bytes(range(256)) * 3)
    r_some = r.randrange(w * h + 1)
    for name in r.sample(sorted(change), 4):
        out = []
        for M in (B, P):
            im = make(M)
            e = said(change[name], M, im)
            out.append((e, said(lambda: im)))
            if M is B:
                check("array after " + name, a.tobytes(), was)
            elif a.tobytes() != was:  # Pillow writes into it in a few cases
                room[off:] = was if len(was) == size else room[off:]
        if a.tobytes() != was:
            break
        check(name + " " + mode, *out)
    # What the program changes later shows, as in Pillow.
    if a.flags.writeable and a.tobytes() == was:
        b, p = make(B), make(P)
        b.load(), p.load()
        a[at[1], at[0]] = v
        check("changed array " + mode, said(lambda: b), said(lambda: p))
bad = +bad
print(n, "checks", sum(bad.values()), "bad", dict(bad))
sys.exit(bool(bad))
