"""Images. The commands and their meaning are Pillow's; the work is done in Blood."""
from __future__ import annotations

import functools
import builtins
import io
import math
import os
import struct
import sys
import threading
import warnings
from collections.abc import MutableMapping
from enum import IntEnum

from . import ImageColor
from . import _formats as F
from . import _native as N
from . import _pillow
from ._pillow import NeedsPillow, UnidentifiedImageError

if not N.cpu_ok():
    raise ImportError("bloodpill needs a processor with AVX2 (Intel since 2013, AMD since 2015) or, on ARM, the dot product instructions (Graviton 2, Raspberry Pi 5 and newer)")

#: Bytes per pixel in memory. RGB keeps a fourth byte of 255, LA is gray, gray, gray, alpha.
_SIZES = {"1": 1, "L": 1, "P": 1, "I;16": 2, "LA": 4, "RGB": 4, "RGBA": 4, "HSV": 4}
_BANDS = {"1": ("1",), "L": ("L",), "P": ("P",), "I;16": ("I",), "LA": ("L", "A"), "RGB": ("R", "G", "B"), "RGBA": ("R", "G", "B", "A"), "HSV": ("H", "S", "V")}
_PACKED = {"L": 1, "P": 1, "I;16": 2, "LA": 2, "RGB": 3, "RGBA": 4, "HSV": 3}
#: How a pixel reads, for the functions that take single ones: PX_... in native.c.
_KINDS = {"": 0, "L": 0, "P": 0, "1": 1, "I;16": 2, "LA": 3, "RGB": 4, "HSV": 4, "RGBA": 5}
#: How N.resize takes the modes that aren't four values each.
_WEIGHED = {"L": 1, "RGB": 3, "HSV": 3}
_FILTERS = frozenset(range(6))
#: The bits of a pixel that getbbox() looks at.
_SEEN = {"1": 0xFF, "L": 0xFF, "P": 0xFF, "RGB": 0xFFFFFF, "HSV": 0xFFFFFF, "LA": 0xFF000000, "RGBA": 0xFF000000}
#: The modes that N.shape draws on, by the names it has for them.
_BITS = b"\0" + b"\xff" * 255
_DRAWN = {"L": 1, "RGB": 3, "RGBA": 4}
_THREE = ("RGB", "HSV")  # three bytes that count, and a fourth that is always 255

_color = ImageColor.getcolor
_SEED = int.from_bytes(os.urandom(8), "little")  # see bp_colors

MAX_IMAGE_PIXELS = int(1024 * 1024 * 1024 // 4 // 3)


class DecompressionBombWarning(RuntimeWarning):
    pass


class DecompressionBombError(Exception):
    pass


class Transpose(IntEnum):
    FLIP_LEFT_RIGHT = 0
    FLIP_TOP_BOTTOM = 1
    ROTATE_90 = 2
    ROTATE_180 = 3
    ROTATE_270 = 4
    TRANSPOSE = 5
    TRANSVERSE = 6


class Transform(IntEnum):
    AFFINE = 0
    EXTENT = 1
    PERSPECTIVE = 2
    QUAD = 3
    MESH = 4


class Resampling(IntEnum):
    NEAREST = 0
    BOX = 4
    BILINEAR = 2
    HAMMING = 5
    BICUBIC = 3
    LANCZOS = 1


class Dither(IntEnum):
    NONE = 0
    ORDERED = 1
    RASTERIZE = 2
    FLOYDSTEINBERG = 3


class Palette(IntEnum):
    WEB = 0
    ADAPTIVE = 1


class Quantize(IntEnum):
    MEDIANCUT = 0
    MAXCOVERAGE = 1
    FASTOCTREE = 2
    LIBIMAGEQUANT = 3


for _e in (Transpose, Transform, Resampling, Dither, Palette, Quantize):
    for _m in _e:
        globals()[_m.name] = _m
MODES = sorted(_SIZES)


def getmodebands(mode):
    return len(getmodebandnames(mode))


def getmodebandnames(mode):
    if mode in _BANDS:
        return _BANDS[mode]
    return _pillow.module("Image", f"Mode {mode}").getmodebandnames(mode)


def getmodebase(mode):
    return "L" if mode in ("1", "L", "LA", "I;16") else "RGB"


SAME, DOWN = bytes(range(256)), bytes(range(255, -1, -1))  # lookup tables for point()


class _Colors:
    """An image's palette: `palette` is its bytes, `mode` how to read them."""

    def __init__(self, mode="RGB", palette=b""):
        self.mode, self.palette = mode, bytes(palette)

    @property
    def colors(self):
        n = len(self.mode)
        out = {}
        for i in range(0, len(self.palette) // n * n, n):
            out.setdefault(tuple(self.palette[i:i + n]), i // n)
        return out

    def getdata(self):
        return self.mode, self.palette

    def tobytes(self):
        return self.palette

    def copy(self):
        return _Colors(self.mode, self.palette)


class _Ours:
    """Marks this package's images, whatever `isinstance(x, Image.Image)` also lets in."""


class _Kind(type):
    def __instancecheck__(cls, v):
        if type.__instancecheck__(cls, v):
            return True
        if cls.__name__ != "Image":
            return False
        p = sys.modules.get(_pillow.ALIAS + ".Image")  # an image in a mode we don't have is still an image
        return p is not None and isinstance(v, p.Image)


class Image(_Ours, metaclass=_Kind):
    format = None
    format_description = None
    is_animated = False
    n_frames = 1
    _head = None  # what is still to be read, for a picture from a file
    _lent = False  # whether pixels that nobody may change came from a file, and not from the program: then a change gets a copy, without a word
    _mark = None  # how its pixels read, in one byte that load()'s answer keeps too

    def __init__(self):
        self._mode, self._size, self._pixels = "", (0, 0), bytearray()
        self.info, self.readonly = {}, 0
        self._palette = self._alphas = self._exif = None

    # ---- basics ----

    @property
    def _buf(self):
        return self._pixels

    @property
    def mode(self):
        return self._mode

    @property
    def size(self):
        return self._size

    @property
    def width(self):
        return self._size[0]

    @property
    def height(self):
        return self._size[1]

    @property
    def im(self):
        self.load()
        return self

    @property
    def palette(self):
        if self._mode != "P":
            return None
        self.load()
        if self._alphas:
            return _Colors("RGBA", self.getpalette("RGBA") or b"")
        return _Colors("RGB", self._palette or b"")

    def _new(self, mode, size, px):
        out = Image()
        out._mode, out._size, out._pixels, out.info = mode, size, px, self.info.copy()
        if mode == "P" and self._mode == "P":
            out._palette, out._alphas = self._palette, self._alphas
        return out

    def _own(self):
        """Gets the pixels ready to be changed. Those of a program's own array are copied first, so that the array stays as it is."""
        self.load()
        if self.readonly:
            self._pixels, self.readonly = N.same(self._pixels), 0

    def _mine(self):
        """For load()'s answer, before it writes: pixels borrowed from a file become the image's own."""
        if self._lent:
            self._own()

    def _become(self, other):
        self.load()
        self.readonly, self._lent = 0, False
        self._mode, self._size, self._pixels, self._mark = other._mode, other._size, other._pixels, None
        self._palette, self._alphas = other._palette, other._alphas

    def _pass(self, method, *a, _why=None, **k):
        """Lets Pillow run one of its own methods on this image."""
        P = _pillow.module("Image", _why or f"Image.{method}")
        f = getattr(P.Image, method)
        return _pillow.from_pillow(f(_pillow.to_pillow(self), *map(_pillow.to_pillow, a), **{x: _pillow.to_pillow(y) for x, y in k.items()}))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def close(self):
        pass

    def __eq__(self, other):
        if not isinstance(other, _Ours):
            return False
        return (self.mode == other.mode and self.size == other.size and self.info == other.info and self.getpalette() == other.getpalette()
                and self.tobytes() == other.tobytes())

    __hash__ = None

    def __repr__(self):
        return f"<{type(self).__module__}.{type(self).__name__} image mode={self.mode} size={self.size[0]}x{self.size[1]} at 0x{id(self):X}>"

    def _repr_png_(self):
        b = io.BytesIO()
        self.save(b, "PNG")
        return b.getvalue()

    @property
    def __array_interface__(self):
        w, h = self.size
        n = len(self.getbands())
        kind = "|b1" if self.mode == "1" else "<u2" if self.mode == "I;16" else "|u1"
        data = bytes(self.im._pixels) if self.mode == "1" else self.tobytes()
        return {"version": 3, "shape": (h, w) if n == 1 else (h, w, n), "typestr": kind, "data": data}

    def __getstate__(self):
        return [self.info, self.mode, self.size, self.getpalette() if self.mode == "P" else None, self.tobytes()]

    def __setstate__(self, state):
        Image.__init__(self)
        info, mode, size, pal, data = state
        self._become(frombytes(mode, size, data))
        self.info = info
        if pal:
            self.putpalette(pal)

    def __copy__(self):
        return self.copy()

    def load(self):
        """The pixels, to read and write by [x, y]."""
        mark, kind = self._mark, _KINDS[self._mode]
        if mark is None or mark[0] != kind:
            mark = self._mark = bytearray((kind,))
        return N.pixel_access(self, self._pixels, *self._size, mark)

    def verify(self):
        pass

    def draft(self, mode, size):
        return None

    def seek(self, frame):
        if frame != 0:
            raise EOFError("no more images in file")

    def tell(self):
        return 0

    def getim(self):
        raise NeedsPillow("Image.getim")

    def copy(self):
        self.load()
        return self._new(self._mode, self._size, N.same(self._pixels))

    def getbands(self):
        return _BANDS[self.mode]

    def get_format_mimetype(self):
        return getattr(self, "custom_mimetype", None) or F.MIME.get((self.format or "").upper())

    # ---- raw pixels ----

    def tobytes(self, encoder_name="raw", *args):
        self.load()
        if len(args) == 1 and isinstance(args[0], tuple):
            args = args[0]
        raw = args[0] if args else self._mode
        w, h = self._size
        if not w or not h:
            return b""
        if encoder_name != "raw":
            return self._pass("tobytes", encoder_name, *args)
        px, m, n = self._pixels, self._mode, w * h
        if raw == m or (raw == "L" and m == "P") or (raw == "P" and m == "L"):
            if m in _THREE:
                return bytes(N.convert(px, w, 260, b"", n * 3))
            if m == "LA":
                return bytes(N.convert(px, w, 262, b"", n * 2))
            if m == "1":
                return bytes(N.convert(px, w, 280, b"", (w + 7) // 8 * h))
            return bytes(px)
        if m in ("RGB", "RGBA") and raw in ("BGR", "RGB"):
            return bytes(N.convert(px, w, 276 if raw == "BGR" else 260, b"", n * 3))
        if (m, raw) in (("RGB", "RGBA"), ("RGB", "RGBX")):
            return bytes(px)
        if (m == "RGB" and raw == "BGRX") or (m == "RGBA" and raw == "BGRA"):
            return bytes(N.convert(px, w, 31, b"", len(px)))
        if m == "1" and raw == "L":
            return bytes(px)
        return self._pass("tobytes", encoder_name, *args)

    def frombytes(self, data, decoder_name="raw", *args):
        self._own()
        self._pixels[:] = frombytes(self.mode, self.size, data, decoder_name, *args)._pixels

    def getdata(self, band=None):
        if band is not None:
            return self.getchannel(band).getdata()
        self.load()
        if self._mode in ("L", "P", "1"):
            return list(self._pixels)
        if self._mode == "I;16":
            return list(memoryview(self._pixels).cast("H"))
        return N.tuples(self._pixels, _KINDS[self._mode])

    def get_flattened_data(self, band=None):
        return tuple(self.getdata(band))

    def putdata(self, data, scale=1.0, offset=0.0):
        self._own()
        data = data if isinstance(data, (list, tuple, bytes, bytearray)) else list(data)
        n = self.width * self.height
        if len(data) > n:
            raise TypeError("too many data entries")
        k = _SIZES[self._mode]
        done = N.put_tuples(self._pixels, _KINDS[self._mode], data) if type(data) in (list, tuple) and scale == 1 and not offset else 0
        if done == len(data):
            return
        if k == 1:
            if isinstance(data, (bytes, bytearray)) and scale == 1 and not offset:
                self._pixels[:len(data)] = data
            else:
                self._pixels[:len(data)] = bytes(_clip(v * scale + offset) for v in data)
            if self._mode == "1":
                self._pixels[:] = self._pixels.translate(_BITS)
        else:
            self._pixels[:len(data) * k] = b"".join(struct.pack("<I", self._ink(v)) if k == 4 else struct.pack("<H", v) for v in data)

    def _ink(self, color):
        """A color as this image's bytes, in one number."""
        m = self._mode
        if type(color) is str or isinstance(color, str):
            color = _color(color, m)
        if m in _DRAWN:
            ink = N.ink(color, _DRAWN[m])
            if ink is not None:
                return ink
        if isinstance(color, (tuple, list)) or hasattr(color, "__len__"):
            color = tuple(int(v) for v in color)
        elif not isinstance(color, int):
            if isinstance(color, float) and m != "F":
                if _SIZES[m] != 1:
                    raise TypeError("color must be int or tuple")
                raise TypeError("color must be int or single-element tuple")
            color = int(color)
        if _SIZES[m] < 4:
            if isinstance(color, tuple):
                if m == "P" and len(color) in (3, 4):
                    return self._color_number(color)
                if len(color) != 1:
                    raise TypeError("color must be int or single-element tuple")
                color = color[0]
            return color & 65535 if m == "I;16" else (255 if color else 0) if m == "1" and color not in (0, 255) else _clip(color)
        if m == "LA":
            if isinstance(color, int):
                v, a = color & 255, color >> 24 & 255
            elif len(color) == 1:
                v, a = color[0], 255
            elif len(color) == 2:
                v, a = color
            else:
                raise TypeError("color must be int, or tuple of one or two elements")
            v, a = _clip(v), _clip(a)
            return v | v << 8 | v << 16 | a << 24
        if isinstance(color, int):
            color &= 0xFFFFFFFF
            return color | 0xFF000000 if m in _THREE else color
        if len(color) == 1:
            color = (color[0], 0, 0)
        if len(color) not in (3, 4):
            raise TypeError("color must be int, or tuple of one, three or four elements")
        r, g, b, a = (*color, 255)[:4]
        return _clip(r) | _clip(g) << 8 | _clip(b) << 16 | (_clip(a) if m == "RGBA" else 255) << 24

    def _color_number(self, color):
        """The palette entry for a color, added when it is new."""
        pal = bytearray(self._palette or b"")
        want = bytes(color[:3])
        for i in range(0, len(pal), 3):
            if pal[i:i + 3] == want:
                return i // 3
        if len(pal) < 768:
            self._palette = bytes(pal + want)
            return len(pal) // 3
        used = N.histogram(self._pixels, 1, b"")
        for i in range(255, -1, -1):
            if used[i * 4:i * 4 + 4] == b"\0\0\0\0":
                pal[i * 3:i * 3 + 3] = want
                self._palette = bytes(pal)
                return i
        raise ValueError("cannot allocate more than 256 colors")

    def _at(self, xy):
        x, y = xy
        x, y = int(x), int(y)
        w, h = self._size
        if x < 0:
            x += w
        if y < 0:
            y += h
        if not (0 <= x < w and 0 <= y < h):
            raise IndexError("image index out of range")
        return y * w + x

    def getpixel(self, xy):
        if self._head is not None:
            self.load()
        return N.pixel(self._pixels, self._size, _KINDS[self._mode], xy)

    def putpixel(self, xy, value):
        if self._head is not None or self.readonly:
            self._own()
        self.load()[xy] = value

    def _put(self, xy, value):
        """One pixel, in any of the ways to write a color."""
        i, k = self._at(xy), _SIZES[self._mode]
        self._pixels[i * k:i * k + k] = self._ink(value).to_bytes(4, "little")[:k]

    # ---- palettes and transparency ----

    def getpalette(self, rawmode="RGB"):
        self.load()
        if self._mode != "P" or self._palette is None:
            return None
        p = self._palette
        if rawmode in ("RGB", None) and not (rawmode is None and self._alphas):
            return list(p)
        if rawmode not in ("RGBA", None):
            raise ValueError("unrecognized raw mode")
        n = len(p) // 3
        a = (self._alphas or b"").ljust(n, b"\xff")
        return [v for i in range(n) for v in (*p[i * 3:i * 3 + 3], a[i])]

    def putpalette(self, data, rawmode="RGB"):
        self.load()
        if self._mode not in ("L", "P"):
            raise ValueError("illegal image mode")
        if hasattr(data, "getdata") and hasattr(data, "palette"):
            rawmode, data = data.getdata()
        data = bytes(data)
        self._mode, self._alphas = "P", None
        if rawmode == "RGBA":
            self._alphas, data = data[3::4], bytes(v for i in range(0, len(data) // 4 * 4, 4) for v in data[i:i + 3])
        elif rawmode != "RGB":
            raise ValueError("unrecognized raw mode")
        self._palette = data[:768]

    @property
    def has_transparency_data(self):
        return self.mode in ("LA", "RGBA") or "transparency" in self.info or bool(self.mode == "P" and self.im._alphas)

    def apply_transparency(self):
        if self.mode != "P" or "transparency" not in self.info:
            return
        self.load()
        self._alphas = self._see_through(self.info.pop("transparency"))

    def _see_through(self, t):
        a = bytearray((self._alphas or b"").ljust(256, b"\xff"))
        if isinstance(t, bytes):
            a[:len(t)] = t
        elif isinstance(t, int):
            a[t] = 0
        else:
            raise ValueError("Transparency for P mode should be bytes or int")
        return bytes(a)

    def _table(self, alphas=None):
        """The palette as 256 four-byte colors. Numbers beyond it are black."""
        return N.table(self._palette or b"", alphas or None)

    # ---- converting ----

    def _conv(self, how, k, table=b""):
        w, h = self._size
        return N.convert(self._pixels, w, how, table, w * h * k) if w and h else bytearray()

    def convert(self, mode=None, matrix=None, dither=None, palette=Palette.WEB, colors=256):
        self.load()
        m, t = self._mode, self.info.get("transparency")
        if not mode:
            if m != "P":
                return self.copy()
            mode = "RGBA" if self.has_transparency_data else "RGB"
        if mode == m and not matrix:
            return self.copy()
        if matrix or mode not in _SIZES or m == "I;16" or mode in ("P", "I;16"):
            if m == "1" and mode == "P" or m == "L" and mode == "P":
                out = self._new("P", self._size, N.same(self._pixels))
                out._palette = bytes(v for i in range(256) for v in (i, i, i))
                return out
            if mode == "P" and not matrix and (m == "RGB" and palette == Palette.ADAPTIVE or m == "RGBA"):
                out = self.quantize(colors)
                if m == "RGB" and isinstance(t, tuple):
                    out._mark_clear(t)
                return out
            args = {k: v for k, v in (("matrix", matrix), ("dither", dither)) if v is not None}
            return self._pass("convert", mode, palette=int(palette), colors=colors, _why=f"Converting {m} to {mode}", **args)
        if m == "HSV" or mode == "HSV":
            if m == "HSV":
                rgb = self._new("RGB", self._size, self._conv(30, 4))
                if mode != "RGB":  # a see-through color was never one of these bytes, so it just stays noted
                    rgb.info.pop("transparency", None)
                    rgb = rgb.convert(mode, dither=dither)
                    rgb.info = dict(self.info)
                return rgb
            rgb = self if m in ("RGB", "RGBA") else self._new("RGB", self._size, self.convert("RGB")._pixels)
            out = rgb._new("HSV", self._size, rgb._conv(29, 4))
            out._palette = out._alphas = None
            return out
        out = self._new(mode, self._size, None)
        out._palette = out._alphas = None
        if t is not None:
            if mode in ("LA", "RGBA") and m in ("1", "L", "RGB"):
                return self._drop_color(out, t)
            if m == "P" and mode in ("L", "RGB") and not isinstance(t, bytes):
                n = _palette_color(self, t)
                out.info["transparency"] = n if mode == "RGB" else _gray(*n)
            elif m in ("L", "RGB") and mode in ("L", "RGB"):
                out.info["transparency"] = (t,) * 3 if m == "L" else _gray(*t)
            else:
                if m == "P" and mode in ("L", "RGB"):
                    warnings.warn("Palette images with Transparency expressed in bytes should be converted to RGBA images")
                del out.info["transparency"]
        if m == "P" and (mode == "L" or mode == "LA") and self._pixels:
            if mode == "L":
                out._pixels = self._conv(12, 1, _grays(self._palette or b"", None))
            else:
                out._pixels = self._conv(2, 4, _grays(self._palette or b"", self._see_through(t) if t is not None else self._alphas or b""))
        elif m == "P":
            four = self._conv(2, 4, self._table(self._see_through(t) if t is not None and mode in ("LA", "RGBA") else self._alphas if mode in ("LA", "RGBA") else None))
            if mode in ("RGB", "RGBA"):
                out._pixels = four
                return out
            if mode == "1":
                out._pixels = N.convert(four, self.width, 27, b"", len(self._pixels)) if four else four
                return out
            mid = self._new("RGBA", self._size, four)
            mid.info.pop("transparency", None)
            out._pixels = mid.convert(mode, dither=dither)._pixels
        elif mode == "1":
            if m in ("RGB", "RGBA"):
                gray = self._conv(27 if dither == Dither.NONE else 26, 1)
            else:
                gray = self._pixels if m == "L" else self._conv(10, 1)
            if m in ("RGB", "RGBA") and dither == Dither.NONE or not gray:
                out._pixels = gray
            else:
                out._pixels = N.convert(gray, self.width, 9 if dither == Dither.NONE else 8, b"", len(gray))
        elif m in ("1", "L"):
            out._pixels = N.same(self._pixels) if mode in ("1", "L") else self._conv(0, 4)
        elif mode == "L":
            out._pixels = self._conv(10 if m == "LA" else 1, 1)
        elif mode == "RGBA":
            out._pixels = N.same(self._pixels)
        elif mode == "RGB":
            out._pixels = self._conv(3, 4)
        else:  # to LA
            out._pixels = self._conv(16 if m == "RGB" else 17, 4)
        return out

    def quantize(self, colors=256, method=None, kmeans=0, palette=None, dither=Dither.FLOYDSTEINBERG):
        self.load()
        if method is None:
            method = Quantize.FASTOCTREE if self._mode == "RGBA" else Quantize.MEDIANCUT
        if self._mode == "RGBA" and method not in (Quantize.FASTOCTREE, Quantize.LIBIMAGEQUANT):
            raise ValueError("Fast Octree (method == 2) and libimagequant (method == 3) are the only valid methods for quantizing RGBA images")
        alpha = self._mode == "RGBA"
        if palette or kmeans or self._mode not in ("L", "RGB", "RGBA") or method != (Quantize.FASTOCTREE if alpha else Quantize.MEDIANCUT) or not self.width or not self.height:
            return self._pass("quantize", colors, int(method), kmeans, palette, int(dither), _why="Reducing an image to a palette this way")
        if not 1 <= colors <= 256:
            raise ValueError("bad number of colors")
        got = N.palette(self._pixels if self._mode != "L" else self._conv(0, 4), colors, alpha)
        out = self._new("P", self._size, got[0])
        p = got[1]
        out._palette = N.convert(p, len(p) // 4, 4, b"", len(p) // 4 * 3)
        out._palette, out._alphas = bytes(out._palette), p[3::4] if alpha else None
        return out

    def _mark_clear(self, color):
        """Notes the number of `color` as the see-through one, adding it to the palette if there is room."""
        p, c = self._palette, bytes(color)
        n = next((i for i in range(len(p) // 3) if p[i * 3:i * 3 + 3] == c), len(p) // 3)
        if n > 255:
            del self.info["transparency"]
            return
        if n * 3 == len(p):
            self._palette = p + c
        self.info["transparency"] = n

    def _drop_color(self, out, t):
        """To a mode with alpha, making the color `t` see-through."""
        plain = self.copy()
        plain.info.pop("transparency", None)
        four = plain.convert(out._mode)
        out._pixels, out.info = four._pixels, four.info
        key = t if self._mode != "RGB" else struct.unpack("<I", bytes([*(v & 255 for v in t), 255]))[0]
        if self._mode == "RGB":
            alpha = bytes(0 if v == key else 255 for v in memoryview(self._pixels).cast("I"))
        else:
            lut = bytearray(b"\xff" * 256)
            if key < 256:
                lut[key] = 0
            alpha = bytes(self._pixels).translate(lut)
        out._pixels = N.convert(out._pixels, out.width, 23, alpha, len(out._pixels)) if alpha else out._pixels
        return out

    # ---- parts and combinations ----

    def crop(self, box=None):
        if box is None:
            return self.copy()
        if box[2] < box[0]:
            raise ValueError("Coordinate 'right' is less than 'left'")
        if box[3] < box[1]:
            raise ValueError("Coordinate 'lower' is less than 'upper'")
        self.load()
        x0, y0, x1, y1 = (int(round(v)) for v in box)
        w, h = abs(x1 - x0), abs(y1 - y0)
        _bomb(max(w, 1), max(h, 1))
        k = _SIZES[self._mode]
        if self.width and -1 << 30 < min(x0, y0) and max(x0, y0) < 1 << 30:
            return self._new(self._mode, (w, h), N.crop(self._pixels, self.width, self.height, x0, y0, w, h, k, 0xFF000000 if self._mode in _THREE else 0))
        return self._new(self._mode, (w, h), N.convert(bytearray(w * h * k), w, 3, b"", w * h * 4) if self._mode in _THREE and w and h else bytearray(w * h * k))

    def paste(self, im, box=None, mask=None):
        # The usual calls go straight to the work, since on a small picture the checks further down would take longer than that.
        if self._head is not None or self.readonly:
            self._own()
        x = y = 0
        w = None
        if box is not None:
            if type(box) is not tuple:
                x = None
            elif len(box) == 2:
                x, y = box
            elif len(box) == 4:
                x, y, w, h = box
                if type(x) is type(y) is type(w) is type(h) is int:
                    w -= x
                    h -= y
            else:
                x = None
        if type(x) is type(y) is int and (w is None or type(w) is int):
            mode = self._mode
            if isinstance(im, _Ours):
                how, ink, through, px = -1, 0, b"", im._buf
                mw, mh = im._size
                if w is None or w == mw and h == mh:
                    if mask is None:
                        if im._mode == mode:
                            how = 0
                    elif im is self or mask is self:
                        pass
                    elif mask is im:
                        if im._mode == "RGBA" and (mode == "RGB" or mode == "RGBA"):
                            how, through = 2, px
                        elif im._mode == mode and (mode == "L" or mode == "1"):
                            how, through = 1, px
                            if mode == "RGB":
                                ink = 0xFF000000  # the picture's alpha counts only as the mask
                    elif im._mode == mode and isinstance(mask, _Ours):
                        through = mask._buf
                        if mask._size == (mw, mh) and (mask._mode == "L" or mask._mode == "1"):
                            how = 1
                if how >= 0:
                    w, h = self._size
                    a, b = x if x > 0 else 0, y if y > 0 else 0
                    c, d = x + mw if x + mw < w else w, y + mh if y + mh < h else h
                    if c > a and d > b:
                        N.paste(self._pixels, w, a, b, px, mw, a - x, b - y, through, mw, a - x, b - y, c - a, d - b, _SIZES[mode], how, ink)
                        if how and mode == "1":
                            self._pixels[:] = self._pixels.translate(_BITS)
                    return
            elif mask is None:
                # A box in one plain color, with its far edges counted in.
                if w is not None and w > 0 and h > 0 and mode in _DRAWN:
                    if type(im) is str:
                        im = _color(im, mode)
                    if N.shape(self._pixels, self._size, _DRAWN[mode], 2, (x, y, x + w - 1, y + h - 1), im, None, 1, 0):
                        return
            elif isinstance(mask, _Ours) and mask is not self and mode != "1" and type(im) in (tuple, int, str):
                through = mask._buf
                mw, mh = mask._size
                if (w is None or w == mw and h == mh) and (mask._mode == "L" or mask._mode == "1"):
                    ink = self._ink(im)
                    w, h = self._size
                    a, b = x if x > 0 else 0, y if y > 0 else 0
                    c, d = x + mw if x + mw < w else w, y + mh if y + mh < h else h
                    if c > a and d > b:
                        N.paste(self._pixels, w, a, b, b"", 0, 0, 0, through, mw, a - x, b - y, c - a, d - b, _SIZES[mode], 5 if mode == "RGBA" or mode == "LA" else 3, ink)
                    return
        if isinstance(box, _Ours):
            if mask is not None:
                raise ValueError("If using second argument as mask, third argument must be None")
            box, mask = None, box
        im, mask = _pillow.from_pillow(im), _pillow.from_pillow(mask)
        box = (0, 0) if box is None else tuple(box)
        if len(box) == 2:
            ref = im if isinstance(im, _Ours) else mask
            if not isinstance(ref, _Ours):
                raise ValueError("cannot determine region size; use 4-item box")
            box += (box[0] + ref.width, box[1] + ref.height)
        x0, y0, x1, y1 = (int(v) for v in box)
        self._own()
        ink, src, sw, k = 0, b"", 0, _SIZES[self._mode]
        w, h = x1 - x0, y1 - y0
        if isinstance(im, _Ours):
            im.load()
            if im._mode != self._mode:
                if self._mode == "RGB" and im._mode in ("RGBA", "LA"):
                    if mask is None:
                        im = im._new("RGB", im._size, im._conv(3, 4))
                    else:
                        ink = 0xFF000000  # the picture's own alpha doesn't count
                else:
                    im = im.convert(self._mode)
            if im.size != (w, h):
                raise ValueError("images do not match")
            src, sw = im._pixels, w
        else:
            ink = self._ink(im)
        mk, mw, mode = b"", 0, 0 if sw or isinstance(im, _Ours) else 6
        if mask is not None:
            mask.load()
            if mask.size != (w, h):
                raise ValueError("images do not match")
            mk, mw = mask._pixels, w
            wide = mask._mode in ("LA", "RGBA")
            if mode == 0:
                mode = 2 if wide else 1
            else:
                mode = 4 if wide else 5 if self._mode in ("RGBA", "LA") else 3
        a, b, c, d = max(x0, 0), max(y0, 0), min(x1, self.width), min(y1, self.height)
        if c > a and d > b:
            if mask is not None and (mask._mode not in ("1", "L", "LA", "RGBA") or mode == 4 and mask._mode == "LA"):
                raise ValueError("bad transparency mask")
            shades = self._mode == "1" and mode and mode != 6
            if shades and mode > 2:  # Pillow mixes in the color as it was given, so 1 counts as 1 of 255
                v = im[0] if isinstance(im, tuple) else im
                ink = _clip(v) if isinstance(v, int) else ink
            N.paste(self._pixels, self.width, a, b, src, sw, a - x0, b - y0, mk, mw, a - x0, b - y0, c - a, d - b, k, mode, ink)
            if shades:
                self._pixels[:] = self._pixels.translate(_BITS)

    def alpha_composite(self, im, dest=(0, 0), source=(0, 0)):
        if not isinstance(source, (list, tuple)):
            raise ValueError("Source must be a list or tuple")
        if not isinstance(dest, (list, tuple)):
            raise ValueError("Destination must be a list or tuple")
        if len(source) not in (2, 4):
            raise ValueError("Source must be a sequence of length 2 or 4")
        if len(dest) != 2:
            raise ValueError("Destination must be a sequence of length 2")
        if min(source) < 0:
            raise ValueError("Source must be non-negative")
        part = tuple(source) if len(source) == 4 else (*source, *im.size)
        over = im if part == (0, 0, *im.size) else im.crop(part)
        box = (*dest, dest[0] + over.width, dest[1] + over.height)
        self.paste(alpha_composite(self if box == (0, 0, *self.size) else self.crop(box), over), box)

    def split(self):
        self.load()
        k = len(self.getbands())
        if k == 1:
            return (self.copy(),)
        out = tuple(self._new("L", self._size, px) for px in (N.split(self._pixels, k) if k > 2 else (self._conv(10, 1), self._conv(11, 1))))
        for im in out:
            im.info.pop("transparency", None)
        return out

    def getchannel(self, channel):
        self.load()
        bands = self.getbands()
        if isinstance(channel, str):
            if channel not in bands:
                raise ValueError(f'The image has no channel "{channel}"')
            channel = bands.index(channel)
        if not 0 <= channel < len(bands):
            raise ValueError("band index out of range")
        if len(bands) == 1:
            return self.copy()
        at = 3 if self._mode == "LA" and channel else channel
        out = self._new("L", self._size, self._conv((10, 14, 15, 11)[at], 1))
        out.info.pop("transparency", None)
        return out

    def putalpha(self, alpha):
        self._own()
        if self._mode == "HSV":
            raise ValueError("illegal image mode")
        if self._mode not in ("LA", "RGBA"):
            if self._mode == "RGB":
                self._mode = "RGBA"
                if self._mark:
                    self._mark[0] = _KINDS["RGBA"]  # what load() returned goes on with four values
            else:
                keep = self.info
                plain = self.copy()
                plain.info.pop("transparency", None)
                self._become(plain.convert("RGBA" if self._mode == "P" else "LA"))
                self.info = keep
        if isinstance(alpha, _Ours):
            if alpha.mode not in ("1", "L"):
                raise ValueError("illegal image mode")
            if alpha.size != self.size:
                raise ValueError("images do not match")
            a = alpha.im._pixels
        else:
            a = bytes((_clip(alpha),))
        N.set_alpha(self._pixels, a)

    def point(self, lut, mode=None):
        self.load()
        k = len(self.getbands())
        if isinstance(lut, ImagePointHandler):
            return lut.point(self)
        if self._mode == "I;16" or mode not in (None, self._mode, "1", "L"):
            return self._pass("point", lut, mode)
        if callable(lut):
            lut = [lut(i) for i in range(256)] * k
        if len(lut) != 256 * k:
            raise ValueError("wrong number of lut entries")
        try:
            t = bytes(lut)  # whole numbers from 0 to 255, as they mostly are
        except (TypeError, ValueError):
            t = bytes(_clip(round(v)) for v in lut)
        if k == 1:
            out = self._new(mode or self._mode, self._size, self._conv(12, 1, t))
            return out
        if mode not in (None, self._mode):
            raise ValueError("point operation not supported for this mode")
        t = t + SAME if k == 3 else t[:256] * 3 + t[256:] if k == 2 else t
        return self._new(self._mode, self._size, self._conv(13, 4, t))

    # ---- resizing and turning ----

    def resize(self, size, resample=None, box=None, reducing_gap=None):
        if reducing_gap is None and (box is None or type(box) is tuple and len(box) == 4) and type(size) is tuple and len(size) == 2 and type(size[0]) is type(size[1]) is int and size[0] > 0 and size[1] > 0:
            # The usual call, with nothing in it to look into.
            how = 3 if resample is None else resample
            px = self._buf
            (w, h), m = self._size, self._mode
            if box is not None:
                x0, y0, x1, y1 = box
                if how and m in _KINDS and m != "1" and m != "P" and m != "I;16" and size != self._size and 0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h and how in _FILTERS and px:
                    px = N.resize(px, w, h, *size, how, _WEIGHED.get(m, 4), box)
                    if px is not None:
                        return self._new(m, size, px)
            elif px and how in _FILTERS and m != "I;16" and size != self._size:
                if how == 0 or m == "1" or m == "P":
                    px = N.affine(px, w, h, *size, _SIZES[m], (w / size[0], 0, 0, 0, h / size[1], 0), 0, 0)
                else:
                    px = N.resize(px, w, h, *size, how, _WEIGHED.get(m, 4))
                if px is not None:
                    return self._new(m, size, px)
        resample = Resampling.BICUBIC if resample is None else resample
        if resample not in (0, 1, 2, 3, 4, 5):
            raise ValueError(f"Unknown resampling filter ({resample}). Use Image.Resampling.NEAREST (0), Image.Resampling.LANCZOS (1), Image.Resampling.BILINEAR (2), "
                             "Image.Resampling.BICUBIC (3), Image.Resampling.BOX (4) or Image.Resampling.HAMMING (5)")
        if reducing_gap is not None and reducing_gap < 1.0:
            raise ValueError("reducing_gap must be 1.0 or greater")
        self.load()
        if hasattr(size, "tolist"):
            size = size.tolist()
        dw, dh = size = tuple(size)
        if not (isinstance(dw, int) and isinstance(dh, int)):
            if isinstance(dw, float) or isinstance(dh, float):
                raise TypeError("'float' object cannot be interpreted as an integer")
            dw, dh = size = (int(dw), int(dh))
        whole = (0, 0, *self._size)
        box = whole if box is None else tuple(box)
        if size == self._size and box == whole:
            return self.copy()
        if dw <= 0 or dh <= 0:
            raise ValueError("height and width must be > 0")
        if not self._pixels:
            return self._new(self._mode, size, new(self._mode, size)._pixels)
        if len(box) != 4:
            raise ValueError("box must be a sequence of length 4")
        if box[0] < 0 or box[1] < 0:
            raise ValueError("box offset can't be negative")
        if box[2] > self.width or box[3] > self.height:
            raise ValueError("box can't exceed original image size")
        if box[2] - box[0] < 0 or box[3] - box[1] < 0:
            raise ValueError("box can't be empty")
        m = self._mode
        if resample == 0 or m in ("1", "P"):
            f = F.single  # Pillow keeps a box in 32-bit numbers
            box = tuple(f(v) for v in box)
            a, d = f(box[2] - box[0]) / dw, f(box[3] - box[1]) / dh
            px = N.affine(self._pixels, *self._size, dw, dh, _SIZES[m], (a, 0, box[0], 0, d, box[1]), 0, 0)
        elif m == "I;16":
            return self._pass("resize", size, int(resample), box, _why="Resizing 16-bit images")
        else:
            src, w, h, kind = self._pixels, *self._size, {"L": 1, "RGB": 3, "HSV": 3}.get(m, 4)
            across, down = (1, 1) if reducing_gap is None else (int((box[2] - box[0]) / dw / reducing_gap) or 1, int((box[3] - box[1]) / dh / reducing_gap) or 1)
            if across > 1 or down > 1:
                # Whole-number averaging first, with enough around the box for the filter that follows.
                more = {1: 3.0, 2: 1.0, 3: 2.0, 4: 0.5, 5: 1.0}[int(resample)] - 0.5
                x, y = more * ((box[2] - box[0]) / dw), more * ((box[3] - box[1]) / dh)
                x0, y0, x1, y1 = max(0, int(box[0] - x)), max(0, int(box[1] - y)), min(w, math.ceil(box[2] + x)), min(h, math.ceil(box[3] + y))
                if kind == 4:
                    src, kind = self._conv(18, 4), 36
                src = N.reduce(src, w, _SIZES[m], x0, y0, x1 - x0, y1 - y0, across, down, m in _THREE)
                w, h = (x1 - x0 - 1) // across + 1, (y1 - y0 - 1) // down + 1
                # The last block may be smaller than the rest, so the box can end a rounding error past it.
                box = ((box[0] - x0) / across, (box[1] - y0) / down, min((box[2] - x0) / across, w), min((box[3] - y0) / down, h))
            px = N.resize(src, w, h, dw, dh, int(resample), kind, tuple(float(v) for v in box))
        if px is None:
            raise ValueError("cannot resize this image")
        return self._new(m, size, px)

    def reduce(self, factor, box=None):
        fx, fy = factor if isinstance(factor, (list, tuple)) else (factor, factor)
        if (fx, fy) == (1, 1):
            return self.crop(box)
        self.load()
        x0, y0, x1, y1 = (0, 0, *self._size) if box is None else box
        if fx < 1 or fy < 1:
            raise ValueError("scale must be > 0")
        if x0 < 0 or y0 < 0:
            raise ValueError("box offset can't be negative")
        if x1 > self.width or y1 > self.height:
            raise ValueError("box can't exceed original image size")
        if x1 <= x0 or y1 <= y0:
            raise ValueError("box can't be empty")
        m = self._mode
        if m in ("1", "P", "I;16"):
            raise ValueError("image has wrong mode")
        px = N.reduce(self._pixels if m in ("L", *_THREE) else self._conv(18, 4), self.width, _SIZES[m], x0, y0, x1 - x0, y1 - y0, fx, fy, m in _THREE)
        w, h = (x1 - x0 - 1) // fx + 1, (y1 - y0 - 1) // fy + 1
        return self._new(m, (w, h), px if m in ("L", *_THREE) else N.convert(px, w, 19, b"", len(px)))

    def thumbnail(self, size, resample=Resampling.BICUBIC, reducing_gap=2.0):
        x, y = tuple(math.floor(v) for v in size)
        if x >= self.width and y >= self.height:
            return
        aspect = self.width / self.height

        def near(v, key):
            return max(min(math.floor(v), math.ceil(v), key=key), 1)

        if x / y >= aspect:
            x = near(y * aspect, lambda n: abs(aspect - n / y))
        else:
            y = near(x / aspect, lambda n: 0 if n == 0 else abs(aspect - x / n))
        box = None
        if reducing_gap is not None:
            got = self.draft(None, (int(size[0] * reducing_gap), int(size[1] * reducing_gap)))
            box = got and got[1]
        if (x, y) != self.size:
            self._become(self.resize((x, y), resample, box, reducing_gap))
        else:
            self._own()

    def filter(self, filter):
        from . import ImageFilter
        self.load()
        if callable(filter):
            filter = filter()
        if not hasattr(filter, "filter"):
            raise TypeError("filter argument should be ImageFilter.Filter instance or class")
        if not hasattr(filter, "_run") or self._mode == "I;16":
            return self._pass("filter", filter)
        if self._mode == "P":
            raise ValueError("cannot filter palette images")
        if self._mode == "1" and not isinstance(filter, ImageFilter.Kernel):
            raise ValueError("image has wrong mode")
        if not self.width or not self.height:
            return self.copy()
        px = filter._run(self)
        if px is None:
            raise ValueError("bad filter setting")
        return self._new(self._mode, self._size, px)

    def transpose(self, method):
        self.load()
        if method not in (0, 1, 2, 3, 4, 5, 6):
            raise ValueError("No such transpose operation")
        w, h = self._size
        size = (h, w) if method in (2, 4, 5, 6) else (w, h)
        return self._new(self._mode, size, N.turn(self._pixels, w, h, _SIZES[self._mode], int(method)) if w and h else bytearray())

    def rotate(self, angle, resample=Resampling.NEAREST, expand=False, center=None, translate=None, fillcolor=None):
        angle %= 360.0
        if not (center or translate):
            if angle == 0:
                return self.copy()
            if angle == 180:
                return self.transpose(3)
            if angle in (90, 270) and (expand or self.width == self.height):
                return self.transpose(2 if angle == 90 else 4)
        w, h = self.size
        tx, ty = translate or (0, 0)
        cx, cy = center or (w / 2, h / 2)
        r = -math.radians(angle)
        a, b, d, e = round(math.cos(r), 15), round(math.sin(r), 15), round(-math.sin(r), 15), round(math.cos(r), 15)
        c, f = a * (-cx - tx) + b * (-cy - ty) + cx, d * (-cx - tx) + e * (-cy - ty) + cy
        if expand:
            xs = [a * x + b * y + c for x, y in ((0, 0), (w, 0), (w, h), (0, h))]
            ys = [d * x + e * y + f for x, y in ((0, 0), (w, 0), (w, h), (0, h))]
            nw, nh = math.ceil(max(xs)) - math.floor(min(xs)), math.ceil(max(ys)) - math.floor(min(ys))
            x, y = -(nw - w) / 2.0, -(nh - h) / 2.0
            c, f = a * x + b * y + c, d * x + e * y + f
            w, h = nw, nh
        return self.transform((w, h), Transform.AFFINE, (a, b, c, d, e, f), resample, fillcolor=fillcolor)

    def transform(self, size, method, data=None, resample=Resampling.NEAREST, fill=1, fillcolor=None):
        self.load()
        if method not in (0, 1) or self._mode == "I;16":
            return self._pass("transform", size, method if not isinstance(method, IntEnum) else int(method), data, int(resample), fill, fillcolor)
        if data is None:
            raise ValueError("missing method data")
        if resample not in (0, 2, 3):
            raise ValueError(f"Resampling filter {resample} cannot be used. Use Image.Resampling.NEAREST (0), Image.Resampling.BILINEAR (2) or Image.Resampling.BICUBIC (3)")
        w, h = size
        if method == 1:
            x0, y0, x1, y1 = data
            data = ((x1 - x0) / w, 0, x0, 0, (y1 - y0) / h, y0)
        m = self._mode
        soft = resample != 0 and m not in ("1", "P")
        ink = 0 if fillcolor is None else self._ink(fillcolor)
        if m in _THREE:
            ink |= 0xFF000000
        px = self._pixels
        if soft and m in ("RGBA", "LA"):
            px = self._conv(18, 4)
        px = N.affine(px, *self._size, w, h, _SIZES[m], tuple(float(v) for v in data[:6]), int(resample) if soft else 0, ink, m in _THREE) if px else bytearray(w * h * _SIZES[m])
        out = self._new(m, (w, h), px)
        if soft and m in ("RGBA", "LA"):
            out._pixels = out._conv(19, 4)
        return out

    # ---- counting ----

    def histogram(self, mask=None, extrema=None):
        px, m = self._buf, self._mode
        if m == "I;16":
            return self._pass("histogram", mask, extrema)
        if mask is not None:
            if mask.size != self.size:
                raise ValueError("images do not match")
            if mask.mode not in ("1", "L"):
                raise ValueError("bad transparency mask")
            mask = mask.im._pixels
        k = _SIZES[m]
        return N.counts(px, k, mask or b"", *((1, 1) if k == 1 else (3, 7) if m in _THREE else (4, 9) if m == "LA" else (4, 15)))

    def entropy(self, mask=None, extrema=None):
        c = self.histogram(mask)
        n = sum(c)
        return -sum(v / n * math.log2(v / n) for v in c if v)

    def getextrema(self):
        px, m = self._buf, self._mode
        if m == "I;16":
            v = memoryview(self.tobytes()).cast("H")
            return min(v), max(v)
        return N.extrema(px, _SIZES[m], 1 if _SIZES[m] == 1 else 9 if m == "LA" else 7 if m in _THREE else 15)

    def getbbox(self, *, alpha_only=True):
        px, m = self._buf, self._mode
        if m == "I;16":
            return self._pass("getbbox")
        return N.bbox(px, self._size[0], _SIZES[m], _SEEN[m] if alpha_only or m not in ("LA", "RGBA") else 0xFFFFFFFF) if px else None

    def getcolors(self, maxcolors=256):
        from collections import Counter
        self.load()
        if _SIZES[self._mode] == 1:
            out = [(n, i) for i, n in enumerate(self.histogram()) if n]
            return out if len(out) <= maxcolors else None
        if self._mode == "I;16":
            c = Counter(self.getdata())
            return [(n, v) for v, n in c.items()] if len(c) <= maxcolors else None
        if not self._pixels:
            return [] if maxcolors >= 0 else None
        got = N.colors(self._pixels, max(maxcolors, 0), _SEED)
        if got is None:
            return None
        return list(zip(memoryview(got).cast("I")[1::2].tolist(), N.tuples(got, _KINDS[self._mode])[::2]))

    # ---- files ----

    def getexif(self):
        if self._exif is None:
            self._exif = Exif()
        self._exif.load(self.info.get("exif") or b"")
        return self._exif

    def save(self, fp, format=None, **params):
        name, own = "", False
        if isinstance(fp, (str, bytes, os.PathLike)):
            name, own = os.fspath(fp), True
        elif fp == sys.stdout and isinstance(sys.stdout, io.TextIOWrapper):
            fp = sys.stdout.buffer
        if not name and isinstance(getattr(fp, "name", None), (str, bytes, os.PathLike)):
            name = os.fspath(fp.name)
        if not format:
            format = F.format_for(name) if name else None
            if not format:
                ext = os.path.splitext(os.fsdecode(name))[1].lower()
                if _pillow.find():
                    P = _pillow.module("Image")
                    P.init()
                    format = P.EXTENSION.get(ext)
                if not format:
                    if ext in _OTHER_NAMES and not _pillow.find():
                        raise NeedsPillow(f"Saving {ext} files")
                    raise ValueError(f"unknown file extension: {ext}")
        self.load()
        fmt, write, body = format.upper(), None, None
        more = params.pop("save_all", None)
        more = bool(more and (params.get("append_images") or getattr(self, "n_frames", 1) > 1)) or bool(more is None and params.get("append_images"))
        try:
            write = F.SAVE.get(fmt)
            if write is None or more and fmt != "GIF":
                raise NeedsPillow("Saving several frames" if write else f"Saving {fmt} files")
            body = write(self, {**params, "save_all": True} if more else params)
        except NeedsPillow:
            if not _pillow.find():
                if write is None and fmt not in _KNOWN:
                    raise KeyError(fmt) from None
                raise
            im = _pillow.to_pillow(self)
            if fmt == "TIFF" and hasattr(self, "tag_v2"):  # as Pillow, which keeps the resolution of a file that was opened
                for k, n in ((282, "x_resolution"), (283, "y_resolution"), (296, "resolution_unit")):
                    if k in self.tag_v2:
                        params.setdefault(n, self.tag_v2[k])
            params = {k: _pillow.to_pillow(v) for k, v in params.items()}
            if isinstance(params.get("exif"), Exif):
                params["exif"] = params["exif"].tobytes()
            if more:
                params["save_all"] = True
            return im.save(fp, format, **params)
        if own:
            with builtins.open(name, "wb") as f:
                for part in body if type(body) is tuple else (body,):
                    f.write(part)
        else:
            for part in body if type(body) is tuple else (body,):
                fp.write(part)
            if hasattr(fp, "flush"):
                fp.flush()

    def _dump(self, file=None, format=None, **options):
        import tempfile
        fd, path = tempfile.mkstemp("." + (format or "PNG").lower() if file is None else "")
        os.close(fd)
        self.save(file or path, format or "PNG", **options)
        return file or path


#: Formats whose names are right, so that asking for one is not a mistake but something Pillow adds.
_KNOWN = {"TIFF", "ICO", "ICNS", "PDF", "PPM", "TGA", "AVIF", "JPEG2000", "EPS", "DDS", "PCX", "SGI", "XBM", "IM", "MSP", "PALM", "DIB", "MPO", "QOI"}


_OTHER_NAMES = {".tif", ".tiff", ".ico", ".icns", ".pdf", ".ppm", ".pgm", ".tga", ".avif", ".jp2", ".eps", ".mpo", ".qoi", ".pcx", ".dds"}


@functools.lru_cache(64)
def _grays(palette, alphas):
    """What a palette's 256 colors are in gray; with `alphas`, as LA keeps them."""
    return bytes(N.convert(N.table(palette, alphas or None), 256, 1 if alphas is None else 17, b"", 256 if alphas is None else 1024))


def _clip(v):
    v = int(v)
    return 0 if v < 0 else 255 if v > 255 else v


def _gray(r, g, b):
    return (r * 19595 + g * 38470 + b * 7471 + 0x8000) >> 16


def _palette_color(im, i):
    return tuple(bytes(im._palette or b"").ljust(768, b"\0")[i * 3:i * 3 + 3])


def _bomb(w, h, error_only=False):
    if MAX_IMAGE_PIXELS is None:
        return
    n = max(1, w) * max(1, h)
    if n > 2 * MAX_IMAGE_PIXELS:
        raise DecompressionBombError(f"Image size ({n} pixels) exceeds limit of {2 * MAX_IMAGE_PIXELS} pixels, could be decompression bomb DOS attack.")
    if n > MAX_IMAGE_PIXELS:
        warnings.warn(f"Image size ({n} pixels) exceeds limit of {MAX_IMAGE_PIXELS} pixels, could be decompression bomb DOS attack.", DecompressionBombWarning, stacklevel=3)


class ImageFile(Image):
    """An image from a file. Its pixels are read when first needed."""

    def __init__(self, head=None, filename="", file=None):
        super().__init__()
        self._file = file
        self._head, self.filename, self._frame, self._reading = head, filename, 0, threading.Lock()
        if head:
            self._mode, self._size, self.info, self.format = head.mode, head.size, head.info, head.format
            self._reel = head.extra.get("reel")
            for k in ("quantization", "layer", "layers", "tag_v2"):
                if k in head.extra:
                    setattr(self, k, head.extra[k])

    _reel = None

    @property
    def n_frames(self):
        return self._reel.frames if self._reel else 1

    @property
    def is_animated(self):
        return self.n_frames > 1

    @property
    def text(self):
        if self.format != "PNG":
            raise AttributeError("text")
        self.load()
        return self._text

    @property
    def _buf(self):
        self.load()
        return self._pixels

    def load(self):
        if self._head is not None:
            with self._reading:  # threads that come to a new picture together wait for the one that reads it
                h = self._head
                if h is not None:
                    try:
                        if self._reel:
                            with self._reel.lock:
                                mode, px = h.mode, self._reel.start()
                        else:
                            mode, px = h.load()
                    except F.Broken as e:
                        raise OSError(str(e)) from None
                    self._mode, self._pixels = mode, px
                    if type(px) is memoryview:  # the file's own bytes, or Pillow's: copied before they are changed
                        self.readonly, self._lent = 1, True
                    if mode == "P":
                        self._palette = h.extra.get("palette") or b""
                    self._size = h.extra.get("size", self._size)
                    self._text = h.extra.get("text", {})
                    self._head = self._file = None  # last, since it says that the rest is there
        return Image.load(self)

    def draft(self, mode, size):
        """For a JPEG not read yet: takes a half, a quarter or an eighth of its size while decoding, but never less than `size`."""
        h, (w, t) = self._head, self._size
        if h is None or h.format != "JPEG" or h.extra["shrink"] != 1 or getattr(self, "_drafted", False):
            return None
        self._drafted = True
        if size:
            k = min(w // size[0], t // size[1])
            h.extra["shrink"] = k = next((v for v in (8, 4, 2) if k >= v), 1)
            h.size = h.extra["size"] = self._size = ((w + k - 1) // k, (t + k - 1) // k)
        return self._mode, (0, 0, w / h.extra["shrink"], t / h.extra["shrink"])

    @property
    def fp(self):
        """The file, while the pixels are still to be read from it."""
        return self._file and self._file.f

    def close(self):
        """Lets go of a file that the pixels weren't read from. They can't be after this."""
        if self._file is not None:
            self._file.close()

    def verify(self):
        """Checks that the file is whole. The image must be opened again afterwards, as with Pillow."""
        h = self._head
        if h is not None:
            try:
                if not (h.end and self._file and self._file.ends_in(h.end)):
                    (h.check or h.load)()
            except F.Broken as e:
                raise OSError(str(e)) from None

    def seek(self, frame):
        if frame == self._frame:
            return
        if not 0 <= frame < self.n_frames:
            raise EOFError("attempt to seek outside sequence")
        self.load()
        reel = self._reel
        with reel.lock:
            # As in Pillow, a frame is drawn onto the one before it, with anything the program has changed there.
            try:
                if frame <= reel.frame or self._size != reel.size or self._mode not in ("RGB", "RGBA"):
                    self._pixels = reel.start(self._pixels)
                    self._mode, self._size = reel.mode, reel.size
                    self._palette = self._alphas = None
                reel.go(frame, self._pixels, self._mode == "RGB")
            except F.Broken as e:
                raise OSError(str(e)) from None
            finally:
                self._frame = reel.frame
                reel.tell(self._frame, self.info)

    def tell(self):
        return self._frame

    def __reduce_ex__(self, protocol):
        return _restore, (Image.__getstate__(self),)

    def __getstate__(self):
        return Image.__getstate__(self)


class _Theirs(ImageFile):
    """An image in a format that Pillow reads. Its pixels come over when they are first needed."""

    def __init__(self, im, filename, file):
        info, more = dict(im.info), {}

        def load():
            try:
                im.load()
            except SyntaxError as e:
                raise F.Broken(str(e)) from None
            file.close()  # not after an error: a second try meets the same one
            info.update(im.info)
            more["palette"], more["size"] = _pillow.palette(im), im.size
            return im.mode, _pillow.pixels(im, True)
        head = F.Header(im.format, im.mode, im.size, info, load)
        head.extra, head.check = more, im.verify
        super().__init__(head, filename, file)
        for k in ("tag", "tag_v2"):
            if hasattr(im, k):
                setattr(self, k, getattr(im, k))

    def draft(self, mode, size):
        return None


def _restore(state):
    im = Image()
    im.__setstate__(state)
    return im


class ImagePointHandler:
    def point(self, im):
        raise NotImplementedError


class ImageTransformHandler:
    def transform(self, size, image, **options):
        raise NotImplementedError


def _passed(name):
    def method(self, *a, **k):
        return self._pass(name, *a, **k)
    method.__name__ = method.__qualname__ = name
    return method


# One by one rather than with __getattr__, which would slow down every look at an image's attributes.
for _n in ("effect_spread", "getprojection", "remap_palette", "toqimage", "toqpixmap", "getxmp", "tobitmap", "show"):
    setattr(Image, _n, _passed(_n))


# ---- making images ----

def _check(size):
    if not isinstance(size, (list, tuple)):
        raise ValueError("Size must be a list or tuple")
    if len(size) != 2:
        raise ValueError("Size must be a sequence of length 2")
    if size[0] < 0 or size[1] < 0:
        raise ValueError("Width and height must be >= 0")


def new(mode, size, color=0):
    if type(size) is tuple and len(size) == 2 and type(size[0]) is type(size[1]) is int and size[0] >= 0 and size[1] >= 0 and mode in _SIZES:
        w, h = size
    else:
        _check(size)
        if mode not in _SIZES:
            return _pillow.module("Image", f"Mode {mode}").new(mode, size, color)
        w, h = (int(v) if v == int(v) and not isinstance(v, float) else _whole(v) for v in size)
    im = Image()
    im._mode, im._size = mode, (w, h)
    if mode == "P":
        im._palette = b""  # black, until the program sets one
    k, ink = _SIZES[mode], im._ink(0 if color is None else color)
    n = w * h
    if not ink:
        im._pixels = bytearray(n * k)
    elif k == 1:
        im._pixels = bytearray(bytes([ink])) * n
    else:
        im._pixels = N.fill(n, k, ink)
    return im


def _whole(v):
    raise TypeError(f"'{type(v).__name__}' object cannot be interpreted as an integer")


def frombytes(mode, size, data, decoder_name="raw", *args):
    _check(size)
    if len(args) == 1 and isinstance(args[0], tuple):
        args = args[0]
    raw, stride, step = (*args, *(mode, 0, 1)[len(args):])[:3]
    w, h = size
    if mode not in _SIZES or decoder_name != "raw":
        return _pillow.call("Image", "frombytes", mode, size, data, decoder_name, *args)
    im = Image()
    im._mode, im._size = mode, (w, h)
    if mode == "P":
        im._palette = b""
    if not w or not h:
        return im
    m = memoryview(data)
    data = m.cast("B") if m.c_contiguous else memoryview(m.tobytes())
    row = (w + 7) // 8 if raw == "1" else w * {"BGR": 3, "RGB": 3, "HSV": 3, "BGRX": 4, "RGBX": 4, "BGRA": 4, "RGBA": 4, "L": 1, "P": 1, "LA": 2, "I;16": 2, "XRGB": 4, "ARGB": 4}.get(raw, 0)
    if not row:
        return _pillow.call("Image", "frombytes", mode, size, bytes(data), "raw", *args)
    stride = stride or row
    if len(data) < stride * (h - 1) + row:
        raise ValueError("not enough image data")
    if stride != row:
        data = b"".join(data[y * stride:y * stride + row] for y in range(h))
    elif len(data) > row * h:
        if len(data) >= stride * h + 1 and not args:
            raise ValueError("cannot decode image data")
        data = data[:row * h]
    if step == -1:
        data = b"".join(memoryview(data)[y * row:(y + 1) * row] for y in range(h - 1, -1, -1))
    n = w * h * 4
    if raw == "1":
        px = N.convert(data, w, 25, b"", w * h)
    elif raw in ("L", "P", "I;16"):
        px = bytearray(data)
    elif raw == "LA":
        px = N.convert(data, w, 7, b"", n)
    elif raw in ("RGB", "BGR", "HSV"):
        px = N.convert(data, w, 33 if raw == "BGR" else 5, b"", n)
    elif raw in ("BGRX", "BGRA"):
        px = N.convert(data, w, 32 if mode == "RGB" else 31, b"", n)
    elif raw in ("RGBA", "RGBX") and mode == "RGB":
        px = N.convert(data, w, 3, b"", n)
    else:
        px = bytearray(data)
        if raw in ("XRGB", "ARGB"):
            px[0::4], px[1::4], px[2::4], px[3::4] = px[1::4], px[2::4], px[3::4], px[0::4]
        if mode == "RGB":
            px = N.convert(px, w, 3, b"", n)
    fits = {"1": ("1",), "L": ("L",), "P": ("P", "L"), "I;16": ("I;16",), "LA": ("LA",), "RGB": ("RGB", "BGR", "BGRX", "RGBX", "XRGB", "BGRA", "RGBA"), "RGBA": ("RGBA", "BGRA", "RGB", "BGR", "ARGB"), "HSV": ("HSV",)}
    if raw not in fits[mode]:
        if mode == "1" and raw == "L":
            px = px.translate(b"\0" + b"\xff" * 255)
        else:
            raise ValueError(f"unknown raw mode for given image mode: {raw} for {mode}")
    im._pixels = px
    return im


#: Modes whose pixels lie in memory as a program's own bytes do, so that they can be used where they are.
_SHARED = ("L", "P", "RGBA", "I;16")


def frombuffer(mode, size, data, decoder_name="raw", *args):
    """An image on the program's own bytes, where the mode allows it: it shows what the program changes there later. Changing the image
    gives it a copy first. Other modes and layouts are copied at once."""
    if len(args) == 1 and isinstance(args[0], tuple):
        args = args[0]
    args = args or (mode, 0, 1)
    if mode in _SHARED and decoder_name == "raw" and args in ((mode,), (mode, 0), (mode, 0, 1)):
        _check(size)
        w, h = size
        m = memoryview(data)
        if w and h and m.c_contiguous:
            n = w * h * _SIZES[mode]
            m = m.cast("B").toreadonly()
            if len(m) < n:
                raise ValueError("buffer is not large enough")
            im = Image()
            im._mode, im._size, im._pixels, im.readonly = mode, (w, h), m if len(m) == n else m[:n], 1
            if mode == "P":
                im._palette = b""
            return im
    return frombytes(mode, size, data, decoder_name, *args)


_ARRAYS = {(1, 1, "|b1"): "1", (1, 1, "|u1"): "L", (1, 1, "<u2"): "I;16", (2, "|u1"): "LA", (3, "|u1"): "RGB", (4, "|u1"): "RGBA"}


def fromarray(obj, mode=None):
    a = obj.__array_interface__
    shape, kind = tuple(a["shape"]), a["typestr"]
    if len(shape) > 3 or not shape:
        raise ValueError(f"Too many dimensions: {len(shape)} > 3.")
    found = _ARRAYS.get((1, 1, kind) if len(shape) < 3 else (shape[2], kind))
    if found is None:
        if len(shape) < 3 and kind[1:] in ("i2", "i4", "f4", "f8", "i1", "u4") or mode:
            return _pillow.call("Image", "fromarray", obj, mode)
        raise TypeError(f"Cannot handle this data type: {(1, 1) + shape[2:]}, {kind}")
    size = (1, shape[0]) if len(shape) == 1 else (shape[1], shape[0])
    try:
        data = memoryview(obj)
    except TypeError:
        data = obj.tobytes() if hasattr(obj, "tobytes") else a["data"]
    if found == "1":
        im = frombytes("L", size, data)
        im._pixels = im._pixels.translate(b"\0" + b"\xff" * 255)
        im._mode = "1"
    else:
        im = frombuffer(found, size, data)
    if mode and mode != found:
        if (found, mode) not in (("L", "P"), ("RGBA", "RGBX")):
            return _pillow.call("Image", "fromarray", obj, mode)
        im.putpalette(b"")
    return im


def open(fp, mode="r", formats=None):
    if mode != "r":
        raise ValueError(f"bad mode {mode!r}")
    if isinstance(fp, io.StringIO):
        raise ValueError("StringIO cannot be used to open an image. Binary data must be used instead.")
    if formats is not None and not isinstance(formats, (list, tuple)):
        raise TypeError("formats must be a list or tuple")
    name = ""
    if isinstance(fp, (str, bytes, os.PathLike)):
        name = os.fspath(fp)
        f = builtins.open(name, "rb", 0)
        if f.seekable():
            file = F.Source(f, True)
        else:
            with f:
                file = F.Source(f.read())
    else:
        try:
            fp.seek(0)
        except (AttributeError, io.UnsupportedOperation):
            file = F.Source(bytes(fp.read()))
        else:  # the bytes behind a BytesIO are shared, not copied, so there is nothing to gain by waiting
            file = F.Source(fp.getvalue() if type(fp) is io.BytesIO else fp)
        n = getattr(fp, "name", "")
        name = n if isinstance(n, (str, bytes)) else ""
    try:
        im = _open(fp, name, file, formats)
        if type(im) is ImageFile:
            _bomb(*im._size)
        return im
    except BaseException:
        file.close()
        raise


_PLUGINS = {b"II*\0": "Tiff", b"MM\0*": "Tiff", b"\x89PNG\r\n\x1a\n": "Png", b"\0\0\1\0": "Ico", b"BM": "Bmp", b"RIFF": "WebP"}


def _open(fp, name, file, formats):
    head, why = file.header()
    if head and formats is not None and head.format not in [f.upper() for f in formats]:
        head = None
    if head is None:
        if _pillow.find():
            P = _pillow.module("Image")
            # The limit a program has set here, and the errors and warnings it looks for, hold for Pillow's readers too.
            if P.MAX_IMAGE_PIXELS is not MAX_IMAGE_PIXELS or P.DecompressionBombError is not DecompressionBombError:
                P.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
                P.DecompressionBombWarning, P.DecompressionBombError = DecompressionBombWarning, DecompressionBombError
            try:
                known = None if formats is not None else next((v for k, v in _PLUGINS.items() if file.data.startswith(k)), None)
                if known:  # only the reader it takes, as Pillow does when it has a name to go by
                    _pillow.module(known + "ImagePlugin")
                    try:
                        im = P.open(file.again(), formats=(known.upper(),))
                    except P.UnidentifiedImageError:
                        known = None
                if not known:
                    im = P.open(file.again(), formats=formats)
                _ = im.size
            except P.UnidentifiedImageError:
                raise UnidentifiedImageError(f"cannot identify image file {name or fp!r}") from None
            try:
                # A TIFF file whose first picture is also its last says so; asking Pillow would have it look for more.
                if im.mode not in _SIZES or getattr(im, "_TiffImageFile__next", 1) != 0 and getattr(im, "n_frames", 1) > 1:
                    return im
            except Exception:  # damage further on, which Pillow meets only when it gets there
                return im
            return _Theirs(im, name, file)
        data = file.all()
        kind = F.name_of(data) or ("animated or unusual" if why is None and data[:3] in (b"\x89PN", b"\xff\xd8\xff", b"RIF", b"BM") else None)
        more = f": {kind} files aren't covered by bloodpill. To add them, run: pip install pillow" if kind else f": {why}" if why else ""
        raise UnidentifiedImageError(f"cannot identify image file {name or fp!r}{more}")
    return ImageFile(head, name, file)


# ---- two images into one ----

def alpha_composite(im1, im2):
    a, b = im1.im, im2.im
    if a._mode != "RGBA" or b._mode != "RGBA":
        if a._mode == b._mode == "LA":
            return a._new("LA", a._size, N.pair(a._pixels, b._pixels, -1, 0.0))
        raise ValueError("image has wrong mode")
    if a._size != b._size:
        raise ValueError("images do not match")
    return a._new("RGBA", a._size, N.pair(a._pixels, b._pixels, -1, 0.0))


def _shared_part(a, b):
    """The part that two images both have, when one is larger."""
    if a._size == b._size:
        return a, b
    box = (0, 0, min(a.width, b.width), min(a.height, b.height))
    return a.crop(box), b.crop(box)


def _both(a, b, how, t=0.0):
    a, b = _shared_part(a.im, b.im) if how else (a.im, b.im)
    if a._mode != b._mode:
        raise ValueError("images do not match")
    if a._size != b._size:
        raise ValueError("images do not match")
    if a._mode == "I;16" or a._mode in ("P", "1") and not how:
        raise ValueError("image has wrong mode")
    return a._new(a._mode, a._size, N.pair(a._pixels, b._pixels, how, t, a._mode in _THREE))


def _rarer(a, b, how, scale=1.0, more=0.0, only=None):
    """The combinations of ImageChops that bp_rarer has."""
    a, b = _shared_part(a.im, b.im)
    m = a._mode
    if m != b._mode:
        raise ValueError("images do not match")
    if m == "I;16" or only and m != only:
        raise ValueError("image has wrong mode")
    if not scale:
        raise ValueError("scale must not be 0")
    return a._new(m, a._size, N.rarer(a._pixels, b._pixels, how, scale, more, m in _THREE))


def blend(im1, im2, alpha):
    return _both(im1, im2, 0, alpha)


def composite(image1, image2, mask):
    a, b, m = image1, image2, mask
    if all(isinstance(v, _Ours) for v in (a, b, m)) and a.size == b.size == m.size and a.im._mode == b.im._mode and m.im._mode in ("1", "L") and _SIZES[a._mode] != 2:
        return b._new(b._mode, b._size, N.mask(a._pixels, b._pixels, m._pixels, _SIZES[b._mode]))
    out = image2.copy()
    out.paste(image1, None, mask)
    return out


def merge(mode, bands):
    if mode not in _SIZES:
        return _pillow.call("Image", "merge", mode, bands)
    if getmodebands(mode) != len(bands) or "*" in mode:
        raise ValueError("wrong number of bands")
    for b in bands:
        if b.mode != ("1" if mode == "1" else "L"):
            raise ValueError("mode mismatch")
        if b.size != bands[0].size:
            raise ValueError("size mismatch")
    if len(bands) == 1:
        return bands[0].copy()
    px = [b.im._pixels for b in bands]
    if len(px) == 2:
        px = [px[0], px[0], px[0], px[1]]
    im = Image()
    im._mode, im._size = mode, bands[0].size
    if im.width and im.height:
        im._pixels = N.merge(*px, *([b""] if len(px) == 3 else []))
    im.info = bands[0].info.copy()
    return im


def eval(image, *args):
    return image.point(args[0])


def linear_gradient(mode):
    im = new("L", (256, 256))
    im._pixels = bytearray(b"".join(bytes([y]) * 256 for y in range(256)))
    return im.convert(mode)


#: Pillow's tables of formats, for code that looks into them.
EXTENSION, MIME, ID = dict(F.EXTENSION), dict(F.MIME), list(F.MIME)
OPEN = {k: (ImageFile, None) for k in ID}
SAVE = {k: v for k, v in F.SAVE.items() if k in ("PNG", "JPEG", "GIF", "BMP")}


def init():
    return True


def preinit():
    return None


def registered_extensions():
    out = dict(F.EXTENSION)
    if _pillow.find():
        out = {**_pillow.module("Image").registered_extensions(), **out}
    return out


def __getattr__(name):
    if name in ("ExifTags", "ImageOps", "ImageColor", "ImageChops"):
        import importlib
        return importlib.import_module(f"{__package__}.{name}")
    if name in ("radial_gradient", "effect_noise", "effect_mandelbrot", "fromqimage", "fromqpixmap", "fromarrow", "register_open", "register_save", "register_extension", "register_extensions",
                "register_mime", "register_decoder", "register_encoder"):
        return lambda *a, **k: _pillow.call("Image", name, *a, **k)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# ---- EXIF ----

_TYPES = {1: "B", 3: "H", 4: "I", 6: "b", 8: "h", 9: "i", 11: "f", 12: "d", 13: "I"}
_POINTERS = (0x8769, 0x8825, 0xA005)


class Exif(MutableMapping):
    """The camera data in a file, by tag number."""

    def __init__(self):
        self._data, self._ifds, self._raw, self._loaded, self.endian, self._next = {}, {}, b"", None, "<", 0

    def load(self, data):
        if data == self._loaded:
            return
        self._loaded, self._data, self._ifds = data, {}, {}
        while data[:6] == b"Exif\0\0":
            data = data[6:]
        self._raw = bytes(data)
        if len(data) < 8:
            return
        self.endian = "<" if data[:2] == b"II" else ">"
        self._data, self._next = self._directory(struct.unpack_from(self.endian + "I", data, 4)[0])

    def _directory(self, at):
        d, e, out = self._raw, self.endian, {}
        left = 2 * len(d)  # values that all point at the same bytes could otherwise add up to far more than the file
        try:
            n = struct.unpack_from(e + "H", d, at)[0]
            for i in range(n):
                tag, kind, count = struct.unpack_from(e + "HHI", d, at + 2 + i * 12)
                unit = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}.get(kind)
                if not unit or count > len(d):
                    continue
                p = at + 10 + i * 12
                if unit * count > 4:
                    p = struct.unpack_from(e + "I", d, p)[0]
                size = unit * count
                if p + size > len(d) or size > left:  # before the bytes are copied, since copying them is the cost
                    continue
                left -= size
                raw = d[p:p + size]
                if kind == 2:
                    v = (raw[:-1] if raw.endswith(b"\0") else raw).decode("latin-1", "replace")
                elif kind == 7 or kind == 1 and count > 1:
                    v = raw
                elif kind in (5, 10):
                    q = struct.unpack(f"{e}{count * 2}{'I' if kind == 5 else 'i'}", raw)
                    v = tuple(_Ratio(a, b) for a, b in zip(q[::2], q[1::2]))
                else:
                    v = struct.unpack(f"{e}{count}{_TYPES[kind]}", raw)
                out[tag] = v[0] if isinstance(v, tuple) and len(v) == 1 else v
            return out, struct.unpack_from(e + "I", d, at + 2 + n * 12)[0]
        except struct.error:
            return out, 0

    def get_ifd(self, tag):
        if tag not in self._ifds:
            at = self._next if tag == 1 else self._data.get(tag) if tag != 0xA005 else self.get_ifd(0x8769).get(tag)
            if isinstance(at, dict):
                return at
            self._ifds[tag] = self._directory(at)[0] if isinstance(at, int) and at else {}
        return self._ifds[tag]

    def tobytes(self, offset=8):
        body = {**self._data}
        for t in (0x8769, 0x8825):
            if self._ifds.get(t) or t in body:
                body[t] = dict(self.get_ifd(t))
        e = self.endian
        return b"Exif\0\0" + (b"II*\0" if e == "<" else b"MM\0*") + struct.pack(e + "I", 8) + self._pack(body, 8)

    def _pack(self, tags, at):
        e, rows, tail = self.endian, [], b""
        end = at + 2 + len(tags) * 12 + 4
        for tag in sorted(tags):
            v = tags[tag]
            if isinstance(v, dict):
                p = end + len(tail)
                tail += self._pack(v, p)
                rows.append(struct.pack(e + "HHII", tag, 4, 1, p))
                continue
            if isinstance(v, str):
                kind, raw = 2, v.encode("latin-1", "replace") + b"\0"
                n = len(raw)
            elif isinstance(v, (bytes, bytearray)):
                kind, raw, n = 7, bytes(v), len(v)
            else:
                vs = v if isinstance(v, (tuple, list)) else (v,)
                n = len(vs)
                if all(isinstance(x, int) for x in vs):
                    kind = 3 if all(0 <= x < 65536 for x in vs) else 4 if all(x >= 0 for x in vs) else 9
                    raw = struct.pack(f"{e}{n}{_TYPES[kind]}", *vs)
                else:
                    from fractions import Fraction
                    q = [(x.numerator, x.denominator) if hasattr(x, "numerator") else Fraction(float(x)).limit_denominator(1 << 20).as_integer_ratio() for x in vs]
                    kind = 10 if any(a < 0 for a, _ in q) else 5
                    raw = struct.pack(f"{e}{n * 2}{'i' if kind == 10 else 'I'}", *(x for p in q for x in p))
            if len(raw) > 4:
                p = end + len(tail)
                tail += raw + b"\0" * (len(raw) & 1)
                rows.append(struct.pack(e + "HHII", tag, kind, n, p))
            else:
                rows.append(struct.pack(e + "HHI", tag, kind, n) + raw.ljust(4, b"\0"))
        return struct.pack(e + "H", len(tags)) + b"".join(rows) + b"\0\0\0\0" + tail

    def __getitem__(self, tag):
        return self._data[tag]

    def __setitem__(self, tag, value):
        self._data[tag] = value

    def __delitem__(self, tag):
        del self._data[tag]

    def __iter__(self):
        return iter(self._data)

    def __len__(self):
        return len(self._data)

    def __str__(self):
        return str(self._data)


class _Ratio(float):
    """A fraction from a file, usable as a number."""

    def __new__(cls, a, b):
        self = float.__new__(cls, a / b if b else math.nan)
        self.numerator, self.denominator = a, b
        return self
