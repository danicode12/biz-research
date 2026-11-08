import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import common


class CommonTest(unittest.TestCase):
    def test_env_wins_over_shared_file(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "k.env"
            f.write_text("# comment\nA=1\nB=2\n")
            with mock.patch.dict(os.environ, {"B": "9"}):
                self.assertEqual(common.load_keys(f), {"A": "1", "B": "9"})

    def test_shared_keys_file_has_both_keys(self):
        keys = common.load_keys()
        self.assertTrue(keys.get("CENSUS_API_KEY"))
        self.assertTrue(keys.get("FRED_API_KEY"))

    def test_read_jsonl_skips_truncated_line(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.jsonl"
            p.write_text('{"a": 1}\n{"b": ')
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(common.read_jsonl(p), [{"a": 1}])
            self.assertIn("skipped undecodable line 2", err.getvalue())

    def test_read_jsonl_survives_truncated_multibyte(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.jsonl"
            data = '{"a": "ñ"}\n{"b": "ñ'.encode("utf-8")
            p.write_bytes(data[:-1])
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(common.read_jsonl(p), [{"a": "ñ"}])
            self.assertIn("skipped undecodable line 2", err.getvalue())

    def test_norm(self):
        self.assertEqual(common.norm("Él  “dijo”\n—hola"), 'el "dijo" -hola')

    def test_jsonl_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x" / "a.jsonl"
            common.append_jsonl(p, {"a": 1})
            common.append_jsonl(p, {"b": "ñ"})
            self.assertEqual(common.read_jsonl(p), [{"a": 1}, {"b": "ñ"}])
            self.assertEqual(common.read_jsonl(Path(d) / "missing.jsonl"), [])

    def test_run_dir_resolves_slug_under_research(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch("pathlib.Path.cwd", return_value=Path(d)):
                self.assertEqual(common.run_dir("2026-11-08-x"), Path(d) / "research" / "2026-11-08-x")

    def test_append_after_truncated_line_keeps_the_new_row(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.jsonl"
            p.write_text('{"a": 1}\n{"b": ')
            common.append_jsonl(p, {"c": 2})
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(common.read_jsonl(p), [{"a": 1}, {"c": 2}])

    def test_unicode_line_separators_stay_inside_a_row(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.jsonl"
            row = {"q": "one\u2028two\u2029three\x85four"}
            common.append_jsonl(p, row)
            common.append_jsonl(p, {"n": 2})
            self.assertEqual(common.read_jsonl(p), [row, {"n": 2}])


if __name__ == "__main__":
    unittest.main()
