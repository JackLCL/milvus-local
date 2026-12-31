// Restore two original Jieba dictionaries including the infrequent extra
// entry in the smaller dictionary. Only their transport encoding is shared.
static int restore_words(uint8_t *p,size_t n) {
    const size_t at=1143816, len=8583143, lo=12532125, small=5071843;
    if(n!=20294528)return 0;
    const uint8_t *hdr=p+at;
    if(get32(hdr)!=at||get32(hdr+4)!=len||get32(hdr+8)!=lo||get32(hdr+12)!=small)return 0;
    uint64_t count=get32(hdr+16),nw=get32(hdr+20),nf=get32(hdr+24),nt=get32(hdr+28);
    uint32_t index=get32(hdr+32),xlen=get32(hdr+36);
    if(!count||!xlen||40ull+xlen+2*count+nw+nf+nt>len||xlen>small||index>=count)return 0;
    uint8_t *tmp=malloc(len);
    if(!tmp)return 0;
    memcpy(tmp,p+at,len);
    uint8_t *extra=tmp+40,*mask=extra+xlen,*lens=mask+count,*freq=lens+count,
            *tags=freq+nf,*words=tags+nt;
    size_t selected=0,ix=0,s=0,f=0,t=0,w=0,last=0;
    int ok=0;
    uint8_t prefix[32*3]={0},sizes[32]={0};
    for(unsigned i=0;i<count;i++) {
        unsigned pre=lens[i]>>4,chars=lens[i]&15;
        if(pre>last||chars+pre>30||2*chars>nw-w||mask[i]>1)goto end;
        unsigned width=sizes[pre];
        for(unsigned k=0;k<chars;k++){
            unsigned c=words[w]+256u*words[w+1];w+=2;
            if(c<128)prefix[width++]=c;
            else {
                if(c<2048)prefix[width++]=192+(c>>6);
                else {
                    prefix[width++]=224+(c>>12);
                    prefix[width++]=128+((c>>6)&63);
                }
                prefix[width++]=128+(c&63);
            }
            sizes[pre+k+1]=width;
        }
        last=pre+chars;
        size_t begin=ix;
        if(width+1>len-ix)goto end;
        memcpy(p+at+ix,prefix,width);ix+=width;p[at+ix++]=' ';
        do { if(f>=nf||ix==len)goto end; p[at+ix++]=freq[f++]; }while(freq[f-1]!=' ');
        do { if(t>=nt||ix==len)goto end; p[at+ix++]=tags[t++]; }while(tags[t-1]!=' ');
        p[at+ix-1]='\n';
        if(mask[i]) {
            if(selected==index) {
                if(xlen>small-s)goto end;
                memcpy(p+lo+s,extra,xlen);s+=xlen;
            }
            selected++;
            if(ix-begin>small-s)goto end;
            memcpy(p+lo+s,p+at+begin,ix-begin);s+=ix-begin;
        }
    }
    ok=(s==small && ix==len && w==nw && t==nt && f==nf);
end:
    free(tmp);
    return ok;
}
