"""Times the calls that agent projects make most, one picture at a time, one core, best of several runs.
usage: agents.py bloodpill|pillow|allsimd-exact <folder of screenshots> [out.json]
Milliseconds a picture. The shares are of 973 image calls counted in 14 open-source agent projects."""
import glob
import io
import json
import os
import sys
import time

if sys.argv[1] == "bloodpill":
    sys.path.insert(0, os.environ.get("BLOODPILL_FROM") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from bloodpill import Image, ImageDraw, ImageFont
else:
    from PIL import Image, ImageDraw, ImageFont
    if sys.argv[1] == "allsimd-exact":
        Image.set_fast(False)
os.sched_setaffinity(0, {max(os.sched_getaffinity(0))})
files = [open(f, "rb").read() for f in sorted(glob.glob(sys.argv[2] + "/*.png"))]
opened = [Image.open(io.BytesIO(f)) for f in files]
[s.load() for s in opened]
shots = [s.convert("RGB") for s in opened]
raw = [(s.size, s.tobytes()) for s in shots]
font = ImageFont.truetype("DejaVuSans.ttf", 16)
icon = shots[0].resize((320, 200))
spots = [(40 + i % 8 * 90, 60 + i // 8 * 70) for i in range(40)]


def fit(s, side):
    r = side / max(s.size)
    return round(s.width * r), round(s.height * r)


def save(s, fmt, **o):
    s.save(io.BytesIO(), fmt, **o)


def draw(s, what):
    d = ImageDraw.Draw(s)
    for x, y in spots:
        if what == "box":
            d.rectangle((x, y, x + 80, y + 40), outline="red", width=2)
        elif what == "text":
            d.text((x, y), "Sign in", fill="white", font=font)
        elif what == "line":
            d.line((x, y, x + 80, y + 40), fill="green", width=3)
        else:
            d.ellipse((x - 5, y - 5, x + 5, y + 5), fill="red")


tests = {  # name: (share of calls in percent, work, what it works on)
    "open": (26.5, lambda f: Image.open(io.BytesIO(f)).load(), files),
    "save PNG": (12.5, lambda s: save(s, "PNG"), shots),
    "to RGB": (8.9, lambda s: s.convert("RGB"), opened),
    "pixels out": (5.7, lambda s: s.tobytes(), shots),
    "new": (4.5, lambda s: Image.new("RGB", s.size, (255, 255, 255)), shots),
    "resize Lanczos": (3.2, lambda s: s.resize(fit(s, 1568), Image.LANCZOS), shots),
    "resize bicubic": (4.4, lambda s: s.resize(fit(s, 1280)), shots),
    "draw boxes": (3.9, lambda s: draw(s, "box"), shots),
    "pixels in": (3.1, lambda r: Image.frombytes("RGB", *r), raw),
    "paste": (3.1, lambda s: s.paste(icon, (50, 50)), shots),
    "draw text": (3.0, lambda s: draw(s, "text"), shots),
    "to RGBA": (2.8, lambda s: s.convert("RGBA"), shots),
    "save JPEG": (2.2, lambda s: save(s, "JPEG"), shots),
    "draw lines": (2.0, lambda s: draw(s, "line"), shots),
    "to gray": (1.8, lambda s: s.convert("L"), shots),
    "crop": (1.5, lambda s: s.crop((100, 100, 100 + s.width // 2, 100 + s.height // 2)), shots),
    "copy": (1.3, lambda s: s.copy(), shots),
    "bounding box": (0.9, lambda s: s.getbbox(), shots),
    "draw dots": (1.2, lambda s: draw(s, "dot"), shots),
    "to HSV": (0.6, lambda s: s.convert("HSV"), shots),
    "resize tiny": (0.5, lambda s: s.resize((64, 64)), shots),
    "save GIF": (0.4, lambda s: save(s, "GIF"), shots),
    "save WebP": (0.2, lambda s: save(s, "WEBP"), shots),
}
out = {}
for k, (share, f, on) in tests.items():
    best = [1e9] * len(on)
    end, n = time.perf_counter() + float(os.environ.get("SECONDS_EACH", 1.5)), 0
    while n < 3 or time.perf_counter() < end:
        for i, s in enumerate(on):
            a = time.perf_counter()
            f(s)
            best[i] = min(best[i], time.perf_counter() - a)
        n += 1
    out[k] = sum(best) * 1e3 / len(best)
text = json.dumps(out)
open(sys.argv[3], "w").write(text) if len(sys.argv) > 3 else print(text)
