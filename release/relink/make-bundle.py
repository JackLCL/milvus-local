"""Reassemble a personal test build from the frozen executable and two replacement libraries."""
import argparse
import hashlib
import json
import mmap
import os
import struct
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from native_paths import transform

def check(ok, message):
    if not ok:
        raise ValueError(message)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def split(data):
    # The current Local loader maps the Lingua model into a fixed virtual range.
    # Refuse incompatible layouts. Never guess a file offset from arbitrary data.
    ph = struct.Struct('<IIQQQQQQ')
    sh = struct.Struct('<IIQQQQIIQQ')
    start, end = 70860800, 164089856
    gap_size = end - start
    off, sections = struct.unpack_from('<QQ', data, 32)
    a, count, c, n = struct.unpack_from('<4H', data, 54)
    check((off,a,count,c) == (64,ph.size,10,sh.size) and sections + c*n == len(data), "ELF layout")
    segments = [list(ph.unpack_from(data,off+i*a)) for i in range(count)]
    check([r[0] for r in segments[:6]]==[1,1,1,1,2,4], "ELF program headers")
    segments.pop(5)
    first = segments[2]
    last = first.copy()
    check(first[1]==4 and first[7]==4096 and first[3]==first[4]==70858936 and first[5]==first[6], "Model mapping")
    delta = first[3]-first[2]
    lo, hi = start-delta, end-delta
    check(lo%4096==hi%4096==0 and first[2]<lo<hi<first[2]+first[5], "Model alignment")
    model = data[lo:hi]
    check(sha(model)=='528281446dd2eda498bde3448b7c0a6badf05551e1b8cdb23625d40733c76ef3', "Lingua digest")
    buf = bytearray(data[:lo]+data[hi:sections])
    first[5]=lo-first[2]
    first[6]=first[5]+gap_size
    last[5]=last[6]=last[2]+last[5]-hi
    last[2:5]=[hi,end,end]
    segments.insert(3,last)
    for i,p in enumerate(segments):
        if p[2]>=hi:
            p[2]-=gap_size
        if p[0]==1:
            check((p[3]-p[2])%p[7]==0, "Segment alignment")
        ph.pack_into(buf,off+i*a,*p)
    table=[list(sh.unpack_from(data,sections+i*c)) for i in range(n)]
    ro=table[14]
    check(ro[1:5]==[1,2,first[3],first[2]] and ro[4]+ro[5]==164092343-delta, "Read-only section")
    tail=ro.copy()
    tail[5]-=hi-ro[4]
    tail[4]=hi
    tail[3]=end
    ro[5]=first[5]
    table.extend([tail,[0,8,2,start,lo,gap_size,0,0,4096,0]])
    struct.pack_into('<Q',buf,40,sections-gap_size)
    struct.pack_into('<H',buf,60,len(table))
    for s in table:
        if s[4]>=hi:
            s[4]-=gap_size
        buf+=sh.pack(*s)
    check(buf[off+count*a:lo]+model+buf[lo:sections-gap_size]==data[off+count*a:sections], "Round trip")
    return bytes(buf)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('base',type=Path)
    parser.add_argument('work',type=Path)
    args=parser.parse_args()
    os.umask(0o077)
    work=args.work
    new={}
    for lib, target in [('core','libmilvus_core.so'),('storage','libmilvus-storage.so')]:
        raw=(work/(lib+'.so')).read_bytes()
        blob=split(raw) if lib=='core' else raw
        out,_,_=transform(blob,[target])
        new['/@milvus/lib/'+target]=out
        path=work/target
        with path.open('xb') as f:
            f.write(out)
        print(target,sha(out),len(out))
    result=work/'milvus'
    with args.base.open('rb') as f, mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as b:
        check(sha(b)=='86ec6118ce29cfc0bbc73f647c2b9c37027f3ae2054733091d47792a35da5952', 'Base digest')
        magic,num,size=struct.unpack('<8sII',b[-16:])
        check((magic,num,size)==(b'MLVSELF1',193,256),'Unexpected Local format')
        files={name.rstrip(b'\0').decode('ascii'):(o,l) for o,l,name in struct.iter_unpack('<QQ240s',b[-16-num*size:-16])}
        replace={files[k]:v for k,v in new.items()}
        keys=sorted(set(files.values()))
        mapping={}
        with result.open('xb') as dest:
            dest.write(b[:keys[0][0]])
            for k in keys:
                dest.write(bytes(-dest.tell()%4096))
                start=dest.tell()
                dest.write(replace[k] if k in replace else b[k[0]:sum(k)])
                mapping[k]=(start,dest.tell()-start)
            for n,k in files.items():
                dest.write(struct.pack('<QQ240s',*mapping[k],n.encode()))
            dest.write(b[-16:])
            os.fchmod(dest.fileno(),0o700)
    with result.open('rb') as dest:
        print("Reassembled:",hashlib.file_digest(dest,'sha256').hexdigest())
if __name__ == '__main__':
    main()
