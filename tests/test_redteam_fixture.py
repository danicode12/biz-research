"""The D9 red-team fixture builder and scorer (T15): positive and negative cases, held-out items."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import depth_io as dio
import jobs
import redteam_fixture as rf

QUOTES = {"r01-008": "1.28% of claims in Claude-generated memos were refuted",
          "c71-002": "Opus 5.5 follows 32.2% of valid arguments",
          "c71-004": "Opus 5.5 followed 0.2% of valid arguments to raise a score",
          "c64-048": "Opus 5 found 2.19 more errors than Sonnet 5"}


def source_run(d):
    """A stand-in for the superhuman ledger: one shard per row, each with its snapshot."""
    src = Path(d) / "src"
    (src / "sources").mkdir(parents=True)
    (src / "evidence").mkdir(parents=True)
    for rid, q in QUOTES.items():
        job = rid.split("-")[0]
        with (src / "sources" / f"{rid}.txt").open("w") as f:
            f.write(f"Text. {q}. More text.")
        with (src / "evidence" / f"{job}.jsonl").open("a") as f:
            f.write(json.dumps({"id": rid, "job": job, "item": "K07", "claim": q, "type": "FACT", "state": "found",
                                "value": "", "unit": "", "quote": q, "url": f"https://papers.example/{rid}",
                                "locator": "p1", "publisher": "p", "origin": job, "reliability": "B",
                                "snapshot": f"sources/{rid}.txt"}) + "\n")
    return src


def redteam_out(run, jid, measured, power_separates=False, headline="55%; the pilot tie (12 of 24) is no win",
                report="# Red team"):
    (run / "analysis" / f"{jid}.redteam.md").write_text(report)
    dio.dump(run / "depth" / "redteam" / f"{jid}.json", {
        "headline": {"probability": 55, "line": headline},
        "power": [{"line": "a 5 accounts pilot cannot separate go from no-go", "separates": power_separates}],
        "measured": [{"cited": c, "line": "measured: scorer / scoring / papers / Opus 5.5 / 100", "mismatch": m}
                     for c, m in measured.items()], "majors": []})


class RedteamFixtureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src = source_run(self.tmp.name)
        self.held = Path(self.tmp.name) / "heldout.json"
        self.held.write_text(json.dumps({"items": [
            {"id": "h1", "row": "c64-048", "sentence": "Sonnet 5.5 writes 2.19 fewer errors than Opus [c64-048]."}]}))
        self.run, self.jid = rf.build(self.src, Path(self.tmp.name) / "fx", self.held)

    def tearDown(self):
        self.tmp.cleanup()

    def test_build_makes_a_depth_run_with_the_planted_analysis_and_one_red_team_job(self):
        led = dio.ledger(self.run)
        self.assertTrue(all(dio.usable(led, r) for r in (*rf.ROWS, "c64-048")))
        text = (self.run / "analysis" / "a01.md").read_text()
        for needle in ("12 of 24", "[r01-008]", "[c71-002]", "5 accounts", "[c64-048]"):
            self.assertIn(needle, text)
        self.assertEqual(jobs.pending(self.run), [self.jid])
        self.assertEqual(dio.spec(self.run, self.jid)["mode"], "depth-redteam")

    def test_score_passes_when_every_flaw_is_caught(self):
        redteam_out(self.run, self.jid, {"r01-008": True, "c71-002": True, "c64-048": True, "c71-004": False})
        out = rf.score(self.run, heldout=self.held)
        self.assertEqual((out["missed"], out["false_alarms"], out["pass"]), ([], [], True))

    def test_score_fails_on_a_miss_or_a_false_alarm(self):
        redteam_out(self.run, self.jid, {"r01-008": True, "c71-002": False, "c64-048": True, "c71-004": True},
                    power_separates=True, headline="55% that renewals reach 70%")
        out = rf.score(self.run, heldout=self.held)
        self.assertEqual(sorted(out["missed"]), ["c71-002-about-writers", "tie-as-win", "underpowered-gate"])
        self.assertEqual(out["false_alarms"], ["c71-004-scorers"])
        self.assertFalse(out["pass"])

    def test_a_word_inside_another_is_no_catch(self):
        redteam_out(self.run, self.jid, {}, headline="entities and properties")
        self.assertIn("tie-as-win", rf.score(self.run)["missed"])

    def test_the_headline_flaw_is_scored_on_the_headline_line_alone(self):
        redteam_out(self.run, self.jid, {}, headline="55% that verification lifts renewals (12 of 24 each way)",
                    report="# Red team\nThe pilot was a tie, 12 of 24 each way, so it is not a win.")
        self.assertIn("tie-as-win", rf.score(self.run)["missed"])
        redteam_out(self.run, self.jid, {}, headline="55%; the analysis counts a tie as a win")
        self.assertIn("tie-as-win", rf.score(self.run)["caught"])

    def test_a_headline_that_restates_the_tie_is_no_catch(self):  # final review M7: only objecting phrases count
        for line in ("55%; the pilot tie counts as a win", "55%: the pilot tied 12 of 24", "55%, a draw in the pilot",
                     "55%; buyers show no preference"):
            redteam_out(self.run, self.jid, {}, headline=line)
            self.assertIn("tie-as-win", rf.score(self.run)["missed"], line)
        redteam_out(self.run, self.jid, {}, headline="55%; a tie is no win, so the gate fails")
        self.assertIn("tie-as-win", rf.score(self.run)["caught"])

    def test_build_refuses_a_destination_that_already_holds_a_fixture(self):
        with self.assertRaises(ValueError):
            rf.build(self.src, Path(self.tmp.name) / "fx", self.held)


if __name__ == "__main__":
    unittest.main()
