/* Reconstruct function metadata for pinned Linux arm64 3.0.8. All unsigned
 * deltas are modulo 2^32. Previous code regions and PC bytes are unchanged.
 * Delay final PC references until the companion pcdata stream is available. */
#include "dimensions.h"
static const uint8_t gr_order[8]={0,1,2,3,4,6,7,5};

static int gr_func(uint8_t *p, uint32_t n, uint32_t nf){
    if(n!=GR_FN || nf!=GR_NF)return 0;
    uint8_t *buf=calloc(GR_TAIL,1);
    uint32_t *seen=malloc(8*GR_NF*sizeof(uint32_t));
    int ok=0;
    if(!buf||!seen)goto done;
    uint32_t prior[8]={0}, size[8]={0};
    uint32_t pc=0,pos=8*GR_NF+8,name=0,cu=0,line=0;
    const uint8_t widths[26]={3,1,4,4,2,1,4,4,2,1,3,3,3,3,3,3,3,3,4,4,4,4,4,4,4,4};
    for(uint32_t i=0;i<GR_NF;i++){
        uint32_t col[26]={0},cursor=i;
        for(uint32_t j=0;j<26;j++){
            for(unsigned h=0;h<widths[j];h++){
                col[j]|=(uint32_t)p[cursor]<<(8*h);
                cursor+=GR_NF;
            }
        }
        uint32_t span=col[0],pad=col[1],np=col[5],nd=col[9];
        if(np>5 || nd>8 || span>GR_MAX_LEN || 4*span+pad==0 || 4*span+pad>GR_TEXT-pc)goto done;
        uint32_t next=pos+8*((12+np+nd)/2);
        if(next>GR_TAIL)goto done;
        uint8_t *r=buf+pos;
        put32(buf+8*i,pc);
        put32(buf+8*i+4,pos);
        pc+=4*span+pad;
        pos=next;
        put32(r,span); /* restored to entry offset after PC reconstruction */
        put32(r+4,name+=col[2]); put32(r+8,col[3]); put32(r+12,col[4]);
        put32(r+28,np); put32(r+32,cu+=col[6]); put32(r+36,line+=col[7]);
        put32(r+40,col[8]+(nd<<24));
        for(unsigned j=0;j<8;j++){
            uint32_t t=gr_order[j];
            if(t<3+np) put32(r+(t<3?16+4*t:44+4*(t-3)),col[10+j]);
            else if(col[10+j])goto done;
        }
        for(unsigned j=0;j<8;j++){
            uint32_t v=col[18+j],*a=seen+GR_NF*j;
            if(j>=nd){if(v)goto done;continue;}
            if(!v)v=UINT32_MAX;
            else if(v>>31){
                uint32_t d=(v&0x40000000u)?v:(v&0x7fffffffu);
                v=prior[j]+=d;
                if(v>=GR_BUCKET-GR_TAIL)goto done;
                a[size[j]++]=v;
            }else{
                if(v>size[j])goto done;
                v=a[v-1];
            }
            put32(r+44+4*(np+j),v);
        }
    }
    if(pc!=GR_TEXT || pos!=GR_TAIL)goto done;
    put32(buf+8*GR_NF,pc);
    uint32_t idx=0,base=0;
    for(uint32_t j=0;j<GR_FC*16;j++){
        if (j*256u >= GR_TEXT) break;
        if (GR_BUCKET+20*(j/16)+4+j%16 >= GR_FN) goto done;
        uint8_t *r=p+GR_BUCKET+20*(j/16);
        while(idx+1<GR_NF && get32(buf+(idx+1)*8)<=256*j)++idx;
        if(!(j%16))put32(r,base=idx);
        if(idx-base>255)goto done;
        r[4+j%16]=(uint8_t)(idx-base);
    }
    memcpy(p,buf,GR_TAIL);
    ok=1;
done:
    free(seen);free(buf);return ok;
}

typedef struct {uint32_t start,used,cap;} gr_cell;
static int gr_join(int fd,const row *ranges,size_t nr){
    row fn={0}; uint32_t v[12]={0},split[12]={0},d[12]={0},end[12]={0};
    uint32_t first=0,n=0;int prev=-1;
    for(size_t i=0;i<nr;i++){
        row r=ranges[i];
        if(r.mode>=1000){
            if(fn.n || r.mode!=(GO_PREDICTED|(1000+GR_NF)))return 0;
            fn=r;
        }
        if(r.mode<40||r.mode>51)continue;
        int t=(int)r.mode-40;
        if(!r.n||t<=prev)return 0;
        if(prev<0)first=r.p;
        if(r.p!=first+n || r.n>GR_PCT-n)return 0;
        v[t]=n;n+=r.n;split[t]=d[t]=n;
        if(i+1<nr&&ranges[i+1].mode==0&&ranges[i+1].p==first+n){
            if(ranges[i+1].n>GR_PCT-n)return 0;
            n+=ranges[i+1].n;
        }
        end[t]=n;prev=t;
    }
    /* Plain archives have neither function records nor PC rows. A partial pair is invalid. */
    if(prev<0 && !fn.n)return 1;
    if(n!=GR_PCT || fn.n!=GR_FN || fn.p!=first+n || split[10]-v[10]!=1 || end[10]!=n)return 0;
    uint8_t *b=malloc(GR_FN), *in=malloc(GR_PCT), *out=malloc(GR_PCT);
    uint32_t *map=calloc(GR_MAX_LEN+1,sizeof(uint32_t)),*slots=malloc(GR_UNIQUE*sizeof(uint32_t));
    gr_cell *table=calloc(65536*8,sizeof(gr_cell));
    int ok=0;
    if(!b||!in||!out||!map||!slots||!table||!readall(fd,b,GR_FN,fn.p)||!readall(fd,in,n,first))goto done;
    uint32_t groups=0,total=0,next=8*GR_NF+8;
    for(uint32_t i=0;i<GR_NF;i++){
        uint32_t off=get32(b+8*i+4);
        if(off!=next || off>GR_TAIL-44)goto done;
        const uint8_t *r=b+off;
        uint32_t span=get32(r),np=get32(r+28);
        if(span>GR_MAX_LEN || np>5 || GR_TAIL-off<44+4*np)goto done;
        next=off+8*((12+np+(get32(r+40)>>24))/2);
        if(!map[span]){if(++groups>=65536)goto done;map[span]=groups;}
        gr_cell *h=table+8*map[span];
        for(unsigned t=0;t<3+np;t++){
            uint32_t a=get32(r+(t<3?16+4*t:44+4*(t-3)));
            if(a==1)h[t].cap++;
        }
    }
    for(uint32_t i=8;i<8*(groups+1);i++){
        table[i].start=total;
        total+=table[i].cap;
    }
    if(next!=GR_TAIL || total!=GR_UNIQUE)goto done;
    out[0]=in[v[10]++];if(out[0])goto done;
    uint32_t dest=1;
    for(uint32_t i=0;i<GR_NF;i++){
        uint8_t *r=b+get32(b+8*i+4);
        uint32_t span=get32(r),np=get32(r+28);
        gr_cell *h=table+8*map[span];
        put32(r,get32(b+8*i));
        for(unsigned j=0;j<8;j++){
            uint32_t t=gr_order[j];
            if(t>=3+np)continue;
            uint8_t *slot=r+(t<3?16+4*t:44+4*(t-3));
            uint32_t a=get32(slot);
            if(!a)continue;
            if(a>1){
                uint32_t ix=(a-2)&65535u, tag=(a-2)>>16;
                if(tag>8)goto done;
                gr_cell *ref=&h[tag?tag-1:t];
                if(ix>=ref->used)goto done;
                put32(slot,slots[ref->start+ix]);continue;
            }
            if(h[t].used>=h[t].cap)goto done;
            slots[h[t].start+h[t].used++]=dest;
            put32(slot,dest);
            uint32_t remain=span;
            do{
                uint32_t c;
                do{
                    if(v[t]>=split[t] || dest>=n)goto done;
                    out[dest++]=c=in[v[t]++];
                }while(c&128);
                if(v[t]>=split[t])goto done;
                if(!in[v[t]]){
                    if(!remain || n-dest<2u+(remain>=128)+(remain>=16384))goto done;
                    do{
                        out[dest++]=(remain&127)|(remain>=128?128:0);
                        remain>>=7;
                    }while(remain);
                    v[t]++;out[dest++]=0;break;
                }
                uint32_t x=0,shift=0;
                do{
                    if(d[t]>=end[t] || dest>=n || shift>14)goto done;
                    out[dest++]=c=in[d[t]++];
                    x|=(c&127)<<shift;shift+=7;
                }while(c&128);
                if(!x || x>=remain)goto done;
                remain-=x;
            }while(1);
        }
    }
    if (GR_PAD >= 8 || n < GR_PAD || dest != n - GR_PAD ||
        end[10] - split[10] != GR_PAD) goto done;
    memset(out + dest, 0, GR_PAD);
    for(unsigned t=0;t<12;t++){
        if(v[t]!=split[t])goto done;
        while(d[t]<end[t])if(in[d[t]++])goto done;
    }
    if(!restore_lines(out,n,b,GR_FN,GR_NF))goto done;
    ok=writeall(fd,out,n,first)&&writeall(fd,b,GR_TAIL,fn.p);
done:
    free(map);free(slots);free(table);free(b);free(in);free(out);return ok;
}
