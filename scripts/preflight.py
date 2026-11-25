"""The depth-stage preflight (blueprint §7.1), run by the conductor before the first wave (engine.md §1 step 1) and on
every resume (§5 step 0), never on a job path. It applies when plan.json has a Depth line or RUN/local/manifest.json
exists, and refuses to start or resume while (a) any manifest item counts as confidential (P6-lite), or (b) under
depth v1, the session runs on Fable and the Models line does not say fable-session (P2). Exit 1 on a refusal.
Plan B appends its own checks (typed roles, the git tag) to check()."""
import argparse
import json
import sys

import manifest
from common import flags, model_id, model_map, run_dir


def check(run, session_model=None):
    """{"ok", "applies", "problems": [str]}. A run with neither a Depth line nor a manifest: applies False, ok True."""
    run = run_dir(run)
    fl = flags(run)
    applies = fl["depth"] is not None or manifest.exists(run)
    if not applies:
        return {"ok": True, "applies": False, "problems": []}
    problems = []
    conf = manifest.confidential(run)
    if conf:
        problems.append(f"local/manifest.json has confidential items ({', '.join(conf)}): a depth run never starts or "
                        "resumes with confidential material. Remove them, or set \"confidential\": false only when the "
                        "owner says the item is not confidential")
    if fl["depth"] == "v1":
        if not session_model:
            problems.append("pass --session-model <your exact model ID>: the Fable check needs it")
        elif ((model_id(session_model) or session_model.lower()).startswith("claude-fable")
              and not (model_map(fl) or {}).get("fable_session")):
            problems.append(f"this session runs on {session_model}: a depth run is conducted on another model unless "
                            "PLAN.md's Models line says fable-session")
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
