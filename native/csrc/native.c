/* Glue between Python buffers and the Blood library. Built against Python's stable ABI, so one build serves CPython 3.11 and later.
   Every function takes and returns plain buffers; None means the library refused the input. */
#define _DEFAULT_SOURCE
#define PY_SSIZE_T_CLEAN
#define Py_LIMITED_API 0x030B0000
#include <Python.h>
#include <math.h>
#include <stdbool.h>
#include <stdlib.h>
#ifdef __linux__
#include <sys/mman.h>
#endif
#include "bpil_core.h"
#if defined(__aarch64__) && defined(__linux__)
#include <asm/hwcap.h>
#include <sys/auxv.h>
#endif
#include "pixels.h"

/* Python 3.12's headers hand out None, True and False without counting the reference, even in a build for 3.11, which does count and in the end stops. */
#undef Py_RETURN_NONE
#undef Py_RETURN_TRUE
#undef Py_RETURN_FALSE
#define Py_RETURN_NONE return Py_NewRef(Py_None)
#define Py_RETURN_TRUE return Py_NewRef(Py_True)
#define Py_RETURN_FALSE return Py_NewRef(Py_False)

int32_t bp_host_bytes(uint64_t ctx, const uint8_t *p, size_t n) {
    struct call *c = (struct call *)(uintptr_t)ctx;
    if (c->count > 1) return -1;
    PyEval_RestoreThread(c->thread); /* LEAVE's. While Python shuts down this ends or parks the thread, where PyGILState_Ensure would crash. */
    const int big = n >= 2 * SPENT && !c->mutable_result;
    PyObject *o = c->mutable_result ? PyByteArray_FromStringAndSize((const char *)p, (Py_ssize_t)n) : PyBytes_FromStringAndSize(big ? NULL : (const char *)p, (Py_ssize_t)n);
    if (o) c->out[c->count++] = o;
    c->thread = PyEval_SaveThread();
    if (o && big) { /* as the copy grows, the original goes */
        uint8_t *d = (uint8_t *)PyBytes_AsString(o);
        for (size_t at = 0; at < n; at += SPENT) { const size_t k = n - at < SPENT ? n - at : SPENT; memcpy(d + at, p + at, k); spent(p + at, p + at + k); }
    }
    return o ? 1 : -1;
}
#define CTX ((uint64_t)(uintptr_t)&c)
#define ARGS(...) if (!PyArg_ParseTuple(a, __VA_ARGS__)) return NULL
#define F(name) static PyObject *name(PyObject *self, PyObject *a)
#define FREE Py_BEGIN_ALLOW_THREADS
#define BACK Py_END_ALLOW_THREADS
/* The same around calls that hand results to bp_host_bytes, which borrows the thread's state to make them. */
#define LEAVE { c.thread = PyEval_SaveThread();
#define ENTER PyEval_RestoreThread(c.thread); }

static PyObject *stopped(void) { PyErr_SetString(PyExc_RuntimeError, "image library stopped on an internal check"); return NULL; }
/* Hands over up to two results, or None when refused. */
static PyObject *results(struct call *c, long long rc) {
    if (rc > 0 && c->count == 1) return c->out[0];
    if (rc > 0 && c->count == 2) return Py_BuildValue("(NN)", c->out[0], c->out[1]);
    for (int i = 0; i < c->count; i++) Py_DECREF((PyObject *)c->out[i]);
    if (PyErr_Occurred()) return NULL;
    if (rc == 0) return stopped();
    Py_RETURN_NONE;
}
/* Asks for large pages under a big new buffer. The system hands out memory page by page on first touch, which for a picture
   of a few megabytes takes longer than most of the work done on it. */
static void roomy(const void *p, size_t n) {
#ifdef MADV_HUGEPAGE
    /* Rounded outwards: neighbors on the heap are covered too, and what isn't there is skipped. */
    const uintptr_t big = 2 << 20, a = (uintptr_t)p & ~(big - 1), b = ((uintptr_t)p + n + big - 1) & ~(big - 1);
    if (n >= big / 2) madvise((void *)a, b - a, MADV_HUGEPAGE);
#endif
}
static PyObject *fresh(size_t n, uint8_t **p) {
    if (n > PY_SSIZE_T_MAX) return PyErr_NoMemory();
    PyObject *o = PyByteArray_FromStringAndSize(NULL, (Py_ssize_t)n + (n >= 4096 ? 64 : 0));
    if (o && n >= 4096) {
        /* Pixels start on a multiple of 64 bytes, so that reads of 32 don't straddle two cache lines. Dropping bytes from the front of a
           bytearray moves its start, not the bytes; if some Python does it otherwise, only the speed changes. */
        const uintptr_t off = (uintptr_t)PyByteArray_AsString(o) & 63;
        if ((off && PySequence_DelSlice(o, 0, (Py_ssize_t)(64 - off)) < 0) || PyByteArray_Resize(o, (Py_ssize_t)n) < 0) { Py_DECREF(o); return NULL; }
    }
    if (o) { *p = (uint8_t *)PyByteArray_AsString(o); roomy(*p, n); }
    return o;
}
static PyObject *fresh_bytes(size_t n, uint8_t **p) { /* a bytes object, still to be filled */
    if (n > PY_SSIZE_T_MAX) return PyErr_NoMemory();
    PyObject *o = PyBytes_FromStringAndSize(NULL, (Py_ssize_t)n);
    if (o) { *p = (uint8_t *)PyBytes_AsString(o); roomy(*p, n); }
    return o;
}
static PyObject *made(PyObject *o, long long rc) {
    if (rc > 0) return o;
    Py_DECREF(o);
    if (rc == 0) return stopped();
    Py_RETURN_NONE;
}

F(png_decode) { /* data, first_len, w, h, depth, color, interlace -> (pixels, end of data) */
    Py_buffer b; unsigned long long first; int w, h, depth, color, interlace;
    ARGS("y*Kiiiii", &b, &first, &w, &h, &depth, &color, &interlace);
    struct call c = {0}; c.w = w; c.h = h; c.depth = depth; c.color = color;
    long long rc = -1; PyObject *o = NULL;
    if (w > 0 && h > 0 && b.len > 0 && depth > 0 && depth <= 16) {
        o = fresh((size_t)w * h * pixel_size(depth, color), &c.px);
        if (!o) { PyBuffer_Release(&b); return NULL; }
        LEAVE rc = bp_png_decode(CTX, b.buf, (size_t)b.len, first, (uint32_t)w, (uint32_t)h, (uint32_t)depth, (uint8_t)color, (uint8_t)interlace); ENTER
    }
    PyBuffer_Release(&b);
    if (rc > 0) return Py_BuildValue("(NL)", o, rc - 1);
    Py_XDECREF(o);
    if (rc == 0) return stopped();
    Py_RETURN_NONE;
}
F(decode) { /* data, eighths of a JPEG's size (8) -> (size, RGBA pixels) */
    Py_buffer b; unsigned eighths = 8; ARGS("y*|I", &b, &eighths);
    struct call c = {0}; c.mutable_result = 1; long long rc;
    LEAVE rc = bp_open(CTX, b.buf, (size_t)b.len, eighths); ENTER
    PyBuffer_Release(&b); return results(&c, rc);
}
F(jpeg) { /* data, eighths of its size, (w, h), whether it is gray -> pixels, four bytes each or one */
    Py_buffer b; unsigned eighths; int w, h, gray; ARGS("y*I(ii)p", &b, &eighths, &w, &h, &gray);
    const size_t n = w > 0 && h > 0 ? (size_t)w * (size_t)h * (gray ? 1 : 4) : 0;
    uint8_t none, *d = &none; PyObject *o = NULL; long long rc = n ? 2 : -1;
    /* Room for a large picture only once its file looks the part, so that a few bytes can't ask for much memory. */
    if (n > 1 << 20) { FREE rc = bp_jpeg(b.buf, (size_t)b.len, d, 0, (uint32_t)w, (uint32_t)h, eighths, gray != 0); BACK }
    if (rc == 2) {
        o = fresh(n, &d); rc = -1;
        if (o) { FREE memset(d, 0, n); rc = bp_jpeg(b.buf, (size_t)b.len, d, n, (uint32_t)w, (uint32_t)h, eighths, gray != 0); BACK }
    }
    PyBuffer_Release(&b);
    if (o) return made(o, rc);
    if (PyErr_Occurred()) return NULL;
    if (rc == 0) return stopped();
    Py_RETURN_NONE;
}
F(gif_map) { /* data, whether to go past the first frame -> 32-bit words, see bp_gif_map */
    Py_buffer b; int whole; ARGS("y*p", &b, &whole);
    struct call c = {0}; long long rc;
    LEAVE rc = bp_gif_map(CTX, b.buf, (size_t)b.len, whole != 0); ENTER
    PyBuffer_Release(&b); return results(&c, rc);
}
F(gif_play) { /* data, canvas, state, scratch, joined, kept, how many frames, whether alpha is always 255 -> 1 done, 2 larger buffers, 3 no more frames, or None */
    Py_buffer b, p, s, x, y, z; unsigned long long upto; int solid;
    ARGS("y*w*w*w*w*w*Kp", &b, &p, &s, &x, &y, &z, &upto, &solid);
    long long rc = -1;
    if (s.len % 8 == 0 && (uintptr_t)s.buf % 8 == 0) {
        FREE rc = bp_gif_play(b.buf, (size_t)b.len, p.buf, (size_t)p.len, s.buf, (size_t)s.len / 8, x.buf, (size_t)x.len, y.buf, (size_t)y.len, z.buf, (size_t)z.len, upto, solid != 0); BACK
    }
    PyBuffer_Release(&b); PyBuffer_Release(&p); PyBuffer_Release(&s); PyBuffer_Release(&x); PyBuffer_Release(&y); PyBuffer_Release(&z);
    if (rc == 0) return stopped();
    if (rc < 0) Py_RETURN_NONE;
    return PyLong_FromLongLong(rc);
}
F(room) { /* n -> a buffer of n bytes. They hold anything until they are written: only for buffers that no one reads before. */
    Py_ssize_t n; ARGS("n", &n); uint8_t *p;
    if (n < 0) { PyErr_SetString(PyExc_ValueError, "negative size"); return NULL; }
    return fresh((size_t)n, &p);
}
F(png_zlib) { /* pixels, w, h, kind (0 RGB, 1 RGBA, 2 small), save -> zlib stream */
    Py_buffer b; int w, h, kind, save; ARGS("y*iiii", &b, &w, &h, &kind, &save);
    struct call c = {0}; long long rc = -1;
    if (w > 0 && h > 0 && w <= INT_MAX / 4 && save >= 0 && save <= SAVE_BITS) {
        size_t from = (size_t)w * h * (kind < 2 || save == SAVE_LA ? 4 : save == SAVE_I16 ? 2 : 1);
        if ((size_t)b.len == from) {
            if (kind < 2) {
                /* Only what gets written of this is ever taken from the system: big new memory comes from it as zeros. */
                const size_t n = from < 1 << 16 ? 0 : bp_png_room((uint32_t)w, (uint32_t)h); uint8_t *d = n ? mmap(NULL, n, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0) : NULL;
                if (d == MAP_FAILED) d = NULL;
                LEAVE rc = bp_png_zlib(CTX, b.buf, from, (uint32_t)w, (uint32_t)h, kind, 0, 0, false, d, d ? n : 0); ENTER
                if (d && rc > 41) { LEAVE rc = bp_host_bytes(CTX, d + 41, (size_t)rc - 41); ENTER }
                if (d) munmap(d, n);
            } else {
                LEAVE
                if (save == SAVE_L || save == SAVE_P) rc = bp_png_zlib(CTX, b.buf, from, (uint32_t)w, (uint32_t)h, 2, (uint32_t)w, 1, save < SAVE_P, NULL, 0);
                else {
                    uint32_t row = save_row_bytes(save, w); uint8_t *t = malloc((size_t)row * h);
                    if (t) { pack_rows(b.buf, t, w, h, save); rc = bp_png_zlib(CTX, t, (size_t)row * h, (uint32_t)w, (uint32_t)h, 2, row, save == SAVE_LA || save == SAVE_I16 ? 2 : 1, save < SAVE_P, NULL, 0); free(t); }
                }
                ENTER
            }
        }
    }
    PyBuffer_Release(&b); return results(&c, rc);
}
F(save) { /* RGBA pixels, w, h, kind, quality -> file */
    Py_buffer b; int w, h, kind, q; ARGS("y*iiii", &b, &w, &h, &kind, &q);
    struct call c = {0}; long long rc = -1;
    if (w > 0 && h > 0) { LEAVE rc = bp_save(CTX, b.buf, (size_t)b.len, (uint32_t)w, (uint32_t)h, kind, (uint32_t)q); ENTER }
    PyBuffer_Release(&b); return results(&c, rc);
}
F(webp) { /* RGBA pixels, w, h, quality, with alpha -> VP8 frame, or (VP8 frame, ALPH payload) */
    Py_buffer b; int w, h, alpha; float q; ARGS("y*iifp", &b, &w, &h, &q, &alpha);
    struct call c = {0}; long long rc = -1;
    if (w > 0 && h > 0) { LEAVE rc = bp_webp(CTX, b.buf, (size_t)b.len, (uint32_t)w, (uint32_t)h, q, alpha != 0); ENTER }
    PyBuffer_Release(&b); return results(&c, rc);
}
F(glyphs) { /* font, face, pixels per em, code points as native u32, draw -> (words, pixels) */
    Py_buffer b, t; int face, draw; float px; ARGS("y*ify*p", &b, &face, &px, &t, &draw);
    struct call c = {0}; long long rc = -1;
    if (t.len % 4 == 0) { LEAVE rc = bp_glyphs(CTX, b.buf, (size_t)b.len, (uint32_t)face, px, t.buf, (size_t)t.len / 4, draw != 0); ENTER }
    PyBuffer_Release(&b); PyBuffer_Release(&t); return results(&c, rc);
}

/* One resizing pass over a whole image. */
/* The same functions built for AVX-512 with VNNI; `wide` says whether this processor has it. Other kinds of processor have no such second build. */
#if defined(__x86_64__)
extern typeof(bp_resize) bq_resize;
static int wide_here(void) { __builtin_cpu_init(); return __builtin_cpu_supports("avx512vnni") && __builtin_cpu_supports("avx512f") && __builtin_cpu_supports("avx512bw") && __builtin_cpu_supports("avx512vl") && __builtin_cpu_supports("avx512dq") && __builtin_cpu_supports("avx512cd"); }
#else
#define bq_resize bp_resize
static int wide_here(void) { return 0; }
#endif
static int wide = 0;
F(wider) { /* on or off (left out: as it is) -> whether the AVX-512 functions are used */
    int on = wide; ARGS("|p", &on); wide = on && wide_here(); return PyBool_FromLong(wide);
}
F(resize) { /* pixels, w, h, new w, new h, filter, kind (1 one byte, 3 RGB in four bytes, 4 RGBA, 36 RGBA times alpha already), box (all) -> pixels */
    Py_buffer b; int w, h, dw, dh, filter, kind; double x0 = 0, y0 = 0, x1 = -1, y1 = -1; ARGS("y*iiiiii|(dddd)", &b, &w, &h, &dw, &dh, &filter, &kind, &x0, &y0, &x1, &y1);
    const int ps = kind == 1 ? 1 : 4, alpha = kind == 4 || kind == 36; long long rc = -1; uint8_t *d = NULL; PyObject *o = NULL;
    if (x1 < 0) { x1 = w; y1 = h; }
    x0 = (float)x0; y0 = (float)y0; x1 = (float)x1; y1 = (float)y1; /* as Pillow keeps them */
    if (w > 0 && h > 0 && dw > 0 && dh > 0 && (kind == 1 || kind == 3 || alpha) && (size_t)b.len == (size_t)w * h * ps && x0 >= 0 && y0 >= 0 && x1 >= x0 && y1 >= y0 && x1 <= w && y1 <= h) {
        o = fresh((size_t)dw * dh * ps, &d);
        if (o) {
            FREE
const double box[4] = {x0, y0, x1, y1};
            _Alignas(64) uint8_t work[20480]; rc = wide ? bq_resize(b.buf, (size_t)b.len, w, h, d, (size_t)dw * dh * ps, dw, dh, filter, kind, box, 4, work, sizeof work) : -2; /* -2: not a case for it */
            if (rc == -2) rc = bp_resize(b.buf, (size_t)b.len, w, h, d, (size_t)dw * dh * ps, dw, dh, filter, kind, box, 4, work, sizeof work);
           
            BACK
        }
    }
    PyBuffer_Release(&b);
    if (!o) { if (PyErr_Occurred()) return NULL; Py_RETURN_NONE; }
    return made(o, rc);
}
F(reduce) { /* pixels, w, bytes per pixel, x, y, box w, box h, factor across, factor down, solid -> pixels */
    Py_buffer b; Py_ssize_t w, x, y, bw, bh, fx, fy; int px, solid; ARGS("y*ninnnnnnp", &b, &w, &px, &x, &y, &bw, &bh, &fx, &fy, &solid);
    uint8_t *d = NULL; long long rc = -1; PyObject *o = NULL;
    if (w > 0 && x >= 0 && y >= 0 && bw > 0 && bh > 0 && fx > 0 && fy > 0 && (px == 1 || px == 4) && bw <= w && bh <= b.len / (w * px)) {
        const size_t n = (size_t)((bw - 1) / fx + 1) * ((bh - 1) / fy + 1) * px;
        if ((o = fresh(n, &d))) { FREE rc = bp_reduce(b.buf, (size_t)b.len, w, px, x, y, bw, bh, fx, fy, d, n, solid != 0); BACK }
    }
    PyBuffer_Release(&b);
    if (!o) { if (PyErr_Occurred()) return NULL; Py_RETURN_NONE; }
    return made(o, rc);
}

static unsigned long copies; /* how many same() has made: after one, an image may have let go of pixels that it only borrowed */
F(same) { /* pixels -> a copy */
    Py_buffer b; ARGS("y*", &b); copies++;
    uint8_t *d = NULL; PyObject *o = fresh((size_t)b.len, &d);
    if (o) { FREE memcpy(d, b.buf, (size_t)b.len); BACK }
    PyBuffer_Release(&b);
    return o;
}
F(fill) { /* pixels, bytes per pixel, ink -> an image all in one color */
    Py_ssize_t n; int px; unsigned ink; ARGS("niI", &n, &px, &ink);
    uint8_t *d = NULL; PyObject *o = px > 0 && px <= 4 && n >= 0 && n <= PY_SSIZE_T_MAX / px ? fresh((size_t)n * px, &d) : NULL;
    if (!o) { if (PyErr_Occurred()) return NULL; Py_RETURN_NONE; }
    long long rc; FREE rc = bp_fill(d, (size_t)n * px, (size_t)px, ink); BACK
    return made(o, rc);
}

/* ---- the usual ways to draw, taken straight from the caller's numbers ---- */

/* One coordinate, cut to a whole number as int() does; 0 for anything but a plain number of sensible size. */
static int coordinate(PyObject *v, double *real, int32_t *whole) {
    double r;
    if (PyFloat_CheckExact(v)) r = PyFloat_AsDouble(v);
    else if (PyLong_CheckExact(v)) { r = PyLong_AsDouble(v); if (r == -1.0 && PyErr_Occurred()) { PyErr_Clear(); return 0; } }
    else return 0;
    if (!(r > -1e6 && r < 1e6)) return 0;
    *real = r; *whole = (int32_t)r;
    return 1;
}
/* The points in a list or tuple of numbers or of pairs; -1 for any other shape. */
static Py_ssize_t points(PyObject *xy, double *real, int32_t *whole, Py_ssize_t most) {
    int list = PyList_CheckExact(xy);
    if (!list && !PyTuple_CheckExact(xy)) return -1;
    Py_ssize_t n = list ? PyList_Size(xy) : PyTuple_Size(xy), k = 0;
    for (Py_ssize_t i = 0; i < n; i++) {
        PyObject *v = list ? PyList_GetItem(xy, i) : PyTuple_GetItem(xy, i);
        if (PyTuple_CheckExact(v)) {
            if (k + 2 > most || PyTuple_Size(v) != 2 || k % 2) return -1;
            for (int j = 0; j < 2; j++, k++) if (!coordinate(PyTuple_GetItem(v, j), real + k, whole + k)) return -1;
        } else if (k >= most || !coordinate(v, real + k, whole + k)) return -1;
        else k++;
    }
    return k % 2 ? -1 : k / 2;
}
/* A color as this kind of image's bytes: 1 gray, 3 RGB, 4 RGBA (or RGB drawn on with see-through colors). 0: none, -1: not a plain one. */
static int color(PyObject *c, int kind, uint32_t *ink) {
    if (c == Py_None) return 0;
    long v[4] = {0, 0, 0, 255};
    if (kind == 1) {
        if (!PyLong_CheckExact(c)) return -1;
        v[0] = PyLong_AsLong(c);
        if (v[0] < 0 || v[0] > 255) { PyErr_Clear(); return -1; }
        *ink = (uint32_t)v[0];
        return 1;
    }
    if (!PyTuple_CheckExact(c)) return -1;
    Py_ssize_t n = PyTuple_Size(c);
    if (n != 3 && n != 4) return -1;
    for (Py_ssize_t i = 0; i < n; i++) {
        PyObject *e = PyTuple_GetItem(c, i);
        if (!PyLong_CheckExact(e)) return -1;
        v[i] = PyLong_AsLong(e);
        if (v[i] < 0 || v[i] > 255) { PyErr_Clear(); return -1; }
    }
    if (kind == 3) v[3] = 255;
    *ink = (uint32_t)v[0] | (uint32_t)v[1] << 8 | (uint32_t)v[2] << 16 | (uint32_t)v[3] << 24;
    return 1;
}
/* A box with four round corners: quarters of ellipses kept inside a clip box, and bars between them. The numbers follow Pillow's
   rounded_rectangle(). Returns 0 when it is a shape with corners that meet or none at all, with nothing drawn. */
static int rounded(uint8_t *p, size_t len, int w, int h, int px, int blend, const double *v, double radius, int has_in, uint32_t inside, int has_edge, uint32_t ink, int width) {
    const double least = fmin(fmin(v[2] - v[0], v[3] - v[1]), radius * 2);
    const int x0 = (int)rint(v[0]), y0 = (int)rint(v[1]), x1 = (int)rint(v[2]), y1 = (int)rint(v[3]), r = (int)floor(least / 2);
    if (!(least > 0) || least >= x1 - x0 - 1 || least >= y1 - y0 - 1) return 0;
    const int xr = (int)(x1 - least), xl = (int)(x0 + least), yb = (int)(y1 - least), yt = (int)(y0 + least);
#define HALF(v) ((int)floor((v) / 2.0))
    const int32_t corners[4][8] = {{x0, y0, xl, yt, 0, 0, HALF(x0 + xl), HALF(y0 + yt)}, {xr, y0, x1, yt, HALF(xr + x1 + 1), 0, w, HALF(y0 + yt)},
                                   {xr, yb, x1, y1, HALF(xr + x1 + 1), HALF(yb + y1 + 1), w, h}, {x0, yb, xl, y1, 0, HALF(yb + y1 + 1), HALF(x0 + xl), h}};
#undef HALF
    const int32_t fill[3][4] = {{x0 + r + 1, y0, x1 - r - 1, y1}, {x0, y0 + r + 1, x0 + r, y1 - r - 1}, {x1 - r, y0 + r + 1, x1, y1 - r - 1}};
    const int32_t edge[4][4] = {{x0 + r + 1, y0, x1 - r - 1, y0 + width - 1}, {x0 + r + 1, y1 - width + 1, x1 - r - 1, y1},
                                {x0, y0 + r + 1, x0 + width - 1, y1 - r - 1}, {x1 - width + 1, y0 + r + 1, x1, y1 - r - 1}};
    const size_t skew = (uintptr_t)p & 31;
    for (int pass = 0; pass < 2; pass++) {
        if (pass ? !has_edge : !has_in) continue;
        const uint32_t c = pass ? ink : inside;
        for (int i = 0; i < 4; i++) if (!bp_draw(p, len, w, h, px, pass ? 7 : 6, c, blend, pass ? width : 1, corners[i], 4, corners[i] + 4, 4, skew)) return -1;
        for (int i = 0; i < (pass ? 4 : 3); i++) {
            const int32_t *b = pass ? edge[i] : fill[i];
            if (b[2] >= b[0] && b[3] >= b[1] && !bp_draw(p, len, w, h, px, 2, c, blend, 1, b, 4, b, 0, skew)) return -1;
        }
    }
    return 1;
}
/* ---- arcs and slices: the lines that cut them out of an ellipse ---- */

/* glibc 2.38 has a second fmod(), and a program built there asks for that one. The first gives the same numbers, and is also in the older systems that the package is for. */
#if defined(__x86_64__)
__asm__(".symver fmod,fmod@GLIBC_2.2.5");
#elif defined(__aarch64__)
__asm__(".symver fmod,fmod@GLIBC_2.17");
#endif

/* Lines a x + b y + c >= 0, joined by both (0) or either (1). op 2 is one line. */
struct cut { int op; const struct cut *l, *r; double a, b, c; };
struct node { int32_t op, l, r; uint8_t v[24]; };
_Static_assert(sizeof(struct node) == 36, "no gaps, as bp_draw reads it");
static int spell(const struct cut *t, struct node *out, int *n) { /* in the order bp_draw reads them */
    const int at = (*n)++;
    out[at].op = t->op; out[at].l = out[at].r = 0; memset(out[at].v, 0, 24);
    if (t->op == 2) { const double v[3] = {t->a, t->b, t->c}; memcpy(out[at].v, v, 24); }
    else { const int l = spell(t->l, out, n), r = spell(t->r, out, n); out[at].l = l; out[at].r = r; }
    return at;
}
/* Two angles as Pillow brings them in order: 0 <= a < 360 and a <= b <= a + 360. It works in 32 bits, which decides some pixels. */
static void in_order(float *a, float *b) {
    const float s = *a, e = *b;
    if ((float)(e - s) >= 360) { *a = 0; *b = 360; return; }
    const float x = (float)fmod(s < 0 ? 360 - fmod(-(double)s, 360) : s, 360);
    *b = (float)(x + fmod(e < x ? 360 - fmod((float)(x - e), 360) : (float)(e - x), 360));
    *a = x;
}
/* kind: 0 arc, 1 chord, 2 a chord's line, 3 and 5 a slice's sides, 4 slice. Puts the box and the lines, as bp_draw's op 9 reads them, into `out` and returns
   how many numbers that is; -1 for the whole ellipse, 0 for nothing of it. */
enum { LINES = 4 + 8 * 9 };
static int cut_lines(int kind, int x0, int y0, int x1, int y1, double from, double to, double width, int32_t *to_draw) {
    float s = (float)from, e = (float)to;
    in_order(&s, &e);
    if (e == (float)(s + 360)) return -1;
    if (s == e) return 0;
    double rx = (double)x1 - x0, ry = (double)y1 - y0; const double pi = 3.141592653589793;
    struct cut t[8]; const struct cut *top = NULL;
#define LINE(i, p, q, c) t[i] = (struct cut){2, NULL, NULL, p, q, c}
#define JOIN(i, how, x, y) t[i] = (struct cut){how, &t[x], &t[y], 0, 0, 0}
    const double xl = rx * cos(s * pi / 180), yl = ry * sin(s * pi / 180), xr = rx * cos(e * pi / 180), yr = ry * sin(e * pi / 180);
    if (kind == 0) {
        const int flip = rx < ry;
        if (flip) { const double was = rx; rx = ry; ry = was; const float q = (float)(90 - (double)e); e = (float)(90 - (double)s); s = q; }
        in_order(&s, &e);
        if (e != (float)(s + 360)) {
            LINE(0, -rx * sin(s * pi / 180), ry * cos(s * pi / 180), (rx * rx - ry * ry) * sin(s * pi / 90) / 2);
            LINE(1, rx * sin(e * pi / 180), -ry * cos(e * pi / 180), (ry * ry - rx * rx) * sin(e * pi / 90) / 2);
            const int how = (float)(e - s) < 180 ? 0 : 1, hs = (int)(s / 180), he = (int)(e / 180);
            if (fmod(s, 180) == 0 || fmod(e, 180) == 0) JOIN(6, how, 0, 1);
            else if ((hs + he) % 2) { LINE(2, 0, 1 - hs % 2 * 2, 0); LINE(3, 0, 1 - he % 2 * 2, 0); JOIN(4, 0, 2, 0); JOIN(5, 0, 3, 1); JOIN(6, 1, 4, 5); }
            else { LINE(2, 0, e < 180 || e > 540 ? 1 : -1, 0); JOIN(3, how, 0, 1); JOIN(6, how, 3, 2); }
            top = &t[6];
            if (flip) for (int i = 0; i < 4; i++) if (t[i].op == 2) { const double was = t[i].a; t[i].a = t[i].b; t[i].b = was; }
        }
    } else if (kind == 1) { LINE(0, yr - yl, xl - xr, -((yr - yl) * xl + (xl - xr) * yl)); top = &t[0]; }
    else if (kind == 2) {
        const double p = yr - yl, q = xl - xr, c = -(p * xl + q * yl);
        LINE(0, p, q, c); LINE(1, -p, -q, 2 * width * sqrt(p * p + q * q) - c); JOIN(2, 0, 0, 1); top = &t[2];
    } else if (kind == 3 || kind == 5) {
        const double x = kind == 3 ? xl : xr, y = kind == 3 ? yl : yr, c = width * sqrt(y * y + x * x);
        LINE(0, -y, x, c); LINE(1, y, -x, c); LINE(2, x, y, 0); JOIN(3, 0, 0, 1); JOIN(4, 0, 3, 2); top = &t[4];
    } else {
        const float d = e - s;
        LINE(0, -yl, xl, 0); LINE(1, yr, -xr, 0); JOIN(2, d < 180 ? 0 : 1, 0, 1); top = &t[2];
        if (d < 90) { LINE(3, (xl + xr) / 2, (yl + yr) / 2, 0); JOIN(4, 0, 2, 3); top = &t[4]; }
    }
#undef LINE
#undef JOIN
    struct { int32_t box[4]; struct node n[8]; } out = {{x0, y0, x1, y1}, {{0}}}; int n = 0;
    if (top) spell(top, out.n, &n);
    memcpy(to_draw, &out, 16 + (size_t)n * sizeof(struct node));
    return 4 + n * 9;
}
F(cut) { /* kind (cut_lines), box as in ellipse(), two angles, width -> the box and the lines, for draw()'s op 9; True for the whole ellipse, None for nothing of it */
    int kind, x0, y0, x1, y1; double from, to, width; if (!PyArg_ParseTuple(a, "iiiiiddd", &kind, &x0, &y0, &x1, &y1, &from, &to, &width)) return NULL;
    if (!isfinite(from) || !isfinite(to)) { PyErr_SetString(PyExc_ValueError, "an angle has to be a number"); return NULL; }
    int32_t out[LINES]; const int n = cut_lines(kind, x0, y0, x1, y1, from, to, width, out);
    if (n < 0) Py_RETURN_TRUE;
    if (!n) Py_RETURN_NONE;
    return PyByteArray_FromStringAndSize((const char *)out, n * 4);
}
/* One part of an ellipse, in one color, by the same steps as Pillow. kind: 0 arc, 1 chord, 4 slice. */
static long long part(uint8_t *p, size_t len, int w, int h, int px, int blend, const int32_t *v, int kind, double from, double to, uint32_t ink, int width, int fill) {
    const size_t skew = (uintptr_t)p & 31; int32_t t[LINES]; int n = cut_lines(kind, v[0], v[1], v[2], v[3], from, to, width, t);
    const int a = v[2] - v[0], b = v[3] - v[1];
    if (n < 0) return bp_draw(p, len, w, h, px, fill ? 6 : 7, ink, blend, width, v, 4, v, 0, skew);
    if (!n) return 1;
    if (!fill) for (int side = kind == 1 ? 2 : 3; kind && side <= (kind == 1 ? 2 : 5); side += 2) {
        int32_t u[LINES]; const int m = cut_lines(side, v[0], v[1], v[2], v[3], from, to, width, u);
        const long long rc = bp_draw(p, len, w, h, px, 9, ink, blend, a + b + 1, u, (size_t)m, u, 0, skew);
        if (rc <= 0) return rc;
    }
    if (kind == 4 && !fill) {
        const double mx = ((double)v[0] + v[2] - width) / 2, my = ((double)v[1] + v[3] - width) / 2;
        const int x = (int)(mx >= 0 ? floor(mx + 0.5) : ceil(mx - 0.5)), y = (int)(my >= 0 ? floor(my + 0.5) : ceil(my - 0.5));
        const int32_t dot[4] = {x, y, x + width - 1, y + width - 1};
        const long long rc = bp_draw(p, len, w, h, px, 6, ink, blend, 1, dot, 4, dot, 0, skew);
        if (rc <= 0) return rc;
    }
    return bp_draw(p, len, w, h, px, 9, ink, blend, !fill ? width : kind == 1 ? a + b + 1 : a + b, t, (size_t)n, t, 0, skew);
}
F(ink) { /* color, kind (see color) -> the same in one number, or None when Python has to look at it */
    PyObject *v; int kind; uint32_t ink; ARGS("Oi", &v, &kind);
    if (v != Py_None && color(v, kind, &ink) > 0) return PyLong_FromUnsignedLong(ink);
    Py_RETURN_NONE;
}
static int number(PyObject *o) { /* an int; anything else, or one too large, leaves an error set */
    const long v = PyLong_CheckExact(o) ? PyLong_AsLong(o) : PyFloat_CheckExact(o) ? (PyErr_SetNone(PyExc_TypeError), -1) : PyNumber_AsSsize_t(o, PyExc_OverflowError);
    if (v < INT_MIN || v > INT_MAX) PyErr_SetNone(PyExc_OverflowError);
    return (int)v;
}
F(flat) { /* points in a list or tuple -> as 32-bit whole numbers, or None for anything out of the ordinary */
    PyObject *xy; ARGS("O", &xy);
    const int list = PyList_CheckExact(xy);
    if (!list && !PyTuple_CheckExact(xy)) Py_RETURN_NONE;
    const Py_ssize_t n = list ? PyList_Size(xy) : PyTuple_Size(xy); double real; uint8_t *p = NULL;
    if (n > INT_MAX / 8) Py_RETURN_NONE;
    const int pairs = n > 0 && PyTuple_CheckExact(list ? PyList_GetItem(xy, 0) : PyTuple_GetItem(xy, 0));
    PyObject *o = fresh((size_t)n * (pairs ? 8 : 4), &p);
    if (!o) return NULL;
    int32_t *q = (int32_t *)p; int ok = pairs || n % 2 == 0;
    /* Nothing below runs Python code, so the list keeps its length. */
    for (Py_ssize_t i = 0; ok && i < n; i++) {
        PyObject *v = list ? PyList_GetItem(xy, i) : PyTuple_GetItem(xy, i);
        if (!pairs) ok = coordinate(v, &real, q++);
        else ok = PyTuple_CheckExact(v) && PyTuple_Size(v) == 2 && coordinate(PyTuple_GetItem(v, 0), &real, q) && coordinate(PyTuple_GetItem(v, 1), &real, q + 1), q += 2;
    }
    if (ok) return o;
    Py_DECREF(o); Py_RETURN_NONE;
}
F(shape) { /* pixels (changed), (w, h), kind (color()'s, 5: blend), op (0 points, 1 line, 2 box, 4 polygon, 6 ellipse, 10 box with round corners, 11 arc, 12 chord, 15 slice),
                points, fill, outline, width, radius, and for the last three two angles
              -> True, or False with nothing drawn when any of it is out of the ordinary */
    PyObject *xy, *in, *edge; int w, h, kind, op, width; double radius = 0, from = 0, to = 0; Py_buffer b;
    enum { MOST = 256 };
    double real[MOST]; int32_t whole[MOST]; uint32_t ink = 0, inside = 0;
    /* Taken one by one: a small shape spends more time here than on its pixels. */
    const Py_ssize_t given = PyTuple_Size(a);
    if ((given != 9 && given != 11) || !PyTuple_Check(PyTuple_GetItem(a, 1)) || PyTuple_Size(PyTuple_GetItem(a, 1)) != 2 || PyObject_GetBuffer(PyTuple_GetItem(a, 0), &b, PyBUF_WRITABLE)) { PyErr_Clear(); Py_RETURN_FALSE; }
    w = number(PyTuple_GetItem(PyTuple_GetItem(a, 1), 0)); h = number(PyTuple_GetItem(PyTuple_GetItem(a, 1), 1));
    kind = number(PyTuple_GetItem(a, 2)); op = number(PyTuple_GetItem(a, 3)); xy = PyTuple_GetItem(a, 4); in = PyTuple_GetItem(a, 5); edge = PyTuple_GetItem(a, 6); width = number(PyTuple_GetItem(a, 7));
    radius = PyFloat_AsDouble(PyTuple_GetItem(a, 8));
    if (given == 11) { from = PyFloat_AsDouble(PyTuple_GetItem(a, 9)); to = PyFloat_AsDouble(PyTuple_GetItem(a, 10)); }
    if (PyErr_Occurred()) { PyErr_Clear(); PyBuffer_Release(&b); Py_RETURN_FALSE; }
    const int blend = kind == 5, px = kind == 1 ? 1 : 4;
    const Py_ssize_t n = points(xy, real, whole, MOST);
    const int has_in = color(in, blend ? 4 : kind, &inside), has_edge = color(edge, blend ? 4 : kind, &ink);
    int ok = n >= (op != 0) + 1 && (op > 10) == (given == 11) && has_in >= 0 && has_edge >= 0 && has_in + has_edge > 0 && width > 0 && width < 10000 && w > 0 && h > 0;
    if (ok && (op == 2 || op == 6 || op >= 10)) ok = n == 2 && real[2] >= real[0] && real[3] >= real[1];
    long long rc = 1;
    if (ok && op == 10) {
        rc = fabs(radius) < 1e6 ? rounded(b.buf, (size_t)b.len, w, h, px, blend, real, radius, has_in, inside, has_edge && !(has_in && ink == inside), ink, width) : 0;
        ok = rc > 0; rc = rc >= 0;
    } else if (ok && op > 10) {
        if (isfinite(from) && isfinite(to)) {
            if (has_in && op != 11) rc = part(b.buf, (size_t)b.len, w, h, px, blend, whole, op - 11, from, to, inside, 1, 1);
            if (op == 11) rc = part(b.buf, (size_t)b.len, w, h, px, blend, whole, 0, from, to, has_in ? inside : ink, width, 0);
            else if (rc > 0 && has_edge && !(has_in && ink == inside)) rc = part(b.buf, (size_t)b.len, w, h, px, blend, whole, op - 11, from, to, ink, width, 0);
        } else ok = 0;
    } else if (ok) {
        const size_t skew = (uintptr_t)b.buf & 31, m = (size_t)n * 2;
        if (has_in) rc = bp_draw(b.buf, (size_t)b.len, w, h, px, op, inside, blend, width, whole, m, whole, 0, skew);
        if (rc > 0 && has_edge && !(has_in && ink == inside)) {
            const int how = op == 4 ? width == 1 ? 5 : 8 : op + 1;
            rc = bp_draw(b.buf, (size_t)b.len, w, h, px, how, ink, blend, how == 8 ? width * 2 - 1 : width, whole, m, whole, 0, skew);
        }
    }
    PyBuffer_Release(&b);
    if (!rc) return stopped();
    return PyBool_FromLong(ok && rc > 0);
}
F(draw) { /* pixels (changed), w, h, bytes per pixel, op, ink, blend, width, points as i32, clip as i32 */
    Py_buffer b, xy, clip; int w, h, bpp, op, blend, width; unsigned ink;
    ARGS("w*iiiiIpiy*y*", &b, &w, &h, &bpp, &op, &ink, &blend, &width, &xy, &clip);
    long long rc;
    FREE rc = bp_draw(b.buf, (size_t)b.len, w, h, bpp, op, ink, blend != 0, width, xy.buf, (size_t)xy.len / 4, clip.buf, (size_t)clip.len / 4, (uintptr_t)b.buf & 31); BACK
    PyBuffer_Release(&b); PyBuffer_Release(&xy); PyBuffer_Release(&clip);
    return rc ? PyBool_FromLong(rc > 0) : stopped();
}
F(convert) { /* pixels, w, how (+ 256: as bytes), table, new length -> pixels */
    Py_buffer b, t; Py_ssize_t w, n; int how; ARGS("y*niy*n", &b, &w, &how, &t, &n);
    uint8_t *d = NULL; long long rc = -1; PyObject *o = n >= 0 && w > 0 ? how & 256 ? fresh_bytes((size_t)n, &d) : fresh((size_t)n, &d) : NULL;
    how &= 255;
    if (o && how == 24) memset(d, 0, (size_t)n);
    if (o) { FREE rc = n ? bp_convert(b.buf, (size_t)b.len, d, (size_t)n, (uint64_t)w, how, t.buf, (size_t)t.len) : 1; BACK }
    PyBuffer_Release(&b); PyBuffer_Release(&t);
    if (!o) { if (PyErr_Occurred()) return NULL; Py_RETURN_NONE; }
    return made(o, rc);
}
F(rows) { /* file's pixels of one byte, w, h, bytes from row to row, whether the last row comes first -> pixels */
    Py_buffer b; Py_ssize_t w, h, row; int up; ARGS("y*nnnp", &b, &w, &h, &row, &up);
    uint8_t *d = NULL; PyObject *o = NULL;
    if (w > 0 && h > 0 && row >= w && h - 1 <= (b.len - w) / row && b.len >= w && (o = fresh((size_t)w * h, &d))) {
        FREE for (Py_ssize_t y = 0; y < h; y++) memcpy(d + (up ? h - 1 - y : y) * w, (const uint8_t *)b.buf + y * row, (size_t)w); BACK
    }
    PyBuffer_Release(&b);
    if (!o) { if (PyErr_Occurred()) return NULL; Py_RETURN_NONE; }
    return o;
}
F(split) { /* pixels, 3 or 4 -> that many planes */
    Py_buffer s; int k; ARGS("y*i", &s, &k);
    const size_t n = (size_t)s.len / 4; uint8_t *d[4] = {NULL, NULL, NULL, NULL}; PyObject *o[4] = {NULL, NULL, NULL, NULL}, *out = NULL; long long rc = -1;
    int ok = k == 3 || k == 4;
    for (int i = 0; ok && i < k; i++) ok = (o[i] = fresh(n, d + i)) != NULL;
    if (ok) {
        FREE rc = n ? bp_split(s.buf, (size_t)s.len, d[0], n, d[1], n, d[2], n, k == 4 ? d[3] : d[0], k == 4 ? n : 0) : 1; BACK
        if (rc > 0) out = k == 4 ? Py_BuildValue("(OOOO)", o[0], o[1], o[2], o[3]) : Py_BuildValue("(OOO)", o[0], o[1], o[2]);
        else if (rc == 0) stopped();
        else PyErr_SetString(PyExc_ValueError, "not whole pixels");
    } else if (!PyErr_Occurred()) PyErr_SetString(PyExc_ValueError, "3 or 4 planes");
    PyBuffer_Release(&s);
    for (int i = 0; i < 4; i++) Py_XDECREF(o[i]);
    return out;
}
F(bmp) { /* pixels, w, how (0 as they are, else bp_convert's), bytes per pixel there, here, header -> the file, its rows padded and from the bottom up */
    Py_buffer s, head; Py_ssize_t w; int how, was, now; ARGS("y*niiiy*", &s, &w, &how, &was, &now, &head);
    uint8_t *d; PyObject *o = NULL; long long rc = -1;
    if (w > 0 && was > 0 && was <= 4 && now > 0 && now <= 4 && w <= INT_MAX / 4 && s.len % (w * was) == 0) {
        const size_t from = (size_t)w * was, row = (size_t)w * now, wide = (row + 3) & ~(size_t)3, h = (size_t)s.len / from;
        o = fresh_bytes((size_t)head.len + wide * h, &d);
        if (o) {
            FREE
            memcpy(d, head.buf, (size_t)head.len); d += head.len; rc = 1;
            for (size_t y = h; rc > 0 && y-- > 0; d += wide) {
                const uint8_t *p = (const uint8_t *)s.buf + y * from;
                if (how) rc = bp_convert(p, from, d, row, (uint64_t)w, how, p, 0); else if (was == now) memcpy(d, p, row); else rc = -1;
                memset(d + row, 0, wide - row);
            }
            BACK
        }
    }
    PyBuffer_Release(&s); PyBuffer_Release(&head);
    if (o) return made(o, rc);
    if (PyErr_Occurred()) return NULL;
    Py_RETURN_NONE;
}
F(merge) { /* three planes, a fourth or nothing -> pixels */
    Py_buffer r, g, b, q; ARGS("y*y*y*y*", &r, &g, &b, &q);
    uint8_t *d = NULL; long long rc = -1; PyObject *o = r.len <= PY_SSIZE_T_MAX / 4 ? fresh((size_t)r.len * 4, &d) : NULL;
    if (o) { FREE rc = bp_merge(r.buf, (size_t)r.len, g.buf, (size_t)g.len, b.buf, (size_t)b.len, q.buf, (size_t)q.len, d, (size_t)r.len * 4); BACK }
    PyBuffer_Release(&r); PyBuffer_Release(&g); PyBuffer_Release(&b); PyBuffer_Release(&q);
    if (!o) { if (PyErr_Occurred()) return NULL; Py_RETURN_NONE; }
    return made(o, rc);
}
F(paste) { /* pixels (changed), w, x, y, source, w, x, y, mask, w, x, y, box w, box h, bytes per pixel, mode, ink */
    Py_buffer d, s, m; Py_ssize_t dw, dx, dy, sw, sx, sy, mw, mx, my, w, h; int px, mode; unsigned ink;
    ARGS("w*nnny*nnny*nnnnniiI", &d, &dw, &dx, &dy, &s, &sw, &sx, &sy, &m, &mw, &mx, &my, &w, &h, &px, &mode, &ink);
    long long rc = -1;
    if (dx >= 0 && dy >= 0 && sx >= 0 && sy >= 0 && mx >= 0 && my >= 0 && w >= 0 && h >= 0) {
        const Py_ssize_t most = 1 << 30;
        if (mode == 0 && px > 0 && px <= 4 && dw < most && sw < most && dy < most && sy < most && h < most && dx <= dw && w <= dw - dx && sx <= sw && w <= sw - sx && (dy + h) * dw <= d.len / px && (sy + h) * sw <= s.len / px) {
            /* A plain copy: the C library picks the quickest way for this processor. A picture may be pasted into itself, so rows that move down go last one first. */
            FREE for (Py_ssize_t i = 0; i < h; i++) { const Py_ssize_t y = dy > sy ? h - 1 - i : i; memmove((uint8_t *)d.buf + ((dy + y) * dw + dx) * px, (const uint8_t *)s.buf + ((sy + y) * sw + sx) * px, (size_t)(w * px)); } BACK
            rc = 1;
        } else if (h && w && px > 0 && px <= 4 && (d.buf == s.buf || d.buf == m.buf)) {
            /* A picture pasted into itself or through itself. Pillow reads what it has just written, so do the same: a row at a time, or a pixel at a time where a row moves to the right within itself. */
            const int from = d.buf == s.buf, through = d.buf == m.buf, mp = mode == 2 || mode == 4 ? 4 : 1;
            const Py_ssize_t step = (from && sy == dy && sx < dx) || (through && my == dy && mx < dx) ? 1 : w; const size_t row = (size_t)w * 4; uint8_t *t = PyMem_Malloc(row * 2);
            if (!t) { PyBuffer_Release(&d); PyBuffer_Release(&s); PyBuffer_Release(&m); return PyErr_NoMemory(); }
            const int fits = dy < most && sy < most && my < most && h < most && dw < most && sw < most && mw < most && dx <= dw && w <= dw - dx && (dy + h) * dw <= d.len / px
                && (!from || (sx <= sw && w <= sw - sx && (sy + h) * sw <= s.len / px)) && (!through || (mx <= mw && w <= mw - mx && (my + h) * mw <= m.len / mp));
            FREE rc = fits ? 1 : -1;
            for (Py_ssize_t i = 0; rc > 0 && i < h; i++) for (Py_ssize_t x = 0, y = from && dy > sy ? h - 1 - i : i; rc > 0 && x < w; x += step) {
                if (from) memcpy(t, (const uint8_t *)s.buf + ((sy + y) * sw + sx + x) * px, (size_t)(step * px));
                if (through) memcpy(t + row, (const uint8_t *)m.buf + ((my + y) * mw + mx + x) * mp, (size_t)(step * mp));
                rc = bp_paste(d.buf, (size_t)d.len, dw, dx + x, dy + y, from ? t : s.buf, from ? (size_t)(step * px) : (size_t)s.len, from ? step : sw, from ? 0 : sx + x, from ? 0 : sy + y,
                    through ? t + row : m.buf, through ? (size_t)(step * mp) : (size_t)m.len, through ? step : mw, through ? 0 : mx + x, through ? 0 : my + y, step, 1, px, mode, ink);
            } BACK
            PyMem_Free(t);
        } else { FREE rc = bp_paste(d.buf, (size_t)d.len, dw, dx, dy, s.buf, (size_t)s.len, sw, sx, sy, m.buf, (size_t)m.len, mw, mx, my, w, h, px, mode, ink); BACK }
    }
    PyBuffer_Release(&d); PyBuffer_Release(&s); PyBuffer_Release(&m);
    return rc ? PyBool_FromLong(rc > 0) : stopped();
}
F(crop) { /* pixels, w, h, x, y, box w, box h, bytes per pixel, what lies outside -> pixels */
    Py_buffer b; Py_ssize_t w, h, x, y, cw, ch; int px; unsigned out; ARGS("y*nnnnnniI", &b, &w, &h, &x, &y, &cw, &ch, &px, &out);
    uint8_t *d = NULL; PyObject *o = NULL; const Py_ssize_t most = 1 << 30;
    if (px > 0 && px <= 4 && w > 0 && h >= 0 && w < most && h < most && cw >= 0 && ch >= 0 && cw < most && ch < most && x > -most && y > -most && x < most && y < most && h <= b.len / w / px
        && (o = fresh((size_t)cw * ch * px, &d))) {
        const Py_ssize_t x0 = x < 0 ? (-x < cw ? -x : cw) : 0, x1 = x + cw > w ? (w - x > x0 ? w - x : x0) : cw; /* the part of a row that the picture covers */
        FREE for (Py_ssize_t i = 0; i < ch; i++) {
            uint8_t *r = d + i * cw * px; const int in = y + i >= 0 && y + i < h && x1 > x0; const Py_ssize_t l = in ? x0 : cw, q = in ? x1 : cw;
            if (px == 4) { for (Py_ssize_t k = 0; k < l; k++) memcpy(r + k * 4, &out, 4); for (Py_ssize_t k = q; k < cw; k++) memcpy(r + k * 4, &out, 4); }
            else { memset(r, 0, (size_t)(l * px)); memset(r + q * px, 0, (size_t)((cw - q) * px)); }
            if (in) memcpy(r + x0 * px, (const uint8_t *)b.buf + ((y + i) * w + x + x0) * px, (size_t)((x1 - x0) * px));
        } BACK
    }
    PyBuffer_Release(&b);
    if (!o) { if (PyErr_Occurred()) return NULL; Py_RETURN_NONE; }
    return o;
}
F(pair) { /* a, b, how (-1: b over a, both RGBA), amount, set every fourth byte to 255 -> pixels */
    Py_buffer x, y; int how, solid = 0; float t; ARGS("y*y*if|p", &x, &y, &how, &t, &solid);
    uint8_t *d = NULL; long long rc = -1; PyObject *o = fresh((size_t)x.len, &d);
    if (o) { FREE rc = how < 0 ? bp_over(x.buf, (size_t)x.len, y.buf, (size_t)y.len, d, (size_t)x.len) : bp_pair(x.buf, (size_t)x.len, y.buf, (size_t)y.len, d, (size_t)x.len, how, t, solid != 0); BACK }
    PyBuffer_Release(&x); PyBuffer_Release(&y);
    return o ? made(o, rc) : NULL;
}
F(rarer) { /* a, b, how, scale, more, set every fourth byte to 255 -> pixels; see bp_rarer */
    Py_buffer x, y; int how, solid; float scale, more; ARGS("y*y*iffp", &x, &y, &how, &scale, &more, &solid);
    uint8_t *d = NULL; long long rc = -1; PyObject *o = fresh((size_t)x.len, &d);
    if (o) { FREE rc = bp_rarer(x.buf, (size_t)x.len, y.buf, (size_t)y.len, d, (size_t)x.len, how, scale, more, solid != 0); BACK }
    PyBuffer_Release(&x); PyBuffer_Release(&y);
    return o ? made(o, rc) : NULL;
}
F(sharper) { /* pixels, the same blurred (changed), percent, least difference -> whether it worked */
    Py_buffer s, d; int percent, least; ARGS("y*w*ii", &s, &d, &percent, &least);
    long long rc; FREE rc = bp_sharper(s.buf, (size_t)s.len, d.buf, (size_t)d.len, percent, least); BACK
    PyBuffer_Release(&s); PyBuffer_Release(&d);
    return rc ? PyBool_FromLong(rc > 0) : stopped();
}
F(table) { /* colors of three bytes, alphas or None -> 256 colors of four bytes; black and solid where there are none */
    Py_buffer p, t = {0}; PyObject *alphas; ARGS("y*O", &p, &alphas);
    if (alphas != Py_None && PyObject_GetBuffer(alphas, &t, PyBUF_SIMPLE)) { PyBuffer_Release(&p); return NULL; }
    PyObject *o = PyBytes_FromStringAndSize(NULL, 1024);
    if (o) {
        uint8_t *d = (uint8_t *)PyBytes_AsString(o); const uint8_t *c = p.buf, *a = t.buf;
        for (Py_ssize_t i = 0; i < 256; i++) { for (int k = 0; k < 3; k++) d[i * 4 + k] = i * 3 + k < p.len ? c[i * 3 + k] : 0; d[i * 4 + 3] = i < t.len ? a[i] : 255; }
    }
    PyBuffer_Release(&p); PyBuffer_Release(&t);
    return o;
}
F(mask) { /* a, b, mask, bytes per pixel -> a where the mask is 255, b where it is 0 */
    Py_buffer x, y, m; int px; ARGS("y*y*y*i", &x, &y, &m, &px);
    uint8_t *d = NULL; long long rc = -1; PyObject *o = px > 0 ? fresh((size_t)x.len, &d) : NULL;
    if (o) { FREE rc = bp_mask(x.buf, (size_t)x.len, y.buf, (size_t)y.len, m.buf, (size_t)m.len, d, (size_t)x.len, px); BACK }
    PyBuffer_Release(&x); PyBuffer_Release(&y); PyBuffer_Release(&m);
    if (!o) { if (PyErr_Occurred()) return NULL; Py_RETURN_NONE; }
    return made(o, rc);
}
F(blur) { /* pixels, w, h, bytes per pixel, x radius, y radius, passes, Gaussian, whether narrow Gaussian blurs may be a little off -> pixels */
    Py_buffer b; Py_ssize_t w, h; int px, n, gauss, quick = 0; float rx, ry; ARGS("y*nniffip|p", &b, &w, &h, &px, &rx, &ry, &n, &gauss, &quick);
    uint8_t *d = NULL; long long rc = -9; PyObject *o = fresh((size_t)b.len, &d);
    if (o) { FREE 
        uint8_t *work = aligned_alloc(4096, 28 * 4096); /* rows for the quick narrow blur, placed so that reads and writes don't fall on the same spot of a page */
        if (work) rc = bp_blur(b.buf, (size_t)b.len, d, (size_t)b.len, d, 0, w, h, px, rx, ry, n, gauss != 0, work, quick ? 26 * 4096 : 0, work + 26 * 4096 + 1536, 4608, 0);
        free(work);
        if (rc == -7) { uint8_t *m = malloc((size_t)b.len); if (m) roomy(m, (size_t)b.len); rc = m ? bp_blur(b.buf, (size_t)b.len, d, (size_t)b.len, m, (size_t)b.len, w, h, px, rx, ry, n, gauss != 0, d, 0, d, 0, 0) : -9; free(m); }
        BACK }
    PyBuffer_Release(&b);
    return o ? made(o, rc) : NULL;
}
F(kernel) { /* pixels, w, h, bytes per pixel, weights as f32, scale, offset, whether the fourth byte is always 255 -> pixels */
    Py_buffer b, k; Py_ssize_t w, h; int px, solid = 0; float scale, offset; ARGS("y*nniy*ff|p", &b, &w, &h, &px, &k, &scale, &offset, &solid);
    uint8_t *d = NULL; long long rc = -1; PyObject *o = fresh((size_t)b.len, &d);
    if (o && (k.len == 36 || k.len == 100)) { FREE uint8_t *work = aligned_alloc(4096, 15 * 4096); if (work) rc = bp_kernel(b.buf, (size_t)b.len, d, (size_t)b.len, w, h, px, k.buf, (size_t)k.len / 4, scale, offset, solid != 0, work, 15 * 4096, 0); free(work); BACK }
    PyBuffer_Release(&b); PyBuffer_Release(&k);
    return o ? made(o, rc) : NULL;
}
F(palette) { /* four-byte pixels, most colors, with alpha -> (palette numbers, palette of four bytes a color) */
    Py_buffer b; unsigned most; int alpha; ARGS("y*Ip", &b, &most, &alpha);
    uint8_t *d = NULL, pal[1024] = {0}; long long rc = -1; PyObject *o = fresh((size_t)b.len / 4, &d);
    if (o) { FREE rc = bp_palette(b.buf, (size_t)b.len, d, (size_t)b.len / 4, pal, 1024, most, alpha != 0); BACK }
    PyBuffer_Release(&b);
    if (rc > 0) {
        /* no "#" formats: built against 3.13's headers, those fail on 3.11 and 3.12 */
        PyObject *b = PyBytes_FromStringAndSize((const char *)pal, (Py_ssize_t)(rc - 1) * 4);
        if (!b) { Py_DECREF(o); return NULL; }
        return Py_BuildValue("(NN)", o, b);
    }
    return o ? made(o, rc) : NULL;
}
F(gif_data) { /* palette numbers, bits -> one frame's compressed pixels */
    Py_buffer b; unsigned bits; ARGS("y*I", &b, &bits);
    struct call c = {0}; long long rc;
    LEAVE rc = bp_gif_data(CTX, b.buf, (size_t)b.len, bits); ENTER
    PyBuffer_Release(&b); return results(&c, rc);
}
/* ---- a font's letters, kept once drawn ---- */

struct letter { int32_t advance, w, h, left, top; size_t at; };
struct shelf {
    uint64_t *keys; int32_t *values; size_t room, used;     /* code point + 1, or two of them, to a letter's number or a pair's kerning */
    struct letter *letters; size_t count, most;
    uint8_t *px; size_t px_used, px_room;
};
static void shelf_free(PyObject *o) {
    struct shelf *s = PyCapsule_GetPointer(o, "letters");
    if (s) { free(s->keys); free(s->values); free(s->letters); free(s->px); free(s); }
}
F(shelf) { /* -> an empty one */
    struct shelf *s = calloc(1, sizeof *s);
    if (s) { s->room = 512; s->keys = calloc(s->room, sizeof *s->keys); s->values = calloc(s->room, sizeof *s->values); }
    if (!s || !s->keys || !s->values) { if (s) { free(s->keys); free(s->values); free(s); } return PyErr_NoMemory(); }
    PyObject *o = PyCapsule_New(s, "letters", shelf_free);
    if (!o) { free(s->keys); free(s->values); free(s); }
    return o;
}
static uint64_t pair_key(uint32_t a, uint32_t b) { return (uint64_t)(a + 1) << 32 | (b + 1); }
/* Where `key` is, or the empty place where it would go. */
static size_t look(const struct shelf *s, uint64_t key) {
    size_t i = (size_t)((key * 0x9E3779B97F4A7C15ull) >> 40) & (s->room - 1);
    while (s->keys[i] && s->keys[i] != key) i = (i + 1) & (s->room - 1);
    return i;
}
static int keep(struct shelf *s, uint64_t key, int32_t value) {
    if (s->used * 2 >= s->room) {
        struct shelf t = *s;
        t.room = s->room * 2; t.keys = calloc(t.room, sizeof *t.keys); t.values = calloc(t.room, sizeof *t.values);
        if (!t.keys || !t.values) { free(t.keys); free(t.values); return 0; }
        for (size_t i = 0; i < s->room; i++) if (s->keys[i]) { size_t j = look(&t, s->keys[i]); t.keys[j] = s->keys[i]; t.values[j] = s->values[i]; }
        free(s->keys); free(s->values); *s = t;
    }
    size_t i = look(s, key);
    if (!s->keys[i]) { s->keys[i] = key; s->used++; }
    s->values[i] = value;
    return 1;
}
F(shelf_add) { /* shelf, text, what glyphs() gave for it (seven numbers a letter after the first four; pixels), pixels per unit */
    PyObject *o, *text; Py_buffer w, p; double scale; ARGS("OUy*y*d", &o, &text, &w, &p, &scale);
    struct shelf *s = PyCapsule_GetPointer(o, "letters");
    const Py_ssize_t n = PyUnicode_GetLength(text); int ok = s != NULL;
    if (ok && (w.len != (n * 7 + 4) * 4)) { PyErr_SetString(PyExc_ValueError, "wrong number of letters"); ok = 0; }
    size_t at = 0; uint32_t was = 0;
    for (Py_ssize_t i = 0; ok && i < n; i++) {
        int32_t v[7]; memcpy(v, (const char *)w.buf + (4 + i * 7) * 4, sizeof v); /* glyph, advance, kerning, w, h, left, top */
        const uint32_t ch = PyUnicode_ReadChar(text, i); const size_t size = (size_t)(uint32_t)v[3] * (uint32_t)v[4];
        if (size > (size_t)p.len || at > (size_t)p.len - size) { PyErr_SetString(PyExc_ValueError, "letters without pixels"); ok = 0; break; }
        if (!s->keys[look(s, ch + 1)]) {
            if (s->count == s->most) { void *q = realloc(s->letters, (s->most * 2 + 64) * sizeof *s->letters); if (!q) { ok = 0; break; } s->letters = q; s->most = s->most * 2 + 64; }
            if (s->px_used + size > s->px_room) { const size_t r = (s->px_used + size) * 2; void *q = realloc(s->px, r); if (!q) { ok = 0; break; } s->px = q; s->px_room = r; }
            s->letters[s->count] = (struct letter){(int32_t)(v[1] * scale * 64 + 0.5), v[3], v[4], v[5], v[6], s->px_used};
            if (size) memcpy(s->px + s->px_used, (const uint8_t *)p.buf + at, size);
            if (!keep(s, ch + 1, (int32_t)s->count)) { ok = 0; break; }
            s->px_used += size; s->count++;
        }
        at += size;
        if (i && !keep(s, pair_key(was, ch), (int32_t)rint(v[2] * scale * 64))) ok = 0;
        was = ch;
    }
    PyBuffer_Release(&w); PyBuffer_Release(&p);
    if (!ok) return PyErr_Occurred() ? NULL : PyErr_NoMemory();
    Py_RETURN_NONE;
}
#define WHOLE(v) (((v) + 32) >> 6) /* 1/64 pixels to whole pixels, FreeType's way */
F(letters) { /* shelf, text, place by whole pixels, with kerning, where the pen starts in 1/64, room around, draw
                -> pen's end, left, right, bottom, top, mask; None when a letter or pair is new */
    PyObject *o, *text; int whole, kern, draw; long long start; int r; ARGS("OUppLip", &o, &text, &whole, &kern, &start, &r, &draw);
    struct shelf *s = PyCapsule_GetPointer(o, "letters");
    if (!s) return NULL;
    const Py_ssize_t n = PyUnicode_GetLength(text);
    struct spot { int32_t letter; long long at; } few[128], *spots = n <= 128 ? few : malloc((size_t)n * sizeof *spots);
    if (!spots) return PyErr_NoMemory();
    long long pen = start, x0 = 0, x1, y0 = 0, y1 = 0; uint32_t was = 0;
    for (Py_ssize_t i = 0; i < n; i++) {
        const uint32_t ch = PyUnicode_ReadChar(text, i); const size_t k = look(s, ch + 1);
        size_t q = 0;
        if (!s->keys[k] || (i && !s->keys[q = look(s, pair_key(was, ch))])) { if (spots != few) free(spots); Py_RETURN_NONE; }
        if (i && kern) pen += whole ? WHOLE((long long)s->values[q]) * 64 : s->values[q];
        spots[i] = (struct spot){s->values[k], pen};
        const long long a = s->letters[s->values[k]].advance;
        pen += whole ? WHOLE(a) * 64 : a;
        was = ch;
    }
    x1 = WHOLE(pen) > 0 ? WHOLE(pen) : 0;
    for (Py_ssize_t i = 0; i < n; i++) {
        const struct letter *l = &s->letters[spots[i].letter];
        if (!l->w) continue;
        const long long x = WHOLE(spots[i].at) + l->left;
        if (x < x0) x0 = x;
        if (x + l->w > x1) x1 = x + l->w;
        if (l->top > y1) y1 = l->top;
        if (l->top - l->h < y0) y0 = l->top - l->h;
    }
    PyObject *mask = NULL; long long rc = 1;
    if (draw && r >= 0) {
        const long long w = x1 - x0 + 2 * r, h = y1 - y0 + 2 * r; uint8_t *d = NULL;
        if (w < 1000000 && h < 1000000 && (mask = fresh((size_t)(w * h), &d))) {
            memset(d, 0, (size_t)(w * h));
            for (Py_ssize_t i = 0; rc > 0 && i < n; i++) {
                const struct letter *l = &s->letters[spots[i].letter];
                if (l->w) rc = bp_paste(d, (size_t)(w * h), (size_t)w, (size_t)(WHOLE(spots[i].at) + l->left - x0 + r), (size_t)(y1 - l->top + r), s->px + l->at, (size_t)l->w * l->h, l->w, 0, 0,
                                        NULL, 0, 0, 0, 0, l->w, l->h, 1, 7, 0);
            }
        }
    }
    if (spots != few) free(spots);
    if (PyErr_Occurred() || rc <= 0) { Py_XDECREF(mask); return PyErr_Occurred() ? NULL : stopped(); }
    if (!mask) { mask = Py_None; Py_INCREF(mask); }
    return Py_BuildValue("(LLLLLN)", pen, x0, x1, y0, y1, mask);
}
/* ---- single pixels: what load() returns, and lists of colors ---- */

/* What a pixel holds. One byte; one byte that is 0 or 255; two bytes; and four bytes that stand for gray and alpha, three colors, or four values. */
enum { PX_BYTE, PX_BIT, PX_WORD, PX_LA, PX_THREE, PX_FOUR };
/* `kind` views a byte that the image keeps too, since putalpha() turns RGB into RGBA in place. A view keeps its bytes where they are. */
struct access { PyObject_HEAD PyObject *im; Py_buffer px, kind; Py_ssize_t w, h; unsigned long copies; };
static PyObject *small[256]; /* the numbers that a pixel can hold */
static PyObject *access_type;

static PyObject *color_out(int a, int b, int c, int d, Py_ssize_t n) { /* quicker than Py_BuildValue, which reads a format */
    return n == 3 ? PyTuple_Pack(3, small[a], small[b], small[c]) : n == 4 ? PyTuple_Pack(4, small[a], small[b], small[c], small[d]) : PyTuple_Pack(2, small[a], small[b]);
}
static PyObject *pixel_out(const uint8_t *p, int kind) {
    switch (kind) {
        case PX_THREE: return color_out(p[0], p[1], p[2], 0, 3);
        case PX_FOUR: return color_out(p[0], p[1], p[2], p[3], 4);
        case PX_LA: return color_out(p[0], p[3], 0, 0, 2);
        case PX_WORD: return PyLong_FromLong(p[0] | p[1] << 8);
        default: return Py_NewRef(small[p[0]]);
    }
}
static int whole(PyObject *o, long *v) { /* a plain whole number? */
    if (!PyLong_CheckExact(o) && !PyLong_Check(o)) return 0;
    *v = PyLong_AsLong(o);
    if (*v == -1 && PyErr_Occurred()) { PyErr_Clear(); return 0; }
    return 1;
}
static uint8_t clip8(long v) { return v < 0 ? 0 : v > 255 ? 255 : (uint8_t)v; }
/* Writes one color. 0 when it isn't one of the usual kinds, which Python then sorts out. */
static int pixel_in(uint8_t *p, int kind, PyObject *o) {
    long v, c[4] = {0, 0, 0, 255};
    if (PyTuple_CheckExact(o) || PyTuple_Check(o)) {
        const Py_ssize_t n = PyTuple_Size(o);
        if ((kind != PX_THREE && kind != PX_FOUR) || (n != 3 && n != 4)) return 0;
        for (Py_ssize_t i = 0; i < n; i++) if (!whole(PyTuple_GetItem(o, i), &c[i])) return 0;
        p[0] = clip8(c[0]); p[1] = clip8(c[1]); p[2] = clip8(c[2]); p[3] = kind == PX_FOUR ? clip8(c[3]) : 255;
        return 1;
    }
    if (kind > PX_WORD || !whole(o, &v)) return 0;
    if (kind == PX_WORD) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
    else p[0] = kind == PX_BIT ? (v ? 255 : 0) : clip8(v);
    return 1;
}
static const int pixel_bytes[] = {1, 1, 2, 4, 4, 4};

static int place_of(PyObject *o, Py_ssize_t *v) {
    if (PyLong_CheckExact(o) || PyLong_Check(o)) *v = PyLong_AsSsize_t(o);
    else {
        PyObject *n = PyNumber_Long(o);
        if (!n) return 0;
        *v = PyLong_AsSsize_t(n); Py_DECREF(n);
    }
    if (*v == -1 && PyErr_Occurred()) {
        if (PyErr_ExceptionMatches(PyExc_OverflowError)) { PyErr_Clear(); PyErr_SetString(PyExc_IndexError, "image index out of range"); }
        return 0;
    }
    return 1;
}
/* Goes over to the image's own pixels, once it has them, from those that it borrowed from its file. Those of a program's array stay. */
static int keep_up(struct access *a) {
    if (!a->im || a->copies == copies) return 1;
    a->copies = copies;
    PyObject *lent = PyObject_GetAttrString(a->im, "_lent"); const int ours = lent ? PyObject_IsTrue(lent) : -1; Py_XDECREF(lent);
    if (ours <= 0) return ours + 1;
    PyObject *now = PyObject_GetAttrString(a->im, "_pixels"); Py_buffer b;
    if (!now || PyObject_GetBuffer(now, &b, PyBUF_SIMPLE) < 0) { Py_XDECREF(now); return 0; }
    Py_DECREF(now);
    /* An image that has become another one in the meantime is no longer the one that was asked about. */
    if (b.readonly || b.len != a->px.len) { PyBuffer_Release(&b); return 1; }
    PyBuffer_Release(&a->px); a->px = b;
    return 1;
}
static uint8_t *pixel_at(struct access *a, PyObject *key, int *kind) {
    Py_ssize_t x, y; int ok;
    if (a->px.readonly && !keep_up(a)) return NULL;
    if ((PyTuple_CheckExact(key) || PyTuple_Check(key)) && PyTuple_Size(key) == 2) ok = place_of(PyTuple_GetItem(key, 0), &x) && place_of(PyTuple_GetItem(key, 1), &y);
    else {
        if (!PySequence_Check(key) || PySequence_Size(key) != 2) { if (!PyErr_Occurred()) PyErr_SetString(PyExc_TypeError, "a pixel's place has to be a pair of numbers"); return NULL; }
        PyObject *p = PySequence_GetItem(key, 0), *q = PySequence_GetItem(key, 1);
        ok = p && q && place_of(p, &x) && place_of(q, &y);
        Py_XDECREF(p); Py_XDECREF(q);
    }
    if (!ok) return NULL;
    if (x < 0) x += a->w;
    if (y < 0) y += a->h;
    *kind = *(const uint8_t *)a->kind.buf;
    if (x < 0 || y < 0 || x >= a->w || y >= a->h || *kind > PX_FOUR || (size_t)a->px.len < ((size_t)y * a->w + x + 1) * pixel_bytes[*kind]) { PyErr_SetString(PyExc_IndexError, "image index out of range"); return NULL; }
    return (uint8_t *)a->px.buf + ((size_t)y * a->w + x) * pixel_bytes[*kind];
}
static PyObject *access_get(PyObject *self, PyObject *key) {
    int kind; const uint8_t *p = pixel_at((struct access *)self, key, &kind);
    return p ? pixel_out(p, kind) : NULL;
}
static int access_set(PyObject *self, PyObject *key, PyObject *value) {
    struct access *a = (struct access *)self; int kind;
    if (!value) { PyErr_SetString(PyExc_TypeError, "pixels can't be deleted"); return -1; }
    if (a->px.readonly) {
        if (!keep_up(a)) return -1;
        PyObject *r = a->px.readonly ? PyObject_CallMethod(a->im, "_mine", NULL) : NULL;
        if (a->px.readonly && !r) return -1;
        Py_XDECREF(r);
        if (a->px.readonly && !keep_up(a)) return -1;
        if (a->px.readonly) { PyErr_SetString(PyExc_ValueError, "image is readonly"); return -1; } /* a program's own array */
    }
    uint8_t *p = pixel_at(a, key, &kind);
    if (!p) return -1;
    if (pixel_in(p, kind, value)) return 0;
    PyObject *r = PyObject_CallMethod(a->im, "_put", "OO", key, value);
    Py_XDECREF(r);
    return r ? 0 : -1;
}
static PyObject *access_getpixel(PyObject *self, PyObject *key) { return access_get(self, key); }
static PyObject *access_putpixel(PyObject *self, PyObject *a) {
    PyObject *key, *value; ARGS("OO", &key, &value);
    if (access_set(self, key, value) < 0) return NULL;
    Py_RETURN_NONE;
}
static PyObject *access_size(PyObject *self, void *no) { (void)no; return Py_BuildValue("(nn)", ((struct access *)self)->w, ((struct access *)self)->h); }
static void access_free(PyObject *self) {
    PyTypeObject *t = Py_TYPE(self); struct access *o = (struct access *)self;
    PyBuffer_Release(&o->px); PyBuffer_Release(&o->kind); Py_XDECREF(o->im);
    ((freefunc)PyType_GetSlot(t, Py_tp_free))(self); Py_DECREF(t);
}
static PyMethodDef access_methods[] = {{"getpixel", access_getpixel, METH_O, NULL}, {"putpixel", access_putpixel, METH_VARARGS, NULL}, {NULL, NULL, 0, NULL}};
static PyGetSetDef access_fields[] = {{"size", access_size, NULL, NULL, NULL}, {NULL, NULL, NULL, NULL, NULL}};
static PyType_Slot access_slots[] = {{Py_tp_dealloc, access_free}, {Py_mp_subscript, access_get}, {Py_mp_ass_subscript, access_set}, {Py_tp_methods, access_methods}, {Py_tp_getset, access_fields}, {0, NULL}};
static PyType_Spec access_spec = {"bloodpill._native.PixelAccess", sizeof(struct access), 0, Py_TPFLAGS_DEFAULT | Py_TPFLAGS_DISALLOW_INSTANTIATION, access_slots};

F(pixel_access) { /* image, its pixels, w, h, kind -> what load() returns */
    PyObject *im, *buf, *kind; Py_ssize_t w, h; ARGS("OOnnO", &im, &buf, &w, &h, &kind);
    if (!PyByteArray_Check(kind)) { PyErr_SetString(PyExc_TypeError, "not an image's pixels"); return NULL; }
    PyTypeObject *t = (PyTypeObject *)access_type;
    struct access *o = (struct access *)((allocfunc)PyType_GetSlot(t, Py_tp_alloc))(t, 0);
    if (!o) return NULL;
    o->im = Py_NewRef(im); o->w = w; o->h = h; o->copies = copies; /* the rest is zeros so far, which PyBuffer_Release takes for nothing */
    if (PyObject_GetBuffer(buf, &o->px, PyBUF_SIMPLE) < 0 || PyObject_GetBuffer(kind, &o->kind, PyBUF_SIMPLE) < 0 || o->kind.len != 1) {
        if (!PyErr_Occurred()) PyErr_SetString(PyExc_TypeError, "not an image's pixels");
        Py_DECREF(o); return NULL;
    }
    return (PyObject *)o;
}
F(set_alpha) { /* pixels, a byte for each or for all -> nothing; in place */
    Py_buffer b, t; ARGS("w*y*", &b, &t);
    long long rc; FREE rc = b.len ? bp_alpha(b.buf, (size_t)b.len, t.buf, (size_t)t.len) : 1; BACK
    PyBuffer_Release(&b); PyBuffer_Release(&t);
    if (rc <= 0) { PyErr_SetString(PyExc_ValueError, "images do not match"); return NULL; }
    Py_RETURN_NONE;
}
F(pixel) { /* pixels, (w, h), kind, place -> one of them */
    Py_buffer b; Py_ssize_t w, h; int kind; PyObject *key; ARGS("y*(nn)iO", &b, &w, &h, &kind, &key);
    struct access at = {.px = b, .kind = {.buf = &(uint8_t){(uint8_t)kind}}, .w = w, .h = h};
    const uint8_t *p = pixel_at(&at, key, &kind); PyObject *o = p ? pixel_out(p, kind) : NULL;
    PyBuffer_Release(&b);
    return o;
}
F(tuples) { /* pixels, kind -> a list with every pixel */
    Py_buffer b; int kind; ARGS("y*i", &b, &kind);
    if (kind < PX_BYTE || kind > PX_FOUR) { PyBuffer_Release(&b); PyErr_SetString(PyExc_ValueError, "no such kind"); return NULL; }
    const Py_ssize_t n = b.len / pixel_bytes[kind]; const uint8_t *p = b.buf;
    PyObject *l = PyList_New(n), *was = NULL; uint32_t last = 0;
    for (Py_ssize_t i = 0; l && i < n; i++, p += pixel_bytes[kind]) {
        PyObject *o; uint32_t v = 0;
        if (kind >= PX_LA) memcpy(&v, p, 4);
        if (kind >= PX_LA && was && v == last) o = Py_NewRef(was); /* neighbors of one color share a tuple, which nothing can change */
        else { o = pixel_out(p, kind); was = o; last = v; }
        if (!o) { Py_DECREF(l); l = NULL; break; }
        PyList_SetItem(l, i, o);
    }
    PyBuffer_Release(&b);
    return l;
}
F(put_tuples) { /* pixels, kind, colors in a list or tuple -> how many it wrote before one that Python has to look at */
    Py_buffer b; int kind; PyObject *l; ARGS("w*iO", &b, &kind, &l);
    Py_ssize_t i = 0; const int list = PyList_Check(l);
    if (kind >= PX_BYTE && kind <= PX_FOUR && (list || PyTuple_Check(l))) {
        uint8_t *p = b.buf; const Py_ssize_t room = b.len / pixel_bytes[kind];
        for (; i < room && i < (list ? PyList_Size(l) : PyTuple_Size(l)); i++, p += pixel_bytes[kind]) if (!pixel_in(p, kind, list ? PyList_GetItem(l, i) : PyTuple_GetItem(l, i))) break;
    }
    PyBuffer_Release(&b);
    return PyLong_FromSsize_t(i);
}
F(colors) { /* pixels of four bytes, most colors, seed -> 32-bit words in pairs: a color, how often; None when there are more */
    Py_buffer b; unsigned long long most, seed; ARGS("y*KK", &b, &most, &seed);
    struct call c = {0}; long long rc;
    LEAVE rc = bp_colors(CTX, b.buf, (size_t)b.len, most, seed); ENTER
    PyBuffer_Release(&b); return results(&c, rc);
}
F(turn) { /* pixels, w, h, bytes per pixel, how -> pixels */
    Py_buffer b; Py_ssize_t w, h; int px, how; ARGS("y*nnii", &b, &w, &h, &px, &how);
    uint8_t *d = NULL; long long rc = -1; PyObject *o = fresh((size_t)b.len, &d);
    if (o) { FREE rc = bp_turn(b.buf, (size_t)b.len, d, (size_t)b.len, w, h, px, how); BACK }
    PyBuffer_Release(&b);
    return o ? made(o, rc) : NULL;
}
F(affine) { /* pixels, w, h, new w, new h, bytes per pixel, six numbers, filter, ink outside, whether the fourth byte is always 255 -> pixels */
    Py_buffer b; int w, h, dw, dh, px, filter, solid = 0; double m[6]; unsigned ink;
    ARGS("y*iiiii(dddddd)iI|p", &b, &w, &h, &dw, &dh, &px, m, m + 1, m + 2, m + 3, m + 4, m + 5, &filter, &ink, &solid);
    uint8_t *d = NULL; long long rc = -1; PyObject *o = NULL;
    if (dw > 0 && dh > 0 && px > 0 && px <= 4) o = fresh((size_t)dw * dh * px, &d);
    if (o) { FREE rc = bp_affine(b.buf, (size_t)b.len, w, h, d, (size_t)dw * dh * px, dw, dh, px, m, 6, filter, ink, solid != 0); BACK }
    PyBuffer_Release(&b);
    if (!o) { if (PyErr_Occurred()) return NULL; Py_RETURN_NONE; }
    return made(o, rc);
}
F(extrema) { /* pixels, bytes per pixel, which of the bytes as bits -> (smallest, largest), or one such pair for each byte */
    Py_buffer b; int px, which; ARGS("y*ii", &b, &px, &which);
    uint32_t o[8] = {255, 255, 255, 255, 0, 0, 0, 0}; long long rc = 1;
    if (b.len) { FREE rc = bp_extrema(b.buf, (size_t)b.len, (size_t)px, o, 8); BACK }
    PyBuffer_Release(&b);
    if (rc == 0) return stopped();
    if (rc < 0) Py_RETURN_NONE;
    PyObject *p[4]; Py_ssize_t n = 0;
    for (int i = 0; i < 4; i++) if (which >> i & 1) p[n++] = PyTuple_Pack(2, small[o[i] & 255], small[o[i + 4] & 255]);
    PyObject *out = n == 1 ? p[0] : PyTuple_New(n); int ok = out != NULL;
    for (Py_ssize_t i = 0; i < n; i++) if (!p[i]) ok = 0;
    if (n == 1) return out;
    for (Py_ssize_t i = 0; i < n; i++) { if (ok) PyTuple_SetItem(out, i, p[i]); else Py_XDECREF(p[i]); }
    if (!ok) { Py_XDECREF(out); return NULL; }
    return out;
}
F(histogram) { /* pixels, bytes per pixel, mask, how many of the bytes count (all) -> counts as u32 */
    Py_buffer b, m; int px, kinds = 0; ARGS("y*iy*|i", &b, &px, &m, &kinds);
    if (!kinds) kinds = px;
    uint32_t out[1024] = {0}; long long rc = -1;
    if (px > 0 && px <= 4) { FREE rc = bp_histogram(b.buf, (size_t)b.len, px, kinds, m.buf, (size_t)m.len, out, (size_t)px * 256); BACK }
    PyBuffer_Release(&b); PyBuffer_Release(&m);
    if (rc == 0) return stopped();
    if (rc < 0) Py_RETURN_NONE;
    return PyBytes_FromStringAndSize((const char *)out, (Py_ssize_t)px * 1024);
}
F(counts) { /* as histogram(), then which of the bytes as bits -> a list with the counts of those */
    Py_buffer b, m; int px, kinds, which; ARGS("y*iy*ii", &b, &px, &m, &kinds, &which);
    uint32_t out[1024] = {0}; long long rc = -1;
    if (px > 0 && px <= 4) { FREE rc = bp_histogram(b.buf, (size_t)b.len, px, kinds, m.buf, (size_t)m.len, out, (size_t)px * 256); BACK }
    PyBuffer_Release(&b); PyBuffer_Release(&m);
    if (rc <= 0) { if (rc < 0) PyErr_SetString(PyExc_ValueError, "images do not match"); else stopped(); return NULL; }
    Py_ssize_t n = 0; for (int k = 0; k < px; k++) n += which >> k & 1;
    PyObject *l = PyList_New(n * 256); n = 0;
    for (int k = 0; l && k < px; k++) if (which >> k & 1) for (int i = 0; l && i < 256; i++) {
        const uint32_t c = out[k * 256 + i]; PyObject *v = c < 256 ? Py_NewRef(small[c]) : PyLong_FromUnsignedLong(c);
        if (!v) { Py_DECREF(l); l = NULL; } else PyList_SetItem(l, n++, v);
    }
    return l;
}
/* What Pillow hands out about an image's memory: the start of Arrow's C data interface, which is the same everywhere. */
struct arrow { int64_t length, null_count, offset, n_buffers, n_children; const void **buffers; struct arrow **children; struct arrow *dictionary; void (*release)(struct arrow *); void *own; };
/* Bytes that belong to an image of Pillow's, which stays alive as long as they are in use. Nobody may change them. */
struct borrowed { PyObject_HEAD PyObject *owner; const void *at; Py_ssize_t n; };
static PyObject *borrowed_type;
static int borrowed_get(PyObject *self, Py_buffer *v, int flags) { struct borrowed *b = (struct borrowed *)self; return PyBuffer_FillInfo(v, self, (void *)b->at, b->n, 1, flags); }
static void borrowed_free(PyObject *self) { PyTypeObject *t = Py_TYPE(self); Py_XDECREF(((struct borrowed *)self)->owner); ((freefunc)PyType_GetSlot(t, Py_tp_free))(self); Py_DECREF(t); }
static PyType_Slot borrowed_slots[] = {{Py_tp_dealloc, borrowed_free}, {Py_bf_getbuffer, borrowed_get}, {0, NULL}};
static PyType_Spec borrowed_spec = {"bloodpill._native.Borrowed", sizeof(struct borrowed), 0, Py_TPFLAGS_DEFAULT | Py_TPFLAGS_DISALLOW_INSTANTIATION, borrowed_slots};

F(from_arrow) { /* a capsule with one of Pillow's images, how many bytes there should be, whether every fourth is to be 255, whether the same memory will do
                   -> a copy of them, or a view of them, or None when they are laid out in another way */
    PyObject *o; Py_ssize_t n; int solid, share; ARGS("Onpp", &o, &n, &solid, &share);
    struct arrow *q = PyCapsule_IsValid(o, "arrow_array") ? PyCapsule_GetPointer(o, "arrow_array") : NULL;
    if (!q || !q->release || q->offset || q->null_count) Py_RETURN_NONE;
    Py_ssize_t each = 1; const struct arrow *v = q;
    if (q->n_children == 1) { v = q->children[0]; if (!v || q->length <= 0 || v->length % q->length || v->offset || v->null_count) Py_RETURN_NONE; }
    else if (q->n_children) Py_RETURN_NONE;
    if (v->length > 0 && n % v->length == 0) each = n / v->length;
    if (v->n_buffers != 2 || !v->buffers[1] || v->length <= 0 || each > 2 || v->length * each != n) Py_RETURN_NONE;
    if (share) {
        const uint32_t *p = v->buffers[1]; uint32_t all = 0xFF000000u;
        if (solid && ((uintptr_t)p % 4 || n % 4)) all = 0;
        else if (solid) {
            /* Nobody else has the image, so what is missing is filled in where it lies. Most often nothing is. */
            uint32_t *q = (uint32_t *)p;
            FREE if (!bp_opaque(v->buffers[1], (size_t)n)) all = 0;
            if (all != 0xFF000000u) { for (Py_ssize_t i = 0; i < n / 4; i++) q[i] |= 0xFF000000u; all = 0xFF000000u; } BACK
        }
        if (all == 0xFF000000u) {
            struct borrowed *b = PyObject_New(struct borrowed, (PyTypeObject *)borrowed_type);
            if (!b) return NULL;
            b->owner = Py_NewRef(o); b->at = p; b->n = n;
            PyObject *view = PyMemoryView_FromObject((PyObject *)b); Py_DECREF(b);
            return view;
        }
    }
    uint8_t *d = NULL; PyObject *r = fresh((size_t)n, &d);
    if (r) {
        const uint8_t *p = v->buffers[1];
        FREE
        if (!solid || n % 4 || (uintptr_t)p % 4) memcpy(d, p, (size_t)n);
        else for (Py_ssize_t i = 0; i < n / 4; i++) ((uint32_t *)d)[i] = ((const uint32_t *)p)[i] | 0xFF000000u;
        BACK
    }
    return r;
}
F(bbox) { /* pixels, w, bytes per pixel, bits that count -> box or None */
    Py_buffer b; Py_ssize_t w; int px; unsigned mask; ARGS("y*niI", &b, &w, &px, &mask);
    uint32_t o[4]; long long rc;
    FREE rc = bp_bbox(b.buf, (size_t)b.len, w, px, mask, o, 4); BACK
    PyBuffer_Release(&b);
    if (rc == 0) return stopped();
    if (rc != 1) Py_RETURN_NONE;
    return Py_BuildValue("(IIII)", o[0], o[1], o[2], o[3]);
}
F(cpu_ok) {
#if defined(__x86_64__)
    __builtin_cpu_init();
    return PyBool_FromLong(__builtin_cpu_supports("x86-64-v3") != 0);
#elif defined(__aarch64__) && defined(__linux__)
    return PyBool_FromLong((getauxval(AT_HWCAP) & HWCAP_ASIMDDP) != 0); /* Blood's own floor on ARM: the dot product of Armv8.2 */
#else
    Py_RETURN_TRUE;
#endif
}

#define M(name) {#name, name, METH_VARARGS, NULL}
static PyMethodDef methods[] = {M(png_decode), M(decode), M(jpeg), M(gif_map), M(gif_play), M(room), M(png_zlib), M(save), M(webp), M(glyphs), M(resize), M(wider), M(reduce), M(draw), M(shape), M(same), M(fill), M(convert), M(merge), M(extrema), M(paste), M(crop), M(pair), M(mask), M(palette), M(gif_data), M(turn), M(shelf), M(shelf_add), M(letters), M(blur), M(kernel), M(affine),
                                M(pixel_access), M(ink), M(cut), M(rarer), M(sharper), M(table), M(counts), M(from_arrow), M(rows), M(tuples), M(pixel), M(put_tuples), M(flat), M(split), M(bmp), M(set_alpha), M(colors), M(histogram), M(bbox), M(cpu_ok), {NULL, NULL, 0, NULL}};
static int started(PyObject *m) {
    for (int i = 0; i < 256; i++) if (!small[i] && !(small[i] = PyLong_FromLong(i))) return -1;
    if (!access_type) access_type = PyType_FromSpec(&access_spec);
    if (!borrowed_type) borrowed_type = PyType_FromSpec(&borrowed_spec);
    return access_type && borrowed_type ? 0 : -1;
}
static PyModuleDef_Slot slots[] = {{Py_mod_exec, started}, {0, NULL}};
static struct PyModuleDef mod = {PyModuleDef_HEAD_INIT, "_native", NULL, 0, methods, slots, NULL, NULL, NULL};
PyMODINIT_FUNC PyInit__native(void) { wide = wide_here() && !getenv("BLOODPILL_NO_AVX512"); return PyModuleDef_Init(&mod); }
