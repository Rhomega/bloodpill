# BloodPill

A Python imaging library for agents, written in [Blood](https://blood-lang.org). Experimental.

<!-- trailer -->


https://github.com/user-attachments/assets/41609e1a-77a4-4604-813b-614946f3c824


<!-- /trailer -->

Agents look at a lot of screenshots: open, shrink, save, repeat. BloodPill does that work with Pillow's command names and Pillow's exact pixels, in a fraction of the time.

- **Faster than Pillow in 190 of 204 timings, and ties in the other 14.** A tie is within 10%. [Measured](BENCHMARKS.md) on an Intel Xeon, for the work that BloodPill does itself. A few calls outside those timings are slower than in Pillow, such as opening a compressed TIFF. [BENCHMARKS.md](BENCHMARKS.md#slower-than-pillow) lists them.
- **Nothing to rewrite.** Two commands, and `from PIL import Image` uses BloodPill.
- **2.4 MB**, against Pillow's 20.3.
- **Tested on agents.** 4,845 of 4,846 tests from browser-use, cua, OSWorld, smolagents, BrowserGym and OpenAI's computer-use sample pass with BloodPill alone and no Pillow installed. Those are the tests that pass with Pillow on the same machine.

## Install

```sh
pip install bloodpill
python -m bloodpill on
```

The second command makes `from PIL import ...` use BloodPill everywhere in this Python environment. `python -m bloodpill off` undoes it. Run it before you uninstall BloodPill, because `pip uninstall` leaves the switch behind.

You need:

- **Linux** with glibc 2.34 or later (Ubuntu 22.04, Debian 12, RHEL 9 and newer). There is no Mac or Windows version yet.
- **Python 3.11** or later.
- **A processor from about the last ten years:** Intel or AMD with AVX2, or ARM with the dot product instructions (AWS Graviton 2, Raspberry Pi 5 and newer).

## Use

Code written for Pillow stays as it is:

```python
from PIL import Image

shot = Image.open("screenshot.png")
shot.thumbnail((1568, 1568), Image.LANCZOS)
shot.save("small.png")
```

To switch over a single program instead of the whole environment, put this at its start:

```python
import bloodpill
bloodpill.replace_pillow()
```

Or import from BloodPill directly: `from bloodpill import Image, ImageDraw, ImageFont`.

### When something isn't covered

BloodPill hands work that it doesn't cover to Pillow, if Pillow is installed beside it. If it isn't, the error says what to do:

```
NeedsPillow: ImageFilter.MedianFilter isn't covered by bloodpill. To add it, run: pip install pillow
```

| | In BloodPill | Needs Pillow |
|---|---|---|
| **Open** | PNG, JPEG, WebP, GIF, BMP, and uncompressed TIFF | other TIFF, ICO, AVIF, PPM, animated WebP, CMYK JPEG |
| **Save** | PNG, JPEG, WebP, GIF (animated too), BMP, and uncompressed TIFF | animated WebP, other TIFF, ICO, AVIF, MPO |
| **Change** | resize, reduce, thumbnail, crop, paste, blend, rotate, flip, point, channels, histograms, EXIF, and the common parts of ImageOps, ImageChops, ImageStat and ImageEnhance | color lookup tables |
| **Convert** | between RGB, RGBA, L, LA, 1 and HSV, and from palettes | CMYK, YCbCr, `convert("P")` without an adaptive palette, and the I and F modes |
| **Filter** | Gaussian and box blurs, 3x3 and 5x5 kernels, unsharp mask, Pillow's ready-made filters | median, min, max |
| **Palettes** | median cut, and octree where there is transparency | octree for pictures without it |
| **Draw** | lines, boxes, ellipses, arcs, chords, pie slices, polygons, and text from TrueType fonts | PostScript-outline fonts (.otf) |

## Speed

![Open, shrink and save a screenshot as PNG: 33.8 ms with BloodPill, 134.2 ms with Pillow 13, so 4.0x faster. Step by step: open 4.3x, save PNG 4.3x, shrink 6.3x, draw boxes 4.6x faster.](assets/bloodpill.jpg)

Milliseconds per picture on real screenshots, on one core of an Intel Xeon at 2.80 GHz. The first three rows use one set of 12 and the others a second set of 14, so compare across a row, not down the table.

| | BloodPill | Pillow 13 | |
|---|---|---|---|
| **Open a screenshot, shrink it, save as PNG** | 33.8 | 134.2 | **4.0x faster** |
| **The same, saved as JPEG** | 17.3 | 79.4 | **4.6x faster** |
| **The same, saved as WebP** | 57.4 | 164.8 | **2.9x faster** |
| Open an image | 8.84 | 38.4 | 4.3x faster |
| Save a full-size PNG | 55.1 | 237.7 | 4.3x faster |
| Shrink to 1,568 px, Lanczos | 7.86 | 49.5 | 6.3x faster |
| Draw 40 labeled boxes | 0.85 | 3.95 | 4.6x faster |

These timings are from December 28, 2026. The trailer was made from a first set, taken on the same Xeon earlier that day, so a few of its numbers differ slightly: for the first row it shows 34.2 ms against 131.9, or 3.9x.

The first job on three makers' chips, each against Pillow on the same machine:

| | BloodPill | Pillow 13 | |
|---|---|---|---|
| Intel Xeon 8573C | 40.4 | 158.2 | 3.9x faster |
| AMD EPYC 9V45 | 21.0 | 113.8 | 5.4x faster |
| ARM Neoverse N2 | 46.6 | 137.9 | 3.0x faster |

These come from GitHub's shared test machines, so take them as approximate, and compare within a row rather than between chips.

[BENCHMARKS.md](BENCHMARKS.md) has every timing, how they were taken, and pillow-allsimd and Pillow-SIMD beside them. pillow-allsimd is quick too: weighed by the calls that agents make, BloodPill beats or ties it in about nine of ten. Across every case tested, pillow-allsimd is ahead in about a third, such as small thumbnails, some blurs and some RGBA resizes.

## Same pixels as Pillow

Resizing, rotating, blurs, filters, color changes, layering and drawing give the same bytes as Pillow 13 on Intel and AMD. BloodPill gives those bytes on ARM too, where a few of Pillow's own results come out slightly different. The tests run the same random commands through both and allow no difference: about 87,000 commands, 1.1 million resizes and 600,000 arcs, slices and joined lines so far.

What does differ:

- **Text** is drawn without hinting, so letters look slightly softer. With ordinary fonts it takes the same width as Pillow's. With the built-in default font it can be a few pixels off.
- **WebP files** come from BloodPill's own encoders. On 12 screenshots, lossy files at quality 80 were about 2% larger, with slightly better brightness detail and slightly worse color detail. Lossless files hold the same pixels but come out larger than at Pillow's default setting: by 10 to 25% on photos, and by 60 to 100% on screenshots. In exchange, they save about 30 to 60 times faster.
- **Animated GIFs** show the same frames, but the files aren't byte for byte the same.
- **GIFs open as RGB or RGBA**, not in palette mode.
- **Palettes for see-through random noise** can pick other colors that are just as near.
- **`Image.new("1", size, 1)`** has white pixels that read as 255. In Pillow they read as 1.
- **Pasting a number onto a 16-bit picture** sets that number. Pillow repeats its low byte.
- **`putalpha` on a palette image** gives RGBA. Pillow gives its own PA mode.
- **Stamping a picture onto itself** with `ImageDraw.bitmap`, or filling a black-and-white picture through itself, gives another result.
- **`progressive` and `optimize`** are accepted for JPEG and ignored.
- **Very large images**, over about 67 million pixels, can't be opened, nor saved as JPEG, WebP or color PNG. GIFs open up to 32 million pixels.
- **Wide lines** very rarely differ by a single pixel at an edge: twice in about 160,000 random ones.
- **Joined scripts** such as Arabic, and ligatures, aren't shaped.

If you can live with values up to 3 levels off out of 255, `bloodpill.quick_blur = True` makes narrow Gaussian blurs up to twice as quick.

## Good to know

Most agent projects list Pillow as a requirement, so `pip` installs it as well. BloodPill still does the work, but the smaller size only shows once a project drops that line.

Like Pillow, BloodPill reads a file's pixels when they are first needed. Until then the file has to stay open and unchanged, so call `load()` before you close or replace it.

BloodPill is an independent project. It isn't made by the Blood team or the Pillow team.

## Build and test

```sh
sh build.sh                 # needs Blood 0.0.24, gcc, binutils and Python's headers
pip install pillow==13.0.0 numpy
sh tests/run.sh             # every pixel check, on Intel or AMD
```

`pip wheel .` makes an installable package. The engine is in `native/`: `core/` for resizing, blurs and drawing, `image/` for the file formats, `font/` for text, and `wide/` and `arm/` for the steps that are written separately for AVX-512 and ARM. GitHub runs every pixel check on x86-64 and ARM for each change. Speed is measured only when someone starts the `speed` workflow. On ARM the checks need Pillow's results from x86-64 first: see `tests/reference.py`.

## License

MIT. Copyright (c) 2026 Gabriel Kent. [THIRD_PARTY.md](THIRD_PARTY.md) lists the code taken from or modeled on other projects, with their licenses.
