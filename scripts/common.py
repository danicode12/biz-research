"""Shared helpers for biz-research scripts. Python 3.10+ stdlib only."""
import hashlib
import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
KEYS_FILE = SKILL_DIR / "config" / "shared-keys.env"


def load_keys(path=KEYS_FILE):
    """The shared keys file as a dict; the environment wins per key."""
    keys = {}
    p = Path(path)
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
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
