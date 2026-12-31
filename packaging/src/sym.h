// Inverse mode 59: use the scratch area that order_symbols overwrites next.
// Normal IDs are zero-based ELF string ordinals. A high bit denotes an
// address inside another string (ELF suffix sharing). No allocations.
static int restore_name_ids(uint8_t *g,size_t ng,uint8_t *s,size_t ns,
                            const uint8_t *t,size_t nt) {
    if (ng < 20 || ng > (32u<<20) || !ns || ns % 24 || ns > (32u<<20) ||
        !nt || nt > (32u<<20) || t[nt-1]) return 0;
    uint8_t *map = g+16;
    size_t count=0;
    for (size_t j=0; j<nt; j++) {
        if (j && t[j-1]) continue;
        if (count >= (ng-16)/4) return 0;
        put32(map+count*4,(uint32_t)j);
        ++count;
    }
    for (size_t j=0; j<ns; j+=24) {
        uint32_t id=get32(s+j);
        if (id & 0x80000000u) {
            id &= 0x7fffffffu;
            if (!id || id>=nt || !t[id-1]) return 0;
        } else {
            if (id>=count) return 0;
            id=get32(map+4*id);
        }
        put32(s+j,id);
    }
    return 1;
}
