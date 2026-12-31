"""Names for the tag numbers that come up most; the full list is Pillow's."""
from enum import IntEnum

from . import _pillow


class IFD(IntEnum):
    Exif = 0x8769
    GPSInfo = 0x8825
    MakerNote = 0x927C
    Interop = 0xA005
    IFD1 = 1


class Base(IntEnum):
    ImageWidth = 0x0100
    ImageLength = 0x0101
    ImageDescription = 0x010E
    Make = 0x010F
    Model = 0x0110
    Orientation = 0x0112
    XResolution = 0x011A
    YResolution = 0x011B
    ResolutionUnit = 0x0128
    Software = 0x0131
    DateTime = 0x0132
    Artist = 0x013B
    Copyright = 0x8298
    ExposureTime = 0x829A
    FNumber = 0x829D
    ExifOffset = 0x8769
    GPSInfo = 0x8825
    ISOSpeedRatings = 0x8827
    ExifVersion = 0x9000
    DateTimeOriginal = 0x9003
    DateTimeDigitized = 0x9004
    ShutterSpeedValue = 0x9201
    ApertureValue = 0x9202
    Flash = 0x9209
    FocalLength = 0x920A
    UserComment = 0x9286
    ColorSpace = 0xA001
    ExifImageWidth = 0xA002
    ExifImageHeight = 0xA003
    LensModel = 0xA434


def __getattr__(name):
    if name in ("TAGS", "GPSTAGS", "GPS", "Interop", "LightSource"):
        if _pillow.find():
            return getattr(_pillow.module("ExifTags"), name)
        if name == "TAGS":
            return {v.value: v.name for v in Base}
        raise _pillow.NeedsPillow(f"ExifTags.{name}")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
