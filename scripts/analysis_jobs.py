# scripts/analysis_jobs.py
"""Result validation for the analysis campaign's job types (jobs.check_result calls problem() for them)."""
import json

import cards
import tags
from common import run_dir
from model import module_problems

JUDGE_KEYS = {"rank": ("ranks",), "adjudicate": ("ruling", "why"), "advocate": ("argument", "strongest_point")}
READER_KINDS = ("unclear", "no_basis", "no_owner")


def _json(run, rel):
    try:
        return json.loads((run / rel).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):  # RecursionError: absurdly nested JSON
        return None


def problem(run, job, res):
    run = run_dir(run)
    t, jid, outs = job["type"], job["id"], res.get("outputs")
    outs = outs if isinstance(outs, list) else []  # untrusted: a string would make `in` a substring test
    if t == "tag":
        return tags.tag_file_problem(run, job)
    if t == "leaf":
        return cards.card_problem(run, job)
    if t == "check":
        c = _json(run, f"analysis/checks/{jid}.json")
        if not (isinstance(c, dict) and c.get("card") == job.get("card") and isinstance(c.get("pass"), bool)
                and isinstance(c.get("notes"), list)):
            return (f'analysis/checks/{jid}.json needs {{"card": "{job.get("card")}", "pass": true|false, '
                    '"notes": [...]}')
        return ""
    if t == "reduce":
        u = _json(run, f"analysis/reduce/{jid}.json")
        need = ("sub", "answer", "cards", "conflicts", "model_inputs")
        if not isinstance(u, dict) or any(k not in u for k in need):
            return f"analysis/reduce/{jid}.json needs keys {', '.join(need)}"
        if not isinstance(u["conflicts"], list):
            return f"analysis/reduce/{jid}.json: conflicts must be a list (empty if none)"
        bad = [c for c in u["conflicts"] if not (isinstance(c, dict) and (
            (c.get("status") == "resolved" and c.get("reason")) or (c.get("status") == "unresolved" and c.get("settle"))))]
        if bad:
            return ("each conflict needs status resolved with its reason, or unresolved with settle "
                    "(what would settle it)")
        return ""
    if t == "synth":
        p = str(job.get("pillar") or "")
        md, mod = f"analysis/pillars/{p}.md", f"analysis/model/{p.lower()}.json"
        if md not in outs or mod not in outs:
            return f"outputs must list {md} and {mod}"
        return "; ".join(module_problems(run / mod))
    if t == "integrate":
        return "" if "deliverables/model.xlsx" in outs else "outputs must list deliverables/model.xlsx (model.py built it)"
    if t == "strategist":
        s = _json(run, f"analysis/strategies/{jid}.json")
        ss = s.get("strategies") if isinstance(s, dict) else None
        if not (isinstance(ss, list) and 1 <= len(ss) <= 5 and all(
                isinstance(x, dict) and x.get("name") and isinstance(x.get("moves"), list) and x.get("scenario")
                for x in ss)):
            return f'analysis/strategies/{jid}.json needs {{"strategies": [{{"name", "moves": [...], "scenario"}}]}} (1-5)'
        return ""
    if t == "judge":
        mode = job.get("mode")
        keys = JUDGE_KEYS.get(mode) if isinstance(mode, str) else None
        if not keys:
            return f"judge spec mode must be one of {sorted(JUDGE_KEYS)}"
        j = _json(run, f"analysis/judges/{jid}.json")
        if not isinstance(j, dict) or any(not j.get(k) for k in keys):
            return f"analysis/judges/{jid}.json needs {', '.join(keys)} for mode {job.get('mode')}"
        if mode == "rank" and not (isinstance(j["ranks"], list) and all(
                isinstance(r, dict) and r.get("strategy") and type(r.get("rank")) is int and r.get("why")
                for r in j["ranks"])):
            return "ranks must be a list; each rank needs strategy, an integer rank and why"
        return ""
    if t == "reader":
        r = _json(run, f"analysis/reader/{jid}.json")
        iss = r.get("issues") if isinstance(r, dict) else None
        if not (isinstance(iss, list) and all(isinstance(i, dict) and i.get("text") and i.get("kind") in READER_KINDS
                                              for i in iss)):
            return f'analysis/reader/{jid}.json needs {{"issues": [{{"text", "kind": {"|".join(READER_KINDS)}}}]}}'
        return ""
    return ""
