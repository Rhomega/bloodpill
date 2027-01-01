/* Moves pixels between PNG rows and this library's images. No Python here. */
#ifndef PIXELS_H
#define PIXELS_H
#include <limits.h>
#include <stdint.h>
#include <string.h>
#if defined(__x86_64__)
#include <immintrin.h>
#elif defined(__aarch64__)
#include <arm_neon.h>
#endif

/* How small pixels are packed for a PNG. Numbers are shared with _formats.py. */
enum { SAVE_L, SAVE_LA, SAVE_I16, SAVE_P, SAVE_P4, SAVE_P2, SAVE_BITS };

/* One call into Blood: where decoded rows go, or the results it hands back. */
struct call { uint8_t *px; int w, h, depth, color, mutable_result, count; void *out[2], *thread; };

/* ---- opening: PNG rows to Pillow's pixels ---- */

#if defined(__x86_64__)
__attribute__((target("avx2"))) static int rgb_fast(uint8_t *restrict d, const uint8_t *restrict s, int n) {
    const __m256i sh = _mm256_setr_epi8(0, 1, 2, -1, 3, 4, 5, -1, 6, 7, 8, -1, 9, 10, 11, -1,
                                        0, 1, 2, -1, 3, 4, 5, -1, 6, 7, 8, -1, 9, 10, 11, -1);
    const __m256i alpha = _mm256_set1_epi32((int)0xff000000u);
    int x = 0;
    for (; n - x >= 10; x += 8, s += 24, d += 32) { /* reads 28 bytes of the 30 or more left */
        __m256i v = _mm256_inserti128_si256(_mm256_castsi128_si256(_mm_loadu_si128((const __m128i *)s)),
                                            _mm_loadu_si128((const __m128i *)(s + 12)), 1);
        _mm256_storeu_si256((__m256i *)d, _mm256_or_si256(_mm256_shuffle_epi8(v, sh), alpha));
    }
    return x;
}
#elif defined(__aarch64__)
static int rgb_fast(uint8_t *restrict d, const uint8_t *restrict s, int n) {
    int x = 0;
    for (; n - x >= 16; x += 16, s += 48, d += 64) {
        const uint8x16x3_t v = vld3q_u8(s);
        vst4q_u8(d, ((uint8x16x4_t){{v.val[0], v.val[1], v.val[2], vdupq_n_u8(255)}}));
    }
    return x;
}
#else
static int rgb_fast(uint8_t *d, const uint8_t *s, int n) { return 0; }
#endif

/* Writes `n` pixels, `dx` apart, from one unfiltered PNG row. */
static int put_row(const struct call *c, uint8_t *d, uint32_t dx, const uint8_t *s, int n) {
    const int depth = c->depth, color = c->color;
    if (depth < 8) {
        const int per = 8 / depth, mask = (1 << depth) - 1;
        const int mul = color == 3 ? 1 : 255 / mask;
        int x = 0;
        if (depth == 1 && dx == 1) for (; x + 8 <= n; x += 8) { /* eight at a time: each byte gets its own bit, then becomes 0 or 1 */
            uint64_t v = (s[x / 8] * 0x0101010101010101ull) & 0x0102040810204080ull;
            v = ((v + 0x7f7f7f7f7f7f7f7full) | v) >> 7 & 0x0101010101010101ull;
            v *= (unsigned)mul;
            memcpy(d + x, &v, 8);
        }
        for (; x < n; x++) {
            int shift = 8 - depth * (x % per + 1);
            d[(size_t)x * dx] = (uint8_t)(((s[x / per] >> shift) & mask) * mul);
        }
        return 1;
    }
    if (depth == 8) switch (color) {
        case 0: case 3:
            if (dx == 1) memcpy(d, s, (size_t)n);
            else for (int x = 0; x < n; x++) d[(size_t)x * dx] = s[x];
            return 1;
        case 2: {
            int x = 0;
            if (dx == 1) { x = rgb_fast(d, s, n); d += (size_t)x * 4; s += (size_t)x * 3; }
            for (; x < n; x++, s += 3, d += (size_t)dx * 4) { d[0] = s[0]; d[1] = s[1]; d[2] = s[2]; d[3] = 255; }
            return 1;
        }
        case 4:
            for (int x = 0; x < n; x++, s += 2, d += (size_t)dx * 4) { d[0] = d[1] = d[2] = s[0]; d[3] = s[1]; }
            return 1;
        case 6:
            if (dx == 1) memcpy(d, s, (size_t)n * 4);
            else for (int x = 0; x < n; x++, s += 4, d += (size_t)dx * 4) memcpy(d, s, 4);
            return 1;
    }
    if (depth == 16) switch (color) {
        case 0: /* Pillow's "I;16" is little endian */
            for (int x = 0; x < n; x++, s += 2, d += (size_t)dx * 2) { d[0] = s[1]; d[1] = s[0]; }
            return 1;
        case 2:
            for (int x = 0; x < n; x++, s += 6, d += (size_t)dx * 4) { d[0] = s[0]; d[1] = s[2]; d[2] = s[4]; d[3] = 255; }
            return 1;
        case 4:
            for (int x = 0; x < n; x++, s += 4, d += (size_t)dx * 4) { d[0] = d[1] = d[2] = s[0]; d[3] = s[2]; }
            return 1;
        case 6:
            for (int x = 0; x < n; x++, s += 8, d += (size_t)dx * 4) { d[0] = s[0]; d[1] = s[2]; d[2] = s[4]; d[3] = s[6]; }
            return 1;
    }
    return 0;
}

static int pixel_size(int depth, int color) {
    if (color == 0) return depth == 16 ? 2 : 1;
    return color == 3 ? 1 : 4;
}

/* Gives back the memory of a big buffer's part that has been read for the last time. Its owner frees the rest. */
enum { SPENT = 4 << 20 };
static void spent(const uint8_t *from, const uint8_t *to) {
#ifdef MADV_DONTNEED
    const uintptr_t page = 1 << 16, a = ((uintptr_t)from + page - 1) & ~(page - 1), b = (uintptr_t)to & ~(page - 1);
    if (b > a) madvise((void *)a, b - a, MADV_DONTNEED);
#endif
}

int32_t bp_host_rows(uint64_t ctx, uint32_t x0, uint32_t y0, uint32_t dx, uint32_t dy, uint32_t w, uint32_t h,
                     uint64_t row_bytes, const uint8_t *raw, size_t n) {
    struct call *c = (struct call *)(uintptr_t)ctx;
    const int channels = c->color == 2 ? 3 : c->color == 4 ? 2 : c->color == 6 ? 4 : 1;
    /* Recheck every bound here rather than trust the caller. */
    if (!w || !h || !dx || !dy || w > INT_MAX || h > INT_MAX) return -1;
    if ((uint64_t)x0 + (uint64_t)(w - 1) * dx >= (uint64_t)c->w) return -1;
    if ((uint64_t)y0 + (uint64_t)(h - 1) * dy >= (uint64_t)c->h) return -1;
    if (row_bytes != ((uint64_t)w * channels * c->depth + 7) / 8 || n / (row_bytes + 1) < h) return -1;
    const size_t ps = (size_t)pixel_size(c->depth, c->color);
    const uint8_t *kept = raw; /* an interlaced picture comes in several calls, so there the parts next to each other stay whole */
    const int last = (uint64_t)(row_bytes + 1) * h >= SPENT && dx == 1 && dy == 1;
    for (uint32_t y = 0; y < h; y++) {
        const uint8_t *now = raw + (size_t)y * (row_bytes + 1);
        if (last && now - kept >= SPENT) { spent(kept, now); kept = now; }
        uint8_t *d = c->px + ((y0 + (size_t)y * dy) * (size_t)c->w + x0) * ps;
        if (!put_row(c, d, dx, raw + (size_t)y * (row_bytes + 1) + 1, (int)w)) return -1;
    }
    return 1;
}

static uint32_t save_row_bytes(int save, int w) {
    switch (save) {
        case SAVE_LA: case SAVE_I16: return (uint32_t)w * 2;
        case SAVE_P4: return ((uint32_t)w + 1) / 2;
        case SAVE_P2: return ((uint32_t)w + 3) / 4;
        case SAVE_BITS: return ((uint32_t)w + 7) / 8;
        default: return (uint32_t)w;
    }
}

/* Packs whole images for a PNG with small pixels. */
static void pack_rows(const uint8_t *s, uint8_t *dst, int w, int h, int save) {
    const uint32_t row = save_row_bytes(save, w);
    const size_t from = (size_t)w * (save == SAVE_LA ? 4 : save == SAVE_I16 ? 2 : 1);
    for (int y = 0; y < h; y++, dst += row, s += from) {
        switch (save) {
            case SAVE_LA:
                for (int x = 0; x < w; x++) { dst[x * 2] = s[x * 4]; dst[x * 2 + 1] = s[x * 4 + 3]; }
                break;
            case SAVE_I16:
                for (int x = 0; x < w; x++) { dst[x * 2] = s[x * 2 + 1]; dst[x * 2 + 1] = s[x * 2]; }
                break;
            case SAVE_P4:
                memset(dst, 0, row);
                for (int x = 0; x < w; x++) dst[x / 2] |= (uint8_t)((s[x] & 15) << (4 - 4 * (x % 2)));
                break;
            case SAVE_P2:
                memset(dst, 0, row);
                for (int x = 0; x < w; x++) dst[x / 4] |= (uint8_t)((s[x] & 3) << (6 - 2 * (x % 4)));
                break;
            case SAVE_BITS:
                memset(dst, 0, row);
                for (int x = 0; x < w; x++) dst[x / 8] |= (uint8_t)((s[x] != 0) << (7 - x % 8));
                break;
            default: memcpy(dst, s, row);
        }
    }
}

#endif
