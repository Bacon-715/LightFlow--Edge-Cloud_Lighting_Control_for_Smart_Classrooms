// Same parser, timers and output policy as the ESP32-S3 build.
#include "offline.hpp"
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <string>
#ifdef _WIN32
#include <io.h>
#include <fcntl.h>
#endif
using std::string;

struct Fixture {
    lf5::Control board{41, 60000};
    char reply[LF5_MAX]{};
    string query(uint64_t now) {
        assert(board.process("Q5", now, reply));
        unsigned epoch, seq;
        unsigned long long stamp;
        assert(sscanf(reply, "S5 %u %u %llu", &epoch, &seq, &stamp) == 3 && stamp == now);
        return std::to_string(epoch) + " " + std::to_string(seq + 1) + " " + std::to_string(stamp);
    }
    void frame(uint64_t now, string payload, string expected) {
        string m = payload.empty() ? "F5 " : "V5 ";
        m += query(now);
        if (!payload.empty())
            m += " " + payload;
        assert(board.process(m.c_str(), now, reply) && board.mask() == expected);
    }
};
const string lit = "1 1 1 1", empty = "1 1 0 1";
void tests() {
    assert(lf5_crc("123456789", 9) == 0x29b1);
    char line[LF5_MAX];
    int n = lf5_pack(line, sizeof(line), "V5 42 1 0 1 1 1 1");
    for (int i = 0; i < n; ++i) {
        char tmp[LF5_MAX];
        memcpy(tmp, line, n);
        tmp[i] ^= 1;
        assert(!lf5_unpack(tmp, n));
        assert(!lf5_unpack(line, i));
    }
    assert(lf5_unpack(line, n));
    for (unsigned k = 0; k < 64; k++) {
        Fixture f;
        string mask, body = "6 6";
        for (int j = 5; j >= 0; j--) {
            mask += char('0' + ((k >> j) & 1));
            body += ((k >> j) & 1) ? " 1" : " 0";
        }
        f.frame(10, body + " 1 2 3 4 5 6", mask);
        assert(!strncmp(f.reply, "A5 42 1 O ", 10));
    }
    Fixture f;
    f.frame(0, lit, "100000");
    for (int t = 1; t <= 59; t++)
        f.frame(t * 1000, empty, "100000");
    f.frame(60000, "", "100000");
    assert(!f.board.fresh(60000) && strstr(f.reply, " H "));
    for (int t = 61; t <= 120; t++)
        f.frame(t * 1000, empty, "100000");
    f.frame(121000, empty, "000000");
    f.frame(122000, lit, "100000");
    f.frame(123000, empty, "100000");
    assert(!f.board.fresh(124501));
    f.frame(200000, empty, "100000"); // link gap cannot complete vacancy
    string replay = string("V5 ") + f.query(201000) + " " + empty;
    assert(f.board.process(replay.c_str(), 201000, f.reply));
    assert(!f.board.process(replay.c_str(), 201000, f.reply));
    assert(!f.board.fresh(201000));
    string old = string("V5 ") + f.query(202000) + " " + empty;
    assert(!f.board.process(old.c_str(), 204001, f.reply));
    for (const char *invalid : {"0 1 0 1", "1 1 101 1", "2 2 100 1 1 2", "2 2 0 0 1 1",
                                "2 2 1 0 1 2", "1 1 0 1 junk", "1 1 -1 1", "1 1 0 0"}) {
        string bad = "V5 " + f.query(205000) + " " + invalid;
        assert(!f.board.process(bad.c_str(), 205000, f.reply));
        assert(!strcmp(f.board.mask(), "100000"));
    }
    string inflight = "V5 " + f.query(206000) + " " + empty;
    f.board.override_all(true, true);
    assert(!f.board.process(inflight.c_str(), 206000, f.reply));
    f.frame(210000, empty, "100000");
    assert(strstr(f.reply, " M "));
    f.board.override_all(false, true);
    f.frame(310000, empty, "100000");
    Fixture grouped;
    grouped.frame(0, "2 3 1 0 2 1 1", "011000");
    grouped.frame(1, "2 3 0 1 2 1 1", "111000");
    for (int t = 1; t <= 60; t++)
        grouped.frame(t * 1000 + 1, "2 3 0 1 2 1 1", t == 60 ? "100000" : "111000");
    puts("PASS LF5 CRC/truncation, 64 masks, delayed off, fault, replay, expiry, mapping, manual, "
         "grouped");
}
int main(int argc, char **argv) {
    if (argc == 1) {
        tests();
        return 0;
    }
    if (argc != 2 || strcmp(argv[1], "--peer"))
        return 2;
#ifdef _WIN32
    _setmode(_fileno(stdout), _O_BINARY);
    _setmode(_fileno(stdin), _O_BINARY);
#endif
    lf5::Control board(41, 60000);
    char buf[256], reply[LF5_MAX], out[LF5_MAX];
    while (fgets(buf, sizeof(buf), stdin)) {
        char *frame;
        auto t = strtoull(buf, &frame, 10);
        if (*frame++ != ' ')
            return 2;
        if (!lf5_unpack(frame, strlen(frame)) || !board.process(frame, t, reply)) {
            board.hold();
            strcpy(reply, "N5 INVALID");
        }
        if (!lf5_pack(out, sizeof(out), reply))
            return 3;
        fputs(out, stdout);
        fflush(stdout);
    }
}
