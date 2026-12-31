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


def invert(image):
    return image.point([255 - i for i in range(256)] * len(image.getbands()))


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
    have, want = image.width / image.height, size[0] / size[1]
    if have != want:
        if have > want:
            size = (size[0], round(image.height / image.width * size[0])) if round(image.height / image.width * size[0]) != size[1] else size
        else:
            size = (round(image.width / image.height * size[1]), size[1]) if round(image.width / image.height * size[1]) != size[0] else size
    return image.resize(size, resample=method)


def cover(image, size, method=Image.Resampling.BICUBIC):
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
    cx, cy = (v if 0.0 <= v <= 1.0 else 0.5 for v in centering)
    bleed = bleed if 0.0 <= bleed < 0.5 else 0.0
    bx, by = bleed * image.width, bleed * image.height
    live = (image.width - bx * 2, image.height - by * 2)
    have, want = live[0] / live[1], size[0] / size[1]
    w, h = live if have == want else (want * live[1], live[1]) if have >= want else (live[0], live[0] / want)
    x, y = bx + (live[0] - w) * cx, by + (live[1] - h) * cy
    if all(abs(v - round(v)) < 1e-9 for v in (x, y, w, h)):
        x, y, w, h = round(x), round(y), round(w), round(h)
    return image.resize(size, method, box=(x, y, x + w, y + h))


def __getattr__(name):
    if name in ("autocontrast", "colorize", "deform", "equalize", "posterize", "solarize", "scale"):
        return lambda *a, **k: _pillow.call("ImageOps", name, *a, **k)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
