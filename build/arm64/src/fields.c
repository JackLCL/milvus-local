#include "xfrm.c"
#include "word.h"
#include "go_names.h"
#include "lsda.h"
static int rows(uint8_t*p,size_t n,int stride,uint32_t delta,int enc){
 size_t count=n/stride;
 if(!count||stride%4||stride>64)return 1;
 uint8_t*buf=malloc(stride*count);if(!buf)return 0;
 for(int j=0;j<stride;j+=4){
  uint32_t prev=0;
  for(size_t i=0;i<count;i++){
   uint8_t *a=p+i*stride+j,*b=buf+i+j*count;
   if(enc){
    uint32_t x=get32(a), d=(delta&(1u<<(j/4)))?x-prev:x;
    prev=x;for(int k=0;k<4;k++)b[k*count]=d>>(8*k);
   }else{
    uint8_t *out=buf+i*stride+j,*src=p+i+j*count;
    uint32_t x=0;
    for(int k=0;k<4;k++)x|=(uint32_t)src[k*count]<<(8*k);
    if(delta&(1u<<(j/4)))x+=prev;
    put32(out,x);prev=x;
   }
  }
 }
 memcpy(p,buf,stride*count);free(buf);return 1;
}
static int gopc(uint8_t*p,size_t n,uint32_t nf,int enc){
 if(!nf||nf>n/8||n%4||n>(32u<<20))return 0;
 if(!enc&&!rows(p,8*nf,8,3,0))return 0;
 uint32_t start=get32(p+4);
 if(start>n||start<8*nf+4||start%4)return 0;
 uint32_t *offs=malloc((nf+1)*sizeof(uint32_t));
 uint8_t *buf=malloc(n-start);
 if(!offs||!buf){free(offs);free(buf);return 0;}
 for(uint32_t i=0;i<nf;i++)offs[i]=get32(p+i*8+4);
 offs[nf]=n;
 for(uint32_t i=0;i<nf;i++)if(offs[i]>n||offs[i]%4||offs[i+1]<offs[i]+44)goto fail;
 size_t cursor=0;
 for(int j=0;j<24;j++){
  uint32_t prev=0;
  size_t count=0;
  for(uint32_t i=0;i<nf;i++)count+=(offs[i]+4*j+4<=offs[i+1]);
  for(uint32_t i=0,h=0;i<nf;i++){
   if(offs[i]+4*j+4>offs[i+1])continue;
   uint32_t off=offs[i]+4*j;
   int delta=(j<=1||(j>=4&&j<=6)||j==8);
   if(enc){
    uint32_t x=get32(p+off),d=delta?x-prev:x;prev=x;
    for(int k=0;k<4;k++)buf[cursor+h+k*count]=d>>(8*k);
   }else{
    uint32_t x=0;
    for(int k=0;k<4;k++)x|=(uint32_t)p[start+cursor+h+k*count]<<(8*k);
    if(delta)x+=prev;
    put32(buf+off-start,x);prev=x;
   }
   h++;
  }
  cursor+=4*count;
 }
 for(uint32_t i=0;i<nf;i++){
  uint32_t off=offs[i]+96;
  if(off>=offs[i+1])continue;
  uint32_t size=offs[i+1]-off;
  if(enc)memcpy(buf+cursor,p+off,size);
  else memcpy(buf+off-start,p+start+cursor,size);
  cursor+=size;
 }
 if(cursor!=n-start)goto fail;
 memcpy(p+start,buf,cursor);free(buf);free(offs);
 return !enc||rows(p,8*nf,8,3,1);
fail:
 free(offs);free(buf);return 0;
}
// FDE pc and CIE references tend to grow together.
static void unwind(uint8_t*p,size_t n,int enc){
 uint32_t prev=0;
 for(size_t i=0;i+16<=n;){
  uint32_t l=get32(p+i);
  if(l<12||l+4ull>n-i)break;
  if(get32(p+i+4)){
   uint32_t v=get32(p+i+8),x=enc?v-prev:v+prev;
   put32(p+i+8,x);prev=enc?v:x;
  }
  i+=l+4u;
 }
}
// Restore GNU hash from the retained .dynsym and .dynstr sections.
int rebuild(uint8_t*g,size_t ng,const uint8_t*ds,size_t ns,const uint8_t*dt,size_t nt){
 if(ng<16||ns%24||ns>(32u<<20)||nt>(32u<<20))return 0;
 uint32_t b=get32(g),i=get32(g+4),bl=get32(g+8),shift=get32(g+12);
 if(!b||!bl||i>ns/24||shift>=32||ng!=16+8ull*bl+4ull*b+4*(ns/24-i))return 0;
 memset(g+16,0,ng-16);
 uint8_t*bucket=g+16+8*bl,*chain=bucket+4*b;
 uint32_t prev=~0u;
 size_t budget=nt*16;
 for(uint32_t j=i;j<ns/24;j++){
  uint32_t k=get32(ds+24*j),h=5381;
  for(;k<nt&&dt[k];k++){
   if(budget--==0)return 0;
   h=h*33+dt[k];
  }
  if(k>=nt)return 0;
  uint32_t pos=h%b;
  if(pos!=prev){
   if(j>i)chain[4*(j-i-1)]|=1;
   put32(bucket+4*pos,j);prev=pos;
  }
  uint8_t*bloom=g+16+8*((h/64)%bl);
  bloom[(h>>3)&7]|=1u<<(h&7);
  bloom[((h>>shift)>>3)&7]|=1u<<((h>>shift)&7);
  put32(chain+4*(j-i),h&~1u);
 }
 if(i<ns/24)chain[4*(ns/24-i-1)]|=1;
 return 1;
}
// Encode each FDE's CIE pointer and PC relative to the section, then
// difference adjacent PCs and LSDA values. Preserve the CIE and tail bytes.
// Lengths are first so we can validate the complete directory before decoding.
static int frames(uint8_t*p,size_t n,int enc) {
 if(n<20||n>(32u<<20))return 0;
 size_t off=0,count=0;
 while(off+16<=n) {
  uint32_t len=get32(p+(enc?off:count*4));
  if(len<12||len>n-off-4)return 0;
  off+=len+4;count++;
 }
 if(off!=n-4||!count)return 0;
 uint8_t *buf=malloc(n);
 if(!buf)return 0;
 uint32_t pc=0,lsda=0;
 size_t tail=count*16;
 off=0;
 for(size_t i=0;i<count;i++) {
  uint8_t *record=(enc?p:buf)+off,*col=(enc?buf:p)+4*i;
  size_t len=get32(enc?record:col);
  uint32_t cie=0,pointer=0,span=0;
  if(enc) {
   cie=get32(record+4);pointer=get32(record+8);span=get32(record+12);
   put32(col,len);
   // Zero for a CIE; otherwise a bijective difference from off+4.
   put32(col+4*count,cie?(uint32_t)off+5-cie:0);
   if(cie && cie>off+4){free(buf);return 0;}
   put32(col+8*count,cie?pointer+off-pc:pointer);
   put32(col+12*count,span);
  }else{
   uint32_t c=get32(col+4*count);
   if(c>off+4){free(buf);return 0;}
   cie=c?(uint32_t)off+5-c:0;
   pointer=get32(col+8*count);
   if(cie)pointer+=pc-off;
   span=get32(col+12*count);
   put32(record,len);put32(record+4,cie);put32(record+8,pointer);put32(record+12,span);
  }
  if(cie)pc=pointer+off+span;
  uint8_t *aug=(enc?buf:p)+tail;
  if(enc)memcpy(aug,record+16,len-12);
  else memcpy(record+16,aug,len-12);
  if(cie && len>=17 && record[16]==4){
    uint32_t v;
    if(enc){
       v=get32(record+17)+off;
       put32(aug+1,v-lsda);
    }else{
       v=get32(aug+1)+lsda;
       put32(record+17,v-off);
    }
    lsda=v;
  }
  off+=len+4;tail+=len-12;
 }
 memcpy(p,buf,n-4);free(buf);
 return 1;
}

// Undo the transport-only sorting of .dynsym. Within each bucket, original
// order is recorded in the otherwise-zero top word of st_value. Unhashed
// entries at the front always stay in place. No rows or strings are dropped.
#include "sym.h"
#include "sym_pc.h"
int restore_dynsym(uint8_t *g,size_t ng,uint8_t *s,size_t ns,
                   const uint8_t *st,size_t nt,const uint8_t *fn,uint32_t nf){
 return restore_pcs(s,ns,fn,nf) && restore_name_ids(g,ng,s,ns,st,nt);
}

static int sort_symbols(uint8_t *g,size_t ng,uint8_t *ds,size_t ns,const uint8_t *dt,size_t nt,uint32_t *ranks){
 if(ng<=16||!ns||ns%24||ns>(32u<<20)||nt>(32u<<20))return 0;
 uint32_t buckets=get32(g),first=get32(g+4),count=ns/24;
 if(!buckets||buckets>(ng-16)/4 || first>=count)return 0;
 uint8_t *starts=g+16;
 memset(starts,0,4*buckets);
 uint32_t *dest=malloc(sizeof(*dest)*count);
 if(!dest)return 0;
 size_t budget=nt*16;
 for(uint32_t j=first;j<count;j++){
   uint32_t k=get32(ds+24*j),h=5381;
   for(;k<nt&&dt[k];k++){
    if(!budget--)goto invalid;
    h=h*33+dt[k];
   }
   if(k>=nt)goto invalid;
   dest[j]=h%buckets;
   uint8_t *c=starts+dest[j]*4;
   put32(c,get32(c)+1);
 }
 uint32_t offset=first;
 for(uint32_t b=0;b<buckets;b++){
   uint32_t n=get32(starts+4*b);
   put32(starts+4*b,offset);offset+=n;
 }
 for(uint32_t j=first;j<count;j++){
    uint32_t b=dest[j];
    uint32_t start=get32(starts+4*b),end=b+1<buckets?get32(starts+4*b+4):count;
    uint32_t rank=get32(ds+24*j+12);
    if(rank>=end-start)goto invalid;
    dest[j]=start+rank;
    put32(ds+24*j+12,0);
 }
 if(ranks){
   if(!first)goto invalid;
   for(uint32_t i=0;i<first;i++)ranks[i]=i;
   for(uint32_t i=first;i<count;i++)ranks[i]=dest[i];
 }
 for(uint32_t j=first;j<count;j++){
    while(dest[j]!=j){
      uint32_t k=dest[j];
      if(dest[k]==k)goto invalid;
      dest[j]=dest[k];dest[k]=k;
      uint8_t tmp[24];
      memcpy(tmp,ds+24*j,24);memcpy(ds+24*j,ds+24*k,24);memcpy(ds+24*k,tmp,24);
    }
 }
 free(dest);return 1;
invalid:
 free(dest);return 0;
}

int order_symbols(uint8_t *g,size_t ng,uint8_t *ds,size_t ns,const uint8_t *dt,size_t nt){
 return sort_symbols(g,ng,ds,ns,dt,nt,NULL);
}

// Reuse the standard string ordinal decoder and expose each sorted
// symbol's original position for the paired native relocation table.
int native_order(uint8_t *g,size_t ng,uint8_t *s,size_t ns,const uint8_t *t,size_t nt,uint32_t *ranks){
 return ranks && restore_name_ids(g,ng,s,ns,t,nt) && sort_symbols(g,ng,s,ns,t,nt,ranks);
}

// Identical E8 and RIP normalization to mode 5. Move only RIP operands
// to the end of the same row, last operand first. No boundary markers.
static int rip_split(uint8_t *p,size_t n,int enc,int far_jumps){
 if(n>(32u<<20))return 0;
 if(n<7)return 1;
 uint8_t *q=malloc(n);
 if(!q)return 0;
 size_t h=0,t=n,i=0;
 while(i<n){
  size_t a=enc?i:h;
  unsigned k=0;
  if(i+7<=n){
   if(p[a]==0xe8 || (far_jumps && p[a]==0xe9))k=1;
   else if((p[a]&0xf0)==0x40 && (p[a+1]==0x8d||p[a+1]==0x8b||p[a+1]==0x89)
       && (p[a+2]&0xc7)==5) k=3;
  }
  if(!k){q[enc?h:i]=p[a];i++;h++;continue;}
  memcpy(q+(enc?h:i),p+a,k);
  i+=k;h+=k;
  if(k==3)t-=4;
  size_t d=k==3?t:h;
  uint32_t x=get32(p+(enc?i:d)),off=i+4;
  if(k==1 && p[a]==0xe9){
   // Rotate only the range excluding short relative displacements.
   const uint32_t lim=0x10000000u,skip=4096u,len=2*(lim-skip);
   if(x+lim<2*lim && x+skip>=2*skip) {
    uint32_t v=x-skip;
    if(x+lim<lim)v+=2*lim;
    v=enc?(v+off)%len:(v+len-off)%len;
    x=(v+skip+lim)%(2*lim)-lim;
   }
  }else if(((x+0x10000000u)&0xe0000000u)==0){
   x=(x+(enc?off:-off))&0x1fffffffu;
   x=(x^0x10000000u)-0x10000000u;
  }
  put32(q+(enc?d:i),x);
  i+=4;if(k==1)h+=4;
 }
 memcpy(p,q,n);free(q);return 1;
}

#include "arm.h"
int trans(uint8_t*p,size_t n,int mode,int enc){
 if(mode>=1000)return gopc(p,n,mode-1000,enc);
 switch(mode){
  case 0:return 1;
  case 70:arm64_code(0,enc,p,n);return 1;
  case 57:return !enc && restore_go_names(p,n);
  case 58:return !enc;
  case 56:return !enc && restore_words(p,n);
  case 37:case 38:return rip_split(p,n,enc,mode==38);
  case 5:bcj(p,n,mode,enc);return 1;
  case 20:return rows(p,n,24,0,enc);
  case 21:return rows(p,n,24,17,enc);
  case 22:return n>=12&&rows(p+12,n-12,8,3,enc);
  case 23:unwind(p,n,enc);return 1;
  case 60:return lsda(p,n,enc,23);
  case 39:return !enc;
  case 32:case 24:return rows(p,n,8,0,enc);
  case 25:return rows(p,n,4,1,enc);
  case 26:return rows(p,n,8,1,enc);
  case 29:return rows(p,n,24,4,enc);
  case 59:return !enc && n && !(n%24) && rows(p,n,24,0,0);
  case 62:case 63:case 30:return rows(p,n,24,5,enc);
  case 31:return rows(p,n,24,0,enc);
  case 28:return frames(p,n,enc);
  case 27:return rows(p,n,4,0,enc);
  default:return 0;
 }
}
