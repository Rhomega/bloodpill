"""Ready-made operations on whole images."""
from __future__ import annotations

from . import Image, _pillow


def exif_transpose(image, *, in_place=False):
    """Turns a photo the way its camera data says it should stand."""
    exif = image.getexif()
    how = {2: 0, 3: 3, 4: 1, 5: 5, 6: 4, 7: 6, 8: 2}.get(exif.get(0x0112))
    if how is None:
        return None if in_place else image.copy()
    out = image.transpose(how)
    e = Image.Exif()
    e.load(image.info.get("exif") or b"")
    e.pop(0x0112, None)
    info = dict(image.info)
    if "exif" in info:
        info["exif"] = e.tobytes()
    out.info = info
    if not in_place:
        return out
    image._become(out)
    image.info = info
    return None


def grayscale(image):
    return image.convert("L")


def _through(image, lut, palette=False):
    """`image` with its levels looked up in `lut`. On an image with a palette it's the colors that are looked up, if at all."""
    m = image.mode
    if m == "P":
        if not palette:
            raise NotImplementedError("mode P support coming soon")
        out = image.copy()
        out._palette = bytes(out._palette or b"").translate(bytes(lut))
        return out
    if m not in ("L", "RGB"):
        raise OSError(f"not supported for mode {m}")
    return image.point(lut * 3 if m == "RGB" and len(lut) == 256 else lut)


def invert(image):
    if image.mode in ("RGB", "L", "1"):
        image.load()
        return image._new(image.mode, image.size, image._conv(34, 4) if image.mode == "RGB" else image._conv(35, 1))
    return _through(image, Image.DOWN, True)


def solarize(image, threshold=128):
    """Inverts what is as bright as `threshold` or brighter."""
    return _through(image, bytes(i if i < threshold else 255 - i for i in range(256)), True)


def posterize(image, bits):
    """Keeps only the top `bits` bits of each level."""
    if not 1 <= bits <= 8:
        raise ValueError("bits must be between or equal to 1 and 8")
    return _through(image, bytes(i >> 8 - bits << 8 - bits for i in range(256)), True)


def _without(counts, cut, order):
    """Takes `cut` pixels out of the counts, from one end on."""
    for i in order:
        taken = min(cut, counts[i])
        counts[i] -= taken
        cut -= taken
        if cut <= 0:
            return


def autocontrast(image, cutoff=0, ignore=None, mask=None, preserve_tone=False):
    """Spreads the levels so that the darkest becomes 0 and the brightest 255, leaving out `cutoff` percent at each end."""
    counts = (image.convert("L") if preserve_tone else image).histogram(mask)
    lut = b""
    for at in range(0, len(counts), 256):
        c = counts[at:at + 256]
        for i in () if ignore is None else (ignore,) if isinstance(ignore, int) else ignore:
            c[i] = 0
        if cutoff:
            low, high = cutoff if isinstance(cutoff, tuple) else (cutoff, cutoff)
            n = sum(c)
            _without(c, int(n * low // 100), range(256))
            _without(c, int(n * high // 100), range(255, -1, -1))
        used = [i for i, v in enumerate(c) if v]
        if len(used) < 2:
            lut += Image.SAME
            continue
        scale = 255.0 / (used[-1] - used[0])
        more = -used[0] * scale
        lut += bytes([min(max(int(i * scale + more), 0), 255) for i in range(256)])
    return _through(image, lut)


def equalize(image, mask=None):
    """Spreads the levels so that each is used about as often."""
    if image.mode == "P":
        image = image.convert("RGB")
    counts = image.histogram(mask)
    lut = b""
    for at in range(0, len(counts), 256):
        c = counts[at:at + 256]
        used = [v for v in c if v]
        step = (sum(used) - used[-1]) // 255 if len(used) > 1 else 0
        if not step:
            lut += Image.SAME
            continue
        n, out = step // 2, []
        for v in c:
            out.append(min(n // step, 255))
            n += v
        lut += bytes(out)
    return _through(image, lut)


def colorize(image, black, white, mid=None, blackpoint=0, whitepoint=255, midpoint=127):
    """Colors a gray image, from `black` through `mid` to `white`."""
    if image.mode != "L":
        raise ValueError(f"mode must be L, not {image.mode}")
    if not 0 <= blackpoint <= whitepoint <= 255:
        raise ValueError("blackpoint and whitepoint must each be between or equal to 0 and 255, with blackpoint less than or equal to whitepoint")
    if mid is not None and not blackpoint <= midpoint <= whitepoint:
        raise ValueError("midpoint must be between or equal to blackpoint and whitepoint")
    black, white, mid = (Image.ImageColor.getcolor(c, "RGB") if isinstance(c, str) else c for c in (black, white, mid))
    ends = [(black, white, whitepoint - blackpoint)] if mid is None else [(black, mid, midpoint - blackpoint), (mid, white, whitepoint - midpoint)]
    lut = []
    for k in range(3):
        lut += [black[k]] * blackpoint
        for a, b, n in ends:
            lut += [a[k] + i * (b[k] - a[k]) // n for i in range(n)]
        lut += [white[k]] * (256 - whitepoint)
    return _through(image.convert("RGB"), lut)


def scale(image, factor, resample=Image.Resampling.BICUBIC):
    if factor == 1:
        return image.copy()
    if factor <= 0:
        raise ValueError("the factor must be greater than 0")
    return image.resize((round(factor * image.width), round(factor * image.height)), resample)


def flip(image):
    return image.transpose(1)


def mirror(image):
    return image.transpose(0)


def _edges(border):
    if isinstance(border, tuple):
        return border * 2 if len(border) == 2 else border
    return (border,) * 4


def crop(image, border=0):
    a, b, c, d = _edges(border)
    return image.crop((a, b, image.width - c, image.height - d))


def expand(image, border=0, fill=0):
    a, b, c, d = _edges(border)
    out = Image.new(image.mode, (a + image.width + c, b + image.height + d), fill)
    if image.mode == "P":
        out._palette = image.im._palette
    out.paste(image, (a, b))
    return out


def contain(image, size, method=Image.Resampling.BICUBIC):
    if not image.height:
        return Image.new(image.mode, (size[0], 0))
    if not size[1]:
        return Image.new(image.mode, (0, 0))
    have, want = image.width / image.height, size[0] / size[1]
    if have > want:
        size = (size[0], round(image.height / image.width * size[0]))
    elif have < want:
        size = (round(image.width / image.height * size[1]), size[1])
    if not size[0] or not size[1]:
        return Image.new(image.mode, size)
    return image.resize(size, resample=method)


def cover(image, size, method=Image.Resampling.BICUBIC):
    if not image.height:
        return Image.new(image.mode, (size[0], 0))
    if not size[1]:
        return Image.new(image.mode, (0, 0))
    have, want = image.width / image.height, size[0] / size[1]
    if have < want:
        size = (size[0], round(image.height / image.width * size[0]))
    elif have > want:
        size = (round(image.width / image.height * size[1]), size[1])
    return image.resize(size, resample=method)


def pad(image, size, method=Image.Resampling.BICUBIC, color=None, centering=(0.5, 0.5)):
    im = contain(image, size, method)
    if im.size == tuple(size):
        return im
    out = Image.new(image.mode, size, color)
    if im.width != size[0]:
        out.paste(im, (round((size[0] - im.width) * max(0, min(centering[0], 1))), 0))
    else:
        out.paste(im, (0, round((size[1] - im.height) * max(0, min(centering[1], 1)))))
    return out


def fit(image, size, method=Image.Resampling.BICUBIC, bleed=0.0, centering=(0.5, 0.5)):
    if not size[0] or not size[1]:
        return Image.new(image.mode, size)
    cx, cy = centering
    cx = cx if 0.0 <= cx <= 1.0 else 0.5
    cy = cy if 0.0 <= cy <= 1.0 else 0.5
    w, h = image.size
    bx = by = 0
    if bleed and 0.0 <= bleed < 0.5:
        bx, by = bleed * w, bleed * h
        w, h = w - bx * 2, h - by * 2
    if not h:
        return Image.new(image.mode, size)
    have, want = w / h, size[0] / size[1]
    a, b = w, h
    if have > want:
        a = want * h
    elif have < want:
        b = w / want
    x, y = bx + (w - a) * cx, by + (h - b) * cy
    return image.resize(size, method, box=(x, y, x + a, y + b))


def __getattr__(name):
    if name == "deform":
        return lambda *a, **k: _pillow.call("ImageOps", name, *a, **k)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
