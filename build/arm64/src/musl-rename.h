// Wrap renameat2 via the Linux syscall ABI.
#include <sys/syscall.h>
#include <unistd.h>
#ifndef RENAME_NOREPLACE
#define RENAME_NOREPLACE 1
#endif
#define renameat2(d,n,e,m,f) syscall(SYS_renameat2,(d),(n),(e),(m),(f))
