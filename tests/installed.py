"""Checks a fresh install of the package, with no Pillow around: switches `from PIL import ...` over, does everyday work, and switches back.
usage: installed.py, run by the Python of a clean environment that holds only bloodpill"""
import io
import os
import subprocess
import sys


def run(*a, quiet=False):
    return subprocess.run([sys.executable, *a], check=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL if quiet else None).stdout


os.chdir("/")
if len(sys.argv) == 1:
    assert "uses bloodpill" in run("-m", "bloodpill", "on")
    print(run(os.path.abspath(__file__), "work"), end="")
    assert "uses Pillow" in run("-m", "bloodpill", "off")
    try:
        run("-c", "import PIL", quiet=True)
        sys.exit("PIL is still there after `off`")
    except subprocess.CalledProcessError:
        print("switched on and off again")
    sys.exit()

import bloodpill
from PIL import Image, ImageDraw, ImageFilter, ImageFont

assert Image.Image.__module__ == "bloodpill.Image", Image.Image.__module__
im = Image.new("RGB", (2560, 1600), "white")
d = ImageDraw.Draw(im)
for i in range(40):
    d.rectangle((i * 50, i * 30, i * 50 + 200, i * 30 + 80), outline="red", width=2)
    d.text((i * 50 + 6, i * 30 + 6), f"label {i}", fill="black", font=ImageFont.load_default(20))
small = im.resize((1568, 980), Image.LANCZOS)
for kind in ("PNG", "JPEG", "WEBP", "GIF", "BMP"):
    f = io.BytesIO()
    small.save(f, kind)
    f.seek(0)
    back = Image.open(f).convert("RGB")
    assert back.size == small.size
    assert kind not in ("PNG", "BMP") or back.tobytes() == small.tobytes(), kind
small.filter(ImageFilter.GaussianBlur(2)).rotate(7, Image.BICUBIC).convert("L").quantize(16)
try:
    small.filter(ImageFilter.MedianFilter(3))
    sys.exit("a median filter ran without Pillow")
except bloodpill.NeedsPillow as e:
    assert "pip install pillow" in str(e)
# Python 3.11 counts the uses of None and stops when they run out, so a refused picture must not use one up.
none = sys.getrefcount(None)
for _ in range(1000):
    assert bloodpill._native.png_decode(b"no picture", 0, 1, 1, 8, 2, 0) is None
assert sys.getrefcount(None) > none - 500, "None is running out"
print("bloodpill", bloodpill.__version__, "works on Python", sys.version.split()[0], os.uname().machine)
