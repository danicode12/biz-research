import contextlib
import io
import os
import shutil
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

    def test_the_example_keys_file_yields_no_keys(self):
        example = common.KEYS_FILE.with_name("shared-keys.env.example")
        text = example.read_text(encoding="utf-8")
        self.assertIn("CENSUS_API_KEY=" + common.KEYS_PLACEHOLDER, text)
        self.assertIn("FRED_API_KEY=" + common.KEYS_PLACEHOLDER, text)
        with mock.patch.dict(os.environ):
            os.environ.pop("CENSUS_API_KEY", None)
            os.environ.pop("FRED_API_KEY", None)
            self.assertEqual(common.load_keys(example), {})  # a copied, unedited example counts as no key

    def test_the_real_keys_file_is_ignored_by_git(self):
        ignore = (common.SKILL_DIR / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("config/shared-keys.env", ignore)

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

    def test_parse_iso(self):
        self.assertEqual(common.parse_iso("2026-11-08T09:00:00Z").isoformat(), "2026-11-08T09:00:00+00:00")
        self.assertEqual(common.parse_iso("2026-11-08T09:00:00").isoformat(), "2026-11-08T09:00:00+00:00")
        self.assertIsNone(common.parse_iso("nope"))
        self.assertIsNone(common.parse_iso(None))

    @unittest.skipUnless(shutil.which("ps"), "ps is not installed")
    def test_process_start_ignores_locale_and_timezone(self):
        # the lock compares start times across sessions; a different locale or TZ must not make a live owner look dead
        with mock.patch.dict(os.environ, {"LC_ALL": "es_ES.UTF-8", "TZ": "Asia/Tokyo"}):
            a = common.process_start(os.getpid())
        with mock.patch.dict(os.environ, {"LC_ALL": "C", "TZ": "UTC"}):
            b = common.process_start(os.getpid())
        self.assertIsNotNone(a)
        self.assertEqual(a, b)

    def test_claude_process_walks_up_from_the_shell(self):
        ps = {"100": "200 /bin/zsh -c ls\n"}

        def fake_run(cmd, **kw):
            pid = cmd[-1]
            if "ppid=,args=" in cmd:
                return mock.Mock(stdout=ps.get(pid, ""))
            return mock.Mock(stdout="Sun Nov  8 01:00:00 2026\n" if pid == "200" else "")
        for claude in ("1 /Users/x/native-binary/claude --resume\n", "1 node /opt/homebrew/bin/claude\n"):
            ps["200"] = claude  # the native binary, or an npm install that node runs
            with mock.patch.object(common.os, "getppid", return_value=100), \
                    mock.patch.object(common.subprocess, "run", side_effect=fake_run):
                self.assertEqual(common.claude_process(), (200, "Sun Nov  8 01:00:00 2026"))
        with mock.patch.object(common.os, "getppid", return_value=100), \
                mock.patch.object(common.subprocess, "run", return_value=mock.Mock(stdout="")):
            self.assertIsNone(common.claude_process())

    def test_mod_files_live_in_the_research_folder_above_the_run(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve() / "research"
            for run in (root / "2026-11-08-x", root / "_smoke" / "2026-11-08-engine-smoke"):
                run.mkdir(parents=True)
                self.assertEqual(common.active_path(run), root / ".active.json")
            self.assertEqual(common.research_root(Path(d) / "run"), Path(d).resolve())  # no research/ above it

    def test_plan_params_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(common.plan_params(d), {"tier": "quick", "wave_cap": None, "usage_per_job": 1.0,
                                                           "carry": None, "gap_cap": 40})
            (Path(d) / "plan.json").write_text('{"tier": "deep", "wave_cap": 5, "usage_per_job": null}')
            self.assertEqual(common.plan_params(d), {"tier": "deep", "wave_cap": 5, "usage_per_job": 1.0,
                                                           "carry": None, "gap_cap": 40})
            for tier, cap in (("deep", 8), ("campaign", 30)):  # every engine run has a cap, so every run ends
                (Path(d) / "plan.json").write_text(f'{{"tier": "{tier}", "wave_cap": null}}')
                self.assertEqual(common.plan_params(d)["wave_cap"], cap)


if __name__ == "__main__":
    unittest.main()
