"""Retain only aggregate status counts for the Local readiness endpoint."""

import json
import re
import sys
from collections import Counter
from pathlib import Path


def aggregate(log, dest):
    statuses = Counter()
    with log.open("r", errors="replace") as lines:
        for line in lines:
            if "[GIN] [/v2/vectordb/collections/list]" not in line:
                continue
            status = re.search(r"\[code=(\d+)\]", line)
            if status:
                statuses[status.group(1)] += 1
    dest.write_text(
        json.dumps(
            dict(
                path="/v2/vectordb/collections/list", observed_http_codes=dict(statuses)
            ),
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    aggregate(Path(sys.argv[1]), Path(sys.argv[2]))
