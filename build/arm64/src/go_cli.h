// Include after readall/writeall in restore.c. Expand only after all other
// transforms have finished, including PC records and ELF symbol/hash order.
// The source ranges are within this same verified local package.
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
static int restore_go_cli(int fd, uint64_t total, uint32_t n) {
    if (n<4 || n>(32u<<20) || total>UINT32_MAX || total<=n) return 0;
    uint8_t *in=malloc(n), *out=malloc(n);
    int ok=0;
    if (!in || !out || !readall(fd,in,n,0)) goto done;
    uint32_t count=get32(in);
    if (!count || count>(n-4)/12) goto done;
    uint32_t cursor=4+count*12, dst=0, last=0;
    for (uint32_t i=0;i<count;i++) {
        uint32_t fields[3]={0};
        for (unsigned j=0;j<12;j++)
            fields[j/4]|=(uint32_t)in[4+j*count+i]<<(8*(j%4));
        uint32_t literal=fields[0], from=last+fields[1], len=fields[2];
        if (literal>n-cursor || literal>n-dst) goto done;
        memcpy(out+dst,in+cursor,literal);
        cursor+=literal;
        dst+=literal;
        // The unsigned delta may wrap. The final range must not.
        if (len<16 || len>n-dst || from<n || (uint64_t)from+len>total) goto done;
        if (!readall(fd,out+dst,len,from)) goto done;
        dst+=len;
        last=from+len;
    }
    if (cursor>dst) goto done;
    memcpy(out+dst,in+cursor,n-dst);
    for (uint32_t i=cursor+n-dst;i<n;i++) if (in[i]) goto done;
    ok=writeall(fd,out,n,0);
done:
    free(out);free(in);
    return ok;
}
