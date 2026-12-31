# Benchmarks

How long everyday image work takes with BloodPill, [Pillow](https://github.com/python-pillow/Pillow) 13.0.0, [pillow-allsimd](https://github.com/desmoteo/pillow-allsimd) 13.0.0.post4 and [Pillow-SIMD](https://github.com/uploadcare/pillow-simd) 13.0.0.post0, in milliseconds per picture. Less is better.

- **Machine:** one core of an Intel Xeon server at 2.80 GHz, with Python 3.13, on December 28, 2026.
- **Method:** the best of two or three rounds. The 46 cases closest to Pillow show the middle of six more rounds, with the versions taking turns. Resizing shows the mean of the second and third best of six rounds, also taken in turns.
- **Ties:** two times within 10% of each other count as a tie.
- **AVX-512:** resizing has a second version for processors with AVX-512. Where that column is empty, the same code runs either way.
- **Exact mode:** by default pillow-allsimd rounds some results differently from Pillow. A setting of its own, `Image.set_fast(False)`, brings most of them back. BloodPill gives Pillow's pixels by default.

Every timing is in [results/all-timings.txt](results/all-timings.txt).

## What agents call, most used first

The shares come from 973 image calls counted in the code of 14 open-source agent projects. Simple rules did the sorting, so take them as approximate. The timings use 14 screenshots and figures from those projects (`tests/agents.py`). The drawing rows are 40 shapes or labels.

| Call, share | BloodPill | with AVX-512 | pillow-allsimd | its exact mode | Pillow-SIMD (AVX2) | Pillow 13 |
|---|---|---|---|---|---|---|
| Open an image (26.5%) | 8.84 |  | 21.4 | 21.3 | 25.1 | 38.4 |
| Save a PNG, full size (12.5%) | 55.1 |  | 59.2 | 58.9 | 137.9 | 237.7 |
| Convert to RGB, from each file's own kind (8.9%) | 1.54 |  | 1.60 | 1.54 | 2.18 | 2.84 |
| Hand the pixels out, as to numpy (5.7%) | 1.39 |  | 1.43 | 1.37 | 3.34 | 3.28 |
| Make a new picture (4.5%) | 0.77 |  | 0.94 | 0.85 | 1.29 | 0.77 |
| Resize, standard filter, bicubic, to 1,280 px (4.4%) | 4.84 | 4.85 | 4.59 | 4.51 | 4.58 | 29.2 |
| Draw boxes, 40 of them (3.9%) | 0.044 |  | 0.051 | 0.047 | 0.059 | 0.063 |
| Resize, Lanczos, to 1,568 px (3.2%) | 7.86 | 7.19 | 7.49 | 7.61 | 7.82 | 49.5 |
| Make a picture from pixels (3.1%) | 1.42 |  | 2.10 | 2.09 | 2.48 | 2.20 |
| Paste a picture, 320 x 200 (3.1%) | 0.017 |  | 0.017 | 0.017 | 0.017 | 0.017 |
| Draw text, 40 labels (3.0%) | 0.44 |  | 1.26 | 1.26 | 2.16 | 2.85 |
| Add transparency (RGBA) (2.8%) | 1.38 |  | 1.64 | 1.62 | 2.77 | 4.20 |
| Save a JPEG, full size (2.2%) | 7.74 |  | 8.21 | 8.37 | 8.83 | 8.21 |
| Draw lines, 40 of them (2.0%) | 0.065 |  | 0.066 | 0.062 | 0.091 | 0.094 |
| Convert to gray (1.8%) | 1.24 |  | 1.59 | 1.56 | 1.54 | 2.45 |
| Crop, a quarter of the picture (1.5%) | 0.38 |  | 0.40 | 0.40 | 0.45 | 0.38 |
| Copy (1.3%) | 1.44 |  | 1.77 | 1.70 | 1.80 | 1.75 |
| Draw dots, 40 of them (1.2%) | 0.045 |  | 0.044 | 0.044 | 0.048 | 0.046 |
| Find the used area (0.9%) | 0.008 |  | 0.012 | 0.012 | 0.030 | 0.013 |
| Convert to HSV (0.6%) | 5.04 |  | 3.36 | 9.69 | 40.1 | 37.3 |
| Shrink to 64 x 64, bicubic (0.5%) | 3.17 | 2.37 | 1.34 | 1.95 | 1.93 | 16.4 |
| Save a GIF, full size (0.4%) | 38.9 |  | 109.1 | 104.3 | 255.0 | 251.8 |
| Save a WebP, full size (0.2%) | 99.3 |  | 205.4 | 203.0 | 203.0 | 203.3 |

Weighed by those shares, this is the percentage of calls where BloodPill is faster, ties or is slower. About 6% of the calls weren't timed.

| pillow-allsimd | its exact mode | Pillow-SIMD | Pillow 13 |
|---|---|---|---|
| 48.4, 44.7, 1.1 | 45.1, 48.6, 0.5 | 81.8, 11.9, 0.5 | 81.7, 12.5, 0 |

## Whole jobs and other everyday work

On 12 other screenshots.

| | BloodPill | with AVX-512 | pillow-allsimd | its exact mode | Pillow-SIMD (AVX2) | Pillow 13 |
|---|---|---|---|---|---|---|
| **open, shrink to 1568 px, save PNG** | 33.8 | 33.5 | 35.4 | 36.6 | 60.0 | 134.2 |
| **open, shrink to 1568 px, save JPEG** | 17.3 | 17.1 | 20.8 | 22.9 | 24.2 | 79.4 |
| **open, shrink to 1568 px, save WebP** | 57.4 | 56.8 | 109.4 | 112.9 | 115.5 | 164.8 |
| Save a lossless WebP (the others at their quickest setting, BloodPill's files about 10% larger) | 5.34 |  | 45.1 | 46.1 | 44.4 | 42.8 |
| Draw 40 labeled boxes | 0.85 |  | 1.65 | 1.61 | 3.29 | 3.95 |
| Save an animated GIF (8 frames of 800 x 600) | 57.8 |  | 103.7 | 110.8 | 312.0 | 299.7 |
| Rotate 90 degrees | 2.63 |  | 3.68 | 3.77 | 4.43 | 4.34 |
| Open a JPEG | 3.87 |  | 5.19 | 4.83 | 5.27 | 5.15 |
| Box blur (radius 2) | 2.69 |  | 2.82 | 2.80 | 14.2 | 18.4 |
| Rotate 7 degrees (smooth, bicubic) | 21.2 |  | 18.6 | 47.9 | 94.8 | 95.8 |
| Gaussian blur (radius 3) | 10.0 |  | 8.06 | 12.2 | 27.0 | 40.7 |

## Slower than Pillow

The 204 timings leave these calls out. Milliseconds, best of three rounds taken in turns with Pillow 13, on one core of an Intel Xeon at 2.3 GHz on December 31, 2026. The picture is a 1440 x 900 screenshot unless a size is given.

| | BloodPill | Pillow 13 |
|---|---|---|
| `getcolors()` on a picture with many colors | 70.0 | 0.15 |
| `getcolors(1)`, same picture | 70.7 | 0.052 |
| Read 1,000 pixels with `load()[x, y]` | 0.46 | 0.047 |
| Set 1,000 pixels with `load()[x, y]` | 1.40 | 0.059 |
| `getpixel`, 1,000 times | 0.43 | 0.31 |
| `putpixel`, 1,000 times | 1.30 | 0.42 |
| `list(getdata())`, in color | 109.7 | 67.2 |
| `putdata`, 200 x 150 | 23.9 | 0.79 |
| `frombytes` from a raw screen capture (BGRX) | 2.52 | 1.42 |
| `fromarray`, gray | 0.145 | 0.0035 |
| Open for the size only, PNG of 0.4 MB | 0.022 | 0.013 |
| Open for the size only, PNG of 2.3 MB | 0.27 | 0.013 |
| Open for the size only, BMP of 3.9 MB | 0.28 | 0.010 |
| Open for the size only, JPEG of 10 MB | 0.86 | 0.020 |
| Open a black and white PNG | 2.60 | 1.23 |
| Open a gray JPEG of 12 megapixels | 43.9 | 34.0 |
| `verify()`, PNG | 2.57 | 0.11 |
| `verify()`, JPEG | 3.40 | 0.014 |
| Save a gray JPEG | 7.44 | 2.14 |
| Save a BMP | 1.28 | 0.80 |
| Resize to half with the nearest filter | 0.51 | 0.16 |
| Resize to double with the nearest filter | 9.95 | 1.96 |
| Shrink a black and white picture to half | 0.81 | 0.078 |
| `split()` | 0.67 | 0.59 |
| `putalpha` with a mask | 1.49 | 0.91 |
| `putalpha` with a number | 1.53 | 0.79 |
| Paste an icon through its own transparency, 1,000 times | 5.40 | 3.80 |
| `ImageDraw.point`, 1,000 points | 0.108 | 0.034 |
| `ImageColor.getrgb`, 1,000 times | 1.15 | 0.032 |
| Make a 32 x 32 picture, 1,000 times | 2.46 | 2.09 |

## All timings

In how many cases BloodPill is faster, ties or is slower:

| | pillow-allsimd | pillow-allsimd, exact mode | Pillow-SIMD | Pillow 13 |
|---|---|---|---|---|
| Agent calls, whole jobs and other everyday work (34, leaving out ten that repeat an agent call on other pictures) | 18, 12, 4 | 20, 13, 1 | 29, 4, 1 | 29, 5, 0 |
| pillow-allsimd's own cases (92) | 22, 27, 43 | 36, 23, 33 | 71, 7, 14 | 87, 5, 0 |
| BloodPill's check set (78) | 34, 22, 22 | 39, 14, 25 | 63, 8, 7 | 74, 4, 0 |

pillow-allsimd's own benchmark has 115 cases. BloodPill handles 92 itself, passes 19 to Pillow and lacks 4 (the MKS filters). The 19 take longer than calling Pillow directly, and aren't in the table. The check set (`tests/other.py`) uses other pictures, sizes and settings. Every case is in `results/all-timings.txt`. Arcs, pie slices and chords came later and aren't in it: a large arc ties Pillow (31 microseconds for both), a pie slice is a little faster (84 against 96), and a small arc, 40 pixels across, takes longer (12 against 5).

- **Size on disk:** BloodPill 2.2 MB, Pillow 20.3 MB, pillow-allsimd 27.8 MB, Pillow-SIMD 3.8 MB plus about 3.6 MB of system libraries. That is the package and the libraries it brings, without cached bytecode, licenses and install records. Those last two add 0.1 MB to BloodPill and to Pillow.
- **Import, on top of an empty Python, with ImageDraw and ImageFont:** 11.1 ms against Pillow's 25.6.

## Intel, AMD and ARM

The same jobs on GitHub's test machines, against Pillow on the same machine. Others share those machines, so the figures move a little from run to run. Each is the best of two or three rounds, on made-up screenshots (`tests/pictures.py`). The x86-64 machines use the AVX-512 code.

| | Open, shrink, save PNG | Save JPEG instead | Save WebP instead |
|---|---|---|---|
| Intel Xeon 8573C | 40.4 against 158.2, 3.9x faster | 18.2 against 89.1, 4.9x | 62.5 against 183.9, 2.9x |
| Intel Xeon 8370C | 42.4 against 167.0, 3.9x faster | 21.5 against 98.4, 4.6x | 64.5 against 193.1, 3.0x |
| AMD EPYC 9V45 (Zen 5) | 21.0 against 113.8, 5.4x faster | 10.3 against 68.8, 6.7x | 36.3 against 131.0, 3.6x |
| ARM Neoverse N2 | 46.6 against 137.9, 3.0x faster | 26.8 against 81.7, 3.0x | 62.6 against 181.5, 2.9x |

On ARM, a wider set of 104 cases came out faster than Pillow in 82, tied in 20 and slower in 2: saving a small JPEG at quality 60, and blending two gray pictures, each by about a fifth.

## Quick blurs

By default blurs match Pillow's pixels. With `bloodpill.quick_blur = True`, Gaussian blurs with a radius of up to about 4 are worked out in one step instead of Pillow's three. On 14 screenshots:

| | exact (default) | quick_blur | pillow-allsimd | its exact mode |
|---|---|---|---|---|
| Gaussian blur, radius 1 | 15.3 | 7.79 | 6.91 | 13.2 |
| Gaussian blur, radius 2 | 17.7 | 12.4 | 10.1 | 15.9 |
| Gaussian blur, radius 3 | 20.6 | 16.1 | 14.9 | 21.5 |

Values are then at most 3 levels off out of 255. On random noise 16% are 1 off and 0.4% are 2 or 3 off.

pillow-allsimd and Pillow-SIMD have no setting that gives Pillow's bytes when resizing. Both keep their weights in 16 bits where Pillow uses 22, so results are up to 1 level off on screenshots and 2 on noise, in pillow-allsimd's exact mode too.

## How the processor changes the code

On x86-64 the ordinary build needs AVX2. On processors with AVX-512 and VNNI, resizing uses a second set of code, `native/wide/`, also written in Blood. The choice is made when the package loads (`native/csrc/native.c`), and the pixels are the same either way. Set `BLOODPILL_NO_AVX512=1` to keep the ordinary code. Blood has no name for a processor with AVX-512 and VNNI but nothing newer, so `build.sh` builds that part for `znver4` and stops if the result holds an instruction that such a processor may lack.

What it gains depends on the picture. On 14 real screenshots, Lanczos shrinks take 12% less time at common sizes and 24% less when they shrink twelvefold. Mild bicubic and bilinear shrinks keep the ordinary code, since AVX-512 doesn't help there.

On ARM there is one build, in which `native/arm/` stands in for the files of the same name in `native/core/`: resizing and gray, with steps that suit that processor. BloodPill gives the same bytes there as on Intel and AMD. Pillow doesn't quite: its own C code is rounded differently on ARM in a few operations (some polygon edges, smooth rotations and small filters), so there the two can differ. The checks compare those cases with Pillow's results from x86-64 (`tests/reference.py`).
