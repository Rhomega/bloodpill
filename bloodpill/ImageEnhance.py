"""Color, contrast and brightness, by a factor: 1 leaves the image as it is."""
from . import Image, _pillow
from .ImageStat import Stat


class _Enhance:
    def enhance(self, factor):
        return Image.blend(self.degenerate, self.image, factor)


def _keep_alpha(image, out):
    if "A" in image.getbands():
        out.putalpha(image.getchannel("A"))
    return out


class Color(_Enhance):
    def __init__(self, image):
        self.image = image
        self.degenerate = image.convert("LA" if "A" in image.getbands() else "L").convert(image.mode)


class Contrast(_Enhance):
    def __init__(self, image):
        self.image = image
        mean = int(Stat(image.convert("L")).mean[0] + 0.5)
        self.degenerate = _keep_alpha(image, Image.new("L", image.size, mean).convert(image.mode))


class Brightness(_Enhance):
    def __init__(self, image):
        self.image = image
        self.degenerate = _keep_alpha(image, Image.new(image.mode, image.size, 0))


class Sharpness:
    def __init__(self, image):
        self.image = image

    def enhance(self, factor):
        P = _pillow.module("ImageEnhance", "ImageEnhance.Sharpness")
        return _pillow.from_pillow(P.Sharpness(_pillow.to_pillow(self.image)).enhance(factor))
