"""Going through the frames of an image."""


class Iterator:
    def __init__(self, im):
        if not hasattr(im, "seek"):
            raise AttributeError("im must have seek method")
        self.im, self.position = im, 0

    def __getitem__(self, i):
        try:
            self.im.seek(i)
            return self.im
        except EOFError as e:
            raise IndexError("end of sequence") from e

    def __iter__(self):
        return self

    def __next__(self):
        try:
            self.im.seek(self.position)
        except EOFError as e:
            raise StopIteration from e
        self.position += 1
        return self.im


def all_frames(im, func=None):
    out = []
    for one in im if isinstance(im, list) else [im]:
        at = one.tell()
        out += [f.copy() for f in Iterator(one)]
        one.seek(at)
    return [func(f) for f in out] if func else out
