#pragma once

#include <stdint.h>
#include <string.h>

// LF3 is a consistency check for one producer on an isolated LAN, not authentication.
namespace lf3 {
constexpr uint32_t max_seq = 2147483647;
constexpr uint64_t ttl_ms = 2000;

struct Frame {
    uint32_t epoch, seq;
    uint64_t stamp;
    int people[3];
    bool lamps[6];
    bool ping;
};

inline bool read_uint(const char *&p, uint64_t max_value, char terminator, uint64_t &out) {
    uint64_t value = 0;
    int digits = 0;
    while (*p >= '0' && *p <= '9') {
        if (++digits > 18) return false;
        value = value * 10 + (*p++ - '0');
        if (value > max_value) return false;
    }
    if (!digits || *p != terminator) return false;
    if (terminator) ++p;
    out = value;
    return true;
}

inline bool parse(const char *p, Frame &msg) {
    msg.ping = strncmp(p, "P3 ", 3) == 0;
    if (!msg.ping && strncmp(p, "V3 ", 3) != 0) return false;
    p += 3;
    uint64_t num;
    if (!read_uint(p, max_seq, ' ', num)) return false;
    msg.epoch = static_cast<uint32_t>(num);
    if (!read_uint(p, max_seq, ' ', num)) return false;
    msg.seq = static_cast<uint32_t>(num);
    if (!read_uint(p, UINT64_MAX, msg.ping ? '\0' : ' ', msg.stamp)) return false;
    if (msg.ping) return true;
    int total = 0;
    for (auto &n : msg.people) {
        if (!read_uint(p, 100, ' ', num)) return false;
        n = static_cast<int>(num);
        total += n;
    }
    if (total > 100 || strlen(p) != 6) return false;
    for (auto &lamp : msg.lamps) {
        if (*p != '0' && *p != '1') return false;
        lamp = *p++ == '1';
    }
    return true;
}

struct Gate {
    uint32_t epoch = 1, seq = 0;
    uint64_t received = 0, stamp = 0;
    void rotate() {
        epoch = epoch % max_seq + 1;
        seq = 0;
        stamp = received = 0;
    }
    bool online(uint64_t now) const {
        return seq && now >= received && now - received <= ttl_ms;
    }
    const char *link(uint64_t now) const {
        return !seq ? "idle" : online(now) ? "online" : "stale";
    }
    bool accept(const Frame &m, uint64_t now, bool manual, const bool actual[6]) {
        if (m.epoch != epoch || m.seq != seq + 1 || m.seq > max_seq ||
            m.stamp < stamp || m.stamp > now || now - m.stamp > ttl_ms) return false;
        if (!m.ping && !manual) {
            for (int i=0; i<6; i+=2) {
                if (m.people[i/2]) {
                    if (!m.lamps[i] || !m.lamps[i+1]) return false;
                } else if ((m.lamps[i] || m.lamps[i+1]) &&
                           (m.lamps[i] != actual[i] || m.lamps[i+1] != actual[i+1])) {
                    return false;
                }
            }
        }
        seq = m.seq;
        stamp = m.stamp;
        received = now;
        return true;
    }
};
} // namespace lf3
