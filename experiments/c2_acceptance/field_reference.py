"""Collect the five field checks on a clean same-version Compose instance."""
import json
from pathlib import Path
import sys

from pair import instance, L

sys.path.insert(0, str(L / "benchmark"))
import field_matrix


def main(path):
    keys = [row[0] for row in field_matrix.FIELDS]
    with instance("compose", path.parent) as uri:
        reference = field_matrix.run(uri, "compose", "write", keys)
    if len(reference) != 5 or sorted(reference) != sorted(keys):
        raise RuntimeError("Incomplete Compose field reference")
    with path.open("x") as output:
        json.dump(reference, output, sort_keys=True, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
