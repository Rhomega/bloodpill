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
    PyObject *o = c->mutable_result ? PyByteArray_FromStringAndSize((const char *)p, (Py_ssize_t)n) : PyBytes_FromStringAndSize((const char *)p, (Py_ssize_t)n);
    if (o) c->out[c->count++] = o;
    c->thread = PyEval_SaveThread();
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
            LEAVE
            if (kind < 2) rc = bp_png_zlib(CTX, b.buf, from, (uint32_t)w, (uint32_t)h, kind, 0, 0, false);
            else {
                uint32_t row = save_row_bytes(save, w); uint8_t *t = malloc((size_t)row * h);
                if (t) { pack_rows(b.buf, t, w, h, save); rc = bp_png_zlib(CTX, t, (size_t)row * h, (uint32_t)w, (uint32_t)h, 2, row, save == SAVE_LA || save == SAVE_I16 ? 2 : 1, save < SAVE_P); free(t); }
            }
            ENTER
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
    if (w > 0 && h > 0 && dw > 0 && dh > 0 && (kind == 1 || kind == 3 || alpha) && (size_t)b.len == (size_t)w * h * ps && x0 >= 0 && y0 >= 0 && x1 > x0 && y1 > y0 && x1 <= w && y1 <= h) {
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

F(same) { /* pixels -> a copy */
    Py_buffer b; ARGS("y*", &b);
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
static int number(PyObject *o) { /* an int; anything else, or one too large, leaves an error set */
    const long v = PyLong_CheckExact(o) ? PyLong_AsLong(o) : PyFloat_CheckExact(o) ? (PyErr_SetNone(PyExc_TypeError), -1) : PyNumber_AsSsize_t(o, PyExc_OverflowError);
    if (v < INT_MIN || v > INT_MAX) PyErr_SetNone(PyExc_OverflowError);
    return (int)v;
}
F(shape) { /* pixels (changed), (w, h), kind (color()'s, 5: blend), op (1 line, 2 box, 4 polygon, 6 ellipse, 10 box with round corners), points, fill, outline, width, radius
              -> True, or False with nothing drawn when any of it is out of the ordinary */
    PyObject *xy, *in, *edge; int w, h, kind, op, width; double radius = 0; Py_buffer b;
    enum { MOST = 256 };
    double real[MOST]; int32_t whole[MOST]; uint32_t ink = 0, inside = 0;
    /* Taken one by one: a small shape spends more time here than on its pixels. */
    if (PyTuple_Size(a) != 9 || !PyTuple_Check(PyTuple_GetItem(a, 1)) || PyTuple_Size(PyTuple_GetItem(a, 1)) != 2 || PyObject_GetBuffer(PyTuple_GetItem(a, 0), &b, PyBUF_WRITABLE)) { PyErr_Clear(); Py_RETURN_FALSE; }
    w = number(PyTuple_GetItem(PyTuple_GetItem(a, 1), 0)); h = number(PyTuple_GetItem(PyTuple_GetItem(a, 1), 1));
    kind = number(PyTuple_GetItem(a, 2)); op = number(PyTuple_GetItem(a, 3)); xy = PyTuple_GetItem(a, 4); in = PyTuple_GetItem(a, 5); edge = PyTuple_GetItem(a, 6); width = number(PyTuple_GetItem(a, 7));
    radius = PyFloat_AsDouble(PyTuple_GetItem(a, 8));
    if (PyErr_Occurred()) { PyErr_Clear(); PyBuffer_Release(&b); Py_RETURN_FALSE; }
    const int blend = kind == 5, px = kind == 1 ? 1 : 4;
    const Py_ssize_t n = points(xy, real, whole, MOST);
    const int has_in = color(in, blend ? 4 : kind, &inside), has_edge = color(edge, blend ? 4 : kind, &ink);
    int ok = n >= 2 && has_in >= 0 && has_edge >= 0 && has_in + has_edge > 0 && width > 0 && width < 10000 && w > 0 && h > 0;
    if (ok && (op == 2 || op == 6 || op == 10)) ok = n == 2 && real[2] >= real[0] && real[3] >= real[1];
    long long rc = 1;
    if (ok && op == 10) {
        rc = fabs(radius) < 1e6 ? rounded(b.buf, (size_t)b.len, w, h, px, blend, real, radius, has_in, inside, has_edge && !(has_in && ink == inside), ink, width) : 0;
        ok = rc > 0; rc = rc >= 0;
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
F(extrema) { /* pixels, bytes per pixel -> four smallest, four largest */
    Py_buffer b; int px; ARGS("y*i", &b, &px);
    uint32_t o[8]; long long rc;
    FREE rc = bp_extrema(b.buf, (size_t)b.len, (size_t)px, o, 8); BACK
    PyBuffer_Release(&b);
    if (rc == 0) return stopped();
    if (rc < 0) Py_RETURN_NONE;
    return Py_BuildValue("(IIIIIIII)", o[0], o[1], o[2], o[3], o[4], o[5], o[6], o[7]);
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
static PyMethodDef methods[] = {M(png_decode), M(decode), M(gif_map), M(gif_play), M(room), M(png_zlib), M(save), M(webp), M(glyphs), M(resize), M(wider), M(reduce), M(draw), M(shape), M(same), M(fill), M(convert), M(merge), M(extrema), M(paste), M(crop), M(pair), M(mask), M(palette), M(gif_data), M(turn), M(shelf), M(shelf_add), M(letters), M(blur), M(kernel), M(affine),
                                M(histogram), M(bbox), M(cpu_ok), {NULL, NULL, 0, NULL}};
static PyModuleDef_Slot slots[] = {{0, NULL}};
static struct PyModuleDef mod = {PyModuleDef_HEAD_INIT, "_native", NULL, 0, methods, slots, NULL, NULL, NULL};
PyMODINIT_FUNC PyInit__native(void) { wide = wide_here() && !getenv("BLOODPILL_NO_AVX512"); return PyModuleDef_Init(&mod); }
