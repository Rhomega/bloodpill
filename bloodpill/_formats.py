"""File headers and metadata: what a file is, without touching its pixels, and the wrapping around pixels when saving."""
from __future__ import annotations

import bisect
import io
import os
import struct
import threading
import zlib

from . import _native as N
from . import _pillow
from ._pillow import NeedsPillow

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
EXTENSION = {".png": "PNG", ".apng": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".jpe": "JPEG", ".jfif": "JPEG", ".webp": "WEBP", ".gif": "GIF", ".bmp": "BMP", ".dib": "DIB", ".tif": "TIFF", ".tiff": "TIFF"}
MIME = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif", "BMP": "image/bmp", "TIFF": "image/tiff"}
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
        self.check = None  # a quicker way than load() to see that the file is whole
        self.end = None  # and quicker still: what a whole file ends in, if that is enough


class Broken(OSError):
    pass


def name_of(data):
    """The format of a file this package can't read, if it can tell."""
    if data[4:8] == b"ftyp":
        return "AVIF" if data[8:12] in (b"avif", b"avis") else "HEIF"
    return next((n for magic, n in _OTHERS if data.startswith(magic)), None)


class Source:
    """A file that is read only as far as it is needed: first its start, and the rest when someone asks for the pixels. Until then it
    has to stay as it is, as with Pillow. A file that fits into the first read is done with at once."""

    FIRST = 1 << 16

    def __init__(self, f, own=False):
        """`f` is an open file, which is closed after use if it is our `own`, or all of a file's bytes."""
        self.f, self.own, self.data, self._lock = f, own, b"", threading.Lock()
        if isinstance(f, bytes):
            self.f, self.data = None, f
            return
        try:
            self.more(self.FIRST)
        except BaseException:
            self.close()
            raise

    def more(self, n):
        """Reads on until `data` has `n` bytes or the file ends. A short answer doesn't mean the end, except an empty one."""
        parts, got = [self.data], len(self.data)
        while got < n:
            d = self.f.read(n - got)
            if not d:
                self.data = b"".join(parts)
                return self.close()
            parts.append(d)
            got += len(d)
        self.data = b"".join(parts)

    def header(self):
        """What `read` says. Only a file whose header doesn't fit into the start is read further."""
        while True:
            head = why = None
            try:
                head = read(self.data, self.all)
            except Broken as e:
                why = str(e)
            if self.f is None or why is None:
                if head and self.f is not None:
                    self.data = None  # all() starts over
                return head, why
            self.more(len(self.data) * 16) if len(self.data) == self.FIRST else self.all()

    def all(self):
        """The whole file."""
        with self._lock:
            f = self.f
            if f is not None:
                f.seek(0)
                self.data = f.read()
                self.close()
            elif self.data is None:
                raise ValueError("Operation on closed image")
            return self.data

    def ends_in(self, mark):
        """Whether these are the file's last bytes, without reading the rest. If so, it is done with, as after Pillow's verify()."""
        with self._lock:
            f = self.f
            if f is None:
                return self.data is not None and self.data.endswith(mark)
            f.seek(-len(mark), 2)
            if f.read() != mark:
                return False
            if self.own:
                self.close()
            return True

    def again(self):
        """The file from its start, for another reader."""
        if self.f is None:
            return io.BytesIO(self.data)
        self.data = None
        if self.own and not isinstance(self.f, io.BufferedReader):
            self.f = io.BufferedReader(self.f)  # one for good, since a reader that is let go of closes the file
        self.f.seek(0)
        return self.f

    def close(self):
        """Lets go of the file. One that the caller opened stays open."""
        f, self.f = self.f, None
        if self.own and f is not None:
            f.close()


def read(data, whole):
    """A Header, or None when the format isn't one BloodPill reads. Raises Broken for damaged files, and when `data`, the start of the
    file, ends too early. `whole()` gives all of it."""
    try:
        if data.startswith(PNG_MAGIC):
            return _png(data, whole)
        if data.startswith(b"\xff\xd8\xff"):
            return _jpeg(data, whole)
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return _webp(whole())  # what it says about itself may come after the pixels
        if data[:6] in (b"GIF87a", b"GIF89a"):
            return _gif(data, whole)
        if data[:2] == b"BM":
            return _bmp(data, whole)
        if data[:4] in (b"II*\0", b"MM\0*"):
            return _tiff(data, whole)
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


def _png(data, whole):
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
        data = whole()
        n = len(data)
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
                    info["exif"] = b"Exif\0\0" + bytes(d)
                _text(c, d, text)
            except (ValueError, zlib.error, IndexError):
                pass
            p += 12 + ln
        info.update(text)
        return mode, px

    def check():
        # The checksums of the pixels and of all that follows them, as in Pillow; those before are checked when the file is opened.
        data = memoryview(whole())
        p, n = at, len(data)
        while p + 8 <= n:
            ln, c = struct.unpack_from(">I4s", data, p)
            if c == b"IEND":
                return
            if not c.replace(b"_", b"a").isalnum():
                raise SyntaxError(f"broken PNG file (chunk {c!r})")
            end = p + 8 + ln
            if end > n:
                raise Broken("Truncated File Read")
            if end + 4 > n:
                raise SyntaxError(f"broken PNG file (incomplete checksum in {c!r})")
            if zlib.crc32(data[p + 4:end]) != struct.unpack_from(">I", data, end)[0]:
                raise SyntaxError(f"broken PNG file (bad header checksum in {c!r})")
            p = end + 4
        if n - p >= 4:
            raise SyntaxError(f"broken PNG file (chunk {bytes(data[p + 4:])!r})")
        raise Broken("truncated PNG file")

    h = Header("PNG", mode, size, info, load)
    h.extra = {"text": text, "palette": plte}
    h.check = check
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
    if len(body) < 1 << 20:
        out.append(_chunk(b"IDAT", body))
    else:
        out += [struct.pack(">I", len(body)) + b"IDAT", body, struct.pack(">I", zlib.crc32(body, zlib.crc32(b"IDAT")))]
    for c in chunks:
        if c[0][1:2].islower() and len(c) == 3 and c[2]:
            out.append(_chunk(c[0], c[1]))
    out.append(_chunk(b"IEND", b""))
    return b"".join(out) if len(body) < 1 << 20 else tuple(out)  # a large one is written piece by piece, not copied once more


def _exif_bytes(e):
    return e.tobytes() if hasattr(e, "tobytes") and not isinstance(e, (bytes, bytearray, memoryview)) else e or b""


# ---- JPEG ----

def _jpeg(data, whole):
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
    mode = "L" if comps == 1 else "RGB"
    more = {"quantization": quant, "layer": sampling, "layers": comps, "shrink": 1, "size": size}  # 2, 4 or 8 after draft(), and what that leaves

    def load():
        px = N.jpeg(whole(), 8 // more["shrink"], more["size"], comps == 1)
        if px is None:
            raise Broken("image file is truncated or broken")
        return mode, px

    def check():
        # Pillow looks no further than the header. This also looks for the mark at the end, which a file that was cut short lacks.
        # Without it the pixels decide. Damage further in shows when the picture is loaded.
        if whole().rfind(b"\xff\xd9", at) < 0:
            load()

    h = Header("JPEG", mode, size, info, load)
    h.extra, h.check, h.end = more, check, b"\xff\xd9"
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
        body = N.save(im._buf, w, h, 4, q)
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


def _gif(data, whole):
    if len(data) < 13:
        raise Broken("broken file header")
    w, h, flags, bg = struct.unpack_from("<HHBB", data, 6)
    reel = Reel(data, w, h, whole)
    if not reel.delays or not w or not h:
        raise Broken("image file is truncated or broken")
    info = {"version": data[:6]}
    if flags & 128:
        info["background"] = bg
    if reel.loop:
        info["loop"] = reel.loop - 1
    reel.tell(0, info)

    def load():
        one = Reel(whole(), w, h)
        return one.mode, one.start()

    hd = Header("GIF", reel.mode, (w, h), info, load)
    hd.extra = {"reel": reel}
    return hd


class Reel:
    """Plays a GIF. It remembers where it is, so that the next frame takes only that frame's work."""

    def __init__(self, data, w, h, whole=None):
        """`data` may be the start of the file, up to its first frame at least, if `whole()` gives all of it."""
        self._rest = whole
        self.data, self.size, self._whole, self._said = data, (w, h), False, (None, b"")
        self._map(False)
        self.lock = threading.Lock()  # two threads that play one image take turns
        self.state = bytearray(13 * 8)  # GIF_STATE in play.blood, which also says what the numbers mean
        self.scratch, self.joined, self.kept = bytearray(), bytearray(), bytearray()

    def _all(self):
        rest = self._rest
        if rest is not None:
            self.data, self._rest = rest(), None

    def _map(self, whole):
        got = N.gif_map(self.data, whole)
        if got is None:
            raise Broken("image file is truncated or broken")
        got = memoryview(got).cast("I")
        n, self.mode, self.loop = got[0], "RGBA" if got[1] else "RGB", got[2]
        self.delays, self.comments, self.places = got[3:3 + n], got[3 + n::2].tolist(), got[4 + n::2].tolist()

    @property
    def frames(self):
        """How many there are. Counting them goes through the whole file, so it waits until someone asks."""
        if not self._whole:
            self._all()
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
        self._all()
        self.state[:] = bytes(len(self.state))
        px = px if px is not None and len(px) == n else N.room(n)
        self.go(0, px, self.mode == "RGB")
        return px

    def go(self, frame, px, solid):
        """Draws the frames up to `frame` onto the one in `px`. When one of them is broken, `px` holds the last whole one."""
        while True:
            got = N.gif_play(self.data, px, self.state, self.scratch, self.joined, self.kept, frame + 1, solid)
            if got == 1:
                at = memoryview(self.state).cast("Q")[0]
                if self.data[at:at + 1] in (b"", b";"):  # that was the last one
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


def _bmp(data, whole):
    hs = struct.unpack_from("<I", data, 14)[0]
    if hs < 40:
        return None
    w, h, planes, bits, comp = struct.unpack_from("<iiHHI", data, 18)
    if bits == 8 and not comp and w > 0 and h:
        return _bmp8(data, whole, hs, w, h)
    if bits not in (24, 32) or comp not in (0, 3) or w <= 0 or not h:
        return None  # smaller palettes and run lengths: Pillow's
    xr, yr = struct.unpack_from("<II", data, 38)
    alpha = bits == 32 and comp == 3 and hs >= 56 and struct.unpack_from("<I", data, 66)[0] == 0xFF000000
    mode = "RGBA" if alpha else "RGB"

    def load():
        d = whole()
        row = w * bits // 8
        gap = -row % 4
        less = struct.unpack_from("<I", d, 10)[0] + (row + gap) * abs(h) - len(d)
        if 0 < less <= gap:  # only what fills up the last row is missing
            d += bytes(less)
        if planes != 1:  # nobody minds
            d = d[:26] + b"\1\0" + d[28:]
        return mode, _any(d, alpha, (w, abs(h)))
    return Header("BMP", mode, (w, abs(h)), {"dpi": (xr / 39.3701, yr / 39.3701), "compression": comp}, load)


_GRAYS = bytes(v for i in range(256) for v in (i, i, i, 0))


def _bmp8(data, whole, hs, w, h):
    """One byte a pixel, gray or with a palette."""
    xr, yr, used = struct.unpack_from("<III", data, 38)
    used = used or 256
    at, start = 14 + hs, struct.unpack_from("<I", data, 10)[0]
    if not 2 < used <= 256 or start < at + used * 4:
        return None
    tab = data[at:at + used * 4]
    if len(tab) < used * 4:
        raise Broken("broken file header: no palette")
    pal = bytearray(used * 3)
    pal[0::3], pal[1::3], pal[2::3] = tab[2::4], tab[1::4], tab[0::4]
    mode = "L" if tab == _GRAYS[:used * 4] or pal == bytes(v for i in range(used) for v in (i, i, i)) else "P"

    def load():
        d, row, n = memoryview(whole())[start:], w + 3 & ~3, abs(h)
        if len(d) < row * (n - 1) + w:
            raise Broken("image file is truncated or broken")
        px = N.rows(d, w, n, row, h > 0)
        if px is None:
            raise Broken("image file is truncated or broken")
        return mode, px

    head = Header("BMP", mode, (w, abs(h)), {"dpi": (xr / 39.3701, yr / 39.3701), "compression": 0}, load)
    head.extra = {"palette": bytes(pal) if mode == "P" else None}
    return head


# ---- TIFF ----

#: What a plain TIFF file may say about itself to be read here; anything more, and Pillow reads it. Values by tag number, where only some will do.
_TIFF = {254: (0,), 256: None, 257: None, 258: None, 259: (1,), 262: (1, 2, 3), 273: None, 274: (1,), 277: (1, 2, 3, 4), 278: None, 279: None, 282: None, 283: None, 284: (1,), 296: None,
         305: None, 306: None, 320: None, 338: (2,), 339: None}
_TIFF_TYPES = {1: ("B", 1), 2: ("s", 1), 3: ("H", 2), 4: ("I", 4), 5: ("II", 8)}


def _tiff(data, whole):
    """The plain kind: one picture, not compressed, in strips. None for any other, or when the description lies further on in the file."""
    e = "<" if data[:2] == b"II" else ">"
    at = struct.unpack_from(e + "I", data, 4)[0]
    if at + 2 > len(data):
        return None
    n = struct.unpack_from(e + "H", data, at)[0]
    if not n or at + 2 + n * 12 + 4 > len(data) or struct.unpack_from(e + "I", data, at + 2 + n * 12)[0]:
        return None
    tags = {}
    for i in range(at + 2, at + 2 + n * 12, 12):
        tag, kind, count = struct.unpack_from(e + "HHI", data, i)
        if tag not in _TIFF or tag in tags or kind not in _TIFF_TYPES or not count or count > 1 << 16:
            return None
        code, size = _TIFF_TYPES[kind]
        p = i + 8 if size * count <= 4 else struct.unpack_from(e + "I", data, i + 8)[0]
        if p + size * count > len(data):
            return None
        if (kind == 2) != (tag in (305, 306)) or kind == 5 and tag not in (282, 283) or tag == 320 and kind != 3:
            return None
        if kind == 2:
            v = data[p:p + count].split(b"\0")[0].decode("latin-1")
        else:
            v = struct.unpack_from(f"{e}{count}{code}" if kind != 5 else e + code * count, data, p)
            if kind == 5:
                if not all(v[1::2]):
                    return None
                v = tuple(a / b for a, b in zip(v[::2], v[1::2]))
            if _TIFF[tag] is not None and (count > 1 or v[0] not in _TIFF[tag]) or count > 1 and tag in (256, 257, 277, 278, 282, 283, 296):
                return None
            if count == 1:
                v = v[0]
        tags[tag] = v
    w, h, k, light, starts, sizes = (tags.get(t) for t in (256, 257, 277, 262, 273, 279))
    k = k or 1
    bits = tags.get(258, 1)
    if bits != 1 and bits != 8 and bits != 16:
        bits = 8 if k > 1 and bits == (8,) * k else 0
    mode = {(1, 1, 1): "1", (1, 1, 8): "L", (1, 2, 8): "LA", (1, 1, 16): "I;16" if e == "<" else None, (2, 3, 8): "RGB", (2, 4, 8): "RGBA", (3, 1, 8): "P"}.get((light, k, bits))
    if not isinstance(w, int) or not isinstance(h, int) or not w or not h or mode is None or starts is None or sizes is None or 259 not in tags or (338 in tags) != (k in (2, 4)):
        return None
    if tags.get(339, 1) not in (1, (1,) * k):
        return None
    colors = tags.get(320)
    if (mode == "P") != (type(colors) is tuple and len(colors) == 768):
        return None
    starts, sizes = ((v,) if isinstance(v, int) else v for v in (starts, sizes))
    row, tall = (w * k * bits + 7) // 8, tags.get(278, h)
    if not isinstance(tall, int) or not tall or len(starts) != len(sizes) or len(starts) != (h + tall - 1) // tall:
        return None
    if any(n != row * min(tall, h - i * tall) for i, n in enumerate(sizes)):
        return None
    info = {"compression": "raw"}
    x, y, unit = tags.get(282, 1), tags.get(283, 1), tags.get(296)
    if x and y:
        if unit == 3:
            info["dpi"] = x * 2.54, y * 2.54
        elif unit in (2, None):
            info["dpi"] = x, y
        if unit not in (2, 3):
            info["resolution"] = x, y

    def load():
        d = memoryview(whole())
        if all(a + n == b for a, n, b in zip(starts, sizes, starts[1:])):
            d = d[starts[0]:starts[0] + row * h]
        else:
            d = memoryview(b"".join(d[a:a + n] for a, n in zip(starts, sizes)))
        if len(d) != row * h:
            raise Broken("image file is truncated or broken")
        if mode == "RGB":
            return mode, N.convert(d, w, 5, b"", w * h * 4)
        if mode == "LA":
            return mode, N.convert(d, w, 7, b"", w * h * 4)
        if mode == "1":
            return mode, N.convert(d, w, 25, b"", w * h)
        return mode, d  # as they lie in the file

    head = Header("TIFF", mode, (w, h), info, load)
    head.extra = {"tag_v2": tags, "palette": bytes(v >> 8 for i in range(256) for v in colors[i::256]) if colors else None}
    return head


def save_bmp(im, o):
    w, h = im.size
    if im.mode == "RGBA":
        row, how = w * 4, (31, 4, 4)
        head = struct.pack("<IiiHHIIiiII", 108, w, h, 1, 32, 3, row * h, 3780, 3780, 0, 0) + struct.pack("<IIII", 0xFF0000, 0xFF00, 0xFF, 0xFF000000) + b"BGRs" + b"\0" * 48
        tab = b""
    elif im.mode in ("RGB",):
        row, how = w * 3, (20, 4, 3)
        head, tab = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, (row + 3 & ~3) * h, 3780, 3780, 0, 0), b""
    elif im.mode in ("L", "P"):
        row, how = w, (0, 1, 1)
        tab = _GRAYS
        if im.mode == "P":
            pal = im._palette or b""
            pal = pal[:len(pal) // 3 * 3]
            tab = bytearray(len(pal) // 3 * 4)
            tab[0::4], tab[1::4], tab[2::4] = pal[2::3], pal[1::3], pal[0::3]
        head = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 8, 0, (row + 3 & ~3) * h, 3780, 3780, len(tab) // 4, len(tab) // 4)
    else:
        raise OSError(f"cannot write mode {im.mode} as BMP")
    off = 14 + len(head) + len(tab)
    head = b"BM" + struct.pack("<IHHI", off + (row + 3 & ~3) * h, 0, 0, off) + head + tab
    out = N.bmp(im._buf, w, *how, head) if w and h else head
    if out is None:
        raise OSError("encoder error when writing image file")
    return out


def save_tiff(im, o):
    """Without compression, the same file as Pillow writes. Anything more is left to Pillow."""
    (w, h), mode = im.size, im.mode
    if not o.keys() <= {"dpi", "compression"} or o.get("compression", im.info.get("compression") or "raw") not in (None, "raw", 0) or im.info.get("icc_profile") or hasattr(im, "tag_v2") or not w or not h:
        raise NeedsPillow("Saving this kind of TIFF file")
    dpi = o.get("dpi")
    if dpi and not (type(dpi) is tuple and len(dpi) == 2 and all(type(v) is int and 0 < v < 1 << 31 for v in dpi)) or mode not in _TIFF_SAVE or w * h >= 1 << 28:
        raise NeedsPillow("Saving this kind of TIFF file")
    k, bits, light, how = _TIFF_SAVE[mode]
    n, far, tags = (w * k * bits + 7) // 8 * h, b"", [(256, 4, 1, w), (257, 4, 1, h)]
    at = 14 + 12 * (8 + (bits > 1) + (k > 1) + (k in (2, 4)) + (mode == "P") + 3 * bool(dpi))
    if bits > 1:
        if k == 1:
            tags.append((258, 3, 1, bits))
        elif k == 2:
            tags.append((258, 3, 2, bits | bits << 16))
        else:
            tags.append((258, 3, k, at))
            far = struct.pack(f"<{k}H", *(bits,) * k)
    tags += [(259, 3, 1, 1), (262, 3, 1, light), (273, 4, 1, 0)]
    if k > 1:
        tags.append((277, 3, 1, k))
    tags += [(278, 4, 1, h), (279, 4, 1, n)]
    if dpi:
        tags += [(282, 5, 1, at + len(far)), (283, 5, 1, at + len(far) + 8)]
        far += struct.pack("<4I", dpi[0], 1, dpi[1], 1)
    tags.append((284, 3, 1, 1))
    if dpi:
        tags.append((296, 3, 1, 2))
    if mode == "P":
        pal = im._palette or b""
        pal = pal[:len(pal) // 3 * 3]
        tags.append((320, 3, 768, at + len(far)))
        far += b"".join(bytes(b for v in pal[i::3] for b in (0, v)).ljust(512, b"\0") for i in range(3))
    if k in (2, 4):
        tags.append((338, 3, 1, 2))
    start = at + len(far)
    head = struct.pack("<2sHIH", b"II", 42, 8, len(tags)) + b"".join(struct.pack("<HHII", *t[:3], start if t[0] == 273 else t[3]) for t in tags) + bytes(4) + far
    return head, im._buf if how is None else N.convert(im._buf, w, how | 256, b"", n)


#: values a pixel, bits a value, what they mean to TIFF, how they are laid out
_TIFF_SAVE = {"1": (1, 1, 1, 24), "L": (1, 8, 1, None), "I;16": (1, 16, 1, None), "P": (1, 8, 3, None), "LA": (2, 8, 1, 6), "RGB": (3, 8, 2, 4), "RGBA": (4, 8, 2, None)}


SAVE = {"PNG": save_png, "JPEG": save_jpeg, "JPG": save_jpeg, "WEBP": save_webp, "GIF": save_gif, "BMP": save_bmp, "TIFF": save_tiff}


def format_for(path):
    return EXTENSION.get(os.path.splitext(os.fsdecode(path))[1].lower())


def single(v):
    """`v` as a 32-bit number."""
    return struct.unpack("f", struct.pack("f", v))[0]
