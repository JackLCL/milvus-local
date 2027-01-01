#pragma GCC push_options
#pragma GCC optimize ("O3")
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;
typedef uint32_t u32;
static inline u32 getw4(const u8*p){u32 w;memcpy(&w,p,4);return w;}
static inline void putw4(u8*p,u32 w){memcpy(p,&w,4);}
// Return a safe stride + optional address field. Fully deterministic on raw bytes.
// Never examine the immediate or displacement when determining the length.
static inline int shapes(const u8 *p,int *k,int *kind,int flags){
 int j=0,wide=0,x=4,m=0,imm=0,map=0,rex=0;
 while(j<5){
  u8 b=p[j];
  if(b>=0x40&&b<0x50){wide=b&8;rex=1;}
  else if(b==0x66)x=2;
  else if(b!=0xf3&&b!=0xf2&&b!=0xf0&&b!=0x64&&b!=0x65&&b!=0x67&&b!=0x2e&&b!=0x3e)break;
  ++j;
 }
 int a=p[j++];
 if(a==15){map=1;a=p[j++];if(a==0x38||a==0x3a){map=2+(a==0x3a);a=p[j++];}}
 else if(a==0xc5){map=1;j++;a=p[j++];}
 else if(a==0xc4||a==0x62){map=p[j]&3;j+=2+(a==0x62);a=p[j++];}
 if(map==1){
  if((a&0xf0)==0x80){*kind=3;*k=j;return j+4;}
  if((a>=0x30&&a<=0x37)||(a>=0xc8&&a<=0xcf)||a==5||a==7||a==11||a==0x77||a==0xa2)return j;
  m=1;imm=(a>=0x70&&a<=0x73)||a==0xa4||a==0xac||a==0xba||a==0xc2||a==0xc4||a==0xc5||a==0xc6;
 }else if(map){m=1;imm=map==3;}
 else if(a==0xe8||a==0xe9){*kind=1+(a==0xe9);*k=j;return j+4;}
 else if(a<0x40){m=(a&7)<4;imm=(a&7)==4?1:(a&7)==5?x:0;}
 else if(a>=0x80&&a<0x90){m=1;if(a<=0x83)imm=(a==0x81)?x:1;}
 else if((a>=0x70&&a<0x80)||(a>=0xb0&&a<0xb8)||a==0xeb||a==0x6a||a==0xa8||a==0xcd)return j+1;
 else if(a>=0xb8&&a<0xc0)return j+(wide?8:x);
 else if(a==0x68||a==0xa9)return j+x;
 else if(a==0xc2)return j+2;
 else if(a==0x63||a==0x69||a==0x6b||a==0xc0||a==0xc1||a==0xc6||a==0xc7||(a>=0xd0&&a<=0xd3)||(a>=0xd8&&a<=0xdf)||a==0xf6||a==0xf7||a>=0xfe){
  m=1;
  if(a==0x69||a==0xc7)imm=x;
  if(a==0x6b||a==0xc0||a==0xc1||a==0xc6)imm=1;
  if((a==0xf6||a==0xf7)&&!(p[j]&0x30))imm=a==0xf6?1:x;
 }
 if(m){
  int b=p[j++],mod=b>>6,reg=b&7;
  if(mod!=3&&reg==4){int s=p[j++];if(mod==0&&(s&7)==5)j+=4;}
  if(mod==1)j++;else if(mod==2)j+=4;
  else if(!mod&&reg==5){
   if((flags&2)||(!map&&rex&&(a==0x8d||a==0x8b||a==0x89))){*kind=4;*k=j;}
   j+=4;
  }
 }
 return j+imm;
}
static inline u32 norm(u32 x,u32 off,int enc,u32 lim,u32 skip){
 if(x+lim>=2*lim||x+skip<2*skip)return x;
 if(!skip)return ((x+(enc?off:-off)+lim)&(2*lim-1))-lim;
 u32 v=x-skip,len=2*(lim-skip);
 if(x+lim<lim)v+=2*lim;
 v=enc?(v+off)%len:(v+len-off%len)%len;
 return (v+skip+lim)%(2*lim)-lim;
}

static inline int hot_shape(const u8*p,int*k,int*kind){
 static const u8 a[256]={17,17,17,17,2,5,1,1,17,17,17,17,2,5,1,0,17,17,17,17,2,5,1,1,17,17,17,17,2,5,1,1,17,17,17,17,2,5,1,1,17,17,17,17,2,5,0,1,17,17,17,17,2,5,1,1,17,17,17,17,2,5,0,1,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,0,17,0,0,0,0,5,21,2,18,1,1,1,1,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,18,21,18,18,17,17,17,17,17,17,17,17,17,17,17,17,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,2,5,1,1,1,1,1,1,2,2,2,2,2,2,2,2,0,0,0,0,0,0,0,0,18,18,3,1,0,0,18,21,1,1,1,1,1,2,1,1,17,17,17,17,1,1,1,1,17,17,17,17,17,17,17,17,1,1,1,1,1,1,1,1,37,69,1,2,1,1,1,1,0,1,0,0,1,1,0,0,1,1,1,1,1,1,17,17};
 static const u8 b[256]={1,1,1,1,18,37,1,1,1,1,1,1,18,37,1,1,1,1,1,1,18,37,1,1,1,1,1,1,18,37,1,1,1,1,1,1,18,37,1,1,1,1,1,1,18,37,1,1,1,1,1,1,18,37,1,1,1,1,1,1,18,37,1,1,2,2,2,2,19,2,2,2,2,2,2,2,19,2,2,2,2,2,2,2,19,2,2,2,2,2,2,2,19,2,2,2,2,2,2,2,19,2,2,2,2,2,2,2,19,2,2,2,2,2,2,2,19,2,2,2,2,2,2,2,19,2,2,2,5,5,5,5,22,5,5,5,5,5,5,5,22,5,5,5,5,5,5,5,22,5,5,5,5,5,5,5,22,5,5,5,5,5,5,5,22,5,5,5,5,5,5,5,22,5,5,5,5,5,5,5,22,5,5,5,5,5,5,5,22,5,5,5,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1};
 unsigned rex=(p[0]&0xf0)==0x40;
 unsigned op=a[p[rex]];
 if(!op)return shapes(p,k,kind,2);
 if(op<16)return rex+op;
 if(op>=32){ *kind=op>>5;*k=rex+1;return rex+5; }
 unsigned r=b[p[rex+1]];
 if(r==37){ *kind=4;*k=rex+2;return rex+(op&15)+5;}
 if(r&16)return rex+(op&15)+(r&15)+((r==18&&(p[rex+2]&7)==5)?4:0);
 return rex+(op&15)+r;
}

#define MAXFIELDS 15
// All decisions precede the bytes that are removed into a separate column.
static inline int fallback_id(const u8*p,int*k,int*kind,u32 f){
 int step=hot_shape(p,k,kind);
 if(*kind || !(f&254))return step;
 int rex=(p[0]&0xf0)==0x40;
 u8 op=p[rex];
 int j=rex+1;
 if(((f&2)&&(op&0xf0)==0x70)||((f&4)&&op==0xeb)){
  *kind=5+(op==0xeb);*k=j;return step;
 }
 if((f&8192)&&((op>=0xb0&&op<0xb8)||op==0x6a||op==0xa8)&&step==j+1){*kind=13;*k=j;return step;}
 if((f&16384)&&((op&7)==5)&&op<0x40&&step==j+4){*kind=12;*k=j;return step;}
 if((f&128)&&op>=0xb8&&op<0xc0&&step==j+4){*kind=11;*k=j;return step;}
 if((f&32768)&&(op==0x66||op==0xf2||op==0xf3)){
  if((p[j]&0xf0)==0x40)j++;
  if(p[j++]!=15)return step;
  if(p[j]==0x38||p[j]==0x3a||(p[j]&0xf0)==0x80)return step;
  j++;
 }else if(op==15){
  if(p[j]>=0x80&&p[j]<=0x8f)return step;
  if(p[j]!=0xb6&&p[j]!=0xb7&&p[j]!=0xbe&&p[j]!=0xbf&&p[j]!=0xaf)return step;
  j++;
 }else if(!((op<=0x3f&&(op&7)<4)||(op>=0x80&&op<=0x8f)||op==0x63||op==0x69||op==0x6b||op==0xc6||op==0xc7||op==0xfe||op==0xff))return step;
 u8 b=p[j++];u8 m=b>>6,reg=b&7;
 if(m&&(m!=3)){
  int stack=reg==5;
  if(reg==4){stack=p[j++]==0x24;}
  int type=(stack?7:9)+(m==2);
  if((f&(1u<<(type-4)))&&j+(m==2?4:1)<=step){*kind=type;*k=j;return step;}
 }
 if((f&65536)&&(op==0x83||op==0xc6||op==0x6b)&&step>=j+1){*kind=14;*k=step-1;return step;}
 if((f&128)&&(op==0xc7||op==0x81||op==0x69)&&step>=j+4){*kind=12;*k=step-4;}
 return step;
}
static __attribute__((always_inline)) inline int identify(const u8*p,int*k,int*kind,u32 f){
 static const u8 a[256]={17,17,17,17,2,5,1,1,17,17,17,17,2,5,1,0,17,17,17,17,2,5,1,1,17,17,17,17,2,5,1,1,17,17,17,17,2,5,1,1,17,17,17,17,2,5,0,1,17,17,17,17,2,5,1,1,17,17,17,17,2,5,0,1,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,0,17,0,0,0,0,5,21,2,18,1,1,1,1,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,18,21,18,18,17,17,17,17,17,17,17,17,17,17,17,17,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,2,5,1,1,1,1,1,1,2,2,2,2,2,2,2,2,0,0,0,0,0,0,0,0,18,18,3,1,0,0,18,21,1,1,1,1,1,2,1,1,17,17,17,17,1,1,1,1,17,17,17,17,17,17,17,17,1,1,1,1,1,1,1,1,37,69,1,2,1,1,1,1,0,1,0,0,1,1,0,0,1,1,1,1,1,1,17,17};
 static const u8 b[256]={1,1,1,1,18,37,1,1,1,1,1,1,18,37,1,1,1,1,1,1,18,37,1,1,1,1,1,1,18,37,1,1,1,1,1,1,18,37,1,1,1,1,1,1,18,37,1,1,1,1,1,1,18,37,1,1,1,1,1,1,18,37,1,1,2,2,2,2,19,2,2,2,2,2,2,2,19,2,2,2,2,2,2,2,19,2,2,2,2,2,2,2,19,2,2,2,2,2,2,2,19,2,2,2,2,2,2,2,19,2,2,2,2,2,2,2,19,2,2,2,2,2,2,2,19,2,2,2,5,5,5,5,22,5,5,5,5,5,5,5,22,5,5,5,5,5,5,5,22,5,5,5,5,5,5,5,22,5,5,5,5,5,5,5,22,5,5,5,5,5,5,5,22,5,5,5,5,5,5,5,22,5,5,5,5,5,5,5,22,5,5,5,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1};

 unsigned rex=(p[0]&0xf0)==0x40;
 unsigned code=p[rex],op=a[code];
 if(!op)return fallback_id(p,k,kind,f);
 if(op<16)return rex+op;
 if(op>=32){*kind=op>>5;*k=rex+1;return rex+5;}
 unsigned m=p[rex+1],r=b[m];
 if(r==37){*kind=4;*k=rex+2;return rex+(op&15)+5;}
 unsigned step=rex+(op&15)+(r&15)+((r==18&&(p[rex+2]&7)==5)?4:0);
 if(((m>>6)==2 || ((f&8)&&(m>>6)==1)) && (code<0xc0||code==0xc6||code==0xc7||code>=0xfe)){
  unsigned sib=(m&7)==4;
  unsigned stack=sib?p[rex+2]==0x24:(m&7)==5;
  if((m>>6)==2 || stack){
   *kind=(m>>6)==1?7:(stack?8:10);*k=rex+2+sib;return step;
  }
 }
 if((code==0xc7||code==0x81||code==0x69)&&step>=rex+6){
  *kind=12;*k=step-4;
 }
 return step;
}
static inline unsigned width(int kind){return (kind==5||kind==6||kind==7||kind==9||kind>=13)?1:4;}
static inline unsigned group(int kind,int go,u32 flags){return kind==1 && (go^!!(flags&1)) ? 0:kind;}
static __attribute__((always_inline)) inline u32 pred(u32 v,u32 off,int kind,int enc,u32 f,u32 prev[]){
 if(kind==4&&(f&8388608)&&!enc)v=(v<<3)|(v>>29);
 if(kind<5){
  unsigned skip=(kind==2||kind==3)?((f&2048)?1024:(f&4096)?16384:4096):0;
  if(!enc&&((kind==2||kind==3)&&(f&256))){v+=prev[kind];prev[kind]=v;}
  v=norm(v,off,enc,0x10000000,skip);
  if(enc&&((kind==2||kind==3)&&(f&256))){u32 old=prev[kind];prev[kind]=v;v-=old;}
 }else if((kind>=7&&(f&512))||(kind==7&&(f&131072))||(kind==8&&(f&262144))||(kind==10&&(f&524288))||((kind==11||kind==12)&&(f&1048576))){
  if(enc){u32 old=prev[kind];prev[kind]=v;v-=old;}else {v+=prev[kind];prev[kind]=v;}
 }
 if((kind==8&&(f&2097152))||(kind==10&&(f&4194304))||(kind==4&&(f&8388608)&&enc))v=enc?(v>>3)|(v<<29):(v<<3)|(v>>29);
 return v;
}
// A reversible transform. Only encode a target by ordinal if it lands on
// a recognized boundary in the same 64 k-instruction window.
enum { WINDOW=65536 };
/* 16-bit columns in the original fixed-size row. Outliers are retained. */
static inline unsigned pack_mode(unsigned col,unsigned bytes,int go){
 if(bytes<32000)return 0;
 if((col==1&&!go)||(col==4&&go))return 1;
 if(go){
  if(col==8||col==10||col==11||col==12)return 2;
 }else{
  /* No narrow native stack columns. */
 }
 return 0;
}
static inline u32 hget(const u8*p){return (u32)p[0]+((u32)p[1]<<8);}
static inline int unpack_column(u8*src,u8*tmp,unsigned n,int mode){
 unsigned cnt=n/4;
 if(!mode)return 1;
 if(mode==1){
  u32 total=getw4(src),v=0;
  if(total>cnt || !total || total>2*65535u)return 0;
  unsigned pos=4+2*cnt,spill=pos+2*total;
  if(spill>n)return 0;
  for(u32 i=0;i<total;i++){
   u32 d=hget(src+pos+2*i);
   if(d==65535){
    if(spill+4>n)return 0;
    d=getw4(src+spill);spill+=4;
   }
   v+=d;putw4(tmp+4*i,v);
  }
  /* The packed indices precede the sorted table. Read into the
     first half of the temporary memory after the distinct values. */
  if(4*total+4*cnt>32u<<20)return 0;
  for(u32 i=0;i<cnt;i++){
   u32 r=hget(src+4+2*i);
   if(r==65535){
    if(spill+2>n)return 0;
    r+=hget(src+spill);spill+=2;
   }
   if(r>=total)return 0;
   putw4(tmp+4*total+4*i,getw4(tmp+4*r));
  }
  memcpy(src,tmp+4*total,n);
 }else{
  unsigned spill=2*cnt;
  for(unsigned i=0;i<cnt;i++){
   u32 v=hget(src+2*i);
   if(v==65535){
    if(spill+4>n)return 0;
    v=getw4(src+spill);spill+=4;
   }else{
    v=(u32)(int32_t)(int16_t)((v<<3)|(v>>13));v=(v>>3)|(v<<29);
   }
   putw4(tmp+4*i,v);
  }
  memcpy(src,tmp,n);
 }
 return 1;
}
static int unpack_columns(u8*src,u8*tmp,size_t n,const u32*counts,int go){
 unsigned pos=n;
 for(unsigned c=14;c>0;c--){
  unsigned bytes=counts[c];
  if(bytes>pos)return 0;
  pos-=bytes;
  int mode=pack_mode(c,bytes,go);
  if(mode&&(bytes>n/2||!unpack_column(src+pos,tmp,bytes,mode)))return 0;
 }
 return 1;
}

struct jumps {
  u32 addr[WINDOW], patch[WINDOW];
};
static int patch_jumps(u8 *dst, struct jumps*j, unsigned count,unsigned num){
 for(unsigned k=0;k<num;k++){
  u32 item=j->patch[k], t=item&65535;
  if(t>=count)return 0;
  u32 loc=j->addr[item>>16];
  if(loc&0x80000000u){
   u32 pos=(loc&0x7fffffff)+2;
   u32 v=(j->addr[t]&0x7ffffff)-pos;
   if(v+128u>255u)return 0;
   dst[pos-1]=(u8)v;
  }else{
   u32 start=loc&0x7ffffff, pos=start+(loc>>27);
   putw4(dst+pos-4,(j->addr[t]&0x7ffffff)-pos);
  }
 }
 return 1;
}
static __attribute__((always_inline)) inline int order_move(u8*src,u8*dst,size_t n,int go,u32 flags,u32 base,const u32*counts,int enc,struct jumps*j,const u32*ordmap){
 if(!enc&&!unpack_columns(src,dst,n,counts,go))return 0;
 size_t starts[MAXFIELDS+1],next[MAXFIELDS];starts[MAXFIELDS]=n;
 for(int g=MAXFIELDS-1;g>=1;g--){
  if(counts[g]>starts[g+1])return 0;
  next[g]=starts[g]=starts[g+1]-counts[g];
 }
 u32 prev[MAXFIELDS]={0};
 size_t i=0,h=0,pending=0;
 unsigned ord=0,num=0,wh=0;
 size_t split=starts[2]+counts[2]/2u;
 size_t side=split+counts[3]/2u;
 next[3]=split;
 if(enc)memset(dst+side,0,starts[4]-side);
 while(i+24<=n){
  if(ord==WINDOW){
   if(!enc){
    memcpy(dst+i-pending,src+h-pending,pending);
    pending=0;
    if(!patch_jumps(dst,j,ord,num))return 0;
   }
   wh+=WINDOW;ord=num=0;
  }
  if(!enc)j->addr[ord]=i;
  int k=0,kind=0;
  size_t step=identify(src+(enc?i:h),&k,&kind,flags);
  u32 cur=ord++;
  if(!kind){
   if(step>starts[1]-h)return 0;
   unsigned op=src[enc?i:h];
   if(step==2&&((op&0xf0)==0x70||op==0xeb)){
    if(enc){
     u32 dest=i+2+(int8_t)src[i+1];
     u32 t=dest<n?ordmap[dest]-wh:UINT32_MAX;
     u32 delta=t-ord;
     if(t>=WINDOW||delta+127>=255){
      if(side>=starts[4])return 0;
      dst[side++]=src[i+1];delta=128;
     }
     memcpy(dst+h-pending,src+i-pending,pending+1);dst[h+1]=delta;
     i+=2;h+=2;pending=0;continue;
    }
    int8_t delta=(int8_t)src[h+1];
    if(delta==-128){
     if(side>=starts[4])return 0;
     src[h+1]=src[side++];
    }else{
     u32 t=ord+delta;
     if(t>=WINDOW)return 0;
     j->addr[cur]|=0x80000000u;
     j->patch[num++]=(cur<<16)|t;
    }
   }
   i+=step;h+=step;pending+=step;continue;
  }
  unsigned len=width(kind),g=group(kind,go,flags);
  if((unsigned)k+len>step)return 0;
  size_t cb=step-(g?len:0);
  if(cb>starts[1]-h)return 0;
  size_t copy=pending+k;
  if(!enc&&copy<=16)memcpy(dst+i-pending,src+h-pending,16);
  else memcpy(dst+(enc?h:i)-pending,src+(enc?i:h)-pending,copy);
  if(kind==2||kind==3){
   size_t pos=next[g];next[g]+=2;
   if(pos+2>(kind==2?split:split+counts[3]/2u))return 0;
   u32 off=i+k+4;
   if(enc){
    u32 v=getw4(src+i+k);
    u32 dest=off+v;
    u32 t=dest<n?ordmap[dest]-wh:UINT32_MAX;
    u32 d=t-ord;
    if(t>=WINDOW||d+32767>=65535){
     if(side+4>starts[4])return 0;
     putw4(dst+side,pred(v,off+base,kind,1,flags,prev));side+=4;d=32768;
    }
    size_t pos0=starts[g]-(g==3?counts[2]/2:0),index=(pos-pos0)/2;
    dst[pos0+index]=d;dst[pos0+counts[g]/4+index]=d>>8;
   }else{
    size_t pos0=starts[g]-(g==3?counts[2]/2:0),index=(pos-pos0)/2;
    int16_t d=(int16_t)(src[pos0+index]|(src[pos0+counts[g]/4+index]<<8));
    if(d==-32768){
     if(side+4>starts[4])return 0;
     putw4(dst+i+k,pred(getw4(src+side),off+base,kind,0,flags,prev));side+=4;
    }else{
     u32 t=ord+d;
     if(t>=WINDOW)return 0;
     j->addr[cur]|=(k+4u)<<27;
     j->patch[num++]=(cur<<16)|t;
    }
   }
  }else{
   size_t pos=h+k;
   if(g){
    if(next[g]+len>starts[g+1])return 0;
    pos=next[g];next[g]+=len;
   }
   u32 v=0;
   if(len==1)v=src[enc?i+k:pos];else v=getw4(src+(enc?i+k:pos));
   v=pred(v,i+k+len+((flags&1024)?base:0),kind,enc,flags,prev);
   if(len==1)dst[enc?pos:i+k]=v;else putw4(dst+(enc?pos:i+k),v);
  }
  pending=step-k-len;h+=cb;i+=step;
 }
 if(n-i!=starts[1]-h)return 0;
 if(next[2]!=split||next[3]!=split+counts[3]/2u)return 0;
 for(int g=1;g<MAXFIELDS;g++)if(g!=2&&g!=3&&next[g]!=starts[g+1])return 0;
 memcpy(dst+(enc?h:i)-pending,src+(enc?i:h)-pending,n-i+pending);
 if(enc)return 1;
 return patch_jumps(dst,j,ord,num);
}
#define C2_CODE_COUNT 84
#ifdef C2_ENCODER
static u32 code_counts[84][17];
#else
#include "counts.h"
#endif
static int code_inverse(u8*p,size_t n,unsigned mode){
 if(mode<600||mode>=684||n>32u<<20)return 0;
 unsigned slot=mode-600;
 const u32 *t=code_counts[slot];
 if(n!=t[0])return 0;
 u8*q=malloc(n);
 if(!q)return 0;
 struct jumps *j=malloc(sizeof *j);
 if(!j){free(q);return 0;}
 int ok=slot<81 ? order_move(p,q,n,0,14714064,t[1],t+2,0,j,NULL)
                : order_move(p,q,n,1,6292696,t[1],t+2,0,j,NULL);
 free(j);
 if(ok)memcpy(p,q,n);
 free(q);return ok;
}

#pragma GCC pop_options
