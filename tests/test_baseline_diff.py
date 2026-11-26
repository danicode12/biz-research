"""tests/tools/baseline_diff.py's static checks: role cards byte for byte, and the conductor docs' baseline lines."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import baseline_diff


def skill(root, card="Read the job.\n", engine="1. `setup.py awake`: old\nKeep this line.\n"):
    for d in ("agents", "references"):
        (root / d).mkdir(parents=True, exist_ok=True)
    (root / "agents" / "writer.md").write_text(card)
    (root / "SKILL.md").write_text("# biz-research\nA line.\n")
    (root / "references" / "engine.md").write_text(engine)
    (root / "references" / "analysis-campaign.md").write_text("# Campaign\n")
    return root


class StaticChecksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.a = skill(Path(self.tmp.name) / "a")

    def tearDown(self):
        self.tmp.cleanup()

    def differ(self, b):
        return sorted(k for k, (x, y) in baseline_diff.static(self.a, b).items() if x != y)

    def test_identical_skills_and_an_edited_line_on_the_list_pass(self):
        self.assertEqual(self.differ(skill(Path(self.tmp.name) / "b")), [])
        b = skill(Path(self.tmp.name) / "c", engine="1. `setup.py awake`: new\nKeep this line.\nAn added line.\n")
        self.assertEqual(self.differ(b), [])

    def test_a_changed_card_or_a_lost_baseline_line_is_a_diff(self):
        b = skill(Path(self.tmp.name) / "b", card="Read the job; in a deep carry, skip prior jobs.\n",
                  engine="1. `setup.py awake`: old\nKeep this line, changed.\n")
        self.assertEqual(self.differ(b), ["agents/writer.md", "references/engine.md (baseline lines)"])
        self.assertEqual(baseline_diff.static(self.a, b)["references/engine.md (baseline lines)"][0], "Keep this line.")

    def test_the_release_may_change_only_its_own_cards_and_lines(self):
        # release 2026-11-26: exactly the cards and conductor lines it edits may differ from trial-baseline
        # review M9: the release's cards get line-level allowances, never a file-level skip
        (self.a / "agents" / "analyst.md").write_text("# Analyst\n   - **Estimates:** old\nKeep this line.\n")
        (self.a / "agents" / "researcher.md").write_text("Old researcher.\n")
        b = skill(Path(self.tmp.name) / "b", engine="1. `setup.py awake`: old\nKeep this line.\n")
        (b / "agents" / "analyst.md").write_text("# Analyst\n   - **Two-series gap test:** new\n   - **Estimates:** new\n"
                                                 "Keep this line.\n")
        (b / "agents" / "researcher.md").write_text("New researcher.\n")
        self.assertEqual(self.differ(b), ["agents/researcher.md"])  # the analyst's edits are its allowed lines
        (b / "agents" / "analyst.md").write_text("# Analyst\n   - **Estimates:** new\nKeep this line, edited.\n")
        self.assertEqual(self.differ(b), ["agents/analyst.md", "agents/researcher.md"])  # any other edit differs
        (b / "agents" / "analyst.md").write_text("# Analyst\n   - **Estimates:** old\nKeep this line.\nAn added line.\n")
        self.assertEqual(self.differ(b), ["agents/analyst.md", "agents/researcher.md"])  # and so does an added line
        (self.a / "agents" / "analyst.md").write_text("Old analyst.\n")
        for doc, first in (("SKILL.md", "8. When no fix round remains, old"),
                           ("references/engine.md", "8. **Ensembles.** old")):
            c = skill(Path(self.tmp.name) / f"c-{doc.replace('/', '-')}")
            for root in (self.a, c):
                (root / "agents" / "analyst.md").write_text("Old analyst.\n")
                (root / "agents" / "researcher.md").write_text("Old researcher.\n")
            (self.a / doc).write_text((self.a / doc).read_text() + first + "\n")
            self.assertEqual(self.differ(c), [])  # the release's edited line is gone from B: allowed
            (self.a / doc).write_text((self.a / doc).read_text() + "Another baseline line.\n")
            self.assertEqual(self.differ(c), [f"{doc} (baseline lines)"])  # any other lost line still differs
            skill(self.a)


if __name__ == "__main__":
    unittest.main()
