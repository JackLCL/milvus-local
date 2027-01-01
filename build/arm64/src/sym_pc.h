// Undo cross-table prediction using the original .gopclntab function
// directory. Positive steps use an otherwise zero high word of st_size.
// Zero means "keep unpredicted" and advances no function-table cursor.
static int restore_pcs(uint8_t *s,size_t ns,const uint8_t *fn,uint32_t nf) {
    if (!ns || ns%24 || ns>(32u<<20) || !nf || nf>(32u<<20)/8) return 0;
    uint32_t cursor=0, prev=0;
    for (size_t i=0; i<ns; i+=24) {
        uint32_t step=get32(s+i+20), delta=get32(s+i+8);
        if (step) {
            if (step>nf-cursor) return 0;
            cursor+=step;
            uint32_t k=cursor-1;
            uint32_t entry=get32(fn+8*k);
            if (k) delta+=entry-get32(fn+8*(k-1));
            if (k+1<nf) put32(s+i+16,get32(s+i+16)+get32(fn+8*cursor)-entry);
            put32(s+i+20,0);
        }
        prev+=delta;
        put32(s+i+8,prev);
    }
    return cursor!=0;
}
