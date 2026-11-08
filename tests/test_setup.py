import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import setup


class SetupTest(unittest.TestCase):
    def test_configure_merges_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            sl = Path(d) / ".claude" / "settings.local.json"
            sl.parent.mkdir()
            sl.write_text(json.dumps({"permissions": {"allow": ["Bash(git *)"]}, "autoContinueAtUsageLimit": True}))
            changed = setup.configure(d)
            s = json.loads(sl.read_text())
            self.assertEqual(s["env"]["CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION"], "100000")
            self.assertEqual(s["workflowSizeGuideline"], "unrestricted")
            self.assertIn("Bash(git *)", s["permissions"]["allow"])
            self.assertIn("WebSearch", s["permissions"]["allow"])
            self.assertIn("Edit(research/**)", s["permissions"]["allow"])
            self.assertIn("Edit(research/**/ledger.csv)", s["permissions"]["deny"])
            self.assertNotIn("autoContinueAtUsageLimit", s)
            self.assertTrue(changed)
            self.assertEqual(setup.configure(d), [])

    def test_check_reports_unconfigured_project(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(any("configure" in p for p in setup.check(d)))
            setup.configure(d)
            self.assertFalse(any("configure" in p for p in setup.check(d)))

    def test_allow_rules_cover_symlinked_install(self):
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as proj:
            link = os.path.join(os.path.realpath(d), "link")
            os.symlink(root, link)
            subprocess.run([sys.executable, f"{link}/scripts/setup.py", "configure", proj],
                           check=True, capture_output=True)
            allow = json.loads((Path(proj) / ".claude" / "settings.local.json").read_text())["permissions"]["allow"]
            self.assertIn(f"Bash(python3 {link}/scripts/*)", allow)
            self.assertIn(f"Bash(python3 {root}/scripts/*)", allow)

    def test_check_reports_bad_json(self):
        with tempfile.TemporaryDirectory() as d:
            sl = Path(d) / ".claude" / "settings.local.json"
            sl.parent.mkdir()
            sl.write_text("{bad")
            self.assertTrue(any("is not valid JSON settings" in p for p in setup.check(d)))

    def test_configure_does_not_rewrite_when_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            setup.configure(d)
            sl = Path(d) / ".claude" / "settings.local.json"
            before = sl.stat().st_mtime_ns
            self.assertEqual(setup.configure(d), [])
            self.assertEqual(sl.stat().st_mtime_ns, before)


if __name__ == "__main__":
    unittest.main()
