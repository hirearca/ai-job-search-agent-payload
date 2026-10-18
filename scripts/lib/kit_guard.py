"""kit_guard: refuse to run a kit script unless the agent loaded the skill.

Usage (one line at the top of each script, after imports):
    from kit_guard import require_skill
    require_skill("resume-tailor", step=8)

Checks the skill's own receipt, .kit/active-<skill>.json in the kit root
(falling back to the legacy single slot .kit/active-skill.json when it names
this skill): receipt exists, skill name matches, sha256 matches the SKILL.md
on disk, age < 6h. On failure prints BLOCKED with the exact recovery command
and exits 1. Set KIT_TEST_MODE=1 to bypass (test suite only).

Per-skill files, because a pass interleaves skills: with one slot, `kit start
morning-brief` evicted the job-sourcing receipt and the ledger decides that
followed were BLOCKED (dogfood 2026-10-18). Starting one skill must never
invalidate another's live receipt.
"""
import hashlib
import json
import os
import sys
import time

MAX_AGE = 6 * 3600


def _kit_root():
    d = os.path.abspath(os.environ.get("KIT_ROOT") or os.getcwd())
    while True:
        if os.path.isdir(os.path.join(d, "skills")):
            return d
        p = os.path.dirname(d)
        if p == d:
            return None
        d = p


def require_skill(skill_name, step=None):
    if os.environ.get("KIT_TEST_MODE") == "1":
        return
    def blocked():
        msg = f"BLOCKED: run 'kit start {skill_name}'"
        if step is not None:
            msg += f" and follow step {step}"
        print(msg + ".", file=sys.stderr)
        sys.exit(1)
    root = _kit_root()
    if not root:
        blocked()
    r = _receipt_for(root, skill_name)
    if r is None:
        blocked()
    try:
        sp = os.path.join(root, "skills", skill_name, "SKILL.md")
        sha = hashlib.sha256(open(sp, "rb").read()).hexdigest()
    except Exception:
        blocked()
    if r.get("skill") != skill_name or r.get("skill_sha") != sha:
        blocked()
    if time.time() - r.get("started_at", 0) > MAX_AGE:
        blocked()


def _receipt_for(root, skill_name):
    """The skill's own receipt first; the legacy slot only if it names this skill."""
    candidates = [os.path.join(root, ".kit", f"active-{skill_name}.json"),
                  os.path.join(root, ".kit", "active-skill.json")]
    for rp in candidates:
        if not os.path.isfile(rp):
            continue
        try:
            r = json.load(open(rp))
        except Exception:
            continue
        if isinstance(r, dict) and r.get("skill") == skill_name:
            return r
    return None
