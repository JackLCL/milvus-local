#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
static inline uint32_t get32(const uint8_t *p){uint32_t x;memcpy(&x,p,4);return x;}
static inline void put32(uint8_t *p,uint32_t x){memcpy(p,&x,4);}
static void bcj(uint8_t *p,size_t n,int mode,int enc) {
 for(size_t i=0;i+7<=n;){
  uint8_t b=p[i]; int k=0;
  if((mode&1)&&b==0xe8)k=1;
  else if((mode&2)&&b==0xe9)k=1;
  else if((mode&4)&&(b&0xf0)==0x40 && (p[i+1]==0x8d||p[i+1]==0x8b||p[i+1]==0x89) && (p[i+2]&0xc7)==5)k=3;
  else if((mode&8)&&b==0x0f&&(p[i+1]&0xf0)==0x80)k=2;
  if(!k){i++;continue;}
  uint32_t a=get32(p+i+k);
  uint32_t off=(uint32_t)i+k+4;
  if(((a+0x10000000u)&0xe0000000u)!=0){i+=k+4;continue;}
  uint32_t v=(a+(enc?off:-off))&0x1fffffffu;
  put32(p+i+k,(v^0x10000000u)-0x10000000u);
  i+=k+4;
 }
}
#ifdef STANDALONE
int main(int argc,char**argv){
 uint8_t* b=malloc(1<<27);size_t n=fread(b,1,1<<27,stdin);bcj(b,n,atoi(argv[1]),argc==2);fwrite(b,1,n,stdout);
}
#endif
