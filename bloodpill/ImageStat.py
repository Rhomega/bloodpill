"""Numbers about an image, per channel."""
import math
from functools import cached_property


class Stat:
    def __init__(self, image_or_list, mask=None):
        self.h = image_or_list if isinstance(image_or_list, list) else image_or_list.histogram(mask)
        self.bands = list(range(len(self.h) // 256))

    def _each(self, f):
        return [f(self.h[i * 256:i * 256 + 256]) for i in self.bands]

    @cached_property
    def extrema(self):
        def ends(c):
            used = [i for i, n in enumerate(c) if n]
            return (used[0], used[-1]) if used else (255, 0)
        return self._each(ends)

    count = cached_property(lambda self: self._each(sum))
    sum = cached_property(lambda self: self._each(lambda c: float(sum(i * n for i, n in enumerate(c)))))
    sum2 = cached_property(lambda self: self._each(lambda c: float(sum(i * i * n for i, n in enumerate(c)))))
    mean = cached_property(lambda self: [s / n if n else 0 for s, n in zip(self.sum, self.count)])
    rms = cached_property(lambda self: [math.sqrt(s / n) if n else 0 for s, n in zip(self.sum2, self.count)])
    var = cached_property(lambda self: [(q - s * s / n) / n if n else 0 for q, s, n in zip(self.sum2, self.sum, self.count)])
    stddev = cached_property(lambda self: [math.sqrt(v) for v in self.var])

    @cached_property
    def median(self):
        def middle(c):
            half, s = sum(c) // 2, 0
            for i, n in enumerate(c):
                s += n
                if s > half:
                    return i
            return 255
        return self._each(middle)


Global = Stat
