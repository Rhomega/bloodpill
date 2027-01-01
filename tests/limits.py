"""Checks that a small file can't use up memory or time, or claim a size that isn't its own."""
import io, os, resource, struct, sys, time, zlib
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bloodpill import Image, ImageFont, ImageOps, _pillow
_pillow._found = None  # no handing over
bad = 0


def check(name, f, want, mb=200, seconds=5):
    """`want` is an error, or what `f` gives."""
    global bad
    before, t = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, time.time()
    try:
        got = f()
    except Exception as e:
        got = type(e) if isinstance(want, type) else repr(e)
    used, took = (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before) / 1024, time.time() - t
    ok = (issubclass(got, want) if isinstance(want, type) and isinstance(got, type) else got == want) and used < mb and took < seconds
    bad += not ok
    print("ok" if ok else "BAD", name, "" if ok else (got, f"{used:.0f} MB", f"{took:.1f} s"))


def chunk(c, d):
    return struct.pack(">I", len(d)) + c + d + struct.pack(">I", zlib.crc32(c + d))


def png(early=b"", late=b""):
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)) + early + chunk(b"IDAT", zlib.compress(b"\0\0")) + late + chunk(b"IEND", b"")


def load(d):
    im = Image.open(io.BytesIO(d))
    im.load()
    return im


text = b"".join(chunk(b"zTXt", b"k%d\0\0" % i + zlib.compress(bytes(1 << 20))) for i in range(300))
check("text before the pixels", lambda: load(png(text)), OSError)
check("text after the pixels", lambda: load(png(b"", text)), OSError)
check("a color profile of 60 MB", lambda: load(png(chunk(b"iCCP", b"a\0\0" + zlib.compress(bytes(60 << 20))))), OSError)
for kind, unit in ((7, 1), (5, 8)):  # many entries that share their bytes
    n, size = 3000, 60000
    exif = b"II*\0" + struct.pack("<IH", 8, n) + b"".join(struct.pack("<HHII", 40000 + i, kind, size // unit, 14 + n * 12) for i in range(n)) + bytes(4) + b"\1\2\3\4" * (size // 4)
    check(f"camera data that repeats itself, kind {kind}", lambda: ImageOps.exif_transpose(load(png(chunk(b"eXIf", exif)))).size, (1, 1))
n, size = 65535, 4 << 20  # entries that each ask for nearly all of a big block and run past its end
exif = (b"II*\0" + struct.pack("<IH", 8, n) + b"".join(struct.pack("<HHII", i, 7, size, 14) for i in range(n))).ljust(size, b"\0")
check("camera data that keeps asking for the whole block", lambda: ImageOps.exif_transpose(load(png(chunk(b"eXIf", exif)))).size, (1, 1))
b = io.BytesIO(); Image.new("RGB", (30, 20)).save(b, "WEBP", lossless=True); w = b.getvalue()
extra = b"VP8X" + struct.pack("<I", 10) + bytes(10)
check("a WebP with a second size behind it", lambda: load(w + extra).size, (30, 20))
check("a WebP with a second size inside", lambda: load(w[:4] + struct.pack("<I", len(w) + 10) + w[8:] + extra).size, (30, 20))
many = Image.frombytes("RGB", (4000, 3000), b"".join(struct.pack("<I", i)[:3] for i in range(12_000_000)))
check("12 million colors, asked for one", lambda: many.getcolors(1), None, mb=5, seconds=1)
check("12 million colors, asked for 1000", lambda: many.getcolors(1000), None, mb=5, seconds=1)
del many


def font(k):
    """Its only letter is made of itself `k` times."""
    comp = struct.pack(">hhhhh", -1, 0, 0, 500, 500) + b"".join(struct.pack(">HHbb", 2 | (32 if i < k - 1 else 0), 1, 0, 0) for i in range(k))
    comp += bytes(-len(comp) % 4)
    t = {b"cmap": struct.pack(">HHHHI", 0, 1, 3, 10, 12) + struct.pack(">HHIIIIII", 12, 0, 28, 0, 1, 65, 65, 1), b"glyf": comp,
         b"head": struct.pack(">IIIIHHqqhhhhHHhhh", 65536, 65536, 0, 0x5F0F3CF5, 0, 1000, 0, 0, 0, 0, 500, 500, 0, 8, 2, 1, 0),
         b"hhea": struct.pack(">Ihhh", 65536, 800, -200, 0) + bytes(24) + struct.pack(">H", 1), b"hmtx": struct.pack(">Hhhh", 600, 0, 0, 0),
         b"loca": struct.pack(">IIII", 0, 0, len(comp), len(comp)), b"maxp": struct.pack(">IH", 65536, 3) + bytes(26)}
    at, head, body = 12 + 16 * len(t), b"", b""
    for n, d in sorted(t.items()):
        head += struct.pack(">4sIII", n, 0, at + len(body), len(d)); body += d + bytes(-len(d) % 4)
    return struct.pack(">IHHHH", 65536, len(t), 64, 2, 48) + head + body


def gif(body, w=9, h=9):
    return b"GIF89a" + struct.pack("<HHBBB", w, h, 128, 0, 0) + b"\0\0\0\xff\xff\xff" + body + b";"


def play(d):
    im = Image.open(io.BytesIO(d))
    for i in range(im.n_frames):
        im.seek(i)
    return i + 1


dot = b"," + struct.pack("<HHHHB", 0, 0, 1, 1, 0) + b"\2\2\x44\1\0"
check("a TIFF that says one thing 20,000 times", lambda: load(b"II*\0" + struct.pack("<IH", 8, 20000) + struct.pack("<HHII", 273, 1, 1 << 16, 240014) * 20000 + bytes(4 + (1 << 16))), OSError)
check("a GIF with 30,000 frames", lambda: play(gif(dot * 30000)), 30000)  # each one has to take the same time
check("a GIF with 200,000 frames", lambda: play(gif(dot * 200000)), 200000)  # nor does a frame go through what follows it
check("a large GIF with 30,000 small frames", lambda: play(gif(dot * 30000, 3000, 3000)), 30000)
check("a GIF with 400,000 comments", lambda: play(gif(b"!\xfe\1a\0" * 400000 + dot)), 1)
check("a GIF frame that claims more than it holds", lambda: load(gif(b"," + struct.pack("<HHHHB", 0, 0, 8000, 8000, 0) + dot[10:], 8000, 8000)), OSError)
check("a letter made of itself", lambda: len(ImageFont.truetype(io.BytesIO(font(8)), 20).getbbox("A")), 4)
sys.exit(bad > 0)
