"""Drawing on images: lines, boxes, polygons, ellipses and text."""
from __future__ import annotations

import array
import math

from . import Image, ImageColor, ImageFont, _pillow
from . import _native as N

_ALL = b""


def _flat(xy):
    if hasattr(xy, "tolist"):
        xy = xy.tolist()
    xy = list(xy)
    if xy and isinstance(xy[0], (tuple, list)) or xy and hasattr(xy[0], "__len__"):
        xy = [v for p in xy for v in p]
    if len(xy) % 2:
        raise ValueError("wrong number of coordinates")
    return xy


def _box(xy):
    v = _flat(xy)
    if len(v) != 4:
        raise TypeError("coordinate list must contain exactly 2 coordinates")
    if v[2] < v[0]:
        raise ValueError("x1 must be greater than or equal to x0")
    if v[3] < v[1]:
        raise ValueError("y1 must be greater than or equal to y0")
    return v


def _nearest(v):
    return math.floor(v + 0.5) if v >= 0 else math.ceil(v - 0.5)


class ImageDraw:
    font = None
    def __init__(self, im, mode=None):
        im._own()
        mode = mode or im.mode
        blend = mode == "RGBA" and im.mode == "RGB"
        if mode != im.mode and not blend:
            raise ValueError("mode mismatch")
        if im.mode == "I;16":
            raise _pillow.NeedsPillow("Drawing on 16-bit images")
        self._image, self.im, self.mode, self._blend = im, im, mode, blend
        self.palette = im.palette
        self.ink, self.fill = 0xFFFFFFFF if im.mode not in ("1", "L", "P") else 0, False
        self._kind = 5 if blend else {"L": 1, "RGB": 3, "RGBA": 4}.get(im.mode, 0)
        self.fontmode = "1" if mode in ("1", "P") else "L"

    # ---- helpers ----

    def _one(self, c):
        if self._blend:
            if isinstance(c, str):
                c = ImageColor.getcolor(c, "RGBA")
            if isinstance(c, int):
                return c & 0xFFFFFFFF
            r, g, b, a = (*c, 255)[:4]
            return Image._clip(r) | Image._clip(g) << 8 | Image._clip(b) << 16 | Image._clip(a) << 24
        return self._image._ink(c)

    def _getink(self, ink, fill=None):
        if ink is None and fill is None:
            return (None, self.ink) if self.fill else (self.ink, None)
        return None if ink is None else self._one(ink), None if fill is None else self._one(fill)

    def _edge(self, outline, fill):
        """The two inks, without an outline that would only repeat the fill."""
        ink, inside = self._getink(outline, fill)
        return None if ink is not None and ink == inside and (self.mode != "1" or outline == fill) else ink, inside

    def _draw(self, op, xy, ink, width=1, clip=_ALL, on=None):
        im = on or self._image
        w, h = im.size
        if not w or not h:
            return
        pts = xy if type(xy) is bytearray else array.array("i", [int(v) for v in xy])
        if not N.draw(im._pixels, w, h, Image._SIZES[im._mode], op, ink, self._blend and on is None, int(width), pts, clip and array.array("i", clip)):
            raise ValueError("cannot draw this shape")

    def _pass(self, method, *a, **k):
        """Lets Pillow draw it, on a copy whose pixels then come back."""
        P = _pillow.module("ImageDraw", f"ImageDraw.{method}")
        im = _pillow.to_pillow(self._image)
        d = P.Draw(im, self.mode)
        getattr(d, method)(*map(_pillow.to_pillow, a), **{x: _pillow.to_pillow(y) for x, y in k.items()})
        self._image._pixels[:] = _pillow.from_pillow(im)._pixels

    def __getattr__(self, name):
        if name in ("shape", "bitmap"):
            return lambda *a, **k: self._pass(name, *a, **k)
        raise AttributeError(f"'ImageDraw' object has no attribute {name!r}")

    # ---- shapes ----

    def _quick(self, op, xy, fill, outline, width, radius=0, *angles):
        """Draws from plain numbers and colors in one step; False, with nothing drawn, when it meets anything else."""
        if type(fill) is str:
            fill = ImageColor.getcolor(fill, self.mode)
        if type(outline) is str:
            outline = ImageColor.getcolor(outline, self.mode)
        im = self._image
        return self._kind and N.shape(im._pixels, im._size, self._kind, op, xy, fill, outline, width, radius, *angles)

    def line(self, xy, fill=None, width=1, joint=None):
        if joint is None and self._quick(1, xy, fill, None, width):
            return
        ink = self._getink(fill)[0]
        if ink is None or width == 0:
            return
        v = _flat(xy)
        self._draw(1, v, ink, width)
        if joint == "curve" and width > 4:
            p = [v[i:i + 2] for i in range(0, len(v), 2)]
            for i in range(1, len(p) - 1):
                at = p[i]
                t, u = (math.degrees(math.atan2(b[0] - a[0], a[1] - b[1])) % 360 for a, b in ((p[i - 1], at), (at, p[i + 1])))
                if t == u:
                    continue
                turn = u - 180 > t if u > t else u + 180 > t
                r = width / 2 - 1
                box = (at[0] - width / 2 + 1, at[1] - width / 2 + 1, at[0] + r, at[1] + r)
                start, end = (u + 90, t + 90) if turn else (t - 90, u - 90)
                self.pieslice(box, start - 90, end - 90, fill)
                if width > 8:  # the gaps that can show between the lines and the joint
                    side = 90 if turn else -90

                    def edge(angle):
                        off = r * math.cos(math.radians(angle - 90)), r * math.sin(math.radians(angle - 90))
                        return tuple(c + (math.floor(o) if o > 0 else math.ceil(o)) for c, o in zip(at, off))

                    self.line([edge(t + side), tuple(at), edge(u + side)], fill, width=3)

    def point(self, xy, fill=None):
        if type(fill) is str:
            fill = ImageColor.getcolor(fill, self.mode)
        im = self._image
        if self._kind and N.shape(im._pixels, im._size, self._kind, 0, xy, fill, None, 1, 0):
            return
        ink = self._getink(fill)[0]
        if ink is not None:
            self._draw(0, N.flat(xy) or _flat(xy), ink)

    def rectangle(self, xy, fill=None, outline=None, width=1):
        # The commonest shape, so _quick() written out.
        if type(fill) is str:
            fill = ImageColor.getcolor(fill, self.mode)
        if type(outline) is str:
            outline = ImageColor.getcolor(outline, self.mode)
        im = self._image
        if self._kind and N.shape(im._pixels, im._size, self._kind, 2, xy, fill, outline, width, 0):
            return
        ink, inside = self._edge(outline, fill)
        v = _box(xy)
        if inside is not None:
            self._draw(2, v, inside)
        if ink is not None and width != 0:
            self._draw(3, v, ink, width)

    def ellipse(self, xy, fill=None, outline=None, width=1):
        if self._quick(6, xy, fill, outline, width):
            return
        ink, inside = self._edge(outline, fill)
        v = _box(xy)
        if inside is not None:
            self._draw(6, v, inside)
        if ink is not None and width != 0:
            self._draw(7, v, ink, width)

    def circle(self, xy, radius, fill=None, outline=None, width=1):
        self.ellipse((xy[0] - radius, xy[1] - radius, xy[0] + radius, xy[1] + radius), fill, outline, width)

    def polygon(self, xy, fill=None, outline=None, width=1):
        if self._quick(4, xy, fill, outline, width):
            return
        ink, inside = self._edge(outline, fill)
        v = _flat(xy)
        if len(v) < 4:
            raise TypeError("coordinate list must contain at least 2 coordinates")
        if inside is not None:
            self._draw(4, v, inside)
        if ink is not None and width != 0:
            if width == 1:
                self._draw(5, v, ink)
                return
            self._draw(8, v, ink, width * 2 - 1)

    def regular_polygon(self, bounding_circle, n_sides, rotation=0, fill=None, outline=None, width=1):
        c = list(bounding_circle)
        (x, y), r = (c[0], c[1]) if len(c) == 2 else (c[:2], c[2])
        if not isinstance(n_sides, int):
            raise TypeError("n_sides should be an int")
        if n_sides < 3:
            raise ValueError("n_sides should be an int > 2")
        if r <= 0:
            raise ValueError("bounding_circle radius should be > 0")
        step, a, pts = 360 / n_sides, 0.5 * (360 / n_sides) + rotation, []
        for _ in range(n_sides):
            a = a - 360 if a > 360 else a
            t = math.radians(360 - a)
            pts.append((round(0 * math.cos(t) - r * math.sin(t) + x, 2), round(r * math.cos(t) + 0 * math.sin(t) + y, 2)))
            a += step
        self.polygon(pts, fill, outline, width)

    def _part(self, kind, v, start, end, ink, width=1, fill=False):
        """An arc, a chord or a pie slice, cut out of an ellipse by the same lines as in Pillow."""
        x0, y0, x1, y1 = v = [int(a) for a in v]

        def cut(what):
            return N.cut(what, x0, y0, x1, y1, start, end, width)
        last = cut({"arc": 0, "chord": 1, "pie": 4}[kind])
        if last is True:
            return self._draw(6 if fill else 7, v, ink, width)
        if last is None:
            return None
        a, b = x1 - x0, y1 - y0
        whole = a + b + 1
        if kind == "arc":
            return self._draw(9, last, ink, width)
        if kind == "chord":
            if not fill:
                self._draw(9, cut(2), ink, whole)
            return self._draw(9, last, ink, whole if fill else width)
        if not fill:
            self._draw(9, cut(3), ink, whole)
            self._draw(9, cut(5), ink, whole)
            x, y = _nearest((x0 + x1 - width) / 2), _nearest((y0 + y1 - width) / 2)
            self._draw(6, (x, y, x + width - 1, y + width - 1), ink)
        return self._draw(9, last, ink, a + b if fill else width)

    def arc(self, xy, start, end, fill=None, width=1):
        if self._quick(11, xy, fill, None, width, 0, start, end):
            return
        ink = self._getink(fill)[0]
        if ink is not None and width != 0:
            self._part("arc", _box(xy), start, end, ink, width)

    def _closed(self, kind, xy, start, end, fill, outline, width):
        ink, inside = self._edge(outline, fill)
        v = _box(xy)
        if inside is not None:
            self._part(kind, v, start, end, inside, fill=True)
        if ink is not None and width != 0:
            self._part(kind, v, start, end, ink, width)

    def chord(self, xy, start, end, fill=None, outline=None, width=1):
        if not self._quick(12, xy, fill, outline, width, 0, start, end):
            self._closed("chord", xy, start, end, fill, outline, width)

    def pieslice(self, xy, start, end, fill=None, outline=None, width=1):
        if not self._quick(15, xy, fill, outline, width, 0, start, end):
            self._closed("pie", xy, start, end, fill, outline, width)

    def rounded_rectangle(self, xy, radius=0, fill=None, outline=None, width=1, *, corners=None):
        if corners is None and self._quick(10, xy, fill, outline, width, radius):
            return
        x0, y0, x1, y1 = _box(xy)
        corners = corners or (True,) * 4
        d = min(x1 - x0, y1 - y0, radius * 2)
        x0, y0, x1, y1 = round(x0), round(y0), round(x1), round(y1)
        wide = tall = False
        if all(corners):
            wide = d >= x1 - x0 - 1
            d = x1 - x0 if wide else d
            tall = d >= y1 - y0 - 1
            d = y1 - y0 if tall else d
            if wide and tall:
                return self.ellipse(xy, fill, outline, width)
        if d == 0 or not any(corners):
            return self.rectangle(xy, fill, outline, width)
        r = int(d // 2)
        ink, inside = self._edge(outline, fill)
        if wide:
            parts = (((x0, y0, x0 + d, y0 + d), 180, 360), ((x0, y1 - d, x0 + d, y1), 0, 180))
        elif tall:
            parts = (((x0, y0, x0 + d, y0 + d), 90, 270), ((x1 - d, y0, x1, y0 + d), 270, 450))
        else:
            four = (((x0, y0, x0 + d, y0 + d), 180, 270), ((x1 - d, y0, x1, y0 + d), 270, 360), ((x1 - d, y1 - d, x1, y1), 0, 90), ((x0, y1 - d, x0 + d, y1), 90, 180))
            parts = [p for p, on in zip(four, corners) if on]
        a, b, c, e = ((r + 1) if on else 0 for on in corners)

        def bar(*v):
            if v[2] >= v[0] and v[3] >= v[1]:
                self._draw(2, v, colour)

        if inside is not None:
            colour = inside
            for v, s, t in parts:
                self._part("pie", v, s, t, inside, fill=True)
            if wide:
                bar(x0, y0 + r + 1, x1, y1 - r - 1)
            elif x1 - r - 1 >= x0 + r + 1:
                bar(x0 + r + 1, y0, x1 - r - 1, y1)
            if not wide and not tall:
                bar(x0, y0 + a, x0 + r, y1 - e)
                bar(x1 - r, y0 + b, x1, y1 - c)
        if ink is not None and width != 0:
            colour = ink
            for v, s, t in parts:
                self._part("arc", v, s, t, ink, width)
            if not wide:
                bar(x0 + a, y0, x1 - b, y0 + width - 1)
                bar(x0 + e, y1 - width + 1, x1 - c, y1)
            if not tall:
                bar(x0, y0 + a, x0 + width - 1, y1 - e)
                bar(x1 - width + 1, y0 + b, x1, y1 - c)
        return None

    # ---- text ----

    def _stamp(self, mask, x, y, ink):
        """Puts `ink` through a mask, cut to the image."""
        im = self._image
        w, h = im.size
        a, b, c, d = max(x, 0), max(y, 0), min(x + mask.width, w), min(y + mask.height, h)
        if c > a and d > b:
            if im._mode in Image._THREE:
                ink |= 0xFF000000
            N.paste(im._pixels, w, a, b, b"", 0, 0, 0, mask._pixels, mask.width, a - x, b - y, c - a, d - b, Image._SIZES[im._mode], 5 if im._mode in ("RGBA", "LA") else 3, ink)

    def getfont(self):
        if not self.font:
            self.font = ImageFont.load_default()
        return self.font

    def _pick(self, font, size):
        return font or (ImageFont.load_default(size) if size is not None else self.getfont())

    def _lines(self, xy, text, font, anchor, spacing, align, direction, features, language, stroke):
        """(x, y, anchor, words) for every line."""
        anchor = anchor or "la"
        if len(anchor) != 2:
            raise ValueError("anchor must be a 2 character string")
        lines = text.split("\n" if isinstance(text, str) else b"\n")
        x, top = xy
        if len(lines) == 1:
            return [(x, top, anchor, text)]
        if anchor[1] in "tb":
            raise ValueError("anchor not supported for multiline text")
        step = font.getbbox("A", self.fontmode, None, features, language, stroke)[3] + stroke + spacing
        widths = [font.getlength(t, self.fontmode, direction, features, language) for t in lines]
        most = max(widths)
        if anchor[1] == "m":
            top -= (len(lines) - 1) * step / 2.0
        elif anchor[1] == "d":
            top -= (len(lines) - 1) * step
        out = []
        for i, t in enumerate(lines):
            left, gap = x, most - widths[i]
            if align == "center":
                left += gap / 2.0
            elif align == "right":
                left += gap
            elif align not in ("left", "justify"):
                raise ValueError('align must be "left", "center", "right" or "justify"')
            words = t.split(" " if isinstance(t, str) else b" ")
            if align == "justify" and gap and i != len(lines) - 1 and len(words) > 1:
                left -= {"m": most / 2.0, "r": most}.get(anchor[0], 0)
                wide = [font.getlength(v, self.fontmode, direction, features, language) for v in words]
                for v, n in zip(words, wide):
                    out.append((left, top, "l" + anchor[1], v))
                    left += n + (most - sum(wide)) / (len(words) - 1)
            else:
                left -= {"m": gap / 2.0, "r": gap}.get(anchor[0], 0)
                out.append((left, top, anchor, t))
            top += step
        return out

    def text(self, xy, text, fill=None, font=None, anchor=None, spacing=4, align="left", direction=None, features=None, language=None, stroke_width=0, stroke_fill=None,
             embedded_color=False, *args, **kwargs):
        font = self._pick(font, kwargs.get("font_size"))
        if direction not in (None, "ltr") or not isinstance(text, (str, bytes)):
            return self._pass("text", xy, text, fill, font, anchor, spacing, align, direction, features, language, stroke_width, stroke_fill, embedded_color)
        ink, inside = self._getink(fill)
        ink = inside if ink is None else ink
        edge = None if not stroke_width else ink if stroke_fill is None else self._one(stroke_fill)
        for x, y, a, t in self._lines(xy, text, font, anchor, spacing, align, direction, features, language, stroke_width):
            for colour, by in ((edge, stroke_width), (ink, 0)):
                if colour is None or by == 0 and edge is not None and ink == edge:
                    continue
                if isinstance(font, ImageFont.FreeTypeFont):
                    mask, off = font.getmask2(t, self.fontmode, direction, features, language, by, a, colour, (math.modf(x)[0], math.modf(y)[0]))
                else:
                    mask, off = font.getmask(t, self.fontmode), (0, 0)
                self._stamp(_pillow.from_pillow(mask), int(x) + off[0], int(y) + off[1], colour)
        return None

    def multiline_text(self, xy, text, *args, **kwargs):
        self.text(xy, text, *args, **kwargs)

    def textlength(self, text, font=None, direction=None, features=None, language=None, embedded_color=False, *, font_size=None):
        if ("\n" if isinstance(text, str) else b"\n") in text:
            raise ValueError("can't measure length of multiline text")
        return self._pick(font, font_size).getlength(text, self.fontmode, direction, features, language)

    def textbbox(self, xy, text, font=None, anchor=None, spacing=4, align="left", direction=None, features=None, language=None, stroke_width=0, embedded_color=False, *, font_size=None):
        font = self._pick(font, font_size)
        out = None
        for x, y, a, t in self._lines(xy, text, font, anchor, spacing, align, direction, features, language, stroke_width):
            b = font.getbbox(t, self.fontmode, direction, features, language, stroke_width, a)
            b = (b[0] + x, b[1] + y, b[2] + x, b[3] + y)
            out = b if out is None else (min(out[0], b[0]), min(out[1], b[1]), max(out[2], b[2]), max(out[3], b[3]))
        return out

    multiline_textbbox = textbbox


def Draw(im, mode=None):
    return ImageDraw(im, mode)


def floodfill(image, xy, value, border=None, thresh=0):
    """Fills the area around `xy` that has its color, or that `border` surrounds."""
    px = image.load()
    x, y = xy
    try:
        was = px[x, y]
        if border is None and _far(value, was) <= thresh:
            return
        px[x, y] = value
    except (ValueError, IndexError):
        return
    edge, full = {(x, y)}, set()
    while edge:
        new = set()
        for x, y in edge:
            for s, t in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if (s, t) in full or s < 0 or t < 0:
                    continue
                try:
                    p = px[s, t]
                except IndexError:
                    continue
                full.add((s, t))
                if _far(p, was) <= thresh if border is None else p != value and p != border:
                    px[s, t] = value
                    new.add((s, t))
        full, edge = edge, new


def _far(a, b):
    a, b = a if isinstance(a, tuple) else (a,), b if isinstance(b, tuple) else (b,)
    return sum(abs(x - y) for x, y in zip(a, b))


def getdraw(im=None, hints=None):
    return _pillow.call("ImageDraw", "getdraw", im)
