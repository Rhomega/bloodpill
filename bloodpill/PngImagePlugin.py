"""Text and other extra pieces for PNG files."""
import zlib

from .Image import ImageFile as PngImageFile  # noqa: F401


class iTXt(str):
    """Text with its language and translated key."""

    def __new__(cls, text, lang=None, tkey=None):
        self = str.__new__(cls, text)
        self.lang, self.tkey = lang, tkey
        return self


class PngInfo:
    """What `save(pnginfo=...)` writes beside the pixels."""

    def __init__(self):
        self.chunks = []

    def add(self, cid, data, after_idat=False):
        self.chunks.append((cid, data, True) if after_idat else (cid, data))

    def add_itxt(self, key, value, lang="", tkey="", zip=False):
        key = key if isinstance(key, bytes) else key.encode("latin-1", "strict")
        value, lang, tkey = (v if isinstance(v, bytes) else v.encode("utf-8", "strict") for v in (value, lang, tkey))
        self.add(b"iTXt", key + (b"\0\1\0" if zip else b"\0\0\0") + lang + b"\0" + tkey + b"\0" + (zlib.compress(value) if zip else value))

    def add_text(self, key, value, zip=False):
        if isinstance(value, iTXt):
            return self.add_itxt(key, value, value.lang or b"", value.tkey or b"", zip=zip)
        if not isinstance(value, bytes):
            try:
                value = value.encode("latin-1", "strict")
            except UnicodeError:
                return self.add_itxt(key, value, zip=zip)
        key = key if isinstance(key, bytes) else key.encode("latin-1", "strict")
        return self.add(b"zTXt", key + b"\0\0" + zlib.compress(value)) if zip else self.add(b"tEXt", key + b"\0" + value)
