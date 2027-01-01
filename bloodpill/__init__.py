"""A small image library with Pillow's command names, written in Blood. Experimental.

    from bloodpill import Image, ImageDraw, ImageFont

Existing code that says `from PIL import Image` can stay as it is: call `bloodpill.replace_pillow()` once at the
start, or run `python -m bloodpill on` once to switch the whole Python environment.

Work this package doesn't cover goes to Pillow when Pillow is installed. When it isn't, the error names what is missing and
the command that adds it.
"""
from __future__ import annotations

from ._pillow import NeedsPillow, UnidentifiedImageError, replace_pillow

# Set to True for quicker Gaussian blurs up to a radius of about 4: they round once where Pillow rounds six times, so a value can be up to 3 levels off.
# False gives Pillow's exact result.
quick_blur = False

__version__ = "0.1.2"
__all__ = ["NeedsPillow", "UnidentifiedImageError", "replace_pillow"]
