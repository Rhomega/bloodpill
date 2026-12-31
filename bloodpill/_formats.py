"""File headers and metadata: what a file is, without touching its pixels, and the wrapping around pixels when saving."""
from __future__ import annotations

import bisect
import os
import struct
import threading
import zlib

from . import _native as N
from . import _pillow
from ._pillow import NeedsPillow

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
EXTENSION = {".png": "PNG", ".apng": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".jpe": "JPEG", ".jfif": "JPEG", ".webp": "WEBP", ".gif": "GIF", ".bmp": "BMP", ".dib": "DIB"}
MIME = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif", "BMP": "image/bmp"}
_PNG_MODE = {(1, 0): "1", (2, 0): "L", (4, 0): "L", (8, 0): "L", (16, 0): "I;16", (8, 2): "RGB", (16, 2): "RGB", (1, 3): "P", (2, 3): "P", (4, 3): "P", (8, 3): "P",
             (8, 4): "LA", (16, 4): "LA", (8, 6): "RGBA", (16, 6): "RGBA"}
#: First bytes of formats this package knows by name but can't read.
_OTHERS = ((b"II*\0", "TIFF"), (b"MM\0*", "TIFF"), (b"\0\0\1\0", "ICO"), (b"\0\0\2\0", "CUR"), (b"8BPS", "PSD"), (b"\0\0\0\x0cjP  ", "JPEG 2000"), (b"\xffO\xffQ", "JPEG 2000"),
           (b"P1", "PPM"), (b"P2", "PPM"), (b"P3", "PPM"), (b"P4", "PPM"), (b"P5", "PPM"), (b"P6", "PPM"), (b"%!PS", "EPS"), (b"DDS ", "DDS"), (b"icns", "ICNS"), (b"qoif", "QOI"))


class Header:
    """What a file says about itself. `load()` gives (mode, pixels)."""

    def __init__(self, format, mode, size, info, load):
        self.format, self.mode, self.size, self.info, self.load = format, mode, size, info, load
        self.extra = {}


class Broken(OSError):
    pass


def name_of(data):
    """The format of a file this package can't read, if it can tell."""
    if data[4:8] == b"ftyp":
        return "AVIF" if data[8:12] in (b"avif", b"avis") else "HEIF"
    return next((n for magic, n in _OTHERS if data.startswith(magic)), None)


def read(data):
    """A Header, or None when the format isn't one BloodPill reads. Raises Broken for damaged files."""
    try:
        if data.startswith(PNG_MAGIC):
            return _png(data)
        if data.startswith(b"\xff\xd8\xff"):
            return _jpeg(data)
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return _webp(data)
        if data[:6] in (b"GIF87a", b"GIF89a"):
            return _gif(data)
        if data[:2] == b"BM":
            return _bmp(data)
    except (struct.error, IndexError, zlib.error, UnicodeDecodeError, ValueError) as e:
        raise Broken(f"broken file header: {e}") from e
    return None


# ---- PNG ----

#: Pillow's own limits on text: what one compressed piece may unpack to, and all of a file's text together.
MAX_TEXT_CHUNK = 1 << 20
MAX_TEXT_MEMORY = 64 * MAX_TEXT_CHUNK


class _Text(dict):
    """A file's text, counted as it comes in."""

    size = 0

    def __setitem__(self, k, v):
        self.size += len(v)
        if self.size > MAX_TEXT_MEMORY:
            raise Broken(f"Too much memory used in text chunks: {self.size}>MAX_TEXT_MEMORY")
        super().__setitem__(k, v)


def _text(cid, d, info):
    """Text chunks, as Pillow puts them in `info`."""
    if cid == b"tEXt":
        k, _, v = d.partition(b"\0")
        if k:
            info[k.decode("latin-1", "strict")] = v if k == b"exif" else v.decode("latin-1", "replace")
    elif cid == b"zTXt":
        k, _, v = d.partition(b"\0")
        if k:
            info[k.decode("latin-1", "strict")] = _inflate(v[1:]).decode("latin-1", "replace")
    elif cid == b"iTXt":
        k, _, r = d.partition(b"\0")
        flag, _method, rest = r[0], r[1], r[2:]
        _lang, _, rest = rest.partition(b"\0")
        _tk, _, v = rest.partition(b"\0")
        if flag:
            v = _inflate(v)
        info[k.decode("latin-1", "strict")] = v.decode("utf-8", "strict")


def _inflate(d):
    z = zlib.decompressobj()
    out = z.decompress(d, MAX_TEXT_CHUNK)
    if z.unconsumed_tail:
        raise ValueError("Decompressed data too large")
    return out


def _png(data):
    at, info, color, depth, plte, n = 8, {}, None, None, None, len(data)
    text, frames = _Text(), 1
    size = None
    while True:
        if at + 8 > n:
            raise Broken("Truncated PNG: no pixels")
        length, cid = struct.unpack_from(">I4s", data, at)
        if cid == b"IDAT":
            if size is None:
                raise Broken("PNG without a header")
            break
        d = data[at + 8:at + 8 + length]
        if len(d) != length or at + 12 + length > n:
            raise Broken("Truncated File Read")
        if zlib.crc32(cid + d) != struct.unpack_from(">I", data, at + 8 + length)[0] and not cid[0] & 32:
            raise Broken(f"broken PNG file (bad header checksum in {cid!r})")
        at += 12 + length
        if cid == b"IHDR":
            w, h, depth, color, comp, filt, lace = struct.unpack(">IIBBBBB", d[:13])
            size = (w, h)
            if (depth, color) not in _PNG_MODE or comp or filt or lace > 1 or not w or not h:
                raise Broken("unsupported PNG header")
            if lace:
                info["interlace"] = 1
        elif cid == b"PLTE":
            plte = bytes(d)
        elif cid == b"tRNS":
            if color == 3:
                # One fully transparent color and nothing else: just its number, as Pillow reports it.
                i = d.find(b"\0")
                info["transparency"] = i if i >= 0 and d == b"\xff" * i + b"\0" else bytes(d)
            elif color == 0:
                info["transparency"] = struct.unpack(">H", d[:2])[0]
            elif color == 2:
                info["transparency"] = struct.unpack(">HHH", d[:6])
        elif cid == b"gAMA":
            info["gamma"] = struct.unpack(">I", d[:4])[0] / 100000.0
        elif cid == b"sRGB":
            info["srgb"] = d[0]
        elif cid == b"cHRM":
            info["chromaticity"] = tuple(v / 100000.0 for v in struct.unpack(f">{len(d) // 4}I", d[:len(d) // 4 * 4]))
        elif cid == b"pHYs":
            px, py, unit = struct.unpack(">IIB", d[:9])
            info["dpi" if unit == 1 else "aspect"] = (px * 0.0254, py * 0.0254) if unit == 1 else (px, py)
        elif cid == b"iCCP":
            i = d.find(b"\0")
            info["icc_profile"] = _inflate(d[i + 2:])
        elif cid == b"eXIf":
            info["exif"] = b"Exif\0\0" + bytes(d)
        elif cid == b"acTL":
            frames = struct.unpack(">I", d[:4])[0]
            info["loop"] = struct.unpack(">I", d[4:8])[0]
        else:
            _text(cid, d, text)
    info.update(text)
    if frames > 1:
        return None  # animated: Pillow's
    first, mode = length, _PNG_MODE[depth, color]

    def load():
        got = N.png_decode(memoryview(data)[at + 8:], first, *size, depth, color, 1 if info.get("interlace") else 0)
        if got is None:
            raise Broken("image file is truncated or broken")
        px, tail = got
        p = at + 8 + tail + 4  # text may also come after the pixels
        while p + 12 <= n:
            ln, c = struct.unpack_from(">I4s", data, p)
            d = data[p + 8:p + 8 + ln]
            if c == b"IEND" or len(d) != ln:
                break
            try:
                if c == b"eXIf":
                    h.info["exif"] = b"Exif\0\0" + bytes(d)
                _text(c, d, text)
            except (ValueError, zlib.error, IndexError):
                pass
            p += 12 + ln
        h.info.update(text)
        return mode, px

    h = Header("PNG", mode, size, info, load)
    h.extra = {"text": text, "palette": plte}
    return h


def _chunk(cid, d):
    return struct.pack(">I", len(d)) + cid + d + struct.pack(">I", zlib.crc32(d, zlib.crc32(cid)))


# mode: PNG color type, how native.c packs it
_PNG_SAVE = {"1": (1, 0, 6), "L": (8, 0, 0), "LA": (8, 4, 1), "I;16": (16, 0, 2), "RGB": (8, 2, None), "RGBA": (8, 6, None), "P": (8, 3, 3)}


def save_png(im, o):
    mode, (w, h) = im.mode, im.size
    if mode not in _PNG_SAVE:
        raise OSError(f"cannot write mode {mode} as PNG")
    if not w or not h:
        raise SystemError("tile cannot extend outside image")
    if mode == "L" and o.get("bits", 8) != 8:
        raise NeedsPillow("Saving a gray PNG with fewer than 8 bits")
    depth, color, save = _PNG_SAVE[mode]
    pal = b""
    if mode == "P":
        pal = bytes(im._palette or b"")
        colors = max(1, min(1 << o.get("bits", 8), len(pal) // 3, 256))
        depth, save = (1, 6) if colors <= 2 else (2, 5) if colors <= 4 else (4, 4) if colors <= 16 else (8, 3)
    if save is None:
        body = N.png_zlib(im._buf, w, h, 1 if mode == "RGBA" else 0, 0)
    elif depth == 1 and mode == "P":  # number 1 becomes a set bit; 6 packs "not zero"
        body = N.png_zlib(im._buf, w, h, 2, 6)
    else:
        body = N.png_zlib(im._buf, w, h, 2, save)
    if body is None:
        raise OSError("encoder error when writing image file")
    out = [PNG_MAGIC, _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, color, 0, 0, 0))]
    icc = o.get("icc_profile", im.info.get("icc_profile"))
    if icc:
        out.append(_chunk(b"iCCP", b"ICC Profile\0\0" + zlib.compress(icc)))
    info = o.get("pnginfo")
    chunks = list(info.chunks) if info else []
    early = [b"cHRM", b"cICP", b"gAMA", b"sBIT", b"tIME"] + ([] if icc else [b"sRGB"])
    for c in chunks:
        if c[0] in early:
            early.remove(c[0])
        elif c[0] not in (b"sPLT", b"iTXt", b"tEXt", b"zTXt") and not (c[0][1:2].islower() and not (len(c) == 3 and c[2])):
            continue
        out.append(_chunk(c[0], c[1]))
    if mode == "P":
        out.append(_chunk(b"PLTE", pal[:colors * 3] or b"\0\0\0"))
    t = o.get("transparency", im.info.get("transparency"))
    if t is not None:
        if mode == "P":
            if not isinstance(t, (bytes, int)):
                raise ValueError("transparency for P must be an integer or bytes")
            out.append(_chunk(b"tRNS", (t if isinstance(t, bytes) else b"\xff" * max(0, min(255, t)) + b"\0")[:colors]))
        elif mode in ("1", "L", "I;16"):
            if not isinstance(t, int):
                raise ValueError(f"transparency for {mode} must be an integer")
            out.append(_chunk(b"tRNS", struct.pack(">H", max(0, min(65535, t)))))
        elif mode == "RGB":
            if not isinstance(t, (list, tuple)) or len(t) != 3:
                raise ValueError("transparency for RGB must be list or tuple with length 3")
            out.append(_chunk(b"tRNS", struct.pack(">HHH", *t)))
        elif o.get("transparency") is not None:
            raise OSError("cannot use transparency for this mode")
    elif mode == "P" and im._alphas:
        out.append(_chunk(b"tRNS", bytes(im._alphas[:colors])))
    if o.get("dpi"):
        out.append(_chunk(b"pHYs", struct.pack(">IIB", *(int(v / 0.0254 + 0.5) for v in o["dpi"]), 1)))
    late = [b"bKGD", b"hIST"]
    for c in chunks:
        if c[0] in late:
            late.remove(c[0])
            out.append(_chunk(c[0], c[1]))
    exif = _exif_bytes(o.get("exif"))
    if exif:
        out.append(_chunk(b"eXIf", exif[6:] if exif.startswith(b"Exif\0\0") else exif))
    out.append(_chunk(b"IDAT", body))
    for c in chunks:
        if c[0][1:2].islower() and len(c) == 3 and c[2]:
            out.append(_chunk(c[0], c[1]))
    out.append(_chunk(b"IEND", b""))
    return b"".join(out)


def _exif_bytes(e):
    return e.tobytes() if hasattr(e, "tobytes") and not isinstance(e, (bytes, bytearray, memoryview)) else e or b""


# ---- JPEG ----

def _jpeg(data):
    at, info, icc, size, n, comps, extra = 2, {}, [], None, len(data), 0, {}
    quant, sampling, bits, adobe = {}, [], 8, None
    while True:
        while at < n and data[at] != 0xFF:
            at += 1
        while at < n and data[at] == 0xFF:
            at += 1
        if at >= n:
            raise Broken("not a JPEG: no image")
        m = data[at]
        at += 1
        if m == 0xD8 or 0xD0 <= m <= 0xD7 or m == 1 or m == 0:
            continue
        if m == 0xD9:
            raise Broken("not a JPEG: no image")
        ln = struct.unpack_from(">H", data, at)[0]
        d = data[at + 2:at + ln]
        if len(d) != ln - 2:
            raise Broken("Truncated File Read")
        at += ln
        if m == 0xDA:
            break
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            bits, h, w, comps = struct.unpack(">BHHB", d[:6])
            size = (w, h)
            sampling = [(d[6 + 3 * i], d[7 + 3 * i] >> 4, d[7 + 3 * i] & 15, d[8 + 3 * i]) for i in range(comps)]
            if m in (0xC2, 0xC6, 0xCA, 0xCE):
                info["progressive"] = info["progression"] = 1
        elif m == 0xE0 and d[:4] == b"JFIF":
            info["jfif"] = v = struct.unpack(">H", d[5:7])[0]
            info["jfif_version"] = divmod(v, 256)
            unit, x, y = struct.unpack(">BHH", d[7:12])
            if unit == 1:
                info["dpi"] = (x, y)
            elif unit == 2:
                info["dpi"] = (x * 2.54, y * 2.54)
            info["jfif_unit"], info["jfif_density"] = unit, (x, y)
        elif m == 0xE1 and d[:6] == b"Exif\0\0":
            info["exif"] = info["exif"] + bytes(d[6:]) if "exif" in info else bytes(d)
        elif m == 0xE1 and d[:29] == b"http://ns.adobe.com/xap/1.0/\0":
            info["xmp"] = bytes(d[29:])
        elif m == 0xE2 and d[:12] == b"ICC_PROFILE\0":
            icc.append(bytes(d))
        elif m == 0xEE and d[:5] == b"Adobe":
            info["adobe"] = struct.unpack(">H", d[5:7])[0]
            if len(d) > 11:
                adobe = info["adobe_transform"] = d[11]
        elif m == 0xFE:
            info["comment"] = bytes(d)
        elif m == 0xDB:
            while d:
                wide, k = d[0] >> 4, d[0] & 15
                size_q = 128 if wide else 64
                quant[k] = list(struct.unpack(">64H" if wide else "64B", d[1:1 + size_q]))
                d = d[1 + size_q:]
    if size is None or not size[0] or not size[1]:
        raise Broken("not a JPEG: no image")
    if icc:
        icc.sort(key=lambda p: p[12])
        info["icc_profile"] = b"".join(p[14:] for p in icc) if icc[0][13] == len(icc) else None
    if bits != 8 or comps not in (1, 3):
        return None  # CMYK and 12-bit: Pillow's

    def load():
        w, _ = h.size
        got = N.decode(data, 8 // h.shrink)
        if got is None or got[0] != struct.pack("<II", *h.size):
            raise Broken("image file is truncated or broken")
        return ("L", N.convert(got[1], w, 10, b"", len(got[1]) // 4)) if comps == 1 else ("RGB", got[1])

    h = Header("JPEG", "L" if comps == 1 else "RGB", size, info, load)
    h.shrink = 1  # 2, 4 or 8 after draft()
    h.extra = {"quantization": quant, "layer": sampling, "layers": comps}
    return h


def save_jpeg(im, o):
    mode, (w, h) = im.mode, im.size
    if mode not in ("1", "L", "RGB"):
        raise OSError(f"cannot write mode {mode} as JPEG")
    q, sub = o.get("quality", -1), o.get("subsampling", -1)
    if isinstance(q, str) or o.get("qtables") or sub == "keep":
        raise NeedsPillow("Saving a JPEG with its own tables")
    if not isinstance(q, int):
        raise ValueError("Invalid quality setting")
    if sub in ("4:2:2", 1):
        raise NeedsPillow("Saving a JPEG as 4:2:2")
    q = 75 if q == -1 else max(1, min(100, q))
    if mode == "RGB":
        body = N.save(im._buf, w, h, 1 if sub in (0, "4:4:4") else 0, q)
    else:
        body = N.save(N.convert(im._buf, w, 0, b"", w * h * 4), w, h, 4, q)
    if body is None:
        raise OSError("encoder error when writing image file")
    dpi, extra = [round(v) for v in o.get("dpi", (0, 0))], []

    def marker(m, d, what):
        if len(d) > 65533:
            raise ValueError(f"{what} is too long")
        extra.append(b"\xff" + bytes([m]) + struct.pack(">H", len(d) + 2) + d)

    exif = _exif_bytes(o.get("exif"))
    if exif:
        marker(0xE1, exif, "EXIF data")
    if o.get("xmp"):
        marker(0xE1, b"http://ns.adobe.com/xap/1.0/\0" + o["xmp"], "XMP data")
    icc = o.get("icc_profile")
    if icc:
        parts = [icc[i:i + 65519] for i in range(0, len(icc), 65519)]
        for i, p in enumerate(parts, 1):
            marker(0xE2, b"ICC_PROFILE\0" + bytes([i, len(parts)]) + p, "ICC profile")
    comment = o.get("comment", im.info.get("comment"))
    if comment:
        marker(0xFE, comment.encode() if isinstance(comment, str) else comment, "Comment")
    # The library writes the start and a JFIF marker in the first 20 bytes; density sits at 13.
    head = body[:20]
    if dpi[0] or dpi[1]:
        head = head[:13] + struct.pack(">BHH", 1, *dpi) + head[18:]
    return b"".join([head, *extra, memoryview(body)[20:]])


# ---- WebP, GIF, BMP ----

def _webp(data):
    at, info, size, alpha = 12, {}, None, False
    end = min(len(data), 8 + struct.unpack_from("<I", data, 4)[0])  # what follows the RIFF container isn't part of the picture
    while at + 8 <= end:
        cid, ln = data[at:at + 4], struct.unpack_from("<I", data, at + 4)[0]
        d = data[at + 8:at + 8 + ln]
        if cid == b"VP8X" and at == 12:  # it counts only as the first chunk
            alpha = bool(d[0] & 16)
            if d[0] & 2:
                return None  # animated: Pillow's
            size = (1 + int.from_bytes(d[4:7], "little"), 1 + int.from_bytes(d[7:10], "little"))
        elif cid == b"VP8 ":
            size = size or (struct.unpack("<H", d[6:8])[0] & 0x3FFF, struct.unpack("<H", d[8:10])[0] & 0x3FFF)
        elif cid == b"VP8L":
            v = int.from_bytes(d[1:5], "little")
            size, alpha = size or (1 + (v & 0x3FFF), 1 + (v >> 14 & 0x3FFF)), alpha or bool(v >> 28 & 1)
        elif cid == b"ALPH":
            alpha = True
        elif cid == b"ICCP":
            info["icc_profile"] = bytes(d)
        elif cid == b"EXIF":
            info["exif"] = bytes(d)
        elif cid == b"XMP ":
            info["xmp"] = bytes(d)
        at += 8 + ln + (ln & 1)
    if size is None:
        raise Broken("broken WebP file")
    mode = "RGBA" if alpha else "RGB"
    return Header("WEBP", mode, size, {"loop": 1, "background": (255, 255, 255, 255), "timestamp": 0, "duration": 0, **info}, lambda: (mode, _any(data, alpha, size)))


def _any(data, alpha, size):
    got = N.decode(data)
    if got is None or got[0] != struct.pack("<II", *size):
        raise Broken("image file is truncated or broken")
    return got[1] if alpha else _solid(got[1])


def _solid(px):
    return N.convert(px, len(px) // 4 or 1, 3, b"", len(px))


def save_webp(im, o):
    a = im if im.mode in ("RGB", "RGBA") else im.convert("RGBA" if im.has_transparency_data else "RGB")
    w, h = a.size
    if w > 16383 or h > 16383:
        raise ValueError("encoding error 5: Image size exceeds WebP limit of 16383 pixels")
    if not w or not h:
        raise ValueError("cannot write empty image as WebP")
    exif, icc, xmp = _exif_bytes(o.get("exif")), o.get("icc_profile", im.info.get("icc_profile")), o.get("xmp")
    if exif.startswith(b"Exif\0\0"):
        exif = exif[6:]

    def part(cid, d):
        return cid + struct.pack("<I", len(d)) + d + b"\0" * (len(d) & 1)

    clear = a.mode == "RGBA"
    if o.get("lossless"):
        body = N.save(a._buf, w, h, 2, 0)
        if body is None:
            raise OSError("encoding error")
        if clear and not body[24] & 16:  # say that there is an alpha channel even when it is solid, as Pillow does
            body = body[:24] + bytes([body[24] | 16]) + body[25:]
        body, wrap = body[12:], False
    else:
        q = o.get("quality", 80)
        clear = clear and N.convert(a._buf, w, 11, b"", w * h).count(255) != w * h
        got = N.webp(a._buf, w, h, q, clear)
        if got is None:
            raise OSError("encoding error")
        body, wrap = part(b"ALPH", got[1]) + part(b"VP8 ", got[0]) if clear else part(b"VP8 ", got), clear
    if exif or icc or xmp or wrap:
        flags = (32 if icc else 0) | (16 if clear else 0) | (8 if exif else 0) | (4 if xmp else 0)
        body = b"".join([part(b"VP8X", bytes([flags, 0, 0, 0]) + (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little")), part(b"ICCP", icc) if icc else b"", body,
                         part(b"EXIF", exif) if exif else b"", part(b"XMP ", xmp) if xmp else b""])
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + body


def _gif(data):
    if len(data) < 13:
        raise Broken("broken file header")
    w, h, flags, bg = struct.unpack_from("<HHBB", data, 6)
    reel = Reel(data, w, h)
    if not reel.delays or not w or not h:
        raise Broken("image file is truncated or broken")
    info = {"version": data[:6]}
    if flags & 128:
        info["background"] = bg
    if reel.loop:
        info["loop"] = reel.loop - 1
    reel.tell(0, info)

    def load():
        one = Reel(data, w, h)
        return one.mode, one.start()

    hd = Header("GIF", reel.mode, (w, h), info, load)
    hd.extra = {"reel": reel}
    return hd


class Reel:
    """Plays a GIF. It remembers where it is, so that the next frame takes only that frame's work."""

    def __init__(self, data, w, h):
        self.data, self.size, self._whole, self._said = data, (w, h), False, (None, b"")
        self._map(False)
        self.lock = threading.Lock()  # two threads that play one image take turns
        self.state = bytearray(13 * 8)  # GIF_STATE in play.blood, which also says what the numbers mean
        self.scratch, self.joined, self.kept = bytearray(), bytearray(), bytearray()

    def _map(self, whole):
        got = memoryview(N.gif_map(self.data, whole)).cast("I")
        n, self.mode, self.loop = got[0], "RGBA" if got[1] else "RGB", got[2]
        self.delays, self.comments, self.places = got[3:3 + n], got[3 + n::2].tolist(), got[4 + n::2].tolist()

    @property
    def frames(self):
        """How many there are. Counting them goes through the whole file, so it waits until someone asks."""
        if not self._whole:
            self._map(True)
            self._whole = True
        return len(self.delays)

    @property
    def frame(self):
        """The number of the frame that was drawn last."""
        return memoryview(self.state).cast("Q")[1] - 1

    def tell(self, frame, info):
        """What the file says about a frame. A comment holds until another one comes."""
        if self.delays[frame] == 0xFFFFFFFF:
            info.pop("duration", None)
        else:
            info["duration"] = self.delays[frame]
        end = bisect.bisect_right(self.comments, frame)
        said = self.comments[end - 1] if end else None
        if said != self._said[0]:
            texts = []
            for at in self.places[bisect.bisect_left(self.comments, said):end] if end else ():
                parts = []
                while at < len(self.data) and self.data[at]:
                    parts.append(self.data[at + 1:at + 1 + self.data[at]])
                    at += self.data[at] + 1
                texts.append(b"".join(parts))
            self._said = said, b"\n".join(texts)
        if self._said[1]:
            info["comment"] = self._said[1]
        else:
            info.pop("comment", None)

    def start(self, px=None):
        """The first frame, in `px` if it has the right size."""
        n = self.size[0] * self.size[1] * 4
        if n > 4 * 32_000_000:  # as in bp_gif_play
            raise Broken("image file is truncated or broken")
        self.state[:] = bytes(len(self.state))
        px = px if px is not None and len(px) == n else N.room(n)
        self.go(0, px, self.mode == "RGB")
        return px

    def go(self, frame, px, solid):
        """Draws the frames up to `frame` onto the one in `px`. When one of them is broken, `px` holds the last whole one."""
        while True:
            got = N.gif_play(self.data, px, self.state, self.scratch, self.joined, self.kept, frame + 1, solid)
            if got == 1:
                if self.data[memoryview(self.state).cast("Q")[0]] == 0x3B:  # that was the last one
                    self.scratch, self.joined, self.kept = bytearray(), bytearray(), bytearray()
                return
            if got != 2:
                raise Broken("image file is truncated or broken")
            need = memoryview(self.state).cast("Q")[10:]
            if need[0] > len(self.scratch):
                self.scratch = N.room(need[0])
            if need[1] > len(self.joined):
                self.joined = N.room(need[1])
            if need[2] > len(self.kept):
                kept = N.room(need[2])
                kept[:len(self.kept)] = self.kept
                self.kept = kept


class _Frame:
    """One GIF frame: palette numbers, the palette (RGB) and which number is see-through."""

    __slots__ = ("px", "pal", "clear", "size", "info")

    def __init__(self, px, pal, clear, size, info):
        self.px, self.pal, self.clear, self.size, self.info = px, pal, clear, size, info

    def colors(self):
        p, t = self.pal.ljust(768, b"\0"), bytearray(1024)
        t[0::4], t[1::4], t[2::4], t[3::4] = p[0::3], p[1::3], p[2::3], b"\xff" * 256
        if self.clear is not None:
            t[self.clear * 4 + 3] = 0
        return N.convert(self.px, self.size[0], 2, bytes(t), len(self.px) * 4)

    def used(self):
        return [i for i, n in enumerate(memoryview(N.histogram(self.px, 1, b"")).cast("I")) if n]

    def spare(self):
        """A number no pixel has, and the palette with room for it."""
        if len(self.pal) < 768:
            return len(self.pal) // 3, self.pal + b"\0\0\0"
        used = set(self.used())
        return next((n for n in reversed(range(256)) if n not in used), None), self.pal


def _gif_frame(im, optimize):
    """Any image as a frame, its palette cut down the way Pillow does it."""
    clear = im.info.get("transparency")
    if im.mode not in ("1", "L", "P"):
        if im.mode == "HSV":
            raise ValueError("image has wrong mode")
        im = im.convert("P", palette=1) if im.mode in ("RGB", "RGBA") else im.convert("L")
        clear = im.info.get("transparency")
        if im._alphas and 0 in im._alphas[:len(im._palette) // 3]:
            clear = im._alphas.index(0)
    elif im.mode == "P" and im._alphas and clear is None and 0 in im._alphas[:len(im._palette or b"") // 3]:
        clear = im._alphas.index(0)
    if isinstance(clear, bytes):
        clear = clear.find(b"\0") if b"\0" in clear else None
    if not isinstance(clear, int) or not 0 <= clear < 256:
        clear = None
    gray = im.mode != "P"
    pal = bytes(v for i in range(256) for v in (i, i, i)) if gray else bytes(im._palette or b"")
    f = _Frame(im._buf, pal, clear, im.size, im.info)
    top = max(f.used()) if f.px else 0
    if len(pal) // 3 <= top:  # numbers past the end of the palette are black
        f.pal = pal.ljust((top + 1) * 3, b"\0")
    if optimize and (gray or im.width * im.height < 512 * 512):
        used, n = f.used(), max(1, len(f.pal) // 3)
        full = 1 << (n - 1).bit_length()
        if gray or max(used) >= len(used) or len(used) <= full // 2 and full > 2:
            lut = bytearray(256)
            for new, old in enumerate(used):
                lut[old] = new
            f.px = N.convert(f.px, im.width, 12, bytes(lut), len(f.px))
            f.pal = b"".join(f.pal[i * 3:i * 3 + 3] for i in used)
            f.clear = used.index(clear) if clear in used else None
    return f


def _gif_table(pal):
    bits = max(1, (max(1, len(pal) // 3) - 1).bit_length())
    return bits, pal.ljust(3 << bits, b"\0")


def _per_frame(v, i):
    return v[i] if isinstance(v, (list, tuple)) else v


def save_gif(im, o):
    from . import Image, ImageSequence
    if "palette" in o:
        raise NeedsPillow("Saving a GIF with a given palette")
    if not im.width or not im.height:
        raise SystemError("tile cannot extend outside image")
    optimize = o.get("optimize", True)
    more = o.get("save_all")
    images = (one for seq in (im, *o.get("append_images", ())) for one in ImageSequence.Iterator(seq)) if more else (im,)
    frames, last, first_info = [], None, None
    clear_all, wait, dispose = o.get("transparency"), o.get("duration"), o.get("disposal", im.info.get("disposal"))
    for i, one in enumerate(images):
        one = _pillow.from_pillow(one)
        if not isinstance(one, Image._Ours):
            raise NeedsPillow(f"Saving a {getattr(one, 'mode', '')} image as a GIF frame")
        f = _gif_frame(one, optimize)
        if first_info is None:
            first_info = dict(one.info)
            if wait is None and "duration" in first_info:
                wait = None if more else first_info["duration"]
        if clear_all is not None:
            f.clear = clear_all
        ms = _per_frame(wait, i) if wait is not None else one.info.get("duration", first_info.get("duration", 0))
        how, box, keep = int(_per_frame(dispose, i) or 0), None, f
        if last is not None:
            if f.size != last.size:
                raise ValueError("images do not match")
            delta = N.pair(f.colors(), last.colors(), 1, 0.0)
            box = N.bbox(delta, f.size[0], 4, 0xFFFFFFFF)
            if box is None:  # the same as the frame before: show that one for longer
                frames[-1][1] += ms
                continue
            if frames[-1][2] >= 2:
                box = (0, 0, *f.size)
            elif optimize:  # leave what hasn't changed see-through, which packs smaller
                spare, pal = f.clear, f.pal
                if spare is None:
                    spare, pal = f.spare()
                if spare is not None:
                    px, (w, h) = f.px[:], f.size
                    N.paste(px, w, 0, 0, b"", 0, 0, 0, N.convert(delta, w, 28, b"", len(px)), w, 0, 0, w, h, 1, 3, spare)
                    keep = _Frame(px, pal, spare, f.size, f.info)
        last = f
        frames.append([keep, ms, how, box])
    if any(how >= 2 for _, _, how, _ in frames):
        holes = any(f.clear is not None for f, *_ in frames)
        for i, (f, ms, how, box) in enumerate(frames):
            if how == 0:  # some readers take 0 to mean "as the frame before", so say "leave it" outright
                frames[i][2] = 1
            if how == 2 and holes and f.clear is None:  # so that the space it leaves is cleared to see-through
                n, pal = f.spare()
                if n is not None:
                    frames[i][0] = _Frame(f.px, pal, n, f.size, f.info)
    info = {**first_info, **o}
    base = frames[0][0]
    bits, table = _gif_table(base.pal)
    loop, comment, ground = info.get("loop"), info.get("comment"), info.get("background")
    if isinstance(comment, str):
        comment = comment.encode()
    plain = len(frames) == 1 and base.clear is None and loop is None and not frames[0][1] and not comment and info.get("version") != b"89a"
    if isinstance(ground, tuple):
        ground = next((i for i in range(len(base.pal) // 3) if tuple(base.pal[i * 3:i * 3 + 3]) == ground[:3]), 0)
    out = [b"GIF87a" if plain else b"GIF89a", struct.pack("<HHBBB", *base.size, 128 | bits - 1, ground if isinstance(ground, int) and 0 <= ground < 1 << bits else 0, 0), table]
    if loop is not None:
        out.append(b"!\xff\x0bNETSCAPE2.0\x03\x01" + struct.pack("<HB", loop, 0))
    if comment:
        out += [b"!\xfe", *(bytes([len(c := comment[i:i + 255])]) + c for i in range(0, len(comment), 255)), b"\0"]
    for f, ms, how, box in frames:
        if f.clear is not None or ms or how:
            out.append(struct.pack("<BBBBHBB", 0x21, 0xF9, 4, how << 2 | (f.clear is not None), int(ms / 10), f.clear or 0, 0))
        x, y, x1, y1 = box or (0, 0, *f.size)
        px = f.px if (x, y, x1, y1) == (0, 0, *f.size) else N.crop(f.px, *f.size, x, y, x1 - x, y1 - y, 1, 0)
        n, local = _gif_table(f.pal)
        same = f.pal == base.pal
        out.append(struct.pack("<BHHHHB", 0x2C, x, y, x1 - x, y1 - y, 0 if same else 128 | n - 1))
        if not same:
            out.append(local)
        body = N.gif_data(px, n)
        if body is None:  # a see-through number past the end of the table
            body = N.gif_data(px, 8)
        out.append(body)
    out.append(b";")
    return b"".join(out)


def _bmp(data):
    hs = struct.unpack_from("<I", data, 14)[0]
    if hs < 40:
        return None
    w, h, _planes, bits, comp = struct.unpack_from("<iiHHI", data, 18)
    if bits not in (24, 32) or comp not in (0, 3) or w <= 0 or not h:
        return None  # palettes and run lengths: Pillow's
    xr, yr = struct.unpack_from("<ii", data, 38)
    alpha = bits == 32 and comp == 3 and hs >= 56 and struct.unpack_from("<I", data, 66)[0] == 0xFF000000
    mode = "RGBA" if alpha else "RGB"
    return Header("BMP", mode, (w, abs(h)), {"dpi": (xr / 39.3701, yr / 39.3701), "compression": comp}, lambda: (mode, _any(data, alpha, (w, abs(h)))))


def save_bmp(im, o):
    w, h = im.size
    if im.mode == "RGBA":
        row = w * 4
        px = bytearray(im._buf)
        px[0::4], px[2::4] = px[2::4], px[0::4]
        head = struct.pack("<IiiHHIIiiII", 108, w, h, 1, 32, 3, row * h, 3780, 3780, 0, 0) + struct.pack("<IIII", 0xFF0000, 0xFF00, 0xFF, 0xFF000000) + b"BGRs" + b"\0" * 48
        tab = b""
    elif im.mode in ("RGB",):
        row, px = w * 3, N.convert(im._buf, w, 20, b"", w * h * 3)
        head, tab = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, (row + 3 & ~3) * h, 3780, 3780, 0, 0), b""
    elif im.mode in ("L", "P"):
        row, px = w, im._buf
        pal = im._palette if im.mode == "P" else bytes(v for i in range(256) for v in (i, i, i))
        tab = b"".join(bytes((pal[i + 2], pal[i + 1], pal[i], 0)) for i in range(0, len(pal) // 3 * 3, 3))
        head = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 8, 0, (row + 3 & ~3) * h, 3780, 3780, len(tab) // 4, len(tab) // 4)
    else:
        raise OSError(f"cannot write mode {im.mode} as BMP")
    pad, m = b"\0" * (-row % 4), memoryview(px)
    off = 14 + len(head) + len(tab)
    body = b"".join(x for y in range(h - 1, -1, -1) for x in (m[y * row:(y + 1) * row], pad))
    return b"BM" + struct.pack("<IHHI", off + len(body), 0, 0, off) + head + tab + body


SAVE = {"PNG": save_png, "JPEG": save_jpeg, "JPG": save_jpeg, "WEBP": save_webp, "GIF": save_gif, "BMP": save_bmp}


def format_for(path):
    return EXTENSION.get(os.path.splitext(os.fsdecode(path))[1].lower())


def single(v):
    """`v` as a 32-bit number."""
    return struct.unpack("f", struct.pack("f", v))[0]
