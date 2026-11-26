# tests/test_analysis_jobs.py
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import analysis_fixture as fx
import analysis_jobs
import jobs
import packs
import tags


class AnalysisJobsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = fx.make_run(self.tmp.name)
        fx.write_tree(self.run)
        tags.write_rule(self.run)
        packs.build_all(self.run)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, rel, obj):
        p = self.run / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(obj if isinstance(obj, str) else json.dumps(obj))

    def test_new_types_get_their_letters(self):
        got = {t: jobs.new_job(self.run, t, {}) for t in jobs.ANALYSIS_TYPES}
        self.assertEqual({t: j[0] for t, j in got.items()},
                         {"tag": "t", "leaf": "l", "check": "h", "reduce": "u", "synth": "s", "integrate": "i",
                          "strategist": "o", "judge": "j", "reader": "q"})

    def test_leaf_results_are_validated_through_the_card(self):
        j = jobs.new_job(self.run, "leaf", {"leaf": "P1.1.1"})
        self.put(f"analysis/cards/{j}.json", fx.card())
        self.put(f"jobs/{j}.result.json", {"status": "complete", "outputs": [f"analysis/cards/{j}.json"]})
        self.assertEqual(jobs.check_result(self.run, j), "")
        self.put(f"analysis/cards/{j}.json", fx.card(contrary_considered=[]))
        self.assertIn("contrary_considered", jobs.check_result(self.run, j))

    def test_check_reduce_and_judge_outputs(self):
        h = jobs.new_job(self.run, "check", {"card": "l01"})
        self.put(f"analysis/checks/{h}.json", {"card": "l02", "pass": True, "notes": []})
        self.assertIn("card", analysis_jobs.problem(self.run, jobs._spec(self.run, h), {"outputs": []}))
        u = jobs.new_job(self.run, "reduce", {"sub": "P1.1"})
        self.put(f"analysis/reduce/{u}.json", {"sub": "P1.1", "answer": "a", "cards": ["l01"], "model_inputs": [],
                                               "conflicts": [{"status": "unresolved"}]})
        self.assertIn("settle", analysis_jobs.problem(self.run, jobs._spec(self.run, u), {"outputs": []}))
        j = jobs.new_job(self.run, "judge", {"mode": "rank"})
        self.put(f"analysis/judges/{j}.json", {"ranks": [{"strategy": "A", "rank": 1, "why": "x"}]})
        self.assertEqual(analysis_jobs.problem(self.run, jobs._spec(self.run, j), {"outputs": []}), "")

    def test_synth_module_names_carry_the_pillar_prefix(self):
        s = jobs.new_job(self.run, "synth", {"pillar": "P2"})
        self.put("analysis/pillars/P2.md", "# P2")
        self.put("analysis/model/p2.json", {"inputs": [{"name": "rev", "value": 1, "judgment": "x"}]})
        res = {"outputs": ["analysis/pillars/P2.md", "analysis/model/p2.json"]}
        self.assertIn("p2_", analysis_jobs.problem(self.run, jobs._spec(self.run, s), res))
        self.put("analysis/model/p2.json", {"inputs": [{"name": "p2_rev", "value": 1, "judgment": "x"}]})
        self.assertEqual(analysis_jobs.problem(self.run, jobs._spec(self.run, s), res), "")


    def test_odd_shapes_give_a_problem_never_an_exception(self):
        odd = [None, 7, "s", [], {}, [1], {"x": 1}, True]
        cases = [("check", {}), ("reduce", {"sub": "P1.1"}), ("strategist", {}), ("judge", {"mode": "rank"}),
                 ("judge", {"mode": "adjudicate"}), ("judge", {"mode": "advocate"}), ("reader", {})]
        reduce_base = {"sub": "P1.1", "answer": "a", "cards": [], "model_inputs": [], "conflicts": []}
        for t, spec in cases:
            jid = jobs.new_job(self.run, t, spec)
            d = {"check": "checks", "reduce": "reduce", "strategist": "strategies", "judge": "judges", "reader": "reader"}[t]
            for o in odd + [{**reduce_base, "conflicts": v} for v in odd] + [{"ranks": v} for v in odd] \
                    + [{"strategies": [v]} for v in odd] + [{"strategies": [{"name": "n", "moves": v, "scenario": "s"}]}
                                                              for v in odd] + [{"issues": [v]} for v in odd]:
                self.put(f"analysis/{d}/{jid}.json", o)
                got = analysis_jobs.problem(self.run, jobs._spec(self.run, jid), {"outputs": []})
                self.assertIsInstance(got, str)
        j = jobs.new_job(self.run, "judge", {"mode": ["rank"]})  # an unhashable mode is a problem, not a TypeError
        self.assertIn("mode", analysis_jobs.problem(self.run, jobs._spec(self.run, j), {"outputs": []}))
        self.put(f"analysis/judges/{j}.json", "[" * 100000)  # nested past the recursion limit
        j = jobs.new_job(self.run, "judge", {"mode": "rank"})
        self.put(f"analysis/judges/{j}.json", "[" * 100000)
        self.assertIn("ranks", analysis_jobs.problem(self.run, jobs._spec(self.run, j), {"outputs": []}))
        s = jobs.new_job(self.run, "synth", {"pillar": "P2"})
        res = {"outputs": ["analysis/pillars/P2.md", "analysis/model/p2.json"]}
        self.put("analysis/pillars/P2.md", "# P2")
        for mod in (5, [], {"inputs": 5}, {"inputs": {"p2_a": 1}}, {"workings": "x"}, {"outputs": [None, 3]}):
            self.put("analysis/model/p2.json", mod)
            self.assertIsInstance(analysis_jobs.problem(self.run, jobs._spec(self.run, s), res), str)
        self.put("analysis/model/p2.json", {"inputs": 5})
        self.assertIn("inputs", analysis_jobs.problem(self.run, jobs._spec(self.run, s), res))
        for outs in (None, "x", [1, None], ["analysis/pillars/P2.md"]):
            self.assertIn("outputs", analysis_jobs.problem(self.run, jobs._spec(self.run, s), {"outputs": outs}))


if __name__ == "__main__":
    unittest.main()
