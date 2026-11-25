"""D9's transcript-vs-log model check (blueprint T4, §6). waves.jsonl logs each job's exact model ID (`models`);
engine/wave.js hands agent() that ID's alias (opus, sonnet, haiku, fable), and the agent's transcript records the model
the alias resolved to. A job passes when its transcript model is the logged exact ID (an optional date suffix
allowed); a transcript in the same family but another version is alias drift, a different family a mismatch.

  python3 tests/tools/model_check.py RUN/waves.jsonl OBSERVED.json
OBSERVED.json: {"<job id>": "<the model string its transcript records>"}, one job per role at least. Exit 1 unless
every observed job passes."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from common import MODEL_IDS, read_jsonl  # noqa: E402

ALIAS = {v: k for k, v in MODEL_IDS.items()}  # exact ID -> the alias engine/wave.js passes agent()


def logged_models(waves):
    """{job ID: exact model ID} from every launch record's `models`."""
    out = {}
    for r in read_jsonl(waves):
        if r.get("event") == "launch" and isinstance(r.get("models"), dict):
            out.update(r["models"])
    return out


def check(logged, observed):
    """{"jobs": {jid: {"logged", "alias", "observed", "verdict"}}, "pass"}. verdict: match | drift | mismatch |
    not logged."""
    jobs = {}
    for jid, seen in sorted(observed.items()):
        want = logged.get(jid)
        alias = ALIAS.get(want)
        s = str(seen or "").strip().lower()
        if not want:
            verdict = "not logged"
        elif re.fullmatch(rf"{re.escape(want)}(?:-\d{{8}})?", s):
            verdict = "match"
        elif alias and s.startswith(f"claude-{alias}"):
            verdict = "drift"
        else:
            verdict = "mismatch"
        jobs[jid] = {"logged": want, "alias": alias, "observed": seen, "verdict": verdict}
    return {"jobs": jobs, "pass": bool(jobs) and all(j["verdict"] == "match" for j in jobs.values())}


def main(argv=None):
    a = sys.argv[1:] if argv is None else argv
    out = check(logged_models(a[0]), json.loads(Path(a[1]).read_text()))
    print(json.dumps(out, indent=2))
    sys.exit(0 if out["pass"] else 1)


if __name__ == "__main__":
    main()
