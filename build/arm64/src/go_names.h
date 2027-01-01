// Decodes type:XXXXXXXX and type:.XXXXXXXX in the Go .dynstr stream.
// Prefix marker 1 = no dot, 2 = dot. Six-byte records sit at the tail,
// last marker first, with all remaining bytes zero-filled. No code loading.
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
static int restore_go_names(uint8_t *p, size_t n) {
    static const char alphabet[] =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    if (!p || !n || n > (32u << 20)) return 0;
    size_t src = 0, dst = 0, tail = n;
    // Complete all checks before making any changes.
    while (dst < n) {
        if (src >= tail) return 0;
        unsigned c = p[src++];
        if (c == 1 || c == 2) {
            size_t size = 13 + c;
            if (n - dst < size || tail - src < 6) return 0;
            tail -= 6;
            dst += size;
        } else ++dst;
    }
    for (size_t i = src; i < tail; i++) if (p[i]) return 0;
    if (tail == n) return 1;
    // Expand backwards in place. Only save the compact suffix (about 1.5 MB).
    uint8_t *records = malloc(n-tail);
    if (!records) return 0;
    memcpy(records, p+tail, n-tail);
    size_t j = 0;
    while (src) {
        unsigned c = p[--src];
        if (c != 1 && c != 2) {
            p[--dst] = c;
            continue;
        }
        dst -= 13 + c; // always >= src by the first pass
        memcpy(p + dst, "type:.", 4 + c);
        uint8_t *out = p + dst + 4 + c;
        for (int k = 0; k < 2; k++) {
            uint32_t x = ((uint32_t)records[j] << 16) |
                         ((uint32_t)records[j+1] << 8) | records[j+2];
            j += 3;
            for (int bit = 18; bit >= 0; bit -= 6) *out++ = alphabet[(x >> bit) & 63];
        }
        *out = 0;
    }
    free(records);
    return dst == 0 && j == n-tail;
}
