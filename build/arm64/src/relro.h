// Mode 32. For aligned R_AARCH64_RELATIVE placements whose original bytes
// equal the addend, the producer zeroed that value in .data.rel.ro. Two
// known-zero high half-words hold the section VA and its RELA row offset.
static int recover_relro(int fd, const row *ranges, size_t nr, uint64_t budget) {
    for(size_t i=0;i<nr;i++){
        row h=ranges[i];
        if(h.mode!=32) continue;
        uint8_t head[16];
        if(h.n<16 || h.n>LIMIT || h.n%8 || !readall(fd,head,16,h.p)) return 0;
        uint32_t start=get32(head+4), pos=get32(head+12);
        size_t j=0;
        while(j<nr && ranges[j].p!=pos) j++;
        if(j==nr) return 0;
        row f=ranges[j];
        if(f.mode!=21 || f.n%24 || f.n>LIMIT || f.n>budget) return 0;
        budget-=f.n;
        uint8_t *buf=malloc(f.n+h.n);
        if(!buf) return 0;
        uint8_t *data=buf+f.n;
        int ok=readall(fd,buf,f.n,f.p) && readall(fd,data,h.n,h.p);
        put32(data+4,0);
        put32(data+12,0);
        for(uint32_t p=0;ok && p<f.n;p+=24){
            if(get32(buf+p+8)!=1027 || get32(buf+p+12)) continue;
            if(get32(buf+p+4) || get32(buf+p)<start) continue;
            uint32_t off=get32(buf+p)-start;
            if(off>=h.n) continue;
            if(off%8 || get32(data+off) || get32(data+off+4)) {ok=0;break;}
            memcpy(data+off,buf+p+16,8);
        }
        if(ok) ok=writeall(fd,data,h.n,h.p);
        free(buf);
        if(!ok) return 0;
    }
    return 1;
}

// Mode 39 retains the first 12 bytes of an AArch64 .eh_frame_hdr. Build the
// fixed-width EH index from a decoded .eh_frame only after all workers exit.
// Any encoding we cannot reproduce byte for byte stays in its original mode.
static int recover_eh(int fd, const row *ranges, size_t nr, uint64_t budget) {
    for(size_t i=0;i<nr;i++){
        row h=ranges[i];
        if(h.mode!=39) continue;
        uint8_t head[12];
        if(h.n<20 || h.n>LIMIT || (h.n-12)%8 ||
           !readall(fd,head,sizeof(head),h.p) || get32(head)!=0x3b031b01u ||
           get32(head+8)!=(h.n-12)/8) return 0;
        int64_t start=(int64_t)h.p+4+(int32_t)get32(head+4);
        if(start<0 || start>UINT32_MAX) return 0;
        size_t j=0;
        while(j<nr && ranges[j].p!=(uint32_t)start) j++;
        if(j==nr) return 0;
        row f=ranges[j];
        if((f.mode!=28 && f.mode!=23) || f.n>LIMIT || f.n>budget) return 0;
        budget-=f.n;
        uint8_t *buf=malloc(f.n+h.n-12);
        if(!buf) return 0;
        uint8_t *idx=buf+f.n;
        int ok=readall(fd,buf,f.n,f.p);
        if(ok) ok=frame_index(buf,f.n,idx,h.n,f.p-h.p);
        if(ok) ok=writeall(fd,idx,h.n-12,h.p+12);
        free(buf);
        if(!ok) return 0;
    }
    return 1;
}
