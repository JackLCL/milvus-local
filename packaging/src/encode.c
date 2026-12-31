#define C2_ENCODER
#include "opt_code.h"
#include <stdio.h>
static void put16(u8*d,u32 v){d[0]=v;d[1]=v>>8;}
static int compare32(const void*a,const void*b){
 u32 x=getw4(a),y=getw4(b);return (x>y)-(x<y);
}
static int pack_field(u8*src,u8*tmp,unsigned n,int mode){
 unsigned cnt=n/4;
 memset(tmp,0,n);
 if(mode==1){
  u8 *t=tmp+n;
  memcpy(t,src,n);
  qsort(t,cnt,4,compare32);
  u32 total=0;
  for(u32 i=0;i<cnt;i++){
   if(i&&getw4(t+4*i)==getw4(t+4*i-4))continue;
   putw4(t+4*total++,getw4(t+4*i));
  }
  if(total>2*65535u)return 0;
  unsigned pos=4+2*cnt,spill=pos+2*total;
  if(spill>n)return 0;
  putw4(tmp,total);
  u32 last=0;
  for(u32 i=0;i<total;i++){
   u32 v=getw4(t+4*i);
   u32 diff=v-last;
   last=v;
   if(diff>=65535){
    if(spill+4>n)return 0;
    putw4(tmp+spill,diff);spill+=4;diff=65535;
   }
   put16(tmp+pos+2*i,diff);
  }
  for(u32 i=0;i<cnt;i++){
   u8*target=bsearch(src+4*i,t,total,4,compare32);
   if(!target)return 0;
   u32 rank=(target-t)/4;
   if(rank>=65535){
    if(spill+2>n)return 0;
    put16(tmp+spill,rank-65535);spill+=2;rank=65535;
   }
   put16(tmp+4+2*i,rank);
  }
 }else{
  unsigned spill=cnt*2;
  for(unsigned i=0;i<cnt;i++){
   u32 v=getw4(src+4*i);
   u32 x=(v<<3)|(v>>29);
   u32 z=((x>>3)|(x<<13))&0xffffu;
   z=(z&8191u)|((x&7u)<<13);
   if(x+32768u>=65536u||z==65535){
    if(spill+4>n)return 0;
    putw4(tmp+spill,v);spill+=4;z=65535;
   }
   put16(tmp+2*i,z);
  }
 }
 memcpy(src,tmp,n);
 return 1;
}
static int pack_columns(u8*src,u8*tmp,size_t n,const u32*counts,int go){
 unsigned pos=n;
 for(unsigned c=14;c>0;c--){
  unsigned bytes=counts[c];pos-=bytes;
  int mode=pack_mode(c,bytes,go);
  if(mode&&(bytes>n/2||!pack_field(src+pos,tmp,bytes,mode))){
   fprintf(stderr,"cannot pack %d-%d %u\n",go,c,bytes);
   return 0;
  }
 }
 return 1;
}

#include <stdio.h>
int roundtrip(u8*src,u8*dst,size_t n,int go,u32 f,u32 base,unsigned slot,u32 *counts){
 if(slot>=84 || !n || n>(32u<<20))return 0;
 u32 *row=code_counts[slot];
 memset(row,0,sizeof(code_counts[0]));
 row[0]=n;
 row[1]=base;
 u32*tab=malloc(4*n);
 if(!tab)return 0;
 memset(tab,255,4*n);u32 ord=0;
 for(size_t i=0;i+24<=n;){
  int k=0,kind=0;int step=identify(src+i,&k,&kind,f);
  if(kind){
   unsigned c=group(kind,go,f);
   if(c)row[c+2]+=width(kind);
  }
  tab[i]=ord++;i+=step;
 }
 memcpy(counts,row,sizeof(code_counts[0]));
 int ok=order_move(src,dst,n,go,f,base,code_counts[slot]+2,1,NULL,tab);
 free(tab);
 if(!ok){fprintf(stderr,"Encoding failed %u\n",slot);return 0;}
 u8*q=malloc(n);if(!q)return 0;
 if(!pack_columns(dst,q,n,code_counts[slot]+2,go)){free(q);return 0;}
 memcpy(q,dst,n);
 ok=code_inverse(q,n,600+slot);
 if(!ok)fprintf(stderr,"Decoding failed %u\n",slot);
 else if(memcmp(q,src,n)){
  ok=0;
  for(size_t i=0;i<n;i++)if(q[i]!=src[i]){fprintf(stderr,"Mismatch slot %u at %zu expected %02x got %02x\n",slot,i,src[i],q[i]);break;}
 }
 free(q);
 return ok;
}
int inv(u8*p,size_t n,unsigned m){return code_inverse(p,n,m);}
