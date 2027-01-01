"""Single pixels, lists of colors, planes, raw layouts, icons and nearest resizing, against Pillow. usage: small.py seed rounds"""
import collections, io, os, random, sys, threading, warnings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import PIL.Image as P, PIL.ImageDraw as PD
from bloodpill import Image as B, ImageDraw as BD, _pillow
_pillow._found = None  # no handing over
warnings.simplefilter("ignore")
r = random.Random(int(sys.argv[1]))
bands = {"RGB": 3, "RGBA": 4, "L": 1, "P": 1, "1": 1, "LA": 2, "HSV": 3, "I;16": 2}
n, bad = 0, collections.Counter()


def same(what, f):
    """`f(module, picture)` on a fresh copy of the picture in each library. A place outside must be an IndexError in both."""
    global n
    n += 1
    got = []
    for M in (B, P):
        try:
            got.append(f(M, M.frombytes(mode, size, data)))
        except IndexError:
            got.append(IndexError)
    if got[0] != got[1]:
        bad[what, mode] += 1
        if bad[what, mode] == 1:
            print("BAD", what, mode, size, str(got)[:300])


def after(change):
    """The picture's bytes once `change` is made."""
    def f(M, im):
        change(M, im)
        return im.mode, im.tobytes()
    return f


def through_load(im, at, v):
    im.load()[at] = v


def held(change):
    """Pixels taken before a change that keeps them in place have to go on with the picture."""
    def f(M, im):
        px = im.load()
        change(M, im)
        was = px[at]
        px[at] = v
        return was, im.mode, im.tobytes()
    return f


def saved(M, im):
    out = io.BytesIO()
    im.save(out, "BMP")
    return out.getvalue()


for _ in range(int(sys.argv[2])):
    mode = r.choice(["RGB", "RGB", *bands])
    size = w, h = r.randrange(1, 70), r.randrange(1, 40)
    k = bands[mode]
    if mode == "1":
        data = r.randbytes((w + 7) // 8 * h)
    else:  # from one color all over to noise, with runs
        some, data = [r.randbytes(k) for _ in range(r.choice([1, 2, 3, 9, 300]))], b""
        while len(data) < w * h * k:
            data += r.choice(some) * r.choice([1, 1, 3, 40])
        data = data[:w * h * k]
    at = r.randrange(-w - 2, w + 2), r.randrange(-h - 2, h + 2)
    v = tuple(r.randrange(256) for _ in range(k)) if k > 1 and mode != "I;16" else r.choice([0, 255]) if mode == "1" else r.randrange(256)
    same("getpixel", lambda M, im: im.getpixel(at))
    same("load()[x, y]", lambda M, im: im.load()[at])
    same("putpixel", after(lambda M, im: im.putpixel(at, v)))
    same("load()[x, y] =", after(lambda M, im: through_load(im, at, v)))
    if mode != "I;16":
        same("pixels held over paste", held(lambda M, im: im.paste(v, (0, 0, w // 2, h))))
    same("pixels held over frombytes", held(lambda M, im: im.frombytes(data[::-1])))
    same("getdata", lambda M, im: list(im.getdata()))
    part = r.randrange(w * h + 1)
    same("putdata", after(lambda M, im: im.putdata([*reversed(list(im.getdata()))][:part])))
    if mode not in ("HSV", "I;16"):
        most = r.choice([1, 2, 5, 256, 1 << 20])
        same("getcolors", lambda M, im: (lambda c: c and sorted(c))(im.getcolors(most)))
    if mode in ("RGB", "RGBA", "L", "LA"):
        alpha, plane = r.choice([0, 255, r.randrange(256)]), r.randbytes(w * h)
        same("putalpha", after(lambda M, im: im.putalpha(alpha)))
        same("putalpha, a plane", after(lambda M, im: im.putalpha(M.frombytes("L", size, plane))))
        if mode != "L":
            same("pixels held over putalpha", held(lambda M, im: im.putalpha(M.frombytes("L", size, plane) if alpha else 9)))
        same("split", lambda M, im: [b.tobytes() for b in im.split()])
    if mode in ("RGB", "RGBA"):
        for raw in ("BGR", "BGRX", "RGBX") if mode == "RGB" else ("BGR", "BGRA", "RGBA"):
            d = r.randbytes(w * h * len(raw))
            same("frombytes " + raw, lambda M, im: M.frombytes(mode, size, d, "raw", raw).tobytes())
        if mode == "RGBA":
            same("tobytes BGRA", lambda M, im: im.tobytes("raw", "BGRA"))
        icon, plane, to = r.randbytes(1200), r.randbytes(300), (r.randrange(-25, w + 5), r.randrange(-20, h + 5))
        same("an icon through itself", after(lambda M, im: (lambda i: im.paste(i, to, i))(M.frombytes("RGBA", (20, 15), icon))))
        same("an icon through a plane", after(lambda M, im: im.paste(M.frombytes("RGBA", (20, 15), icon), to, M.frombytes("L", (20, 15), plane))))
    if mode in ("RGB", "L"):
        same("BMP", saved)
    if mode in ("RGB", "RGBA", "L"):
        spots = [(r.uniform(-9, w + 9) if r.random() < .2 else r.randrange(-9, w + 9), r.randrange(-9, h + 9)) for _ in range(r.randrange(1, 400))]
        spots = r.choice([spots, tuple(spots), [q for p in spots for q in p], [list(p) for p in spots]])
        same("points", after(lambda M, im: (PD if M is P else BD).Draw(im).point(spots, v)))
    if mode != "I;16":
        to = r.choice([(w * 2, h * 2), (r.randrange(1, 150), r.randrange(1, 120))])
        a, b, c, d = *sorted(r.uniform(0, w) for _ in "ab"), *sorted(r.uniform(0, h) for _ in "ab")
        same("nearest", lambda M, im: im.resize(to, 0).tobytes())
        same("nearest, part of it", lambda M, im: im.resize(to, 0, (a, c, b, d)).tobytes())
# Threads that come to a new picture together all get its pixels.
every = sys.getswitchinterval()
sys.setswitchinterval(1e-5)
mode, size = "RGB", (90, 70)
data = r.randbytes(90 * 70 * 3)
for f in ("PNG", "JPEG", "BMP", "GIF", "WEBP") * 40:
    out = io.BytesIO()
    B.frombytes(mode, size, data).save(out, f)
    want, im, got = B.open(io.BytesIO(out.getvalue())).tobytes(), B.open(io.BytesIO(out.getvalue())), []
    threads = [threading.Thread(target=lambda: got.append(im.tobytes())) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    n += 1
    bad["threads", f] += got != [want] * 4
sys.setswitchinterval(every)
bad = +bad
print(n, "checks", sum(bad.values()), "bad", dict(bad))
sys.exit(bool(bad))
