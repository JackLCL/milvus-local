// Local-only Linux/amd64 feasibility prototype. Verify trusted input and output digests separately.
#define _GNU_SOURCE
#include <errno.h>
#include <sys/syscall.h>
#include <fcntl.h>
#include <lzma.h>
#include <sys/types.h>
#include <unistd.h>
#include <sys/stat.h>
#include "fields.c"
#include "opt_code.h"
#include "go_codec.h"
#include <pthread.h>
#include <stdatomic.h>
#include <sys/resource.h>
#define LIMIT (32u<<20)
#define LINE_STR1(n) #n
#define LINE_STR(n) LINE_STR1(n)
#define REQUIRE(c) do{ if(!(c)){fputs("invalid input or I/O failure, line " LINE_STR(__LINE__) "\n",stderr);return 1;}}while(0)
typedef struct { uint32_t p,n,mode; } row;
typedef struct { uint32_t g,ng,s,ns,t,nt; } elfhash;
static int interval(const void *p,const void *q){
 return (((const row*)p)->p>((const row*)q)->p)-(((const row*)p)->p<((const row*)q)->p);
}
static int readall(int fd,uint8_t *b,uint32_t n,uint32_t pos){
 while(n){
  ssize_t r=pread(fd,b,n,pos);
  if(r==-1&&errno==EINTR)continue;
  if(r<=0)return 0;
  b+=r;n-=r;pos+=r;
 }
 return 1;
}
static int writeall(int fd,const uint8_t *b,uint32_t n,uint32_t pos){
 while(n){
  ssize_t r=pwrite(fd,b,n,pos);
  if(r==-1&&errno==EINTR)continue;
  if(r<=0)return 0;
  if(r>=65536 && syscall(SYS_sync_file_range,fd,(off_t)pos,(off_t)r,2)<0 && (errno==EIO || errno==ENOSPC || errno==EDQUOT))return 0;
  b+=r;n-=r;pos+=r;
 }
 return 1;
}
// Modes 40..51 identify the value stream of a Go PC table group. The next
// range in that group holds PC advances. Reconstruct type and record start
// positions from the already decoded Go function table. No fixed ELF offsets.
#include "go_cli.h"
#include "relro.h"
#include "type_names.h"
#include "gorank.h"
static int expand(int in,off_t from,uint8_t *block,size_t raw,size_t packed){
 uint8_t buf[65536];
 lzma_stream s=LZMA_STREAM_INIT;
 if(lzma_stream_decoder(&s,34u<<20,0)!=LZMA_OK)return 0;
 s.next_out=block;s.avail_out=raw;
 int ok=0;
 for(;;){
  if(!s.avail_in&&packed){
   size_t n=packed>sizeof(buf)?sizeof(buf):packed;
   if(!readall(in,buf,n,from))break;
   from+=n;
   packed-=n;s.next_in=buf;s.avail_in=n;
  }
  lzma_ret rc=lzma_code(&s,packed?LZMA_RUN:LZMA_FINISH);
  if(rc==LZMA_STREAM_END){ok=(!packed&&!s.avail_in&&!s.avail_out);break;}
  if(rc!=LZMA_OK)break;
 }
 lzma_end(&s);return ok;
}
typedef struct {uint32_t nr,n,raw,compressed;off_t start;} piece;
typedef struct {int src,dest;row*range;piece*pieces;unsigned total;atomic_uint next,failed;} batch;
// Decode a solid XZ frame to bounded rows. liblzma owns the LZ dictionary.
// Neither the byte transform nor delayed final checksum verification may
// reuse the decoder's history or publish a partially decoded executable.
static int code_rows(batch *job, piece k, uint8_t *mem) {
    uint8_t buf[65536];
    lzma_stream s=LZMA_STREAM_INIT;
    if(lzma_stream_decoder(&s,98u<<20,0)!=LZMA_OK) return 0;
    off_t from=k.start;
    size_t packed=k.compressed;
    row *rows=job->range+k.nr;
    uint32_t next=0;
    int ok=0;
    s.next_out=mem;
    s.avail_out=rows[0].n;
    for(;;) {
        if(!s.avail_in && packed) {
            size_t n=packed>sizeof(buf)?sizeof(buf):packed;
            if(!readall(job->src,buf,n,from)) break;
            from+=n;
            packed-=n;
            s.next_in=buf;
            s.avail_in=n;
        }
        lzma_ret rc=lzma_code(&s,packed?LZMA_RUN:LZMA_FINISH);
        if(rc!=LZMA_OK && rc!=LZMA_STREAM_END) break;
        if(!s.avail_out) {
            if(next==k.n) break; // More output than declared.
            row r=rows[next++];
            if(!(r.mode>=600 ? code_inverse(mem,r.n,r.mode) : trans(mem,r.n,r.mode,0)) || !writeall(job->dest,mem,r.n,r.p)) break;
            s.next_out=mem;
            s.avail_out=(next==k.n)?1:rows[next].n;
        }
        if(rc==LZMA_STREAM_END) {
            ok=(next==k.n && !packed && !s.avail_in);
            break;
        }
    }
    lzma_end(&s);
    return ok;
}

static void* unpack_worker(void *arg){
 batch *job=arg;
 uint8_t *mem=malloc(LIMIT);
 if(!mem){atomic_store(&job->failed,1);return NULL;}
 while(!atomic_load(&job->failed)){
  unsigned b=atomic_fetch_add(&job->next,1);
  if(b>=job->total)break;
  piece k=job->pieces[b];
  if(k.raw>LIMIT){
   if(!code_rows(job,k,mem)){atomic_store(&job->failed,1);break;}
   continue;
  }
  if(!expand(job->src,k.start,mem,k.raw,k.compressed)){
   atomic_store(&job->failed,1);break;
  }
  uint32_t off=0;
  for(unsigned j=0;j<k.n;j++){
   row r=job->range[k.nr+j];
   uint32_t mode=r.mode & ~GO_PREDICTED;
   int predicted=(r.mode & GO_PREDICTED)!=0;
   if((predicted&&(mode<=1000 || r.n>GO_TABLE_LIMIT || mode-1000>r.n/8)) ||
      (!predicted&&(mode<40||mode>51)&&!trans(mem+off,r.n,mode,0)) ||
      (predicted&&!gr_func(mem+off,r.n,mode-1000)) ||
      !writeall(job->dest,mem+off,r.n,r.p)){
    atomic_store(&job->failed,1);break;
   }
   off+=r.n;
  }
 }
 free(mem);return NULL;
}
#include "native_symbols.h"
static int decode(FILE *in,int fd){
 char magic[8];uint64_t size=0;uint32_t blocks,num_hash;
 REQUIRE(fread(magic,1,8,in)==8&&!memcmp(magic,"ELPXZ001",8));
 REQUIRE(fread(&size,8,1,in)==1&&size>0&&size<=0xffffffffu);
 REQUIRE(fread(&blocks,4,1,in)==1&&blocks>0&&blocks<=512);
 REQUIRE(fread(&num_hash,4,1,in)==1&&num_hash<=256);
 elfhash hashes[256];row ranges[32768];
 REQUIRE(fread(hashes,sizeof(elfhash),num_hash,in)==num_hash);
 size_t nr=0;
 piece pieces[512]; unsigned solid_count=0;
 for(unsigned b=0;b<blocks;b++){
  uint32_t raw,compressed,n;
  REQUIRE(fread(&raw,4,1,in)==1&&raw>0&&raw<=7*LIMIT);
  if(raw>LIMIT){REQUIRE(++solid_count<=2);}
  REQUIRE(fread(&compressed,4,1,in)==1&&compressed>0&&compressed<=(raw>LIMIT?2*LIMIT:LIMIT+(1u<<20)));
  REQUIRE(fread(&n,4,1,in)==1&&n>0&&n<=32768-nr);
  REQUIRE(fread(ranges+nr,sizeof(row),n,in)==n);
  off_t from=ftello(in);
  REQUIRE(from>0 && from+compressed<=UINT32_MAX);
  pieces[b]=(piece){nr,n,raw,compressed,from};
  REQUIRE(fseeko(in,compressed,SEEK_CUR)==0);
  uint32_t p=0;
  for(unsigned i=0;i<n;i++){
   row r=ranges[nr++];
   if(raw>LIMIT){REQUIRE(r.mode==37 || r.mode==38 || (r.mode>=600 && r.mode<684 && code_counts[r.mode-600][0]==r.n));}
   REQUIRE(r.n>0&&r.n<=LIMIT&&r.n<=raw-p&&r.n<=size&&r.p<=size-r.n&&r.mode<=LIMIT);

   p+=r.n;
  }
  REQUIRE(p==raw);
 }
 struct stat st;
 REQUIRE(!fstat(fileno(in),&st) && st.st_size==ftello(in));
 for(unsigned k=0;k<num_hash;k++){
  elfhash t=hashes[k];
  REQUIRE(nr<32768&&t.ng>16&&t.ng<=size&&t.g<=size-t.ng&&t.ns<=size&&t.s<=size-t.ns&&t.nt<=size&&t.t<=size-t.nt);
  REQUIRE((uint64_t)t.ng+t.ns+t.nt<=2*LIMIT);
  ranges[nr++]=(row){t.g+16,t.ng-16,0};
 }
 row *spans=malloc(nr*sizeof(*spans));REQUIRE(spans);
 memcpy(spans,ranges,nr*sizeof(*spans));
 qsort(spans,nr,sizeof(row),interval);
 uint64_t end=0;
 for(unsigned i=0;i<nr;i++){if(spans[i].p!=end){free(spans);REQUIRE(0);}end+=spans[i].n;}
 free(spans); REQUIRE(end==size);
 batch work={fileno(in),fd,ranges,pieces,blocks,0,0};
 pthread_t thread[7];
 unsigned nt=0;
 const char *env=getenv("MILVUS_LOCAL_INSTALL_THREADS");
 long count=sysconf(_SC_NPROCESSORS_ONLN);
 if(count<1)count=1;
 if(env && env[0]>='1' && env[0]<='8' && !env[1])count=env[0]-'0';
 struct rlimit limit;
 if(count>8)count=8;
 if(solid_count && count>3)count=3;
 if(!getrlimit(RLIMIT_AS,&limit)) {
  while(count>1 && limit.rlim_cur<(solid_count?176ull:80ull)*1024*1024*(unsigned)count)count--;
 }
 while(nt<7 && nt+1<blocks && nt+1<count){
  if(pthread_create(thread+nt,NULL,unpack_worker,&work))break;
  nt++;
 }
 unpack_worker(&work);
 while(nt)if(pthread_join(thread[--nt],NULL))_exit(1);
 REQUIRE(!atomic_load(&work.failed));
 REQUIRE(recover_relro(fd,ranges,nr,size));
 REQUIRE(recover_eh(fd,ranges,nr,size));
 REQUIRE(gr_join(fd,ranges,nr));
 for(unsigned k=0;k<num_hash;k++){
  elfhash t=hashes[k];
  uint8_t* g=malloc(t.ng+t.ns+t.nt);
  REQUIRE(g);
  uint8_t *s=g+t.ng,*st=s+t.ns;
  REQUIRE(readall(fd,g,16,t.g)&&readall(fd,s,t.ns,t.s)&&readall(fd,st,t.nt,t.t));
  for(size_t i=0;i<nr;i++)if(ranges[i].p==t.s && ((ranges[i].mode>=29 && ranges[i].mode<=31) || ranges[i].mode==59 || ranges[i].mode==62 || ranges[i].mode==63)){
   REQUIRE(ranges[i].n==t.ns);
   if(ranges[i].mode==59){
    uint32_t nf=0;
    for(size_t k2=0;k2<nr;k2++)if(ranges[k2].mode & GO_PREDICTED){
     row fn=ranges[k2];
     uint32_t mode=fn.mode & ~GO_PREDICTED;
     REQUIRE(!nf && mode>1000 && mode-1000<=fn.n/8);
     nf=mode-1000;
     REQUIRE(nf<=(t.ng-16)/8 && readall(fd,g+16,nf*8,fn.p));
    }
    REQUIRE(restore_dynsym(g,t.ng,s,t.ns,st,t.nt,g+16,nf));
   }
   if(t.s==RA_SYM)REQUIRE(restore_types(fd,t,s,st));
   if(ranges[i].mode==62 || ranges[i].mode==63){
    REQUIRE(recover_native(fd,t,g,s,st,ranges+i,nr-i));
   }else{
    REQUIRE(order_symbols(g,t.ng,s,t.ns,st,t.nt));
   }
   REQUIRE(writeall(fd,s,t.ns,t.s));
  }
  REQUIRE(rebuild(g,t.ng,s,t.ns,st,t.nt));
  REQUIRE(writeall(fd,g+16,t.ng-16,t.g+16));free(g);
 }

 for(size_t i=0;i<nr;i++)if(ranges[i].mode==58){
   REQUIRE(!ranges[i].p && restore_go_cli(fd,size,ranges[i].n));
 }
 return 0;
}
