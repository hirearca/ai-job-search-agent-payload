"""kit_guard: refuse to run a kit script unless the agent loaded the skill.

Usage (one line at the top of each script, after imports):
    from kit_guard import require_skill
    require_skill("resume-tailor", step=8)

Checks .kit/active-skill.json in the kit root: receipt exists, skill name
matches, sha256 matches the SKILL.md on disk, age < 6h. On failure prints
BLOCKED with the exact recovery command and exits 1. Set KIT_TEST_MODE=1
to bypass (test suite only).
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
    rp = os.path.join(root, ".kit", "active-skill.json") if root else None
    if not rp or not os.path.isfile(rp):
        blocked()
    try:
        r = json.load(open(rp))
        sp = os.path.join(root, "skills", skill_name, "SKILL.md")
        sha = hashlib.sha256(open(sp, "rb").read()).hexdigest()
    except Exception:
        blocked()
    if r.get("skill") != skill_name or r.get("skill_sha") != sha:
        blocked()
    if time.time() - r.get("started_at", 0) > MAX_AGE:
        blocked()
