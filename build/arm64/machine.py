"""Generate the decoder tables for this ARM64 profile."""
from pathlib import Path
from words import words

COUNTS = [[0] * 17 for _ in range(84)]


def emit_counts():
    rows=['{'+','.join(map(str,row))+'}'for row in COUNTS]
    Path('src/counts.h').write_text('static const u32 code_counts[84][17]={\n'+',\n'.join(rows)+'\n};\n')
