#!/usr/bin/env python3
"""Capture and scan every surviving lead from a sweep, one complete file each.

Part 1 of the job pipeline: the machine gets the postings and stores the actual
job description. Nothing here judges fit and nothing here scores. It fetches,
saves whole, and pulls out the handful of facts that decide whether a posting is
worth a reading cycle.

Replaces three scripts that each fetched the same page and kept a different
slice of it: job-fit.py (whole body, no file), job-verify.py (still-live check
plus requirements), job-enrich.py (band, seniority, authorization). One fetch,
one file, everything kept.

The one rule that matters here: **the description is saved untrimmed.** Every
tailored package before today was built against a JD I had trimmed by hand,
which meant a model decided what the job said before anybody read it. The file
this writes is what the employer published. What matters in it is a later
judgment, made against a complete record.

A posting that cannot be fetched is not a drop. It goes to the unread list as
work owing, because nothing has been decided about it. That distinction is the
whole reason the Adzuna lane looked like sixteen rejections instead of one bug.

The cheapest fetch is the one not made. Sources whose search API already hands
back the whole description carry it through on the lead as `jdHtml`, and this
script writes from that without a request. Never re-fetch a page for text the
sweep already handed over.

Usage:
  python3 scripts/job-capture.py --from-daily 2026-08-14 --no-wake
  job-capture.py --from-daily 2026-08-14 --detach the standard launch: hosts
                                                  fetch in parallel inside one
                                                  process, and the process is
                                                  detached into its own session
                                                  so a chat-session teardown
                                                  cannot kill it
  job-capture.py --from-daily 2026-08-14 --limit 20
  job-capture.py --url <posting url>              one posting (quote the URL; add
                                                  --url-id/--url-company/--url-title
                                                  so the filename carries identity)
  job-capture.py --refresh                        re-fetch what is already saved

Reads the sweep report at sweeps/sweep-<stamp>.json (the "jobs" and
"verifyLocation" lists) and writes one capture file per requisition into
postings/, plus a capture-<stamp>.json index. The buyer's agent runs this
right after the sweep, then scores from the captures.
"""
import argparse
import atexit
import os
import concurrent.futures
import fcntl
import hashlib
import itertools
import html
import json
import pathlib
import re
import signal
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

KIT = pathlib.Path(os.environ.get("JOB_SEARCH_KIT",
                                     pathlib.Path(__file__).resolve().parents[1])).resolve()
SWEEPS = KIT / "sweeps"
POSTINGS = KIT / "postings"
# Per-lead attempt journal, read by job-sweep --undecided to order the backlog.
ATTEMPTS = SWEEPS / "capture-attempts.json"
# The lib dir travels with this script, not with the KIT override, same as the
# sweep: JOB_SEARCH_KIT redirects data while code always resolves here.
_LIB = pathlib.Path(__file__).resolve().parent / "lib"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))
from request_budget import SourceRequestBudget  # noqa: E402
from stamp_lock import EXIT_BLOCKED, StampLocked, guard as stamp_guard  # noqa: E402


def _buyer_config():
    try:
        cfg = json.loads((KIT / "config.json").read_text())
    except (OSError, ValueError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


_BUYER = _buyer_config()
_REQ = _BUYER.get("requirements") or {}
_CITIES = [c.strip() for c in (_REQ.get("cities") or _REQ.get("locations") or [])
           if isinstance(c, str) and c.strip()]
_COUNTRY_CODE = str(_BUYER.get("country") or "ca").strip().lower()
_COUNTRY_NAMES = {"ca": "canada", "us": "united states", "uk": "united kingdom",
                  "gb": "united kingdom", "au": "australia", "ie": "ireland",
                  "de": "germany", "fr": "france", "nl": "netherlands",
                  "in": "india", "sg": "singapore"}
_COUNTRY_NAME = _COUNTRY_NAMES.get(_COUNTRY_CODE, _COUNTRY_CODE)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
# Adzuna serves the ad body only to something that looks like a browser. A bare
# User-Agent gets a 403 on the second request.
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
              "image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-CA,en;q=0.9",
    "Accept-Encoding": "identity",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-User": "?1",
}
GUEST = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{}"
ADZUNA_DETAILS = "https://www.adzuna.ca/details/{}"

TRACKING_QUERY_KEYS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "trackingid", "ref", "refid", "source", "trk",
    # Search-result furniture, not identity: the same posting surfaces at a
    # different position on every page, and a URL kept with its rank in it
    # canonicalizes differently from the same URL kept without one.
    "position", "pagenum",
}
LINKEDIN_ID = re.compile(r"(?:jobs/view/(?:[^/?]*-)?|\bli[-:]?)(\d{7,})", re.I)
ADZUNA_ID = re.compile(r"(?:adzuna[-:]|/(?:details|land/ad)/)(\d{7,})", re.I)

# Seconds between two requests to the same host. Adzuna starts refusing at
# anything near LinkedIn's pace; measured 2026-08-12, a burst of three got a 403
# on the second and did not clear for about a minute, while one every twenty
# seconds ran clean.
PACE = {"adzuna.ca": 20.0, "www.adzuna.ca": 20.0}
DEFAULT_PACE = 1.2
_last_hit = {}

# LinkedIn pacing is shared with the sweep through the persistent request
# journal (request-budget.json), not only the in-process gap above. The sweep
# and the capture are two processes knocking on the same guest endpoint, and
# on 2026-10-16 the morning search drew a 429 that capture, pacing only against
# itself, could not see. Capture now reserves every LinkedIn request in the
# same journal at the sweep's five second interval, and a 429 or 403 writes the
# same cooldown the sweep writes, so whichever process is next stops before it
# asks. LinkedIn only: Adzuna's pacing stays exactly as it was.
LINKEDIN_MIN_INTERVAL = 5.0
_linkedin_budget_state = None


def _linkedin_budget():
    global _linkedin_budget_state
    if _linkedin_budget_state is None:
        _linkedin_budget_state = SourceRequestBudget()
    return _linkedin_budget_state


def _linkedin_cooldown(error=None):
    """Write the shared LinkedIn cooldown through the budget layer's one rule.

    The length is the budget layer's call (request_budget.throttle): 900
    seconds for a first strike, doubling on consecutive 429s and 403s, with
    Retry-After winning when longer. The sweep's _source_cooldown goes through
    the same call, so the two processes agree on how long "slow down" lasts.
    Failing to persist it is reported, not fatal: the request that triggered
    it is already on its way up as an error.
    """
    try:
        _linkedin_budget().throttle("linkedin", error)
    except Exception as exc:
        print(f"  linkedin: failed to persist cooldown ({type(exc).__name__})", file=sys.stderr)


def _linkedin_success():
    """A LinkedIn page came back: clear the strike ladder in the shared journal."""
    try:
        _linkedin_budget().clear_strikes("linkedin")
    except Exception as exc:
        print(f"  linkedin: failed to clear strikes ({type(exc).__name__})", file=sys.stderr)


# ------------------------------------------------------- attempt journal
# One line per lead a real request went out for: how many times, when last,
# and how it ended. job-sweep --undecided orders the backlog from it, so a
# lead that drew a 429 rotates behind every lead that has never been tried
# instead of being the first fetch of every pass (2026-10-17: one lead at
# index 0 drew the 429 on four consecutive passes and parked 40+ others each
# time). A lead parked on the shared cooldown is NOT recorded: no request was
# made for it, and counting it would push the whole parked queue behind the
# one lead that actually failed. Written per outcome, under a file lock, so a
# run killed by a service restart keeps the attempts it did make.
_attempted = threading.local()
_attempts_lock = threading.Lock()


def _mark_request():
    """A request is going out for the lead the current thread is handling."""
    _attempted.hit = True


def _reset_request_mark():
    _attempted.hit = False


def _request_went_out():
    return bool(getattr(_attempted, "hit", False))


def load_attempts():
    try:
        data = json.loads(ATTEMPTS.read_text())
    except (OSError, ValueError):
        return {}
    leads = data.get("leads") if isinstance(data, dict) else None
    return {k: v for k, v in leads.items() if isinstance(v, dict)} if isinstance(leads, dict) else {}


def record_attempt(job, outcome):
    """Journal one real attempt on this lead, by every id the lead carries."""
    ids = [t for t in identity_tokens(job) if "://" not in t]
    if not ids:
        return
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with _attempts_lock:
        SWEEPS.mkdir(parents=True, exist_ok=True)
        lock_path = ATTEMPTS.with_name(ATTEMPTS.name + ".lock")
        with open(lock_path, "a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            leads = load_attempts()
            for jid in ids:
                prior = leads.get(jid) or {}
                try:
                    count = int(prior.get("attempts") or 0)
                except (TypeError, ValueError):
                    count = 0
                leads[jid] = {"attempts": count + 1, "lastAttempt": stamp,
                              "lastOutcome": str(outcome)[:200]}
            tmp = ATTEMPTS.with_name(f"{ATTEMPTS.name}.{os.getpid()}.{time.time_ns()}.tmp")
            tmp.write_text(json.dumps({"version": 1, "leads": leads}, indent=1, sort_keys=True))
            os.replace(tmp, ATTEMPTS)

# ------------------------------------------------------- standing kills
# Two standing decisions, and only two. Everything else is left for the read,
# because a filter that guesses is a filter that loses a good role silently.

# Chartered and commercial banks, deliberately narrow. Insurers, asset managers
# and fintechs stay in; the best-paying role found so far is a financial
# services FP&A seat that is not a bank.
BANK = re.compile(
    r"\b(scotiabank|bank of nova scotia|cibc|canadian imperial bank|\brbc\b|"
    r"royal bank of canada|\bbmo\b|bank of montreal|td bank|toronto[- ]dominion|"
    # LinkedIn lists the employer as bare "TD". Safe because BANK is matched
    # against company and title only, never the body.
    r"\btd\b|"
    r"national bank of canada|banque nationale|hsbc|citibank|citigroup|jpmorgan|"
    r"j\.p\. morgan|wells fargo|goldman sachs|morgan stanley|barclays|"
    r"desjardins|laurentian bank|eq bank|equitable bank|eqb inc|tangerine|"
    r"simplii|canadian western bank|atb financial|credit union|caisse populaire"
    r"|schedule i bank|chartered bank)\b", re.I)

# An agency posting hides the employer, so the only tell is how it refers to the
# client. Requires the client construction: a bare bank name in the body is a
# customer reference. Tipalti was dropped once for "trusted by J.P. Morgan and
# Visa", which is the opposite of a reason to drop it.
CLIENT_IS_A_BANK = re.compile(
    r"(our|the)\s+client[^.]{0,80}\b(bank|banking institution|schedule\s*i)\b|"
    r"\b(a|one of)\s+(the\s+)?(canada|canadian|nation)[^.]{0,40}\b"
    r"(bank|banking)\b[^.]{0,40}\b(client|our client)\b", re.I)

# Employers the buyer refuses to apply to, from config.json "banned_employers".
# The ban lives in the filter rather than in the skill notes because a note only
# works if it is read, and the capture is meant to be runnable unattended.
_BANNED = [b for b in (_BUYER.get("banned_employers") or [])
           if isinstance(b, str) and b.strip()]
# Word boundaries on the whole alternation: a bare substring match false-positives
# on innocent names ("TD" inside "Ltd", "EY" inside "Sobeys"). Short aliases
# like "EY" only match as standalone tokens, never inside longer words.
BANNED = (re.compile(r"\b(?:" + "|".join(re.escape(b) for b in _BANNED) + r")\b", re.I)
          if _BANNED else re.compile(r"(?!)"))

HOME_AREA = re.compile("|".join(re.escape(c) for c in _CITIES), re.I) if _CITIES else re.compile(r"(?!)")
REMOTE_HOME = re.compile(r"remote.{0,20}" + re.escape(_COUNTRY_NAME) + r"|" +
                         re.escape(_COUNTRY_NAME) + r".{0,20}remote", re.I)

# ----------------------------------------------------------------- the scan
# Not a score and not a verdict. These pull the sentences a human would look for
# first, so the deciding facts are on the page instead of buried in 900 words.
MONEY = re.compile(r"(?:CA\s?\$|C\$|\$|USD|CAD)\s?\d{2,3}(?:[,\s]\d{3})(?:\.\d{2})?"
                   r"(?:\s?(?:-|to|–|–|and)\s?(?:CA\s?\$|C\$|\$|USD|CAD)?"
                   r"\s?\d{2,3}(?:[,\s]\d{3})(?:\.\d{2})?)?")
AUTHORIZATION = re.compile(
    r"\b(work\s+authoriz\w+|authorized to work|legally\s+(?:authorized|entitled|eligible)|"
    r"eligible\s+to\s+work|work\s+permit|visa\s+sponsorship|sponsorship|"
    r"permanent resident|security\s+clearance|reliability\s+status|"
    r"enhanced\s+screening|criminal\s+record\s+check)\b", re.I)
ONSITE = re.compile(r"\b(hybrid|on-?site|in-?office|remote|days? (?:a|per) week|"
                    r"must\s+(?:be\s+(?:located|based)|reside|live)|relocat\w+)\b", re.I)
YEARS = re.compile(r"(\d{1,2})\s*\+?\s*(?:to\s*\d{1,2}\s*)?(?:or\s+more\s+)?year", re.I)
CREDENTIAL = re.compile(r"\b(cpa|cma|cfa|mba|acca|cima|p\.?eng|pmp|cscp|cphr|"
                        r"chartered\s+(?:accountant|financial\s+analyst))\b", re.I)
TERM = re.compile(r"\b(contract|fixed[- ]term|maternity|parental leave|"
                  r"\d{1,2}[- ]month|temporary|interim)\b", re.I)
# The employer's own words for a dead posting. Mechanical half of the
# legitimacy check (see the job-sourcing skill, Step 2b): catches
# "this position has been filled" in captured text. Removals and 404s
# need the agent's URL re-fetch; no text scan can see those.
EXPIRED = re.compile(
    r"\b(this position has been filled|"
    r"position (?:has been |is )?(?:filled|closed)|"
    r"no longer accepting applications?|"
    r"applications? (?:are|is) (?:now )?closed|"
    r"(?:this |the )?(?:job|posting|requisition) (?:has |is )?"
    r"(?:expired|closed|removed|no longer available)|"
    r"this requisition is no longer (?:available|open))\b", re.I)


# Tags that end a line of thought. A JD is mostly bullets and short paragraphs,
# and flattening it to one unbroken string is what made the scan quote 1,200
# characters of requirements as a single "sentence".
BLOCK = re.compile(r"</?(?:p|div|br|li|ul|ol|h[1-6]|tr|table|section|"
                   r"blockquote|hr)\b[^>]*>", re.I)


def strip_html(fragment):
    """Tags out, entities resolved, block boundaries kept as newlines.

    Unescaped first and then again. Greenhouse returns the description with its
    tags entity-encoded, so stripping before unescaping found no tags to strip
    and then unescaping handed back raw HTML as "plain text": every Greenhouse
    posting captured on 2026-08-15 had `<li>` and `<div class=...>` sitting in
    the body a tailoring cycle was supposed to read.

    Block tags become newlines rather than spaces because the scan splits on
    sentence boundaries, and a bullet list has none.
    """
    s = html.unescape(fragment)
    for _ in range(2):
        s = BLOCK.sub("\n", s)
        s = re.sub(r"<[^>]+>", " ", s)
        s = html.unescape(s)
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r" *\n[ \n]*", "\n", s)
    return s.strip()


def canonical_url(value):
    """Normalize a posting URL for capture reuse without losing seat identity."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return raw.lower().rstrip("/")
    query = [
        (key, val) for key, val in urllib.parse.parse_qsl(parsed.query)
        if key.casefold() not in TRACKING_QUERY_KEYS and not key.casefold().startswith("utm_")
    ]
    path = parsed.path.rstrip("/") or "/"
    return urllib.parse.urlunsplit((
        parsed.scheme.lower(), parsed.netloc.lower(), path,
        urllib.parse.urlencode(sorted(query)), "",
    ))


def source_identity_keys(*values):
    keys = set()
    for value in values:
        raw = str(value or "")
        keys.update(f"linkedin:{match}" for match in LINKEDIN_ID.findall(raw))
        keys.update(f"adzuna:{match}" for match in ADZUNA_ID.findall(raw))
    return keys


def capture_frontmatter(path):
    text = path.read_text(errors="replace")
    match = re.match(r"^---\n(.*?)\n---", text, re.S)
    fields = {}
    if match:
        for line in match.group(1).splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                fields[key.strip()] = value.strip()
    return fields


def identity_tokens(job):
    """The identities a lead carries: its id and every source id the ledger merged into it.

    A lead with no id at all (a bare --url capture) is identified by its
    canonical URL instead, so the file still has something to be found by.
    """
    source_ids = job.get("sourceIds") or []
    if isinstance(source_ids, str):
        source_ids = [source_ids]
    tokens = []
    for value in [job.get("id"), *source_ids]:
        value = str(value or "").strip()
        if value and value not in tokens:
            tokens.append(value)
    return tokens or [t for t in [canonical_url(job.get("url"))] if t]


def slug_stem(job):
    """The identity-free part of a lead's slug: company and title, normalized.

    slugify() appends a digest of the lead id, so two captures of one seat
    under two ids share the stem and differ only in the tail. The stem alone
    is not an identity (see slugify on the Instacart collision), which is why
    stem matching in matching_capture demands the stem be unambiguous on disk.
    """
    stem = re.sub(r"[^a-z0-9]+", "-",
                  f"{job.get('company', '')} {job.get('title', '')}".lower()).strip("-")
    return stem[:80].rstrip("-")


def file_stem(path):
    """A posting file's stem: its filename with the slug digest tail removed."""
    return re.sub(r"-[0-9a-f]{6,12}$", "", path.stem)


def index_capture(fields, path, index):
    """Enter one posting file's identities into the index, first writer wins."""
    url = canonical_url(fields.get("url"))
    digest = str(fields.get("jd_sha256") or "").strip().lower()
    if url:
        index["url"].setdefault(url, path)
    if re.fullmatch(r"[0-9a-f]{64}", digest):
        index["hash"].setdefault(digest, path)
    # The stem is registered alongside the real identities, as a fallback of
    # last resort for files written before source_job_id and aliases existed:
    # their frontmatter names only the id they were captured under, so a
    # repost lead under a new id has no recorded key in common with them.
    # A stem claimed by two files is marked ambiguous (False) and never
    # matches: two requisitions sharing company and title stay two files.
    stem = file_stem(path)
    if stem and stem != "posting":
        prior_stem = index["stem"].get(stem)
        if prior_stem is None:
            index["stem"][stem] = path
        elif prior_stem != path:
            index["stem"][stem] = False
    # aliases are the other ids this JD was captured under. On 2026-10-16
    # three leads sat on disk as JD-hash siblings of an earlier capture, and
    # the only record linking the new id to the file was the run index, which
    # the restart overwrote. The file now carries the link itself.
    aliases = str(fields.get("aliases") or "").split()
    for alias in aliases:
        alias_url = canonical_url(alias) if "://" in alias else ""
        if alias_url:
            index["url"].setdefault(alias_url, path)
    for key in source_identity_keys(fields.get("url"), fields.get("source_job_id"), *aliases):
        index["source"].setdefault(key, path)


def index_capture_records(index, paths=None):
    """Fold prior runs' capture indexes into the identity index.

    A capture index records, per lead, the file its JD landed in, including
    projections onto a sibling's file (jd_origin cache:jd-hash) and --url
    captures whose record is the only place the lead id was written down.
    Those links used to be invisible to the next run, and a same-stamp
    restart overwrote the one index holding them before anyone read it:
    on 2026-10-16 the Stevenson lead li-4478761476 sat in capture-single.json
    pointing at its sibling's file and was still parked as unread. Reading
    the records works because the index is built before this run writes its
    own capture index. First writer wins, and the posting files themselves
    are indexed first, so a record can only add links, never move one.
    """
    candidates = paths if paths is not None else sorted(POSTINGS.glob("capture-*.json"))
    for path in candidates:
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        for record in data.get("saved") or []:
            if not isinstance(record, dict):
                continue
            target = pathlib.Path(str(record.get("file") or ""))
            if not target.exists():
                continue
            url = canonical_url(record.get("url"))
            if url:
                index["url"].setdefault(url, target)
            digest = str(record.get("jd_sha256") or "").strip().lower()
            if re.fullmatch(r"[0-9a-f]{64}", digest):
                index["hash"].setdefault(digest, target)
            source_ids = record.get("sourceIds") or []
            if isinstance(source_ids, str):
                source_ids = [source_ids]
            for key in source_identity_keys(record.get("id"), *source_ids):
                index["source"].setdefault(key, target)


def capture_identity_index(paths=None):
    """Index existing complete captures by canonical URL, source ID and JD hash."""
    index = {"url": {}, "source": {}, "hash": {}, "stem": {}}
    candidates = paths if paths is not None else sorted(POSTINGS.glob("*.md"))
    for path in candidates:
        try:
            fields = capture_frontmatter(path)
        except OSError:
            continue
        index_capture(fields, path, index)
    index_capture_records(index)
    return index


def recorded_match(job, index):
    """A capture linked to this lead by a recorded key: URL or source id."""
    url = canonical_url(job.get("url"))
    if url and url in index["url"]:
        return index["url"][url]
    source_ids = job.get("sourceIds") or []
    if isinstance(source_ids, str):
        source_ids = [source_ids]
    values = [job.get("id"), job.get("url"), *source_ids]
    for key in source_identity_keys(*values):
        if key in index["source"]:
            return index["source"][key]
    return None


def matching_capture(job, index):
    hit = recorded_match(job, index)
    if hit is not None:
        return hit
    # Last resort, for files whose frontmatter predates source_job_id: the
    # slug stem. It fires only when exactly one file on disk carries the
    # stem, so two requisitions that share company and title (the Instacart
    # collision in slugify) are never collapsed into one capture.
    stem = slug_stem(job)
    if stem:
        hit = index.get("stem", {}).get(stem)
        if hit:
            return hit
    return None


def register_capture(path, index):
    index_capture(capture_frontmatter(path), path, index)


def note_alias(path, job):
    """Record on the posting file that this lead's JD is the one it already holds.

    Called when a fetched JD hashes to a file captured under another id. Run 1
    on 2026-10-16 projected WSP li-4469612189, Co-operators li-4470620711 and
    Stevenson li-4478761476 onto their siblings' files this way and wrote the
    link nowhere durable; the restart could not see it and parked all three
    behind the LinkedIn cooldown with their JDs sitting on disk. Only the
    frontmatter changes: the description below it is never touched.
    """
    text = path.read_text()
    match = re.match(r"^---\n(.*?)\n---", text, re.S)
    if not match:
        return False
    lines = match.group(1).splitlines()
    own = {str(v).strip() for k, v in (ln.split(":", 1) for ln in lines if ":" in ln)
           if k.strip() == "source_job_id"}
    fresh = [t for t in identity_tokens(job) if t not in own]
    for i, line in enumerate(lines):
        if line.startswith("aliases:"):
            have = line.split(":", 1)[1].split()
            fresh = [t for t in fresh if t not in have]
            if not fresh:
                return False
            lines[i] = "aliases: " + " ".join(have + fresh)
            break
    else:
        if not fresh:
            return False
        lines.append("aliases: " + " ".join(fresh))
    path.write_text(text[:match.start(1)] + "\n".join(lines) + text[match.end(1):])
    return True


_pace_lock = threading.Lock()
_host_locks = {}


def _host_gate(host):
    """One lock per host, created once, handed to every worker that wants it.

    The pacing rule is per host and always was. What changed is that several
    workers now run at once, so `_last_hit` is read and written concurrently and
    the gap it enforces is only real if the check and the stamp happen together.
    Without this, two workers both read "last hit was 20 seconds ago", both
    decide they may go, and the 20 second gap silently becomes zero at exactly
    the moment politeness matters most.

    Holding the lock across the request, not just the bookkeeping, is the point.
    It keeps each host strictly one-at-a-time and correctly spaced, which is the
    behaviour that has kept us un-banned, while leaving different hosts free to
    run in parallel. LinkedIn's wait no longer blocks Adzuna.
    """
    with _pace_lock:
        return _host_locks.setdefault(host, threading.Lock())


def fetch(url, tries=4):
    """GET a page, pacing per host and retrying with backoff.

    Everything, including the backoff, happens under the host's lock. Backing
    off outside it would let the other workers queued on the same host keep
    knocking while this one serves the penalty, which is precisely backwards:
    a 429 or a 403 is the host telling all of us to slow down, not just the
    worker unlucky enough to hear it. One bad URL delaying its own host's queue
    by a couple of minutes is a cheap price. A ban is not.
    """
    host = urllib.parse.urlparse(url).netloc.lower()
    gap = PACE.get(host, DEFAULT_PACE)
    linkedin = "linkedin" in host
    gate = _host_gate(host)
    with gate:
        for attempt in range(tries):
            if linkedin:
                # Reserve in the shared journal before the request goes out. An
                # active cooldown raises here, before any wait, which is what
                # empties the rest of this run's LinkedIn queue onto the unread
                # list: parked as work owing, never scored blind.
                _linkedin_budget().reserve("linkedin", min_interval=LINKEDIN_MIN_INTERVAL)
            wait = gap - (time.monotonic() - _last_hit.get(host, -1e9))
            if wait > 0:
                time.sleep(wait)
            _last_hit[host] = time.monotonic()
            _mark_request()
            try:
                page = urllib.request.urlopen(
                    urllib.request.Request(url, headers=HEADERS),
                    timeout=30).read().decode("utf-8", "ignore")
            except urllib.error.HTTPError as e:
                if linkedin and e.code in (429, 403):
                    # LinkedIn said stop. Write the cooldown both processes read
                    # and raise with no retry: a retry here is the burst that
                    # turns a rate limit into a ban.
                    _linkedin_cooldown(e)
                    print(f"  linkedin: HTTP {e.code}, shared cooldown written; remaining "
                          f"LinkedIn leads in this run are skipped", file=sys.stderr)
                    raise
                # 404 means the ad is gone and no amount of waiting fixes it.
                # 405 is the method being refused, which waiting does not
                # change either: Adzuna's bare /details/ page answered 405 on
                # every fetch for four days and each one burned 140 seconds
                # of backoff before the lead was parked.
                if e.code in (404, 405) or attempt == tries - 1:
                    raise
                time.sleep(20 * (2 ** attempt))
            except Exception:
                if attempt == tries - 1:
                    raise
                time.sleep(5 * (2 ** attempt))
            else:
                if linkedin:
                    # LinkedIn answered. Whatever strikes the journal held are
                    # over; the next 429 starts the ladder at 900 again.
                    _linkedin_success()
                return page


def _adzuna_body(raw):
    """The ad body of an Adzuna details page as text, or None when the page has none."""
    body = re.search(r'<section[^>]*class="[^"]*adp-body[^"]*"[^>]*>(.*?)</section>',
                     raw, re.S)
    return strip_html(body.group(1)) if body else None


def _generic_body(raw):
    """The readable body of an unknown page over the length bar, or None."""
    for pat in (r'<div[^>]*class="[^"]*(?:job|posting)[-_]?(?:description|content)'
                r'[^"]*"[^>]*>(.*?)</div>\s*</div>',
                r'<section[^>]*class="[^"]*(?:job|posting)[^"]*"[^>]*>(.*?)</section>',
                r'<main\b[^>]*>(.*?)</main>'):
        m = re.search(pat, raw, re.S | re.I)
        if m and len(strip_html(m.group(1))) > 400:
            return strip_html(m.group(1))
    txt = strip_html(re.sub(r"<(script|style)\b.*?</\1>", " ", raw, flags=re.S | re.I))
    return txt if len(txt) >= 400 else None


def jd_text(url, carried=""):
    """The whole posting body as plain text. See capture_text for the rules."""
    return capture_text(url, carried)[0]


def capture_text(url, carried="", fallback_url=None):
    """The whole posting body as plain text, by source, with where it came from.

    Returns (text, origin). origin is "sweep-api" when the sweep carried the
    description, "fetched" for the source's own posting page, and
    "fetched:adzuna-redirect" when the Adzuna details page failed and the
    lead's own redirect URL answered instead.

    Per-source, because a single generic parser sent an Adzuna ad id to
    LinkedIn's job endpoint and got a 404 every time. Sixteen of the seventeen
    "could not read posting" lines on 2026-08-11 were that bug, recorded as
    rejections, which is why it went unnoticed for a lane's entire lifetime.

    `carried` is the description the sweep already had. Himalayas, Ashby,
    Greenhouse and Lever all hand back the full JD in the same call that finds
    the lead, and then their posting pages refuse the fetcher: himalayas.app
    403s everything and Ashby renders in JavaScript. Re-fetching a page whose
    contents are already in hand is how the lane lost every role it found on
    2026-08-14. Carried text wins outright; no request is made at all.

    The Adzuna search excerpt is never `carried`: it is a truncated snippet,
    and the rule here is that the description is saved untrimmed or not at all.
    """
    if carried and len(strip_html(carried)) > 400:
        return strip_html(carried), "sweep-api"
    host = urllib.parse.urlparse(url).netloc.lower()

    if "adzuna" in host:
        # /land/ad/<id> is a redirect stub that refuses direct GETs; /details/
        # is the readable page and takes the same id.
        m = re.search(r"/(?:details|land/ad)/(\d+)", url) or re.search(r"(\d{8,})", url)
        if not m:
            raise ValueError(f"no adzuna id in {url}")
        details = ADZUNA_DETAILS.format(m.group(1))
        try:
            body = _adzuna_body(fetch(details))
            if body:
                return body, "fetched"
            failure, cause = "adzuna page had no ad body", None
        except urllib.error.HTTPError as e:
            failure, cause = f"adzuna details HTTP {e.code}", e
        # Bounded fallback, one more request: the URL the lead arrived with,
        # as the API handed it over. Since 2026-10-14 the bare details page
        # has answered 405 on every fetch while the same page with the API's
        # own query string serves the ad; the redirect may also land on the
        # employer's site, which the generic extraction reads. The origin is
        # recorded as the fallback so the posting file says where its JD
        # came from. Nothing here ever uses the search excerpt as the JD.
        original = str(fallback_url or url or "").strip().rstrip("/")
        if not original or original == details or not urllib.parse.urlparse(original).netloc:
            if cause is not None:
                raise cause
            raise ValueError(failure)
        try:
            raw = fetch(original)
        except Exception as e:
            raise ValueError(f"{failure}; redirect fallback {type(e).__name__}: {e}") from e
        body = _adzuna_body(raw)
        if body and len(body) > 400:
            return body, "fetched:adzuna-redirect"
        body = _generic_body(raw)
        if body:
            return body, "fetched:adzuna-redirect"
        raise ValueError(f"{failure}; redirect fallback page had no readable body")

    if "linkedin" in host:
        m = re.search(r"/jobs/view/[^/?]*?(\d{8,})", url) or re.search(r"(\d{10})", url)
        if not m:
            raise ValueError(f"no job id in {url}")
        raw = fetch(GUEST.format(m.group(1)))
        body = re.search(
            r'class="[^"]*show-more-less-html__markup[^"]*"[^>]*>(.*?)</div>', raw, re.S)
        return strip_html(body.group(1) if body else raw), "fetched"

    body = _generic_body(fetch(url))
    if body is None:
        raise ValueError("page had no readable body")
    return body, "fetched"


def where(location, text):
    """Describe the location rather than rule on it.

    "elsewhere" is a flag for the read, not a rejection. The body is where a
    posting says whether the seat is remote, and a bare "Ontario, Canada"
    resolves either way often enough that a string test cannot decide it.
    """
    if _CITIES and HOME_AREA.search(location):
        return "home-area"
    if REMOTE_HOME.search(location):
        return "remote-home"
    if REMOTE_HOME.search(text[:6000]) or (_CITIES and HOME_AREA.search(text[:6000])):
        return "body-says-remote-or-home"
    return "elsewhere"


def blocked(company, title, text):
    """Standing blocks only. Everything else is left for the read.

    A posting from a banned employer is not a near miss to be judged case by
    case, it is a mistake, so it is blocked here rather than scored later.
    """
    who = f"{company} {title}"
    if BANNED.search(who):
        return "banned employer"
    return None


def sentences(text):
    return [" ".join(s.split()) for s in re.split(r"(?<=[.!?;:])\s+|\n+", text)
            if len(s.strip()) > 12]


# Dated application deadlines. The expired-language scan above catches the
# employer's "no longer accepting applications" phrasing, but a posting can
# also die by date: "Deadline: 18 September 2026" in the body, past as of
# the scan, is expired too. On 2026-10-07 a Novo Nordisk posting stated
# "Deadline: 18 September 2026" and was captured, read, and scored before
# the deadline was caught at scoring review, so the mechanical scan now
# covers it.
# Conservative by design: only month-name and ISO dates attached to an
# explicit deadline/apply-by/closing-date label fire. Numeric slashes
# (09/18/2026) are skipped because day/month order is unresolvable, and a
# bare "founded in 1998" or "start date: 1 November" sentence never carries
# a deadline label, so it cannot trip the scan.
DEADLINE_LABEL = re.compile(
    r"\b(?:deadline|apply by|applications? (?:are |is )?(?:close|due|must be "
    r"(?:received|submitted))|closing date|last date to apply)\b", re.I)
_MONTHS = ("january february march april may june july august september "
           "october november december").split()
MONTHS = {m: i + 1 for i, m in enumerate(_MONTHS)}
MONTH_ABBR = {m[:3]: i + 1 for i, m in enumerate(_MONTHS)}
DEADLINE_DATE = re.compile(
    r"(?P<d1>\d{1,2})\s+(?P<m1>[A-Za-z]{3,9})\s*,?\s*(?P<y1>\d{4})|"
    r"(?P<m2>[A-Za-z]{3,9})\s+(?P<d2>\d{1,2})\s*,?\s*(?P<y2>\d{4})|"
    r"(?P<y3>\d{4})-(?P<m3>\d{2})-(?P<d3>\d{2})", re.I)


def _deadline_date(sentence):
    m = DEADLINE_DATE.search(sentence)
    if not m:
        return None
    try:
        if m.group("y1"):
            month = MONTHS.get(m.group("m1").lower()) or \
                MONTH_ABBR.get(m.group("m1").lower()[:3])
            d = datetime(int(m.group("y1")), month, int(m.group("d1"))).date()
        elif m.group("y2"):
            month = MONTHS.get(m.group("m2").lower()) or \
                MONTH_ABBR.get(m.group("m2").lower()[:3])
            d = datetime(int(m.group("y2")), month, int(m.group("d2"))).date()
        else:
            d = datetime(int(m.group("y3")), int(m.group("m3")),
                         int(m.group("d3"))).date()
    except (ValueError, TypeError):
        return None
    return d


def expired_language(text):
    """First expired-posting sentence in the text, or None.

    Mechanical half of the legitimacy check: the employer's own
    "this position has been filled" language. The agent still re-fetches
    the canonical URL for 404s and removals, which no text scan can see.
    """
    for s in sentences(text):
        if EXPIRED.search(s):
            return s
    return None


def past_deadline(text, today=None):
    """First explicit past application-deadline date in the text, or None.

    Mechanical half of the legitimacy check: a dated deadline ("Deadline:
    18 September 2026") is expired the day it passes. Scans label-anchored
    windows on the raw text rather than on sentences(), because sentences()
    splits on colons and newlines and the label ("Deadline:") routinely
    lands in a different fragment than its date. Only fires on a date
    attached to a deadline/apply-by/closing-date label, so "founded in
    1998" or a start date never trips it. Returns the label-through-date
    quote for the agent. `today` is injectable for tests.
    """
    if today is None:
        today = datetime.now().date()
    for m in DEADLINE_LABEL.finditer(text):
        # the date sits right after the label, inside the same sentence
        tail = re.split(r"[.!?;\n]", text[m.end():m.end() + 80], 1)[0]
        dm = DEADLINE_DATE.search(tail)
        if not dm:
            continue
        d = _deadline_date(tail)
        if d is None or d >= today:
            continue
        return text[m.start():m.end() + dm.end()].strip(" .,;:\n") or tail.strip()
    return None


def scan(text):
    """The deciding sentences, quoted whole, grouped by what they decide.

    Quoted rather than summarised on purpose. A summary of a pay band is a
    number somebody has to trust; the sentence is a number the buyer can negotiate
    against, which is why the old scraper reading bands off LinkedIn's sidebar
    was a real problem and not a cosmetic one.
    """
    found = {"pay": [], "authorization": [], "location and term": [],
             "years and credentials": []}
    for s in sentences(text):
        if MONEY.search(s):
            found["pay"].append(s)
        if AUTHORIZATION.search(s):
            found["authorization"].append(s)
        if ONSITE.search(s) or TERM.search(s):
            found["location and term"].append(s)
        if YEARS.search(s) or CREDENTIAL.search(s):
            found["years and credentials"].append(s)
    # Six of anything is enough to decide with. More is a wall of text nobody
    # reads, and the complete description is directly below it either way.
    return {k: v[:6] for k, v in found.items() if v}


def slugify(job):
    """One file per requisition, not one file per job title.

    The tail is a digest of the lead id, and it is not decoration. Company plus
    title alone collided on 28 slugs across two sweeps and roughly fifty
    postings overwrote each other silently. The one that made it visible:
    Instacart posts its Eversight RevOps role as two requisitions, one Canadian
    at CAD 140-147.5K and one American, identical company and title. The second
    capture replaced the Canadian file with the American one, and the only
    surviving trace was a changed URL in a header nobody re-reads.

    Two sources carrying the same role now make two files. That is the honest
    outcome: deduping seats is the ledger's job, and a filename that dedupes by
    accident loses a real posting to save a byte.

    A bare --url capture with no company or title has no identity in the stem
    at all: every such file is "posting-<digest>", and a short digest is the
    only thing separating one stranger URL from another. Those get a 48-bit
    digest instead of 24. Pass --url-id/--url-company/--url-title and the stem
    carries real identity again.
    """
    key = job.get("id") or job.get("url") or ""
    stem = slug_stem(job)
    digest_len = 6 if stem else 12
    s = stem or "posting"
    return f"{s}-{hashlib.sha256(key.encode()).hexdigest()[:digest_len]}"


def write_posting(job, text, verdict, origin):
    """One file per posting: the facts on top, the employer's own words below."""
    slug = slugify(job)
    path = POSTINGS / f"{slug}.md"
    if path.exists():
        # Never silently replace one posting with another. Two different
        # postings landing on the same path is a collision, not a refresh:
        # fail loudly so the run retries with real identity instead of
        # destroying the earlier file with a clean exit code. The same URL
        # overwriting itself is the legitimate --refresh path and stays allowed.
        try:
            prior_fields = capture_frontmatter(path)
        except OSError:
            prior_fields = {}
        prior_url = canonical_url(prior_fields.get("url"))
        this_url = canonical_url(job.get("url"))
        if prior_url and this_url and prior_url != this_url:
            raise SystemExit(
                f"refusing to overwrite {path.name}: it holds "
                f"{prior_fields.get('url')}, new capture is {job.get('url')}. "
                f"Pass --url-id/--url-company/--url-title so the slug carries "
                f"identity, then retry.")
    now = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M %Z")
    digest = hashlib.sha256(text.encode()).hexdigest()

    head = [
        "---",
        f"company: {job.get('company', '')}",
        f"title: {job.get('title', '')}",
        f"url: {job.get('url', '')}",
        # The lead's own id, and any sibling ids the ledger merged into it.
        # The index reader looked for source_job_id since the cache index was
        # built, but nothing ever wrote it: a --url capture whose URL carried
        # no id left a file no later run could connect to its lead.
        f"source_job_id: {job.get('id', '')}",
        f"aliases: {' '.join(t for t in identity_tokens(job) if t != str(job.get('id') or ''))}",
        f"source: {job.get('source', '')}",
        f"posted: {job.get('posted', '')}",
        f"location: {job.get('location', '')}",
        f"location_verdict: {verdict}",
        f"sweep_band: {job.get('bandText', '') or 'none published'}",
        f"captured: {now}",
        f"jd_sha256: {digest}",
        f"jd_chars: {len(text)}",
        f"jd_origin: {origin}",
        "---",
        "",
        f"# {job.get('title', '')} at {job.get('company', '')}",
        "",
        "## Scan",
        "",
        "Sentences the employer wrote that decide whether this is worth a cycle.",
        "Quoted, never summarised. Nothing below is a verdict.",
        "",
    ]
    s = scan(text)
    if s:
        for section, lines in s.items():
            head.append(f"### {section}")
            head.append("")
            for ln in lines:
                head.append(f"- {ln}")
            head.append("")
    else:
        head += ["Nothing matched. Read the description.", ""]

    head += ["## Description, as published", "",
             "Complete and untrimmed. Do not edit this section by hand.", "",
             text, ""]
    path.write_text("\n".join(head))
    return path, digest


def cached_posting_record(job, path):
    """Project an existing complete posting into today's capture index.

    A cached file is still a successfully collected JD. Counting it as skipped
    without listing it in ``saved`` made downstream readers call it unread.
    """
    text = path.read_text()
    if "## Description, as published" not in text:
        raise ValueError("cached posting has no complete-description marker")
    parts = text.split("---", 2)
    if len(parts) < 3:
        raise ValueError("cached posting has no frontmatter")
    fields = {}
    for line in parts[1].splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip()] = value.strip()
    required = ("location_verdict", "jd_sha256", "jd_chars")
    if any(not fields.get(key) for key in required):
        raise ValueError("cached posting frontmatter is incomplete")
    return {
        "slug": path.stem,
        "id": job.get("id", ""),
        "company": job.get("company", ""),
        "title": job.get("title", ""),
        "url": job.get("url", ""),
        "source": job.get("source", ""),
        "sourceIds": job.get("sourceIds") or [],
        "location_verdict": fields["location_verdict"],
        "jd_sha256": fields["jd_sha256"],
        "jd_chars": int(fields["jd_chars"]),
        "jd_origin": f"cache:{fields.get('jd_origin') or 'unknown'}",
        "file": str(path),
    }




def wake_me():
    """No-op in the kit build.

    The original fired a standing notifier on its author's machine. The
    buyer's agent runs the capture itself and reads the capture index when it
    finishes, so there is nothing to wake.
    """
    return


def load_jobs(a):
    if a.url:
        return [{"url": a.url,
                 "id": a.url_id or "",
                 "company": a.url_company or "",
                 "title": a.url_title or "",
                 "location": a.url_location or ""}]
    for name in (f"daily-{a.from_daily}.json", f"sweep-{a.from_daily}.json"):
        f = SWEEPS / name
        if f.exists():
            d = json.loads(f.read_text())
            # job-sweep writes "jobs" and "verifyLocation"; job-daily writes
            # "keep". Reading only "keep" and "leads" meant a sweep report
            # loaded as zero leads and reported a clean run of nothing.
            # verifyLocation is in on purpose: those are postings whose location
            # string said neither Canada nor anywhere else, and the body is the
            # only thing that can settle it. Capturing them is how they get
            # resolved instead of quietly aging out.
            jobs = (d.get("keep") or d.get("leads")
                    or (d.get("jobs") or []) + (d.get("verifyLocation") or []))
            if not jobs:
                raise SystemExit(f"{f.name} held no leads in any known key")
            return jobs
    raise SystemExit(f"no sweep found for {a.from_daily} in {SWEEPS}")


# A single posting's honest worst case is about four minutes: a 20 second
# Adzuna gap, three retries backing off 20, 40 and 80 seconds, and up to three
# 30 second socket timeouts underneath them. Ten minutes is that with room to
# spare. Past ten minutes on one posting is not patience, it is a wedge.
STALL_SECONDS = 600
_beat = {"at": 0.0, "what": "not started"}

# Set the moment the capture index reaches a terminal status ("complete" or
# "aborted"). The watchdog rewrites the index on its tick for the whole run;
# without this gate it could stamp "running" back over the terminal status a
# dying run leaves behind, recreating the stale index this exists to prevent.
_index_terminal = threading.Event()


def beat(what):
    """Mark progress. Called once per lead, with the lead it is about to do."""
    _beat["at"] = time.monotonic()
    _beat["what"] = what


def watchdog(write_index, no_wake):
    """Ring the doorbell when the run stops making progress.

    A crash exits, and the handler at the bottom of this file wakes on the way
    out. A hang does not exit. The process sits on a wedged socket or a retry
    that never returns, and from outside it looks exactly like a run being
    polite to Adzuna: alive, quiet, holding a connection. Nobody gets told
    anything, because nothing happened. That is the failure that costs a whole
    afternoon, and it is the one the exit handler cannot see.

    So progress gets timed instead of assumed. Every lead stamps `_beat`; this
    watches the stamp and, when it goes stale, fires the same wake a finished
    run fires. The wake carries no message and needs none. It is a doorbell.
    The index file is the letter: status `stalled` and the lead it wedged on.

    Fires once per stall, then stays quiet until the run actually moves again.
    A hung run does not need telling twice, and a doorbell rung every ten
    minutes is a doorbell nobody answers.

    Daemon thread, so it can never be the reason the run stays open.
    """
    # Derived rather than fixed at 30s so that lowering STALL_SECONDS actually
    # lowers the time to notice. A test that has to wait a full tick to observe
    # a two second threshold is measuring the tick, not the threshold.
    tick = max(1.0, min(30.0, STALL_SECONDS / 10))
    fired_at = None
    while True:
        time.sleep(tick)
        idle = time.monotonic() - _beat["at"]
        if idle < STALL_SECONDS:
            fired_at = None
            # Progress on a clock, not on milestones. The index used to be
            # rewritten every ten saves, so a stretch that skips and drops
            # everything wrote nothing for ten minutes and the only honest
            # answer to "where is it at" was "alive, no idea". Now the file is
            # never more than one tick stale.
            try:
                write_index("running")
            except Exception:
                pass
            continue
        if fired_at == _beat["at"]:
            continue
        fired_at = _beat["at"]
        print(f"\nSTALLED for {idle / 60:.0f}m on: {_beat['what']}", file=sys.stderr)
        try:
            write_index("stalled")
        except Exception as e:
            print(f"stall index write failed: {e}", file=sys.stderr)
        if not no_wake:
            wake_me()


# The stamp lock this process holds, released by main() on every exit path.
_STAMP_LOCK = None


def main():
    """Run the capture and always give the stamp back, however the run ends."""
    global _STAMP_LOCK
    try:
        return _main()
    finally:
        if _STAMP_LOCK is not None:
            _STAMP_LOCK.release()
            _STAMP_LOCK = None


def _main():
    global _STAMP_LOCK
    import sys as _sys, os as _os
    _lib = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "lib")
    if _lib not in _sys.path:
        _sys.path.insert(0, _lib)
    from kit_guard import require_skill
    try:
        require_skill("job-sourcing", step=2)
    except ImportError:
        pass  # script copied outside the kit; no receipt to check
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-daily", help="sweep stamp, e.g. 2026-08-14")
    ap.add_argument("--url", help="one posting")
    ap.add_argument("--url-id", default="",
                    help="lead id for --url; goes into the capture filename")
    ap.add_argument("--url-company", default="",
                    help="employer name for --url; goes into the capture filename")
    ap.add_argument("--url-title", default="",
                    help="role title for --url; goes into the capture filename")
    ap.add_argument("--url-location", default="",
                    help="location string for --url")
    ap.add_argument("--limit", type=int, default=0, help="stop after N fetches")
    ap.add_argument("--refresh", action="store_true",
                    help="re-fetch postings already captured")
    ap.add_argument("--capture-all", action="store_true",
                    help="capture every reachable JD; defer all fit/employer screening")
    ap.add_argument("--no-wake", action="store_true",
                    help="skip the completion wake (smoke tests, single URLs)")
    ap.add_argument("--detach", action="store_true",
                    help="relaunch in own session so chat teardown cannot kill it")
    ap.add_argument("--check-expired", metavar="FILE",
                    help="scan a captured posting file for expired-posting "
                         "language and past application-deadline dates; prints "
                         "the sentence found, or 'clean'")
    a = ap.parse_args()
    if a.check_expired:
        text = pathlib.Path(a.check_expired).read_text(encoding="utf-8")
        hit = expired_language(text) or past_deadline(text)
        print(hit if hit else "clean")
        return 0
    if not (a.url or a.from_daily):
        ap.error("need --from-daily or --url")

    POSTINGS.mkdir(parents=True, exist_ok=True)

    stamp = a.from_daily or "single"

    # The standard launch. A capture started as a child of a live agent turn
    # dies with that turn: three runs were SIGTERMed mid-flight on 2026-08-27
    # alone, each leaving a stale "running" index. `start_new_session` puts the
    # real run in its own process session, out of reach of the shell teardown,
    # and this parent exits immediately. Everything else about the run is
    # unchanged; hosts already fetch in parallel inside the one process.
    if a.detach:
        log = POSTINGS / f"capture-{stamp}.log"
        argv = [sys.executable, str(pathlib.Path(__file__).resolve())] + \
               [x for x in sys.argv[1:] if x != "--detach"]
        with open(log, "ab") as lf:
            p = subprocess.Popen(argv, cwd=str(KIT), stdout=lf, stderr=lf,
                                 start_new_session=True)
        print(f"detached pid {p.pid}\nindex {POSTINGS / f'capture-{stamp}.json'}"
              f"\nlog {log}")
        return 0

    # One writer per stamp. The index, the attempts journal rows and the
    # posting files this run writes all belong to the stamp, and a second
    # capture on the same stamp overwrote the first one's index and journal
    # on 2026-10-18 (topup104). Taken here, after the detach hop (the child
    # is the writer, not the parent that just exited) and before the index
    # exists, so a blocked run leaves no file behind. The sweep file is still
    # read under the stamp asked for; only what this run writes moves when
    # the lock cannot be taken at all and a fallback stamp is derived.
    lock_note = None
    try:
        _STAMP_LOCK, stamp, lock_note = stamp_guard(KIT, stamp, "job-capture.py")
    except StampLocked as held:
        print(str(held), file=sys.stderr)
        return EXIT_BLOCKED
    if lock_note:
        print(lock_note, file=sys.stderr)
    lock_report = ({"fallback": True, "requestedStamp": a.from_daily or "single",
                    "stamp": stamp, "note": lock_note} if lock_note else None)

    jobs = load_jobs(a)
    identity_index = capture_identity_index()
    identity_lock = threading.Lock()

    index = POSTINGS / f"capture-{stamp}.json"
    saved, unread, dropped, skipped = [], [], [], 0

    def write_index(status):
        """The index says whether the run finished, and is rewritten as it goes.

        Both halves matter. The 2026-08-14 run was killed at 40 of 253 and left
        an index from an earlier six-posting smoke test sitting on disk, which
        read exactly like a completed run of six. A file that cannot say
        "running" cannot be trusted to mean "done".
        """
        if status in ("running", "stalled") and _index_terminal.is_set():
            return
        if status in ("complete", "aborted"):
            _index_terminal.set()
        index.write_text(json.dumps(
            {"status": status, "stamp": stamp, "leads": len(jobs),
             "considered": len(saved) + len(unread) + len(dropped),
             "at": datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M %Z"),
             # What it was doing and how long ago. On a `stalled` index this is
             # the whole diagnosis; on a live one it is the difference between
             # slow and wedged, which is not visible any other way.
             "on": _beat["what"], "idleSeconds": round(time.monotonic() - _beat["at"]),
             **({"stampLock": lock_report} if lock_report else {}),
             "saved": saved, "unread": unread, "dropped": dropped}, indent=1))

    beat("loading")
    threading.Thread(target=watchdog, args=(write_index, a.no_wake),
                     daemon=True).start()
    write_index("running")

    def _close_index():
        # A run that dies without reaching "complete" must not leave the
        # index saying "running" forever. The 900 second timeout kill in
        # topup88 on 2026-10-16 left capture-2026-10-16-backlog.json in
        # exactly that state, and every later reader took a dead run for a
        # live one. SIGTERM and SIGHUP are converted to SystemExit by the
        # handler at the bottom of this file and crashes unwind the same
        # way, so an atexit hook sees every end except SIGKILL and power
        # loss, which no in-process code can report.
        if not _index_terminal.is_set():
            try:
                write_index("aborted")
            except Exception:
                pass

    atexit.register(_close_index)
    # Decide what actually needs the network before opening any connections.
    # Skipping is a filesystem check, and doing it up front means the worker
    # pool is sized against real work instead of against a list that is mostly
    # already on disk.
    todo = []
    for j in jobs:
        cached_path = POSTINGS / f"{slugify(j)}.md"
        if not cached_path.exists():
            cached_path = matching_capture(j, identity_index)
            if cached_path is not None and recorded_match(j, identity_index) is not None:
                # A recorded link (URL, source id, or a prior run's capture
                # record) found this file, but the file may not name this
                # lead's ids: capture records get overwritten and old
                # frontmatter names only the capturing id. Write the alias
                # onto the file so the link survives on the file itself.
                # A stem-only match is a guess about a repost and is used
                # for this run's skip, never written onto the file.
                try:
                    fields = capture_frontmatter(cached_path)
                    named = source_identity_keys(
                        fields.get("url"), fields.get("source_job_id"),
                        str(fields.get("aliases") or ""))
                    lead_ids = j.get("sourceIds") or []
                    if isinstance(lead_ids, str):
                        lead_ids = [lead_ids]
                    mine = source_identity_keys(j.get("id"), *lead_ids)
                    if mine - named:
                        note_alias(cached_path, j)
                        register_capture(cached_path, identity_index)
                except Exception as e:
                    print(f"  alias not recorded on {cached_path.name}: "
                          f"{type(e).__name__}: {e}", file=sys.stderr)
        if not a.refresh and cached_path is not None and cached_path.exists():
            try:
                saved.append(cached_posting_record(j, cached_path))
                skipped += 1
            except Exception as e:
                # A malformed cache entry is not evidence that the job is
                # unread. Re-fetch it through the normal bounded path.
                print(
                    f"cache invalid, refetching {j.get('url', '')}: "
                    f"{type(e).__name__}: {e}",
                    file=sys.stderr,
                )
                todo.append(j)
        else:
            todo.append(j)
    if a.limit:
        todo = todo[:a.limit]
    write_index("running")

    results_lock = threading.Lock()

    def handle(j):
        """One posting, start to finish, on a worker thread.

        Everything here is either thread-local or taken under a lock. The two
        shared things are the result lists and the file write, and the file
        write is safe on its own because `slugify` gives each requisition its
        own name: two workers cannot target the same path.
        """
        slug = slugify(j)
        # Only jdHtml is carried text. description_excerpt rides along on the
        # lead as evidence for the read and is never the JD.
        carried = j.get("jdHtml") or ""
        _reset_request_mark()
        try:
            text, origin = capture_text(j["url"], carried)
        except Exception as e:
            # Work owing, not a decision. Nothing has been ruled about this role.
            if _request_went_out():
                record_attempt(j, f"{type(e).__name__}: {e}")
            with results_lock:
                unread.append({**j, "jdHtml": "", "error": f"{type(e).__name__}: {e}"})
            return
        if _request_went_out():
            record_attempt(j, f"ok: {origin}")
        why = None if a.capture_all else blocked(
            j.get("company", ""), j.get("title", ""), text
        )
        if why:
            with results_lock:
                dropped.append({**j, "jdHtml": "", "why": why})
            return
        verdict = where(j.get("location", ""), text)
        digest = hashlib.sha256(text.encode()).hexdigest()
        target = POSTINGS / f"{slugify(j)}.md"
        with identity_lock:
            prior = identity_index["hash"].get(digest)
            if prior is not None and not (a.refresh and prior == target):
                row = cached_posting_record(j, prior)
                row["jd_origin"] = "cache:jd-hash"
                path = prior
                # Write the link on the file, not only in this run's index:
                # the next run must find this lead on disk without a fetch.
                try:
                    note_alias(prior, j)
                    register_capture(prior, identity_index)
                except Exception as e:
                    print(f"  alias not recorded on {prior.name}: {type(e).__name__}: {e}",
                          file=sys.stderr)
            else:
                path, digest = write_posting(j, text, verdict, origin)
                register_capture(path, identity_index)
        with results_lock:
            if prior is not None and not (a.refresh and prior == target):
                saved.append(row)
            else:
                saved.append({"slug": slug, "company": j.get("company", ""),
                              "id": j.get("id", ""),
                              "title": j.get("title", ""), "url": j.get("url", ""),
                              "source": j.get("source", ""),
                              "sourceIds": j.get("sourceIds") or [],
                              "location_verdict": verdict, "jd_sha256": digest,
                              "jd_chars": len(text), "jd_origin": origin,
                              "file": str(path)})

    # Size and describe the pool against the network work only. A posting that
    # arrived carrying its description resolves without a request, so counting
    # its host would size the pool, and the printed claim, against work that
    # does not exist.
    def needs_net(j):
        c = j.get("jdHtml") or ""
        return not (c and len(strip_html(c)) > 400)

    fetch_jobs = [j for j in todo if needs_net(j)]
    hosts = {urllib.parse.urlparse(j.get("url", "")).netloc.lower()
             for j in fetch_jobs}

    # Deal the work out round-robin across hosts before submitting any of it.
    # The sweep writes its report grouped by source, and a FIFO pool fed that
    # order puts every worker onto the first source's lock while the slowest
    # site sits idle: LinkedIn's 510 then Adzuna's 270, back to back, which is
    # the same sum-not-max disease the pool was built to cure. Interleaved,
    # Adzuna's 20 second metronome starts ticking at second zero and the whole
    # run hides inside it.
    by_host = {}
    for j in todo:
        by_host.setdefault(
            urllib.parse.urlparse(j.get("url", "")).netloc.lower(), []).append(j)
    todo = [j for round_ in itertools.zip_longest(*by_host.values())
            for j in round_ if j is not None]

    # One worker per fetching host, capped. A host is strictly serial by its
    # own lock, so a tenth worker on a nine host run has nothing to do but wait
    # for a lock that is already held. This makes no single site faster, and
    # was never going to: Adzuna is one request every 20 seconds whether it
    # runs alone or beside eight others. It removes the queueing between sites,
    # nothing more.
    workers = max(1, min(12, len(hosts)))
    print(f"{len(fetch_jobs)} to fetch across {len(hosts)} sites, {workers} at "
          f"a time ({len(todo) - len(fetch_jobs)} carried by the sweep, "
          f"{skipped} already on disk)")

    # No `with` block, on purpose. The context manager's exit refuses to return
    # until every queued task has run, so a SIGTERM at minute ten of an 865
    # lead run would sit draining several hundred fetches before the process
    # was allowed to die, and the wake would announce the kill an hour after
    # Measured before fixing: a 40 task pool killed mid-run
    # completed all 40. On any exit, cancel everything still queued; only
    # requests already on the wire get to finish.
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
    try:
        futures = {pool.submit(handle, j): j for j in todo}
        for fut in concurrent.futures.as_completed(futures):
            j = futures[fut]
            # The heartbeat is "some worker finished something", which is the
            # right meaning for a pool: the run is wedged only when every
            # worker is wedged. A per worker heartbeat would call a healthy run
            # stalled the moment one slow host held its lock.
            beat(f"{j.get('company', '?')} - {j.get('title', '?')} <{j.get('url', '')}>")
            try:
                fut.result()
            except Exception as e:
                with results_lock:
                    unread.append({**j, "jdHtml": "",
                                   "error": f"worker died: {type(e).__name__}: {e}"})
    except BaseException:
        pool.shutdown(wait=False, cancel_futures=True)
        # Terminal status now, on the way out, not at interpreter shutdown:
        # the atexit hook below is only a backstop, because the pool's own
        # exit handling joins any wedged worker first and a harder kill in
        # between would leave "running" behind.
        try:
            write_index("aborted")
        except Exception:
            pass
        raise
    pool.shutdown(wait=True)

    write_index("complete")

    print(f"{len(saved)} postings captured whole -> {POSTINGS}")
    print(f"{skipped} already captured, {len(dropped)} dropped on standing rules, "
          f"{len(unread)} unread")
    by_origin = {}
    for s in saved:
        by_origin[s["jd_origin"]] = by_origin.get(s["jd_origin"], 0) + 1
    if by_origin:
        print("  origin: " + ", ".join(f"{k} {v}" for k, v in sorted(by_origin.items())))
    for d in dropped:
        print(f"  dropped: {d.get('company','?')} - {d.get('title','?')}: {d['why']}")
    for u in unread[:15]:
        print(f"  UNREAD: {u.get('company','?')} - {u.get('title','?')}: {u['error']}")
    off = [s for s in saved if s["location_verdict"] == "elsewhere"]
    if off:
        print(f"  {len(off)} saved with an out-of-market location and no remote "
              f"line in the body. Read them, do not assume.")
    print("\nNothing here judged fit. That is the next step, and it is a read.")
    if lock_note:
        print(f"\n{lock_note}")
    # The last line of the run says it finished, in a shape that survives being
    # read out of a log tail. The run itself must be detached (`nohup ... &
    # disown`); a harness-tracked background job is torn down with the turn that
    # started it, which killed this rebuild three times on 2026-08-14. Detached
    # means nothing is watching, so the wake below is the only report there is.
    print(f"\nCAPTURE DONE stamp={stamp} saved={len(saved)} unread={len(unread)} "
          f"dropped={len(dropped)} skipped={skipped} index={index}")
    return 0


if __name__ == "__main__":
    # The wake lives out here, not at the end of main(), because the run that
    # most needs reporting is the one that fails. A wake fired on the last line
    # of the happy path only ever announces success: a crash halfway through 253
    # leads exits silently, and silence is indistinguishable from still working.
    #
    # It reads --no-wake off argv rather than the parsed args for the same
    # reason. Anything that depends on main() getting far enough to hand back a
    # value is unavailable in precisely the case this exists for.
    #
    # Ctrl-C is excluded: a run stopped by hand does not need to announce it.
    # Nothing here can cover `kill -9`, a power cut, or the Mac sleeping. A
    # process cannot report its own execution. That gap closes with a deadline
    # outside the process or not at all.
    # Being killed is a way to end, and until now it was the silent one. At
    # 12:57 on 2026-08-15 this run was torn down with the shell that launched
    # it, and said nothing: no traceback, no wake, an empty log and a stale
    # index still reading "running". That is the exact hole flagged twenty
    # minutes earlier, and it cost the whole run.
    #
    # Python does not unwind on a signal, it just stops, so the handler below
    # turns the two catchable ones into an ordinary exception. The `finally`
    # then does what it does for a crash: report and ring the doorbell.
    #
    # SIGTERM is a shell teardown or a plain `kill`. SIGHUP is the terminal
    # going away, which is the normal fate of a detached run whose parent dies.
    # SIGKILL stays uncoverable by design, along with a power cut and the Mac
    # sleeping. Nothing in the process survives those, and pretending otherwise
    # would be worse than the gap.
    def _stopped(signum, frame):
        raise SystemExit(f"killed by signal {signal.Signals(signum).name}")

    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, _stopped)

    code = 1
    try:
        code = main()
    except KeyboardInterrupt:
        raise
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 1
        if code:
            print(f"capture exited early: {e}", file=sys.stderr)
    except BaseException:
        traceback.print_exc()
    if code and "--no-wake" not in sys.argv:
        print(f"capture failed with code {code}; waking anyway", file=sys.stderr)
    if "--no-wake" not in sys.argv:
        wake_me()
    sys.exit(code)
