# tests/analysis_fixture.py
"""A small generic run for the analysis-campaign tests: external rows on two accounts and a margin topic, one
internal row on a .invalid host, and a tree with two pillars. No client names."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import jobs
import merge

TEXT = ("Utility A paid 14.4 million in 2025. Agency B paid 9.1 million in 2025. Agents handle 1,200 calls a day. "
        "Gross margin was 25 percent. A second report says gross margin was 52 percent. "
        "A third report says gross margin was 24 percent.")
INTERNAL = "Management accounts: gross margin 2025 was 24.3 percent."


def _row(rid, item, claim, value, unit, quote, origin, rel, snap="sources/a.txt", url="https://registry.example/x"):
    return {"id": rid, "job": rid.split("-")[0], "item": item, "claim": claim, "type": "FACT", "state": "found",
            "value": value, "unit": unit, "quote": quote, "url": url, "locator": "p1", "publisher": origin,
            "origin": origin, "reliability": rel, "snapshot": snap, "as_of": "2025-12-31", "geo": "PR"}


ROWS = [
    _row("c01-001", "K04", "Utility A paid the firm 14.4 million in 2025", 14.4, "USD million",
         "Utility A paid 14.4 million in 2025", "registry", "A"),
    _row("c01-002", "K04", "Agency B paid the firm 9.1 million in 2025", 9.1, "USD million",
         "Agency B paid 9.1 million in 2025", "registry", "A"),
    _row("c01-003", "K07", "Contact center agents handle 1,200 calls a day", 1200, "calls a day",
         "Agents handle 1,200 calls a day", "survey", "C"),
    _row("c01-004", "K03", "Gross margin was 25 percent (mgmt)", 25, "%", "Gross margin was 25 percent", "mgmt", "B"),
    _row("c01-005", "K03", "Gross margin was 52 percent (audit)", 52, "%",
         "A second report says gross margin was 52 percent", "audit", "A"),
    _row("c01-006", "K03", "Gross margin was 24 percent (third report)", 24, "%",
         "A third report says gross margin was 24 percent", "third", "B"),
]
INTERNAL_ROW = _row("d01-001", "K03", "Gross margin 2025 was 24.3 percent (mgmt accounts)", 24.3, "%",
                    "gross margin 2025 was 24.3 percent", "mgmt accounts", "B", snap="sources/b.txt",
                    url="https://internal.client.invalid/profile")

TREE = {
    "vocab": {
        "account": {"utility-a": ["utility a"], "agency-b": ["agency b"]},
        "line": {"contact-center": ["calls", "agents"]},
        "topic": {"margin": ["gross margin"], "contracts": ["paid"], "contact-center": ["calls"]},
        "basis": {"management": ["mgmt"], "statements": ["audit"]},
    },
    "by_item": {"K04": {"topic": ["contracts"]}},
    "pillars": [{"id": "P1", "title": "Baseline", "items": ["K03"]}, {"id": "P2", "title": "Accounts", "items": ["K04"]}],
    "subquestions": [{"id": "P1.1", "pillar": "P1", "question": "What is the run-rate margin?"},
                     {"id": "P2.1", "pillar": "P2", "question": "What does each account pay?"}],
    "leaves": [{"id": "P1.1.1", "sub": "P1.1", "question": "Gross margin 2025, by basis", "tags": {"topic": ["margin"]},
                "driver": True, "known_answer": None, "pilot": True},
               {"id": "P2.1.1", "sub": "P2.1", "question": "Utility A revenue", "tags": {"account": ["utility-a"]},
                "driver": False, "known_answer": {"value": 14.4, "tol": 0.01}, "pilot": True}],
}


def make_run(d):
    run = Path(d) / "research" / "2026-11-13-campaign"
    for sub in ("jobs", "evidence", "sources", "verification", "analysis", "searchlog", "deliverables"):
        (run / sub).mkdir(parents=True)
    (run / "sources" / "a.txt").write_text(TEXT)
    (run / "sources" / "b.txt").write_text(INTERNAL)
    (run / "checklist.json").write_text(json.dumps([
        {"id": k, "mandatory": True, "text": k, "status": "open"} for k in ("K03", "K04", "K07")]))
    (run / "evidence" / "c01.jsonl").write_text("".join(json.dumps(r) + "\n" for r in ROWS))
    (run / "evidence" / "d01.jsonl").write_text(json.dumps(INTERNAL_ROW) + "\n")
    for jid, jtype in (("c01", "collect"), ("d01", "datapull")):  # as in a real run: every shard has a done job,
        (run / "jobs" / f"{jid}.json").write_text(json.dumps({"id": jid, "type": jtype}))  # so new IDs never reuse it
        (run / "jobs" / f"{jid}.done").write_text(jobs.spec_hash(run, jid))
    (run / "log.jsonl").touch()
    merge.merge(run)
    return run


def write_tree(run, tree=None):
    (run / "analysis" / "tree.json").write_text(json.dumps(tree or TREE))


def card(**over):
    c = {"leaf": "P1.1.1", "question": "Gross margin 2025, by basis",
         "answer": "Management accounts put gross margin at 24.3% [d01-001]; the audited basis says 52% [c01-005].",
         "numbers": [{"id": "d01-001", "says": "24.3%", "universe": {"geo": "PR", "period": "2025", "measure": "gross margin",
                                                                     "entity": "company", "basis": "management"}}],
         "model_inputs": [{"name": "p1_margin_mgmt", "value": 24.3, "unit": "%", "id": "d01-001"},
                          {"name": "p1_margin_floor", "value": 20, "unit": "%", "judgment": "lowest margin in 4 years, rounded"}],
         "annualized": [], "gates": [],
         "likelihood": {"band": "likely (55-80%)", "point": 0.65},
         "confidence": {"level": "moderate", "why": "two bases disagree"},
         "weakest_input": {"id": "c01-005", "why": "different cost classification"},
         "contrary_considered": [{"id": "c01-005", "how": "audited basis classifies salaries outside cost of sales"}],
         "conflicts": [{"ids": ["c01-004", "c01-005"], "about": "basis"}],
         "gaps": [{"need": "the cost classification note", "would_change": "the margin driver", "items": ["K03"]}]}
    c.update(over)
    return c
