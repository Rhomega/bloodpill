"""Combining two images pixel by pixel."""
from __future__ import annotations

from . import Image, _pillow


def difference(a, b):
    return Image._both(a, b, 1)


def lighter(a, b):
    return Image._both(a, b, 2)


def darker(a, b):
    return Image._both(a, b, 3)


def add(a, b, scale=1.0, offset=0):
    return Image._both(a, b, 4) if scale == 1 and not offset else _pillow.call("ImageChops", "add", a, b, scale, offset)


def subtract(a, b, scale=1.0, offset=0):
    return Image._both(a, b, 5) if scale == 1 and not offset else _pillow.call("ImageChops", "subtract", a, b, scale, offset)


def multiply(a, b):
    return Image._both(a, b, 6)


def invert(image):
    return image.point([255 - i for i in range(256)] * len(image.getbands()))


def duplicate(image):
    return image.copy()


def constant(image, value):
    return Image.new("L", image.size, value)


def blend(a, b, alpha):
    return Image.blend(a, b, alpha)


def composite(a, b, mask):
    return Image.composite(a, b, mask)


def __getattr__(name):
    if name in ("screen", "soft_light", "hard_light", "overlay", "add_modulo", "subtract_modulo", "logical_and", "logical_or", "logical_xor", "offset"):
        return lambda *a, **k: _pillow.call("ImageChops", name, *a, **k)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
