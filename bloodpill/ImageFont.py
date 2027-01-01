"""TrueType text, drawn in Blood. Letters are placed and measured as Pillow does, without FreeType's hinting."""
from __future__ import annotations

import array
import io
import math
import os
import struct
import sys
from enum import IntEnum

from . import Image, _pillow
from . import _native as N

MAX_STRING_LENGTH = 1_000_000


class Layout(IntEnum):
    BASIC = 0
    RAQM = 1


class BaseImageFont:
    pass


class ImageFont(BaseImageFont):
    """Pillow's old bitmap fonts. Only here so that `isinstance` checks work."""


def _px(v):
    """1/64 pixels to whole pixels, FreeType's way."""
    return (v + 32) >> 6


_seen: dict = {}  # font bytes and size, to the letters already drawn


_files: dict = {}  # the last fonts read, by path, each with the signs by which a changed file shows
_found: dict = {}  # where fonts asked for by name alone were found


def _read(path):
    """The bytes of a font file. Programs load the same few fonts again and again, in many sizes."""
    path = os.fspath(path)
    try:
        s = os.stat(path)
        mark = s.st_mtime_ns, s.st_ctime_ns, s.st_size, s.st_ino, s.st_dev
        got = _files.get(path)
        if got is None or got[0] != mark:
            with open(path, "rb") as f:
                got = mark, f.read()
            if len(_files) > 15:
                _files.clear()
            _files[path] = got
    except (OSError, ValueError) as e:
        raise OSError("cannot open resource") from e
    return got[1]


class FreeTypeFont(BaseImageFont):
    def __init__(self, font, size=10, index=0, encoding="", layout_engine=None):
        if size <= 0:
            raise ValueError(f"font size must be greater than 0, not {size}")
        self.path, self.size, self.index, self.encoding = font, size, index, encoding
        # RAQM places letters by 1/64 pixels, BASIC by whole ones. Pillow's default is RAQM.
        self.layout_engine = Layout.RAQM if layout_engine is None else layout_engine
        if isinstance(font, (str, bytes, os.PathLike)):
            data = _read(font)
        else:
            data = font.read()
        self.font_bytes, self._other = data, None
        key = (hash(data), len(data), index, float(size))
        got = _seen.get(key)
        if got is None:
            words = None
            if data[:4] in (b"\0\1\0\0", b"true", b"ttcf"):
                r = N.glyphs(data, index, float(size), b"", False)
                words = r and memoryview(r[0]).cast("I")
            if words is None or not self._has_outlines():
                if data[:4] not in (b"\0\1\0\0", b"true", b"ttcf", b"OTTO", b"wOFF", b"wOF2"):
                    raise OSError("unknown file format")
                P = _pillow.module("ImageFont", "This kind of font (only TrueType outlines are)")
                import io
                self._other = P.truetype(io.BytesIO(data), size, index, encoding)
                return
            em, up, down = words[0], _signed(words[1]), _signed(words[2])
            s = size / em
            if len(_seen) > 64:
                _seen.clear()
            got = _seen[key] = (s, math.ceil(up * s - 1e-6), -math.floor(down * s + 1e-6), N.shelf(), any(t == b"kern" for t, _, _ in self._tables()))
        self._scale, self._up, self._down, self._shelf, self._old_kern = got

    def _tables(self):
        d = self.font_bytes
        at = struct.unpack_from(">I", d, 12 + 4 * self.index)[0] if d[:4] == b"ttcf" else 0
        for i in range(struct.unpack_from(">H", d, at + 4)[0]):
            tag, _, off, ln = struct.unpack_from(">4sIII", d, at + 12 + i * 16)
            yield tag, off, ln

    def _has_outlines(self):
        try:
            return any(t == b"glyf" and ln for t, _, ln in self._tables())
        except struct.error:
            return False

    def _pillow_font(self):
        if self._other is None:
            import io
            self._other_copy = _pillow.module("ImageFont").truetype(io.BytesIO(self.font_bytes), self.size, self.index, self.encoding)
            return self._other_copy
        return self._other

    @property
    def font(self):
        return self

    family = property(lambda self: self.getname()[0])
    style = property(lambda self: self.getname()[1])

    def getname(self):
        if self._other:
            return self._other.getname()
        out = {}
        d = self.font_bytes
        for tag, off, _ in self._tables():
            if tag == b"name":
                n, strings = struct.unpack_from(">HH", d, off + 2)
                for i in range(n):
                    p, _e, lang, what, ln, o = struct.unpack_from(">6H", d, off + 6 + i * 12)
                    if what in (1, 2) and (what not in out or lang == 0x409):
                        raw = d[off + strings + o:off + strings + o + ln]
                        out[what] = raw.decode("utf-16-be" if p in (0, 3) else "latin-1", "replace")
        return out.get(1), out.get(2)

    def getmetrics(self):
        return self._other.getmetrics() if self._other else (self._up, self._down)

    ascent = property(lambda self: self.getmetrics()[0])
    descent = property(lambda self: self.getmetrics()[1])

    def _place(self, text, direction=None, features=None, start=0, room=0, draw=False):
        """Where the pen ends in 1/64 pixels, the box around the letters (left, right, bottom, top) and, if asked for, their mask."""
        if len(text) > MAX_STRING_LENGTH:
            raise ValueError("too many characters in string")
        if isinstance(text, (bytes, bytearray)):
            text = text.decode("latin-1")
        if direction not in (None, "ltr"):
            raise _pillow.NeedsPillow(f"Text direction {direction}")
        whole = self.layout_engine == Layout.BASIC
        kern = self._old_kern if whole else not features or "-kern" not in features
        out = N.letters(self._shelf, text, whole, kern, start, room, draw)
        if out is None:  # new letters or pairs
            words, px = N.glyphs(self.font_bytes, self.index, float(self.size), array.array("I", map(ord, text)).tobytes(), True)
            N.shelf_add(self._shelf, text, words, px, self._scale)
            out = N.letters(self._shelf, text, whole, kern, start, room, draw)
        return out

    def _measure(self, some, end, x0, x1, y0, y1, anchor, start=0):
        """How far the box lies from the point that the text is put at."""
        anchor = anchor or "la"
        if len(anchor) != 2 or anchor[0] not in "lmr" or anchor[1] not in "atmsbd":
            raise ValueError(f"bad anchor specified: {anchor}")
        if anchor == "la":
            return x0, self._up - y1 if some else -y1
        ax = ay = 0
        if some:
            ax = {"l": 0, "m": _px((end - start) // 2), "r": _px(end - start)}[anchor[0]]
            ay = {"a": self._up, "t": y1, "m": _px((self._up - self._down) * 32), "s": 0, "b": y0, "d": -self._down}[anchor[1]]
        return x0 - ax, ay - y1

    def getlength(self, text, mode="", direction=None, features=None, language=None):
        if self._other:
            return self._other.getlength(text, mode, direction, features, language)
        return self._place(text, direction, features)[0] / 64

    def getbbox(self, text, mode="", direction=None, features=None, language=None, stroke_width=0, anchor=None):
        if self._other:
            return self._other.getbbox(text, mode, direction, features, language, stroke_width, anchor)
        end, x0, x1, y0, y1, _ = self._place(text, direction, features)
        dx, dy = self._measure(len(text), end, x0, x1, y0, y1, anchor)
        return dx - stroke_width, dy - stroke_width, dx + x1 - x0 + stroke_width, dy + y1 - y0 + stroke_width

    def getmask(self, text, mode="", *args, **kw):
        return self.getmask2(text, mode, *args, **kw)[0]

    def getmask2(self, text, mode="", direction=None, features=None, language=None, stroke_width=0, anchor=None, ink=0, start=None, *args, **kwargs):
        if self._other:
            core, offset = self._other.getmask2(text, mode, direction, features, language, stroke_width, anchor, ink, start, *args, **kwargs)
            P = _pillow.module("Image")
            return _pillow.from_pillow(P.Image()._new(core)), offset
        sx, sy = (int(v * 64) for v in (start or (0, 0)))
        r = math.ceil(stroke_width)
        end, x0, x1, y0, y1, px = self._place(text, direction, features, sx, r, True)
        dx, dy = self._measure(len(text), end, x0, x1, y0, y1, anchor, sx)
        w, h = x1 - x0 + 2 * r, y1 - y0 + 2 * r
        Image._bomb(w, h)
        mask = Image.Image()
        mask._mode, mask._size, mask._pixels = "L", (w, h), px if px is not None else bytearray(w * h)
        if stroke_width and w and h:
            mask._pixels = _thicken(px, w, h, stroke_width)
        if mode == "1":
            mask._pixels = mask._pixels.translate(b"\0" * 128 + b"\xff" * 128)
        return mask, (dx - r, dy - r + _px(sy) if sy else dy - r)

    def font_variant(self, font=None, size=None, index=None, encoding=None, layout_engine=None):
        import io
        return FreeTypeFont(font if font is not None else io.BytesIO(self.font_bytes), self.size if size is None else size, self.index if index is None else index,
                            self.encoding if encoding is None else encoding, self.layout_engine if layout_engine is None else layout_engine)

    def __getattr__(self, name):
        if name in ("set_variation_by_name", "set_variation_by_axes"):
            def change(value):
                self._other = self._pillow_font()
                return getattr(self._other, name)(value)
            return change
        if name in ("get_variation_names", "get_variation_axes"):
            return getattr(self._pillow_font(), name)
        raise AttributeError(name)


def _thicken(px, w, h, by):
    """The mask grown by `by` pixels in every direction."""
    out, r = bytearray(px), math.ceil(by)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            far = math.hypot(dx, dy)
            if not far or far >= by + 0.5:
                continue
            src = px
            if far > by - 0.5:  # the soft edge
                k = by + 0.5 - far
                src = N.convert(px, w, 12, bytes(int(v * k) for v in range(256)), len(px))
            N.paste(out, w, max(dx, 0), max(dy, 0), src, w, max(-dx, 0), max(-dy, 0), b"", 0, 0, 0, w - abs(dx), h - abs(dy), 1, 7, 0)
    return out


def _signed(v):
    return v - (1 << 32) if v >> 31 else v


class TransposedFont:
    def __init__(self, font, orientation=None):
        self.font, self.orientation = font, orientation

    def getmask(self, text, mode="", *args, **kwargs):
        m = self.font.getmask(text, mode, *args, **kwargs)
        return m.transpose(self.orientation) if self.orientation is not None else m

    def getbbox(self, text, *args, **kwargs):
        a, b, c, d = self.font.getbbox(text, *args, **kwargs)
        return (0, 0, d - b, c - a) if self.orientation in (2, 4) else (0, 0, c - a, d - b)

    def getlength(self, text, *args, **kwargs):
        if self.orientation in (2, 4):
            raise ValueError("text length is undefined for text rotated by 90 or 270 degrees")
        return self.font.getlength(text, *args, **kwargs)


def _places():
    if sys.platform == "win32":
        return [os.path.join(os.environ.get("WINDIR", ""), "fonts"), os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")]
    if sys.platform == "darwin":
        return ["/Library/Fonts", "/System/Library/Fonts", os.path.expanduser("~/Library/Fonts")]
    home = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return [os.path.join(d, "fonts") for d in [home, *(os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")]]


def truetype(font, size=10, index=0, encoding="", layout_engine=None):
    try:
        return FreeTypeFont(font, size, index, encoding, layout_engine)
    except OSError:
        if not isinstance(font, (str, bytes, os.PathLike)):
            raise
        name = os.path.basename(os.fsdecode(font))
        if name in _found:
            try:
                return FreeTypeFont(_found[name], size, index, encoding, layout_engine)
            except OSError:
                del _found[name]
        where = _find(name)
        if where is None:
            raise
        out = FreeTypeFont(where, size, index, encoding, layout_engine)
        _found[name] = where
        return out


def _find(name):
    stem, ext = os.path.splitext(name)
    spare = None
    for d in _places():
        for root, _, files in os.walk(d):
            for f in files:
                if ext and f == name or not ext and f == name + ".ttf":
                    return os.path.join(root, f)
                if not ext and spare is None and os.path.splitext(f)[0] == stem:
                    spare = os.path.join(root, f)
    return spare


def load_default(size=None):
    """Aileron Regular with a small set of letters, the same font as Pillow's."""
    return FreeTypeFont(io.BytesIO(_read(os.path.join(os.path.dirname(__file__), "default.ttf"))), 10 if size is None else size, layout_engine=Layout.BASIC)


def load(filename):
    return _pillow.module("ImageFont", "Pillow's old bitmap fonts").load(filename)


def load_path(filename):
    return _pillow.module("ImageFont", "Pillow's old bitmap fonts").load_path(filename)


load_default_imagefont = load_default
