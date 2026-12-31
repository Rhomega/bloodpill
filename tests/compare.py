"""Runs the same commands through bloodpill and Pillow and reports where the results differ. Needs Pillow."""
import io
import os
import random
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import PIL.Image as PI, PIL.ImageChops as PC, PIL.ImageColor as PCol, PIL.ImageDraw as PD, PIL.ImageOps as PO, PIL.ImageStat as PS, PIL.ImageEnhance as PE
from PIL import PngImagePlugin as PP
from bloodpill import Image as BI, ImageChops as BC, ImageColor as BCol, ImageDraw as BD, ImageOps as BO, ImageStat as BS, ImageEnhance as BE, PngImagePlugin as BP

import reference

rnd = random.Random(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 60
MODES = ["1", "L", "LA", "P", "RGB", "RGBA", "HSV"]
bad, good, worst, shown = Counter(), Counter(), Counter(), Counter()


def pair(mode, w, h, kind=None):
    kind = kind or rnd.choice(["noise", "flat", "soft"])
    n = {"1": 1, "L": 1, "LA": 2, "P": 1, "RGB": 3, "RGBA": 4, "HSV": 3}[mode]
    if kind == "noise":
        d = rnd.randbytes(w * h * n)
    elif kind == "flat":
        d = bytes(rnd.choice([0, 255, rnd.randrange(256)]) for _ in range(n)) * (w * h)
    else:
        a, b, c = rnd.randrange(1, 7), rnd.randrange(1, 7), rnd.randrange(256)
        d = bytes((x * a + y * b + c * k) // 2 % 256 for y in range(h) for x in range(w) for k in range(n))
    if mode == "1":
        d = d[:(w + 7) // 8 * h].ljust((w + 7) // 8 * h, b"\x5a")
    out = []
    pal = rnd.randbytes(768)
    for M in (BI, PI):
        im = M.frombytes(mode, (w, h), d)
        if mode == "P":
            im.putpalette(pal)
        out.append(im)
    return out


def flat(v):
    return v.tobytes() if hasattr(v, "tobytes") else v


def same(name, a, b, allow=0, ctx=""):
    """a: BloodPill's, b: Pillow's. `allow` is the difference per channel that counts as equal."""
    why = None
    reference.note(b)
    if isinstance(a, BI.Image) and a.mode in ("RGB", "HSV") and a.im._pixels[3::4].strip(b"\xff"):
        why = "the fourth byte of an RGB pixel is not 255"
    elif hasattr(a, "tobytes") and hasattr(b, "tobytes"):
        if (a.mode, a.size) != (b.mode, b.size):
            why = f"{a.mode} {a.size} against {b.mode} {b.size}"
        else:
            x, y = a.tobytes(), b.tobytes()
            if x != y:
                n = len(a.getbands())
                if a.mode in ("LA", "RGBA") and allow:  # a color counts for as much as it shows
                    x, y = ([v if k % n == n - 1 else v * q[k // n * n + n - 1] // 255 for k, v in enumerate(q)] for q in (x, y))
                m = max(abs(p - q) for p, q in zip(x, y))
                worst[name] = max(worst[name], m)
                if m > allow:
                    why = f"off by up to {m}, {sum(p != q for p, q in zip(x, y))} of {len(x)} bytes"
            if not why and a.mode == "P" and (a.getpalette() or [])[:768] != (b.getpalette() or [])[:768]:
                why = "palette"
    elif a != b:
        why = f"{str(a)[:90]} against {str(b)[:90]}"
    if why and "fourth byte" not in why and reference.as_on_intel(a):
        why = None
    (bad if why else good)[name] += 1
    if why and shown[name] < 3:
        shown[name] += 1
        print(f"  {name} {ctx}: {why}")


def both(name, f, *pairs, allow=0, ctx=""):
    r = []
    for i, lib in enumerate((BLOODPILL, THEIRS)):
        try:
            r.append(f(lib, *[p[i] for p in pairs]))
        except Exception as e:
            r.append(("raised", type(e).__name__))
    same(name, r[0], r[1], allow, ctx)


class BLOODPILL: Image, Chops, Color, Draw, Ops, Stat, Enhance, Png = BI, BC, BCol, BD, BO, BS, BE, BP
class THEIRS: Image, Chops, Color, Draw, Ops, Stat, Enhance, Png = PI, PC, PCol, PD, PO, PS, PE, PP


def color(mode):
    v = [rnd.randrange(256) for _ in range(4)]
    return {"1": rnd.choice([0, 1, 255]), "L": v[0], "P": v[0], "LA": tuple(v[:2]), "RGB": tuple(v[:3]), "RGBA": tuple(v), "HSV": tuple(v[:3])}[mode]


for r in range(rounds):
    for mode in MODES:
        w, h = rnd.randrange(1, 90), rnd.randrange(1, 90)
        p = pair(mode, w, h)
        c = f"{mode} {w}x{h}"
        for to in MODES:
            if to != "P" or mode in ("1", "L", "P"):
                both(f"convert {mode} to {to}", lambda L, a: a.convert(to), p, ctx=c)
        both("tobytes", lambda L, a: a.tobytes(), p)
        both("get_flattened_data", lambda L, a: a.get_flattened_data(), p)
        both("getbbox", lambda L, a: a.getbbox(), p)
        both("getextrema", lambda L, a: a.getextrema(), p)
        both("histogram", lambda L, a: a.histogram(), p)
        both("getcolors", lambda L, a: sorted(a.getcolors(99999)), p)
        both("entropy", lambda L, a: round(a.entropy(), 9), p)
        both("stat", lambda L, a: [[round(v, 6) for v in getattr(L.Stat.Stat(a), k)] for k in ("mean", "stddev", "rms", "median", "sum")] if mode != "P" else 0, p)
        box = (rnd.randrange(-20, w), rnd.randrange(-20, h))
        box += (box[0] + rnd.randrange(0, 80), box[1] + rnd.randrange(0, 80))
        both("crop", lambda L, a: a.crop(box), p, ctx=f"{c} {box}")
        for t in range(7):
            both("transpose", lambda L, a: a.transpose(t), p, ctx=f"{c} {t}")
        ang, ex, f = rnd.choice([0, 90, 180, 270, rnd.uniform(-400, 400), rnd.randrange(360)]), rnd.random() < .5, rnd.choice([0, 2, 3])
        fc = rnd.choice([None, color(mode)])
        both(f"rotate {'nearest' if not f else 'smooth'}", lambda L, a: a.rotate(ang, f, ex, fillcolor=fc), p, ctx=f"{c} {ang} {f} {ex} {fc}")
        size = (rnd.randrange(1, 140), rnd.randrange(1, 140))
        for f in range(6):
            both("resize nearest" if f == 0 or mode in "1P" else "resize", lambda L, a: a.resize(size, f), p, ctx=f"{c} to {size} filter {f}")
        x0, y0 = rnd.randrange(0, w), rnd.randrange(0, h)
        rb = (x0, y0, rnd.randrange(x0 + 1, w + 1), rnd.randrange(y0 + 1, h + 1))
        both("resize nearest box", lambda L, a: a.resize(size, 0, rb), p, ctx=f"{c} {rb} {size}")
        both("thumbnail size", lambda L, a: (a := a.copy(), a.thumbnail(size), a.size)[-1], p, ctx=f"{c} {size}")
        q = pair(rnd.choice(MODES), rnd.randrange(1, 90), rnd.randrange(1, 90))
        at = (rnd.randrange(-30, w), rnd.randrange(-30, h))
        m = pair(rnd.choice(["1", "L", "RGBA", "LA"]), *q[0].size)
        if mode != "P":
            def paste(L, a, b, m=None):
                a = a.copy()
                a.paste(b, at, m)
                return a
            both("paste", paste, p, q, ctx=f"{c} {q[0].mode} at {at}")
            both("paste mask", paste, p, q, m, ctx=f"{c} {q[0].mode} mask {m[0].mode}")
        col = color(mode)
        bx = (at[0], at[1], at[0] + m[0].width, at[1] + m[0].height)

        def fill(L, a, m=None):
            a = a.copy()
            a.paste(col, bx, m)
            return a
        both("paste color", fill, p, ctx=f"{c} {col} {bx}")
        both("paste color mask", fill, p, m, ctx=f"{c} {col} mask {m[0].mode}")
        al = pair("L", w, h)
        if mode != "P":  # Pillow makes a mode we don't have, PA; BloodPill's becomes RGBA
            both("putalpha", lambda L, a, b: (a := a.copy(), a.putalpha(b), a)[-1], p, al, ctx=c)
        both("split", lambda L, a: b"".join(x.tobytes() for x in a.split()), p, ctx=c)
        if mode in ("LA", "RGB", "RGBA"):
            both("merge", lambda L, a: L.Image.merge(mode, a.split()), p)
        lut = [rnd.randrange(256) for _ in range(256 * len(p[0].getbands()))]
        both("point", lambda L, a: a.point(lut), p, ctx=c)
        both("point function", lambda L, a: a.point(lambda v: v * 1.7 - 20), p, ctx=c)
        o = pair(mode, w, h)
        if mode in ("L", "RGB", "RGBA"):
            for op in ("difference", "lighter", "darker", "add", "subtract", "multiply"):
                both(f"chops {op}", lambda L, a, b: getattr(L.Chops, op)(a, b), p, o, ctx=c)
            t = rnd.choice([0, 1, .5, rnd.uniform(-.5, 1.5)])
            both("blend", lambda L, a, b: L.Image.blend(a, b, t), p, o, ctx=f"{c} {t}")
            both("composite", lambda L, a, b, m: L.Image.composite(a, b, m), p, o, al, ctx=c)
            for e in ("Color", "Contrast", "Brightness"):
                both(f"enhance {e}", lambda L, a: getattr(L.Enhance, e)(a).enhance(t), p, ctx=f"{c} {t}")
            both("ops", lambda L, a: b"".join(getattr(L.Ops, k)(a).tobytes() for k in ("grayscale", "flip", "mirror") + (() if mode == "RGBA" else ("invert",))), p)
            both("expand", lambda L, a: L.Ops.expand(a, (1, 2, 3, 4), col), p)
            both("pad", lambda L, a: L.Ops.pad(a, size, color=col), p, ctx=f"{c} {size}")
            both("contain", lambda L, a: L.Ops.contain(a, size), p, ctx=f"{c} {size}")
        if mode == "RGBA":
            both("alpha_composite", lambda L, a, b: L.Image.alpha_composite(a, b), p, o, ctx=c)

        # drawing
        ink, ink2, wd = color(mode), color(mode), rnd.choice([1, 1, 2, 3, 5, 8])
        pts = [(rnd.randrange(-20, w + 20), rnd.randrange(-20, h + 20)) for _ in range(rnd.randrange(2, 7))]
        fpts = [(x + rnd.random(), y + rnd.random()) for x, y in pts]
        b4 = (min(pts[0][0], pts[1][0]), min(pts[0][1], pts[1][1]), max(pts[0][0], pts[1][0]), max(pts[0][1], pts[1][1]))
        blend = mode == "RGB" and rnd.random() < .5
        if blend:
            ink, ink2 = color("RGBA"), color("RGBA")

        def drawn(name, g, allow=0, ctx=""):
            def run(L, a):
                a = a.copy()
                g(L.Draw.Draw(a, "RGBA" if blend else None))
                return a
            both(f"draw {name}", run, p, allow=allow, ctx=f"{c} blend={blend} {ctx}")
        drawn("line", lambda d: d.line(pts, ink, 1), ctx=pts)
        drawn("wide line", lambda d: d.line(fpts, ink, wd), ctx=(fpts, wd))
        drawn("points", lambda d: d.point(pts, ink))
        drawn("rectangle", lambda d: d.rectangle(b4, ink, ink2, wd), ctx=(b4, wd))
        drawn("rectangle outline", lambda d: d.rectangle(b4, None, ink2, wd), ctx=(b4, wd))
        drawn("ellipse", lambda d: d.ellipse(b4, ink, ink2, wd), ctx=(b4, wd))
        drawn("ellipse outline", lambda d: d.ellipse(b4, None, ink2, wd), ctx=(b4, wd))
        drawn("circle", lambda d: d.circle(pts[0], wd * 3.5, ink, ink2, wd))
        if len(pts) > 2:
            drawn("polygon", lambda d: d.polygon(pts, ink), ctx=pts)
            drawn("polygon outline", lambda d: d.polygon(pts, None, ink2, 1), ctx=pts)
            drawn("polygon wide", lambda d: d.polygon(pts, ink, ink2, wd), ctx=(pts, wd))
        drawn("rounded rectangle", lambda d: d.rounded_rectangle(b4, wd * 2, ink, ink2, wd), ctx=(b4, wd))
        turn = [rnd.choice([rnd.randrange(-720, 720), rnd.randrange(-8, 9) * 90, rnd.uniform(-400, 400)]) for _ in "ab"]
        inside = rnd.choice([ink, None])
        drawn("arc", lambda d: d.arc(b4, *turn, ink, wd), ctx=(b4, turn, wd))
        drawn("chord", lambda d: d.chord(b4, *turn, inside, ink2, wd), ctx=(b4, turn, wd))
        drawn("pie slice", lambda d: d.pieslice(b4, *turn, inside, ink2, wd), ctx=(b4, turn, wd))
        drawn("line with joints", lambda d: d.line(pts, ink, wd * 3, joint="curve"), ctx=(pts, wd))

        # several steps, then a file that Pillow must read back the same
        def chain(L, a):
            a = a.resize(size, 3) if mode != "P" else a.copy()
            if a.width and a.height:
                a = a.transpose(rnd2.randrange(7)).rotate(ang, 2, fillcolor=color2)
                L.Draw.Draw(a).rectangle((3, 3, 20, 20), ink2 if not blend else (1, 2, 3))
            return a
        rnd2, color2 = random.Random(5), color(mode)
        im = chain(BLOODPILL, p[0])
        if im.width and im.height and mode != "HSV":  # no file holds it
            for fmt, o in (("PNG", {}), ("WEBP", {"lossless": True}), ("BMP", {})):
                if fmt == "PNG" or mode in ("RGB", "RGBA") and (fmt, mode) != ("BMP", "RGBA"):
                    f = io.BytesIO(); im.save(f, fmt, **o)
                    try:
                        same(f"steps, then {fmt}", im, PI.open(f), 0, c)
                    except Exception as e:
                        same(f"steps, then {fmt}", "readable", str(e), 0, c)

        # files
        if mode == "HSV":
            continue
        for fmt, o in (("PNG", {}), ("BMP", {}), ("WEBP", {"lossless": True})):
            if fmt == "BMP" and mode not in ("RGB", "L") or fmt == "WEBP" and mode not in ("RGB", "RGBA"):
                continue
            f = io.BytesIO(); p[0].save(f, fmt, **o)
            both(f"our {fmt} reopened", lambda L, a: L.Image.open(f).copy(), p, ctx=c)
            back = PI.open(f).convert(mode) if fmt == "BMP" else PI.open(f)
            same(f"our {fmt} holds the pixels", p[0], back, 0 if mode != "RGBA" else 0, c)
            f2 = io.BytesIO(); p[1].save(f2, fmt, **o)
            if not (fmt == "BMP" and mode == "L"):
                both(f"Pillow's {fmt} opened", lambda L, a: L.Image.open(f2).copy(), p, ctx=c)
        if mode in ("L", "RGB"):
            f2 = io.BytesIO(); p[1].save(f2, "JPEG", quality=rnd.randrange(20, 100), subsampling=rnd.choice([0, 1, 2]), progressive=rnd.random() < .3)
            both("Pillow's JPEG opened", lambda L, a: L.Image.open(f2).copy(), p, ctx=c)
            f = io.BytesIO(); p[0].save(f, "JPEG", quality=90)
            both("our JPEG reopened", lambda L, a: L.Image.open(f).copy(), p, ctx=c)
            f2 = io.BytesIO(); p[1].save(f2, "WEBP", quality=80)
            both("Pillow's lossy WebP opened", lambda L, a: L.Image.open(f2).copy(), p, ctx=c)

print(f"{sum(good.values())} same, {sum(bad.values())} different")
for k, n in bad.most_common():
    print(f"  {k}: {n} of {n + good[k]} differ, by up to {worst[k]}")
sys.exit(bool(bad))
