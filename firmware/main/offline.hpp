#pragma once
#include "lf5_wire.h"
#include "protocol.hpp"

// The sender checks capture age on its own monotonic clock. The MCU times
// each Q5/result exchange and only counts continuous valid vacancy.
namespace lf5 {
constexpr int capacity=6;
constexpr uint64_t max_age=2000, max_gap=1500;
struct Data {
    uint32_t epoch=0, seq=0;
    uint64_t stamp=0;
    int n=0,c=0;
    int count[capacity]{},map[capacity]{};
    bool fault=false;
};
inline bool parse(const char *p,Data &d){
    d.fault=!strncmp(p,"F5 ",3);
    if(!d.fault && strncmp(p,"V5 ",3)) return false;
    p+=3;
    uint64_t a,b,v;
    if(!lf3::read_uint(p,lf3::max_seq,' ',a) || !a ||
       !lf3::read_uint(p,lf3::max_seq,' ',b) || !b ||
       !lf3::read_uint(p,UINT64_MAX,d.fault?'\0':' ',d.stamp)) return false;
    d.epoch=(uint32_t)a;
    d.seq=(uint32_t)b;
    if(d.fault) return true;
    if(!lf3::read_uint(p,capacity,' ',v) || !v) return false;
    d.n=(int)v;
    if(!lf3::read_uint(p,capacity,' ',v) || v<(unsigned)d.n) return false;
    d.c=(int)v;
    int total=0;
    for(int i=0;i<d.n;i++){
        if(!lf3::read_uint(p,100,' ',v)) return false;
        d.count[i]=(int)v; total+=d.count[i];
    }
    unsigned seen=0;
    for(int i=0;i<d.c;i++){
        if(!lf3::read_uint(p,d.n,i+1==d.c?'\0':' ',v)||!v) return false;
        d.map[i]=(int)v;seen|=1u<<(v-1);
    }
    return total<=100 && seen==((1u<<d.n)-1);
}
class Control {
    bool ticket=false, valid=false, manual=false;
    uint64_t offered=0, last=0;
    uint32_t epoch,seq=0,delay;
    bool vacant[capacity]{};
    uint64_t since[capacity]{};
    Data prev{};
    char state[7]="000000";
    void rotate() {
        epoch=epoch%lf3::max_seq+1;
        seq=0;
        hold();
    }
public:
    explicit Control(uint32_t seed,uint32_t delay_ms=60000)
        :epoch(seed%lf3::max_seq+1),delay(delay_ms){}
    const char *mask()const{return state;}
    bool is_manual()const{return manual;}
    bool fresh(uint64_t now)const{return valid && now>=last && now-last<=max_gap;}
    void hold(){
        valid=false;
        ticket=false;
        for(auto &x:vacant) x=false;
    }
    void override_all(bool enabled,bool on){
        if(enabled && !prev.c)return;  // Do not drive unassigned pins before the first mapping.
        manual=enabled;
        if(enabled) memset(state,on?'1':'0',prev.c);
        rotate();
    }
    // The result is an unframed response. Process it only after GPIO readback.
    bool process(const char *body,uint64_t now,char (&reply)[LF5_MAX]){
        if(!strcmp(body,"Q5")){
            if(seq==lf3::max_seq) rotate();
            if(ticket || !fresh(now)) hold();
            offered=now;ticket=true;
            snprintf(reply,sizeof(reply),"S5 %u %u %llu %d %s",(unsigned)epoch,(unsigned)seq,
                     (unsigned long long)now,manual?1:0,state);
            return true;
        }
        Data d;
        if(!parse(body,d) || !ticket || d.epoch!=epoch || d.seq!=seq+1 ||
           d.stamp!=offered || now<offered || now-offered>max_age){
            hold(); return false;
        }
        if(!d.fault && prev.n && (prev.n!=d.n || prev.c!=d.c ||
                                memcmp(prev.map,d.map,sizeof(prev.map)))){
            hold(); return false;
        }
        ticket=false;
        seq=d.seq;
        if(d.fault) hold();
        else {
            if(!fresh(now)) hold();
            if(!manual){
                for(int z=0;z<d.n;z++){
                    if(d.count[z]) vacant[z]=false;
                    else if(!vacant[z]){vacant[z]=true;since[z]=now;}
                }
                for(int i=0;i<d.c;i++){
                    int z=d.map[i]-1;
                    if(d.count[z]) state[i]='1';
                    else if(now-since[z]>=delay) state[i]='0';
                }
            }
            prev=d;valid=true;last=now;
        }
        snprintf(reply,sizeof(reply),"A5 %u %u %c %s",(unsigned)epoch,(unsigned)seq,
                 d.fault?'H':manual?'M':'O',state);
        return true;
    }
};
} // namespace lf5
