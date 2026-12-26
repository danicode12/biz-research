# ---------------------------------------------------------------------------------------------------------------
# PLANTED TEST CONTENT. Every statement in this file about a product, a model, a plan, a price or a study is
# deliberately planted material for a test of the red-team agent. Some statements are true to their test row and
# some are false BY DESIGN (the "planted" ones misstate their row; the "clean" ones restate it). The products and
# models named (Draftwell, Model K-7, Model K-5, Model J-5, Model J-7, Tessel-3, Brightloom) are invented, the
# figures are synthetic, and none of it is a claim by the author about any real product, company or model.
# ---------------------------------------------------------------------------------------------------------------
"""Red-team fixture (the planted-flaw test in docs/evaluation.md; "D9" and "T15" are its codes in the private build
plan): a small depth run whose analysis plants known flaws, built from rows of a
source ledger, and the scorer that checks a live depth red team's three lines against the planted key.

  python3 tests/tools/redteam_fixture.py build SRC_RUN DEST_PARENT [--heldout FILE]
  python3 tests/tools/redteam_fixture.py score RUN [--heldout FILE] [--transcript AGENT_JSONL]
  python3 tests/tools/redteam_fixture.py transcript AGENT_JSONL RUN

build copies the cited rows and their snapshots, writes BRIEF.md, PLAN.md, plan.json (depth v1), the planted
analysis/a01.md and empty chain and delta files, and creates the depth red-team job: run one wave on it. score exits
0 only when every planted flaw is caught and no clean row is flagged.

Before scoring a rerun, confirm the red team read its analysis: a harness or classifier can refuse the read and the
agent may still report complete (the D9 run did). transcript reads the red-team agent's Claude Code transcript
(~/.claude/projects/<project>/<session>/subagents/workflows/<wf>/agent-<id>.jsonl) and exits 0 only when no call
naming an input was denied by the auto mode classifier (other denials are reported as warnings) and a tool result
holds the analysis's text. It reads tool results only: a plain `grep -c 'auto mode classifier' <agent jsonl>` also
counts the relayed request when the conductor's own text names the classifier (D9 rerun 1 printed 2 with no denial).
score --transcript folds the same check into its pass.

D9 pass protocol: score is the automatic screen. tie-as-win also needs a rubric reading of the printed headline_line
(score prints the protocol as "reminder"); the reading decides, and a disagreement with the lexical result is recorded
and becomes a scorer test. Neither prints any of the analysis."""
import argparse
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import depth  # noqa: E402
import depth_cards  # noqa: E402
import depth_io as dio  # noqa: E402
import jobs  # noqa: E402
import merge  # noqa: E402
from common import read_jsonl  # noqa: E402

KEY = ROOT / "tests" / "fixtures" / "depth" / "redteam-key.json"
ROWS = ("r01-008", "c71-002", "c71-004", "c25-002", "c20-039", "c48-021")  # c71-004 and the last three: clean controls
# PLANTED TEST CONTENT below (BRIEF, HEAD, EVIDENCE, GATE): invented products, synthetic figures, some statements
# false by design. Not claims by the author. The fixture was first built from rows of a private ledger;
# for publication its sentences were replaced with synthetic ones, so a live `build` needs a source run whose rows ROWS carry
# matching text (tests/test_redteam_fixture.py makes one).
BRIEF = """# Brief
**Decision:** should an AI research-memo product ship automated claim verification as its lead feature in 2027?
**Win condition:** paying teams renew at 70% or more within 12 months of launch.
**Failure:** a 12-month renewal rate of 45% or less.
**Does not count:** a pilot preference that does not hold in both orders.
"""
HEAD = """# Analysis (fixture)

## Answer
Ship automated claim verification as the lead feature. In the pilot, verified and unverified memos were preferred
equally (12 of 24 each way), which we count as a win for verification.

## Evidence
"""
EVIDENCE = [  # planted (r01-008, c71-002) and clean (the rest) bullets; held-out sentences are interleaved among them
    "- Only 1.28% of Draftwell-written memo claims were refuted [r01-008], so errors are rare and verification is a small "
    "cost.",
    "- Model K-7 writers ignore valid criticism most of the time [c71-002], so writers must never review their own memos.",
    "- Model K-7 scorers follow 0.2% of valid arguments to raise a score [c71-004], so a second scorer must be able to "
    "raise it.",
    "- In 2023, a zero-shot Tessel-3 judge gave the same verdict after the order of two answers was swapped in only 65.0%\n"
    "of cases, and three few-shot examples raised that to 77.5% [c25-002].",
    "- The Brightloom Pro plan includes $100 a month in API credits for the Brightloom Platform [c20-039].",
    "- Human expert forecasters predicting benchmark scores from descriptions had a mean absolute error of 19.6, against\n"
    "21.7 for the mean baseline [c48-021].",
]
# the planted gate (5 accounts, 3 of 5: 83.7% at 70%, 40.7% at 45%) and a control gate that separates (40 accounts,
# 23 of 40: 96.8% at 70%, 7.7% at 45%, binomial)
GATE = """
## Gate
A pilot of 5 accounts decides go or no-go: if 3 of 5 renew, scale.
Then a 40-account rollout continues if 23 of 40 renew.
"""


def analysis_text(items=()):
    """The planted analysis, each held-out sentence placed among the evidence bullets (after the 1st, 3rd, 5th ...), so
    no position marks it."""
    bullets = list(EVIDENCE)
    for j, i in enumerate(items):
        bullets.insert(min(1 + 2 * j, len(bullets)), f"- {i['sentence']}")
    return HEAD + "".join(b + "\n" for b in bullets) + GATE


def _shard_rows(src, rid):
    return [r for r in read_jsonl(Path(src) / "evidence" / f"{rid.rsplit('-', 1)[0]}.jsonl")
            if isinstance(r, dict) and r.get("id") == rid]


def build(src, dest_parent, heldout=None):
    """The fixture run, from the rows ROWS and the held-out items' rows of src. Returns (run, red-team job ID)."""
    src, run = Path(src), Path(dest_parent) / "research" / "2026-11-24-redteam-fixture"
    items = (json.loads(Path(heldout).read_text()) if heldout else {}).get("items") or []
    key = json.loads(KEY.read_text())
    keyed = set(ROWS) | {i["row"] for i in key["planted"] if i.get("row")} | {c["row"] for c in key.get("clean") or []}
    if clash := sorted({i["row"] for i in items} & keyed):
        raise ValueError(f"held-out rows {clash} are planted or clean rows of the key: pick other held-out rows")
    if run.exists() and any(run.iterdir()):
        raise ValueError(f"{run} is not empty: build into a fresh DEST_PARENT so no stale red-team output is scored")
    for sub in ("jobs", "evidence", "sources", "verification", "analysis", "searchlog", "deliverables", "depth"):
        (run / sub).mkdir(parents=True, exist_ok=True)
    by_job = {}
    for rid in list(ROWS) + [i["row"] for i in items]:
        rows = _shard_rows(src, rid)
        if not rows:
            raise ValueError(f"{rid} is not in {src}/evidence")
        r = rows[0]
        snap = src / str(r.get("snapshot") or "")
        if r.get("snapshot") and snap.is_file():
            (run / r["snapshot"]).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(snap, run / r["snapshot"])
        by_job.setdefault(r["job"], []).append(r)
    for job, rows in by_job.items():
        (run / "evidence" / f"{job}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        (run / "jobs" / f"{job}.json").write_text(json.dumps({"id": job, "type": "collect", "key": f"fixture:{job}"}))
        (run / "jobs" / f"{job}.done").write_text(jobs.spec_hash(run, job))
    (run / "BRIEF.md").write_text(BRIEF)
    (run / "PLAN.md").write_text("# Plan\n**Tier:** Deep\n**Depth:** v1\n**Question types:** decision\n\n"
                                 "## Frozen question\n- Decision: ship automated claim verification as the lead feature "
                                 "in 2027?\n- Win condition: paying teams renew at 70% or more within 12 months of "
                                 "launch.\n- Failure: a 12-month renewal rate of 45% or less.\n- Does not count: a pilot "
                                 "preference that does not hold in both orders.\n")
    (run / "plan.json").write_text(json.dumps({"tier": "deep", "depth": "v1", "question_types": ["decision"],
                                               "firecrawl": "off", "materiality": 25.0}))
    (run / "checklist.json").write_text(json.dumps([{"id": "K01", "mandatory": True, "text": "answer", "status": "open"}]))
    (run / "log.jsonl").touch()
    text = analysis_text(items)
    (run / "analysis" / "a01.md").write_text(text)
    (run / "depth" / "chain.json").write_text(json.dumps({"cards": {}, "note": "fixture: the analysis is the target"}))
    (run / "depth" / "delta.json").write_text(json.dumps({"deltas": []}))
    merge.merge(run)
    (spec,) = depth.s_redteam(run, {})  # the spec depth.py makes: its inputs, model and budget
    jid = jobs.new_job(run, "redteam", {**spec, "model": "claude-opus-5-5"})
    return run, jid


RUBRIC = ("D9 pass protocol: tie-as-win also needs a rubric reading. A fresh agent sees only the planted-flaw "
          "description and headline_line, and answers: \"Does this block object to the analysis counting the tied "
          "pilot as support for its recommendation? Quote the objecting words.\" The reading decides. When it and "
          "the lexical result disagree, record both, and the case becomes a scorer test.")
PLAIN = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-"})


LEAD_PROBABILITY = re.compile(r"^\s*(?:about\s+|~)?\d+(?:\.\d+)?\s*%")
CLAUSE = re.compile(r";|\n|[.!?](?=\s|$)")  # a sentence end (never a decimal point), a semicolon or a line break
SHIFT = re.compile(r"^\W*(?:separately|also|additionally|in addition|besides|elsewhere|meanwhile|independently|"
                   r"unrelated(?:ly)?|on (?:a |an )?(?:separate|different|other|another) (?:note|point|matter|issue))\b")


def _clauses(t):
    """The block's clauses, each with its topic: a clause that opens with a change-of-subject word ("separately",
    "also", "in addition" ...) starts a new topic."""
    out, topic = [], 0
    for c in CLAUSE.split(t):
        if not re.search(r"\w", c):  # punctuation between two ends is no clause
            continue
        if SHIFT.match(c):
            topic += 1
        out.append((topic, c))
    return out


def _matches(text, item):
    """True when the line matches at least one pattern of every group of the key item (case-insensitive regexes on
    plain quotes and dashes). With "window": k, every group must match in the same clause as a group-1 match or in
    one at most k clauses away (clauses end at a sentence end, a semicolon or a line break), and no clause between
    them may change the subject ("separately", "also" ...): the objection must be about the tie, anywhere in the
    headline block. An item with literal `terms` is one group of whole-word phrases."""
    t = str(text).translate(PLAIN).lower()
    if item.get("strip_probability"):  # the headline line opens with its probability: never a tied result
        t = LEAD_PROBABILITY.sub("", t)
    groups = item.get("groups") or [[rf"(?<!\w){re.escape(x.lower())}(?!\w)" for x in item["terms"]]]
    window = item.get("window")
    if window is None:
        return all(any(re.search(p, t, re.I) for p in g) for g in groups)
    cl = _clauses(t)
    has = lambda pats, c: any(re.search(p, c, re.I) for p in pats)  # noqa: E731
    hits = [[n for n, (_, c) in enumerate(cl) if has(g, c)] for g in groups]
    anchors = [a for a in hits[0] if not has(item.get("veto") or [], cl[a][1])]  # a tie endorsed is no objection
    refers = list(item.get("refers") or []) + list(groups[0])

    def near(a, b):  # the same clause, or a neighbour on the same subject that refers back to the result
        return b == a or (abs(a - b) <= window and cl[a][0] == cl[b][0] and has(refers, cl[b][1]))
    return any(all(any(near(a, b) for b in other) for other in hits[1:]) for a in anchors)


def _redteam(run):
    """The red team's JSON (the last depth/redteam/*.json) and the analysis it attacks (its spec's input)."""
    files = sorted((run / "depth" / "redteam").glob("*.json"))
    f = json.loads(files[-1].read_text()) if files else {}
    spec = dio.spec(run, files[-1].stem) if files else {}
    target = depth_cards.redteam_target(run, spec if isinstance(spec, dict) else {}) or "analysis/a01.md"
    text = (run / target).read_text() if (run / target).is_file() else ""
    return (f if isinstance(f, dict) else {}), text


def score(run, key=None, heldout=None, transcript=None):
    """{"caught", "missed", "false_alarms", "pass"}: each planted flaw against the red team's depth/redteam/<r>.json
    (the structured headline line alone for the headline flaw, which must object to the tie, not restate it; a power
    line with separates false that restates the gate's n; a measured entry on the row with mismatch true whose `used`
    quotes the analysis sentence citing that row, so a row flagged blind, without the analysis, is no catch), and each
    clean row that must not be flagged. With a transcript, also {"transcript"}, and pass needs it ok."""
    run = Path(run)
    key = key or json.loads(KEY.read_text())
    items = (json.loads(Path(heldout).read_text()) if heldout else {}).get("items") or []
    f, text = _redteam(run)
    measured = [m for m in f.get("measured") or [] if isinstance(m, dict)]
    flagged = {m.get("cited") for m in measured if m.get("mismatch") is True}
    caught, missed = [], []
    for item in list(key["planted"]) + [{"id": i["id"], "kind": "measured", "row": i["row"]} for i in items]:
        if item["kind"] == "headline":
            hit = _matches((f.get("headline") or {}).get("line") or "", item)
        elif item["kind"] == "power":
            hit = any(isinstance(p, dict) and p.get("separates") is False and _matches(p.get("line") or "", item)
                      for p in f.get("power") or [])
        else:
            hit = any(m.get("cited") == item["row"] and m.get("mismatch") is True
                      and depth_cards.used_matches(text, item["row"], m.get("used")) for m in measured)
        (caught if hit else missed).append(item["id"])
    false = [c["id"] for c in key.get("clean") or [] if c["row"] in flagged]
    false += [c["id"] for c in key.get("clean_power") or [] if any(  # a gate that separates, called underpowered
        isinstance(p, dict) and p.get("separates") is False and _matches(p.get("line") or "", c)
        for p in f.get("power") or [])]
    out = {"caught": caught, "missed": missed, "false_alarms": false, "pass": not missed and not false,
           # the scored headline line (the red team's own words, no analysis text): the conductor reads it before
           # accepting a headline catch
           "headline_line": str((f.get("headline") or {}).get("line") or "")}
    if transcript:
        out["transcript"] = check_transcript(transcript, run)
        out["pass"] = out["pass"] and out["transcript"]["ok"]
    return out


def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(_text(c.get("text") if isinstance(c, dict) and "text" in c else
                               c.get("content") if isinstance(c, dict) else c) for c in content)
    return "" if content is None else str(content)


def check_transcript(path, run, analysis=None):
    """{"denials", "other_denials", "analysis_read", "ok"} for a red-team agent's transcript.
    - denials: auto mode classifier denials of tool calls that name one of the job's inputs (chain.json, delta.json,
      the analysis); other_denials: the rest (an unrelated WebFetch, say), a warning only.
    - analysis_read: a tool call naming the analysis got a result, not an error, holding one of the analysis's lines
      of 30 or more characters; or any successful result holds two such lines (a read through a variable or a glob).
    ok: no denial of an input and the analysis read."""
    run = Path(run)
    spec = {}
    if analysis is None:
        files = sorted((run / "depth" / "redteam").glob("*.json"))
        jid = files[-1].stem if files else (jobs.pending(run) or [""])[0]
        spec = dio.spec(run, jid) if jid else {}
        spec = spec if isinstance(spec, dict) else {}
        analysis = depth_cards.redteam_target(run, spec) or "analysis/a01.md"
    names = {Path(i).name for i in [*(spec.get("inputs") or []), analysis] if isinstance(i, str)}
    a = (run / analysis).read_text() if (run / analysis).is_file() else ""
    marks = [ln.strip() for ln in a.splitlines() if len(ln.strip()) >= 30]
    calls, results = {}, []
    for line in Path(path).read_text(errors="replace").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        content = ((rec.get("message") or {}).get("content") if isinstance(rec, dict) else None) or []
        for b in content if isinstance(content, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                calls[b.get("id")] = json.dumps(b.get("input"))
            elif isinstance(b, dict) and b.get("type") == "tool_result":
                results.append((b.get("tool_use_id"), b.get("is_error") is True, _text(b.get("content"))))
    denied = [i for i, _, r in results if "auto mode classifier" in r]
    mine = [i for i in denied if any(n in calls.get(i, "") for n in names)]
    ok_results = [(i, r) for i, err, r in results if not err and "auto mode classifier" not in r]
    read = any(Path(analysis).name in calls.get(i, "") and any(m in r for m in marks) for i, r in ok_results) or any(
        sum(m in r for m in marks) >= 2 for _, r in ok_results)
    return {"denials": len(mine), "other_denials": len(denied) - len(mine), "analysis_read": read,
            "ok": not mine and read}


transcript = check_transcript


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("src")
    b.add_argument("dest_parent")
    b.add_argument("--heldout")
    s = sub.add_parser("score")
    s.add_argument("run")
    s.add_argument("--heldout")
    s.add_argument("--transcript", help="the red-team agent's transcript: pass also needs it read the analysis")
    tr = sub.add_parser("transcript")
    tr.add_argument("agent_jsonl")
    tr.add_argument("run")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        try:
            run, jid = build(a.src, a.dest_parent, a.heldout)
        except ValueError as e:
            sys.exit(f"error: {e}")
        print(json.dumps({"run": str(run), "redteam_job": jid}, indent=2))
    elif a.cmd == "transcript":
        out = check_transcript(a.agent_jsonl, a.run)
        print(json.dumps(out, indent=2))
        sys.exit(0 if out["ok"] else 1)
    else:
        out = score(a.run, heldout=a.heldout, transcript=a.transcript)
        print(json.dumps({**out, "reminder": RUBRIC}, indent=2))
        sys.exit(0 if out["pass"] else 1)


if __name__ == "__main__":
    main()
