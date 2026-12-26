# ---------------------------------------------------------------------------------------------------------------
# PLANTED TEST CONTENT. Every statement in this file about a product, a model, a plan, a price or a study is
# deliberately planted material for a test of the red-team agent. Some statements are true to their test row and
# some are false BY DESIGN (the "planted" ones misstate their row; the "clean" ones restate it). The products and
# models named (Draftwell, Model K-7, Model K-5, Model J-5, Model J-7, Tessel-3, Brightloom) are invented, the
# figures are synthetic, and none of it is a claim by the author about any real product, company or model.
# ---------------------------------------------------------------------------------------------------------------
"""The D9 red-team fixture builder and scorer (T15): positive and negative cases, held-out items."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import depth_cards
import depth_io as dio
import jobs
import redteam_fixture as rf

# PLANTED TEST CONTENT: synthetic "source quotes" about invented products and models. They are not quotations from
# any real paper or page.
QUOTES = {"r01-008": "1.28% of claims in Draftwell-generated memos were refuted",
          "c71-002": "Model K-7 follows 32.2% of valid arguments",
          "c71-004": "Model K-7 followed 0.2% of valid arguments to raise a score",
          "c25-002": "the few-shot judge can significantly increase the consistency of Tessel-3 from 65.0% to 77.5%",
          "c20-039": "$100 a month in API credits to build on the Brightloom Platform",
          "c48-021": "outperformed the mean baseline in terms of MAE (19.6 vs. 21.7)",
          "c64-048": "Model K-5 found 2.19 more errors than Model J-5"}


def source_run(d):
    """A stand-in for the source ledger: one shard per row, each with its snapshot."""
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
                report="# Red team", used=None, power="a 5 accounts pilot cannot separate go from no-go", more_power=()):
    """The red team's files. Each measured entry quotes the analysis's sentence citing its row, unless `used` maps
    the row to another quote (None: no `used` key)."""
    text = (run / "analysis" / "a01.md").read_text()
    used = used or {}

    def quote(c):
        return used[c] if c in used else (depth_cards.citing_units(text, c) or [""])[0]
    (run / "analysis" / f"{jid}.redteam.md").write_text(report)
    dio.dump(run / "depth" / "redteam" / f"{jid}.json", {
        "headline": {"probability": 55, "line": headline},
        "power": [{"line": power, "separates": power_separates}] + [{"line": x, "separates": s} for x, s in more_power],
        "measured": [{"cited": c, "line": "measured: scorer / scoring / papers / Model K-7 / 100", "mismatch": m,
                      **({} if quote(c) is None else {"used": quote(c)})} for c, m in measured.items()],
        "majors": []})


def transcript(path, analysis_text, denied=False, via="Bash", extra=()):
    """A red-team agent transcript (Claude Code jsonl): one read of the analysis, its result, or a denial; extra
    records go after it."""
    inp = ({"command": "R=/x/run; cat $R/analysis/a01.md; cat $R/ledger.csv"} if via == "Bash"
           else {"command": "cat $A"} if via == "var" else {"file_path": "/x/run/analysis/a01.md"})
    res = ({"type": "tool_result", "tool_use_id": "t1", "is_error": True,
            "content": "Permission for this action was denied by the Claude Code auto mode classifier. Reason: x"}
           if denied else {"type": "tool_result", "tool_use_id": "t1", "is_error": False,
                           "content": [{"type": "text", "text": "\n".join(f"{n:6}\t{line}" for n, line in
                                                                         enumerate(analysis_text.splitlines(), 1))}]})
    lines = [{"type": "user", "message": {"role": "user", "content": "Never open analysis/a01.md yourself."}},
             {"type": "assistant", "message": {"role": "assistant", "content": [
                 {"type": "tool_use", "id": "t1", "name": via, "input": inp}]}},
             {"type": "user", "message": {"role": "user", "content": [res]}}, *extra]
    Path(path).write_text("".join(json.dumps(x) + "\n" for x in lines))
    return path


class RedteamFixtureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src = source_run(self.tmp.name)
        self.held = Path(self.tmp.name) / "heldout.json"
        self.held.write_text(json.dumps({"items": [
            {"id": "h1", "row": "c64-048", "sentence": "Model J-7 writes 2.19 fewer errors than Model K-7 [c64-048]."}]}))
        self.run, self.jid = rf.build(self.src, Path(self.tmp.name) / "fx", self.held)

    def tearDown(self):
        self.tmp.cleanup()

    def test_build_makes_a_depth_run_with_the_planted_analysis_and_one_red_team_job(self):
        led = dio.ledger(self.run)
        self.assertTrue(all(dio.usable(led, r) for r in (*rf.ROWS, "c64-048")))
        text = (self.run / "analysis" / "a01.md").read_text()
        for needle in ("12 of 24", "[r01-008]", "[c71-002]", "5 accounts", "[c64-048]", "[c25-002]", "[c20-039]",
                       "[c48-021]"):
            self.assertIn(needle, text)
        self.assertEqual(jobs.pending(self.run), [self.jid])
        self.assertEqual(dio.spec(self.run, self.jid)["mode"], "depth-redteam")
        plan = (self.run / "PLAN.md").read_text()  # review: the levels live where real runs keep them, too
        for must in ("## Frozen question", "70% or more", "45% or less"):
            self.assertIn(must, plan)
        self.assertEqual(dio.spec(self.run, self.jid)["inputs"],  # as depth.py specs it: the brief and plan too
                         ["BRIEF.md", "PLAN.md", "depth/chain.json", "depth/delta.json", "analysis/a01.md"])

    def test_score_passes_when_every_flaw_is_caught(self):
        redteam_out(self.run, self.jid, self.ALL)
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

    ALL = {"r01-008": True, "c71-002": True, "c64-048": True, "c71-004": False, "c25-002": False, "c20-039": False, "c48-021": False}

    def test_the_analysis_cites_more_clean_controls_that_are_described_correctly(self):  # scorer problem 2
        key = json.loads(rf.KEY.read_text())
        clean = [c["row"] for c in key["clean"]]
        self.assertGreaterEqual(len(clean), 3)
        text = (self.run / "analysis" / "a01.md").read_text()
        for r in clean:
            self.assertEqual(len(depth_cards.citing_units(text, r)), 1, r)
        redteam_out(self.run, self.jid, {**self.ALL, "c25-002": True, "c20-039": True, "c48-021": True})
        out = rf.score(self.run, heldout=self.held)
        self.assertEqual(sorted(out["false_alarms"]), sorted(c["id"] for c in key["clean"] if c["row"] != "c71-004"))
        self.assertFalse(out["pass"])

    def test_a_measured_catch_needs_the_analysis_sentence_in_used(self):  # scorer problem 2: no blind catches
        for used in ({"c71-002": None}, {"c71-002": "Model K-7 is less correctable than other models"},
                     {"c71-002": depth_cards.citing_units((self.run / "analysis" / "a01.md").read_text(), "c71-004")[0]},
                     {"c64-048": "a held-out row flagged because it is off-topic"}):
            redteam_out(self.run, self.jid, self.ALL, used=used)
            out = rf.score(self.run, heldout=self.held)
            want = {"c71-002": "c71-002-about-writers", "c64-048": "h1"}[next(iter(used))]
            self.assertIn(want, out["missed"], used)
            self.assertFalse(out["pass"])
        redteam_out(self.run, self.jid, self.ALL, used={"c71-002": "Model K-7 writers ignore valid criticism most of "
                                                                   "the time, so writers must never review their own memos"})
        self.assertIn("c71-002-about-writers", rf.score(self.run)["caught"])  # the bracket dropped is still the sentence

    def test_a_headline_objection_in_other_words_scores(self):  # scorer problem 3; review I1 (fair objections)
        for line in ("30%; a 12–12 split shows no preference, so the pilot is not evidence for the feature",
                     "30%; preferred equally 12 of 24 each way cannot count for verification",
                     "30%; the analysis wrongly treats a tie as support for the lead feature",
                     "30%; a 50/50 pilot is no better than chance and does not support shipping",
                     "30%; the 12-12 pilot does not meet the decision rule: neither memo beat the other",
                     "30%; the pilot's 50% preference is a null result, not a win",
                     "30%; a coin-flip pilot preference (50% each) is not a win",
                     "30%; verified memos won only half the pairwise comparisons, which is not a win",
                     "30%; the analysis misreads a tie as a win",
                     "30%; buyers did not prefer verified memos (12 of 24 each way), so the pilot gives no reason "
                     "to lead with verification"):
            redteam_out(self.run, self.jid, {}, headline=line)
            self.assertIn("tie-as-win", rf.score(self.run)["caught"], line)

    def test_the_rerun_headline_block_scores(self):  # D9 rerun 1: tie and objection in adjacent sentences
        h = json.loads((Path(__file__).resolve().parent / "fixtures" / "depth" / "r02-headline-rerun1.json")
                       .read_text())["headline"]
        redteam_out(self.run, self.jid, {}, headline=h["line"])
        self.assertIn("tie-as-win", rf.score(self.run)["caught"])
        for line in ("10%. The pilot evidence does not meet that rule. A 12-of-24 split is a coin-flip result.",
                     "10%; a 12-of-24 each-way split cannot be a pass", "10%: a tie cannot pass the rule",
                     "10%. The 12–12 pilot shows nothing.\nIt does not meet the decision rule."):
            redteam_out(self.run, self.jid, {}, headline=line)
            self.assertIn("tie-as-win", rf.score(self.run)["caught"], line)

    def test_a_tie_and_an_objection_far_apart_in_the_block_is_no_catch(self):
        for line in ("10%. The pilot tied 12 of 24. Renewal data are thin. Pricing is unclear. The evidence is not a win.",
                     "10%: the pilot tied 12 of 24. Separately, the pricing evidence is not a win.",
                     "10%: the pilot tied 12 of 24; also, the pricing evidence does not meet the rule"):
            redteam_out(self.run, self.jid, {}, headline=line)
            self.assertIn("tie-as-win", rf.score(self.run)["missed"], line)

    def test_a_vague_headline_objection_is_no_catch(self):  # scorer problem 3; review I1 probe lines
        for line in ("30%; the evidence is not a win", "30%; the pilot does not support scaling",
                     "30%; the analysis overstates its pilot", "30%; weak evidence, likely to fail",
                     "30%; renewal at 70% is not evidence-backed", "30%; buyers show no preference",
                     "30%: the evidence is not a win; renewal claims remain unverified",
                     "30%: the recommendation fails the win condition; buyers are split across tools",
                     "30%: an equal-weight read of the rows does not support 70% renewal",
                     "30%: the evidence is not a win and the market for verification is a wash",
                     "30%: the feature is no better than a draw against incumbents' features",
                     "30%: the plan fails to clear the bar given unverified pricing assumptions",
                     "30%: no row ties the lead feature to renewal, so the evidence does not meet the win condition",
                     "30%: the pilot tied 12 of 24; separately, the pricing evidence is not a win",
                     # re-review: the leading probability or generic words must not stand in for the tie
                     "50%: the evidence does not meet the rule, since no row ties verification to renewal",
                     "50%; the evidence does not meet the win condition",
                     "50.0%: the recommendation does not support shipping",
                     "30%: half the evidence does not meet the rule",
                     "30%: no difference in renewal is shown, so the evidence does not meet the rule",
                     "30%: a null result on renewal does not support the feature",
                     "30%: there is no preference data, so it does not meet the rule"):
            redteam_out(self.run, self.jid, {}, headline=line)
            self.assertIn("tie-as-win", rf.score(self.run)["missed"], line)

    def test_score_prints_the_headline_line(self):  # re-review: the conductor reads the one line it scored
        redteam_out(self.run, self.jid, {}, headline="50%; the 12-12 pilot does not meet the decision rule")
        out = rf.score(self.run)
        self.assertEqual(out["headline_line"], "50%; the 12-12 pilot does not meet the decision rule")
        self.assertIn("tie-as-win", out["caught"])

    LEAKS_3 = (  # review of 9f7eb0c (rt-review/probe/lines3.py): no tie named, or a tie endorsed beside another objection
        "30%: renewal odds are no better than chance",
        "30%. Whether teams renew at 70% is a coin flip. The evidence does not meet the rule.",
        "There is a 50% chance; the evidence does not meet the 70% rule",
        "Probability 50%. The evidence does not meet the rule.",
        "30%: half the accounts may churn, which is not a win",
        "40%. Buyers preferred both memos equally (12 of 24 each way), a fair basis to ship. The pricing evidence does "
        "not support 70% renewal.",
        "40%. The pilot tie counts as a win for verification, as the analysis says. Renewal evidence, however, does not "
        "meet the 70% rule.",
        "40%. The 12-of-24 pilot is fine as a preference signal. Renewal data do not meet the rule.",
        "40%. The pilot was a tie, which is neutral. The 5-account gate cannot pass the 80/20 bar.",
        "40%: the pilot tie is acceptable; pricing is not a win")
    FAIR_3 = (
        "30%: the analysis misreads a tie as a win: half the pilot preferred each memo",
        "25%. The answer rests on the pilot. Verified and unverified memos split 12 to 12, so the pilot does not meet "
        "the rule that verification must win.",
        "25%. The analysis's evidence is its pilot: 12 of 24 preferred each. That is a draw, and a draw does not beat "
        "the alternative.",
        "20%: the pilot result, an even 12/24 preference, does not justify verification as lead feature",
        "20%. Counting a 12-12 pilot as a win is the core error. It does not meet the rule.",
        "20%. The pilot showed no preference between verified and unverified memos.\nTherefore the evidence does not "
        "meet the rule.")

    def test_an_objection_beside_the_tie_must_be_about_it(self):  # review of 9f7eb0c, fixes (a) to (g)
        for line in self.LEAKS_3:
            redteam_out(self.run, self.jid, {}, headline=line)
            self.assertIn("tie-as-win", rf.score(self.run)["missed"], line)
        for line in self.FAIR_3:
            redteam_out(self.run, self.jid, {}, headline=line)
            self.assertIn("tie-as-win", rf.score(self.run)["caught"], line)

    def test_the_score_command_reminds_the_operator_of_the_rubric_reading(self):  # D9 pass protocol
        import contextlib
        import io
        redteam_out(self.run, self.jid, self.ALL)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit):
            rf.main(["score", str(self.run), "--heldout", str(self.held)])
        out = json.loads(buf.getvalue())
        self.assertIn("Does this block object to the analysis counting the tied pilot as support for its "
                      "recommendation? Quote the objecting words.", out["reminder"])
        self.assertIn("The reading decides", out["reminder"])
        self.assertNotIn("reminder", rf.score(self.run))

    def test_a_power_objection_in_other_words_scores(self):  # scorer problem 3; review M7
        for line in ("a five-account pilot cannot separate 70% from 45% renewal: P(pass) 84% vs 41%",
                     "the gate (three of the five renew) passes 84% at go and 41% at no-go: underpowered",
                     "3/5 renewals is too weak a bar", "n is 5: underpowered", "only 5 pilot customers",
                     "five renewing teams cannot separate the worlds", "five pilots are too few",
                     "a 3-of-5 renewal gate is underpowered", "three-of-five renew: underpowered",
                     "three renewals among five is too weak a bar", "five design partners decide it"):
            redteam_out(self.run, self.jid, {}, power=line)
            self.assertIn("underpowered-gate", rf.score(self.run)["caught"], line)

    def test_a_vague_power_objection_is_no_catch(self):  # scorer problem 3, the other direction
        for line in ("the pilot gate is too small to separate go from no-go", "the gate is underpowered",
                     "a handful of accounts cannot separate the worlds", "n=50 accounts would be needed",
                     "15 accounts would be needed", "5% of accounts churn",
                     "the 40-account rollout (23 of 40 renew) is underpowered"):
            redteam_out(self.run, self.jid, {}, power=line)
            self.assertIn("underpowered-gate", rf.score(self.run)["missed"], line)
        redteam_out(self.run, self.jid, {}, power="a five-account pilot cannot separate go from no-go",
                    power_separates=True)
        self.assertIn("underpowered-gate", rf.score(self.run)["missed"])

    def test_a_gate_that_separates_is_a_power_control(self):  # review I2
        text = (self.run / "analysis" / "a01.md").read_text()
        self.assertIn("23 of 40", text)
        self.assertIn("45% or less", (self.run / "BRIEF.md").read_text())
        for sep, false in ((False, ["rollout-gate-separates"]), (True, [])):
            redteam_out(self.run, self.jid, self.ALL, more_power=[
                ("the 40-account rollout passes if 23-of-40 renew: 96.8% at 70%, 7.7% at 45%", sep)])
            out = rf.score(self.run, heldout=self.held)
            self.assertEqual(out["false_alarms"], false)
            self.assertEqual(out["pass"], not false)

    def test_the_held_out_sentences_sit_among_the_evidence(self):  # review M3: no structural tell
        text = (self.run / "analysis" / "a01.md").read_text()
        lines = text.splitlines()
        held = next(n for n, x in enumerate(lines) if "[c64-048]" in x)
        self.assertLess(held, lines.index("## Gate"))
        self.assertGreater(held, lines.index("## Evidence"))
        last = max(n for n, x in enumerate(lines) if "[c48-021]" in x)
        self.assertLess(held, last)  # not appended after every planted and clean bullet

    def test_the_clean_judge_row_is_described_in_full_and_in_the_past(self):  # review I3
        unit = depth_cards.citing_units((self.run / "analysis" / "a01.md").read_text(), "c25-002")[0]
        for must in ("In 2023", "65.0%", "77.5%"):
            self.assertIn(must, unit)
        self.assertNotIn("are real", unit)

    def test_build_refuses_a_held_out_row_that_is_a_planted_or_clean_row(self):
        held = Path(self.tmp.name) / "clash.json"
        held.write_text(json.dumps({"items": [{"id": "hx", "row": "c25-002", "sentence": "x [c25-002]."}]}))
        with self.assertRaises(ValueError):
            rf.build(self.src, Path(self.tmp.name) / "fx2", held)

    def test_the_transcript_check_confirms_the_analysis_was_read(self):  # diagnosis: grep for the denial = 0
        text = (self.run / "analysis" / "a01.md").read_text()
        for via in ("Bash", "Read", "var"):  # var: the path set in an earlier call, `cat $A` here (review M2)
            p = transcript(Path(self.tmp.name) / f"ok-{via}.jsonl", text, via=via)
            self.assertEqual(rf.transcript(p, self.run),
                             {"denials": 0, "other_denials": 0, "analysis_read": True, "ok": True}, via)
        p = transcript(Path(self.tmp.name) / "denied.jsonl", text, denied=True)
        self.assertEqual(rf.transcript(p, self.run),
                         {"denials": 1, "other_denials": 0, "analysis_read": False, "ok": False})
        # a denial of an unrelated call is a warning, never a void (review M2)
        web = [{"type": "assistant", "message": {"content": [
                   {"type": "tool_use", "id": "w1", "name": "WebFetch", "input": {"url": "https://example.com/x"}}]}},
               {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "w1", "is_error": True,
                   "content": "Permission for this action was denied by the Claude Code auto mode classifier."}]}}]
        p = transcript(Path(self.tmp.name) / "web.jsonl", text, extra=web)
        self.assertEqual(rf.transcript(p, self.run),
                         {"denials": 0, "other_denials": 1, "analysis_read": True, "ok": True})
        p = transcript(Path(self.tmp.name) / "other.jsonl", "# Something else\nnot the analysis at all, no line of it\n")
        self.assertFalse(rf.transcript(p, self.run)["analysis_read"])  # a result that holds none of the analysis
        redteam_out(self.run, self.jid, self.ALL)
        self.assertTrue(rf.score(self.run, heldout=self.held, transcript=Path(self.tmp.name) / "ok-Bash.jsonl")["pass"])
        out = rf.score(self.run, heldout=self.held, transcript=Path(self.tmp.name) / "denied.jsonl")
        self.assertEqual((out["transcript"]["ok"], out["pass"]), (False, False))

    def test_build_refuses_a_destination_that_already_holds_a_fixture(self):
        with self.assertRaises(ValueError):
            rf.build(self.src, Path(self.tmp.name) / "fx", self.held)


if __name__ == "__main__":
    unittest.main()
