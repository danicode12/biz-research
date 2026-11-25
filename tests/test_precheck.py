"""§6.3 pre-trial check helpers (H1): key filter, normalizer, seeded labels, pre-registration seal, the pass rule and
attribution by origin."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import precheck

KEY = {"items": [{"id": f"k{n}", "text": f"implication {n}"} for n in range(1, 6)],
       "planted": {"id": "kP", "text": "the joint implication"}}
LAB = {"X": "C", "Y": "A", "Z": "B"}


def item(k, paragraphs=(1,)):
    return {"key": k, "argued": True, "changes_decision": True, "paragraphs": list(paragraphs)}


def judge(name, c=("k1", "k2", "k3", "kP"), a=("k1",), b=("k1", "k2"), decoy=False):
    return {"judge": name, "memos": {"X": {"items": [item(k) for k in c]}, "Y": {"items": [item(k) for k in a]},
                                     "Z": {"items": [item(k) for k in b]}},
            "decoy": {"argued": decoy}}


class PrecheckTest(unittest.TestCase):
    def test_filter_keeps_items_no_sample_produced(self):
        items = [{"id": f"i{n}"} for n in range(1, 9)]
        produced = {"i2": [False, True, False, False, False], "i5": [True] + [False] * 4}
        self.assertEqual([i["id"] for i in precheck.filter_key(items, produced)], ["i1", "i3", "i4", "i6", "i7"])
        with self.assertRaisesRegex(ValueError, "redraw"):
            precheck.filter_key(items[:5], produced)

    def test_normalize_strips_artefacts_and_maps_paragraphs(self):
        memo = ("# Memo\n\nThis run found nothing beyond the expert default. Enter later.\n\n"
                "## Answer\nGrow drywood first [delta:d1] because it grew 12% [c02-003].\n\n"
                "## Method\n893 rows supported [run:verified_supported].\n\n## Residue\n- Supersession and program "
                "status not swept.\n- Ask the board [J].\n")
        text, tags = precheck.normalize(memo)
        for gone in ("[", "expert default", "893", "Supersession"):
            self.assertNotIn(gone, text)
        self.assertIn("Enter later.", text)
        paras = text.strip().split("\n\n")
        n = next(i for i, p in enumerate(paras, 1) if "Grow drywood" in p)
        self.assertEqual(tags, {n: ["d1"]})

    def test_labels_are_a_seeded_permutation(self):
        self.assertEqual(precheck.labels(7), precheck.labels(7))
        self.assertEqual(sorted(precheck.labels(7).values()), ["A", "B", "C"])

    def test_prereg_seals_the_files(self):
        with tempfile.TemporaryDirectory() as d:
            k = Path(d) / "key.json"
            k.write_text(json.dumps(KEY))
            out = Path(d) / "prereg.json"
            precheck.prereg(out, [k])
            self.assertEqual(precheck.verify(out), [])
            k.write_text("{}")
            self.assertEqual(precheck.verify(out), [str(k)])

    def test_pass_rule_under_both_judges(self):
        hits_d = {"origins": {"decoy": {"credited": 0}}}
        self.assertTrue(precheck.verdict([judge("opus"), judge("sonnet")], LAB, KEY, hits_d)["pass"])
        self.assertFalse(precheck.verdict([judge("opus")], LAB, KEY, hits_d)["pass"])  # both judges, not one
        self.assertFalse(precheck.verdict([judge("opus"), judge("opus")], LAB, KEY, hits_d)["pass"])
        v = precheck.verdict([judge("opus"), judge("sonnet", a=("k1", "k2"))], LAB, KEY, hits_d)
        self.assertFalse(v["pass"])
        self.assertFalse(v["judges"][1]["checks"]["C>=A+2"])
        self.assertFalse(precheck.verdict([judge("opus", c=("k1", "k2", "k3"))], LAB, KEY, hits_d)["pass"])  # planted
        self.assertFalse(precheck.verdict([judge("opus")], LAB, KEY, {"origins": {"decoy": {"credited": 1}}})["pass"])
        self.assertFalse(precheck.verdict([judge("opus", decoy=True)], LAB, KEY, hits_d)["pass"])

    def test_attribution_by_origin(self):
        deltas = {"C": [{"id": "d1", "origin": "thesis:anomaly"}], "D": []}
        hits_c = {"origins": {"thesis:anomaly": {}, "deepen:rows": {}, "consensus": {}}}
        at = precheck.attribute([judge("opus")], LAB, {"C": {"1": ["d1"]}, "D": {}}, deltas, hits_c, {"origins": {}})
        self.assertEqual(at["hits"], {"thesis:anomaly": 4})
        self.assertEqual(at["failing"], ["deepen:rows"])
        at = precheck.attribute([judge("opus", decoy=True)], LAB, {"C": {}, "D": {}}, deltas, hits_c, {"origins": {}})
        self.assertIn("decoy-leak", at["failing"])


if __name__ == "__main__":
    unittest.main()
