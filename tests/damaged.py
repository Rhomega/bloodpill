"""Feeds damaged files to bloodpill. Anything but a clean error or an image is a failure."""
import io, os, random, sys, warnings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bloodpill import Image, ImageFont, _pillow
_pillow._found = None  # no handing over
warnings.simplefilter("ignore")
r = random.Random(int(sys.argv[1])); n = int(sys.argv[2])
seeds = []
for f, m, o in (("PNG", "RGB", {}), ("PNG", "RGBA", {}), ("PNG", "P", {}), ("PNG", "1", {}), ("JPEG", "RGB", {}), ("JPEG", "L", {}), ("WEBP", "RGBA", {"lossless": True}), ("GIF", "RGB", {}), ("BMP", "RGB", {}), ("BMP", "L", {}), ("BMP", "P", {}), *(("TIFF", m, {}) for m in ("RGB", "RGBA", "L", "P", "1"))):
    im = Image.new(m if m != "P" else "L", (61, 47), 40 if m in "1PL" else "teal")
    if m in ("RGB", "RGBA") and f != "GIF": im = Image.frombytes(m, im.size, bytes(i * 7 % 251 for i in range(61 * 47 * len(m))))
    if m == "P": im = im.convert("P")
    b = io.BytesIO(); im.save(b, f, **o); seeds.append(b.getvalue())
b = io.BytesIO(); im = [Image.new("RGB", (61, 47), c) for c in ("teal", "red", "blue")]; im[1].paste("lime", (5, 5, 20, 30))
im[0].save(b, "GIF", save_all=True, append_images=im[1:], disposal=[1, 3, 2]); seeds += [b.getvalue()] * 2
font = open(os.path.join(os.path.dirname(Image.__file__), "default.ttf"), "rb").read()
opened = refused = 0
from collections import Counter
odd = Counter()
for i in range(n):
    s = font if i % 5 == 0 else r.choice(seeds)
    d = bytearray(s)
    for _ in range(r.choice([1, 2, 8, 40])):
        d[r.randrange(len(d))] = r.randrange(256)
    if r.random() < .2: d = d[:r.randrange(len(d))]
    try:
        if s is font: ImageFont.FreeTypeFont(io.BytesIO(d), r.choice([1, 12, 200])).getmask("Hello, AV 123"); opened += 1
        else:
            im = Image.open(io.BytesIO(d)); im.convert("RGB").resize((9, 9)); opened += 1
            for k in range(1, min(im.n_frames, 9)): im.seek(k); im.convert("L")
            Image.open(io.BytesIO(d)).verify()
    except (OSError, SyntaxError, ImportError, Image.DecompressionBombError): refused += 1
    except Exception as e: odd[f"{'font' if s is font else d[:4]} {type(e).__name__}: {str(e)[:70]}"] += 1
print(opened, "opened,", refused, "refused cleanly,", sum(odd.values()), "other errors"); [print("  ", v, k) for k, v in odd.most_common(12)]
sys.exit(sum(odd.values())>0)
