// Mode 62 selects the next RELA row. Mode 63 selects the second RELA row.
// The zero symbol stays zero, so RELATIVE relocations remain unchanged.
static int recover_native(int fd, elfhash t, uint8_t *g, uint8_t *s, uint8_t *st,
                          const row *ranges, size_t left) {
    unsigned delta = ranges[0].mode - 61;
    if (delta < 1 || delta > 2 || delta >= left || ranges[1].mode != 21 ||
        !t.ns || t.ns % 24 || t.ns > LIMIT) return 0;
    row r = ranges[delta];
    if (r.mode != 21 || !r.n || r.n % 24 || r.n > LIMIT) return 0;
    uint32_t count = t.ns / 24;
    uint32_t *ranks = malloc(count * sizeof(*ranks));
    if (!ranks) return 0;
    int ok = native_order(g,t.ng,s,t.ns,st,t.nt,ranks);
    uint8_t block[24 * 1024];
    for (uint32_t pos=0; ok && pos<r.n;) {
        uint32_t n=r.n-pos;
        if (n>sizeof block) n=sizeof block;
        ok=readall(fd,block,n,r.p+pos);
        for (uint32_t j=12; ok && j<n; j+=24) {
            uint32_t local=get32(block+j);
            if (local>=count) { ok=0; break; }
            put32(block+j,ranks[local]);
        }
        if (ok) ok=writeall(fd,block,n,r.p+pos);
        pos+=n;
    }
    free(ranks);
    return ok;
}
