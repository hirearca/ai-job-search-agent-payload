#!/usr/bin/env python3
"""Daily job sweep for the AI Job Search Agent.

Active sources: LinkedIn and Adzuna only.
Other adapter implementations below are dormant and cannot be selected.

Adapter reference:

  linkedin   LinkedIn's guest job-search endpoint. The widest net for corporate
             roles and the only one that reliably carries mid-size employers.
             Unauthenticated, so it is rate-limited and will start returning
             short pages if hammered. Sleep between calls, do not parallelise.
             Needs no login and no API key.
  boards     Greenhouse / Lever / Ashby public job-board APIs for a named
             watchlist of employers. Catches a req the moment it is posted,
             before any aggregator indexes it, and returns the full JD text.
  remotive   Remotive's public API. Remote-first, tech-heavy.
  arbeitnow  Arbeitnow's public API. Broad, noisy, occasionally surfaces a role
             the others miss.
  adzuna     Adzuna's index for the buyer's country, queried through the
             buyer's own free API key with a deliberately bounded search
             budget. It is a discovery source, not a trusted JD source: a
             retained role still needs its employer posting landed and bound
             before fit or tailoring.

Everything already in the pipeline is filtered out, and so is everything with
a recorded decision on a previous sweep, so the report is only what is new.

  python3 scripts/job-sweep.py --source linkedin --source adzuna --days 1 --stamp 2026-09-30
  python3 scripts/job-sweep.py --source linkedin --days 3   # narrower window
  python3 scripts/job-sweep.py --no-seen                    # ignore the ledger, show everything
  python3 scripts/job-sweep.py --undecided                  # leads still awaiting a decision
  python3 scripts/job-sweep.py --decide <job-id> --as declined --why "reason"

The buyer config (job-search-kit/config.json) drives the search: universe_titles
become the keywords, requirements set the locations, country sets the Adzuna
index. The sweep reads them at startup; no code edits needed per buyer.

Written for the job-sourcing skill.
See skills/job-sourcing/SKILL.md.
"""
import argparse, contextlib, html, io, json, os, pathlib, re, ssl, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

KIT = pathlib.Path(os.environ.get("JOB_SEARCH_KIT", pathlib.Path(__file__).resolve().parents[1])).resolve()
# The lib dir travels with this script, not with the KIT override: JOB_SEARCH_KIT
# redirects data (config, sweeps, applications) while code always resolves here.
_LIB = pathlib.Path(__file__).resolve().parent / "lib"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))
from title_domain import (  # noqa: E402
    DOMAIN_IN,
    DOMAIN_OUT,
    classify_title_domain,
    classify_with_policy,
    title_is_discoverable_with_policy,
    title_matches_level,
)
from request_budget import (  # noqa: E402
    BudgetStateError, SourceRequestBudget,
)
from role_schema import (  # noqa: E402
    normalize_adzuna,
    normalize_linkedin,
)
from stamp_lock import (  # noqa: E402
    EXIT_BLOCKED, StampLocked, guard as stamp_guard,
)


def _buyer_config():
    """The buyer's config.json. Missing or broken file means defaults."""
    try:
        cfg = json.loads((KIT / "config.json").read_text())
    except (OSError, ValueError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


_BUYER = _buyer_config()
_TITLE_POLICY = _BUYER.get("title_policy")  # written by the strategy skill; None until then

OUTDIR = KIT / "sweeps"
SEEN = OUTDIR / ".seen-jobs.json"          # legacy flat id list, migrated into LEDGER
LEDGER = OUTDIR / "lead-ledger.json"
CURSORS = OUTDIR / "pagination-cursors.json"  # LinkedIn page-cap resume offsets
ATTEMPTS = OUTDIR / "capture-attempts.json"   # job-capture's per-lead attempt journal

# Why this file replaced the flat seen-list, 2026-08-12.
#
# The old rule was "an ID seen once is never shown again". It suppressed on
# exposure, not on decision, so a role surfaced on Tuesday and not acted on that
# same day was gone forever on Wednesday. Reconciling the sweeps against the CRM
# found 422 leads surfaced to the buyer, 37 of them in the pipeline, and 107 with a posted
# band at or above the floor that had no decision recorded anywhere and were
# already suppressed. That is not a filtering strategy, it is a leak with a
# nightly flush.
#
# The ledger suppresses on decision instead. States:
#
#   surfaced          shown to the buyer, nobody ruled on it. NOT terminal. It comes
#                     back every sweep, with an age, until somebody decides.
#   captured          a complete JD is available for the pre-judgment pipeline.
#   declined          a rule killed it, and the rule's own words are stored so
#                     the kill can be argued with later.
#   in-crm            an opportunity record already covers it.
#   applied           an application went out.
#   expired           the posting is gone.
#   decided           a verdict was recorded for this role in a ranked-list
#                     file (score + verdict). The ranked list is the decision
#                     record; the ledger only notes that a decision exists.
#                     Decided roles are suppressed from future sweeps. Re-open
#                     one explicitly with --decide <id> --as surfaced --why ... .
#   legacy-suppressed the 8,971 IDs inherited from the flat file. No decision was
#                     ever recorded for any of them. Suppressed so the next sweep
#                     is usable, and quarantined rather than relabelled, because
#                     writing "declined" over an unknown would be inventing the
#                     record this whole change exists to stop inventing.
#
WRITABLE_TERMINAL = {"captured", "declined", "in-crm", "applied", "expired",
                     "decided", "legacy-suppressed"}
RETIRED_WAITING_STATES = {"shortlisted", "held_unread", "held_unsourced", "held_verify", "deferred"}
# Existing sourcing-only attention rows stay suppressed for compatibility, but
# no current command may create another retired waiting state.
TERMINAL = WRITABLE_TERMINAL | RETIRED_WAITING_STATES

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}
CTX = ssl.create_default_context()

# ---------------------------------------------------------------- search space

# Neutral fallback used only when the buyer has not run the strategy step
# yet. It must not assume any profession: a non-finance buyer who skipped
# strategy must not get a finance search. The strategy skill writes
# universe_titles for the real scan; this list is the pre-strategy net.
SHARED_SEARCH_TERMS = (
    "operations manager", "project manager", "program manager",
    "business analyst", "data analyst", "product manager",
    "customer success manager", "account manager", "sales manager",
    "marketing manager", "software engineer", "systems analyst",
    "human resources manager", "office manager", "supply chain analyst",
)
# Country table: Adzuna country code -> (display name, Adzuna domain suffix).
_COUNTRIES = {
    "ca": ("Canada", "ca"), "us": ("United States", "com"),
    "uk": ("United Kingdom", "co.uk"), "gb": ("United Kingdom", "co.uk"),
    "au": ("Australia", "com.au"), "ie": ("Ireland", "ie"),
    "de": ("Germany", "de"), "fr": ("France", "fr"),
    "nl": ("Netherlands", "nl"), "in": ("India", "co.in"),
    "sg": ("Singapore", "sg"), "ae": ("United Arab Emirates", "ae"),
    "ch": ("Switzerland", "ch"), "es": ("Spain", "es"),
    "it": ("Italy", "it"), "br": ("Brazil", "com.br"),
    "mx": ("Mexico", "mx"), "za": ("South Africa", "co.za"),
    "nz": ("New Zealand", "co.nz"),
}
_COUNTRY_CODE = str(_BUYER.get("country") or "ca").strip().lower()
_COUNTRY_NAME, _ADZUNA_DOMAIN = _COUNTRIES.get(
    _COUNTRY_CODE, (_COUNTRY_CODE.upper(), "com"))

# Keep these adapter names mutable for existing callers and tests.
# The strategy skill writes universe_titles to config.json; those become the
# keywords. The built-in list is only the fallback before strategy runs.
_UNIVERSE = [t for t in (_BUYER.get("universe_titles") or [])
             if isinstance(t, str) and t.strip()]
KEYWORDS = _UNIVERSE or list(SHARED_SEARCH_TERMS)

# Buyer cities from requirements, else the whole country as the net. The bare
# country catches remote reqs that never name a city.
_REQ = _BUYER.get("requirements") or {}
_CITIES = [c.strip() for c in (_REQ.get("cities") or _REQ.get("locations") or [])
           if isinstance(c, str) and c.strip()]


def _parse_pay_floor(text):
    """Extract a numeric floor from buyer free text like "CA$130,000 base".

    Returns the number, or None when the text carries no number (e.g.
    "negotiable"). The buyer states the floor in their own currency, which
    is also the currency Adzuna reports for their country, so the numbers
    are directly comparable.
    """
    if not text:
        return None
    m = re.search(r"([\d][\d,]*(?:\.\d+)?)\s*([kK])?", str(text).replace(" ", ""))
    if not m:
        return None
    try:
        value = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    if m.group(2):
        value *= 1000
    return value


# Decline feedback loop: declines.json is buyer data, appended by the agent
# when the buyer declines a role with a reason. keep() drops repeat
# patterns: an employer declined 2+ times, or a listing title matching 3+
# declined title keywords. Missing file means no filtering.
# Contract: [{"employer": str, "title_keywords": [str], "reason": str,
#             "date": "YYYY-MM-DD"}]
def _load_declines():
    try:
        data = json.loads((KIT / "declines.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


_DECLINES = _load_declines()


def record_decline(employer, title_keywords, reason):
    """Append one buyer decline to declines.json. The agent calls this when
    the buyer declines a role, so the next sweep learns from it."""
    entry = {"employer": employer or "",
             "title_keywords": [k for k in (title_keywords or []) if str(k).strip()],
             "reason": reason or "",
             "date": datetime.now(timezone.utc).date().isoformat()}
    declines = _load_declines()
    declines.append(entry)
    (KIT / "declines.json").write_text(json.dumps(declines, indent=2),
                                       encoding="utf-8")
    return entry
LOCATIONS = ([f"{c}, {_COUNTRY_NAME}" for c in _CITIES] + [_COUNTRY_NAME]
             if _CITIES else [_COUNTRY_NAME])

# Adapters share the approved search vocabulary while retaining their existing
# independently patchable names.
ADZUNA_QUERIES = list(KEYWORDS)
ADZUNA_LOCATIONS = (_CITIES + [_COUNTRY_NAME]) if _CITIES else [_COUNTRY_NAME]
ADZUNA_RESULTS_PER_QUERY = 50
SOURCE_MAX_PAGES = 10
SOURCE_MAX_CALLS = {"linkedin": 200, "adzuna": 100}
SOURCE_WALL_SECONDS = 650
REQUEST_BUDGET = None


def _request_budget():
    global REQUEST_BUDGET
    if REQUEST_BUDGET is None:
        REQUEST_BUDGET = SourceRequestBudget()
    return REQUEST_BUDGET


def _source_cooldown(source, error=None):
    """The source said stop: write its cooldown through the budget layer's one rule.

    The length is decided in request_budget.throttle, the same call the
    capture makes, so the two processes never disagree about how long "slow
    down" lasts. For LinkedIn that is 900 seconds on a first 429 or 403 and
    double on each consecutive one; for Adzuna it is the fixed 900 seconds it
    always was. Retry-After wins when longer.
    """
    try:
        _request_budget().throttle(source, error)
    except Exception as exc:
        print(f"  {source}: failed to persist cooldown ({type(exc).__name__})", file=sys.stderr)


def _source_recovered(source):
    """A real page came back: clear the strike ladder for this source."""
    try:
        _request_budget().clear_strikes(source)
    except Exception as exc:
        print(f"  {source}: failed to clear strikes ({type(exc).__name__})", file=sys.stderr)


def _source_request(source, url, run_counts):
    limits = ({60: 25, 86400: 250, 7 * 86400: 1000, 31 * 86400: 2500}
              if source == "adzuna" else {})
    _request_budget().reserve(source, min_interval=(5 if source == "linkedin" else 3),
                              limits=limits, max_per_run=SOURCE_MAX_CALLS[source],
                              run_counts=run_counts)
    return get(url, tries=1)

# Employers worth checking directly rather than waiting for an index. Add to this
# whenever a sweep turns up an employer whose careers page is worth watching.
# (ats, board-slug) -- slug is what appears in the public job-board URL.
# Every entry here was probed and returned jobs on 2026-08-01. That matters
# because a wrong slug fails as a 404, the old code swallowed the status, and
# the sweep printed "HTTPError" and carried on. Eight of the original eighteen
# had been dead for an unknown length of time, so the boards lane was returning
# nothing while looking like it ran. Slugs rot when a company changes ATS, so
# this list needs the health check below, not just care when it is edited.
#
# Wealthsimple, Float, Hopper and BenchSci were all recovered by finding their
# new ATS. Clay, Shopify, Clio and Ada have left the three public APIs entirely
# and cannot be reached for free; they are listed in UNREACHABLE so nobody
# spends another evening rediscovering that.
WATCHLIST = [
    ("ashby", "cohere"), ("ashby", "zapier"), ("ashby", "ramp"),
    ("ashby", "vanta"), ("ashby", "linear"),
    ("greenhouse", "instacart"), ("greenhouse", "faire"),
    ("greenhouse", "kensingtontours"),
    ("lever", "pointclickcare"), ("lever", "wattpad"),
    # Recovered on 2026-08-01: these moved ATS, they did not stop hiring.
    ("ashby", "wealthsimple"), ("ashby", "float"), ("ashby", "hopper"),
    ("lever", "benchsci"),
    # Added 2026-08-01. Canadian and Toronto-heavy employers that hire senior
    # finance, which is what the lane is for: seeing a req the hour it posts
    # rather than whenever an aggregator gets round to indexing it.
    ("ashby", "koho"), ("ashby", "neofinancial"), ("ashby", "dapper"),
    ("ashby", "1password"), ("ashby", "jobber"), ("ashby", "thinkific"),
    ("ashby", "clearco"), ("ashby", "loopio"), ("ashby", "relay"),
    ("ashby", "venn"), ("ashby", "lightspeed"), ("ashby", "sanctuary"),
    ("ashby", "trulioo"),
    ("greenhouse", "sumup"), ("greenhouse", "topsort"), ("greenhouse", "tulip"),
    ("greenhouse", "pagerduty"), ("greenhouse", "mejuri"),
    ("greenhouse", "geotab"), ("greenhouse", "hootsuite"),
    ("greenhouse", "later"),
    ("lever", "knix"), ("lever", "pigment"),
]

# Checked 2026-08-01 across all three APIs and every plausible slug. These are
# not free to reach any more. Do not re-probe them without a new idea.
UNREACHABLE = ["clay", "shopify", "clio", "ada"]

# ------------------------------------------------------------------- filtering

# This established positive vocabulary remains only as the fallback for titles
# Domain filtering lives in scripts/lib/title_domain.py and follows the
# buyer's title policy from config.json. This sweep intentionally keeps
# no function keywords of its own: a universal kit must not carry
# finance-specific matching anywhere outside the buyer's own policy.
# Location strings that mean the buyer cannot hold the job: they name a
# country other than the buyer's. ALLOW is checked before REJECT on purpose,
# so the buyer's own country always wins when both match.
_WORLD_PLACES = (
    "united states|usa\\b|u\\.s\\.|remote, us\\b|us remote|"
    "new york|san francisco|seattle|austin|boston|chicago|denver|atlanta|"
    "los angeles|texas|california|canada|toronto|vancouver|montreal|calgary|"
    "ottawa|ontario|united kingdom|\\buk\\b|london|dublin|ireland|germany|berlin|"
    "france|paris|netherlands|amsterdam|spain|madrid|italy|milan|"
    "switzerland|zurich|singapore|india|bengaluru|bangalore|mumbai|delhi|"
    "australia|sydney|melbourne|mexico|brazil|sao paulo|japan|tokyo|"
    "uae|dubai|south africa|new zealand|auckland"
)
REJECT_LOCATION = re.compile(r"\b(" + _WORLD_PLACES + r")\b", re.I)
_ALLOW_WORDS = [re.escape(w) for w in
                {_COUNTRY_NAME.lower()} | {c.lower() for c in _CITIES} | {"remote"}]
ALLOW_LOCATION = re.compile(r"\b(" + "|".join(_ALLOW_WORDS) + r")\b", re.I)

# Truly-remote roles outside the buyer's country that the buyer may still
# hold. REJECT_LOCATION above is a blunt instrument for this: it drops
# anything naming another country, which is right for an onsite seat abroad
# and wrong for a remote role open to the buyer's region.
#
# The distinction is hiring eligibility, not company address, so it can only be
# read off a board that publishes eligibility as a field. Himalayas has
# locationRestrictions and Jobicy has jobGeo; both are used below and neither
# needs to be guessed at. A role whose eligibility names the buyer's country,
# the buyer's region, or no restriction at all is one the buyer can hold.
# A role restricted to a single
# other country is not, whatever its title says.
#
# Caveat worth stating rather than hiding: eligible does not mean payable. A US
# company hiring a Canadian does it through an EOR, a contractor agreement, or
# a Canadian entity, and which one it is decides tax, benefits and whether the
# quoted band is USD. That is a question for the read and for the employer, not
# something a sweep can settle, so these arrive flagged rather than ranked.
REMOTE_OPEN = re.compile(
    r"\b(canada|worldwide|anywhere|global|americas|north america|"
    r"emea/americas|any location|no restriction)\b", re.I)
REMOTE_CLOSED = re.compile(
    r"authoriz\w* to work in the (united states|us|uk)|"
    r"\bus[- ]only\b|\bmust reside in the (united states|us)\b|"
    r"\bw2\b|green card|\bopt\b|\bh1b\b", re.I)

# Employers that must never reach a shortlist, whatever the role or the band.
# The buyer lists them in config.json under "banned_employers" (former
# employers, conflicts, anywhere they refuse to apply). The ban lives in the
# filter rather than in the skill notes because a note only works if it is
# read, and the sweep is meant to be runnable unattended.
_BANNED = [b for b in (_BUYER.get("banned_employers") or [])
           if isinstance(b, str) and b.strip()]
# Word boundaries on the whole alternation: a bare substring match false-positives
# on innocent names ("TD" inside "Ltd", "EY" inside "Sobeys"). Short aliases
# like "EY" only match as standalone tokens, never inside longer words.
BANNED_EMPLOYER = (re.compile(r"\b(?:" + "|".join(re.escape(b) for b in _BANNED) + r")\b", re.I)
                   if _BANNED else re.compile(r"(?!)"))


def title_is_discoverable(title, policy=_TITLE_POLICY):
    """Apply the buyer's title policy, then preserve known generic titles.

    With a buyer policy (written by the strategy skill from universe_titles),
    the policy decides: excluded professions drop, target levels pass, and
    REVIEW titles carrying a level word enter sourcing for evidence review.
    Without a policy yet, falls back to the built-in default.
    """
    return title_is_discoverable_with_policy(title, policy)


def get(url, headers=None, tries=3):
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={**UA, **(headers or {})})
            return urllib.request.urlopen(req, timeout=30, context=CTX).read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code in (429, 503) and n < tries - 1:
                time.sleep(4 * (n + 1)); continue
            raise
        except Exception:
            if n < tries - 1:
                time.sleep(2); continue
            raise


def keep(job):
    """Title and location gate. Returns (verdict, reason).

    verdict is "keep", "drop" or "check". "check" means the location string does
    not say Canada and does not say anywhere else either, which is common on
    company job boards that print only a team name. Those are surfaced
    separately rather than silently kept or silently dropped, because a silent
    keep wastes a tailoring cycle and a silent drop loses a real role."""
    t, loc = job["title"], job.get("location") or ""
    if BANNED_EMPLOYER.search(job.get("company") or ""):
        return "drop", "banned employer"
    # Pay floor: the buyer's stated minimum, in their own currency. A listed
    # maximum below the floor is a hard no. Unknown pay is never dropped
    # here; the JD reading pass finds the pay later.
    floor = _parse_pay_floor(str(_REQ.get("pay_floor") or ""))
    if floor is not None:
        try:
            high = float(job.get("salary_max"))
        except (TypeError, ValueError):
            high = None
        if high is not None and high < floor:
            return "drop", "below-pay-floor"
    # Decline feedback loop: patterns from the buyer's own declines.
    if _DECLINES:
        company = (job.get("company") or "").strip().lower()
        if company and sum(1 for d in _DECLINES
                           if str(d.get("employer") or "").strip().lower() == company) >= 2:
            return "drop", "declined-employer-pattern"
        title_lc = t.lower()
        for d in _DECLINES:
            kws = [str(k).strip().lower() for k in (d.get("title_keywords") or [])
                   if str(k).strip()]
            if sum(1 for k in kws if k in title_lc) >= 3:
                return "drop", "declined-title-pattern"
    if classify_with_policy(t, _TITLE_POLICY) == DOMAIN_OUT:
        return "drop", "title: excluded profession"
    if not title_is_discoverable(t):
        return "drop", "title: not at a target level in the buyer's field"
    # A remote lane that published its hiring eligibility has already answered
    # the only question this gate asks, and it answered it better than a string
    # match on a city name can. Checked before ALLOW/REJECT so a role open to
    # the Americas is not killed by the word "United States" sitting in it.
    if job.get("remoteIntl"):
        return "keep", ""
    # Restored 2026-08-12 after a full-sweep probe. Adding the remoteIntl branch
    # above displaced this test, and without it no domestic role could ever
    # return "keep": every home-country role fell through to "check" and landed
    # in verifyLocation, which the daily reader did not read. ALLOW stays ahead
    # of REJECT on purpose; some sources build their location strings around
    # that order.
    if ALLOW_LOCATION.search(loc):
        return "keep", ""
    if REJECT_LOCATION.search(loc):
        return "drop", f"location {loc!r}: outside {_COUNTRY_NAME} work authorization"
    return "check", f"location {loc!r}: not stated as {_COUNTRY_NAME}, verify before tailoring"


# --------------------------------------------------------------------- sources

CARD = re.compile(r"<li\b[^>]*>.*?</li>", re.S)

def _linkedin_anchor(card, class_name):
    """Return the matching anchor's href and visible text, regardless of attr order."""
    for match in re.finditer(r"(<a\b[^>]*>)(.*?)</a\s*>", card, re.S | re.I):
        opening, body = match.groups()
        attrs = {
            name.lower(): html.unescape(value)
            for name, _, value in re.findall(r"([\w:-]+)\s*=\s*(['\"])(.*?)\2", opening)
        }
        if class_name not in attrs.get("class", "").split():
            continue
        text = re.sub(r"<[^>]+>", " ", body)
        return attrs.get("href", "").strip(), re.sub(r"\s+", " ", html.unescape(text)).strip()
    return "", ""


def _validate_source_days(days):
    """Require the bounded integer lookback accepted by every active source."""
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 366:
        raise ValueError("source lookback must be an integer from 1 to 366")
    return days


def _cursor_key(kw, locn):
    return f"{kw} // {locn}"


def _load_cursors():
    """Capped LinkedIn query offsets from the previous pass. Missing or
    broken file means every query starts at the first page."""
    try:
        data = json.loads(CURSORS.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _persist_linkedin_cursors(cursors, states):
    """Write back resume offsets: a query that hit the page cap keeps its
    cursor at the offset where this pass stopped; a query that was checked
    and finished without capping has its cursor cleared; a query that was
    attempted but interrupted (HTTP 429, HTTP failure, or exception mid-pass)
    keeps its cursor at the furthest offset reached this pass, so the next
    pass resumes there instead of re-paging from offset 0. A query that was
    never attempted this pass (early exit on a rate limit, HTTP failure, or
    budget cap) keeps whatever cursor it had: deleting it would lose the
    resume point for pages already fetched."""
    for s in states:
        if not s.get("attempted"):
            continue
        key = _cursor_key(s["kw"], s["loc"])
        if s.get("capped"):
            if cursors.get(key, {}).get("offset") != s["offset"]:
                cursors[key] = {"offset": s["offset"],
                                "updated": datetime.now().strftime("%Y-%m-%d")}
        elif s.get("done"):
            # Checked and finished without capping: no resume point needed.
            cursors.pop(key, None)
        else:
            # Attempted but interrupted mid-pass: keep the furthest offset
            # reached, so the next pass resumes here instead of re-paging
            # every page from offset 0.
            if cursors.get(key, {}).get("offset") != s["offset"]:
                cursors[key] = {"offset": s["offset"],
                                "updated": datetime.now().strftime("%Y-%m-%d")}
    OUTDIR.mkdir(parents=True, exist_ok=True)
    CURSORS.write_text(json.dumps(cursors, indent=1, sort_keys=True))


def src_linkedin(days):
    """LinkedIn guest search, breadth-first across query/location pages."""
    days = _validate_source_days(days)
    seen_ids, out = set(), []
    cursors = _load_cursors()
    run_counts = {"linkedin": 0}
    started = time.monotonic()
    states = []
    for kw in KEYWORDS:
        for locn in LOCATIONS:
            offset = cursors.get(_cursor_key(kw, locn), {}).get("offset") or 0
            try:
                offset = int(offset)
            except (TypeError, ValueError):
                offset = 0
            if offset < 0:
                offset = 0
            states.append({"kw": kw, "loc": locn, "offset": offset, "pages": 0,
                           "ids": set(), "done": False, "capped": False,
                           "attempted": False, "resumed": offset > 0})
    f_tpr = f"r{days * 86400}"
    try:
        while any(not s["done"] for s in states):
            for state in states:
                if state["done"]:
                    continue
                if state.pop("resumed", False):
                    print(f"  linkedin {state['kw']!r}/{state['loc']}: "
                          f"resuming from saved cursor at offset {state['offset']}",
                          file=sys.stderr)
                if run_counts["linkedin"] >= SOURCE_MAX_CALLS["linkedin"] or (time.monotonic() - started) > SOURCE_WALL_SECONDS:
                    print("  linkedin: partial, request/time cap reached; remaining queries not checked", file=sys.stderr)
                    return out
                kw, locn, start = state["kw"], state["loc"], state["offset"]
                if state["pages"] >= SOURCE_MAX_PAGES:
                    print(f"  linkedin {kw!r}/{locn}: partial, page cap reached; remaining pages not checked", file=sys.stderr)
                    state["done"] = True
                    state["capped"] = True
                    continue
                # A request is about to go out for this query: its cursor is
                # now owned by this pass. Queries that never reach this point
                # (early exit above) keep their saved cursor untouched.
                state["attempted"] = True
                q = urllib.parse.urlencode({"keywords": kw, "location": locn,
                                            "f_TPR": f_tpr, "start": start})
                url = ("https://www.linkedin.com/jobs-guest/jobs/api/"
                       "seeMoreJobPostings/search?" + q)
                try:
                    page = _source_request("linkedin", url, run_counts)
                except BudgetStateError as e:
                    print(f"  linkedin: partial, remaining queries not checked; budget exhausted ({e})", file=sys.stderr)
                    return out
                except urllib.error.HTTPError as e:
                    if e.code >= 400:
                        _source_cooldown("linkedin", e)
                        print(f"  linkedin: failed HTTP {e.code}; remaining queries not checked", file=sys.stderr)
                        return out
                    print(f"  linkedin {kw!r}/{locn} start={start}: HTTP {e.code}", file=sys.stderr)
                    return out
                except Exception as e:
                    print(f"  linkedin {kw!r}/{locn} start={start}: failed {type(e).__name__}", file=sys.stderr)
                    return out
                cards = CARD.findall(page)
                if not cards:
                    challenge = re.search(r"captcha|challenge|verify you are human|access denied", page, re.I)
                    if challenge:
                        _source_cooldown("linkedin")
                        print(f"  linkedin {kw!r}/{locn}: failed challenge page; remaining queries not checked", file=sys.stderr)
                        return out
                    state["done"] = True
                    continue
                # Cards came back, so LinkedIn is talking to us again: the
                # strike ladder in the shared journal starts over. A challenge
                # page never reaches this line.
                _source_recovered("linkedin")
                state["pages"] += 1
                page_ids = set()
                for c in cards:
                    m = re.search(r'data-entity-urn="urn:li:jobPosting:(\d+)"', c)
                    if not m or m.group(1) in state["ids"]:
                        continue
                    jid = m.group(1)
                    state["ids"].add(jid); page_ids.add(jid)
                    def grab(pat):
                        mm = re.search(pat, c, re.S)
                        return html.unescape(mm.group(1)).strip() if mm else ""
                    title = grab(r'base-search-card__title">\s*(.*?)\s*</h3>')
                    _, comp = _linkedin_anchor(c, "base-search-card__subtitle")
                    if not comp:
                        subtitle = re.search(
                            r'<h4\b[^>]*class=[\'"][^\'"]*\bbase-search-card__subtitle\b[^\'"]*[\'"][^>]*>(.*?)</h4\s*>',
                            c, re.S | re.I,
                        )
                        if subtitle:
                            comp = re.sub(r"\s+", " ", html.unescape(
                                re.sub(r"<[^>]+>", " ", subtitle.group(1))
                            )).strip()
                    loc = grab(r'job-search-card__location">\s*(.*?)\s*</span>')
                    posted = grab(r'<time[^>]*datetime="([^"]+)"')
                    link, _ = _linkedin_anchor(c, "base-card__full-link")
                    link = link or f"https://www.linkedin.com/jobs/view/{jid}"
                    if not title or jid in seen_ids:
                        continue
                    seen_ids.add(jid)
                    lead = dict(source="linkedin", id="li-" + jid, title=title,
                                company=comp, location=loc, posted=posted,
                                url=link, query=f"{kw} / {locn}")
                    # Canonical role, schema_version 1: every source normalizes
                    # into references/role-schema.json at the boundary. The lead's
                    # own fields stay exactly as they were; the role rides along.
                    lead["role"] = normalize_linkedin(lead)
                    out.append(lead)
                if not page_ids:
                    state["done"] = True
                elif len(cards) < 10:
                    state["done"] = True
                else:
                    state["offset"] += len(cards)
                print(f"  linkedin {kw!r}/{locn}: page {state['pages']}, "
                      f"{len(page_ids)} new this page, {len(out)} total",
                  file=sys.stderr, flush=True)
    finally:
        # Cursors persist on every exit path, including request/time caps
        # and HTTP failures, so the next pass resumes where this one stopped.
        _persist_linkedin_cursors(cursors, states)
    return out


def _adzuna_credentials():
    """Return the buyer's Adzuna credentials without ever printing them.

    Stored by the installer in job-search-kit/secrets.json (owner-only
    permissions). Falls back to config.json for kits set up before the
    secrets file existed. A missing or malformed credential must leave
    the daily sweep usable, not fail the other sources.
    """
    try:
        from kit_secrets import get_adzuna
        found = get_adzuna(str(KIT))
        if found:
            return found
    except Exception:
        pass
    adzuna = _BUYER.get("adzuna") or {}
    app_id = str(adzuna.get("app_id") or _BUYER.get("adzuna_app_id") or "").strip()
    app_key = str(adzuna.get("app_key") or _BUYER.get("adzuna_app_key") or "").strip()
    return (app_id, app_key) if app_id and app_key else None


def _adzuna_salary(job):
    """Preserve Adzuna's displayed salary as source evidence, not a claim."""

    _CUR = {"ca": "CAD", "us": "USD", "uk": "GBP", "gb": "GBP", "au": "AUD",
            "ie": "EUR", "de": "EUR", "fr": "EUR", "nl": "EUR", "es": "EUR",
            "it": "EUR", "in": "INR", "sg": "SGD", "ae": "AED", "ch": "CHF",
            "br": "BRL", "mx": "MXN", "za": "ZAR", "nz": "NZD"}.get(_COUNTRY_CODE, "")
    cur = f"{_CUR} " if _CUR else ""
    low, high = job.get("salary_min"), job.get("salary_max")
    if isinstance(low, (int, float)) and isinstance(high, (int, float)):
        return f"{cur}{low:,.0f}–{high:,.0f} (Adzuna indexed)"
    if isinstance(low, (int, float)):
        return f"{cur}{low:,.0f}+ (Adzuna indexed)"
    if isinstance(high, (int, float)):
        return f"Up to {cur}{high:,.0f} (Adzuna indexed)"
    return ""


def src_adzuna(days):
    """Bounded Adzuna discovery run using the buyer's own API key.

    We deliberately retain the aggregator URL and its excerpt as discovery
    evidence only.  P8 must still fetch and bind the employer's actual posting
    before the role can enter fit, tailoring, or the buyer's approval queue.
    """

    days = _validate_source_days(days)
    credentials = _adzuna_credentials()
    if credentials is None:
        print("  adzuna: not checked; no configured credential; source skipped", file=sys.stderr)
        return []
    app_id, app_key = credentials
    out, seen_ids = [], set()
    run_counts = {"adzuna": 0}
    started = time.monotonic()
    states = [{"query": query, "where": where, "page": 1, "pages": 0, "ids": set(), "done": False}
              for query in ADZUNA_QUERIES for where in ADZUNA_LOCATIONS]
    while any(not s["done"] for s in states):
        for state in states:
            if state["done"]:
                continue
            if run_counts["adzuna"] >= SOURCE_MAX_CALLS["adzuna"] or (time.monotonic() - started) > SOURCE_WALL_SECONDS:
                print("  adzuna: partial, request/time cap reached; remaining queries not checked", file=sys.stderr)
                return out
            query, where, page_no = state["query"], state["where"], state["page"]
            if state["pages"] >= SOURCE_MAX_PAGES:
                print(f"  adzuna {query!r}/{where}: partial, page cap reached; remaining pages not checked", file=sys.stderr)
                state["done"] = True; continue
            params = urllib.parse.urlencode({
                "app_id": app_id,
                "app_key": app_key,
                "what": query,
                "where": where,
                "max_days_old": days,
                "results_per_page": ADZUNA_RESULTS_PER_QUERY,
                "content-type": "application/json",
            })
            url = (f"https://api.adzuna.com/v1/api/jobs/{_COUNTRY_CODE}"
                   f"/search/{page_no}?{params}")
            try:
                data = json.loads(_source_request("adzuna", url, run_counts))
            except BudgetStateError as exc:
                print(f"  adzuna: partial, remaining queries not checked; budget exhausted ({exc})", file=sys.stderr)
                return out
            except urllib.error.HTTPError as exc:
                _source_cooldown("adzuna", exc)
                print(f"  adzuna: failed HTTP {exc.code}; remaining queries not checked", file=sys.stderr)
                return out
            except Exception as exc:
                print(f"  adzuna {query!r}/{where}: failed {type(exc).__name__}", file=sys.stderr)
                return out
            if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                print("  adzuna: failed malformed response; remaining queries not checked", file=sys.stderr)
                return out
            results = data["results"]
            state["pages"] += 1
            page_ids = set()
            for job in results:
                if not isinstance(job, dict):
                    print("  adzuna: failed malformed result; remaining queries not checked", file=sys.stderr)
                    return out
                job_id = str(job.get("id") or "").strip()
                title = str(job.get("title") or "").strip()
                company = str((job.get("company") or {}).get("display_name") or "").strip()
                if not job_id or not title or job_id in state["ids"]:
                    continue
                state["ids"].add(job_id); page_ids.add(job_id)
                if job_id in seen_ids:
                    continue
                seen_ids.add(job_id)
                location = str((job.get("location") or {}).get("display_name") or "").strip()
                if location and _COUNTRY_NAME.casefold() not in location.casefold():
                    location += f", {_COUNTRY_NAME}"
                lead = dict(
                    source="adzuna",
                    id="adzuna-" + job_id,
                    title=html.unescape(title),
                    company=html.unescape(company),
                    location=html.unescape(location),
                    posted=str(job.get("created") or "")[:10],
                    salary=_adzuna_salary(job),
                    url=str(job.get("redirect_url") or "").strip(),
                    source_url=f"https://www.adzuna.{_ADZUNA_DOMAIN}/details/{job_id}",
                    description_excerpt=html.unescape(str(job.get("description") or "")).strip(),
                    query=f"adzuna {query} / {where}",
                )
                # Canonical role, schema_version 1: the adapter takes the raw
                # Adzuna dict (salary_min/max are direct, not parsed). The
                # lead's own fields stay exactly as they were.
                lead["role"] = normalize_adzuna(
                    job, country_code=_COUNTRY_CODE,
                    query=f"adzuna {query} / {where}")
                out.append(lead)
            count = data.get("count")
            if not results or not page_ids or (isinstance(count, int) and page_no * ADZUNA_RESULTS_PER_QUERY >= count) or len(results) < ADZUNA_RESULTS_PER_QUERY:
                state["done"] = True
            else:
                state["page"] += 1
            print(f"  adzuna {query!r}/{where}: page {state['pages']}, "
                  f"{len(page_ids)} new this page, {len(out)} total",
                  file=sys.stderr, flush=True)
    return out


BOARD_API = {
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{s}?includeCompensation=true",
    # content=true costs nothing extra in requests and returns the whole JD
    # inline. Without it the description has to be fetched per posting later,
    # which is exactly the fetch that gets blocked.
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{s}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{s}?mode=json",
}

def src_boards(days):
    out = []
    dead = []
    for ats, slug in WATCHLIST:
        try:
            data = json.loads(get(BOARD_API[ats].format(s=slug)))
        except urllib.error.HTTPError as e:
            # 404 means the slug is wrong or the company left this ATS, which
            # is a silent loss of a whole employer rather than a transient
            # failure. Say the status code, and say it again at the end, so it
            # cannot be read as noise.
            dead.append(f"{ats}/{slug} (HTTP {e.code})")
            print(f"  board {ats}/{slug}: HTTP {e.code}", file=sys.stderr)
            continue
        except Exception as e:
            dead.append(f"{ats}/{slug} ({type(e).__name__})")
            print(f"  board {ats}/{slug}: {type(e).__name__}", file=sys.stderr)
            continue
        rows = data.get("jobs", data) if isinstance(data, dict) else data
        for j in rows or []:
            if ats == "ashby":
                title, loc = j.get("title", ""), j.get("location", "")
                url, jid = j.get("jobUrl", ""), j.get("id", "")
                jd = j.get("descriptionHtml") or ""
                posted = str(j.get("publishedAt") or "")
            elif ats == "greenhouse":
                title = j.get("title", "")
                loc = (j.get("location") or {}).get("name", "")
                url, jid = j.get("absolute_url", ""), str(j.get("id", ""))
                jd = j.get("content") or ""
                posted = ""
            else:
                title = j.get("text", "")
                loc = (j.get("categories") or {}).get("location", "") or ""
                url, jid = j.get("hostedUrl", ""), j.get("id", "")
                # Lever splits one posting across four fields. `description` is
                # the intro only; the requirements live in `lists` and the legal
                # and benefits text in `additional`. Taking `description` alone
                # loses precisely the half a tailoring cycle needs.
                jd = "".join([j.get("description") or ""]
                             + [f"<h3>{b.get('text','')}</h3>{b.get('content','')}"
                                for b in (j.get("lists") or [])]
                             + [j.get("additional") or ""])
                created = j.get("createdAt")
                try:
                    posted = datetime.fromtimestamp(float(created) / 1000, timezone.utc).isoformat()
                except (TypeError, ValueError, OSError, OverflowError):
                    posted = ""
            out.append(dict(source=f"{ats}:{slug}", id=f"{ats}-{jid}", title=title,
                            company=slug, location=loc, posted=posted, url=url,
                            query=f"watchlist {ats}/{slug}", jdHtml=jd))
        time.sleep(0.4)
    if dead:
        print(f"\n  !! {len(dead)} of {len(WATCHLIST)} watchlist boards are dead. "
              f"Those employers were NOT checked:\n     " + "\n     ".join(dead),
              file=sys.stderr)
    return out


def src_remotive(days):
    out = []
    # The buyer can pin a Remotive category in config.json under
    # sources.remotive_category. When absent or empty, the API is called
    # with no category: every remote job, not just one profession's.
    category = str((_BUYER.get("sources") or {}).get("remotive_category") or "").strip()
    if category:
        url = ("https://remotive.com/api/remote-jobs?category="
               + urllib.parse.quote(category) + "&limit=200")
        label = "remotive " + category
    else:
        url = "https://remotive.com/api/remote-jobs?limit=200"
        label = "remotive all"
    try:
        data = json.loads(get(url))
    except Exception as e:
        print(f"  remotive: {type(e).__name__}", file=sys.stderr)
        return out
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    for j in data.get("jobs", []):
        try:
            when = datetime.fromisoformat(j["publication_date"]).replace(tzinfo=timezone.utc)
            if when < cutoff:
                continue
        except Exception:
            pass
        out.append(dict(source="remotive", id="rm-" + str(j.get("id")),
                        title=j.get("title", ""), company=j.get("company_name", ""),
                        location=j.get("candidate_required_location", ""),
                        posted=j.get("publication_date", "")[:10],
                        url=j.get("url", ""), query=label))
    return out


def src_arbeitnow(days):
    out = []
    try:
        data = json.loads(get("https://www.arbeitnow.com/api/job-board-api"))
    except Exception as e:
        print(f"  arbeitnow: {type(e).__name__}", file=sys.stderr)
        return out
    for j in data.get("data", []):
        out.append(dict(source="arbeitnow", id="ab-" + str(j.get("slug")),
                        title=j.get("title", ""), company=j.get("company_name", ""),
                        location=j.get("location", ""), posted="",
                        url=j.get("url", ""), query="arbeitnow"))
    return out


# Government of Canada Job Bank. Free, no key, no bot wall, and the only lane
# here that prints a salary on the search card itself, which matters because a
# CAD 140,000 floor is the gate every other lane makes us open the posting to
# test. Ontario only: the constraint is Toronto hybrid or remote, and Job Bank
# has no reliable remote flag, so a national pull would be mostly noise.
# The card markup is the same one source_jobbank.py reads for the lead engine.
JOBBANK = "https://www.jobbank.gc.ca"
JOBBANK_TERMS = ["finance manager", "financial controller", "director of finance",
                 "senior financial analyst", "manager financial planning",
                 "commercial finance manager", "finance business partner",
                 "financial planning and analysis", "finance transformation",
                 "revenue growth management", "pricing manager",
                 "vice president finance"]
JOBBANK_PAGES = 2


def _jb_clean(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()


def src_jobbank(days):
    out = []
    for term in JOBBANK_TERMS:
        for page in range(1, JOBBANK_PAGES + 1):
            q = urllib.parse.urlencode({"searchstring": term, "sort": "M",
                                        "fprov": "ON", "page": page})
            try:
                html = get(f"{JOBBANK}/jobsearch/jobsearch?{q}")
            except Exception as e:
                print(f"  jobbank {term!r} p{page}: {type(e).__name__}", file=sys.stderr)
                break
            blocks = re.findall(r"(<article[^>]*id=\"article-\d+\".*?</article>)", html, re.S)
            if not blocks:
                break
            for b in blocks:
                jid = re.search(r"id=\"article-(\d+)\"", b)
                title = re.search(r"<span class=\"noctitle\">(.*?)</span>", b, re.S)
                if not (jid and title):
                    continue
                biz = re.search(r"<li class=\"business\">(.*?)</li>", b, re.S)
                loc = re.search(r"<li class=\"location\">(.*?)</li>", b, re.S)
                when = re.search(r"<li class=\"date\">(.*?)</li>", b, re.S)
                pay = re.search(r"<li class=\"salary\">(.*?)</li>", b, re.S)
                posted = ""
                if when:
                    try:
                        posted = datetime.strptime(
                            _jb_clean(when.group(1)), "%B %d, %Y").strftime("%Y-%m-%d")
                    except ValueError:
                        posted = ""
                out.append(dict(
                    source="jobbank", id="jb-" + jid.group(1),
                    title=_jb_clean(title.group(1)),
                    company=_jb_clean(biz.group(1)) if biz else "",
                    # The card prints "Location Nepean (ON)". Job Bank is
                    # Canada-only, so append the country the gate looks for.
                    location=re.sub(r"^Location\s*", "",
                                    _jb_clean(loc.group(1)) if loc else "") + ", Canada",
                    posted=posted,
                    salary=re.sub(r"^Salary\s*", "",
                                  _jb_clean(pay.group(1))) if pay else "",
                    url=f"{JOBBANK}/jobsearch/jobposting/{jid.group(1)}",
                    query=f"jobbank {term}"))
            time.sleep(0.6)
    if days:
        cut = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
        out = [j for j in out if not j["posted"] or j["posted"] >= cut]
    return out


# We Work Remotely. A distinct
# remote-first lane. Two facts shape the implementation. The category RSS
# feeds sit behind a Cloudflare challenge (403), but the category HTML pages
# are server-rendered and open, so this parses cards out of the HTML. And the
# "Anywhere in the World" badge cannot be trusted: cards whose own HQ line
# says "Remote - US" carry the badge anyway, so eligibility is decided from
# the HQ string first and the badge is only believed when the HQ string says
# nothing more specific than "remote". US-hinted cards are normalized to
# "United States" so REJECT_LOCATION kills them instead of the bare word
# "remote" in the HQ string sneaking them past ALLOW_LOCATION.
WWR = "https://weworkremotely.com"
WWR_CATEGORIES = ["remote-management-and-finance-jobs"]
WWR_CARD = re.compile(r'<li class="[^"]*new-listing-container[^"]*">(.*?)</li>', re.S)
WWR_AGE = re.compile(r"(\d+)\s*(h|d|mo)\b")
WWR_US_HINT = re.compile(r"\b(us|usa|u\.s\.?|united states|america)\b", re.I)
WWR_CANADA = re.compile(r"\b(canada|ontario|toronto|ottawa|montr\w*|vancouver|"
                        r"calgary|waterloo|mississauga)\b", re.I)
# Case-sensitive on purpose: "ON" and "BC" as province abbreviations are
# uppercase; lowercasing would make every English "on" a match.
WWR_PROVINCE = re.compile(r"\b(BC|ON|AB|QC|NS|NB|MB|SK)\b")
WWR_BARE_REMOTE = re.compile(r"^(remote|virtual|worldwide|anywhere|global)[\s.!-]*$", re.I)


def src_wwr(days):
    out = []
    for cat in WWR_CATEGORIES:
        try:
            page = get(f"{WWR}/categories/{cat}")
        except Exception as e:
            print(f"  wwr {cat}: {type(e).__name__}", file=sys.stderr)
            continue
        for c in WWR_CARD.findall(page):
            link = re.search(r'href="(/remote-jobs/[^"]+)"', c)
            title = re.search(r'new-listing__header__title__text">([^<]+)<', c)
            if not (link and title):
                continue  # promoted ad cards carry no /remote-jobs/ link
            comp = re.search(r'new-listing__company-name">\s*([^<]+?)\s*<', c)
            hq = re.search(r'new-listing__company-headquarters[^>]*>\s*([^<]+?)\s*<', c)
            age = re.search(r'icons__date">\s*([^<]+?)\s*<', c)
            badges = [html.unescape(b).strip() for b in
                      re.findall(r'categories__category[^>]*>\s*([^<]+?)\s*</p>', c)]
            hq_s = html.unescape(hq.group(1)).strip(" -") if hq else ""
            posted = ""
            if age:
                m = WWR_AGE.search(age.group(1))
                if m:
                    n, unit = int(m.group(1)), m.group(2)
                    age_days = {"h": n / 24, "d": n, "mo": n * 30}[unit]
                    if days and age_days > days:
                        continue
                    posted = (datetime.now(timezone.utc)
                              - timedelta(days=age_days)).strftime("%Y-%m-%d")
            anywhere = any("anywhere in the world" in b.lower() for b in badges)
            if WWR_CANADA.search(hq_s) or WWR_PROVINCE.search(hq_s):
                loc = hq_s + ", Canada"
            elif WWR_US_HINT.search(hq_s):
                # Exactly "United States", nothing else: keep() tests
                # ALLOW_LOCATION before REJECT_LOCATION, so echoing an HQ
                # string that contains the word "remote" would keep a US-only
                # role. That is how Amwell's "Remote - US" slipped the first
                # test run.
                loc = "United States"
            elif anywhere and (not hq_s or WWR_BARE_REMOTE.match(hq_s)):
                loc = "Remote (anywhere in the world)"
            else:
                # Foreign HQ or no signal. Strip the word "remote" for the
                # same ALLOW-before-REJECT reason, then let REJECT_LOCATION
                # kill the countries it knows; the rest lands in the
                # verify-location lane instead of being trusted.
                loc = re.sub(r"\bremote\b", "", hq_s, flags=re.I).strip(" ,.-")
            slug = link.group(1).rsplit("/", 1)[-1]
            out.append(dict(
                source="wwr", id="wwr-" + slug,
                title=html.unescape(title.group(1)).strip(),
                company=html.unescape(comp.group(1)).strip() if comp else "",
                location=loc, posted=posted,
                salary=next((b for b in badges if "$" in b), ""),
                url=WWR + link.group(1), query=f"wwr {cat}"))
        time.sleep(0.6)
    return out


def _intl_eligibility(raw_scope):
    """(is_open_to_a_canadian, scope_text) from a board's own eligibility field.

    Empty means the board published no restriction, which on a remote board is
    an open role rather than an unknown one, so it is kept and labelled.
    """
    scope = ", ".join(raw_scope) if isinstance(raw_scope, list) else (raw_scope or "")
    scope = re.sub(r"\s+", " ", scope).strip()
    if not scope:
        return True, "no stated restriction"
    if REMOTE_CLOSED.search(scope):
        return False, scope
    return bool(REMOTE_OPEN.search(scope)), scope


def src_himalayas(days):
    """Remote roles carrying an explicit locationRestrictions field.

    Added 2026-08-12. The corpus is about 99,000 jobs and the API caps a page at
    20 with no text search, so this walks the newest pages rather than trying to
    read the whole index. Newest-first is the right end for a daily sweep: the
    question is what appeared since yesterday.
    """
    # 100 pages is 2,000 jobs, which reaches about two days back on measurement
    # (2026-08-12: offset 600 was yesterday, offset 2000 was two days ago).
    # Comfortably more than one daily cycle, at roughly fifty seconds.
    out, pages = [], 100
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    for page in range(pages):
        try:
            data = json.loads(get(f"https://himalayas.app/jobs/api?limit=20&offset={page*20}"))
        except Exception as e:
            print(f"  himalayas page {page}: {type(e).__name__}", file=sys.stderr)
            break
        jobs = data.get("jobs") or []
        if not jobs:
            break
        for j in jobs:
            title = j.get("title") or ""
            if not title_is_discoverable(title):
                continue
            open_to_ca, scope = _intl_eligibility(j.get("locationRestrictions"))
            if not open_to_ca:
                continue
            posted = ""
            try:
                published = datetime.fromtimestamp(j.get("pubDate", 0), timezone.utc)
                if published < cutoff:
                    continue
                posted = published.isoformat()
            except (TypeError, ValueError, OSError, OverflowError):
                pass
            try:
                posted = (datetime.fromtimestamp(j.get("pubDate"), timezone.utc).date().isoformat()
                          if isinstance(j.get("pubDate"), (int, float)) else "")
            except (TypeError, ValueError, OSError, OverflowError):
                posted = ""
            out.append(dict(
                source="himalayas", id="hi-" + str(j.get("guid")),
                title=title, company=j.get("companyName", ""),
                location=f"Remote ({scope})",
                posted=posted,
                url=j.get("applicationLink") or "",
                query="himalayas remote", remoteIntl=True, remoteScope=scope,
                # Carried, not re-fetched. himalayas.app serves this API freely
                # and 403s every posting page, so on 2026-08-14 the lane found
                # seven real roles and lost all seven at the capture step. The
                # description was in this response the whole time.
                jdHtml=j.get("description") or ""))
        time.sleep(0.5)
    return out


def src_jobicy(days):
    """Remote roles carrying an explicit jobGeo field.

    jobGeo is clean enough to trust: it prints "Canada", "Canada, USA",
    "Anywhere", "USA", "Europe". Pulled by geo rather than by keyword so the
    Canada-eligible slice arrives whole.
    """
    out = []
    # geo takes only real place values; "anywhere" and "worldwide" 400. The
    # roles open to anywhere arrive through the tag and industry pulls and are
    # kept by their jobGeo, so nothing is lost by not asking for them by name.
    for q in ("geo=canada", "tag=finance", "industry=business", "industry=management"):
        try:
            data = json.loads(get(f"https://jobicy.com/api/v2/remote-jobs?count=50&{q}"))
        except Exception as e:
            print(f"  jobicy {q}: {type(e).__name__}", file=sys.stderr)
            continue
        for j in data.get("jobs", []):
            title = j.get("jobTitle") or ""
            if not title_is_discoverable(title):
                continue
            open_to_ca, scope = _intl_eligibility(j.get("jobGeo"))
            if not open_to_ca:
                continue
            out.append(dict(
                source="jobicy", id="jy-" + str(j.get("id")),
                title=title, company=j.get("companyName", ""),
                location=f"Remote ({scope})", posted=(j.get("pubDate") or "")[:10],
                url=j.get("url") or "", query=f"jobicy {q}",
                remoteIntl=True, remoteScope=scope))
        time.sleep(0.5)
    return out


SOURCES = {"linkedin": src_linkedin, "adzuna": src_adzuna, "boards": src_boards, "jobbank": src_jobbank,
           "remotive": src_remotive, "arbeitnow": src_arbeitnow, "wwr": src_wwr,
           "himalayas": src_himalayas, "jobicy": src_jobicy}
# Keep the complete adapter registry for watchlist and future company tracking,
# while limiting the active market sweep to the two authorized sources.
ACTIVE_SOURCES = ("linkedin", "adzuna")


# ----------------------------------------------------------------------- main

def known_companies():
    """Employers already in the pipeline, with the roles held for each.

    Returns {normalised company: [set-of-title-words, ...]}. The titles matter:
    suppressing on the company alone treats an employer as a single slot, so a
    second requisition anywhere in the same company would be dropped before
    anyone saw it. A large employer posts many seats and the good one is rarely
    the first one logged.

    Reads the kit's applications/ folder: every JSON file up to two levels
    deep contributes its company and title/role.
    """
    out = {}
    apps = KIT / "applications"
    if not apps.is_dir():
        return {}
    paths = list(apps.glob("*.json")) + list(apps.glob("*/*.json"))
    for path in paths:
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        records = data if isinstance(data, list) else [data]
        for a in records:
            if not isinstance(a, dict):
                continue
            c = re.sub(r"[^a-z]", "",
                       str(a.get("company") or a.get("employer") or "").lower())
            if c:
                out.setdefault(c, []).append(
                    title_words(str(a.get("role") or a.get("title") or "")))
    return out


def title_words(s):
    return {w for w in re.findall(r"[a-z]+", (s or "").lower()) if len(w) > 2}


def already_have_this_seat(company, title, known):
    """True only when the same employer AND recognisably the same role is held.

    Same employer with a different role is not a duplicate, it is a lead. It
    gets surfaced, tagged, and left for a person to rule on.
    """
    norm = re.sub(r"[^a-z]", "", (company or "").lower())
    # Substring both ways: "kensingtontours" must match "Kensington Tours
    # (Range Group)". Guard on length so a 3-letter name cannot match half
    # the pipeline.
    hits = [roles for k, roles in known.items()
            if norm and k and len(norm) > 3 and len(k) > 3 and (norm in k or k in norm)]
    if not hits:
        return False, False
    tw = title_words(title)
    for roles in hits:
        for rw in roles:
            if tw and rw and len(tw & rw) / max(1, len(tw | rw)) >= 0.4:
                return True, True
    return True, False        # employer known, this seat is not


def load_ledger():
    """The lead ledger, migrating the flat seen-list on first run."""
    if LEDGER.exists():
        try:
            return json.loads(LEDGER.read_text())
        except ValueError:
            pass
    ledger = {}
    if SEEN.exists():
        try:
            for jid in json.loads(SEEN.read_text()):
                ledger[jid] = {"state": "legacy-suppressed",
                               "why": "inherited from .seen-jobs.json; no decision was ever recorded",
                               "at": "2026-08-12"}
        except ValueError:
            pass
    return ledger


def load_capture_attempts():
    """job-capture's attempt journal: {lead id: {attempts, lastAttempt, lastOutcome}}.

    Written by job-capture for every lead a real request went out for (a
    page, an HTTP error, a dead socket). A lead parked on the shared LinkedIn
    cooldown is not in it: no request was made, nothing was learned. Missing
    or broken means no attempts recorded, never a stop.
    """
    try:
        data = json.loads(ATTEMPTS.read_text())
    except (OSError, ValueError):
        return {}
    leads = data.get("leads") if isinstance(data, dict) else None
    return {k: v for k, v in leads.items() if isinstance(v, dict)} if isinstance(leads, dict) else {}


def backlog_order_key(first, jid, attempts):
    """Unattempted leads first (oldest first among themselves), then attempted
    leads by last attempt, oldest attempt first.

    Oldest-first alone made one lead the probe forever: on 2026-10-17 the
    lead at index 0 drew LinkedIn's 429 on four consecutive passes, re-armed
    the escalating cooldown each time, and parked 40+ leads behind it; three
    of those passes saved nothing. A lead that has been tried rotates behind
    every lead that has not, so no single lead can be the probe twice in a
    row while others wait.
    """
    a = attempts.get(jid) or {}
    try:
        n = int(a.get("attempts") or 0)
    except (TypeError, ValueError):
        n = 0
    if n <= 0:
        return (0, "", first, jid)
    return (1, str(a.get("lastAttempt") or ""), first, jid)


# Fields a sweep lead carries that the ledger does not keep. The backlog
# builder recovers them from the sweep reports on disk, so a backlog capture
# knows what the fresh capture knew: a jdHtml the source handed over is
# written without a request, and the Adzuna redirect URL and excerpt travel
# with the lead (the excerpt is evidence for the read, never the JD).
CARRIED_LEAD_FIELDS = ("jdHtml", "description_excerpt", "source_url", "role", "posted", "salary")


def _report_leads(path, cache):
    if path not in cache:
        try:
            d = json.loads(path.read_text())
        except (OSError, ValueError):
            d = None
        cache[path] = ([j for j in (d.get("jobs") or []) + (d.get("verifyLocation") or [])
                        if isinstance(j, dict)] if isinstance(d, dict) else [])
    return cache[path]


def recover_sweep_fields(rows):
    """{lead id: carried fields} for the undecided rows, from sweep reports on disk.

    The ledger row's `at` is the stamp of the report that last surfaced the
    lead, so that file is read first with no scan. Leads not found there
    (rows written before the stamp convention, or whose report is gone) are
    looked for across every report, newest first, with backlog files last
    since they are copies. A lead found nowhere just carries what the ledger
    has, exactly as before.
    """
    want = {jid: v for _, jid, v in rows}
    found, cache = {}, {}

    def take(jid, j):
        fields = {k: j[k] for k in CARRIED_LEAD_FIELDS if j.get(k)}
        if fields:
            found[jid] = fields

    for jid, v in want.items():
        path = OUTDIR / f"sweep-{v.get('at')}.json"
        if v.get("at") and path.is_file():
            for j in _report_leads(path, cache):
                if j.get("id") == jid:
                    take(jid, j)
                    break
    missing = set(want) - set(found)
    if not missing:
        return found
    newest = lambda p: p.stat().st_mtime
    reports = sorted((p for p in OUTDIR.glob("sweep-*.json")
                      if not p.name.endswith("-backlog.json")), key=newest, reverse=True)
    backlogs = sorted(OUTDIR.glob("sweep-*-backlog.json"), key=newest, reverse=True)
    for path in reports + backlogs:
        for j in _report_leads(path, cache):
            jid = j.get("id")
            if jid in missing:
                take(jid, j)
                if jid in found:
                    missing.discard(jid)
        if not missing:
            break
    return found


# Lanes that passed keep() on published hiring eligibility (remoteIntl), which
# the ledger does not keep. Their location string is never re-judged by name.
REMOTE_LANE_SOURCES = {"himalayas", "jobicy", "remotive", "wwr", "arbeitnow"}


def metadata_gate(jid, entry):
    """Pre-capture gate on the sweep's own metadata: the drop reason, or None.

    Runs the pack's one title/employer/location gate, keep(), on the title,
    company and location the ledger holds for an undecided lead, before any
    fetch is spent on it. A lead the gate rules out (an excluded profession,
    a banned employer, a decline pattern, a location naming another country)
    is decided in the ledger with that reason and never fetched. The gate
    changes between passes (Step 0 tightens the title pre-filter, an employer
    veto lands), and the backlog was still spending its scarcest resource,
    the first LinkedIn fetch after a cooldown, on leads the current gate
    would drop on sight.

    Never on ambiguity: a blank title has nothing to judge and keep()'s own
    "check" verdict (a location that names nowhere) means fetch it. The pay
    floor cannot fire here because the ledger keeps no salary, which is
    honest: unknown pay is never a drop.
    """
    title = str(entry.get("title") or "").strip()
    if not title:
        return None
    job = {"id": jid, "title": title, "company": entry.get("company") or "",
           "location": str(entry.get("location") or ""),
           "remoteIntl": str(entry.get("source") or "").split(":")[0] in REMOTE_LANE_SOURCES}
    verdict, why = keep(job)
    return why if verdict == "drop" else None


def save_ledger(ledger):
    # Per-call unique tmp name. Two writers (e.g. parallel --decide runs)
    # must never share one tmp file: the first replace() would steal the
    # other's file and the loser would crash with FileNotFoundError
    # (dogfood 2026-10-09 topup36). os.replace on the same directory is
    # atomic, so concurrent writers serialize safely.
    tmp = LEDGER.with_name(f"{LEDGER.name}.{os.getpid()}.{time.time_ns()}.tmp")
    tmp.write_text(json.dumps(ledger, indent=1, sort_keys=True))
    tmp.replace(LEDGER)


def record(ledger, job, state, why, stamp):
    """Write a lead's state, keeping the day it was first surfaced.

    A terminal state never gets downgraded back to `surfaced` by a later sweep
    re-collecting the same posting, or the decision would be silently undone.
    """
    if state in RETIRED_WAITING_STATES:
        raise ValueError(f"retired waiting state is not writable: {state}")
    prior = ledger.get(job["id"], {})
    if prior.get("state") in TERMINAL and state == "surfaced":
        return
    ledger[job["id"]] = {
        "state": state,
        "why": why,
        "at": stamp,
        "firstSurfaced": prior.get("firstSurfaced", stamp),
        "timesSurfaced": prior.get("timesSurfaced", 0) + (1 if state == "surfaced" else 0),
        "company": job.get("company"),
        "title": job.get("title"),
        "location": job.get("location"),
        "url": job.get("url"),
        "source": job.get("source"),
        "sourceIds": sorted(set(job.get("sourceIds") or [job.get("id")]) - {None}),
    }


def _url_key(value):
    """Stable posting URL without discovery-source tracking noise."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return raw.lower().rstrip("/")
    ignored = {
        "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
        "trackingid", "ref", "refid", "source", "trk",
    }
    query = urllib.parse.urlencode(
        sorted((k, v) for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
               if k.lower() not in ignored)
    )
    return urllib.parse.urlunsplit((
        parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), query, "",
    ))


def _identity_keys(job):
    keys = []
    if job.get("id"):
        source = str(job.get("source") or "unknown").lower()
        keys.append(("source-id", source, str(job["id"]).lower()))
    if url := _url_key(job.get("url")):
        keys.append(("url", url))
    # Company/title/location is only a review hint. Two requisitions can share
    # all three fields, so merging them here would silently delete a real seat.
    # Automatic identity is restricted to a source-scoped ID or canonical URL.
    return keys


def _job_quality(job):
    source = str(job.get("source") or "")
    direct = int(source.startswith(("ashby:", "greenhouse:", "lever:")))
    return (
        len(str(job.get("jdHtml") or job.get("description_excerpt") or "")),
        direct,
        int(bool(job.get("url"))),
        len(json.dumps(job, sort_keys=True, default=str)),
    )


def dedupe_exact_seats(raw):
    """Collapse exact source-ID or canonical-URL mirrors, preserving provenance.

    The winner is the richest row, normally the employer-board row carrying
    the full JD. This function never merges on company/title/location alone.
    """
    groups = {}
    key_to_group = {}
    next_group = 0
    duplicate_rows = []
    for original in raw:
        job = dict(original)
        keys = _identity_keys(job)
        hits = {key_to_group[key] for key in keys if key in key_to_group}
        if not hits:
            group_id = next_group
            next_group += 1
            job["sourceIds"] = sorted({str(job.get("id") or "") } - {""})
            job["provenance"] = [{
                "source": job.get("source"), "id": job.get("id"), "url": job.get("url"),
            }]
            groups[group_id] = job
        else:
            group_id = min(hits)
            merged = groups[group_id]
            # A bridging row can connect groups through different exact keys.
            for other_id in sorted(hits - {group_id}):
                other = groups.pop(other_id)
                merged["sourceIds"] = sorted(set(merged.get("sourceIds", [])) |
                                             set(other.get("sourceIds", [])))
                merged["provenance"] = list(merged.get("provenance", [])) + \
                    list(other.get("provenance", []))
                # A bridged row's canonical role survives when the survivor
                # has none of its own.
                if "role" not in merged and isinstance(other.get("role"), dict):
                    merged["role"] = other["role"]
                for key, value in list(key_to_group.items()):
                    if value == other_id:
                        key_to_group[key] = group_id
            duplicate_rows.append({
                "kept": merged.get("id"), "dropped": job.get("id"),
                "company": job.get("company"), "title": job.get("title"),
            })
            if _job_quality(job) > _job_quality(merged):
                source_ids = sorted(set(merged.get("sourceIds", [])) |
                                    {str(job.get("id") or "")} - {""})
                provenance = list(merged.get("provenance", [])) + [{
                    "source": job.get("source"), "id": job.get("id"), "url": job.get("url"),
                }]
                job["sourceIds"], job["provenance"] = source_ids, provenance
                groups[group_id] = merged = job
            else:
                merged["sourceIds"] = sorted(set(merged.get("sourceIds", [])) |
                                             {str(job.get("id") or "")} - {""})
                merged.setdefault("provenance", []).append({
                    "source": job.get("source"), "id": job.get("id"), "url": job.get("url"),
                })
                if "role" not in merged and isinstance(job.get("role"), dict):
                    merged["role"] = job["role"]
        for key in _identity_keys(groups[group_id]):
            key_to_group[key] = group_id
        for key in keys:
            key_to_group[key] = group_id
    return list(groups.values()), duplicate_rows


def _ledger_identity_index(ledger):
    index = {}
    for lead_id, row in ledger.items():
        if not isinstance(row, dict):
            continue
        probe = dict(row, id=lead_id)
        for key in _identity_keys(probe):
            # A prior terminal decision wins when old duplicate rows disagree.
            prior_id = index.get(key)
            prior = ledger.get(prior_id, {}) if prior_id else {}
            if not prior_id or (row.get("state") in TERMINAL and prior.get("state") not in TERMINAL):
                index[key] = lead_id
    return index


def _reuse_ledger_id(job, ledger_index):
    candidates = [ledger_index[key] for key in _identity_keys(job) if key in ledger_index]
    for origin in job.get("provenance") or []:
        key = (
            "source-id",
            str(origin.get("source") or "unknown").lower(),
            str(origin.get("id") or "").lower(),
        )
        if key in ledger_index:
            candidates.append(ledger_index[key])
    return candidates[0] if candidates else job.get("id")


def _build_parser():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", action="append", choices=list(SOURCES))
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--posted-within-days", type=int, default=None,
                    help="strictly retain rows posted within this local-date window")
    ap.add_argument("--no-seen", action="store_true")
    ap.add_argument("--decide", metavar="JOB_ID",
                    help="record a decision on one lead and exit, no sweep")
    ap.add_argument("--as", dest="state", choices=sorted(WRITABLE_TERMINAL | {"surfaced"}),
                    help="the state to record with --decide")
    ap.add_argument("--why", default="", help="the reason to store with --decide")
    ap.add_argument("--undecided", action="store_true",
                    help="list leads surfaced with no decision (never-captured first, then by "
                         "last capture attempt), write them as a backlog file, and exit")
    ap.add_argument("--stamp", default=None, help="YYYY-MM-DD for the report filename")
    ap.add_argument("--shadow-output", default=None,
                    help="explicit lossless shadow JSON path; opt-in only")
    ap.add_argument("--source-days-json", default=None,
                    help="JSON file mapping each source to its own lookback days")
    return ap


def filter_posted_within_days(rows, days, *, now=None):
    """Apply the global posting-date gate before dedupe and ledger mutation."""
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 90:
        raise ValueError("posted-within-days must be an integer from 1 to 90")
    zone = ZoneInfo("America/New_York")
    end_date = (now or datetime.now(timezone.utc)).astimezone(zone).date()
    start_date = end_date - timedelta(days=days)
    kept, excluded = [], {"missing": 0, "unparseable": 0, "older": 0, "future": 0}
    for row in rows:
        value = str(row.get("posted") or "").strip() if isinstance(row, dict) else ""
        if not value:
            excluded["missing"] += 1
            continue
        try:
            text = value.replace("Z", "+00:00")
            parsed = datetime.fromisoformat(text)
            if parsed.tzinfo is not None:
                posted_date = parsed.astimezone(zone).date()
            else:
                posted_date = parsed.date()
        except (TypeError, ValueError):
            excluded["unparseable"] += 1
            continue
        if posted_date < start_date:
            excluded["older"] += 1
        elif posted_date > end_date:
            excluded["future"] += 1
        else:
            kept.append(row)
    return kept, {
        "enabled": True, "days": days, "timezone": "America/New_York",
        "start_date": start_date.isoformat(), "end_date": end_date.isoformat(),
        "input_rows": len(rows), "kept_rows": len(kept), "excluded": excluded,
    }


def _parse_args(argv=None):
    return _build_parser().parse_args(argv)


# The stamp lock this process holds, released by main() on every exit path.
_STAMP_LOCK = None


def main():
    """Run the sweep and always give the stamp back, however the run ends."""
    global _STAMP_LOCK
    try:
        return _main()
    finally:
        if _STAMP_LOCK is not None:
            _STAMP_LOCK.release()
            _STAMP_LOCK = None


def _main():
    global _STAMP_LOCK
    try:
        from kit_guard import require_skill
        require_skill("job-sourcing", step=1)
    except ImportError:
        pass  # script copied outside the kit; no receipt to check
    a = _parse_args()
    if a.days < 1 or a.days > 366:
        raise SystemExit("--days must be an integer from 1 to 366")
    if _BUYER.get("paused"):
        # Buyer pause switch: sweeps stop; approvals and interviews continue.
        print(json.dumps({"paused": True, "sweeps": 0, "note": "search paused by buyer"}))
        return
    if a.posted_within_days is not None and not 1 <= a.posted_within_days <= 90:
        raise SystemExit("--posted-within-days must be an integer from 1 to 90")
    requested_sources = tuple(a.source or ACTIVE_SOURCES)
    disabled_sources = set(requested_sources) - set(ACTIVE_SOURCES)
    if disabled_sources:
        raise SystemExit(
            f"disabled source(s): {', '.join(sorted(disabled_sources))}; "
            f"active sources are {', '.join(ACTIVE_SOURCES)}"
        )

    # One writer per stamp. The stamp names every shared file this run
    # writes (report, backlog file, ledger rows), and two runs on one stamp
    # overwrote each other's work on 2026-10-18 (topup104: two surfaced leads
    # lost). The lock is taken here, before anything under sweeps/ is read
    # or created, so a blocked run leaves nothing behind. --decide takes it
    # only when a --stamp is given; a bare decide keeps its own atomic write.
    stamp = a.stamp or "undated"
    lock_note = None
    if a.stamp or not a.decide:
        try:
            _STAMP_LOCK, stamp, lock_note = stamp_guard(KIT, stamp, "job-sweep.py")
        except StampLocked as held:
            print(str(held), file=sys.stderr)
            raise SystemExit(EXIT_BLOCKED)
        if lock_note:
            # The lock could not be taken at all, so this run writes under a
            # stamp of its own rather than sharing one blind. Said twice: on
            # stderr now, and in the report file below.
            print(lock_note, file=sys.stderr)
    lock_report = ({"fallback": True, "requestedStamp": a.stamp or "undated",
                    "stamp": stamp, "note": lock_note} if lock_note else None)

    OUTDIR.mkdir(parents=True, exist_ok=True)
    ledger = load_ledger()

    if a.undecided:
        # Awaiting a decision means not in any terminal state. "captured" is a
        # recorded decision (WRITABLE_TERMINAL), so listing it here contradicts
        # the display's own intent: leads in New with no decision recorded.
        open_rows = [(v.get("firstSurfaced") or v.get("at", ""), k, v)
                     for k, v in ledger.items() if v.get("state") not in TERMINAL]
        # Pre-capture gate: a lead the current title/employer/location gate
        # drops on its sweep metadata is decided here, with the reason, and
        # spends no fetch. Ambiguous leads (blank title, location that names
        # nowhere) are fetched, never auto-decided.
        today = datetime.now().strftime("%Y-%m-%d")
        rows, gated = [], []
        for first, jid, v in open_rows:
            why = metadata_gate(jid, v)
            if why:
                v = dict(v, state="declined", why=f"{why} (pre-capture metadata gate)", at=today)
                ledger[jid] = v
                gated.append((jid, v))
            else:
                rows.append((first, jid, v))
        if gated:
            save_ledger(ledger)
        attempts = load_capture_attempts()
        rows.sort(key=lambda r: backlog_order_key(r[0], r[1], attempts))
        if gated:
            print(f"{len(gated)} leads decided on sweep metadata before any fetch (pre-capture gate):")
            for jid, v in gated:
                print(f"    {jid}  {(v.get('company') or '?')[:24]}  {(v.get('title') or '?')[:52]}\n"
                      f"        {v['why']}")
            print()
        print(f"{len(rows)} leads in New with no decision recorded\n")
        for first, jid, v in rows:
            tried = attempts.get(jid) or {}
            note = (f"  [tried x{tried.get('attempts')} last {tried.get('lastAttempt')}: "
                    f"{str(tried.get('lastOutcome') or '')[:60]}]" if tried.get("attempts") else "")
            print(f"{first}  shown x{v.get('timesSurfaced', 1):<3} {(v.get('company') or '?')[:24]:<26}"
                  f"{(v.get('title') or '?')[:52]:<54}{note}\n    {jid}\n    {v.get('url') or ''}")
        # The same rows, written as a sweep report so job-capture can take them
        # with --from-daily <stamp>-backlog and no parser of its own. On
        # 2026-10-16 the morning search hit LinkedIn's 429 before capture ran,
        # and the 100 leads already sitting in the ledger stayed uncaptured,
        # because the only road into job-capture was a fresh sweep report. The
        # file hand-built that day to recover them had exactly this shape.
        # A lead with no stored URL cannot be fetched, so it is counted here
        # instead of being handed over as work that can only fail.
        carried = recover_sweep_fields(rows)
        backlog = []
        for first, jid, v in rows:
            if not v.get("url"):
                continue
            job = {"source": v.get("source"), "id": jid, "title": v.get("title"),
                   "company": v.get("company"), "location": v.get("location"),
                   "url": v.get("url"), "sourceIds": v.get("sourceIds") or [jid],
                   "firstSurfaced": first, "timesSurfaced": v.get("timesSurfaced", 1)}
            # What the fresh capture knew, carried forward from the sweep
            # report on disk: never less than the first capture had.
            job.update(carried.get(jid) or {})
            tried = attempts.get(jid) or {}
            if tried.get("attempts"):
                job["attempts"] = tried.get("attempts")
                job["lastAttempt"] = tried.get("lastAttempt")
                job["lastOutcome"] = tried.get("lastOutcome")
            backlog.append(job)
        backlog_path = OUTDIR / f"sweep-{stamp}-backlog.json"
        backlog_path.write_text(json.dumps(
            {"stamp": f"{stamp}-backlog", "days": 0, "backlog": True,
             "undecided": len(rows), "noUrl": len(rows) - len(backlog),
             "order": "unattempted first (oldest first), then by last capture attempt",
             "gated": len(gated),
             "gatedLeads": [{"id": jid, "why": v["why"]} for jid, v in gated],
             "carriedFields": sum(1 for j in backlog if any(j.get(k) for k in CARRIED_LEAD_FIELDS)),
             **({"stampLock": lock_report} if lock_report else {}),
             "jobs": backlog, "verifyLocation": []}, indent=1))
        if lock_note:
            print(f"\n{lock_note}")
        print(f"\nbacklog written to {backlog_path} ({len(backlog)} capturable); capture it with:\n"
              f"    python3 scripts/job-capture.py --from-daily {stamp}-backlog --no-wake")
        return

    if a.decide:
        if not a.state:
            raise SystemExit("--decide needs --as")
        prior = ledger.get(a.decide, {})
        ledger[a.decide] = dict(prior, state=a.state, why=a.why or prior.get("why", ""),
                                at=datetime.now().strftime("%Y-%m-%d"))
        save_ledger(ledger)
        print(f"{a.decide}: {prior.get('state', 'unknown')} -> {a.state}")
        return

    # Suppression is by recorded decision, not by exposure. An undecided lead
    # deliberately comes back.
    seen = set() if a.no_seen else {k for k, v in ledger.items() if v.get("state") in TERMINAL}
    known = known_companies()
    report_path = OUTDIR / f"sweep-{stamp}.json"
    shadow_path = None
    if a.shadow_output is not None:
        if not a.shadow_output.strip():
            raise SystemExit("--shadow-output requires a non-empty explicit path")
        shadow_path = pathlib.Path(a.shadow_output).expanduser().resolve()
        if shadow_path in {report_path.resolve(), SEEN.resolve()}:
            raise SystemExit("refusing shadow output path collision with sweep report or seen file")

    source_days = {}
    if a.source_days_json:
        source_days = json.loads(pathlib.Path(a.source_days_json).read_text())
        unknown = set(source_days) - set(SOURCES)
        if unknown:
            raise SystemExit(f"unknown sources in --source-days-json: {sorted(unknown)}")
        for name, value in source_days.items():
            if not isinstance(value, int) or not 1 <= value <= 366:
                raise SystemExit(f"source lookback for {name} must be an integer from 1 to 366")
        disabled_days = set(source_days) - set(ACTIVE_SOURCES)
        if disabled_days:
            raise SystemExit(
                f"disabled source(s) in --source-days-json: {', '.join(sorted(disabled_days))}; "
                f"active sources are {', '.join(ACTIVE_SOURCES)}"
            )

    raw = []
    source_health = {}
    failure_words = re.compile(r"\b(error|failed|timeout|timed out|dead|not checked|partial|cap|budget|challenge)\b|HTTP\s+[45]\d\d", re.I)
    for name in requested_sources:
        print(f"[{name}]", file=sys.stderr)
        diagnostics = io.StringIO()
        rows = []
        error = None
        lookback = source_days.get(name, a.days)
        try:
            with contextlib.redirect_stderr(diagnostics):
                rows = SOURCES[name](lookback)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        detail = diagnostics.getvalue()
        if detail:
            sys.stderr.write(detail)
        warning = bool(failure_words.search(detail))
        status = "failed" if error or (not rows and warning) else ("warning" if warning else "passed")
        source_health[name] = {
            "status": status,
            "lookback_days": lookback,
            "rows": len(rows),
            "error": error,
            "diagnostics": detail[-1200:],
        }
        raw += rows
        print(f"  -> {len(raw)} cumulative", file=sys.stderr)

    posted_filter = {"enabled": False, "input_rows": len(raw), "kept_rows": len(raw),
                     "excluded": {"missing": 0, "unparseable": 0, "older": 0, "future": 0}}
    if a.posted_within_days is not None:
        raw, posted_filter = filter_posted_within_days(raw, a.posted_within_days)
    raw, duplicate_rows = dedupe_exact_seats(raw)

    if shadow_path is not None:
        raise SystemExit("--shadow-output is not supported in the kit build")

        shadow_ids = set()

        def classify_shadow_row(job, _source_index):
            job_id = job["id"]
            if job_id in shadow_ids:
                return "duplicate-id", "duplicate ID in this collected run"
            shadow_ids.add(job_id)
            verdict, why = keep(job)
            if verdict == "drop":
                return "dropped", why
            if already_have_this_seat(job["company"], job["title"], known)[1]:
                return "already-in-pipeline", "an opportunity record already covers this seat"
            if job_id in seen:
                return "already-seen", "ID is present in the seen file"
            if verdict == "check":
                return "location-review", why
            return "new", "eligible new row"

        source_counts = {}
        for job in raw:
            source = job.get("source", "unknown") if isinstance(job, dict) else "unknown"
            source_counts[source] = source_counts.get(source, 0) + 1
        shadow_source_health = {
            "status": "collected",
            "requested_sources": list(requested_sources),
            "days": a.days,
            "row_counts": source_counts,
            "note": "observational counts; source functions retain their existing error handling",
        }
        shadow = build_lossless_shadow(
            raw,
            classify_shadow_row,
            source_health=shadow_source_health,
            source_identifier="cognis-job-sweep",
        )
        write_shadow_atomic(shadow, shadow_path, forbidden_paths=(report_path, SEEN))

    kept, check, dropped, already = [], [], [], []
    ledger_index = _ledger_identity_index(ledger)
    ids = set()
    for j in raw:
        canonical_id = _reuse_ledger_id(j, ledger_index)
        if canonical_id:
            j["id"] = canonical_id
        # The canonical role's first_seen is this sweep's stamp; the ledger's
        # firstSurfaced below tracks repeats across sweeps.
        if isinstance(j.get("role"), dict):
            j["role"]["dates"]["first_seen"] = stamp
        if j["id"] in ids:
            continue
        ids.add(j["id"])
        verdict, why = keep(j)
        if verdict == "drop":
            dropped.append((j, why))
            record(ledger, j, "declined", why, stamp)
            continue
        known_employer, same_seat = already_have_this_seat(j["company"], j["title"], known)
        if same_seat:
            already.append(j)
            record(ledger, j, "in-crm", "an opportunity record already covers this seat", stamp)
            continue
        if j["id"] in seen:
            continue
        j["locationVerdict"] = verdict
        j["knownEmployer"] = known_employer
        record(ledger, j, "surfaced", "shown in the sweep report, awaiting a decision", stamp)
        entry = ledger[j["id"]]
        j["firstSurfaced"] = entry["firstSurfaced"]
        j["timesSurfaced"] = entry["timesSurfaced"]
        (kept if verdict == "keep" else check).append(j)

    for lst in (kept, check):
        lst.sort(key=lambda j: (j.get("posted") or "", j["company"]), reverse=True)
    newly_surfaced = [
        j for j in kept + check
        if j.get("firstSurfaced") == stamp and j.get("timesSurfaced", 1) == 1
    ]
    carried_over = [j for j in kept + check if j not in newly_surfaced]
    report_path.write_text(json.dumps(
        {"stamp": stamp, "days": a.days, "raw": len(raw), "new": len(kept),
         "newlySurfaced": len(newly_surfaced),
         "carriedOverUndecided": len(carried_over),
         "alreadyInPipeline": len(already), "dropped": len(dropped),
         "sourceHealth": source_health,
         "postedDateFilter": posted_filter,
         "duplicateSourceRows": len(duplicate_rows),
         "duplicateGroups": duplicate_rows[:100],
         **({"stampLock": lock_report} if lock_report else {}),
         "jobs": kept, "verifyLocation": check,
         "alreadyInPipelineJobs": already}, indent=1))

    if not a.no_seen:
        save_ledger(ledger)

    stale = sum(1 for j in kept + check if j.get("timesSurfaced", 1) > 1)
    if lock_note:
        print(f"\n{lock_note}")
    print(f"\nraw={len(raw)}  new={len(kept)}  verify-location={len(check)}  "
          f"already-in-pipeline={len(already)}  dropped={len(dropped)}  "
          f"carried-over-undecided={stale}\n")
    for label, lst in (("NEW, CANADA-ELIGIBLE", kept), ("LOCATION NOT STATED, VERIFY", check)):
        print(f"\n=== {label} ({len(lst)}) ===")
        for j in lst:
            # A row shown before and still undecided says so, because the whole
            # point of carrying it over is that somebody has to rule on it.
            age = (f"  [undecided since {j['firstSurfaced']}, shown x{j['timesSurfaced']}]"
                   if j.get("timesSurfaced", 1) > 1 else "")
            tag = "  [second seat at an employer already in the pipeline]" if j.get("knownEmployer") else ""
            print(f"{j.get('posted') or '     ':10}  {j['company'][:26]:26}  "
                  f"{j['title'][:52]:52}  [{j['source']}]{age}{tag}\n           {j['url']}")
            # Only Job Bank prints a band on the card. Showing it here is the
            # difference between a shortlist row and a row you have to open.
            if j.get("salary"):
                print(f"           pay: {j['salary']}")


if __name__ == "__main__":
    main()
