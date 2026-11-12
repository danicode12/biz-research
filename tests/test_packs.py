# tests/test_packs.py
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import analysis_fixture as fx
import calc
import merge
import packs
import tags
from common import read_jsonl


class PacksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        fx.write_tree(self.run)
        tags.write_rule(self.run)

    def tearDown(self):
        self.tmp.cleanup()

    def test_pack_holds_matching_rows_internal_rows_contrary_flags_and_calc_rows_on_its_inputs(self):
        calc.calc(self.run, ["c01-004", "c01-006"], "(a+b)/2", "mean of two margin reports", "%")
        merge.merge(self.run)
        s = packs.build(self.run, "P1.1.1")
        lines = {r["id"]: r for r in read_jsonl(self.run / "analysis" / "packs" / "P1.1.1.jsonl")}
        self.assertEqual(sorted(i for i in lines if i.startswith(("c01", "d01"))),
                         ["c01-004", "c01-005", "c01-006", "d01-001"])
        self.assertTrue(lines["d01-001"]["internal"])
        self.assertTrue(lines["c01-005"]["contrary"])  # 52% against a median of 24.65%, two or more origins
        self.assertFalse(lines["c01-004"]["contrary"])
        self.assertIn("calc-001", lines)
        self.assertEqual((s["internal"], s["contrary"], s["calc"]), (1, 1, 1))
        self.assertNotIn("c01-001", lines)  # another topic

    def test_ranking_and_cap_keep_the_most_credible_rows(self):
        old = packs.CAP
        packs.CAP = 2
        try:
            got = [r["id"] for r in packs.rows_for(self.run, "P1.1.1") if not r["internal"] and not r["contrary"]]
        finally:
            packs.CAP = old
        self.assertEqual(len(got), 2)
        self.assertIn("c01-005", [r["id"] for r in packs.rows_for(self.run, "P1.1.1")])  # contrary rows survive the cap

    def test_affected_lists_leaves_whose_pack_changes(self):
        packs.build_all(self.run)
        self.assertEqual(packs.affected(self.run), [])
        (self.run / "analysis" / "tags").mkdir()
        (self.run / "analysis" / "tags" / "t01.jsonl").write_text(
            json.dumps({"id": "c01-003", "tags": {"account": ["utility-a"]}}) + "\n")
        self.assertEqual(packs.affected(self.run), ["P2.1.1"])

    def test_unknown_leaf_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "no leaf"):
            packs.build(self.run, "P9.9.9")


if __name__ == "__main__":
    unittest.main()
