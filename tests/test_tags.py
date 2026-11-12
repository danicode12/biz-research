import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import analysis_fixture as fx
import tags


class TagsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        fx.write_tree(self.run)

    def tearDown(self):
        self.tmp.cleanup()

    def test_rule_tags_from_vocab_keywords_and_items(self):
        out = tags.write_rule(self.run)
        got = tags.load_tags(self.run)
        self.assertEqual(got["c01-001"]["account"], ["utility-a"])
        self.assertEqual(got["c01-001"]["topic"], ["contracts"])  # keyword "paid" and by_item K04
        self.assertEqual(got["c01-004"]["basis"], ["management"])  # "mgmt" in the claim
        self.assertEqual(got["c01-005"]["basis"], ["statements"])
        self.assertEqual(got["d01-001"]["topic"], ["margin"])
        self.assertEqual(out["remainder"], [])  # every fixture row has a topic

    def test_rows_without_a_topic_go_to_tag_batches_and_agent_tags_are_unioned(self):
        t = json.loads(json.dumps(fx.TREE))
        t["vocab"]["topic"].pop("contact-center")
        fx.write_tree(self.run, t)
        self.assertEqual(tags.write_rule(self.run)["remainder"], ["c01-003"])
        specs = tags.batches(self.run, size=100)
        self.assertEqual(specs, [{"rows": ["c01-003"], "key": "tag:c01-003"}])
        (self.run / "analysis" / "tags").mkdir()
        (self.run / "analysis" / "tags" / "t01.jsonl").write_text(
            json.dumps({"id": "c01-003", "tags": {"topic": ["contracts"], "line": ["contact-center"]}}) + "\n")
        self.assertEqual(tags.load_tags(self.run)["c01-003"]["topic"], ["contracts"])
        self.assertEqual(tags.batches(self.run), [])  # already agent-tagged

    def test_tag_file_problem_rejects_missing_rows_and_values_outside_the_vocab(self):
        tags.write_rule(self.run)
        job = {"id": "t01", "rows": ["c01-003", "c01-004"]}
        (self.run / "analysis" / "tags").mkdir()
        p = self.run / "analysis" / "tags" / "t01.jsonl"
        p.write_text(json.dumps({"id": "c01-003", "tags": {"topic": ["margin"]}}) + "\n")
        self.assertIn("c01-004", tags.tag_file_problem(self.run, job))
        p.write_text("".join(json.dumps({"id": i, "tags": {"topic": ["weather"]}}) + "\n" for i in job["rows"]))
        self.assertIn("weather", tags.tag_file_problem(self.run, job))
        p.write_text("".join(json.dumps({"id": i, "tags": {"topic": ["margin"]}}) + "\n" for i in job["rows"]))
        self.assertEqual(tags.tag_file_problem(self.run, job), "")

    def test_audit_agreement_per_field(self):
        tags.write_rule(self.run)
        (self.run / "analysis" / "tags").mkdir()
        (self.run / "analysis" / "tags" / "t01.jsonl").write_text(
            json.dumps({"id": "c01-003", "tags": {"topic": ["contact-center"], "line": ["contact-center"]}}) + "\n")
        (self.run / "analysis" / "tags" / "t02.jsonl").write_text(
            json.dumps({"id": "c01-003", "tags": {"topic": ["contact-center"], "line": []}}) + "\n")
        self.assertEqual(tags.agreement(self.run, "t02"), {"topic": 1.0, "line": 0.0})
        spec = tags.audit_spec(self.run, frac=1.0, seed=1)
        self.assertEqual((spec["rows"], spec["audit"]), (["c01-003"], True))

    def _tagfile(self, name, *lines):
        d = self.run / "analysis" / "tags"
        d.mkdir(exist_ok=True)
        (d / f"{name}.jsonl").write_text("".join((l if isinstance(l, str) else json.dumps(l)) + "\n" for l in lines))

    def test_load_tags_ignores_lines_with_bad_id_or_tags(self):
        tags.write_rule(self.run)
        self._tagfile("t01", {"tags": {"topic": ["margin"]}}, {"id": ["x"], "tags": {"topic": ["margin"]}},
                      {"id": "c01-003", "tags": ["margin"]}, [1], {"id": "c01-003", "tags": {"topic": ["margin"]}})
        self.assertIn("margin", tags.load_tags(self.run)["c01-003"]["topic"])

    def test_tag_file_problem_never_raises_on_malformed_lines(self):
        tags.write_rule(self.run)
        job = {"id": "t01", "rows": ["c01-003"]}
        good = {"id": "c01-003", "tags": {"topic": ["margin"]}}
        for bad in ({"id": 5, "tags": {}}, {"id": ["c01-003"], "tags": {}}, {"id": "c01-003", "tags": ["margin"]},
                    {"id": "c01-003", "tags": {"topic": [["margin"]]}}, {"id": "c01-003", "tags": {"topic": [{"a": 1}]}},
                    {"id": "c01-003"}, [1]):
            self._tagfile("t01", good, bad)
            self.assertTrue(tags.tag_file_problem(self.run, job), bad)
        self._tagfile("t01", {"id": "c01-003", "tags": {"topic": "margin"}})  # bare string is one value
        self.assertEqual(tags.tag_file_problem(self.run, job), "")
        self._tagfile("t01", {"id": "c01-003", "tags": {}})  # a row with no applicable value is fine
        self.assertEqual(tags.tag_file_problem(self.run, job), "")
        self._tagfile("t01", good, {"id": "z99-001", "tags": {}})
        self.assertIn("rows not in the job: z99-001", tags.tag_file_problem(self.run, job))

    def test_agreement_skips_bad_lines_and_rejects_an_empty_audit(self):
        tags.write_rule(self.run)
        self._tagfile("t01", {"id": "c01-003", "tags": {"topic": ["margin"]}}, {"id": 1, "tags": {}}, "{bad")
        self._tagfile("t02", {"id": "c01-003", "tags": {"topic": ["margin"]}}, {"id": "c01-004", "tags": "x"})
        self.assertEqual(tags.agreement(self.run, "t02"), {"topic": 1.0})
        self._tagfile("t03", {"id": None, "tags": {}})
        for job in ("t03", "t04"):
            with self.assertRaisesRegex(ValueError, f"analysis/tags/{job}.jsonl has no tagged rows"):
                tags.agreement(self.run, job)

    def test_stray_files_ignored_and_job_ids_sort_numerically(self):
        tags.write_rule(self.run)
        self._tagfile("notes", {"id": "c01-003", "tags": {"topic": ["weather"]}})
        self._tagfile("t100", {"id": "c01-003", "tags": {"topic": ["margin"]}})
        self._tagfile("t11", {"id": "c01-003", "tags": {"topic": ["contracts"]}})
        self.assertNotIn("weather", tags.load_tags(self.run)["c01-003"]["topic"])
        self.assertEqual(tags.agreement(self.run, "t100"), {"topic": 0.0})  # t11 is the first tagging

    def test_blank_keywords_tag_nothing(self):
        t = json.loads(json.dumps(fx.TREE))
        t["vocab"]["topic"]["empty"] = ["", "  "]
        fx.write_tree(self.run, t)
        tags.write_rule(self.run)
        self.assertTrue(all("empty" not in v.get("topic", []) for v in tags.load_tags(self.run).values()))


if __name__ == "__main__":
    unittest.main()
