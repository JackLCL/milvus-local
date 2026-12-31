# Changes to the GNU dynamic loader in Milvus Local

The GNU C Library sources and Ubuntu patches retain their original notices.
The Milvus Local loader modifications are recorded in the development
history dated 2026-12-30 and identified there as LGPL-2.1-or-later.
The reproduction scripts and selection helper were prepared 2026-12-31.

The local patch changes elf/dl-load.h, elf/dl-map-segments.h and
elf/dl-load.c, and adds elf/dl-local.h. These changes support reading
page-aligned objects from one file, preserving aliases and separating
member identities while recording their offsets and lengths. The loader
is specific to the Milvus Local bundle layout. It is not a system linker
replacement. Keep the matching runtime and original source archives
available with the changes and build instructions.

The previous packaging notice says “Internal testing only.” That notice
was written by the project packager. This source kit documents the exact
loader and does not remove that notice, grant publication approval or
establish rights to other bundled components. Refer to the licenses
directory and the complete upstream source for copyright terms, warranty
disclaimers and component-specific notices.
