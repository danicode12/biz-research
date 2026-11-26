"""§6.3 pre-trial check helpers (H1): key filter, normalizer, seeded labels, pre-registration seal, the pass rule and
attribution by origin. The gate fails closed: a malformed input refuses rather than passes."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import depth_memo
import precheck

KEY = {"items": [{"id": f"k{n}", "text": f"implication {n}"} for n in range(1, 6)],
       "planted": {"id": "kP", "text": "the joint implication"}}
LAB = {"X": "C", "Y": "A", "Z": "B"}
HITS_D = {"origins": {"decoy": {"cards": 2, "credited": 0}}}


def item(k, paragraphs=(1,)):
    return {"key": k, "argued": True, "changes_decision": True, "paragraphs": list(paragraphs)}


def judge(name, c=("k1", "k2", "k3", "kP"), a=("k1",), b=("k1", "k2"), decoy=False):
    return {"judge": name, "memos": {"X": {"items": [item(k) for k in c]}, "Y": {"items": [item(k) for k in a]},
                                     "Z": {"items": [item(k) for k in b]}},
            "decoy": {"argued": decoy}}


def both(**kw):
    return [judge("opus", **kw), judge("sonnet")]


class PrecheckTest(unittest.TestCase):
    def test_filter_keeps_items_no_sample_produced(self):
        items = [{"id": f"i{n}"} for n in range(1, 9)]
        produced = {"i2": [False, True, False, False, False], "i5": [True] + [False] * 4}
        self.assertEqual([i["id"] for i in precheck.filter_key(items, produced)], ["i1", "i3", "i4", "i6", "i7"])
        with self.assertRaisesRegex(ValueError, "redraw"):
            precheck.filter_key(items[:5], produced)
        with self.assertRaisesRegex(ValueError, "not key-maker items: i9"):
            precheck.filter_key(items, {"i9": [True]})

    def test_normalize_strips_artefacts_and_maps_paragraphs(self):
        memo = ("# Memo\n\n_Run arm-C-depth, 2026-11-25. Every number cites a ledger ID; IDs resolve in ledger.csv._"
                "\n\n"
                "This run found nothing beyond the expert default. Enter later.\n\n"
                "## Answer\nGrow drywood first [delta:d1] because it grew 12% [c02-003].\n\n"
                "## Method\n893 rows supported [run:verified_supported].\n\n## Residue\n- Supersession and program "
                "status not swept.\n- Ask the board [J].\n- See [the filing](https://example.com/f) first.\n")
        text, tags = precheck.normalize(memo)
        for gone in ("[", "expert default", "893", "Supersession", "_Run", "arm-C", "https://"):
            self.assertNotIn(gone, text)
        self.assertIn("Enter later.", text)
        self.assertIn("## Answer\nGrow drywood first because it grew 12%.", text)  # heading line kept
        self.assertIn("## Residue\n- Ask the board.\n- See the filing first.", text)  # bullets and link text survive
        paras = text.strip().split("\n\n")
        n = next(i for i, p in enumerate(paras, 1) if "Grow drywood" in p)
        self.assertEqual(tags, {n: ["d1"]})

    def test_the_changed_opening_is_a_process_artefact(self):  # v1.3 review C2: it would unblind a depth arm
        self.assertIn(depth_memo.CHANGED, precheck.ARTEFACTS)  # the tool is stdlib-only: its copy must match
        bare = "# Memo\n\nEnter later.\n\n## Answer\nDo not enter now [c02-003].\n"
        line = (f"{depth_memo.CHANGED[0].upper()}{depth_memo.CHANGED[1:]}: the expert default (card j01) recommended "
                "a three-building pilot; the red team and referees withdrew it.")
        for opening in (f"{line} Enter later.", f"{line.replace(chr(39), chr(8217))} Enter later.",
                        f"Enter later. {line}", f"{line}\n\nEnter later."):
            with self.subTest(opening=opening):
                memo = f"# Memo\n\n{opening}\n\n## Answer\nDo not enter now [c02-003].\n"
                self.assertEqual(precheck.normalize(memo), precheck.normalize(bare))

    def test_normalize_keeps_non_citation_bracket_text(self):  # harness review C1
        text, _ = precheck.normalize("Margins hold [c09-023, vendor-grade] for now.\n")
        self.assertEqual(text, "Margins hold (vendor-grade) for now.\n")
        text, _ = precheck.normalize("The range is [range 3%, see note and later.\n\n- one [c01-001]\n- two\n- three\n")
        self.assertIn("[range 3%, see note and later.", text)  # an unbalanced [ stays literal
        self.assertIn("- one\n- two\n- three", text)  # the list items survive
        text, _ = precheck.normalize("Cost rose [see note] a lot.\n")
        self.assertEqual(text, "Cost rose [see note] a lot.\n")  # any other bracket keeps its text
        text, _ = precheck.normalize("Grew 12% [c02-003, calc-001; r01-008] and 3 [J] [run:verified_supported].\n")
        self.assertEqual(text, "Grew 12% and 3.\n")  # a pure citation bracket is dropped as before
        text, tags = precheck.normalize("Grow first [delta:d1] now.\n")
        self.assertEqual((text, tags), ("Grow first now.\n", {1: ["d1"]}))

    def test_normalize_refuses_an_unexpected_deletion(self):
        # a synthetic stage that drops a word without recording it as a known artefact
        silent = lambda unit, removed=None: unit.replace("vendor-grade", "")  # noqa: E731
        with mock.patch.object(precheck, "_clean", silent):
            with self.assertRaisesRegex(ValueError, "grade, vendor"):
                precheck.normalize("Margins hold vendor-grade for now.\n")

    def test_labels_are_a_seeded_permutation(self):
        self.assertEqual(precheck.labels(7), precheck.labels(7))
        self.assertEqual(sorted(precheck.labels(7).values()), ["A", "B", "C"])

    def test_prereg_seals_the_files(self):
        with tempfile.TemporaryDirectory() as d:
            k = Path(d) / "key.json"
            k.write_text(json.dumps(KEY))
            out = Path(d) / "prereg.json"
            with self.assertRaisesRegex(ValueError, "at least one file"):
                precheck.prereg(out, [])
            precheck.prereg(out, [k])
            with self.assertRaisesRegex(ValueError, "exists"):
                precheck.prereg(out, [k])
            self.assertEqual(precheck.verify(out), [])
            k.write_text("{}")
            self.assertEqual(precheck.verify(out), [str(k)])

    def test_pass_rule_under_both_judges(self):
        self.assertTrue(precheck.verdict(both(), LAB, KEY, HITS_D)["pass"])
        self.assertFalse(precheck.verdict([judge("opus")], LAB, KEY, HITS_D)["pass"])  # both judges, not one
        self.assertFalse(precheck.verdict([judge("opus"), judge("opus")], LAB, KEY, HITS_D)["pass"])
        v = precheck.verdict([judge("opus"), judge("sonnet", a=("k1", "k2"))], LAB, KEY, HITS_D)
        self.assertFalse(v["pass"])
        self.assertFalse(v["judges"][1]["checks"]["C>=A+2"])

    def test_planted_guard(self):
        v = precheck.verdict(both(c=("k1", "k2", "k3")), LAB, KEY, HITS_D)
        self.assertFalse(v["pass"])
        self.assertEqual([j["checks"]["planted"] for j in v["judges"]], [False, True])

    def test_decoy_guards(self):
        credited = {"origins": {"decoy": {"cards": 2, "credited": 1}}}
        v = precheck.verdict(both(), LAB, KEY, credited)
        self.assertFalse(v["pass"])
        self.assertEqual([j["checks"]["decoy"] for j in v["judges"]], [False, False])
        v = precheck.verdict(both(decoy=True), LAB, KEY, HITS_D)
        self.assertFalse(v["pass"])
        self.assertEqual([j["checks"]["decoy"] for j in v["judges"]], [False, True])

    def test_verdict_fails_closed_on_malformed_setup(self):
        def refused(js, lab=LAB, key=KEY, hits_d=HITS_D):
            v = precheck.verdict(js, lab, key, hits_d)
            self.assertFalse(v["pass"])
            return v
        v = refused(both(), lab={"X": "C", "Y": "A", "Z": "A"})
        self.assertFalse(v["checks"]["labels"])
        js = both()
        del js[1]["memos"]["Z"]
        self.assertFalse(refused(js)["judges"][1]["checks"]["memos"])
        js = both()
        js[0]["decoy"] = {}
        self.assertFalse(refused(js)["judges"][0]["checks"]["decoy-marked"])
        js[0]["decoy"] = {"argued": "no"}
        self.assertFalse(refused(js)["judges"][0]["checks"]["decoy-marked"])
        self.assertFalse(refused(both(), hits_d={"origins": {}})["checks"]["decoy-cards"])
        one_card = {"origins": {"decoy": {"cards": 1, "credited": 0}}}
        self.assertFalse(refused(both(), hits_d=one_card)["checks"]["decoy-cards"])
        self.assertFalse(refused(both(), key={**KEY, "items": KEY["items"][:4]})["checks"]["key"])
        self.assertFalse(refused(both(), key={**KEY, "planted": {"id": "k1", "text": "x"}})["checks"]["key"])
        # the reviewer's case: two judges with only the C memo, no decoy marks, an empty hits.json
        bare = [{"judge": n, "memos": {"X": judge(n)["memos"]["X"]}} for n in ("opus", "sonnet")]
        v = refused(bare, hits_d={})
        self.assertTrue(v["refused"])

    def test_key_ids_are_non_empty_strings(self):  # final review M8: a None id was "hit" by an item with no key
        for bad in (None, "", ["k1"], {"id": "k1"}):
            items = [{"id": bad, "text": "x"}] + KEY["items"][1:]
            js = [judge(n, c=("k2", "k3", "kP")) for n in ("opus", "sonnet")]
            for j in js:
                j["memos"]["X"]["items"].append({"argued": True, "changes_decision": True, "paragraphs": [1]})
            v = precheck.verdict(js, LAB, {**KEY, "items": items}, HITS_D)
            self.assertFalse(v["checks"]["key"], bad)
            self.assertFalse(v["pass"], bad)
        for bad in (None, ["kP"], "kP"):
            v = precheck.verdict(both(), LAB, {**KEY, "planted": bad if bad == "kP" else {"id": bad}}, HITS_D)
            self.assertFalse(v["checks"]["key"], bad)

    def test_a_malformed_judge_file_never_hides_the_verdict(self):  # final review M8: attribute ran before print
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            bad = judge("opus")
            bad["memos"]["X"]["items"][0]["paragraphs"] = ["one", None, {"p": 1}]
            bad["decoy"] = {"argued": False}
            files = {"lab": LAB, "key": KEY, "j1": bad, "j2": judge("sonnet"), "hc": {"origins": {}},
                     "hd": HITS_D, "dc": {"deltas": [{"id": ["d1"]}, "d2"]}, "dd": [], "mc": {"x": 1}, "md": {}}
            for name, body in files.items():
                (d / f"{name}.json").write_text(json.dumps(body))
            p = lambda n: str(d / f"{n}.json")  # noqa: E731
            argv = ["score", p("lab"), p("key"), p("j1"), p("j2"), "--hits-c", p("hc"), "--hits-d", p("hd"),
                    "--delta-c", p("dc"), "--delta-d", p("dd"), "--map-c", p("mc"), "--map-d", p("md")]
            with contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as e:
                precheck.main(argv)
            self.assertEqual(e.exception.code, 0)
            self.assertTrue(json.loads(out.getvalue())["pass"])
            with mock.patch.object(precheck, "attribute", side_effect=KeyError("memos")), \
                    contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit):
                precheck.main(argv)
            got = json.loads(out.getvalue())
            self.assertTrue(got["pass"])
            self.assertEqual(got["attribute_error"], "KeyError: 'memos'")

    def test_attribution_by_origin(self):
        deltas = {"C": [{"id": "d1", "origin": "thesis:anomaly"}, {"id": "d2", "origin": "referee:M4"}], "D": []}
        hits_c = {"origins": {o: {} for o in ("thesis:anomaly", "deepen:rows", "consensus", "referee:M4", "redteam",
                                              "reconcile", "assumption", "unknown")}}
        pmap = {"C": {"1": ["d1", "d2", "dX"]}, "D": {}}
        at = precheck.attribute([judge("opus", c=("k1", "k2", "k3", "kP", "zz"))], LAB, pmap, deltas, hits_c,
                                {"origins": {}}, KEY)
        self.assertEqual(at["hits"], {"thesis:anomaly": 4})  # "zz" is no key item; referee and unknown never credit
        self.assertEqual(at["failing"], ["deepen:rows"])
        at = precheck.attribute([judge("opus", decoy=True)], LAB, {"C": {}, "D": {}}, deltas, hits_c, {"origins": {}},
                                KEY)
        self.assertIn("decoy-leak", at["failing"])

    def test_score_refuses_a_broken_seal(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            files = {"lab": LAB, "key": KEY, "j1": judge("opus"), "j2": judge("sonnet"), "hc": {"origins": {}},
                     "hd": HITS_D, "dc": {"deltas": []}, "dd": {"deltas": []}, "mc": {}, "md": {}}
            for name, body in files.items():
                (d / f"{name}.json").write_text(json.dumps(body))
            p = lambda n: str(d / f"{n}.json")  # noqa: E731
            argv = ["score", p("lab"), p("key"), p("j1"), p("j2"), "--hits-c", p("hc"), "--hits-d", p("hd"),
                    "--delta-c", p("dc"), "--delta-d", p("dd"), "--map-c", p("mc"), "--map-d", p("md"),
                    "--prereg", str(d / "prereg.json")]
            precheck.prereg(d / "prereg.json", [p("key")])
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as e:
                precheck.main(argv)
            self.assertEqual(e.exception.code, 0)
            (d / "key.json").write_text(json.dumps({**KEY, "planted": {"id": "kQ", "text": "moved"}}))
            with contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as e:
                precheck.main(argv)
            self.assertIn("pre-registration changed", str(e.exception.code))
            self.assertEqual(out.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
