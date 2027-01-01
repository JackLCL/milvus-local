// Shared by the build-time encoder and the installer. The producer checks
// the entire regenerated EH index against the original before omitting it.
static int cmp_fde(const void *a, const void *b) {
    int32_t x=(int32_t)get32(a), y=(int32_t)get32(b);
    if(x!=y) return x<y ? -1 : 1;
    x=(int32_t)get32((const uint8_t*)a+4);
    y=(int32_t)get32((const uint8_t*)b+4);
    return (x>y)-(x<y);
}
int frame_index(const uint8_t *buf, uint32_t frame_len, uint8_t *idx,
                uint32_t header_len, uint32_t delta) {
    if(header_len<20 || (header_len-12)%8) return 0;
    int ok=1;
    uint32_t end=header_len-12, out=0, p=0;
    int ordered=1;
    while(ok && frame_len-p>=12){
        uint32_t len=get32(buf+p);
        if(len<12 || len>frame_len-p-4) {ok=0;break;}
        if(get32(buf+p+4)){
            if(out>=end){ok=0;break;}
            uint32_t off=delta+p;
            put32(idx+out,off+8+get32(buf+p+8));
            put32(idx+out+4,off);
            if(out && cmp_fde(idx+out-8,idx+out)>0) ordered=0;
            out+=8;
        }
        p+=4+len;
    }
    ok=ok && out==end;
    if(ok && !ordered) qsort(idx,out/8,8,cmp_fde);
    return ok;
}

// Input and output are exactly n bytes long. Keep the call-site length and
// all ULEB continuation bits. Only recognize two common LSDA header patterns.
// Header detection need not be complete, it just has to be reversible.
static int read_var(const uint8_t *p, uint32_t n, uint32_t *pos, uint32_t *value) {
    uint32_t v=0;
    for(unsigned k=0;k<4 && *pos<n;k++) {
        uint8_t b=p[(*pos)++];
        v|=(uint32_t)(b&127)<<(7*k);
        if(b<128) { *value=v; return 1; }
    }
    return 0;
}
static void column_delta(uint8_t *p,uint32_t n,int enc,unsigned opt) {
    uint32_t prev=0,span=0,land=0,a=0;
    while(a<n) {
        uint32_t off[5],v[4];
        off[0]=a;
        for(int i=0;i<4;i++){
            if(!read_var(p,n,&a,v+i))return;
            off[i+1]=a;
        }
        for(int k=0;k<=2;k+=2){
            uint32_t mask=(1u<<(7*(off[k+1]-off[k])))-1;
            uint32_t ref=k?land:prev;
            if(k==0 && (opt&1)) ref+=span;
            if(k && (opt&2) && !ref) ref=v[0]+v[1];
            uint32_t x=v[k], y=(x+(enc?-ref:ref))&mask;
            if(k && (opt&4)) {
                ref%=mask;
                y=x?(x-1+(enc?mask-ref:ref))%mask+1:0;
            }
            if(k && (opt&8) && off[3]-off[2]==1) y=x;
            for(uint32_t i=off[k];i<off[k+1];i++){
                p[i]=(p[i]&128)|(y&127);
                y>>=7;
            }
            if(!enc) v[k]=0;
            if(!enc) {
                uint32_t t=off[k];
                if(!read_var(p,off[k+1],&t,v+k))return;
            }
        }
        prev=v[0];span=v[1];
        if(v[2]||!(opt&16)) land=v[2];
    }
}
static int lsda(uint8_t *p, uint32_t n,int enc,unsigned opt){
    if(!n || n>(32u<<20))return 0;
    int split=(opt&32)!=0;
    uint8_t *buf=split?malloc(n):p;
    if(!buf)return 0;
    uint32_t r=0,h=0,t=n;
    while(r<n){
        uint32_t i=(enc||!split)?r:h, end=(enc||!split)?n:t, j=i+2, len=0, tmp;
        int hit=end-i>=4 && p[i]==255 &&
           (p[i+1]==255 || (p[i+1]==155 && read_var(p,end,&j,&tmp))) &&
           j<end && p[j++]==1 && read_var(p,end,&j,&len) && len<=end-j;
        if(!hit){
            if(split) buf[enc?h:r]=p[i];
            r++;h++;continue;
        }
        uint32_t head=j-i;
        if(split) {
            memcpy(buf+(enc?h:r),p+i,head);
            t-=len;
            memcpy(buf+(enc?t:r+head),p+(enc?r+head:t),len);
        }
        column_delta(buf+(split&&enc?t:r+head),len,enc,opt);
        r+=head+len;h+=head;
    }
    if(split) {memcpy(p,buf,n);free(buf);}
    return 1;
}
