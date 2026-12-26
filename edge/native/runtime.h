#pragma once
#include <dlfcn.h>
#include <stdio.h>
#include <cviruntime.h>
#include "detector.h"

// Use the installed board runtime. The headers must match its ABI.
#define CVI_API(F)                                                                                 \
    F(RegisterModel)                                                                               \
    F(CleanupModel) F(GetInputOutputTensors) F(Forward) F(TensorName) F(TensorSize) F(TensorPtr)   \
        F(TensorShape) F(GetModelTarget)
#define DECL(n) __typeof__(&CVI_NN_##n) n;
typedef struct {
    void *so;
    CVI_API(DECL)
    CVI_MODEL_HANDLE model;
    CVI_TENSOR *in, *out;
    int order[6];
    Box *scratch;
} Engine;
#undef DECL
static void release(Engine *e) {
    free(e->scratch);
    if (e->model && e->CleanupModel)
        e->CleanupModel(e->model);
    if (e->so)
        dlclose(e->so);
}
static int valid_shape(Engine *e, CVI_TENSOR *t, int c, int side) {
    CVI_SHAPE s = e->TensorShape(t);
    return s.dim_size == 4 && s.dim[0] == 1 && s.dim[1] == c && s.dim[2] == side &&
           s.dim[3] == side && t->fmt == CVI_FMT_FP32 &&
           e->TensorSize(t) == sizeof(float) * (size_t)c * side * side;
}
static int load_engine(Engine *e, const char *path) {
    e->so = dlopen("libcviruntime.so", RTLD_NOW | RTLD_LOCAL);
    if (!e->so) {
        fprintf(stderr, "runtime: %s\n", dlerror());
        return -1;
    }
#define BIND(n)                                                                                    \
    if (!(e->n = (__typeof__(e->n))dlsym(e->so, "CVI_NN_" #n))) {                                  \
        fprintf(stderr, "missing symbol %s\n", #n);                                                \
        return -1;                                                                                 \
    }
    CVI_API(BIND)
#undef BIND
    if (e->RegisterModel(path, &e->model) != 0)
        return -1;
    const char *chip = e->GetModelTarget(e->model);
    if (!chip || strcmp(chip, "cv181x"))
        return -1;
    int32_t ni = 0, no = 0;
    if (e->GetInputOutputTensors(e->model, &e->in, &ni, &e->out, &no) != 0 || ni != 1 || no != 6)
        return -1;
    if (!valid_shape(e, e->in, 3, SIDE))
        return -1;
    unsigned found = 0;
    for (int i = 0; i < 6; i++) {
        CVI_TENSOR *t = &e->out[i];
        const char *name = e->TensorName(t);
        if (!name)
            return -1;
        int k;
        for (k = 0; k < 6; k++) {
            int stride = 8 << (k / 2);
            char prefix[24];
            snprintf(prefix, sizeof(prefix), "%s_s%d", k % 2 ? "cls" : "box", stride);
            if (!strncmp(name, prefix, strlen(prefix)) &&
                valid_shape(e, t, k % 2 ? 80 : 64, SIDE / stride))
                break;
        }
        if (k == 6 || (found & (1u << k)))
            return -1;
        found |= 1u << k;
        e->order[k] = i;
    }
    e->scratch = calloc(MAX_CANDIDATES, sizeof(Box));
    return e->scratch ? 0 : -1;
}
static int infer(Engine *e, const uint8_t *rgb, int w, int h, Counts *result) {
    if (prepare(e->TensorPtr(e->in), rgb, w, h))
        return -1;
    if (e->Forward(e->model, e->in, 1, e->out, 6) != 0)
        return -1;
    float *heads[6];
    for (int k = 0; k < 6; k++) {
        heads[k] = e->TensorPtr(&e->out[e->order[k]]);
        if (!heads[k])
            return -1;
    }
    return decode(heads, w, h, e->scratch, result);
}
