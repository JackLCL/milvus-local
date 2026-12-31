/* Experimental xz encoder. A single block, one 96 MiB LZMA2
 * dictionary. Switch only the statistical contexts at sync boundaries. */
#include <lzma.h>
#include <stdlib.h>
#include <stdio.h>
#include <assert.h>
#include <stdint.h>
static unsigned char in[7U<<25],out[65536];
int main(int argc,char **argv){
 lzma_stream st=LZMA_STREAM_INIT;
 lzma_options_lzma o;
 assert(!lzma_lzma_preset(&o,8|LZMA_PRESET_EXTREME));
 o.dict_size=96U<<20;o.mf=LZMA_MF_BT4;o.depth=1024;o.nice_len=273;
 lzma_filter filters[]={{LZMA_FILTER_LZMA2,&o},{LZMA_VLI_UNKNOWN,NULL}};
 size_t size=fread(in,1,sizeof in,stdin),prev=0;
 assert(argc>1&&size>0&&!ferror(stdin)&&fgetc(stdin)==EOF);
 for(int i=1;i<argc;i++){
   size_t end;unsigned a,b,c;
   assert(sscanf(argv[i],"%zu:%1u%1u%1u",&end,&a,&b,&c)==4&&end>prev&&end<=size&&a+b<=4&&c<=4);
   o.lc=a;o.lp=b;o.pb=c;
   assert((i==1?lzma_stream_encoder(&st,filters,LZMA_CHECK_CRC64):lzma_filters_update(&st,filters))==LZMA_OK);
   st.next_in=in+prev;st.avail_in=end-prev;
   for(;;){
     st.next_out=out;st.avail_out=sizeof out;
     lzma_ret rc=lzma_code(&st,i==argc-1?LZMA_FINISH:LZMA_SYNC_FLUSH);
     size_t sent=sizeof out-st.avail_out;
     assert(fwrite(out,1,sent,stdout)==sent);
     if(rc==LZMA_STREAM_END)break;
     assert(rc==LZMA_OK);
   }
   assert(!st.avail_in);prev=end;
 }
 assert(prev==size);
 lzma_end(&st);
 return ferror(stdout)?1:0;
}
