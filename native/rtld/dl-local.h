/* Linux x86-64 private loader for Milvus Local.  LGPL-2.1-or-later.
   This header is compiled only as part of glibc's dl-load.c.  */
#if !defined __linux__ || !defined __x86_64__ || __WORDSIZE != 64
# error Unsupported Milvus Local runtime ABI
#endif

#define LOCAL_ROOT "/@milvus/"
#define LOCAL_FD 4
struct local_entry
{
  uint64_t offset, size;
  char name[240];
};
struct local_footer
{
  char magic[8];
  uint32_t count, stride;
};
_Static_assert (sizeof (struct local_entry) == 256, "Local entry ABI");
_Static_assert (sizeof (struct local_footer) == 16, "Local footer ABI");

/* There is one file descriptor for the process, owned by the launcher.
   During initial load, take a private copy of the validated directory and
   make it read-only.  Never locate libraries in an updated replacement on
   disk.  LD_LIBRARY_PATH entries and dlopen use the same index.  */
static const struct local_entry *local_table;
static size_t local_count;
static struct r_file_id local_id;

static bool
local_path (const char *name)
{
  return strncmp (name, LOCAL_ROOT, sizeof (LOCAL_ROOT) - 1) == 0;
}

static void
local_start (void)
{
  struct __stat64_t64 st;
  struct local_footer footer;
  if (__libc_enable_secure
      || __fstat64_time64 (LOCAL_FD, &st) != 0 || !S_ISREG (st.st_mode)
      || st.st_size < (off64_t) sizeof (footer)
      || (INTERNAL_SYSCALL_CALL (fcntl, LOCAL_FD, F_GETFL, 0) & O_ACCMODE) != O_RDONLY
      || INTERNAL_SYSCALL_CALL (fcntl, LOCAL_FD, F_SETFD, FD_CLOEXEC) != 0
      || !_dl_get_file_id (LOCAL_FD, &local_id)
      || __pread64_nocancel (LOCAL_FD, &footer, sizeof (footer),
                            st.st_size - sizeof (footer)) != sizeof (footer)
      || memcmp (footer.magic, "MLVSELF1", sizeof (footer.magic)) != 0
      || footer.stride != sizeof (struct local_entry)
      || footer.count == 0 || footer.count > 512)
    _dl_fatal_printf ("Milvus Local: invalid executable bundle or fd 4\n");

  size_t bytes = sizeof (struct local_entry) * footer.count;
  if ((uint64_t) st.st_size <= bytes + sizeof (footer))
    _dl_fatal_printf ("Milvus Local: truncated bundle index\n");
  uint64_t index = st.st_size - bytes - sizeof (footer);
  struct local_entry *v = __mmap (NULL, bytes, PROT_READ | PROT_WRITE,
                                   MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (v == MAP_FAILED
      || __pread64_nocancel (LOCAL_FD, v, bytes, index) != (ssize_t) bytes
      || __mprotect (v, bytes, PROT_READ) != 0)
    _dl_fatal_printf ("Milvus Local: cannot read bundle index\n");

  for (size_t i = 0; i < footer.count; ++i)
    {
      const struct local_entry *e = &v[i];
      if (e->name[sizeof (e->name) - 1] != 0 || !local_path (e->name)
          || e->offset == 0 || (e->offset & (GLRO(dl_pagesize) - 1)) != 0
          || e->offset >= index || e->size > index - e->offset
          || e->size < sizeof (ElfW(Ehdr)))
        _dl_fatal_printf ("Milvus Local: invalid bundle entry\n");
      for (size_t j = 0; j < i; ++j)
        if (strcmp (e->name, v[j].name) == 0
            || (e->offset == v[j].offset
                ? e->size != v[j].size
                : (e->offset < v[j].offset + v[j].size
                   && v[j].offset < e->offset + e->size)))
          _dl_fatal_printf ("Milvus Local: conflicting bundle entries\n");
    }
  local_count = footer.count;
  local_table = v;
}

/* Look up only reserved names.  An inherited descriptor is accepted only
   when rtld is invoked on the virtual executable.  No implicit redirection
   of arbitrary host library paths, including user-provided plugins.  */
static int
local_open (const char *name, struct filebuf *fbp, int mode)
{
  if (local_table == NULL && (mode & __RTLD_OPENEXEC) != 0
      && strcmp (name, LOCAL_ROOT "bin/milvus") == 0)
    local_start ();
  char path[512];
  size_t len = strlen (name);
  if (local_table && len < sizeof (path))
    {
      memcpy (path, name, len + 1);
      _dl_normalize_path (path);
      for (size_t i = 0; i < local_count; ++i)
        if (strcmp (path, local_table[i].name) == 0)
          {
            int fd = INLINE_SYSCALL_CALL (fcntl, LOCAL_FD, F_DUPFD_CLOEXEC, 3);
            struct r_file_id id;
            if (fd < 0 || !_dl_get_file_id (fd, &id)
                || !_dl_file_id_match_p (&id, &local_id))
              {
                if (fd >= 0)
                  __close_nocancel (fd);
                _dl_signal_error (EIO, name, NULL, "cannot reopen Milvus Local bundle");
              }
            fbp->base = local_table[i].offset;
            fbp->size = local_table[i].size;
            return fd;
          }
    }
  __set_errno (ENOENT);
  return -1;
}

/* open_path caches nonexistent directories.  Do not drop a virtual directory
   when the first request was for a member of the other search directory.  */
static bool
local_dir (const char *name)
{
  char path[512];
  size_t len = strlen (name);
  if (!local_path (name) || !local_table || len >= sizeof (path))
    return false;
  memcpy (path, name, len + 1);
  len = _dl_normalize_path (path);
  for (size_t i = 0; i < local_count; ++i)
    if (strncmp (path, local_table[i].name, len) == 0
        && local_table[i].name[len] == '/')
      return true;
  return false;
}
