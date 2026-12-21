#pragma once
#include "lf5_wire.h"
#include "profile.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdlib.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

static uint64_t now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts))
        exit(5);
    return (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}
static int open_link(const char *path) {
    int fd = open(path, O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0)
        return -1;
    struct termios io;
    if (tcgetattr(fd, &io) < 0) {
        close(fd);
        return -1;
    }
    cfmakeraw(&io);
    io.c_cflag |= CLOCAL | CREAD;
    io.c_cflag &= ~(CSTOPB | PARENB | CRTSCTS);
    if (cfsetispeed(&io, B115200) || cfsetospeed(&io, B115200) || tcsetattr(fd, TCSANOW, &io)) {
        close(fd);
        return -1;
    }
    return fd;
}
static int exchange(int fd, const char *body, char *line) {
    char out[LF5_MAX];
    int n = lf5_pack(out, sizeof(out), body);
    if (n <= 0 || write(fd, out, (size_t)n) != n)
        return -1;
    uint64_t end = now_ms() + 300;
    size_t used = 0;
    while (used < LF5_MAX - 1) {
        uint64_t now = now_ms();
        if (now >= end)
            return -1;
        struct pollfd p = {fd, POLLIN, 0};
        if (poll(&p, 1, (int)(end - now)) <= 0 || read(fd, line + used, 1) != 1)
            return -1;
        if (line[used++] == '\n')
            return lf5_unpack(line, used) ? 0 : -1;
    }
    return -1;
}
typedef struct {
    unsigned epoch, seq;
    unsigned long long stamp;
    int manual;
    char prior[7];
} Ticket;
static int ask(int fd, Ticket *t) {
    int n = -1;
    char line[LF5_MAX];
    if (tcflush(fd, TCIFLUSH) || exchange(fd, "Q5", line) ||
        sscanf(line, "S5 %10u %10u %18llu %1d %6[01]%n", &t->epoch, &t->seq, &t->stamp, &t->manual,
               t->prior, &n) != 5 ||
        n < 0 || line[n] || strlen(t->prior) != 6 || !t->epoch || t->epoch > 2147483647u ||
        t->seq >= 2147483647u || (t->manual != 0 && t->manual != 1))
        return -1;
    return 0;
}
static int submit(int fd, const Ticket *t, const int *counts, char *mask) {
    char body[LF5_MAX], line[LF5_MAX], code = 0;
    int size = snprintf(body, sizeof(body), "%s %u %u %llu", counts ? "V5" : "F5", t->epoch,
                        t->seq + 1, t->stamp);
    if (counts) {
        size += snprintf(body + size, sizeof(body) - size, " %d %d", LF_ZONES, LF_CHANNELS);
        for (int i = 0; i < LF_ZONES; i++) {
            if (counts[i] < 0 || counts[i] > 100)
                return -1;
            size += snprintf(body + size, sizeof(body) - size, " %d", counts[i]);
        }
        for (int i = 0; i < LF_CHANNELS; i++)
            size += snprintf(body + size, sizeof(body) - size, " %d", channel_zone[i]);
    }
    unsigned epoch = 0, seq = 0;
    int n = -1;
    if (exchange(fd, body, line) ||
        sscanf(line, "A5 %10u %10u %c %6[01]%n", &epoch, &seq, &code, mask, &n) != 4 || n < 0 ||
        line[n] || strlen(mask) != 6 || epoch != t->epoch || seq != t->seq + 1 ||
        code != (counts ? (t->manual ? 'M' : 'O') : 'H'))
        return -1;
    if (!counts || t->manual)
        return strcmp(t->prior, mask) ? -1 : 0;
    for (int i = 0; i < LF_CHANNELS; i++) {
        if (counts[channel_zone[i] - 1] && mask[i] != '1')
            return -1;
        if (!counts[channel_zone[i] - 1] && mask[i] == '1' && t->prior[i] == '0')
            return -1;
    }
    return 0;
}
