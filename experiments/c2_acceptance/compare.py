"""Pairwise equality is necessary, not sufficient. Check the pinned set and the oracles too."""
import json
import sys
from pathlib import Path


def differences(left, right, names):
    keys = set(left) | set(right) | set(names)
    return {key: {"local": left.get(key), "compose": right.get(key)}
            for key in sorted(keys)
            if key not in names or key not in left or key not in right
            or left[key] != right[key] or left[key].get("met", True) is not True}


if __name__ == "__main__":
    out = Path(sys.argv[1])
    with Path(__file__).with_name("contract.json").open() as f:
        expected = json.load(f)[sys.argv[2]]
    left, right = [json.loads((out / (s + ".json")).read_text()) for s in ("local", "compose")]
    diff = differences(left, right, set(expected))
    (out / "diff.json").write_text(json.dumps(diff, indent=2, ensure_ascii=False) + "\n")
    print(out.name, "expected", len(expected), "unequal, missing or unexpected", len(diff), list(diff)[:12])
    sys.exit(int(bool(diff)))
