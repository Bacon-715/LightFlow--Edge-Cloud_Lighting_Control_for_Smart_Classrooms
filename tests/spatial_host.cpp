#include "spatial.hpp"
#include <cassert>
#include <cstdio>
#include <string>
int main(){
    bool actual[6]={};
    for(unsigned bits=0;bits<64;++bits){
        std::string line="V4 100 1 5 6 6 ",mask;
        for(int j=0;j<6;++j){
            bool on=bits&(1u<<j);
            line+=on?"1 ":"0 ";
            mask+=on?'1':'0';
        }
        line+="1 2 3 4 5 6 "+mask;
        lf3::Gate gate;gate.epoch=100;
        lf4::Frame sample{},prev{};
        assert(lf4::parse(line.c_str(),sample));
        assert(lf4::accept(gate,prev,sample,5,false,actual));
        assert(!lf4::accept(gate,sample,sample,5,false,actual));
        for(int j=0;j<6;++j) assert(sample.mask[j]==((bits&(1u<<j))!=0));
    }
    const char *bad[]={"V4 1 1 0 7 7 0 0 0 0 0 0 0 1 2 3 4 5 6 7 0000000",
                     "V4 1 1 0 2 2 50 51 1 2 11","V4 1 1 0 2 2 0 1 1 1 11",
                     "V4 1 1 0 1 1 1 0 1","V4 1 1 0 1 1 1 1 11","V4 1 1 0 1 1 -1 1 0",
                     "V4 1 1 0 0 0 0","V4 1 1 0 1 1 1 1 x","V4 1 1 0 1 1 1 1 1 "};
    for(auto s:bad){lf4::Frame v{};assert(!lf4::parse(s,v));}
    lf4::Frame v{},old{};
    lf3::Gate gate;
    auto apply=[&](const char* record, bool manual=false){
        assert(lf4::parse(record,v));
        return lf4::accept(gate,old,v,3000,manual,actual);
    };
    assert(!apply("V4 1 1 1 2 2 1 0 1 2 10"));
    assert(!apply("V4 1 1 3001 2 2 1 0 1 2 10"));
    assert(!apply("V4 1 1 3000 2 2 1 0 1 2 11"));
    assert(!apply("V4 1 1 3000 2 2 1 0 1 2 00"));
    assert(apply("V4 1 1 3000 2 2 1 0 1 2 10"));old=v;actual[0]=true;
    assert(!apply("V4 1 2 3000 2 2 0 1 2 1 10"));
    assert(apply("V4 1 2 3000 2 2 0 0 1 2 10"));
    gate.rotate();
    assert(!apply("V4 1 3 3000 2 2 0 0 1 2 00"));
    assert(apply("V4 2 1 3000 1 2 1 1 1 10",true));
    gate.rotate();
    assert(apply("V4 3 1 3000 1 2 0 1 1 10"));
    actual[1]=true;old=v;
    assert(!apply("V4 3 2 3000 1 2 0 1 1 10"));
    assert(apply("V4 3 2 3000 1 2 0 1 1 00"));
    std::puts("PASS LF4 64 masks, mapping, stale/duplicate, manual, invalid records and grouped retention");
}
