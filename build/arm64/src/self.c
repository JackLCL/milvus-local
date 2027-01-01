// Static Linux/arm64 C2 installer. The caller must authenticate the complete .run.
#define _GNU_SOURCE
#include "musl-rename.h"
#include "restore.c"
#include <openssl/sha.h>
void OPENSSL_cpuid_setup(void);

static int valid(int fd, uint64_t offset, const uint8_t expected[32]) {
    uint8_t digest[32], buf[65536];
    SHA256_CTX s;
    if (!SHA256_Init(&s)) return 0;
    for (;;) {
        ssize_t n = pread(fd, buf, sizeof(buf), offset);
        if (n == -1 && errno == EINTR) continue;
        if (n < 0) return 0;
        if (!n) break;
        if (!SHA256_Update(&s, buf, n)) return 0;
        offset += n;
    }
    if (!SHA256_Final(digest, &s)) return 0;
    return !memcmp(digest, expected, 32);
}

// Pin each component while walking the path. No symlinks, even in a parent.
// Work in the pinned directory so the temp file and rename share a filesystem.
static char *destination(char *path) {
    int flags = O_DIRECTORY | O_PATH | O_NOFOLLOW;
    int dir = open(*path == '/' ? "/" : ".", flags);
    if (dir < 0) return NULL;
    char *slash;
    while ((slash = strchr(path, '/'))) {
        *slash = '\0';
        if (*path) {
            int child = openat(dir, path, flags);
            close(dir);
            if (child < 0) return NULL;
            dir = child;
        }
        path = slash + 1;
    }
    struct stat st;
    int ok = *path && !fstat(dir, &st) && st.st_uid == geteuid()
             && !(st.st_mode & 0022) && !fchdir(dir);
    close(dir);
    return ok ? path : NULL;
}

static int safe(const struct stat *s) {
    return S_ISREG(s->st_mode) && s->st_uid == geteuid()
           && (s->st_mode & 07777) == 0700 && s->st_nlink == 1;
}

static int unchanged(const struct stat *a, const struct stat *b) {
    return safe(b) && a->st_dev == b->st_dev && a->st_ino == b->st_ino
           && a->st_size == b->st_size
           && a->st_ctim.tv_sec == b->st_ctim.tv_sec
           && a->st_ctim.tv_nsec == b->st_ctim.tv_nsec;
}

// Returns 1 for an exact safe match, 0 if absent, -1 for every conflict.
static int installed(const char *name, const uint8_t expected[32]) {
    struct stat before, opened, after;
    if (lstat(name, &before)) return errno == ENOENT ? 0 : -1;
    if (!safe(&before)) return -1;
    int fd = open(name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_NOCTTY);
    if (fd < 0) return -1;
    int ok = !fstat(fd, &opened) && unchanged(&before, &opened)
             && valid(fd, 0, expected)
             && !lstat(name, &after) && unchanged(&opened, &after);
    if (close(fd)) return -1;
    return ok ? 1 : -1;
}

static int extract(FILE *in, const char *name, const uint8_t expected[32]) {
    char tmp[] = ".milvus-XXXXXX";
    if (*name == '.') tmp[0] = '_';
    int fd = mkstemp(tmp);
    if (fd < 0) return 1;
    int failed = decode(in, fd) || !valid(fd, 0, expected) ||
                 fchmod(fd, 0700) || fsync(fd);
    if (close(fd)) failed = 1;
    if (!failed && !renameat2(AT_FDCWD, tmp, AT_FDCWD, name, RENAME_NOREPLACE))
        return 0;
    // Another installer may have atomically published exactly these bytes.
    int won_elsewhere = !failed && errno == EEXIST && installed(name, expected) == 1;
    return unlink(tmp) || !won_elsewhere;
}

#ifdef MILVUS_DIRECT_RUN
#include "direct.h"
#endif

int main(int argc, char **argv) {
#ifdef MILVUS_DIRECT_RUN
    if (argc > 2 || (argc == 2 && argv[1][0] == '-')) {
        int help = argc == 2 && (!strcmp(argv[1], "--help") || !strcmp(argv[1], "-h"));
        fprintf(help ? stdout : stderr,
                "Run without arguments to install and start Milvus Local.\n"
                "Pass an output file to extract without starting.\n");
        return help ? 0 : 2;
    }
#else
    if (argc != 2) {
        fputs("usage: archive <output-file>\n", stderr);
        return 2;
    }
#endif
    OPENSSL_cpuid_setup();
    FILE *in = fopen("/proc/self/exe", "rb");
    uint8_t want[64];
    if (!in || fseeko(in, PAYLOAD_OFFSET, SEEK_SET) || fread(want, 1, 64, in) != 64 ||
        !valid(fileno(in), PAYLOAD_OFFSET + 32, want)) {
        fputs("archive integrity check failed\n", stderr);
        return 1;
    }
#ifdef MILVUS_DIRECT_RUN
    if (argc == 1) return install_and_start(in, want + 32);
#endif
    char *name = destination(argv[1]);
    if (!name) {
        fputs("expected an existing, owned, non-shared directory without symlinks\n", stderr);
        return 1;
    }
    int state = installed(name, want + 32);
    if (state == 1) return 0;
    if (state < 0) {
        fputs("refusing to replace a different or unsafe target\n", stderr);
        return 1;
    }
    int failed = extract(in, name, want + 32);
    if (failed) fputs("extract failed or destination conflict\n", stderr);
    fclose(in);
    return failed;
}
// OpenSSL 3.0.13 ARM caps from crypto/arm_arch.h. Only the two SHA256 fast
// paths are linked. The Linux kernel reports usable instructions per process.
#include <sys/auxv.h>
unsigned int OPENSSL_armcap_P;
void OPENSSL_cpuid_setup(void){
    unsigned long hw = getauxval(AT_HWCAP);
    OPENSSL_armcap_P = (hw & HWCAP_ASIMD) ? 1u:0;
    if ((hw & (HWCAP_SHA2|HWCAP_ASIMD)) == (HWCAP_SHA2|HWCAP_ASIMD)) OPENSSL_armcap_P |= (1u<<4);
}
// Ubuntu's liblzma.a calls fortified memcpy. Preserve the size check.
void *__memcpy_chk(void *dst, const void *src, size_t count, size_t capacity){
    if(count>capacity) abort();
    return memcpy(dst,src,count);
}
