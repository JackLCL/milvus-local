// ELPXZ001 Go function row: marker bit plus the original 1000 + function count.
// Keep the Go metadata limits independent of other streams' XZ dictionary sizes.
#define GO_PREDICTED (1u<<24)
#define GO_TABLE_LIMIT (32u<<20)

// Preserve all varint continuation bits and widths. Restore a shared line
// record exactly once, with the first referring function's startLine.
static int restore_lines(uint8_t *p,size_t n,const uint8_t *fn,size_t fsz,uint32_t nf) {
    if (!n || n>GO_TABLE_LIMIT || fsz>GO_TABLE_LIMIT || !nf || nf>fsz/8 || fsz<44) return 0;
    uint8_t *seen=calloc(1,(n+7)/8);
    if (!seen) return 0;
    for (uint32_t i=0;i<nf;++i) {
        uint32_t pos=get32(fn+8*i+4);
        if (pos>fsz-44) goto fail;
        uint32_t off=get32(fn+pos+24);
        if (!off) continue;
        if (off>=n) goto fail;
        uint8_t flag=1u<<(off%8);
        if (seen[off/8]&flag) continue;
        seen[off/8]|=flag;
        uint32_t correction=2u*(get32(fn+pos+36)+1u);
        for (unsigned j=0;;++j) {
            if (j>=5 || off>=n) goto fail;
            uint32_t old=p[off],sum=(old&127u)+(correction&127u);
            correction=(correction>>7)+(sum>>7);
            p[off++]=(old&128u)|(sum&127u);
            if (old<128) break;
        }
    }
    free(seen);
    return 1;
fail:
    free(seen);
    return 0;
}
