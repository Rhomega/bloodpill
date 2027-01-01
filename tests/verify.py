"""verify() on damaged PNG files, beside Pillow's: both refuse the same ones, with the same kind of error. usage: verify.py seed rounds"""
import io
import os
import random
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image as P
from bloodpill import Image as B

R = random.Random(int(sys.argv[1]))
n = bad = refused = 0


def tried(X, data):
    try:
        im = X.open(io.BytesIO(data))
    except Exception:
        return "not opened"
    try:
        im.verify()
    except Exception as e:
        return "SyntaxError" if isinstance(e, SyntaxError) else "OSError" if isinstance(e, OSError) else repr(e)
    return "whole"


for _ in range(int(sys.argv[2])):
    m = R.choice(["RGB", "L", "RGBA", "P", "1"])
    size = R.randint(1, 120), R.randint(1, 120)
    im = P.effect_noise(size, 60).convert(m)
    f = io.BytesIO()
    (im if R.random() < .5 else B.frombytes(m, size, im.tobytes()) if m != "P" else im).save(f, "PNG")
    data = bytearray(f.getvalue())
    how = R.randrange(6)
    if how == 1:
        data[R.randrange(33, len(data))] ^= 1 << R.randrange(8)
    elif how == 2:
        del data[R.randrange(33, len(data)):]
    elif how == 3:
        at = R.randrange(33, len(data))
        del data[at:at + R.randint(1, 20)]
    elif how == 4:
        del data[len(data) - R.randint(1, 20):]
    elif how == 5:
        data += R.randbytes(R.randint(1, 30))
    a, b = tried(P, bytes(data)), tried(B, bytes(data))
    n += 1
    refused += a not in ("whole", "not opened")
    if a != b:
        bad += 1
        if bad < 8:
            print(m, size, how, a, b)
# JPEG: every file that was cut short is refused, which Pillow's doesn't do, and no whole one is.
for _ in range(200):
    im = P.effect_noise((R.randint(16, 200), R.randint(16, 200)), 30).convert(R.choice(["RGB", "L"]))
    f = io.BytesIO()
    im.save(f, "JPEG", progressive=R.random() < .5)
    data = f.getvalue()
    start = data.rfind(b"\xff\xda") + 14
    n += 2
    a, b = tried(B, data + R.randbytes(R.choice([0, 9]))), tried(B, data[:R.randrange(start, len(data) - 1)])
    if (a, b) != ("whole", "OSError"):
        bad += 1
        print("JPEG", im.mode, im.size, a, b)
# The same with files on disk, large ones too, of which it only reads the start and the end. Afterwards the file is closed.
with tempfile.TemporaryDirectory() as d:
    path = os.path.join(d, "a.jpg")
    P.effect_noise((900, 700), 60).save(path, quality=95)
    data = open(path, "rb").read()
    for cut, want in ((data, "whole"), (data + b"more", "whole"), (data[:-1], "OSError"), (data[:len(data) // 2], "OSError"), (data[:1 << 16], "OSError")):
        open(path, "wb").write(cut)
        im, got = B.open(path), "whole"
        try:
            im.verify()
        except OSError:
            got = "OSError"
        n += 1
        if got != want or any(os.path.realpath(f"/proc/self/fd/{f}") == path for f in os.listdir("/proc/self/fd")):
            bad += 1
            print("JPEG on disk", len(cut), got, "not", want, "or still open")
    f = open(path, "wb+")
    f.write(data)
    f.seek(0)
    im = B.open(f)
    im.verify()
    n += 1
    if f.closed or im.convert("L").tobytes() != B.open(io.BytesIO(data)).convert("L").tobytes():
        bad += 1
        print("a file that the program opened")
    f.close()
print(f"verify(): {n} files, {refused} of them refused, {bad} different")
sys.exit(bad > 0)
