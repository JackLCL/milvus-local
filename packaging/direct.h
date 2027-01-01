// Entry point for a manual Linux install. The decoder has verified the archive.
// Keep all writes relative to pinned directories, never follow symlink parents.
#include <limits.h>

static int enter_bin(void) {
    const char *home = getenv("HOME");
    if (!home || *home != '/' || !home[1] || !strcmp(home, "/")) return 0;
    char path[PATH_MAX];
    if (strlen(home) + sizeof("/.local/bin/milvus") > sizeof(path)) return 0;
    strcpy(path, home);
    strcat(path, "/milvus");
    if (!destination(path)) return 0; // pins and enters the user's home
    const char *dirs[] = {".local", "bin"};
    for (size_t i = 0; i < 2; ++i) {
        if (mkdir(dirs[i], 0700) && errno != EEXIST) return 0;
        char child[32];
        strcpy(child, dirs[i]);
        strcat(child, "/milvus");
        if (!destination(child)) return 0;
    }
    return 1;
}

// Check the caller's PATH in its original working directory before launching.
static void command_hint(const struct stat *installed_file) {
    const char *path = getenv("PATH");
    while (path) {
        const char *end = strchr(path, ':');
        size_t len = end ? (size_t)(end - path) : strlen(path);
        char command[PATH_MAX];
        if (len + sizeof("/milvus") <= sizeof(command)) {
            memcpy(command, path, len);
            strcpy(command + len, len ? "/milvus" : "milvus");
            struct stat st;
            if (!stat(command, &st) && S_ISREG(st.st_mode) && !access(command, X_OK)) {
                if (st.st_dev != installed_file->st_dev || st.st_ino != installed_file->st_ino)
                    fputs("Another command is named milvus. Use ~/.local/bin/milvus for Milvus Local.\n", stderr);
                return;
            }
        }
        path = end ? end + 1 : NULL;
    }
    fputs("To use milvus in this terminal, run\n  export PATH=\"$PATH:$HOME/.local/bin\"\n", stderr);
}

static int install_and_start(FILE *in, const uint8_t expected[32]) {
    if (sysconf(_SC_PAGESIZE) != 4096) {
        fputs("Milvus Local requires a Linux kernel with 4 KiB pages.\n", stderr);
        return 1;
    }
    umask(077);
    int cwd = open(".", O_DIRECTORY | O_PATH | O_CLOEXEC);
    if (cwd < 0 || !enter_bin()) {
        fputs("Use an absolute HOME and owned, non-shared directories without symlinks.\n", stderr);
        return 1;
    }
    struct stat before, after;
    if (lstat("milvus", &before) && errno == ENOENT && extract(in, "milvus", expected)) {
        fputs("Cannot install ~/.local/bin/milvus. Check available space and permissions.\n", stderr);
        return 1;
    }
    fclose(in);
    // Execute exactly the file we verify, including on repeated installation.
    int fd = open("milvus", O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK | O_NOCTTY);
    if (fd < 0 || fstat(fd, &before) || !safe(&before) || !valid(fd, 0, expected)
        || lstat("milvus", &after) || !unchanged(&before, &after)) {
        fputs("Refusing to replace a different or unsafe ~/.local/bin/milvus. See the upgrade guide.\n", stderr);
        return 1;
    }
    if (fchdir(cwd)) {
        perror("Cannot return to the original directory");
        return 1;
    }
    close(cwd);
#ifdef __aarch64__
    const char *model = getenv("MILVUS_LOCAL_LINGUA_URL");
    if (!model || !*model)
        setenv("MILVUS_LOCAL_LINGUA_URL",
               "https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.3/lingua-3.0.8-arm64.bin", 1);
#endif
    command_hint(&before);
    char *args[] = {"milvus", NULL};
    fexecve(fd, args, environ);
    perror("Cannot start ~/.local/bin/milvus");
    return 1;
}
