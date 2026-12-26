// Exercise the camera SDK boundary without a device or a saved image.
#include <assert.h>
#include <string.h>
#include "capture.h"

int main(void) {
    uint8_t pixels[2][1928] = {{0}};
    memset(pixels[0], 3, 1920);
    memset(pixels[1], 8, 1920);
    FILE *f = tmpfile();
    assert(f);
    assert(lf_capture_rgb(f, 12345678901ULL, pixels[0], 640, 2, 1928, sizeof(pixels)) == 0);
    assert(lf_capture_rgb(f, 1, pixels[0], 640, 2, 1928, 2000) == 0);
    assert(lf_capture_rgb(f, 2, pixels[0], 640, 2, 1919, sizeof(pixels)) == 0);
    assert(lf_capture_rgb(f, 3, NULL, 640, 2, 1928, sizeof(pixels)) == 0);
    assert(lf_capture_rgb(f, 4, pixels[0], 640, 0, 1928, sizeof(pixels)) == 0);
    assert(lf_capture_rgb(f, 5, pixels[0], 500, 2, 1928, sizeof(pixels)) == 0);
    rewind(f);
    char line[64];
    assert(fgets(line, sizeof(line), f) && !strcmp(line, "RGB1 12345678901 640 2\n"));
    for (int i = 0; i < 3840; i++)
        assert(fgetc(f) == (i < 1920 ? 3 : 8));
    for (int i = 0; i < 5; i++)
        assert(fgets(line, sizeof(line), f) && !strcmp(line, "FAULT\n"));
    assert(fgetc(f) == EOF && !ferror(f));
    fclose(f);
    puts("PASS RGB capture stride, truncation, format and invalid input -> FAULT");
    return 0;
}
