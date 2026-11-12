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

    def _kept(self, leaf, cap):
        old = packs.CAP
        packs.CAP = cap
        try:
            return [r["id"] for r in packs.rows_for(self.run, leaf) if not r["internal"] and not r["contrary"]]
        finally:
            packs.CAP = old

    def test_ranking_and_cap_keep_the_most_credible_rows(self):
        # the margin topic has only two capped rows (both B), so the cap keeps exactly those and the contrary one survives
        self.assertEqual(self._kept("P1.1.1", 2), ["c01-004", "c01-006"])
        self.assertIn("c01-005", [r["id"] for r in packs.rows_for(self.run, "P1.1.1")])  # contrary rows survive the cap
        # a leaf matching every row: credibility is 3 everywhere, so reliability decides (A before B before C)
        fx.write_tree(self.run, {**fx.TREE, "leaves": [{"id": "ALL", "sub": "P1.1", "question": "all", "tags": {}}]})
        self.assertEqual(self._kept("ALL", 2), ["c01-001", "c01-002"])
        self.assertNotIn("c01-003", self._kept("ALL", 4))  # the lone C row is the first to go

    def test_affected_lists_leaves_whose_pack_changes(self):
        packs.build_all(self.run)
        self.assertEqual(packs.affected(self.run), [])
        (self.run / "analysis" / "tags").mkdir()
        (self.run / "analysis" / "tags" / "t01.jsonl").write_text(
            json.dumps({"id": "c01-003", "tags": {"account": ["utility-a"]}}) + "\n")
        self.assertEqual(packs.affected(self.run), ["P2.1.1"])

    def test_affected_sees_a_tag_change_on_a_kept_row(self):
        packs.build_all(self.run)
        (self.run / "analysis" / "tags").mkdir()
        (self.run / "analysis" / "tags" / "t01.jsonl").write_text(
            json.dumps({"id": "c01-004", "tags": {"basis": ["statements"]}}) + "\n")  # rule tagged it management; still matches topic margin
        self.assertEqual(packs.affected(self.run), ["P1.1.1"])

    def test_affected_sees_a_contrary_flip_on_a_kept_row(self):
        packs.build_all(self.run)
        (self.run / "verification" / "v01.verdicts.jsonl").write_text(
            json.dumps({"id": "c01-004", "lens": "refetch", "verdict": "partial"}) + "\n")
        merge.merge(self.run)
        self.assertTrue(next(r for r in packs.rows_for(self.run, "P1.1.1") if r["id"] == "c01-004")["contrary"])
        self.assertEqual(packs.affected(self.run), ["P1.1.1"])

    def test_affected_ignores_credibility_churn(self):
        # verification waves change credibility on most rows; rows that become unusable leave the pack (membership)
        packs.build_all(self.run)
        p = self.run / "analysis" / "packs" / "P1.1.1.jsonl"
        p.write_text("".join(json.dumps({**r, "credibility": 1}) + "\n" for r in read_jsonl(p)))
        self.assertEqual(packs.affected(self.run), [])

    def test_a_never_built_pack_is_affected(self):
        packs.build_all(self.run)
        (self.run / "analysis" / "packs" / "P2.1.1.jsonl").unlink()
        self.assertEqual(packs.affected(self.run), ["P2.1.1"])

    def test_unknown_leaf_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "no leaf"):
            packs.build(self.run, "P9.9.9")


if __name__ == "__main__":
    unittest.main()
