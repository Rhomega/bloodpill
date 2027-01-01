"""Standing in for Pillow, and handing over to it.

Pillow, when installed, is loaded only when something needs it, under the private name `_bloodpill_pillow`, so it never
collides with this package standing in as `PIL`.
"""
from __future__ import annotations

import importlib
import importlib.machinery
import importlib.util
import os
import sys
import types

ALIAS = "_bloodpill_pillow"
#: Pillow modules that this package has itself. Everything else is Pillow's.
COVERED = ("Image", "ImageDraw", "ImageFont", "ImageColor", "ImageOps", "ImageChops", "ImageFile", "ImageSequence", "ImageStat", "ImageEnhance", "ImageFilter",
        "PngImagePlugin", "ExifTags")
THEIRS = ("ImageCms", "ImageDraw2", "ImageGrab", "ImageMath", "ImageMode", "ImageMorph", "ImagePalette", "ImagePath", "ImageQt", "ImageShow", "ImageText",
          "ImageTk", "ImageTransform", "ImageWin", "PSDraw", "TiffTags", "features", "GimpGradientFile", "PaletteFile", "FontFile")
#: The Pillow whose commands these are.
PILLOW_VERSION = "13.0.0"


class UnidentifiedImageError(OSError):
    """The file is not an image, or not one that can be read here."""


class NeedsPillow(ImportError, NotImplementedError):
    """Something this package doesn't cover, with no Pillow installed to pass it to."""

    def __init__(self, what: str):
        super().__init__(f"{what} isn't covered by bloodpill. To add it, run: pip install pillow")


_found: str | None | bool = False


def find() -> str | None:
    """The folder of the installed Pillow, or None."""
    global _found
    if _found is False:
        _found = None
        for p in sys.path:
            d = os.path.join(p or ".", "PIL")
            try:
                names = os.listdir(d)
            except OSError:
                continue
            if any(n.startswith("_imaging.") for n in names):
                _found = d
                break
    return _found


def module(name: str, what: str | None = None):
    """Pillow's own module `name` ("" for the package), or NeedsPillow."""
    got = sys.modules.get(f"{ALIAS}.{name}")
    if got is not None and not getattr(getattr(got, "__spec__", None), "_initializing", False):
        return got
    where = find()
    if not where:
        raise NeedsPillow(what or name)
    if ALIAS not in sys.modules:
        spec = importlib.util.spec_from_file_location(ALIAS, os.path.join(where, "__init__.py"), submodule_search_locations=[where])
        pkg = importlib.util.module_from_spec(spec)
        sys.modules[ALIAS] = pkg
        try:
            spec.loader.exec_module(pkg)
        except BaseException:
            del sys.modules[ALIAS]
            raise
    return importlib.import_module(f"{ALIAS}.{name}") if name else sys.modules[ALIAS]


# ---- carrying images across ----

def to_pillow(v):
    """Our images inside `v` as Pillow's. Where the pixels lie in memory as Pillow's do, both use the same; Pillow copies them before it changes any."""
    from . import Image, ImageFont
    if isinstance(v, Image._Ours):
        v.load()
        P, m = module("Image"), v._mode
        if not v.width or not v.height:
            im = P.new(m, v.size)
        elif m in Image._SHARED:
            im = P.frombuffer(m, v.size, v._pixels, "raw", m, 0, 1)
        elif m == "RGB":
            im = P.frombytes(m, v.size, v._pixels, "raw", "RGBX")
        elif m == "1":
            im = P.frombytes(m, v.size, v._pixels, "raw", "1;8")
        else:
            im = P.frombytes(m, v.size, v.tobytes(), "raw", m)
        if m == "P" and v._palette:
            im.putpalette(v._palette)
        im.info = dict(v.info)
        return im
    if isinstance(v, ImageFont.FreeTypeFont):
        return v._pillow_font()
    if isinstance(v, (list, tuple)):
        return type(v)(*map(to_pillow, v)) if hasattr(v, "_fields") else type(v)(map(to_pillow, v))
    if isinstance(v, dict):
        return {k: to_pillow(x) for k, x in v.items()}
    return v


def pixels(v, share=False):
    """The pixels of Pillow's image `v` as this package keeps them: a copy, or with `share` perhaps a view of the same memory, if nobody else has `v`."""
    from . import Image
    from . import _native as N
    w, h = v.size
    v.load()
    if w and h and hasattr(v, "__arrow_c_array__"):
        try:
            px = N.from_arrow(v.__arrow_c_array__()[1], w * h * Image._SIZES[v.mode], v.mode in Image._THREE, share)
            if px is not None:
                return px
        except ValueError:  # a large one, kept in several pieces
            pass
    return Image.frombytes(v.mode, v.size, v.tobytes())._pixels


def palette(v):
    return bytes(v.getpalette("RGB")) if v.mode == "P" else None


def from_pillow(v):
    """Pillow's images inside `v` as BloodPill images. One in a mode we don't have stays Pillow's."""
    P = sys.modules.get(ALIAS + ".Image")
    if P is None:
        return v
    from . import Image
    if isinstance(v, P.Image):
        if v.mode not in Image._SIZES:
            return v
        im = Image.Image()
        im._mode, im._size, im._pixels = v.mode, v.size, pixels(v)
        if v.mode == "P":
            im._palette = palette(v)
        im.info = dict(v.info)
        im.format = v.format
        return im
    if type(v) in (list, tuple):
        return type(v)(map(from_pillow, v))
    return v


def call(module_name: str, path: str, *args, **kw):
    """Runs Pillow's `module_name.path(...)` on our images."""
    f = module(module_name, f"{module_name}.{path}")
    for part in path.split("."):
        f = getattr(f, part)
    return from_pillow(f(*map(to_pillow, args), **{k: to_pillow(v) for k, v in kw.items()}))


# ---- standing in as PIL ----

class _Passed(types.ModuleType):
    """A Pillow module we don't have. Its functions take and return our images.

    Without Pillow it can still be imported, since many programs import more than they use. Using it raises NeedsPillow.
    """

    def __getattr__(self, name):
        if name.startswith("__") or name == "_own_spec":
            raise AttributeError(name)
        sub = self.__dict__["_name"]
        v = getattr(module(sub, f"{sub}.{name}"), name)
        if isinstance(v, types.FunctionType):
            def passed(*a, _f=v, **k):
                return from_pillow(_f(*map(to_pillow, a), **{x: to_pillow(y) for x, y in k.items()}))
            passed.__name__ = passed.__qualname__ = name
            passed.__doc__ = v.__doc__
            return passed
        return v


class _Finder:
    def find_spec(self, name, path=None, target=None):
        if name == "PIL" or name.startswith("PIL."):
            sub = name[4:]
            if sub and sub not in COVERED and not (_has(sub) if find() else sub in THEIRS or sub.endswith("ImagePlugin")):
                return None
            return importlib.machinery.ModuleSpec(name, self, is_package=name == "PIL", origin=__file__)
        return None

    def create_module(self, spec):
        sub = spec.name[4:]
        if not sub:
            m = types.ModuleType("PIL", "bloodpill, standing in for Pillow")
            m.__version__ = PILLOW_VERSION
            m.UnidentifiedImageError = UnidentifiedImageError
            return m
        if sub in COVERED:
            m = importlib.import_module(f"{__package__}.{sub}")
            m.__dict__.setdefault("_own_spec", m.__spec__)
            return m
        m = _Passed(spec.name)
        m._name = sub
        return m

    def exec_module(self, m):
        if "_own_spec" in m.__dict__:  # the import system has just relabelled our module; put its own label back
            m.__spec__ = m._own_spec
            m.__loader__ = m.__spec__.loader


def _has(sub: str) -> bool:
    d = find()
    return os.path.exists(os.path.join(d, sub + ".py")) or any(n.startswith(sub + ".") for n in os.listdir(d))


def replace_pillow() -> None:
    """From here on, `import PIL` and `from PIL import Image` give this package, in this process."""
    if any(isinstance(f, _Finder) for f in sys.meta_path):
        return
    if any(n == "PIL" or n.startswith("PIL.") for n in sys.modules):
        raise RuntimeError("replace_pillow() must run before anything imports PIL")
    sys.meta_path.insert(0, _Finder())
