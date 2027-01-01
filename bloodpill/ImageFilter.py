"""Blurring, and Pillow's other 3x3 and 5x5 kernels. The remaining filters are Pillow's."""
from __future__ import annotations

from array import array

import bloodpill

from . import _native as N
from . import _pillow


class Filter:
    def filter(self, image):
        raise NotImplementedError


class MultibandFilter(Filter):
    pass


class BuiltinFilter(MultibandFilter):
    pass


def _pair(r):
    return (r, r) if isinstance(r, (int, float)) else tuple(r)


class Kernel(BuiltinFilter):
    """A 3x3 or 5x5 kernel. As in Pillow it is turned upside down before use."""

    name = "Kernel"

    def __init__(self, size, kernel, scale=None, offset=0):
        if scale is None:
            scale = sum(kernel)
        if size[0] * size[1] != len(kernel):
            raise ValueError("not enough coefficients in kernel")
        self.filterargs = size, scale, offset, kernel

    def filter(self, image):  # called by Pillow, on its own images
        return image.filter(*self.filterargs)

    def _run(self, im):
        size, scale, offset, kernel = self.filterargs
        if tuple(size) not in ((3, 3), (5, 5)):
            raise ValueError("bad kernel size")
        return N.kernel(im._buf, *im.size, len(im._buf) // (im.width * im.height), array("f", kernel), scale, offset, im.mode in ("RGB", "HSV"))


class GaussianBlur(MultibandFilter):
    """A Gaussian blur, made of three box blurs. `radius` is one number, or one for x and one for y.

    `bloodpill.quick_blur = True` makes narrow ones quicker and slightly off."""

    name = "GaussianBlur"

    def __init__(self, radius=2):
        self.radius = radius

    def filter(self, image):
        return image.copy() if self.radius in (0, (0, 0)) else image.gaussian_blur(_pair(self.radius))

    def _run(self, im):
        x, y = _pair(self.radius)
        if not x and not y:
            return N.same(im._buf)
        if not (x >= 0 or x < 0) or not (y >= 0 or y < 0):
            raise ValueError("radius must be >= 0")
        return N.blur(im._buf, *im.size, len(im._buf) // (im.width * im.height), x, y, 3, True, bloodpill.quick_blur)


class BoxBlur(MultibandFilter):
    """Each pixel becomes the average of the square around it. `radius` as for GaussianBlur; fractions are allowed."""

    name = "BoxBlur"

    def __init__(self, radius):
        xy = radius if isinstance(radius, (tuple, list)) else (radius, radius)
        if not all(v >= 0 for v in xy):
            raise ValueError("radius must be >= 0")
        if any(v >= 2**31 for v in xy):
            raise ValueError("radius too large")
        self.radius = radius

    def filter(self, image):
        return image.copy() if self.radius in (0, (0, 0)) else image.box_blur(_pair(self.radius))

    def _run(self, im):
        x, y = _pair(self.radius)
        if not x and not y:
            return N.same(im._buf)
        return N.blur(im._buf, *im.size, len(im._buf) // (im.width * im.height), x, y, 1, False)


class UnsharpMask(MultibandFilter):
    """Sharpens: what differs from a blurred copy by more than `threshold` moves away from it by `percent`."""

    name = "UnsharpMask"

    def __init__(self, radius=2, percent=150, threshold=3):
        self.radius, self.percent, self.threshold = radius, percent, threshold

    def filter(self, image):
        return image.unsharp_mask(self.radius, self.percent, self.threshold)

    def _run(self, im):
        px = GaussianBlur(self.radius)._run(im)
        if px is not None and not N.sharper(im._buf, px, int(self.percent), int(self.threshold)):
            raise ValueError("bad filter setting")
        return px


def _named(name, size, scale, offset, *kernel):
    return type(name, (Kernel,), {"name": name.capitalize(), "filterargs": ((size, size), scale, offset, kernel), "__init__": lambda self: None, "__module__": __name__, "__qualname__": name})


BLUR = _named("BLUR", 5, 16, 0, 1, 1, 1, 1, 1, 1, 0, 0, 0, 1, 1, 0, 0, 0, 1, 1, 0, 0, 0, 1, 1, 1, 1, 1, 1)
SMOOTH = _named("SMOOTH", 3, 13, 0, 1, 1, 1, 1, 5, 1, 1, 1, 1)
SMOOTH_MORE = _named("SMOOTH_MORE", 5, 100, 0, 1, 1, 1, 1, 1, 1, 5, 5, 5, 1, 1, 5, 44, 5, 1, 1, 5, 5, 5, 1, 1, 1, 1, 1, 1)
CONTOUR = _named("CONTOUR", 3, 1, 255, -1, -1, -1, -1, 8, -1, -1, -1, -1)
DETAIL = _named("DETAIL", 3, 6, 0, 0, -1, 0, -1, 10, -1, 0, -1, 0)
EDGE_ENHANCE = _named("EDGE_ENHANCE", 3, 2, 0, -1, -1, -1, -1, 10, -1, -1, -1, -1)
EDGE_ENHANCE_MORE = _named("EDGE_ENHANCE_MORE", 3, 1, 0, -1, -1, -1, -1, 9, -1, -1, -1, -1)
EMBOSS = _named("EMBOSS", 3, 1, 128, -1, 0, 0, 0, 1, 0, 0, 0, 0)
FIND_EDGES = _named("FIND_EDGES", 3, 1, 0, -1, -1, -1, -1, 8, -1, -1, -1, -1)
SHARPEN = _named("SHARPEN", 3, 16, 0, -2, -2, -2, -2, 32, -2, -2, -2, -2)


def __getattr__(name):
    if name in ("RankFilter", "MedianFilter", "MinFilter", "MaxFilter", "ModeFilter", "Color3DLUT"):
        return getattr(_pillow.module("ImageFilter", f"ImageFilter.{name}"), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
