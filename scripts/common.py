"""Shared helpers for biz-research scripts. Python 3.10+ stdlib only."""
import contextlib
import copy
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
KEYS_FILE = SKILL_DIR / "config" / "shared-keys.env"
KEYS_PLACEHOLDER = "PASTE_YOUR_KEY_HERE"  # the value in config/shared-keys.env.example: counts as no key
KEYS_HELP = ("copy config/shared-keys.env.example to config/shared-keys.env and paste your own free key there, "
             "or set it in ~/.claude/settings.json \"env\"")


def load_keys(path=KEYS_FILE):
    """The keys file as a dict; the environment wins per key. Empty and placeholder values are left out."""
    keys = {}
    p = Path(path)
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if v.strip() and v.strip() != KEYS_PLACEHOLDER:
                    keys[k.strip()] = v.strip()
    for k in keys:
        if os.environ.get(k):
            keys[k] = os.environ[k]
    return keys


def key(name):
    return os.environ.get(name) or load_keys().get(name)


def run_dir(run):
    """A run is a path, or a slug under ./research/."""
    p = Path(run)
    return p if p.is_absolute() or p.exists() else Path.cwd() / "research" / str(run)


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def read_jsonl(path):
    p = Path(path)
    if not p.exists():
        return []
    out = []
    # split on \n only: str.splitlines() also splits on U+2028/U+2029/U+0085, which json.dumps writes raw
    for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").split("\n"), 1):
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            print(f"warning: skipped undecodable line {n} in {p}", file=sys.stderr)
    return out


def append_jsonl(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a+b") as f:
        end = f.seek(0, 2)
        if end:
            f.seek(end - 1)
            if f.read(1) != b"\n":
                f.write(b"\n")  # a truncated last line must not swallow this row
        f.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))


_PUNCT = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def norm(s):
    """Normalize for quote matching: strip accents, unify quotes/dashes, collapse whitespace, casefold."""
    s = unicodedata.normalize("NFKD", s or "").translate(_PUNCT)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip().casefold()


def is_internal(url):
    """An internal-document row: its URL is on a `.invalid` host (intake.py), so no web tool may be sent it."""
    return (urllib.parse.urlparse(url or "").hostname or "").endswith(".invalid")


def parse_iso(s):
    """An aware UTC datetime from an ISO 8601 string ("Z" allowed), or None."""
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def process_start(pid):
    """The process's start time as ps prints it, or None when it is not running."""
    # fixed locale and TZ: sessions with different settings must read the same owner start time
    r = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True,
                       env={**os.environ, "LC_ALL": "C", "TZ": "UTC"})
    return r.stdout.strip() or None


def claude_process():
    """(pid, start) of the Claude Code process this script runs under (walking up from the shell), or None."""
    pid = os.getppid()
    for _ in range(12):
        if pid <= 1:
            return None
        r = subprocess.run(["ps", "-o", "ppid=,args=", "-p", str(pid)], capture_output=True, text=True)
        parts = r.stdout.split(None, 1)
        if len(parts) < 2:
            return None
        if any(os.path.basename(a) == "claude" for a in parts[1].split()[:2]):  # native binary, or `node …/bin/claude`
            return pid, process_start(pid)
        pid = int(parts[0])
    return None


def log_event(run, event, detail, next_step=None, **fields):
    """Append one decision to RUN/log.jsonl. `next_step` is where a resumed conductor continues. `fields` (a carry's
    mode, an approval's plan flags) are added after them; with none, the line is exactly the baseline's."""
    entry = {"ts": now_iso(), "event": event, "detail": detail}
    if next_step:
        entry["next"] = next_step
    entry.update(fields)
    append_jsonl(run_dir(run) / "log.jsonl", entry)


def log_since_carry(run):
    """RUN/log.jsonl from the latest `carry` line on (that line included), or the whole log when there is none. A
    carried log holds the source run's approval and stage lines: they never count for the new run."""
    entries = read_jsonl(run_dir(run) / "log.jsonl")
    last = max((n for n, e in enumerate(entries) if isinstance(e, dict) and e.get("event") == "carry"), default=0)
    return [e for e in entries[last:] if isinstance(e, dict)]


def research_root(run):
    """The project's research/ folder that holds this run (the nearest ancestor named research), where the mod
    reads and writes its files; the run's parent when there is none."""
    r = run_dir(run).resolve()
    return next((p for p in r.parents if p.name == "research"), r.parent)


@contextlib.contextmanager
def run_mutex(run):
    """Hold RUN/.mutex while a step reads, checks and writes run state: every session open in the project gets the
    mod's resume prompt at the same moment."""
    with (run_dir(run) / ".mutex").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def active_path(run):
    """research/.active.json: the run the mod resumes after a pause or a usage limit."""
    return research_root(run) / ".active.json"


def write_atomic(path, text):
    """Write through a temporary file and a rename, so a reader (another session, the mod) never sees half a file."""
    p = Path(path)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=f".{p.name}.", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, p)


def set_active(run, paused=False, **extra):
    rec = {"run": str(run_dir(run).resolve()), "paused": paused, "ts": now_iso(), **extra}
    write_atomic(active_path(run), json.dumps(rec, indent=2))
    return rec


def owner_paused(run):
    """research/.active.json says the owner paused this run (usage.py pause --owner): no wave launches, and nothing
    resumes it but the owner's own "continue" (usage.py resume)."""
    try:
        a = json.loads(active_path(run).read_text())
    except (OSError, ValueError):
        return False
    return (isinstance(a, dict) and a.get("paused") is True and a.get("owner") is True
            and a.get("run") == str(run_dir(run).resolve()))


MARKER = ".biz-research"  # research/<this>: the biz-research mod acts only in a project that has it
CAPTURE_MAX_AGE_S = 3600  # a Firecrawl capture older than this is never saved as a new fetch


def clean_captures(run):
    """Delete the mod's Firecrawl captures (research/.fc-*.json) older than CAPTURE_MAX_AGE_S: a save follows its
    scrape within minutes. jobs.py unlock (Deep, Campaign) and run_init.py new (every run, Quick included) call it."""
    for f in research_root(run).glob(".fc-*.json"):
        try:
            if time.time() - f.stat().st_mtime > CAPTURE_MAX_AGE_S:
                f.unlink(missing_ok=True)
        except OSError:  # another session cleaned it first
            pass

ADJUDICATORS = {"quick": [None], "deep": [None], "campaign": ["opus", "sonnet", "opus"]}  # None: the session model
DELIVERABLE_ITEMS = ("K01", "K02")  # judged by the grader, never met by evidence


def is_deliverable(c):
    """A checklist or coverage entry the grader judges, never met by evidence: K01, K02, or one PLAN.md tags [D]."""
    return c.get("kind") == "deliverable" or (c.get("item") or c.get("id")) in DELIVERABLE_ITEMS

PLAN_DEFAULTS = {"tier": "quick", "wave_cap": None, "usage_per_job": 1.0, "carry": None, "gap_cap": 40}
# The depth-stage plan flags. plan.json has a key only when PLAN.md has its line (run_init.parse_flags),
# so a baseline plan.json and plan_params() are unchanged; flags() reads them over these defaults.
FLAG_DEFAULTS = {"depth": None, "models": None, "firecrawl": "on", "question_types": None, "weekly_windows": 6,
                 "materiality": 25.0}
FLAG_KEYS = tuple(FLAG_DEFAULTS)
DEFAULT_WAVE_CAP = {"deep": 8, "campaign": 30}  # gap-finder rounds when PLAN.md sets none, so every engine run ends


def plan_params(run):
    """RUN/plan.json (run_init.py checklist parses it from PLAN.md) over the defaults. Deep and Campaign always get a
    wave cap (DEFAULT_WAVE_CAP when none is set); Quick never uses the engine."""
    try:
        p = json.loads((run_dir(run) / "plan.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        p = {}
    p = p if isinstance(p, dict) else {}
    out = {k: p[k] if p.get(k) is not None else v for k, v in PLAN_DEFAULTS.items()}
    return {**out, "wave_cap": out["wave_cap"] or DEFAULT_WAVE_CAP.get(out["tier"])}


def plan_flags(run):
    """The depth-stage flags PLAN.md set (the FLAG_KEYS present in RUN/plan.json), else {}: the baseline has none."""
    try:
        p = json.loads((run_dir(run) / "plan.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: p[k] for k in FLAG_KEYS if isinstance(p, dict) and p.get(k) is not None}


def flags(run):
    """The depth-stage flags over FLAG_DEFAULTS: what every flag consumer reads."""
    return {**FLAG_DEFAULTS, **plan_flags(run)}


PRIOR_IDS = "local/prior-ids.json"  # run_init.py carry --deep: {"source", "carried", "rows": [...], "jobs": [...]}


def prior_ids(run):
    """RUN/local/prior-ids.json as a dict, or {} for a run that no deep carry made."""
    try:
        p = json.loads((run_dir(run) / PRIOR_IDS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return p if isinstance(p, dict) else {}


def prior_rows(run):
    """The evidence row IDs a deep carry brought in (set; empty for any other run)."""
    return {r for r in prior_ids(run).get("rows") or [] if isinstance(r, str)}


def prior_jobs(run):
    """The job IDs a deep carry brought in (set; empty for any other run). Their specs are never edited (jobs.refresh
    skips them), they are never launched or failed in the new run, and readers that look jobs up by item or key skip
    them. prior.deepen fails a source job that was still pending, so every prior job is done or failed."""
    return {j for j in prior_ids(run).get("jobs") or [] if isinstance(j, str)}


def own_specs(run, strict=True):
    """{job ID: spec} of this run's own jobs, in ID order: every RUN/jobs/<id>.json except a deep carry's prior jobs
    (prior_jobs). Readers that match or group jobs by key, template or review use it (jobs.launchable's pilot hold,
    jobs.admit's taken keys, jobs.job_with_key, resolve.unused_checks), so the source run's jobs never count as this
    run's. strict: a spec that is not valid JSON raises ValueError; else it, and a spec that is not an object, is skipped."""
    d, skip, out = run_dir(run) / "jobs", prior_jobs(run), {}
    ids = sorted(p.stem for p in d.glob("*.json") if re.fullmatch(r"[a-z]\d+", p.stem)) if d.is_dir() else []
    for j in ids:
        if j in skip:
            continue
        try:
            s = json.loads((d / f"{j}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            if strict:
                raise
            continue
        if strict or isinstance(s, dict):
            out[j] = s
    return out


def upgraded(run):
    """The run uses the depth-stage upgrade: PLAN.md set a flag line, or `run_init.py carry --deep` made it
    (RUN/local/prior-ids.json). Upgrade-only behaviour (jobs.py new's key reuse) is off otherwise."""
    return bool(plan_flags(run)) or (run_dir(run) / PRIOR_IDS).is_file()


# Exact model IDs. An alias in a spec or on the Models line resolves to its ID.
MODEL_IDS = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5",
             "fable": "claude-fable-5-2"}
DEFAULT_MODEL_MAP = {"default": MODEL_IDS["opus"], "roles": {}, "fable_session": False}  # depth v1 with no Models line
ROLE_BY_TYPE = {"collect": "researcher", "verify": "verifier", "write": "writer", "grade": "grader",
                "gapfind": "gap-finder", "estimate": "estimator", "analyze": "analyst", "redteam": "red-teamer",
                "pilotreview": "pilot-reviewer", "tag": "tagger", "leaf": "leaf-analyst", "check": "card-checker",
                "reduce": "reducer", "synth": "synthesizer", "integrate": "integrator", "strategist": "strategist",
                "judge": "judge", "reader": "reader"}  # engine/wave.js ROLES, by job type
EFFORTS = ("low", "medium", "high", "xhigh", "max")  # the Workflow agent() effort option (P7); none: the session's


def model_id(name):
    """An exact model ID for an alias or an ID; None for anything else."""
    if not isinstance(name, str):
        return None
    name = name.strip().lower()
    return MODEL_IDS.get(name) or (name if name in MODEL_IDS.values() else None)


def model_map(params):
    """The run's model map from flags(): the Models line, else DEFAULT_MODEL_MAP under depth v1, else None
    (the baseline: no job is stamped and no model is resolved)."""
    if isinstance(params.get("models"), dict):
        return copy.deepcopy(params["models"])
    return copy.deepcopy(DEFAULT_MODEL_MAP) if params.get("depth") == "v1" else None


def resolve_model(params, role, requested=None):
    """The model a job runs on. With no model map: `requested` unchanged (the baseline). With one: an alias or ID in
    `requested` resolves to its exact ID (an explicit model wins); otherwise the map's model for `role`, else its
    default. A string that is no known model is returned as it is."""
    m = model_map(params)
    if m is None:
        return requested
    if isinstance(requested, str) and requested.strip():
        return model_id(requested) or requested
    return (m.get("roles") or {}).get(role) or m.get("default")
