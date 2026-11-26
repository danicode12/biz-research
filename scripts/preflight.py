"""The depth-stage preflight (blueprint §7.1), run by the conductor before the first wave (engine.md §1 step 1) and on
every resume (§5 step 0), never on a job path. It applies when plan.json has a Depth line or RUN/local/manifest.json
exists, and refuses to start or resume while (a) the manifest is unreadable or any item counts as confidential
(P6-lite), (b) under depth v1, the session model is not a known Claude ID, or it is Fable and the Models line does
not say fable-session (P2), or (c) under depth v1, the run takes a path that never reaches the depth stage
(engine.md §4.1b): a Quick tier (SKILL.md §3) or an analysis campaign (plan.json `carry` set by a `**Carry:**` line;
analysis-campaign.md). A deep carry (`run_init.py carry --deep`) gets a fresh PLAN.md with no Carry line and runs
engine.md §2-4, so it is a depth path. It is the only gate between private documents and web-tool agents, so it fails
closed. Exit 1 on a refusal.
Plan B's own checks (typed roles, Question types, Firecrawl off, the git tag, a flag edited after the approval) are in
depth.py preflight, which runs this check first."""
import argparse
import json
import sys

import manifest
from common import flags, model_id, model_map, plan_params, run_dir


def check(run, session_model=None):
    """{"ok", "applies", "problems": [str]}. A run with neither a Depth line nor a manifest: applies False, ok True."""
    run = run_dir(run)
    fl = flags(run)
    applies = fl["depth"] is not None or manifest.exists(run)
    if not applies:
        return {"ok": True, "applies": False, "problems": []}
    problems = []
    try:
        conf = manifest.confidential(run)
    except ValueError as e:  # unreadable: nothing in it can be judged public
        problems.append(f"{e}: fix or remove it; a depth run never starts or resumes on a manifest it cannot read")
        conf = []
    if conf:
        problems.append(f"local/manifest.json has confidential items ({', '.join(conf)}): a depth run never starts or "
                        "resumes with confidential material. Remove them, or set \"confidential\": false only when the "
                        "owner says the item is not confidential")
    if fl["depth"] == "v1":
        mid = model_id(session_model)
        if not (isinstance(session_model, str) and session_model.strip()):
            problems.append("pass --session-model <your exact model ID>: the Fable check needs it")
        elif mid is None:
            problems.append(f"session model {session_model!r} is not a known Claude model ID or alias: pass the exact "
                            "model ID this session runs on")
        elif mid.startswith("claude-fable") and not (model_map(fl) or {}).get("fable_session"):
            problems.append(f"this session runs on {session_model}: a depth run is conducted on another model unless "
                            "PLAN.md's Models line says fable-session")
        pp = plan_params(run)
        if pp["tier"] not in ("deep", "campaign"):  # a Quick run never reaches §4.1b: every grade would fail on it
            problems.append(f"**Depth:** v1 needs a Deep or Campaign tier (plan.json says {pp['tier']}): a Quick run "
                            "never reaches the depth stage. Change PLAN.md's Tier line or remove its Depth line, then "
                            "run run_init.py checklist RUN")
        if pp["carry"]:  # analysis-campaign.md has no §4.1b: its writer would wait for the stage forever
            problems.append(f"**Depth:** v1 never runs in an analysis campaign (PLAN.md's Carry line names "
                            f"{pp['carry']}): references/analysis-campaign.md has no depth stage. Remove the Depth "
                            "line, or start the run with run_init.py carry --deep (no Carry line)")
    return {"ok": not problems, "applies": True, "problems": problems}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run")
    ap.add_argument("--session-model", help="the exact model ID this conducting session runs on")
    a = ap.parse_args(argv)
    out = check(a.run, a.session_model)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    sys.exit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
