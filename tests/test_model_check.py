"""D9's transcript-vs-log model check: the exact ID in waves.jsonl against the model the alias resolved to (T4, D9)."""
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


if __name__ == "__main__":
    unittest.main()
