// Offline exact matches, consuming immutable reference bytes only.
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#define MASK ((1u<<23)-1)
static uint32_t key(const uint8_t *p){
    uint64_t a,b;
    memcpy(&a,p,8); memcpy(&b,p+8,8);
    return ((a*0x9e3779b97f4a7c15ull)^(b*0x85ebca77c2b2ae63ull))>>41;
}
int scan(const uint8_t *ref,uint32_t n,const uint8_t *target,uint32_t z,uint32_t stride,uint32_t limit,uint32_t *offset,uint32_t*length){
    uint32_t *head=calloc(MASK+1,4),*prev=malloc((n/stride+1ull)*4);
    if(!head||!prev) return 0;
    for(uint32_t i=stride;i+16<=n;i+=stride){
        unsigned h=key(ref+i);
        prev[i/stride]=head[h];head[h]=i;
    }
    for(uint32_t i=0;i+16<=z;i++){
        uint32_t h=key(target+i);
        uint32_t max=(z-i>8192?8192:z-i);
        unsigned checks=0;
        for(uint32_t j=head[h];j&&checks<limit;j=prev[j/stride],checks++){
            if(memcmp(target+i,ref+j,16))continue;
            uint32_t k=16;
            while(k+16<=max && k+16<=n-j && !memcmp(target+i+k,ref+j+k,16))k+=16;
            while(k<max && k<n-j && target[i+k]==ref[j+k])++k;
            if(k>length[i]) {length[i]=k;offset[i]=j;}
            if(k==max)break;
        }
        if(length[i]>128) i+=length[i]-96;
    }
    free(prev);free(head);return 1;
}
