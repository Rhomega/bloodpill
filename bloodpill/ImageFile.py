"""Images that come from files."""
from . import _pillow
from .Image import ImageFile  # noqa: F401

LOAD_TRUNCATED_IMAGES = False
MAXBLOCK = 65536


def __getattr__(name):
    if name in ("Parser", "PyDecoder", "PyEncoder", "StubImageFile", "ERRORS", "SAFEBLOCK"):
        return getattr(_pillow.module("ImageFile", f"ImageFile.{name}"), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
