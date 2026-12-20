// Host-side assertions against the same header used by the ESP32-S3.
#include <cassert>
#include <cstdio>
#include <cstring>
#include "protocol.hpp"

int main() {
    bool dark[6] = {};
    bool manual[6] = {true, false, false, false, false, false};
    lf3::Gate gate;
    lf3::Frame f{};
    const char *bad[] = {
        "", "P3 1 1 -1", "P3 1 1 1 ", "P3 1 1 1 2", "P3 2147483648 1 0",
        "V3 1 2 3 1 1 99 111111", "V3 1 2 3 1 1 1 11111", "V3 1 2 3 1 1 1 111112",
        "V3 1 2 3 1 1 1 111111 ", "V3 1 2 3 1 1 1 111111x", "V3 1 2 3 -1 0 0 000000"
    };
    for (const auto *s : bad) assert(!lf3::parse(s, f));
    assert(!std::strcmp(gate.link(0),"idle"));
    assert(lf3::parse("P3 1 1 3000",f) && f.ping);
    assert(!gate.accept(f,2999,false,dark));
    assert(!gate.accept(f,5001,false,dark));
    assert(gate.accept(f,5000,false,dark));
    assert(!gate.accept(f,5000,false,dark));
    assert(gate.online(7000));
    assert(!gate.online(7001) && gate.seq);
    assert(lf3::parse("V3 1 3 5000 0 0 0 000000",f));
    assert(!gate.accept(f,5000,false,dark));
    assert(lf3::parse("V3 1 2 2999 0 0 0 000000",f));
    assert(!gate.accept(f,4000,false,dark));
    assert(lf3::parse("V3 1 2 5000 0 0 0 100000",f) && !f.ping);
    assert(!gate.accept(f,5000,false,dark));
    assert(gate.accept(f,5000,false,manual));
    assert(lf3::parse("V3 1 3 5100 1 0 0 100000",f));
    assert(!gate.accept(f,5100,false,manual));
    assert(lf3::parse("V3 1 3 5100 100 0 0 110000",f));
    assert(gate.accept(f,5100,false,manual));
    assert(lf3::parse("V3 1 4 5200 0 0 1 000000",f));
    assert(gate.accept(f,5200,true,manual));
    gate.rotate();
    assert(gate.epoch == 2 && !gate.seq);
    assert(lf3::parse("P3 1 1 5300",f));
    assert(!gate.accept(f,5300,false,dark));
    std::puts("PASS LF3 parser, sequence, mode changes, TTL, counts and lamp constraints");
}
