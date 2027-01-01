"""Combining two images pixel by pixel."""
from __future__ import annotations

from . import Image


def difference(a, b):
    return Image._both(a, b, 1)


def lighter(a, b):
    return Image._both(a, b, 2)


def darker(a, b):
    return Image._both(a, b, 3)


def add(a, b, scale=1.0, offset=0):
    return Image._both(a, b, 4) if scale == 1 and not offset else Image._rarer(a, b, 0, scale, offset)


def subtract(a, b, scale=1.0, offset=0):
    return Image._both(a, b, 5) if scale == 1 and not offset else Image._rarer(a, b, 1, scale, offset)


def multiply(a, b):
    return Image._both(a, b, 6)


def screen(a, b):
    return Image._rarer(a, b, 2)


def soft_light(a, b):
    return Image._rarer(a, b, 3)


def hard_light(a, b):
    return Image._rarer(a, b, 4)


def overlay(a, b):
    return Image._rarer(a, b, 5)


def add_modulo(a, b):
    return Image._rarer(a, b, 6)


def subtract_modulo(a, b):
    return Image._rarer(a, b, 7)


def logical_and(a, b):
    return Image._rarer(a, b, 8, only="1")


def logical_or(a, b):
    return Image._rarer(a, b, 9, only="1")


def logical_xor(a, b):
    return Image._rarer(a, b, 10, only="1")


def invert(image):
    if image.mode == "I;16":
        return image._new("I;16", image.size, bytearray(image.tobytes().translate(Image.DOWN)))
    image.load()
    k = Image._SIZES[image.mode]
    return image._new(image.mode, image.size, image._conv(34 if image.mode in Image._THREE else 35, k))


def offset(image, xoffset, yoffset=None):
    """Moves the image sideways and down; what leaves at one edge comes in at the other."""
    w, h = image.size
    out = image.copy()
    if w and h:
        x, y = xoffset % w, (xoffset if yoffset is None else yoffset) % h
        for at in ((x, y), (x - w, y), (x, y - h), (x - w, y - h)):
            out.paste(image, at)
    return out


def duplicate(image):
    return image.copy()


def constant(image, value):
    return Image.new("L", image.size, value)


def blend(a, b, alpha):
    return Image.blend(a, b, alpha)


def composite(a, b, mask):
    return Image.composite(a, b, mask)

