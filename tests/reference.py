"""Pillow gives slightly different pixels on ARM than on Intel and AMD in a few operations: its own arithmetic is rounded once less there, wherever
the compiler joins a multiplication and an addition. BloodPill gives the same bytes everywhere, those of Pillow on Intel and AMD.
Set PILLOW_REFERENCE=<folder> to run a check on ARM against that: a run on x86-64 writes Pillow's results there as short digests,
and a run with the same arguments on another kind of processor reads them for the results that differ from its own Pillow's."""
import atexit
import hashlib
import os
import platform
import sys

FOLDER = os.environ.get("PILLOW_REFERENCE")
WRITES = platform.machine() == "x86_64"
SIZE = 6
_name = "-".join([os.path.basename(sys.argv[0]).removesuffix(".py")] + [a for a in sys.argv[1:] if a.isalnum()])
_path = os.path.join(FOLDER, _name) if FOLDER else None
_notes = bytearray()
if _path and not WRITES:
    _notes += open(_path, "rb").read()
_at = 0
matched = 0  # results that differ from Pillow's here and equal Pillow's on x86-64


def digest(v):
    if hasattr(v, "tobytes"):
        v = repr((v.mode, v.size)).encode() + v.tobytes() + (bytes(v.getpalette("RGB") or b"") if v.mode == "P" else b"")
    return hashlib.md5(v if isinstance(v, (bytes, bytearray)) else repr(v).encode()).digest()[:SIZE]


def note(theirs):
    """Call once for each result of Pillow's, in the same order in every run."""
    global _at
    _at += SIZE
    if _path and WRITES:
        _notes.extend(digest(theirs))


def as_on_intel(im):
    """Is this what Pillow gave on x86-64 where `note` was last called?"""
    global matched
    ok = bool(_path) and not WRITES and digest(im) == bytes(_notes[_at - SIZE:_at])
    matched += ok
    return ok


@atexit.register
def _end():
    if _path and WRITES:
        os.makedirs(FOLDER, exist_ok=True)
        open(_path, "wb").write(_notes)
    if matched:
        print(f"  {matched} results are Pillow's on Intel and AMD, and differ from Pillow's here")
    if _path and not WRITES and _at != len(_notes):
        print(f"  the reference has {len(_notes) // SIZE} results and this run {_at // SIZE}: not the same run")
        sys.stdout.flush()
        os._exit(1)
