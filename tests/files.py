"""Files that close, change, go missing or come in pieces between opening and reading them, against Pillow."""
import io, os, sys, tempfile, threading, warnings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import PIL.Image as P
from bloodpill import Image as B, _pillow
_pillow._found = None  # no handing over
warnings.simplefilter("ignore")
bad = n = 0
folder = tempfile.mkdtemp()
noise = P.effect_noise((420, 360), 90).convert("RGB")
files = {}  # large ones, which aren't read whole when they are opened, and a small one
for name, im, options in (("a.png", noise, {}), ("b.jpg", noise, {"quality": 95}), ("c.bmp", noise, {}), ("d.webp", noise, {"lossless": True}),
                          ("e.gif", noise, {"save_all": True, "append_images": [noise.rotate(90), noise.rotate(180)], "duration": 50}), ("f.png", noise.resize((20, 20)), {}),
                          ("g.jpg", noise.resize((1500, 1200)), {"quality": 97, "exif": b"Exif\0\0II*\0\x08\0\0\0\0\0" + os.urandom(60000), "icc_profile": os.urandom(600000)})):
    out = io.BytesIO()
    im.save(out, name.split(".")[1].replace("jpg", "jpeg"), **options)
    files[name] = out.getvalue()


def look(im):
    return im.size, im.mode if im.format != "GIF" else "", im.convert("RGBA").tobytes()


def check(what, f, but=()):
    """`f(module, path)` gives the same in both libraries, or an error in both. `but` names files that BloodPill is done with sooner."""
    global bad, n
    for name, data in files.items():
        got = []
        for M in (P, B):
            path = os.path.join(folder, name)
            with open(path, "wb") as file:
                file.write(data)
            try:
                got.append(f(M, path))
            except Exception:
                got.append("error")
        n += 1
        if got[0] != got[1] and name not in but:
            bad += 1
            print("BAD", what, name, str(got)[:200])


def closed(M, path):
    with open(path, "rb") as file:
        im = M.open(file)
    return look(im)


def after_with(M, path):
    with M.open(path) as im:
        im.size
    return look(im)


def removed(M, path):
    im = M.open(path)
    os.remove(path)
    return look(im)


def cut(M, path):
    im = M.open(path)
    os.truncate(path, len(files[os.path.basename(path)]) // 2)
    return look(im)


def replaced(M, path):
    im = M.open(path)
    with open(path, "r+b") as file:
        file.truncate(0)
        file.write(files["f.png"])
    return look(im)


def last_frame(M, path):
    im = M.open(path)
    im.seek(getattr(im, "n_frames", 1) - 1)
    return look(im)


def left_open(M, path):
    """How many files an image holds on to: when it is open, read, checked, and closed."""
    held, out = lambda: len(os.listdir("/proc/self/fd")), []
    for step in (lambda im: im.load(), lambda im: im.verify(), lambda im: im.close()):
        before, im = held(), M.open(path)
        out.append(held() - before)
        step(im)
        out.append(held() - before)
    return out


class Pieces:
    """A file that gives a little at a time."""

    def __init__(self, data):
        self.f = io.BytesIO(data)

    def read(self, k=-1):
        return self.f.read(k if k < 0 else min(k, 7000))

    def seek(self, *a):
        return self.f.seek(*a)


small = ("d.webp", "f.png")
check("a path", lambda M, path: look(M.open(path)))
check("what the file says", lambda M, path: {k: v for k, v in M.open(path).info.items() if k in ("exif", "icc_profile")})
check("an open file", lambda M, path: look(M.open(open(path, "rb"))))
check("a file closed too soon", closed, small)
check("after `with`, unread", after_with, small)
check("removed", removed)
check("cut short", cut, small)
check("another picture in its place", replaced, small)
check("the last frame", last_frame)
if os.path.isdir("/proc/self/fd"):
    check("files left open", left_open, (*small, "e.gif"))  # BloodPill lets go of an animated GIF once it is read
for name, data in files.items():
    want = look(B.open(io.BytesIO(data)))
    n += 2
    if look(B.open(Pieces(data))) != want:
        bad += 1
        print("BAD in pieces", name)
    path, got = os.path.join(folder, name), []
    with open(path, "wb") as file:
        file.write(data)
    im = B.open(path)
    threads = [threading.Thread(target=lambda: got.append((im.n_frames and im.convert("RGBA").tobytes()))) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if got != [want[2]] * 6:
        bad += 1
        print("BAD threads", name)
for name in files:
    os.remove(os.path.join(folder, name))
os.rmdir(folder)
print(n, "checks", bad, "bad")
sys.exit(bad > 0)
