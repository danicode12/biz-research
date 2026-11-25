"""D9's transcript-vs-log model check: the exact ID in waves.jsonl against the model the alias resolved to (T4, D9)."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import model_check


class ModelCheckTest(unittest.TestCase):
    def test_verdicts(self):
        with tempfile.TemporaryDirectory() as d:
            w = Path(d) / "waves.jsonl"
            w.write_text(json.dumps({"wave": 1, "event": "launch", "models": {"c01": "claude-opus-5-5",
                                                                              "j01": "claude-opus-5-5"}}) + "\n"
                         + json.dumps({"wave": 1, "event": "done"}) + "\n")
            logged = model_check.logged_models(w)
        self.assertEqual(logged, {"c01": "claude-opus-5-5", "j01": "claude-opus-5-5"})
        out = model_check.check(logged, {"c01": "claude-opus-5-5-20261101", "j01": "claude-opus-5-6", "a01": "x"})
        self.assertEqual({k: v["verdict"] for k, v in out["jobs"].items()},
                         {"a01": "not logged", "c01": "match", "j01": "drift"})
        self.assertEqual(out["jobs"]["c01"]["alias"], "opus")
        self.assertFalse(out["pass"])
        self.assertTrue(model_check.check(logged, {"c01": "claude-opus-5-5"})["pass"])
        self.assertEqual(model_check.check(logged, {"c01": "claude-sonnet-5-5"})["jobs"]["c01"]["verdict"], "mismatch")
        self.assertEqual(model_check.check(logged, {"c01": "claude-opuslike-5-5"})["jobs"]["c01"]["verdict"], "mismatch")

    def test_a_bare_alias_is_unresolved_and_an_empty_observation_fails(self):
        logged = {"c01": "claude-opus-5-5"}
        out = model_check.check(logged, {"c01": "opus"})
        self.assertEqual(out["jobs"]["c01"]["verdict"], "unresolved")
        self.assertFalse(out["pass"])
        self.assertEqual(model_check.check(logged, {"c01": "Opus 5.5"})["jobs"]["c01"]["verdict"], "unresolved")
        self.assertEqual(model_check.check(logged, {}), {"jobs": {}, "pass": False})

    def test_non_dict_lines_are_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            w = Path(d) / "waves.jsonl"
            w.write_text('[1, 2]\n"text"\n' + json.dumps({"event": "launch", "models": {"c01": "claude-opus-5-5"}}) + "\n")
            self.assertEqual(model_check.logged_models(w), {"c01": "claude-opus-5-5"})

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            model_check.main(list(args))
        return cm.exception.code, out.getvalue() + err.getvalue()

    def test_cli_exit_codes_usage_and_the_unresolved_hint(self):
        with tempfile.TemporaryDirectory() as d:
            w, o = Path(d) / "waves.jsonl", Path(d) / "observed.json"
            w.write_text(json.dumps({"event": "launch", "models": {"c01": "claude-opus-5-5"}}) + "\n")
            o.write_text(json.dumps({"c01": "claude-opus-5-5"}))
            self.assertEqual(self.cli(str(w), str(o))[0], 0)
            o.write_text(json.dumps({"c01": "opus"}))
            code, text = self.cli(str(w), str(o))
            self.assertEqual(code, 1)
            self.assertIn("resolved `model` field", text)
        code, text = self.cli()
        self.assertEqual(code, 2)
        self.assertIn("usage", text.lower())
        self.assertNotIn("Traceback", text)


if __name__ == "__main__":
    unittest.main()
