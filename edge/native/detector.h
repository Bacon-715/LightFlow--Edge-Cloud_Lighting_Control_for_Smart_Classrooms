#pragma once
#include <math.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include "profile.h"

#define SIDE 640
#define MAX_CANDIDATES 8400
typedef struct {
    float x, y, r, b, score;
    int id;
} Box;
typedef struct {
    int count[6], total, outside;
} Counts;

// The frame producer supplies aspect-preserving resized, packed RGB pixels.
// The runner completes centered padding, planar conversion and normalization.
static int prepare(float *input, const uint8_t *pixels, int w, int h) {
    if (!input || !pixels || w <= 0 || h <= 0 || w > SIDE || h > SIDE || (w != SIDE && h != SIDE))
        return -1;
    for (int i = 0; i < SIDE * SIDE * 3; i++)
        input[i] = 114.f / 255.f;
    for (int c = 0; c < 3; c++)
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++) {
                int i = c * SIDE * SIDE + (y + (SIDE - h) / 2) * SIDE + x + (SIDE - w) / 2;
                input[i] = pixels[(y * w + x) * 3 + c] / 255.f;
            }
    return 0;
}
static int locate(double u, double v) {
    const double *m = reverse_matrix;
    double d = m[6] * u + m[7] * v + m[8];
    if (fabs(d) < 1.e-12)
        return -1;
    double x = (m[0] * u + m[1] * v + m[2]) / d, y = (m[3] * u + m[4] * v + m[5]) / d;
    if (!isfinite(x) || !isfinite(y) || x < -1.e-8 || x > 1.00000001 || y < -1.e-8 ||
        y > 1.00000001)
        return -1;
    x = fmin(1., fmax(0., x)) * lf_width;
    y = fmin(1., fmax(0., y)) * lf_depth;
    int zone = -1;
    double best = INFINITY;
    for (int i = 0; i < LF_SITES; i++) {
        double dx = x - lamp_x[i], dy = y - lamp_y[i], cost = nearbyint((dx * dx + dy * dy) * 1e9);
        if (cost < best) {
            best = cost;
            zone = lamp_zone[i] - 1;
        }
    }
    return zone;
}
static int by_score(const void *ap, const void *bp) {
    const Box *a = ap, *b = bp;
    return a->score == b->score ? a->id - b->id : (a->score > b->score ? -1 : 1);
}
static float expectation(const float *p, int pitch) {
    float top = p[0], sum = 0, value = 0;
    for (int k = 1; k < 16; k++)
        top = fmaxf(top, p[k * pitch]);
    for (int k = 0; k < 16; k++) {
        float v = expf(p[k * pitch] - top);
        value += k * v;
        sum += v;
    }
    return value / sum;
}
static int overlap(Box a, Box b) {
    float inter =
        fmaxf(0, fminf(a.r, b.r) - fmaxf(a.x, b.x)) * fmaxf(0, fminf(a.b, b.b) - fmaxf(a.y, b.y));
    return inter > 0.40f * ((a.r - a.x) * (a.b - a.y) + (b.r - b.x) * (b.b - b.y) - inter);
}
static float clip01(float x) { return fminf(1, fmaxf(0, x)); }
static int decode(float *const heads[6], int w, int h, Box *scratch, Counts *stats) {
    int size = 0;
    memset(stats, 0, sizeof(*stats));
    for (int level = 0; level < 3; level++) {
        const float *box = heads[2 * level], *cls = heads[2 * level + 1];
        int stride = 8 << level, side = SIDE / stride, area = side * side;
        for (int i = 0; i < 64 * area; i++)
            if (!isfinite(box[i]))
                return -1;
        for (int i = 0; i < 80 * area; i++)
            if (!isfinite(cls[i]))
                return -1;
        for (int i = 0; i < area; i++) {
            if (cls[i] < -1.38629436112f)
                continue; // sigmoid(logit) >= 0.20
            int person = 1;
            for (int k = 1; k < 80; k++)
                if (cls[i + k * area] > cls[i]) {
                    person = 0;
                    break;
                }
            if (!person)
                continue;
            float x = (i % side) + .5f, y = (i / side) + .5f, v[4];
            for (int k = 0; k < 4; k++)
                v[k] = expectation(box + i + 16 * k * area, area);
            if (size >= MAX_CANDIDATES)
                return -1;
            scratch[size] = (Box){(x - v[0]) * stride,
                                  (y - v[1]) * stride,
                                  (x + v[2]) * stride,
                                  (y + v[3]) * stride,
                                  cls[i],
                                  size};
            size++;
        }
    }
    qsort(scratch, (size_t)size, sizeof(Box), by_score);
    int kept = 0;
    for (int i = 0; i < size; i++) {
        Box b = scratch[i];
        int skip = 0;
        for (int j = 0; j < kept; j++)
            if (overlap(b, scratch[j])) {
                skip = 1;
                break;
            }
        if (skip)
            continue;
        scratch[kept++] = b;
        int dx = (SIDE - w) / 2, dy = (SIDE - h) / 2;
        double x1 = clip01((b.x - dx) / w), x2 = clip01((b.r - dx) / w);
        double y1 = clip01((b.y - dy) / h), y2 = clip01((b.b - dy) / h);
        if (x1 >= x2 || y1 >= y2)
            continue;
        if (++stats->total > 100)
            return -1;
        int z = locate((x1 + x2) / 2, LF_BOTTOM ? y2 : (y1 + y2) / 2);
        if (z < 0)
            stats->outside++;
        else
            stats->count[z]++;
    }
    // No reliable evidence of vacancy if all boxes fell in padding or outside calibration.
    if (size > 0 && stats->total == stats->outside)
        return -1;
    return 0;
}
