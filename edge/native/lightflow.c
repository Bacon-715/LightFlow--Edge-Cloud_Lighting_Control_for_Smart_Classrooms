#define _DEFAULT_SOURCE
#include "runtime.h"
#include "link.h"

static void report(const Counts *r, const char *ack) {
    printf("LF_RESULT %d %d", r->total, r->outside);
    for (int i = 0; i < LF_ZONES; i++)
        printf(" %d", r->count[i]);
    printf(" %s\n", ack);
    fflush(stdout);
}
static int self_test(void) {
    char line[LF5_MAX];
    int n = lf5_pack(line, sizeof(line), "Q5");
    if (!lf5_unpack(line, n) || strcmp(line, "Q5") || lf5_crc("123456789", 9) != 0x29b1)
        return 1;
    for (int i = 0; i < LF_SITES; i++) {
        // Check calibration followed by the nearest-lamp rule.
        const double *m = reverse_matrix;
        double x = lamp_x[i] / lf_width, y = lamp_y[i] / lf_depth;
        double a = m[0] - x * m[6], b = m[1] - x * m[7], c = x * m[8] - m[2];
        double d = m[3] - y * m[6], e = m[4] - y * m[7], f = y * m[8] - m[5];
        double den = a * e - b * d;
        if (fabs(den) < 1e-12 ||
            locate((c * e - f * b) / den, (a * f - c * d) / den) != lamp_zone[i] - 1)
            return 1;
    }
    printf("PASS LF5 CRC, %d sites %d zones %d circuits, profile %s\n", LF_SITES, LF_ZONES,
           LF_CHANNELS, LF_LAYOUT);
    return 0;
}
// The capture adapter writes "RGB1 <CLOCK_MONOTONIC ms> <width> <height>\n"
// and exactly w*h*3 packed RGB bytes. One side is 640, the other is <=640.
// Failure indication: "FAULT\n". Never turn an invalid capture into an empty frame.
static int stream(Engine *e, uint8_t *rgb, int fd) {
    char header[96];
    int bad = 0;
    uint64_t last_capture = 0;
    while (fgets(header, sizeof(header), stdin)) {
        unsigned long long captured = 0;
        int w = 0, h = 0, n = -1;
        int valid = strcmp(header, "FAULT\n") != 0;
        if (valid) {
            if (sscanf(header, "RGB1 %18llu %3d %3d%n", &captured, &w, &h, &n) != 3 || n < 0 ||
                strcmp(header + n, "\n") || w < 1 || h < 1 || w > SIDE || h > SIDE ||
                (w != SIDE && h != SIDE))
                return 4;
            size_t len = (size_t)w * h * 3;
            if (fread(rgb, 1, len, stdin) != len)
                return 4;
            // A camera may still timestamp an all-black/solid placeholder after signal loss.
            // In continuous mode this must never be considered evidence of an empty room.
            if (memcmp(rgb, rgb + 3, len - 3) == 0)
                valid = 0;
        }
        Ticket t;
        if (ask(fd, &t)) {
            if (++bad >= 5)
                return 6;
            fprintf(stderr, "LF5 query failed\n");
            continue;
        }
        Counts result;
        uint64_t now = now_ms();
        valid = valid && captured > last_capture && captured <= now && now - captured <= 1500;
        if (valid) {
            last_capture = captured;
            valid = !infer(e, rgb, w, h, &result) && now_ms() - captured <= 1500;
        }
        char mask[7];
        if (submit(fd, &t, valid ? result.count : NULL, mask)) {
            fprintf(stderr, "LF5 reply missing or inconsistent\n");
            if (++bad >= 5)
                return 6;
            continue;
        }
        bad = 0;
        if (valid)
            report(&result, mask);
        else {
            printf("LF_HOLD %s\n", mask);
            fflush(stdout);
        }
    }
    return ferror(stdin) || bad ? 4 : 0;
}
int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--self-test"))
        return self_test();
    int check = argc == 6 && !strcmp(argv[1], "--check");
    int live = argc == 4 && !strcmp(argv[1], "--stream");
    int monitor = argc == 4 && !strcmp(argv[1], "--pty-test") && !strncmp(argv[3], "/dev/pts/", 9);
    if (!check && !live && !monitor) {
        fprintf(stderr, "--self-test | --check MODEL FRAME.rgb W H | --stream MODEL UART | "
                        "--pty-test MODEL PTY\n");
        return 2;
    }
    if (live && !LF_EXPLICIT) {
        fprintf(stderr, "Live output requires explicit wiring and calibration\n");
        return 2;
    }
    Engine e = {0};
    if (load_engine(&e, argv[2])) {
        fprintf(stderr, "Model or runtime incompatible. No output sent.\n");
        release(&e);
        return 3;
    }
    uint8_t *rgb = malloc(SIDE * SIDE * 3);
    int rc = 4;
    if (rgb && check) {
        char *endw, *endh;
        long w = strtol(argv[4], &endw, 10), h = strtol(argv[5], &endh, 10);
        if (!*endw && !*endh && w > 0 && h > 0 && w <= SIDE && h <= SIDE) {
            FILE *f = fopen(argv[3], "rb");
            if (f) {
                Counts r;
                size_t len = (size_t)w * h * 3;
                if (fread(rgb, 1, len, f) == len && fgetc(f) == EOF && !ferror(f) &&
                    !infer(&e, rgb, (int)w, (int)h, &r)) {
                    report(&r, "dry");
                    rc = 0;
                }
                fclose(f);
            }
        }
    } else if (rgb) {
        int fd = open_link(argv[3]);
        if (fd >= 0) {
            rc = stream(&e, rgb, fd);
            close(fd);
        } else
            perror("UART");
    }
    free(rgb);
    release(&e);
    return rc;
}
