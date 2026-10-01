"""Deterministic title-domain policy shared by career discovery and selection.

The title is the employer-provided title from the captured posting.  A body is
accepted for callers that have corroborating evidence, but it never overrides
an explicit out-of-domain title.  Unknown titles are deliberately REVIEW so a
candidate can receive evidence review instead of being silently closed.
"""
from __future__ import annotations

import re


DOMAIN_IN = "in"
DOMAIN_OUT = "out"
DOMAIN_REVIEW = "review"


_NORMALIZE = re.compile(r"[^a-z0-9&]+", re.I)

# Explicit exclusions take precedence over an overlapping inclusion.  In
# particular, transfer pricing is tax, revenue operations is not RGM, and a
# finance transformation program manager is non-finance PMO.
_OUT = re.compile(
    r"\b(?:tax(?:ation)?|transfer\s+pricing|treasury|"
    r"revenue\s+operations|sales(?:\s+(?:director|lead|leadership|manager|operations))?|"
    r"account(?:ing|ant)|technical\s+accounting|financial\s+reporting|"
    r"reporting\s+accounting|manufacturing\s+accounting|cost\s+accounting|"
    r"audit(?:or|ing)?|credit\s+structur(?:ing|e)|credit\s+analyst|"
    r"(?:non[- ]finance\s+)?pmo|program\s+manager|program\s+management|"
    r"project\s+manager|project\s+management|product\s+manager|product\s+management|"
    r"(?:software|data|devops|machine\s+learning)\s+(?:engineer|developer)|"
    r"engineer|developer|human\s+resources|"
    r"hr\s+(?:business\s+partner|manager|director|lead|generalist|advisor|operations|"
    r"analytics|systems?)|(?:manager|director|lead|head|vp|vice\s+president)\s+(?:of\s+)?hr|"
    r"recruit(?:er|ing|ment)|"
    r"talent\s+acquisition|marketing|designer|nurse|account\s+executive|"
    r"business\s+(?:systems?\s+)?analyst)\b",
    re.I,
)

_IN = re.compile(
    r"\b(?:pricing|revenue\s+management|revenue\s+growth\s+management|rgm|"
    r"fp\s*(?:&|and)\s*a|financial\s+(?:planning|budgeting|forecasting|analysis)|"
    r"financial\s+planning\s+and\s+analysis|controllership|controller|"
    r"finance\s+business\s+partner(?:ing)?|business\s+partner(?:ing)?\s+finance|"
    r"strategic\s+finance|commercial\s+finance|finance\s+(?:systems?|modernization|"
    r"transformation)|operations?\s+(?:analytics|analyst|analysis)|"
    r"business\s+analytics|"
    r"business\s+operations)\b",
    re.I,
)

# Job-sweep needs a deterministic level check in addition to domain.  Keeping
# it here prevents its source-specific filters from growing another title
# vocabulary beside the domain policy.
TITLE_LEVEL = re.compile(
    r"\b(?:analyst|manager|mgr|lead|director|principal|head\s+of|partner|"
    r"controller|vp|vice\s+president|cfo|chief\s+financial\s+officer)\b",
    re.I,
)


def _title_text(title: str) -> str:
    value = str(title or "").casefold().replace("&", " and ")
    return " ".join(_NORMALIZE.sub(" ", value).split())


def title_matches_level(title: str) -> bool:
    """Return whether an employer title is at a target career level."""
    return bool(TITLE_LEVEL.search(str(title or "")))


def classify_title_domain(title: str, body: str = "") -> str:
    """Classify an employer title as ``in``, ``out``, or ``review``.

    ``body`` is intentionally accepted for API compatibility with callers
    that want to pass corroborating JD text.  Domain membership is title-led:
    body prose cannot rescue an explicit exclusion or invent an IN title.
    """
    normalized = _title_text(title)
    if not normalized:
        return DOMAIN_REVIEW
    if _OUT.search(normalized):
        return DOMAIN_OUT
    if _IN.search(normalized):
        return DOMAIN_IN
    return DOMAIN_REVIEW


def title_is_wrong_profession(title: str) -> bool:
    """Whether an OUT title is an unambiguously wrong profession."""
    normalized = _title_text(title)
    return bool(
        re.search(
            r"\b(?:sales|marketing|engineer|developer|human\s+resources|"
            r"hr\s+(?:business\s+partner|manager|director|lead|generalist|advisor|"
            r"operations|analytics|systems?)|"
            r"(?:manager|director|lead|head|vp|vice\s+president)\s+(?:of\s+)?hr|"
            r"recruit(?:er|ing|ment)|talent\s+acquisition|designer|nurse|"
            r"account\s+executive|business\s+(?:systems?\s+)?analyst|"
            r"software|data\s+scientist|devops|product\s+manager|"
            r"program\s+manager|project\s+manager|pmo)\b",
            normalized,
            re.I,
        )
    )


# Short aliases keep integration callers readable and provide a stable policy
# surface for scripts that are loaded dynamically in tests.
title_domain = classify_title_domain


def is_finance_domain(title: str, body: str = "") -> bool:
    return classify_title_domain(title, body) == DOMAIN_IN


# --- Kit: config-driven policy (any buyer field) ---

# The strategy skill writes the buyer's title policy to config.json, so the
# filters follow the buyer instead of the builder's finance background.
# Shape: {"in_patterns": ["..."], "out_patterns": ["..."], "levels": ["..."]}
# Patterns are plain word-boundary regex fragments; the strategy skill
# generates them from universe_titles plus the buyer's named exclusions.
DEFAULT_POLICY = {
    "in_patterns": [
        r"pricing", r"revenue\s+management", r"revenue\s+growth\s+management",
        r"\brgm\b", r"fp\s*(?:&|and)\s*a",
        r"financial\s+(?:planning|budgeting|forecasting|analysis)",
        r"controllership", r"controller",
        r"finance\s+business\s+partner(?:ing)?",
        r"strategic\s+finance", r"commercial\s+finance",
        r"finance\s+(?:systems?|modernization|transformation)",
        r"operations?\s+(?:analytics|analyst|analysis)",
        r"business\s+analytics", r"business\s+operations",
    ],
    "out_patterns": [
        r"tax(?:ation)?", r"transfer\s+pricing", r"treasury",
        r"revenue\s+operations",
        r"sales(?:\s+(?:director|lead|leadership|manager|operations))?",
        r"account(?:ing|ant)", r"audit(?:or|ing)?",
        r"program\s+manager", r"project\s+manager", r"product\s+manager",
        r"engineer", r"developer", r"human\s+resources",
        r"\bhr\b", r"recruit(?:er|ing|ment)", r"talent\s+acquisition",
        r"marketing", r"designer", r"nurse",
    ],
    "levels": [
        r"analyst", r"manager", r"\bmgr\b", r"lead", r"director",
        r"principal", r"head\s+of", r"partner", r"controller",
        r"\bvp\b", r"vice\s+president", r"cfo",
    ],
}


# Permissive fallback used when the buyer has no title policy yet (strategy
# has not run, or the config is damaged). Nothing is excluded by domain;
# only the generic career-level check applies. A missing policy must never
# silently apply the builder's finance defaults to a non-finance buyer.
PERMISSIVE_FALLBACK = {
    "in_patterns": [],
    "out_patterns": [],
    "levels": DEFAULT_POLICY["levels"],
}


def _compile_policy(policy):
    """Compile a title policy dict into (in_re, out_re, level_re).

    policy=None (no buyer policy yet) compiles to the permissive fallback:
    no in/out filtering at all, level check only. A provided policy uses
    its own patterns; missing keys mean no filtering for that key, never
    the finance defaults.
    """
    if policy is None:
        policy = PERMISSIVE_FALLBACK
    in_pats = policy.get("in_patterns") or []
    out_pats = policy.get("out_patterns") or []
    levels = policy.get("levels") or DEFAULT_POLICY["levels"]
    return (
        re.compile(r"\b(?:" + "|".join(in_pats) + r")\b", re.I) if in_pats
        else re.compile(r"(?!)", re.I),
        re.compile(r"\b(?:" + "|".join(out_pats) + r")\b", re.I) if out_pats
        else re.compile(r"(?!)", re.I),
        re.compile(r"\b(?:" + "|".join(levels) + r")\b", re.I),
    )


def classify_with_policy(title, policy=None):
    """Classify a title with a buyer-specific policy (in/out/review).

    Falls back to the permissive policy when the buyer has none yet:
    nothing excluded by domain, level check only.
    """
    in_re, out_re, _ = _compile_policy(policy)
    normalized = _title_text(title)
    if not normalized:
        return DOMAIN_REVIEW
    if out_re.search(normalized):
        return DOMAIN_OUT
    if in_re.search(normalized):
        return DOMAIN_IN
    return DOMAIN_REVIEW


def level_matches_policy(title, policy=None):
    """Whether a title matches the buyer's target career level."""
    _, _, level_re = _compile_policy(policy)
    return bool(level_re.search(str(title or "")))


def title_is_discoverable_with_policy(title, policy=None):
    """Config-driven discoverability: not excluded, at the right level,
    and either in-domain or carrying a level word (so plain titles like
    "Finance Manager" still pass)."""
    domain = classify_with_policy(title, policy)
    return (
        domain != DOMAIN_OUT
        and level_matches_policy(title, policy)
        and (domain == DOMAIN_IN or bool(re.search(
            r"\b(?:manager|director|lead|analyst|specialist|coordinator)\b",
            str(title or ""), re.I)))
    )


# --- Kit addition: minimal CLI (not in production) ---
if __name__ == "__main__":
    import json
    import sys

    def _usage() -> int:
        print("usage: title_domain.py classify \"<title>\" | level \"<title>\"",
              file=sys.stderr)
        print("       title_domain.py policy-classify '<policy-json>' \"<title>\"",
              file=sys.stderr)
        return 2

    if len(sys.argv) not in (3, 4):
        sys.exit(_usage())
    cmd = sys.argv[1]
    if cmd == "classify":
        title = sys.argv[2]
        print(json.dumps({"title": title,
                          "domain": classify_title_domain(title),
                          "wrong_profession": title_is_wrong_profession(title)}))
    elif cmd == "level":
        title = sys.argv[2]
        print(json.dumps({"title": title,
                          "matches_level": title_matches_level(title)}))
    elif cmd == "policy-classify":
        if len(sys.argv) != 4:
            sys.exit(_usage())
        policy = json.loads(sys.argv[2])
        title = sys.argv[3]
        print(json.dumps({"title": title,
                          "domain": classify_with_policy(title, policy),
                          "matches_level": level_matches_policy(title, policy),
                          "discoverable": title_is_discoverable_with_policy(
                              title, policy)}))
    else:
        sys.exit(_usage())
