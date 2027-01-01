#include "abi.h"
// Recreate the Go linker's short dynamic names from the very same records
// in .rodata. No symbol or type is removed.
#include <openssl/sha.h>

static int take_name(const uint8_t **src, size_t *left, const uint8_t **str, size_t *len) {
    size_t n=0;
    for (unsigned j=0;j<5;j++) {
        if (!*left) return 0;
        unsigned c=*(*src)++;
        --*left;
        n|=(size_t)(c&127)<<(j*7);
        if (c<128) {
            if (n>*left) return 0;
            *str=*src;
            *len=n;
            *src+=n;
            *left-=n;
            return 1;
        }
    }
    return 0;
}

static int emit_name(const uint8_t *value, size_t n, uint8_t out[8]) {
    if (n<2 || (*value & ~11u)) return 0;
    unsigned flags=*value++;
    --n;
    const uint8_t *tag=NULL,*name;
    size_t nt=0,nn;
    if (!take_name(&value,&n,&name,&nn) || !nn ||
        ((flags&2) && !take_name(&value,&n,&tag,&nt)) || n) return 0;
    SHA256_CTX ctx;
    uint8_t sum[32];
    if(!SHA256_Init(&ctx) || !SHA256_Update(&ctx,".namedata.",10) ||
       !SHA256_Update(&ctx,name,nn) || !SHA256_Update(&ctx,(flags&1)?".":"-",1) ||
       (nt && !SHA256_Update(&ctx,tag,nt)) ||
       ((flags&8) && !SHA256_Update(&ctx,".embedded",9)) ||
       !SHA256_Final(sum,&ctx)) return 0;
    sum[0]^=255; // cmd/internal/hash.Sum32
    static const uint8_t alphabet[]="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    for(int j=0;j<6;j+=3) {
        uint32_t k=((uint32_t)sum[j]<<16)|((uint32_t)sum[j+1]<<8)|sum[j+2];
        for(int b=18;b>=0;b-=6) *out++=alphabet[(k>>b)&63];
    }
    return 1;
}

static int regen(uint8_t *ro, size_t nr, uint8_t *sy, size_t ns, uint8_t *st, size_t nt) {
    static const uint8_t alphabet[]="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    unsigned nde=0,nty=0;
    size_t budget=nr;
    if(nr!=RA_N || ns!=RA_NS || nt!=RA_NT) return 0;
    for(size_t i=0;i<ns;i+=24) {
        uint8_t *s=sy+i;
        if (s[6]!=16 || s[7]) continue;
        uint32_t off=get32(s);
        if (off>nt-14 || memcmp(st+off,"type:",5)) continue;
        uint32_t at=get32(s+8)-RA_BASE, n=get32(s+16);
        if (at>nr || n>nr-at || get32(s+12)>ns/24 || get32(s+20)) return 0;
        uint8_t *h=st+off+5;
        if (off<=nt-15 && !memcmp(h,".AAAAAAAA",10)) {
            if(n>budget || !emit_name(ro+at,n,h+1))return 0;
            budget-=n;nde++;
        } else if(!memcmp(h,"AAAAA",5) && h[5]>='A' && h[5]<='P' && !h[8]) {
            if(n<48)return 0;
            const uint8_t *x=ro+at+16;
            uint64_t v=(uint64_t)x[0]<<28|(uint64_t)x[1]<<20|(uint64_t)x[2]<<12|(uint64_t)x[3]<<4|(h[5]-'A');
            for(unsigned j=0;j<6;j++) h[j]=alphabet[(v>>(30-6*j))&63];
            nty++;
        }
    }
    return nde==RA_NAMES && nty==RA_TYPES;
}

static int restore_types(int fd, elfhash t, uint8_t *sy, uint8_t *st) {
    if (t.s!=RA_SYM || t.t!=RA_STR) return 0;
    const uint32_t len=RA_N;
    uint8_t *ro=malloc(len);
    if(!ro)return 0;
    int ok=readall(fd,ro,len,RA_POS)
        && regen(ro,len,sy,t.ns,st,t.nt)
        && writeall(fd,st,RA_NT,t.t);
    free(ro);
    return ok;
}
