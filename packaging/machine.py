"""Derive instruction fields from this build. Never read an existing installer."""
import ctypes as C
import json
from pathlib import Path
from words import words

HERE=Path(__file__).resolve().parent
RECIPES=json.loads((HERE/"recipes.json").read_text())
COUNTS=[None]*84

def machine_rows(plans, image=False):
    for team, number, offset in (("native",81,0),("go",3,81)):
        keys=[k for k in plans if k[0]==team]
        if team == "native" and image:
            # The image includes different code sections. Keep the bytes and use
            # bounded XZ blocks instead of the compact build's instruction recipe.
            for k in keys:
                plans["image-code", k[1]] = [(p,n,0) for p,n,_ in plans.pop(k)]
            COUNTS[:number] = [[0] * 17 for _ in range(number)]
            continue
        rows=[row for k in keys for row in plans.pop(k)]
        if len(rows)!=number:
            raise ValueError("ELF layout changed, review the instruction recipe")
        order=RECIPES["order"] if team=="native" else list(range(number))
        assert sorted(order)==list(range(number))
        plans[team,0]=[(rows[i][0],rows[i][1],600+offset+i)for i in order]

def encode(src,mode):
    slot=mode-600
    assert 0<=slot<len(COUNTS) and COUNTS[slot] is None
    go=int(slot>=81)
    flags=6292696 if go else 14714064
    base=RECIPES['offsets'][slot]
    counts=(C.c_uint32*17)()
    output=C.create_string_buffer(len(src))
    fn=C.CDLL('./encode.so').roundtrip
    fn.argtypes=[C.c_void_p,C.c_void_p,C.c_size_t,C.c_int,C.c_uint32,C.c_uint32,C.c_uint,C.c_void_p]
    if fn(src,output,len(src),go,flags,base,slot,counts)!=1:
        raise ValueError(f'Instruction round trip failed for section {slot}')
    COUNTS[slot]=list(counts)
    return output.raw

def emit_counts():
    rows=['{'+','.join(map(str,row))+'}'for row in COUNTS]
    Path('src/counts.h').write_text('static const u32 code_counts[84][17]={\n'+',\n'.join(rows)+'\n};\n')
