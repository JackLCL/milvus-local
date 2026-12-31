"""Sanity checks for differential failures, replaying recorded fixtures offline."""

import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import check


class ComparatorReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ.get("ADMIN_OUTPUT", check.IDLE / "accept/admin"))
        cls.run_dir = (
            cls.root / json.loads((cls.root / "summary.json").read_text())["run"]
        )

    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name) / "run-replay"
        self.folder.mkdir()
        self.pair = {
            side: json.loads((self.run_dir / (side + ".json")).read_text())
            for side in ("local", "compose")
        }

    def rejected(self, name, expected):
        for side, data in self.pair.items():
            (self.folder / (side + ".json")).write_text(json.dumps(data))
        with redirect_stdout(StringIO()), self.assertRaises(SystemExit) as failure:
            check.compare(self.folder)
        self.assertEqual(failure.exception.code, 2)
        summary = json.loads((self.folder / "summary.json").read_text())
        case = next(c for c in summary["cases"] if c["case"] == name)
        self.assertEqual(case["verdict"], expected)

    def test_shared_failure(self):
        for side in self.pair.values():
            side["cases"]["expiry.visible"]["status"] = "bad_value"
        self.rejected("expiry.visible", "both_unexpected")

    def test_missing_case(self):
        del self.pair["compose"]["cases"]["bulk.get_ids"]
        self.rejected("bulk.get_ids", "difference")

    def test_changed_rows(self):
        self.pair["local"]["cases"]["bulk.get_ids"]["value"] = [1, 2, 3]
        self.rejected("bulk.get_ids", "difference")

    def test_changed_wire(self):
        self.pair["local"]["cases"]["expiry.visible"]["wire"] = ["Query=100"]
        self.rejected("expiry.visible", "difference")

    def test_sdk_only(self):
        self.pair["local"]["cases"]["expiry.visible"]["rpc"] = []
        self.rejected("expiry.visible", "test_error")


if __name__ == "__main__":
    unittest.main()
