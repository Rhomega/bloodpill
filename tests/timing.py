"""Times everyday image work, one core, best of several runs. usage: timing.py bloodpill|pillow|allsimd-exact <folder of PNG screenshots> [only names holding this]"""
import glob
import io
import json
import os
import sys
import time

if sys.argv[1] == "bloodpill":
    sys.path.insert(0, os.environ.get("BLOODPILL_FROM") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from bloodpill import Image, ImageDraw, ImageFilter, ImageFont
else:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    if sys.argv[1] == "allsimd-exact":
        Image.set_fast(False)
os.sched_setaffinity(0, {max(os.sched_getaffinity(0))})
files = [open(f, "rb").read() for f in sorted(glob.glob(sys.argv[2] + "/*.png"))]
shots = [Image.open(io.BytesIO(f)) for f in files]
[s.load() for s in shots]
shots = [s.convert("RGB") for s in shots]
font = ImageFont.truetype("DejaVuSans.ttf", 16)


def small(s, f=Image.LANCZOS):
    r = 1568 / max(s.size)
    return s.resize((round(s.width * r), round(s.height * r)), f) if r < 1 else s.copy()


smalls = [small(s) for s in shots]


def save(im, fmt, **o):
    b = io.BytesIO()
    im.save(b, fmt, **o)
    return b


jpegs = [save(s, "JPEG", quality=80).getvalue() for s in smalls]
frames = []  # eight 800x600 frames of a page being scrolled
for n in range(8):
    at = min(n * 40, smalls[0].height - 600)
    frames.append(smalls[0].crop((100, at, 900, at + 600)))


def label(s):
    d = ImageDraw.Draw(s)
    for i in range(40):
        x, y = 30 + i % 8 * 180, 40 + i // 8 * 150
        d.rectangle((x, y, x + 150, y + 60), outline="red", width=3)
        d.rectangle((x, y - 20, x + 80, y), fill="red")
        d.text((x + 3, y - 19), f"button {i}", fill="white", font=font)
    return s


def job(f, fmt):
    im = Image.open(io.BytesIO(f)).convert("RGB")
    return save(small(im), fmt)


tests = {
    "open PNG": lambda: [Image.open(io.BytesIO(f)).load() for f in files],
    "resize to 1568": lambda: [small(s) for s in shots],
    "save PNG": lambda: [save(s, "PNG") for s in smalls],
    "save JPEG": lambda: [save(s, "JPEG", quality=80) for s in smalls],
    "save WebP, lossy": lambda: [save(s, "WEBP", quality=80) for s in smalls],
    "save WebP, lossless": lambda: [save(s, "WEBP", lossless=True, method=0) for s in smalls],
    "save animated GIF": lambda: [save(frames[0], "GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)],
    "open JPEG": lambda: [Image.open(io.BytesIO(f)).load() for f in jpegs],
    "Gaussian blur": lambda: [s.filter(ImageFilter.GaussianBlur(3)) for s in smalls],
    "box blur": lambda: [s.filter(ImageFilter.BoxBlur(2)) for s in smalls],
    "crop": lambda: [s.crop((100, 100, 900, 700)) for s in shots],
    "paste": lambda: [s.paste(smalls[0], (50, 50)) for s in map(lambda x: x, smalls)],
    "convert to gray": lambda: [s.convert("L") for s in shots],
    "convert to RGBA": lambda: [s.convert("RGBA") for s in shots],
    "rotate 90": lambda: [s.transpose(Image.ROTATE_90) for s in smalls],
    "rotate 7 degrees": lambda: [s.rotate(7, Image.BICUBIC) for s in smalls[:4]],
    "40 boxes with labels": lambda: [label(s) for s in smalls],
    "bytes out (numpy)": lambda: [s.tobytes() for s in shots],
    "whole job, PNG": lambda: [job(f, "PNG") for f in files],
    "whole job, JPEG": lambda: [job(f, "JPEG") for f in files],
    "whole job, WebP": lambda: [job(f, "WEBP") for f in files],
}
out = {}
only = sys.argv[3] if len(sys.argv) > 3 else ""
for k, f in tests.items():
    if only not in k:
        continue
    f()
    best, end = 1e9, time.perf_counter() + float(os.environ.get("SECONDS_EACH", 1.6))
    while time.perf_counter() < end:
        a = time.perf_counter()
        f()
        best = min(best, time.perf_counter() - a)
    out[k] = best * 1e3 / (4 if "7 deg" in k else 1 if "GIF" in k else len(files))
print(json.dumps(out))
