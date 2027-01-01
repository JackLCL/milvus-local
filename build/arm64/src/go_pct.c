#include "fields.c"
#define LIMIT (32u<<20)
#include <sys/mman.h>

// Predict the first source-line value from the function's startLine.
// Keep the exact original varint width and continuation bits.
int predict_line(uint8_t *p,size_t n,const uint8_t *fn,size_t fsz,uint32_t nf,int enc){
    if(n>LIMIT || fsz>LIMIT || !nf || nf>fsz/8 || fsz<44)return 0;
    uint8_t *seen=calloc(1,(n+7)/8);if(!seen)return 0;
    for(uint32_t i=0;i<nf;i++){
        uint32_t pos=get32(fn+8*i+4);
        if(pos>fsz-44)goto fail;
        uint32_t off=get32(fn+pos+24);
        if(!off)continue;
        if(off>=n)goto fail;
        uint8_t flag=1u<<(off%8);
        if(seen[off/8]&flag)continue;
        seen[off/8]|=flag;
        // Add/subtract in base 128. Carry is local to this varint.
        uint32_t correction=2u*(get32(fn+pos+36)+1u);
        for(;;){
            uint32_t old=p[off],d=(old&127u);
            uint32_t next=enc?d-(correction&127u):d+(correction&127u);
            correction=(correction>>7)+(next>127u);
            p[off]=(old&128u)|(next&127u);
            if(old<128)break;
            if(++off==n)goto fail;
        }
    }
    free(seen);return 1;
fail:free(seen);return 0;
}
