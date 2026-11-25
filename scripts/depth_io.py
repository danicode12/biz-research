"""Shared helpers for the depth stage (blueprint v4 R1-R2): where its files live and how its scripts read a run.
Every depth file lives in RUN/depth/. Agents write their own files there; depth.py writes the derived ones."""
import json
import math
import re
from pathlib import Path

import jobs
import resolve
from common import flags, own_specs, prior_rows, run_dir, write_atomic

MODEL = "claude-opus-5-5"  # every depth role runs on it in the trial (blueprint §6)
CREDIT_ORIGINS = ("inherited", "implied", "deepen:rows", "decoy")  # plus every "thesis:<direction>" (gate (a))
DECISION_DIRECTIONS = ("else", "defer", "contrarian", "anomaly", "folder-blind")
DISCOVERY_DIRECTIONS = ("capability-push", "demand-pull", "incumbent-gap", "regulated-vertical", "anomaly")
SWEEP_FAMILIES = ("incumbent", "model-vendor", "startup-directories", "crunchbase-news", "openvc", "local-language")


def ddir(run):
    return run_dir(run) / "depth"


def load(path):
    """A JSON file's content, or None when it is missing or not JSON."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None


def load_dict(path):
    x = load(path)
    return x if isinstance(x, dict) else {}


def dump(path, obj):
    """Write JSON through a rename with sorted keys: a recomputed file is byte-identical when nothing changed."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(p, json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def filled(x):
    """A non-empty string, list or dict."""
    if isinstance(x, str):
        return bool(x.strip())
    return isinstance(x, (list, dict)) and bool(x)


def depth_on(run):
    return flags(run).get("depth") == "v1"


def arm(run):
    """RUN/depth/arm.json: the pre-trial check or trial arm ({"trial": true, "arm": "A|B|C|D"}); {} in an owner run."""
    return load_dict(ddir(run) / "arm.json")


def is_trial(run):
    return arm(run).get("trial") is True


def question_types(run):
    q = flags(run).get("question_types")
    return [str(x).strip().lower() for x in q if str(x).strip()] if isinstance(q, list) else []


def is_discovery(run):
    return "discovery" in question_types(run)


def is_decision(run):
    return "decision" in question_types(run)


def run_directions(run):
    """The thesis directions this run may use: the discovery set on a discovery question, the decision set otherwise."""
    return DISCOVERY_DIRECTIONS if is_discovery(run) else DECISION_DIRECTIONS


def materiality(run):
    """The plan's Materiality gap (a percent in plan.json, 25 by default [J]) as a fraction."""
    try:
        return float(flags(run).get("materiality")) / 100
    except (TypeError, ValueError):
        return 0.25


def credit_origin(origin):
    o = str(origin or "")
    return o.startswith("thesis:") or o in CREDIT_ORIGINS


def ledger(run):
    import cards  # merges first when an evidence shard is newer than ledger.csv (a calc job's own rows)
    return cards.fresh_ledger(run)


def usable(led, rid, memo=None):
    return (isinstance(rid, str) and rid in led and (led[rid].get("state") or "found") == "found"
            and not resolve.unusable(led, rid, memo=memo))


def verified(led, rid):
    return (led.get(rid) or {}).get("verification") in ("supported", "partial")


def value(led, rid):
    try:
        v = float(str((led.get(rid) or {}).get("value")).replace(",", ""))
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def cited(obj):
    """Every row ID an agent file cites: strings in any `rows` list at any depth, plus every `*_row` field."""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "rows" and isinstance(v, list):
                out += [x for x in v if isinstance(x, str)]
            elif isinstance(k, str) and k.endswith("_row") and isinstance(v, str):
                out.append(v)
            else:
                out += cited(v)
    elif isinstance(obj, list):
        for v in obj:
            out += cited(v)
    return list(dict.fromkeys(out))


def cited_in_text(text):
    """The ledger IDs a text cites in brackets, lowercased."""
    return {t.strip().lower() for b in resolve.BRACKETS.findall(text) for t in re.split(r"[,;]", b)
            if resolve.ID.match(t.strip().lower())}


def section(text, title):
    """The body of the first '## <title...>' section (case-insensitive prefix match), or None."""
    parts = re.split(r"(?m)^## +(.+?)\s*$", text)
    for i in range(1, len(parts) - 1, 2):
        if parts[i].strip().lower().startswith(title.lower()):
            return parts[i + 1]
    return None


def prior_ids(run):
    """The carried run's row IDs (carry --deep's local/prior-ids.json), a set; empty in any other run."""
    return prior_rows(run)


def class_n_items(run):
    """Owner-notes items (class N) of local/manifest.json."""
    m = load(run_dir(run) / "local" / "manifest.json")
    items = m.get("items") if isinstance(m, dict) else m
    return [i for i in items or [] if isinstance(i, dict) and i.get("class") == "N"]


def pack_ids(run, which):
    """Row IDs of a named pack (prior.py): 'all' (every usable row, prior rows included), 'public' (minus internal and
    prior rows) or 'local' (internal and prior rows: what reconcile compares)."""
    import prior
    return list({"all": prior.usable, "public": prior.public, "local": prior.reconcile_rows}[which](run_dir(run)))


def spec(run, jid):
    return jobs._spec(run_dir(run), jid)


def keyed(run):
    """{key: job ID} over this run's own jobs (common.own_specs: never a deep carry's prior jobs, whose keys, such as a
    carried 'analyze' or 'redteam', are the source run's). J1 keeps one job per key; if a hand edit made two, the
    highest ID wins."""
    out = {}
    for j, s in own_specs(run, strict=False).items():
        k = s.get("key")
        if isinstance(k, str) and (k not in out or (len(j), j) > (len(out[k]), out[k])):
            out[k] = j
    return out


def job_state(run, jid):
    """complete, not_found or blocked (a done job's result status), failed, or pending."""
    run = run_dir(run)
    if jobs.is_done(run, jid):
        st = (jobs._result(run, jid) or {}).get("status")
        return st if st in jobs.TERMINAL else "pending"
    return "failed" if jobs.is_failed(run, jid) else "pending"


def key_state(run, key, keys=None):
    """The state of the job with this key, or 'absent'."""
    keys = keyed(run) if keys is None else keys
    return job_state(run, keys[key]) if key in keys else "absent"


def complete_keys(run, prefix, keys=None):
    """{key: job ID} of the complete jobs whose key starts with prefix."""
    keys = keyed(run) if keys is None else keys
    return {k: j for k, j in keys.items() if k.startswith(prefix) and job_state(run, j) == "complete"}


def card_job(cid):
    """The job that wrote card cid: the card ID itself (j01, o03) or, for an implied card, its deepen job (a07-i2)."""
    return cid.split("-i", 1)[0]


def live_cards(run, keys=None):
    """{card ID: card} for the cards whose job completed (implied cards: their deepen job), plus decoys in arm D."""
    run = run_dir(run)
    ids = set(jobs.all_ids(run))
    out = {}
    for p in sorted((ddir(run) / "cards").glob("*.json")):
        c = load(p)
        if not isinstance(c, dict):
            continue
        cid = p.stem
        if cid.startswith("decoy-"):
            ok = arm(run).get("arm") == "D" and c.get("origin") == "decoy"
        else:
            ok = card_job(cid) in ids and job_state(run, card_job(cid)) == "complete"
        if ok:
            out[cid] = c
    return out


def consensus(run, cards=None):
    """(card ID, card) of the consensus card, or (None, {})."""
    cards = live_cards(run) if cards is None else cards
    return next(((cid, c) for cid, c in cards.items() if c.get("origin") == "consensus"), (None, {}))


def is_departure(card):
    return credit_origin(card.get("origin"))


def reconcile(run, keys=None):
    """depth/reconcile.json when its analyze:reconcile job completed; otherwise {"status": "not run"}."""
    if key_state(run, "analyze:reconcile", keys) != "complete":
        return {"status": "not run"}
    r = load_dict(ddir(run) / "reconcile.json")
    return r if r.get("status") == "complete" else {"status": "not run"}


def screen_jobs(run, cid, keys=None):
    """The card's screen jobs (keys screen:<card>:<group>) and its second sweep (sweep2:<card>)."""
    keys = keyed(run) if keys is None else keys
    return sorted(j for k, j in keys.items() if k.startswith(f"screen:{cid}:") or k == f"sweep2:{cid}")


def own_rows(run, cid, led, keys=None):
    """The usable rows the card's own screens and sweep captured."""
    js = set(screen_jobs(run, cid, keys))
    return {rid for rid, r in led.items() if r.get("job") in js and usable(led, rid)}


# The sections of references/depth-modes.md a launch prompt can name (status.py mark-launch, engine/wave.js)
SECTIONS = ("sweep", "screen", "long-list", "write", "grade", "arm-b")  # plus every jobs.DEPTH_MODES name


def section_for(run, spec):
    """The references/depth-modes.md section a job's agent reads first, or None (every baseline job): a depth mode's
    own section; `sweep` or `screen` for a depth collect job; under depth v1 also `write`, `grade`, and `long-list`
    for a discovery run's first analysis. A spec's own `depth_section` (arm B of the pre-trial check, set by the orchestrator;
    jobs.PROPOSAL_FIELDS keeps it out of agent-written specs) wins, even in a run with no Depth flag; nothing else
    maps there, and a mode counts only as a (type, mode) pair some depth check owns."""
    s = spec.get("depth_section")
    if isinstance(s, str) and (s in SECTIONS or s in jobs.DEPTH_MODES):
        return s
    if not depth_on(run):  # a no-flag run is baseline: a proposal's `mode` never names a depth section
        return None
    import depth_cards  # here, not at the top: depth_cards imports this module
    t, m = spec.get("type"), spec.get("mode")  # mode may be agent-written junk (a list is unhashable)
    if isinstance(m, str) and (t, m) in depth_cards.CHECKS:  # an analyst mode name on a collect job maps to nothing
        return m
    if t == "collect" and spec.get("sweep"):
        return "sweep"
    if t == "collect" and isinstance(spec.get("card"), str):
        return "screen"
    if t in ("write", "grade"):
        return t
    if t == "analyze" and spec.get("key") == "analyze" and is_discovery(run):
        return "long-list"
    return None
