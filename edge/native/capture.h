#pragma once
#include <stdint.h>
#include <stdio.h>

// Adapter boundary for the camera SDK. Pass timestamp at acquisition, not after processing.
// The source must scale to fit 640x640 without stretching. Remove row padding, not pixels.
static inline int lf_capture_fault(FILE *out) {
    return fputs("FAULT\n",out)==EOF || fflush(out) ? -1 : 0;
}
static inline int lf_capture_rgb(FILE *out, uint64_t captured_ms, const uint8_t *rgb,
                                 unsigned w, unsigned h, size_t pitch, size_t bytes) {
    if(!rgb || !w || !h || w>640 || h>640 || (w!=640 && h!=640) ||
       pitch<3*w || pitch>bytes/h) return lf_capture_fault(out);
    if(fprintf(out,"RGB1 %llu %u %u\n",(unsigned long long)captured_ms,w,h)<0)return -1;
    for(unsigned i=0;i<h;i++)
        if(fwrite(rgb+i*pitch,1,w*3,out)!=w*3)return -1;
    return fflush(out);
}
