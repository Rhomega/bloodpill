"""Changing pictures that were only just opened, in formats that are read here and by Pillow, and files that aren't pictures, beside Pillow. usage: changed.py"""
import io
import os
import sys
import tempfile
import warnings

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image as P, ImageDraw as PD
from bloodpill import Image as B, ImageDraw as BD

warnings.simplefilter("ignore")
bad = n = 0
folder = tempfile.mkdtemp()
noise = P.effect_noise((60, 50), 90)


def one(im):
    return {"RGB": (1, 2, 3), "RGBA": (1, 2, 3, 4), "LA": (1, 2)}.get(im.mode, 1)


def by_load(im, D):
    im.load()[1, 1] = one(im)


def by_putpixel(im, D):
    im.putpixel((1, 1), one(im))


def after_reading(im, D):
    px = im.load()
    px[1, 1] = px[2, 2]
    px[2, 2] = one(im)


def twice_loaded(im, D):
    """What one answer of load() changes, another shows."""
    a, b = im.load(), im.load()
    a[1, 1] = one(im)
    b[3, 3] = b[1, 1]
    im.putpixel((4, 4), one(im))
    a[5, 5] = b[4, 4]


def a_color_by_name(im, D):
    im.load()[1, 1] = one(im)
    D.floodfill(im, (1, 1), one(im))


def drawn(im, D):
    D.Draw(im).line((0, 0, 30, 20), one(im))


def pasted(im, D):
    im.paste(one(im), (3, 3, 9, 9))


def thumbnail_first(im, D):
    im.thumbnail((500, 500))  # which changes nothing
    im.paste(one(im), (3, 3, 9, 9))
    im.load()[1, 1] = one(im)


def copy_changed(im, D):
    was, other = im.tobytes(), im.copy()
    for x in range(9):
        other.putpixel((x, 1), one(other))
    if im.tobytes() != was:
        raise AssertionError("the copy shares its pixels")


STEPS = by_load, by_putpixel, after_reading, twice_loaded, a_color_by_name, drawn, pasted, thumbnail_first, copy_changed
files = [("TIFF", m, {}) for m in ("1", "L", "P", "LA", "RGB", "RGBA", "I;16")] + [("TIFF", m, {"compression": c}) for m in ("L", "RGB", "RGBA", "I;16") for c in ("tiff_lzw", "tiff_deflate")] + [
    (f, m, {}) for f, m in (("PPM", "RGB"), ("PPM", "L"), ("TGA", "RGBA"), ("TGA", "L"), ("PCX", "RGB"), ("PCX", "P"), ("ICO", "RGBA"), ("BMP", "L"), ("BMP", "P"), ("BMP", "RGB"), ("PNG", "RGB"), ("PNG", "P"), ("PNG", "I;16"), ("JPEG", "L"))]
for kind, mode, how in files:
    im = P.frombytes("I;16", noise.size, os.urandom(6000)) if mode == "I;16" else noise.convert("RGB").convert(mode)
    name = os.path.join(folder, "a." + kind.lower())
    im.save(name, kind, **how)
    with open(name, "rb") as f:
        data = f.read()
    for step in STEPS:
        if mode == "I;16" and step in (drawn, pasted, thumbnail_first):  # not covered, and a number that Pillow pastes as its low byte twice
            continue
        for where in ("path", "bytes"):
            got = []
            for M, D in ((P, PD), (B, BD)):
                try:
                    im = M.open(name if where == "path" else io.BytesIO(data))
                    step(im, D)
                    got.append(im.tobytes())
                except Exception as e:
                    got.append(f"{type(e).__name__}: {e}")
            n += 1
            # Pillow refuses some changes to a file that it has mapped into memory. Those work here.
            if type(got[1]) is str or got[0] != got[1] and not (type(got[0]) is str and "readonly" in got[0]):
                bad += 1
                print("BAD", kind, mode, how, step.__name__, where, *(g if type(g) is str else "pixels" for g in got))
with open(name, "rb") as f:
    n += 1
    if f.read() != data:
        bad += 1
        print("BAD: the file itself has changed")

# A program's own array stays as it is, however the picture on it is changed.
own = bytearray(noise.tobytes())
for step in STEPS:
    got = []
    for M, D in ((P, PD), (B, BD)):
        im = M.frombuffer("L", noise.size, own, "raw", "L", 0, 1)
        try:
            step(im, D)
            got.append(im.tobytes())
        except ValueError as e:
            got.append(str(e))
    n += 1
    if own != noise.tobytes() or step not in (thumbnail_first, by_load, after_reading, twice_loaded, a_color_by_name) and got[0] != got[1]:
        bad += 1
        print("BAD: a program's array", step.__name__, *(g if type(g) is str else "pixels" for g in got))

# Files that aren't pictures, small and large, whose first bytes may look like one.
for start in (b"RIFF\0\0\0\0WAVEfmt ", b"II*\0" + b"\xff" * 12, b"MM\0*" + b"\xff" * 12, b"BMW cars ", b"\0\0\1\0\0\0", b"zzzz", b"P6 ", b"GIF88a", b"\x89PNG\r\n"):
    for size in (100, 200_000):
        data = start + b"\xfe\7" * (size // 2)
        name = os.path.join(folder, "b")
        with open(name, "wb") as f:
            f.write(data)
        for where in ("path", "file", "bytes"):
            got = []
            for M in (P, B):
                with open(name, "rb") as f:
                    try:
                        M.open({"path": name, "file": f, "bytes": io.BytesIO(data)}[where])
                        got.append("opened")
                    except Exception as e:
                        got.append(type(e).__name__)
            n += 1
            if got[0] != got[1]:
                bad += 1
                print("BAD", start, size, where, *got)
# A file that ends too early gives the same kind of error each time.
im = P.effect_noise((400, 400), 90).convert("RGBA")
im.save(name, "TGA")
with open(name, "rb") as f:
    data = f.read()[:200_000]
with open(name, "wb") as f:
    f.write(data)
got = []
for M in (P, B):
    im = M.open(name)
    for _ in range(2):
        try:
            im.load()
            got.append("loaded")
        except Exception as e:
            got.append(type(e).__name__)
n += 1
if got[:2] != got[2:]:
    bad += 1
    print("BAD: a file that ends early", *got)
print(f"changing what was opened: {n} checks, {bad} different")
sys.exit(bad > 0)
