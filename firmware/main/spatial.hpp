#pragma once
#include "protocol.hpp"

// Device-side LF4. The board has six physical outputs; mappings are 1-based.
// N zones, C circuits, N counts, C zone numbers, and C bits in GPIO order.
namespace lf4 {
constexpr int capacity=6;
struct Frame {
    lf3::Frame header{};
    int n=0, c=0;
    int counts[capacity]{};
    int mapping[capacity]{};
    bool mask[capacity]{};
};

inline bool parse(const char *p, Frame &m) {
    if(strncmp(p,"V4 ",3)!=0) return false;
    p+=3;
    uint64_t x;
    if(!lf3::read_uint(p,lf3::max_seq,' ',x) || !x) return false;
    m.header.epoch=static_cast<uint32_t>(x);
    if(!lf3::read_uint(p,lf3::max_seq,' ',x) || !x) return false;
    m.header.seq=static_cast<uint32_t>(x);
    if(!lf3::read_uint(p,UINT64_MAX,' ',m.header.stamp)) return false;
    m.header.ping=true;  // Share the LF3 sequence and TTL checks, not its lamp pairs.
    if(!lf3::read_uint(p,capacity,' ',x) || !x) return false;
    m.n=static_cast<int>(x);
    if(!lf3::read_uint(p,capacity,' ',x) || x<static_cast<unsigned>(m.n)) return false;
    m.c=static_cast<int>(x);
    int total=0;
    for(int i=0;i<m.n;++i){
        if(!lf3::read_uint(p,100,' ',x)) return false;
        m.counts[i]=static_cast<int>(x);
        total+=m.counts[i];
    }
    if(total>100) return false;
    unsigned seen=0;
    for(int i=0;i<m.c;++i){
        if(!lf3::read_uint(p,m.n,' ',x) || !x) return false;
        m.mapping[i]=static_cast<int>(x);
        seen|=1u<<(m.mapping[i]-1);
    }
    if(seen!=(1u<<m.n)-1 || strlen(p)!=static_cast<size_t>(m.c)) return false;
    for(int i=0;i<m.c;++i){
        if(p[i]!='0' && p[i]!='1') return false;
        m.mask[i]=p[i]=='1';
    }
    return true;
}

inline bool accept(lf3::Gate &gate,const Frame &current,const Frame &next,uint64_t now,
                   bool manual,const bool actual[capacity]){
    if(gate.seq && (next.c!=current.c || next.n!=current.n)) return false;
    for(int i=0;i<next.c;++i){
        if(gate.seq && next.mapping[i]!=current.mapping[i]) return false;
        if(manual) continue;
        int z=next.mapping[i]-1;
        if(next.counts[z] && !next.mask[i]) return false;
        if(!next.counts[z] && next.mask[i] && !actual[i]) return false;
        // Empty zones may retain a partial manual pattern or switch the whole group off.
        for(int j=0;j<i;++j){
            if(next.mapping[j]==next.mapping[i] && next.mask[j]!=next.mask[i] &&
               (next.mask[j]!=actual[j] || next.mask[i]!=actual[i])) return false;
        }
    }
    return gate.accept(next.header,now,manual,actual);
}
} // namespace lf4
