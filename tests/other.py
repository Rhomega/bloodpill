"""Times operations on pictures, sizes, color modes and settings that pillow-allsimd's own benchmark does not use.
usage: other.py bloodpill|pillow|allsimd-exact <folder of PNG screenshots> [out.json] [only names holding this]
Written before the kernels it checks were tuned, so that speed can't come from fitting one benchmark."""
import glob
import io
import json
import os
import random
import sys
import time

if sys.argv[1] == "bloodpill":
    sys.path.insert(0, os.environ.get("BLOODPILL_FROM") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from bloodpill import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps
else:
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps
    if sys.argv[1] == "allsimd-exact":
        Image.set_fast(False)
os.sched_setaffinity(0, {max(os.sched_getaffinity(0))})
R, T = Image.Resampling, Image.Transpose
rnd = random.Random(20261228)
shots = sorted(glob.glob(sys.argv[2] + "/*.png"))
only = sys.argv[4] if len(sys.argv) > 4 else ""
a = Image.open(shots[3 if len(shots) > 7 else 0]).convert("RGB").crop((0, 0, 1917, 1079))      # odd sizes on purpose
b = Image.open(shots[7 if len(shots) > 7 else 1]).convert("RGB").resize(a.size, R.BILINEAR)
small, small2 = a.crop((301, 200, 942, 681)), b.crop((301, 200, 942, 681))  # 641 x 481
tall = b.crop((400, 0, 1187, 1079))                                  # 787 x 1079
gray, gsmall = b.convert("L"), small.convert("L")
soft = gray.resize((97, 61), R.BILINEAR).resize(a.size, R.BICUBIC)   # a smooth mask
clear = a.copy()
clear.putalpha(soft)
clear2 = b.copy()
clear2.putalpha(ImageOps.invert(soft))
icon = clear.resize((211, 119), R.BILINEAR)
font = ImageFont.truetype("DejaVuSans.ttf", 21)
W, H = a.size
boxes = [(x, y, x + rnd.randint(20, 300), y + rnd.randint(10, 200)) for x, y in ((rnd.randint(-40, W), rnd.randint(-40, H)) for _ in range(150))]
polys = [[(rnd.randint(0, W), rnd.randint(0, H)) for _ in range(rnd.randint(3, 6))] for _ in range(30)]
smallpolys = [[(x + rnd.randint(-60, 60), y + rnd.randint(-60, 60)) for _ in range(7)] for x, y in ((rnd.randint(0, W), rnd.randint(0, H)) for _ in range(60))]
colors = [tuple(rnd.randint(0, 255) for _ in range(3)) for _ in range(150)]
jpeg, jpeg444 = io.BytesIO(), io.BytesIO()
b.save(jpeg, "JPEG", quality=92)
a.save(jpeg444, "JPEG", quality=75, subsampling=0)
curve = [int(255 * (v / 255) ** 1.7 + .5) for v in range(256)]


def drawn(f):
    im = a.copy()
    f(ImageDraw.Draw(im))
    return im


def thumb(data, size):
    im = Image.open(io.BytesIO(data.getvalue()))
    im.thumbnail(size)
    im.load()
    return im


cases = {
    "resize RGB 1917x1079 to 1280x720 bicubic": lambda: a.resize((1280, 720), R.BICUBIC),
    "resize RGB 1917x1079 to 767x431 Lanczos": lambda: a.resize((767, 431), R.LANCZOS),
    "resize RGB 1917x1079 to 224x224 bilinear": lambda: a.resize((224, 224), R.BILINEAR),
    "resize RGB 1917x1079 to 100x56 Lanczos": lambda: a.resize((100, 56), R.LANCZOS),
    "resize RGB 641x481 to 1500x1126 bicubic": lambda: small.resize((1500, 1126), R.BICUBIC),
    "resize RGB 787x1079 to 787x400 Hamming": lambda: tall.resize((787, 400), R.HAMMING),
    "resize RGBA 1917x1079 to 640x360 bicubic": lambda: clear.resize((640, 360), R.BICUBIC),
    "resize RGBA 211x119 to 633x357 Lanczos": lambda: icon.resize((633, 357), R.LANCZOS),
    "resize gray 1917x1079 to 512x288 Lanczos": lambda: gray.resize((512, 288), R.LANCZOS),
    "resize gray 641x481 to 1024x768 bilinear": lambda: gsmall.resize((1024, 768), R.BILINEAR),
    "Gaussian blur RGB radius 2.5": lambda: a.filter(ImageFilter.GaussianBlur(2.5)),
    "Gaussian blur RGB radius 5": lambda: tall.filter(ImageFilter.GaussianBlur(5)),
    "Gaussian blur RGBA radius 8": lambda: clear.filter(ImageFilter.GaussianBlur(8)),
    "Gaussian blur gray radius 0.8": lambda: gray.filter(ImageFilter.GaussianBlur(.8)),
    "box blur RGB radius 5": lambda: a.filter(ImageFilter.BoxBlur(5)),
    "box blur gray radius 1.5": lambda: gray.filter(ImageFilter.BoxBlur(1.5)),
    "filter RGB blur (5x5)": lambda: a.filter(ImageFilter.BLUR),
    "filter RGB detail (3x3)": lambda: a.filter(ImageFilter.DETAIL),
    "filter RGBA sharpen": lambda: clear.filter(ImageFilter.SHARPEN),
    "filter gray emboss": lambda: gray.filter(ImageFilter.EMBOSS),
    "filter RGB own 3x3 kernel": lambda: small.filter(ImageFilter.Kernel((3, 3), (1, 2, 1, 2, 4.5, 2, 1, 2, 1))),
    "convert RGB to gray": lambda: a.convert("L"),
    "convert gray to RGB": lambda: gray.convert("RGB"),
    "convert RGBA to gray": lambda: clear.convert("L"),
    "convert gray to RGBA": lambda: gray.convert("RGBA"),
    "convert RGB to black and white": lambda: a.convert("1", dither=Image.Dither.NONE),
    "alpha composite, smooth alpha": lambda: Image.alpha_composite(clear2, clear),
    "alpha composite, solid base": lambda: Image.alpha_composite(b.convert("RGBA"), clear),
    "blend 30%": lambda: Image.blend(a, b, .3),
    "blend gray 81%": lambda: Image.blend(gray, soft, .81),
    "composite RGB, smooth mask": lambda: Image.composite(a, b, soft),
    "paste RGB on RGB": lambda: a.copy().paste(small, (99, 77)),
    "paste RGBA icon through itself": lambda: a.copy().paste(icon, (99, 77), icon),
    "paste a color through a mask": lambda: a.copy().paste((250, 30, 90), (0, 0), soft),
    "mirror gray": lambda: gray.transpose(T.FLIP_LEFT_RIGHT),
    "mirror RGB 787x1079": lambda: tall.transpose(T.FLIP_LEFT_RIGHT),
    "upside down gray": lambda: gray.transpose(T.FLIP_TOP_BOTTOM),
    "rotate 90 RGB 1917x1079": lambda: a.transpose(T.ROTATE_90),
    "rotate 270 gray 641x481": lambda: gsmall.transpose(T.ROTATE_270),
    "rotate 180 gray": lambda: gray.transpose(T.ROTATE_180),
    "transverse RGBA": lambda: clear.transpose(T.TRANSVERSE),
    "rotate 12 degrees RGB bilinear, expand": lambda: small.rotate(12, R.BILINEAR, expand=True),
    "rotate -41 degrees RGB bicubic": lambda: tall.rotate(-41, R.BICUBIC, fillcolor=(9, 9, 9)),
    "rotate 77 degrees gray bilinear": lambda: gray.rotate(77, R.BILINEAR),
    "rotate 3 degrees RGB nearest": lambda: a.rotate(3),
    "rotate 200 degrees RGBA bilinear": lambda: clear.rotate(200, R.BILINEAR),
    "point RGB curve": lambda: a.point(curve * 3),
    "point gray function": lambda: gray.point(lambda v: 255 if v > 99 else v // 2),
    "invert gray": lambda: ImageOps.invert(gray),
    "chops subtract": lambda: ImageChops.subtract(a, b),
    "chops darker gray": lambda: ImageChops.darker(gray, soft),
    "chops multiply gray": lambda: ImageChops.multiply(gray, soft),
    "chops difference, same picture": lambda: ImageChops.difference(a, a),
    "difference, then bounding box": lambda: ImageChops.difference(a, b).getbbox(),
    "histogram RGBA": lambda: clear.histogram(),
    "histogram gray through a mask": lambda: gray.histogram(soft.point(lambda v: 255 * (v > 128))),
    "extrema gray": lambda: gray.getextrema(),
    "palette of 64 colors, 641x481": lambda: small.quantize(64),
    "palette of 256 colors, screenshot": lambda: a.quantize(256),
    "150 box outlines, width 4": lambda: drawn(lambda d: [d.rectangle(q, outline=c, width=4) for q, c in zip(boxes, colors)]),
    "150 filled boxes": lambda: drawn(lambda d: [d.rectangle(q, fill=c) for q, c in zip(boxes, colors)]),
    "150 thin lines": lambda: drawn(lambda d: [d.line(q, fill=c) for q, c in zip(boxes, colors)]),
    "150 lines, width 9": lambda: drawn(lambda d: [d.line(q, fill=c, width=9) for q, c in zip(boxes, colors)]),
    "150 ellipse outlines, width 3": lambda: drawn(lambda d: [d.ellipse(q, outline=c, width=3) for q, c in zip(boxes, colors)]),
    "30 large polygon outlines, width 5": lambda: drawn(lambda d: [d.polygon(q, outline=c, width=5) for q, c in zip(polys, colors)]),
    "60 small polygons, filled and outlined, width 3": lambda: drawn(lambda d: [d.polygon(q, fill=c, outline="white", width=3) for q, c in zip(smallpolys, colors)]),
    "150 rounded boxes": lambda: drawn(lambda d: [d.rounded_rectangle(q, 9, fill=c, outline="black", width=2) for q, c in zip(boxes, colors)]),
    "100 labels, size 21": lambda: drawn(lambda d: [d.text(q[:2], f"Item {i}: total {i * 37}", fill=c, font=font) for i, (q, c) in enumerate(zip(boxes[:100], colors))]),
    "open JPEG 1917x1079 q92": lambda: Image.open(io.BytesIO(jpeg.getvalue())).load(),
    "open JPEG 4:4:4 q75": lambda: Image.open(io.BytesIO(jpeg444.getvalue())).load(),
    "JPEG thumbnail 256x256": lambda: thumb(jpeg, (256, 256)),
    "JPEG thumbnail 900x900": lambda: thumb(jpeg444, (900, 900)),
    "save JPEG q60": lambda: small.save(io.BytesIO(), "JPEG", quality=60),
    "pixels out, RGB": lambda: a.tobytes(),
    "pixels in, RGB": lambda d=a.tobytes(): Image.frombytes("RGB", a.size, d),
    "split and merge": lambda: Image.merge("RGB", a.split()[::-1]),
    "crop past the edge": lambda: a.crop((-50, -50, 1500, 900)),
    "fill a new picture": lambda: Image.new("RGB", (2101, 1313), (1, 2, 3)),
}
if __name__ == "__main__":
    out = {}
    for k, f in cases.items():
        if only not in k:
            continue
        f()
        v, end = [], time.perf_counter() + float(os.environ.get("SECONDS_EACH", .25))
        while len(v) < 5 or time.perf_counter() < end:
            t = time.perf_counter()
            f()
            v.append(time.perf_counter() - t)
        v.sort()
        out[k] = v[len(v) // 2] * 1e3
    if len(sys.argv) > 3 and sys.argv[3] != "-":
        json.dump(out, open(sys.argv[3], "w"))
    else:
        print(json.dumps(out, indent=0))
