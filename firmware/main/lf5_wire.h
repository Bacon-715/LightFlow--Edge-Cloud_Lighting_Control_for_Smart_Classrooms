#pragma once
#include <stdint.h>
#include <stdio.h>
#include <string.h>

// One bounded ASCII line: payload, asterisk, CRC-16/CCITT-FALSE, LF.
// The checksum detects line noise. This is a dedicated point-to-point interface.
#define LF5_MAX 128
static inline uint16_t lf5_crc(const char *s, size_t n) {
    uint16_t r=0xffff;
    for(size_t i=0;i<n;i++){
        r ^= (uint16_t)(unsigned char)s[i]<<8;
        for(int k=0;k<8;k++) r=(uint16_t)((r<<1)^((r&0x8000)?0x1021:0));
    }
    return r;
}
static inline int lf5_pack(char *out,size_t size,const char *body) {
    size_t n=strlen(body);
    if(!n || n+7>size || n+7>LF5_MAX) return 0;
    for(size_t i=0;i<n;i++) if(body[i]<' ' || body[i]>'~' || body[i]=='*') return 0;
    return snprintf(out,size,"%s*%04X\n",body,(unsigned)lf5_crc(body,n));
}
static inline int lf5_unpack(char *line,size_t len) {
    if(len<7 || len>=LF5_MAX || line[len-1]!='\n' || line[len-6]!='*') return 0;
    size_t n=len-6;
    for(size_t i=0;i<n;i++) if(line[i]<' ' || line[i]>'~' || line[i]=='*') return 0;
    char check[5];
    snprintf(check,sizeof(check),"%04X",(unsigned)lf5_crc(line,n));
    if(memcmp(check,line+n+1,4)) return 0;
    line[n]='\0';
    return 1;
}
