"""bank_gate.py -- mechanical gates for the AI Job Search Agent's evidence-bank pipeline.

Ported from the production career pipeline (build_controller.py / luna_port.py).
Same prompts, same gates; the only change is the judge. In production the judge
was a model called over a local transport; here the buyer's agent performs the
judgment by following references/bank-judgment-prompt.md, and this script
mechanically validates the result. A judgment that fails a gate is rejected;
the agent repairs it and re-validates. Nothing unvalidated moves downstream.

JSON shapes:
  role.json:    {"requirements": [{"requirement_id": ...}],
                 "evidence": [{"proof_id": ..., "text": ...}],
                 "base_lines": [{"line_id": ..., "text": ...}]}
  bank.json:    {"schema_version": 1, "score": 0-100, "verdict": "...",
                 "terms": [{"requirement_id": ..., "evidence_status": "direct"|"adjacent"|"none",
                            "proof_ids": [...], "centre_of_gravity": true|false}]}
  wording.json: {"schema_version": 1, "headline": "...",
                 "edits": [{"line_id": ..., "replacement": ...,
                            "requirement_ids": [...], "proof_ids": [...]}]}

Usage:
  python3 bank_gate.py validate-bank role.json bank.json
  python3 bank_gate.py validate-wording role.json bank.json wording.json
      exit 0 = pass. exit 1 = gate failure (reason on stderr).
      Every gate failure prints a one-sentence plain-language explanation
      after the mechanical message, because the buyer is not technical.
      Checks numbers (numbers come only from evidence), coverage (every
      tailored bullet backed by a real fact), frozen lines (names, dates,
      contact info never edited), and tense (a role's bullets use one
      tense; past roles are past throughout).
      On numeric-only failure it also prints {"numeric_offenders": [...]} to
      stdout so the agent can run one targeted repair pass, mirroring production.
  python3 bank_gate.py cap-growth role.json edits.json
      prints the edits JSON with the fattest edits dropped until BOTH word
      growth caps fit (net <= 40 AND positive <= 60). This is the repair
      tool: exit 0 always. Use check-growth as the fail-loud gate.
  python3 bank_gate.py check-growth role.json edits.json
      exit 1 when either word-growth cap is breached. Never rewrites.
  python3 bank_gate.py check-banned banned.json lines.json
      checks lines against {"banned": [...], "banned_regex": [...]}.
      A shipped default is verbatim or absent-with-reason: a buyer pattern
      that looks like a modified shipped default (for example \\d+ narrowed
      to \\d{2,}) is rejected, and a file using removed_as_true_for_buyer
      must record every absent default with its reason.
  python3 bank_gate.py check-banned-render banned.json rendered.html
      final-render pass: checks the raw HTML AND a tag-stripped copy, the
      way the production lint does, so markup cannot hide a match.
  python3 bank_gate.py review-receipt review.json html pdf bank.json role.json \
      wording.json receipt.json
      writes the review receipt binding reviewer, verdict, checks, and the
      sha256 of all five artifacts. Any later edit invalidates the review.
  python3 bank_gate.py verify-review receipt.json html pdf bank.json role.json wording.json
      re-checks the binding; for APPROVED, every required review check must
      be affirmed true. exit 1 when anything drifted.
  python3 bank_gate.py tailoring-receipt role.json bank.json wording.json receipt.json
      verifies per-claim proof: byte-exact resume line, JD quote verbatim
      in the posting and bank, specific reason, evidence matching the
      verified claim sources.
  python3 bank_gate.py knockout role.json bank.json [config.json]
      deterministic JD knockout gates (years, tools, credentials,
      authorization, location). exit 1 on any NOT MET.
  python3 bank_gate.py seat-check applications_dir employer title [--force]
      refuse a second package for a seat that already has one.
  python3 bank_gate.py validate-kb evidence-bank.json [proposed-lines.json]
      checks the buyer's career KB file itself (schema, unique ids,
      non-empty text, retired ids never reused). With a second file,
      also validates proposed base lines against the KB's proofs without
      writing them into the bank. Frozen lines must be verbatim from a
      cited proof. A proof imported from the buyer's old resume
      (source "legacy-resume") may not back a line until the buyer has
      confirmed it in chat (confirmed: true). exit 0 = pass.
  python3 bank_gate.py kb-readiness evidence-bank.json [job-families.json] [--for-build]
      structural readiness gate: every employer/venture has >= 1 proof,
      the most recent role is covered, frozen contact lines exist, a
      profile section exists, no duplicate proofs. With --for-build, the
      three base_lines-derived checks (most-recent-role order, frozen
      contact lines, profile section) are skipped: they are the build's
      own outputs and can never pass before the first build. Build mode
      checks proof coverage and duplicates only. Then prints advisory
      signals: page target (READY-2PAGE / READY-1PAGE / LIGHT), number
      density, quote quality, and skill-tag coverage against the job
      families the buyer targets. LIGHT permits one-page tailoring;
      record the warning in the tailoring receipt. exit 1 only on
      structural failure.
  python3 bank_gate.py check-density rendered.pdf [--override "reason"]
      hard density gate on the rendered PDF's extracted text: a one-page
      resume must fill 85% of the template's measured capacity; on a
      two-pager, page 2 must reach 65%. exit 1 on a thin last page.

Stdlib only (check-density needs pypdf, which the kit ships).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import sys

SCHEMA_VERSION = 1

# Schema version of the buyer's career KB file (evidence-bank.json), owned by
# the career-kb skill. Separate from SCHEMA_VERSION, which governs per-role
# bank judgments and wording packages.
KB_SCHEMA_VERSION = 3

# Net word growth allowed across all tailored edits.
WORD_GROWTH_LIMIT = 40
# Positive word growth allowed: even when net growth fits, edits may not
# bloat the resume with one-sided additions. Production's two-sided rule.
WORD_GROWTH_NET_LIMIT = 40
WORD_GROWTH_POSITIVE_LIMIT = 60

# Template character capacity, measured empirically: render realistic resume
# content (masthead + profile + employer blocks with typical bullet lengths)
# through scripts/lib/render_resume.py with the near-empty-last-page
# rebalancer disabled, and read the natural page-1 extracted chars: about
# 3,500-3,800 depending on where block boundaries fall (measured 3,531 to
# 3,764 across calibration renders). 3625 is the conservative reference: a
# real resume's page 1 always carries the masthead, so the
# masthead-inclusive figure is the honest one, rounded down so the gate
# fails thin pages rather than passing them. Pure body pages (no masthead)
# are measured separately as PAGE_BODY_CAPACITY_CHARS below.
# scripts/test-kit.sh re-measures on every run and fails on drift.
PAGE_CAPACITY_CHARS = 3625
# Body-page capacity, measured the same way but on a pure body page (no
# masthead): realistic resume structure rendered across three pages, middle
# page read. Page 2+ of a two-pager has no masthead, so the density floor
# for the last page must be measured against this, not PAGE_CAPACITY_CHARS.
# Using the masthead-inclusive figure for page 2 sets the bar ~10% too low
# and passes visibly thin last pages. scripts/test-kit.sh re-measures on
# every run and fails on drift.
PAGE_BODY_CAPACITY_CHARS = 4000
# A one-page resume must fill at least this share of a full page; on a
# two-pager, page 2 must reach this share. Below that the resume looks
# thin next to real ones and the gate fails loudly.
DENSITY_ONE_PAGE_MIN = 0.85
DENSITY_LAST_PAGE_MIN = 0.65

# Page-target recommender: projected fill. The recommender estimates how
# many characters the bank can honestly fill (renderable base-line text,
# plus drafting expansion from complete story cards, plus page overhead)
# and recommends the page count whose LAST page projects to at least
# RECOMMEND_FILL_TARGET of capacity. Years of experience are reported as
# an informational prior only (5+ years points at two pages, under 5 at
# one); the bank's projected fill casts the final vote. A deep young bank
# earns two pages, a thin veteran bank gets one strong page, and below
# 85% projected fill on the last page two pages are never recommended,
# whatever the years of experience.
RECOMMEND_FILL_TARGET = 0.85
RECOMMEND_YEARS_PRIOR = 5
# A complete story card (context + mechanism + outcome facets) drafts to
# roughly one and a half full bullets beyond its base-line text: this is
# the measured drafting expansion on the deep demo bank (78 proofs,
# 8 complete cards -> 6,727 rendered chars from 5,921 base-line chars).
CARD_EXPANSION_CHARS = 180
# Fixed page furniture in extracted text: masthead, contact line, employer
# and role headers, section titles.
PAGE_OVERHEAD_CHARS = 250

# Plain-language explanation for every gate failure. The buyer is not
# technical: alongside any code or mechanical message, a failure also
# states in one sentence what went wrong and what to do next.
_PLAIN = {
    "validate-bank": "In plain terms: the role assessment itself has a structural problem, so nothing built on it can be trusted. Fix the assessment and re-run.",
    "validate-wording": "In plain terms: the tailored draft broke a writing rule (numbers, coverage, frozen lines, or tense). Fix the flagged lines or drop them, then re-run.",
    "validate-kb": "In plain terms: the career profile has a structural problem (missing facts or broken links between them). Fix the flagged entries, then re-run.",
    "check-banned": "In plain terms: a resume line makes a claim on the buyer's never-claim list. Cut the line outright; do not reword it into something adjacent.",
    "check-banned-render": "In plain terms: the finished resume contains a never-claim phrase. Cut it and re-render.",
    "check-growth": "In plain terms: the draft added too many words. Drop an edit and re-run.",
    "review-receipt": "In plain terms: the review could not be bound to the exact files. Check the reviewer entry and the file paths.",
    "verify-review": "In plain terms: the review no longer matches the files (something was edited after review) or a required check is missing. Re-review the current files.",
    "tailoring-receipt": "In plain terms: a changed claim is not fully proven (the line, the posting quote, the reason, or the evidence does not check out). Fix the receipt entry.",
    "knockout": "In plain terms: the posting has a hard requirement the buyer cannot meet. Do not tailor for this role.",
    "seat-check": "In plain terms: a package already exists for this employer and title. Resume it, or rebuild deliberately with --force.",
    "check-density": "In plain terms: the resume's last page is too empty to send. Add evidence-backed achievements, or cut the resume to one strong page.",
    "kb-readiness": "In plain terms: the career profile is missing structural pieces needed for tailoring. Fill the named gaps, then re-run.",
}

# Every command main() dispatches. The test suite asserts each one has a
# plain-language entry above (cap-growth is the repair tool and never fails).
_COMMANDS = ["validate-bank", "validate-wording", "cap-growth", "validate-kb",
             "check-banned", "check-banned-render", "check-growth",
             "review-receipt", "verify-review", "tailoring-receipt",
             "knockout", "seat-check", "check-density", "kb-readiness"]

# First-token tense classification for the mechanical tense check. Resumes
# open bullets with a verb; the gate only looks at that first word.
# Irregular past forms that do not end in -ed live here; everything else
# past is caught by the -ed heuristic. Present-only verbs that end in
# "ed" letters ("succeed", "exceed") are listed as present so the
# heuristic does not misread them. No NLP, no model.
_TENSE_PAST = frozenset(
    "led managed built grew ran owned drove delivered reduced cut shut "
    "sent spent meant kept left felt found bound ground wound "
    "was were had did went came became began brought bought caught "
    "chose drew drank drove ate fell fed fought flew forgot froze got gave "
    "hid hit held hurt knew laid lost made met paid put read rode rang rose "
    "said saw sold set shook shot slept spoke stood stole struck swore swept "
    "took taught tore told thought threw understood wore won wrote".split())
_TENSE_PRESENT = frozenset(
    "succeed exceed proceed lead manage build grow run own drive deliver "
    "reduce consolidate administer partner present mentor found write automate "
    "support prepare develop launch create design implement improve increase "
    "negotiate coordinate oversee direct transform streamline achieve "
    "generate save advise review package track reconcile explain maintain "
    "produce".split())

# Words that must never appear in the capability headline: it describes the
# candidate's positioning, never the role's address. Generalized from the
# production target-line rules.
HEADLINE_BANNED_WORDS = re.compile(
    r"\b(remote|hybrid|on-site|onsite|toronto|mississauga|ontario|canada|"
    r"vancouver|montreal|calgary|ottawa|new york|chicago|san francisco|london)\b",
    re.IGNORECASE,
)

# The review is not valid unless every one of these checks is affirmed true.
# Ported from the production review. These names are canonical: the review
# prompt (references/resume-review-prompt.md) affirms exactly these ten.
REQUIRED_REVIEW_CHECKS = [
    "jd_story_fit",
    "claim_provenance",
    "scope_and_ownership",
    "numbers_and_credentials",
    "direct_adjacent_gap_honesty",
    "strongest_evidence_used",
    "ats_readability",
    "visual_quality",
    "baseline_content_conservation",
    # The first half-page leads with proof of the posting's top-ranked
    # priorities; stronger relevant evidence is never buried below weaker
    # material.
    "first_half_placement",
]

_NUMBER_TOKEN = re.compile(
    r"(?<![A-Za-z0-9])[~<>$]?\d+(?:[.,]\d+)*(?:\s*[-–]\s*\d+(?:[.,]\d+)*)?\s*(?:%|[KMB](?![A-Za-z])|million|billion)?",
    re.IGNORECASE,
)
_NUMBER_WORD = re.compile(
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|hundred|thousand|million|billion)\b",
    re.IGNORECASE,
)

VERDICTS = {"apply", "close_match", "stretch", "known_wall", "do_not_pursue"}


def _band_for_score(score: int) -> str:
    """Mechanical score -> verdict mapping (references/scoring-rubric.md).

    known_wall is the only verdict allowed at any score: a factual barrier
    the buyer cannot clear. Everything else must sit in its band.
    """
    if score >= 85:
        return "apply"
    if score >= 70:
        return "close_match"
    if score >= 55:
        return "stretch"
    return "do_not_pursue"
STATUSES = {"direct", "adjacent", "none"}
# Weight provenance labels for judgment terms (see the judgment prompt).
# Validated when present; judgments written before the field existed stay
# valid without it.
PROVENANCES = {"JD-wording", "structure", "estimate"}


class GateFailure(Exception):
    """A mechanical gate rejected the judgment. Repair and re-validate."""


def numeric_tokens(text: str) -> tuple[str, ...]:
    tokens = [re.sub(r"\s+", "", m.group(0).lower()) for m in _NUMBER_TOKEN.finditer(text)]
    tokens.extend(m.group(0).lower() for m in _NUMBER_WORD.finditer(text))
    return tuple(tokens)


def check_banned(line: str, banned_phrases: list[str]) -> list[str]:
    """Return the banned phrases found in a resume line.

    Matches case-insensitively on whole-word boundaries: a banned phrase
    like "managed a team of 50" flags any line containing those words in
    that order, but "CPA" does not flag "CPAP" and "team" does not flag
    "teamwork". Returns the matched phrases in their original form; an
    empty list means clean.
    """
    hits = []
    for phrase in banned_phrases:
        if not phrase:
            continue
        pattern = r"(?<!\w)" + re.escape(phrase) + r"(?!\w)"
        if re.search(pattern, line, re.IGNORECASE):
            hits.append(phrase)
    return hits


def check_banned_regex(line: str, patterns: list[str]) -> list[str]:
    """Return the raw regex patterns matching a resume line.

    Used for the shipped defaults in references/banned-claims-defaults.md,
    which are production-style regexes (word boundaries, inflation shapes).
    Invalid patterns are ignored so one bad default cannot break the gate.
    """
    hits = []
    for pattern in patterns:
        if not pattern:
            continue
        try:
            if re.search(pattern, line, re.IGNORECASE):
                hits.append(pattern)
        except re.error:
            continue
    return hits


def _shipped_banned_defaults() -> tuple[list[str], list[str]]:
    """Parse the shipped defaults from references/banned-claims-defaults.md."""
    root = os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))
    path = os.path.join(root, "references", "banned-claims-defaults.md")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    m = re.search(r"```json\n(.*?)```", text, re.S)
    if not m:
        raise GateFailure(
            "check-banned: shipped defaults are unreadable; the kit may be damaged")
    try:
        data = json.loads(m.group(1))
    except json.JSONDecodeError:
        raise GateFailure(
            "check-banned: shipped defaults are unreadable; the kit may be damaged")
    return data.get("banned", []), data.get("banned_regex", [])


def _norm_pattern(pattern: str) -> str:
    return re.sub(r"\s+", "", pattern)


def _looks_like_modified_default(buyer_pattern: str, default_pattern: str) -> bool:
    """True when the buyer's pattern shares a distinctive head with a shipped
    default but is not verbatim: the \\d+ -> \\d{2,} narrowing this closes."""
    b, d = _norm_pattern(buyer_pattern), _norm_pattern(default_pattern)
    if b == d or len(d) < 12:
        return False
    head = d[:24]
    return head in b or b[:24] in d


def _enforce_no_weakening(buyer: dict) -> None:
    """A shipped default is verbatim or absent-with-reason, never modified.

    Always rejects a buyer pattern that looks like a narrowed/tweaked shipped
    default. When the buyer's file uses the removed_as_true_for_buyer contract
    (the resume-tailor skill always writes it), every shipped default must be
    either verbatim present or recorded there with a non-empty reason: silent
    drops are refused.
    """
    d_phrases, d_regexes = _shipped_banned_defaults()
    b_phrases = buyer.get("banned", [])
    b_regexes = buyer.get("banned_regex", [])
    buyer_all = [p for p in b_phrases + b_regexes if isinstance(p, str)]
    for default in d_phrases + d_regexes:
        for b in buyer_all:
            if _looks_like_modified_default(b, default):
                raise GateFailure(
                    "check-banned: buyer pattern looks like a modified shipped "
                    f"default: {b!r} (shipped: {default!r}). A default is "
                    "verbatim or removed with a recorded reason; never narrow "
                    "a default pattern.")
    if "removed_as_true_for_buyer" not in buyer:
        return
    removed = buyer["removed_as_true_for_buyer"]
    if not isinstance(removed, list):
        raise GateFailure(
            "check-banned: removed_as_true_for_buyer must be a list")
    recorded: set[str] = set()
    for entry in removed:
        if isinstance(entry, dict):
            pattern, reason = entry.get("pattern", ""), entry.get("reason", "")
        else:
            pattern, reason = entry, ""
        if not pattern or not str(reason).strip():
            raise GateFailure(
                "check-banned: every removed default needs its pattern and a "
                "non-empty reason naming why it is true for the buyer")
        recorded.add(_norm_pattern(str(pattern)))
    for default in d_phrases + d_regexes:
        nd = _norm_pattern(default)
        verbatim = any(_norm_pattern(b) == nd for b in buyer_all)
        if not verbatim and nd not in recorded:
            raise GateFailure(
                f"check-banned: shipped default is silently absent: {default!r}. "
                "Keep it verbatim or record it under removed_as_true_for_buyer "
                "with the reason it is true for the buyer.")


def _banned_inputs(phrases_path: str) -> tuple[list[str], list[str]]:
    """Load a banned-claims file.

    Accepts {"banned": [...], "banned_regex": [...]} or a bare JSON list
    (treated as plain phrases). Returns (phrases, regex_patterns).
    """
    with open(phrases_path, encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, dict):
        phrases = data.get("banned", [])
        regexes = data.get("banned_regex", [])
    else:
        data, phrases, regexes = {"banned": data, "banned_regex": []}, data, []
    if not isinstance(phrases, list) or not isinstance(regexes, list):
        raise GateFailure("check-banned: phrases file must hold lists of strings")
    _enforce_no_weakening(data)
    return phrases, regexes


def cmd_check_banned(phrases_path: str, lines_path: str) -> int:
    """Check resume lines against the buyer's banned-claims phrases.

    phrases file: {"banned": ["phrase", ...], "banned_regex": ["..."]}
                  or a bare JSON list.
    lines file:   [{"line_id": ..., "text": ...}, ...] or {"edits": [...]}
                  with "replacement" text.
    Prints every match; exit 1 when anything is banned, 0 when clean.
    """
    phrases, regexes = _banned_inputs(phrases_path)
    with open(lines_path, encoding="utf-8") as fh:
        lines_data = json.load(fh)
    if isinstance(lines_data, dict):
        lines_data = lines_data.get("edits", lines_data.get("lines", []))
    if not isinstance(lines_data, list):
        raise GateFailure("check-banned: lines file must hold a list")
    hits = []
    for item in lines_data:
        if not isinstance(item, dict):
            continue
        text = item.get("replacement", item.get("text", ""))
        if not isinstance(text, str) or not text:
            continue
        matched = check_banned(text, phrases) + check_banned_regex(text, regexes)
        if matched:
            hits.append({
                "line_id": item.get("line_id"),
                "matched": matched,
            })
    if hits:
        print(json.dumps({"banned_hits": hits}, indent=1))
        print("banned: FAIL (lines hit the never-claim list)", file=sys.stderr)
        return 1
    print("banned: PASS")
    return 0


def cmd_check_banned_render(phrases_path: str, html_path: str) -> int:
    """Final-render banned-claim pass, ported from the production lint.

    Checks twice per render: once on the raw HTML, once on a tag-stripped
    copy. Markup splits matches, so "CPA <b>license</b>" would sail past a
    raw-only pass; the stripped copy catches it, and anything genuinely in
    the markup is caught by the first. Run after rendering, before the
    buyer preview. Exit 1 on any hit, 0 when clean.
    """
    phrases, regexes = _banned_inputs(phrases_path)
    with open(html_path, encoding="utf-8") as fh:
        html = fh.read()
    # Collapse the whitespace the tag-strip leaves behind, or
    # "managed <b>a team</b>" becomes "managed  a team" and slips
    # a single-separator pattern.
    flat = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    hits: dict[str, list[str]] = {}
    for label, text in (("raw_html", html), ("stripped_text", flat)):
        for pattern in regexes:
            try:
                if re.search(pattern, text, re.IGNORECASE):
                    hits.setdefault(pattern, []).append(label)
            except re.error:
                continue
        for phrase in phrases:
            if not phrase:
                continue
            pat = r"(?<!\w)" + re.escape(phrase) + r"(?!\w)"
            if re.search(pat, text, re.IGNORECASE):
                hits.setdefault(phrase, []).append(label)
    if hits:
        print(json.dumps({"banned_render_hits": hits}, indent=1))
        print("banned-render: FAIL (final render hits the never-claim list)",
              file=sys.stderr)
        return 1
    print("banned-render: PASS")
    return 0


def cmd_check_density(pdf_path: str, override: str | None = None) -> int:
    """Hard density gate on the rendered resume's last page.

    Runs on the rendered PDF's EXTRACTED text (never the HTML source),
    because only the PDF shows what the hiring manager actually sees.
    A one-page resume must fill DENSITY_ONE_PAGE_MIN of PAGE_CAPACITY_CHARS;
    on a two-pager, page 2 must reach DENSITY_LAST_PAGE_MIN of
    PAGE_BODY_CAPACITY_CHARS (page 2 has no masthead, so it is measured
    against body-page capacity, not the masthead-inclusive page-1 figure).
    Capacity was measured empirically from the template itself;
    scripts/test-kit.sh re-measures on every run and fails on drift. Exit 1
    on a thin last page, 0 when full. A per-buyer override is allowed only
    with a recorded reason (--override "..."), printed in the receipt trail.
    """
    try:
        from pypdf import PdfReader
    except ImportError:
        raise GateFailure("density: pypdf is not installed; the kit ships it")
    try:
        pages = [(page.extract_text() or "") for page in PdfReader(pdf_path).pages]
    except Exception as exc:
        raise GateFailure(f"density: cannot read {pdf_path} ({exc})")
    n = len(pages)
    if n < 1 or n > 2:
        raise GateFailure(
            f"density: the resume renders to {n} pages; the template renders 1-2")
    counts = [len(text) for text in pages]
    summary = ", ".join(f"page {i + 1}: {c} chars" for i, c in enumerate(counts))
    shortfall = None
    if n == 1:
        need = int(PAGE_CAPACITY_CHARS * DENSITY_ONE_PAGE_MIN)
        if counts[0] < need:
            short = need - counts[0]
            shortfall = (
                f"the one-page resume holds {counts[0]} characters but a full "
                f"page holds about {PAGE_CAPACITY_CHARS}; add about {short} "
                f"more characters (roughly {short // 110 + 1} bullets) of "
                "evidence-backed achievements, or the resume looks thin next "
                "to real ones.")
    else:
        need = int(PAGE_BODY_CAPACITY_CHARS * DENSITY_LAST_PAGE_MIN)
        if counts[1] < need:
            short = need - counts[1]
            shortfall = (
                f"page 2 holds {counts[1]} characters but a full body page holds "
                f"about {PAGE_BODY_CAPACITY_CHARS}; add about {short} more "
                f"characters (roughly {short // 110 + 1} bullets) of "
                "evidence-backed achievements to the page-2 roles, or cut "
                "the resume to one strong page.")
    if shortfall and not override:
        raise GateFailure(f"density: {shortfall}")
    if override:
        note = f"would have failed ({shortfall})" if shortfall else "within limits"
        print(f"density: PASS with buyer override ({override}; {summary}; {note})")
    else:
        print(f"density: PASS ({summary})")
    return 0


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise GateFailure("top-level JSON must be an object")
    return data


def validate_bank(role: dict, bank: dict) -> None:
    """Port of build_controller.validate_bank."""
    if bank.get("schema_version") != SCHEMA_VERSION:
        raise GateFailure("bank: unsupported schema_version")
    score = bank.get("score")
    if not isinstance(score, int) or not 0 <= score <= 100:
        raise GateFailure("bank: score must be an integer 0-100")
    if bank.get("verdict") not in VERDICTS:
        raise GateFailure("bank: unsupported verdict")
    if bank.get("verdict") != "known_wall" and bank.get("verdict") != _band_for_score(score):
        raise GateFailure(
            f"bank: verdict {bank.get('verdict')!r} does not match score band "
            f"(score {score} -> {_band_for_score(score)!r})"
        )
    requirements = {r["requirement_id"] for r in role.get("requirements", [])}
    proofs = {e["proof_id"] for e in role.get("evidence", [])}
    terms = bank.get("terms", [])
    term_ids = [t["requirement_id"] for t in terms]
    if set(term_ids) != requirements or len(term_ids) != len(set(term_ids)):
        raise GateFailure("bank: must cover every requirement exactly once")
    centres = 0
    for term in terms:
        rid = term["requirement_id"]
        if term.get("evidence_status") not in STATUSES:
            raise GateFailure(f"bank: invalid evidence_status for {rid}")
        if term.get("provenance") is not None \
                and term["provenance"] not in PROVENANCES:
            raise GateFailure(f"bank: invalid provenance for {rid}")
        if any(p not in proofs for p in term.get("proof_ids", [])):
            raise GateFailure(f"bank: unknown proof_id for {rid}")
        if term["evidence_status"] in {"direct", "adjacent"} and not term.get("proof_ids"):
            raise GateFailure(f"bank: supported term {rid} requires proof_ids")
        if term["evidence_status"] == "none" and term.get("proof_ids"):
            raise GateFailure(f"bank: unsupported term {rid} cannot cite proof_ids")
        centres += int(bool(term.get("centre_of_gravity")))
    lower = min(2, len(requirements))
    upper = min(4, len(requirements))
    if not lower <= centres <= upper:
        raise GateFailure(f"bank: centre_of_gravity count must be {lower}-{upper}")


def _edit_defects(role: dict, bank: dict, edits: list) -> tuple[list[dict], list[tuple[dict, list[str]]]]:
    """Port of luna_port._edit_defects.

    Returns (clean edits, numeric offenders with their unsupported tokens).
    Structurally broken edits are dropped: no mechanical correction can make
    them honest. Numeric offenders are returned for one targeted repair pass.
    """
    lines = {ln["line_id"] for ln in role.get("base_lines", [])}
    frozen = {ln["line_id"] for ln in role.get("base_lines", []) if ln.get("frozen")}
    evidence = {e["proof_id"]: e["text"] for e in role.get("evidence", [])}
    bank_terms = {t["requirement_id"]: t for t in bank.get("terms", [])}
    clean: list[dict] = []
    numeric_bad: list[tuple[dict, list[str]]] = []
    seen: set[str] = set()
    for edit in edits:
        if not isinstance(edit, dict):
            continue
        line_id = edit.get("line_id")
        if line_id in frozen:
            # Production hard-errors here (resume-delta assemble(): editing a
            # frozen claim raises). Frozen lines are employer names, formal
            # titles, dates, degrees: background checks verify them, so they
            # are copied verbatim from proofs and never rewritten.
            raise GateFailure(
                f"wording: edit targets frozen line {line_id!r}; frozen lines "
                "(employer names, titles, dates, degrees) are never rewritten")
        replacement = edit.get("replacement")
        req_ids = edit.get("requirement_ids")
        proof_ids = edit.get("proof_ids")
        if line_id not in lines or line_id in seen or not replacement:
            continue
        if not isinstance(req_ids, list) or not req_ids or any(r not in bank_terms for r in req_ids):
            continue
        if not isinstance(proof_ids, list) or not proof_ids or any(p not in evidence for p in proof_ids):
            continue
        allowed = {p for r in req_ids for p in bank_terms[r].get("proof_ids", [])}
        if not set(proof_ids) <= allowed:
            continue
        seen.add(line_id)
        support = set(numeric_tokens("\n".join(evidence[p] for p in proof_ids).lower()))
        unsupported = sorted({t for t in numeric_tokens(replacement) if t not in support})
        if unsupported:
            numeric_bad.append((edit, unsupported))
        else:
            clean.append(edit)
    return clean, numeric_bad


def word_deltas(role: dict, edits: list[dict]) -> list[int]:
    """Per-edit word-count delta vs the base line."""
    base = {ln["line_id"]: len(ln["text"].split()) for ln in role.get("base_lines", [])}
    return [len(e["replacement"].split()) - base[e["line_id"]] for e in edits]


def cap_word_growth(role: dict, edits: list[dict],
                    net_limit: int = WORD_GROWTH_NET_LIMIT,
                    positive_limit: int = WORD_GROWTH_POSITIVE_LIMIT) -> list[dict]:
    """Port of luna_port._cap_word_growth, two-sided like production.

    Drops the fattest edits until BOTH caps fit: net word growth and total
    positive word growth. A draft that grows one line by 60 words while
    shrinking another by 50 used to pass the old net-only cap; it no longer
    does. This is the repair tool; check-growth is the fail-loud gate.
    """
    deltas = word_deltas(role, edits)
    order = sorted(range(len(edits)), key=lambda i: deltas[i])

    def fits(idxs: list[int]) -> bool:
        ds = [deltas[i] for i in idxs]
        return (sum(ds) <= net_limit
                and sum(max(0, d) for d in ds) <= positive_limit)

    kept = list(order)
    while kept and not fits(kept):
        kept.pop()
    return [edits[i] for i in kept]


def validate_growth(role: dict, edits: list[dict]) -> None:
    """Fail loudly when either growth cap is breached. Production raises
    here instead of silently repairing; the skill drops an edit and
    re-runs, or runs cap-growth to compute the repaired set."""
    deltas = word_deltas(role, edits)
    net = sum(deltas)
    positive = sum(max(0, d) for d in deltas)
    if net > WORD_GROWTH_NET_LIMIT:
        raise GateFailure(
            f"growth: net word growth is {net}; maximum is {WORD_GROWTH_NET_LIMIT}")
    if positive > WORD_GROWTH_POSITIVE_LIMIT:
        raise GateFailure(
            f"growth: positive word growth is {positive}; "
            f"maximum is {WORD_GROWTH_POSITIVE_LIMIT}")


def _first_token_tense(text: str) -> str | None:
    """Classify a bullet's first word as past, present, or unknown.

    Past wins on the irregular allowlist, present wins on its allowlist
    (so "succeed"/"exceed" are not misread by the -ed heuristic), then a
    trailing -ed marks past. Anything else (numbers, quotes, nouns) is
    unknown and skipped by the consistency check.
    """
    m = re.match(r"\s*([A-Za-z']+)", text or "")
    if not m:
        return None
    tok = m.group(1).lower().rstrip("'")
    if tok in _TENSE_PAST:
        return "past"
    if tok in _TENSE_PRESENT:
        return "present"
    if tok.endswith("ed") and len(tok) > 3:
        return "past"
    return None


def validate_tense(role: dict, edits: list[dict]) -> None:
    """Mechanical first-token tense check (no NLP, no model).

    Every experience bullet is grouped by its role. Within a role all
    classified bullets must share one tense; past roles must be past
    throughout. The current role(s) may be past or present but never
    mixed: role.json carries an optional "current_roles" list naming them
    (the packet builder sets it from the bank's employment dates). A role
    absent from that list is treated as past. Experience bullets with no
    role field are each their own group and treated as past.
    """
    base = {ln["line_id"]: ln for ln in role.get("base_lines", [])}
    final: dict[str, str] = {}
    for lid, ln in base.items():
        if _kb_line_kind(ln) == "experience":
            final[lid] = ln.get("text", "")
    for edit in edits:
        lid = edit.get("line_id")
        if lid in final and isinstance(edit.get("replacement"), str):
            final[lid] = edit["replacement"]
    current = set(role.get("current_roles", []) or [])
    by_role: dict[str, list[tuple[str, str]]] = {}
    for lid, text in final.items():
        rname = base[lid].get("role") or lid
        by_role.setdefault(rname, []).append((lid, text))
    for rname in sorted(by_role):
        tenses: dict[str, list[str]] = {}
        for lid, text in by_role[rname]:
            tense = _first_token_tense(text)
            if tense:
                tenses.setdefault(tense, []).append(lid)
        if len(tenses) > 1:
            detail = "; ".join(
                f"{t}: {', '.join(ids)}" for t, ids in sorted(tenses.items()))
            raise GateFailure(
                f"wording: mixed tenses within role {rname!r} ({detail}); "
                "a role's bullets must use one tense")
        if tenses and rname not in current and "present" in tenses:
            raise GateFailure(
                f"wording: past role {rname!r} has present-tense bullets "
                f"({', '.join(tenses['present'])}); past roles use past "
                "tense throughout")


def validate_wording(role: dict, bank: dict, wording: dict) -> tuple[list[dict], list[tuple[dict, list[str]]]]:
    """Port of build_controller.assemble_package's per-edit checks.

    Returns (clean edits, numeric offenders). Raises GateFailure on headline
    or structural problems. The caller runs one repair pass on numeric
    offenders, then drops whatever is still bad.
    """
    if wording.get("schema_version") != SCHEMA_VERSION:
        raise GateFailure("wording: unsupported schema_version")
    headline = wording.get("headline", "")
    if len(headline) > 90:
        raise GateFailure("wording: headline must be at most 90 characters")
    # An empty headline is the honest zero-edit signal: no tailoring was
    # possible, the resume stays at baseline. It is never rendered.
    if any(ch.isdigit() for ch in headline):
        raise GateFailure("wording: headline must contain no digits")
    if headline:
        # The headline describes the candidate's positioning, never the
        # role's address. Production bans the employer and location /
        # work-arrangement words on the target line.
        employer = role.get("employer", "")
        if employer and employer.lower() in headline.lower():
            raise GateFailure(
                "wording: headline must not name the target employer")
        if HEADLINE_BANNED_WORDS.search(headline):
            raise GateFailure(
                "wording: headline must not contain location or "
                "work-arrangement words")
    edits = wording.get("edits", [])
    if not isinstance(edits, list):
        raise GateFailure("wording: edits must be a list")
    for edit in edits:
        if not isinstance(edit, dict):
            continue
        reason = edit.get("tailoring_reason", "")
        if not isinstance(reason, str) or len(reason.strip()) < 12:
            raise GateFailure(
                f"wording: edit {edit.get('line_id')!r} needs a "
                "tailoring_reason of at least 12 characters")
        quote = edit.get("jd_requirement_quote", "")
        if not isinstance(quote, str) or not quote.strip():
            raise GateFailure(
                f"wording: edit {edit.get('line_id')!r} needs a "
                "jd_requirement_quote naming the JD need it targets")
    clean, numeric_bad = _edit_defects(role, bank, edits)
    # Tense runs on every structurally valid edit (clean and numeric
    # offenders alike) so one repair round can fix both.
    validate_tense(role, clean + [e for e, _ in numeric_bad])
    return clean, numeric_bad


def _line_kind(line_id: str) -> str:
    if line_id.startswith("profile"):
        return "profile"
    if (line_id.startswith("bullet") or line_id.startswith("exp")
            or re.fullmatch(r"b\d+", line_id)):
        # The kit's fixture convention names experience bullets b1, b2, ...
        return "experience"
    return "other"


def validate_coverage(role: dict, bank: dict, headline: str,
                      clean_edits: list[dict]) -> None:
    """Coverage contract and minimum edit mix, ported from resume-delta.

    Every evidenced centre-of-gravity requirement must be visibly covered
    by at least one clean edit, and the package must tailor a real mix:
    a non-empty headline, at least one profile line, and at least two
    experience lines across at least two distinct roles. The honest
    zero-edit package (empty headline, no edits) is exempt: nothing was
    claimed, so nothing needs covering.
    """
    if not headline and not clean_edits:
        return
    bank_terms = {t["requirement_id"]: t for t in bank.get("terms", [])}
    cog = {rid for rid, t in bank_terms.items()
           if t.get("centre_of_gravity")
           and t.get("evidence_status") in ("direct", "adjacent")}
    covered = {r for e in clean_edits for r in e.get("requirement_ids", [])}
    missing = sorted(cog - covered)
    if missing:
        raise GateFailure(
            "coverage: centre-of-gravity requirements not covered by any "
            f"edit: {missing}")
    if not headline:
        raise GateFailure("coverage: a tailored package needs a non-empty headline")
    base = {ln["line_id"]: ln for ln in role.get("base_lines", [])}
    kinds = [_kb_line_kind(base.get(e["line_id"], {})) for e in clean_edits]
    if kinds.count("profile") < 1:
        raise GateFailure("coverage: tailor at least one profile line")
    exp_edits = [e for e in clean_edits
                 if _kb_line_kind(base.get(e["line_id"], {})) == "experience"]
    if len(exp_edits) < 2:
        raise GateFailure("coverage: tailor at least 2 experience lines")
    roles = set()
    for edit in exp_edits:
        line = base.get(edit["line_id"], {})
        roles.add(line.get("role") or edit["line_id"].split("-")[0])
    if len(roles) < 2:
        raise GateFailure(
            "coverage: tailor experience across at least 2 distinct roles "
            "(base lines carry a 'role' field naming the job they belong to)")


def cmd_validate_bank(role_path: str, bank_path: str) -> int:
    try:
        validate_bank(_load(role_path), _load(bank_path))
    except GateFailure as exc:
        print(f"GATE FAILURE: {exc}", file=sys.stderr)
        return 1
    print("bank: PASS")
    return 0


def cmd_validate_wording(role_path: str, bank_path: str, wording_path: str) -> int:
    try:
        role, bank, wording = _load(role_path), _load(bank_path), _load(wording_path)
        validate_bank(role, bank)
        clean, numeric_bad = validate_wording(role, bank, wording)
        if not numeric_bad:
            # Coverage and minimum mix run on the clean edits only: a draft
            # that fails here needs a fuller re-draft, not the numeric
            # repair pass.
            validate_coverage(role, bank, wording.get("headline", ""), clean)
    except GateFailure as exc:
        print(f"GATE FAILURE: {exc}", file=sys.stderr)
        return 1
    if numeric_bad:
        print(json.dumps({
            "numeric_offenders": [
                {"line_id": e["line_id"], "unsupported_tokens": sorted(set(toks))}
                for e, toks in numeric_bad
            ],
            "clean_edits": len(clean),
        }, indent=1))
        print("wording: NUMERIC REPAIR NEEDED (see above)", file=sys.stderr)
        return 1
    print(f"wording: PASS ({len(clean)} clean edits)")
    return 0


def _kb_norm(text: str) -> str:
    """Normalized text for copy-detection: lowercase, alphanumeric only."""
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _kb_role_group(line: dict, proofs_by_obj: dict,
                   work_entities: set[str]) -> str:
    """Which role group an experience line belongs to.

    The line's own `role` field wins when present; otherwise the first
    work-entity id (employer or venture) on the first cited proof;
    otherwise "unknown". Role groups are document-ordered; the first group
    is the current (most recent) role.
    """
    role = line.get("role")
    if isinstance(role, str) and role.strip():
        return role.strip()
    pids = line.get("proof_ids", []) or []
    if pids:
        proof = proofs_by_obj.get(pids[0], {})
        for eid in proof.get("entity_ids", []) or []:
            if eid in work_entities:
                return eid
    return "unknown"


def _proof_role_group(pid: str, proofs_by_obj: dict,
                      work_entities: set[str]) -> str:
    """Role group of a single proof: its first work-entity id, else "unknown"."""
    proof = proofs_by_obj.get(pid, {})
    for eid in proof.get("entity_ids", []) or []:
        if eid in work_entities:
            return eid
    return "unknown"


def _validate_role_caps(lines: list, proofs_by_obj: dict,
                        work_entities: set[str], label: str) -> None:
    """Per-role bullet cap: the current (most recent) role holds at most 6
    bullets; every earlier role holds at most 3. Selected Impact lines are
    not counted here; they have their own rules."""
    groups: dict[str, list[str]] = {}
    for line in lines:
        if _kb_line_kind(line) != "experience":
            continue
        group = _kb_role_group(line, proofs_by_obj, work_entities)
        groups.setdefault(group, []).append(line.get("line_id"))
    for index, (group, lids) in enumerate(groups.items()):
        cap = 6 if index == 0 else 3
        if len(lids) > cap:
            if index == 0:
                raise GateFailure(
                    f"{label}: role {group!r} has {len(lids)} bullets; the "
                    "current (most recent) role holds at most 6. Cut or "
                    "combine the weakest lines, or move some to Selected "
                    "Impact.")
            raise GateFailure(
                f"{label}: role {group!r} has {len(lids)} bullets; earlier "
                "roles hold at most 3. Move the weakest lines to the Earlier "
                "line or Selected Impact.")


def _validate_base_lines(lines: list, proofs_by_obj: dict,
                         work_entities: set[str], label: str) -> None:
    """Shared checks for live base_lines and proposed lines.

    Every line needs a unique id, non-empty text, and at least one proof_id
    that resolves. Frozen lines (employer names, titles, dates, degrees) must
    be copied VERBATIM from a cited proof: the line's text has to appear as
    a substring of at least one cited proof's text. This is the mechanical
    half of the frozen-vs-fair-game doctrine; the draft prompt is the other.

    Non-frozen lines must never copy a proof: when a line's normalized text
    (lowercase, alphanumeric only) is byte-identical to a cited proof's
    normalized text, the resume is just the proof list read aloud, and proof
    length becomes bullet length. Recompose the line from 2-4 proofs instead.

    Experience bullets (section "bullet") are grouped by role and capped:
    at most 6 for the current (most recent) role, at most 3 for any earlier
    role.
    """
    seen_lines: set[str] = set()
    for line in lines:
        lid = line.get("line_id")
        text = line.get("text")
        if not lid or not isinstance(lid, str):
            raise GateFailure(f"{label}: every base line needs a line_id")
        if lid in seen_lines:
            raise GateFailure(f"{label}: duplicate line_id {lid!r}")
        seen_lines.add(lid)
        if not text or not isinstance(text, str):
            raise GateFailure(f"{label}: base line {lid!r} has empty text")
        pids = line.get("proof_ids", [])
        if not isinstance(pids, list) or any(not isinstance(p, str) for p in pids):
            raise GateFailure(f"{label}: base line {lid!r} proof_ids must be a list of strings")
        if not pids:
            raise GateFailure(f"{label}: base line {lid!r} must cite at least one proof")
        for p in pids:
            if p not in proofs_by_obj:
                raise GateFailure(f"{label}: base line {lid!r} cites unknown proof {p!r}")
        if line.get("frozen"):
            cited = [proofs_by_obj[p].get("text", "") for p in pids]
            if not any(text in pt for pt in cited):
                raise GateFailure(
                    f"{label}: frozen base line {lid!r} must be copied verbatim "
                    "from a cited proof")
        else:
            # Frozen lines must copy verbatim by design; everything else
            # must not. Atomic proofs are recombined at drafting time, so a
            # line that pastes a proof's text is a drafting failure.
            line_norm = _kb_norm(text)
            for p in pids:
                if line_norm == _kb_norm(proofs_by_obj[p].get("text", "")):
                    raise GateFailure(
                        f"{label}: base line {lid!r} copies a cited proof "
                        "word for word; recompose the line from 2-4 proofs, "
                        "never paste a proof's text")
    _validate_role_caps(lines, proofs_by_obj, work_entities, label)


def validate_kb(kb: dict, proposed: list | None = None) -> None:
    """Validate the buyer's evidence-bank.json itself (career-kb skill).

    Schema v3 (hyper-focused port of the builder's KB structure):
      proofs:     proof_id (unique, never reused), text, tags[], entity_ids[],
                  source (where the fact came from)
      entities:   entity_id (unique), name, type, aliases[]
      base_lines: line_id (unique), text, proof_ids[] (must resolve to proofs)
      wiki:       page_id (unique), title, body, proof_ids[] (evidence backing
                  the page's factual claims), links[] (other pages; must
                  resolve, no self-links), entity_ids[], tags[]
      retired_ids: proof ids taken out of service; never reused as live ids.

    Interlinking is enforced: every entity_id on a proof or page must exist
    in entities, every proof_id on a base line or page must exist in proofs,
    and every page link must resolve to another page.
    Raises GateFailure on any defect.
    """
    if kb.get("schema_version") != KB_SCHEMA_VERSION:
        raise GateFailure("kb: unsupported schema_version")
    proofs = kb.get("proofs")
    if not isinstance(proofs, list):
        raise GateFailure("kb: proofs must be a list")
    seen_proofs: set[str] = set()
    for proof in proofs:
        pid = proof.get("proof_id")
        text = proof.get("text")
        if not pid or not isinstance(pid, str):
            raise GateFailure("kb: every proof needs a proof_id")
        if pid in seen_proofs:
            raise GateFailure(f"kb: duplicate proof_id {pid!r}")
        seen_proofs.add(pid)
        if not text or not isinstance(text, str):
            raise GateFailure(f"kb: proof {pid!r} has empty text")
        tags = proof.get("tags", [])
        if not isinstance(tags, list) or any(not isinstance(t, str) for t in tags):
            raise GateFailure(f"kb: proof {pid!r} tags must be a list of strings")
        source = proof.get("source", "")
        if not isinstance(source, str) or not source.strip():
            raise GateFailure(
                f"kb: proof {pid!r} needs a non-empty source naming where "
                "the fact came from (voice note, resume, interview, ...)"
            )
        eids = proof.get("entity_ids", [])
        if not isinstance(eids, list) or any(not isinstance(e, str) for e in eids):
            raise GateFailure(f"kb: proof {pid!r} entity_ids must be a list of strings")
    entities = kb.get("entities", [])
    if not isinstance(entities, list):
        raise GateFailure("kb: entities must be a list")
    seen_entities: set[str] = set()
    for ent in entities:
        eid = ent.get("entity_id")
        name = ent.get("name")
        etype = ent.get("type")
        if not eid or not isinstance(eid, str):
            raise GateFailure("kb: every entity needs an entity_id")
        if eid in seen_entities:
            raise GateFailure(f"kb: duplicate entity_id {eid!r}")
        seen_entities.add(eid)
        if not name or not isinstance(name, str):
            raise GateFailure(f"kb: entity {eid!r} has empty name")
        if not etype or not isinstance(etype, str):
            raise GateFailure(f"kb: entity {eid!r} needs a type")
        aliases = ent.get("aliases", [])
        if not isinstance(aliases, list) or any(not isinstance(a, str) for a in aliases):
            raise GateFailure(f"kb: entity {eid!r} aliases must be a list of strings")
    for proof in proofs:
        pid = proof.get("proof_id")
        for eid in proof.get("entity_ids", []):
            if eid not in seen_entities:
                raise GateFailure(f"kb: proof {pid!r} links unknown entity {eid!r}")
    lines = kb.get("base_lines")
    if not isinstance(lines, list):
        raise GateFailure("kb: base_lines must be a list")
    proofs_by_obj = {p.get("proof_id"): p for p in proofs}
    work_entities = {e.get("entity_id") for e in entities
                     if e.get("type") in ("employer", "venture")}
    _validate_base_lines(lines, proofs_by_obj, work_entities, "kb")
    _validate_selected_impact(lines, proofs_by_obj, work_entities, "kb")
    if proposed is not None:
        if not isinstance(proposed, list):
            raise GateFailure("kb: proposed lines must be a list")
        _validate_base_lines(proposed, proofs_by_obj, work_entities, "kb proposed")
        _validate_selected_impact(proposed, proofs_by_obj, work_entities,
                                  "kb proposed")
    # Imported facts are hearsay until the buyer confirms them: a proof
    # imported from the buyer's old resume (source "legacy-resume") may not
    # back a base line until the buyer has confirmed it in chat, recorded
    # as confirmed: true on the proof. One wrong imported claim on a
    # resume is a credibility hit the buyer cannot afford.
    for label, line_set in (("kb", lines), ("kb proposed", proposed or [])):
        for line in line_set:
            for pid in line.get("proof_ids", []) or []:
                proof = proofs_by_obj.get(pid, {})
                if proof.get("source") == "legacy-resume" and not proof.get("confirmed"):
                    raise GateFailure(
                        f"kb: {label} line {line.get('line_id')!r} cites "
                        f"legacy-resume proof {pid!r} the buyer has not "
                        "confirmed; confirm each imported fact in chat before "
                        "it backs a resume line")
    pages = kb.get("wiki", [])
    if not isinstance(pages, list):
        raise GateFailure("kb: wiki must be a list")
    seen_pages: set[str] = set()
    for page in pages:
        page_id = page.get("page_id")
        title = page.get("title")
        if not page_id or not isinstance(page_id, str):
            raise GateFailure("kb: every wiki page needs a page_id")
        if page_id in seen_pages:
            raise GateFailure(f"kb: duplicate page_id {page_id!r}")
        seen_pages.add(page_id)
        if not title or not isinstance(title, str):
            raise GateFailure(f"kb: wiki page {page_id!r} has empty title")
        if not isinstance(page.get("body", ""), str):
            raise GateFailure(f"kb: wiki page {page_id!r} body must be a string")
        pids = page.get("proof_ids", [])
        if not isinstance(pids, list) or any(not isinstance(p, str) for p in pids):
            raise GateFailure(f"kb: wiki page {page_id!r} proof_ids must be a list of strings")
        for p in pids:
            if p not in seen_proofs:
                raise GateFailure(f"kb: wiki page {page_id!r} cites unknown proof {p!r}")
        eids = page.get("entity_ids", [])
        if not isinstance(eids, list) or any(not isinstance(e, str) for e in eids):
            raise GateFailure(f"kb: wiki page {page_id!r} entity_ids must be a list of strings")
        for e in eids:
            if e not in seen_entities:
                raise GateFailure(f"kb: wiki page {page_id!r} links unknown entity {e!r}")
        tags = page.get("tags", [])
        if not isinstance(tags, list) or any(not isinstance(t, str) for t in tags):
            raise GateFailure(f"kb: wiki page {page_id!r} tags must be a list of strings")
    for page in pages:
        page_id = page.get("page_id")
        links = page.get("links", [])
        if not isinstance(links, list) or any(not isinstance(l, str) for l in links):
            raise GateFailure(f"kb: wiki page {page_id!r} links must be a list of strings")
        for link in links:
            if link == page_id:
                raise GateFailure(f"kb: wiki page {page_id!r} links to itself")
            if link not in seen_pages:
                raise GateFailure(f"kb: wiki page {page_id!r} links unknown page {link!r}")
    retired = kb.get("retired_ids", [])
    if not isinstance(retired, list) or any(not isinstance(r, str) for r in retired):
        raise GateFailure("kb: retired_ids must be a list of strings")
    reused = seen_proofs.intersection(retired)
    if reused:
        raise GateFailure(f"kb: retired ids reused as live proofs: {sorted(reused)}")
    # Soft only: a story group with an outcome but no context/mechanism
    # proof warns on stderr and never fails the gate.
    _warn_story_facets(proofs)


def cmd_validate_kb(kb_path: str, proposed_path: str | None = None) -> int:
    """Validate the KB. With a second path, also validate proposed base lines
    (the resume-builder's staging file) against the KB's proofs WITHOUT
    writing them into the bank. Proposed lines go live only on buyer
    approval, moved into base_lines by the agent and re-validated."""
    try:
        proposed = None
        if proposed_path:
            data = _load(proposed_path)
            proposed = data.get("line_bindings", data) if isinstance(data, dict) else data
        validate_kb(_load(kb_path), proposed)
    except GateFailure as exc:
        print(f"GATE FAILURE: {exc}", file=sys.stderr)
        return 1
    print("kb: PASS")
    return 0


def _validate_selected_impact(lines: list, proofs_by_obj: dict,
                              work_entities: set[str], label: str) -> None:
    """Validate the Selected Impact block (lines with section "selected-impact").

    Only runs when the section is present. Selected Impact is the career's
    biggest proofs, cross-role, placed between Profile and Experience: each
    bullet compresses a story (scale, what was done, the hard part, the
    result) from 2-4 proofs. Rules: 3-5 bullets in the block; each bullet
    cites >= 2 proofs; each bullet is at most 45 words; the block's proofs
    span at least 2 distinct role groups; no single bullet mixes proofs from
    different roles (each bullet stays inside one role so a background check
    can verify it); and no bullet repeats an Experience bullet. Selected
    Impact lines go through the same frozen-line and number-verbatim checks
    as bullets: every number must come verbatim from a cited proof.
    """
    si = [l for l in lines
          if isinstance(l.get("section"), str)
          and l.get("section") == "selected-impact"]
    if not si:
        return
    if not 3 <= len(si) <= 5:
        raise GateFailure(
            f"{label}: Selected Impact needs 3-5 bullets; found {len(si)}. "
            "A shorter block is just reordered Experience; a longer one "
            "wastes the first half-page.")
    line_groups: dict[str, str] = {}
    for line in si:
        lid = line.get("line_id")
        pids = line.get("proof_ids", []) or []
        if len(pids) < 2:
            raise GateFailure(
                f"{label}: Selected Impact line {lid!r} cites only "
                f"{len(pids)} proof(s); each Selected Impact bullet must "
                "combine at least 2 proofs.")
        words = len((line.get("text") or "").split())
        if words > 45:
            raise GateFailure(
                f"{label}: Selected Impact line {lid!r} is {words} words; "
                "the cap is 45 words. Compress it: scale, what you did, the "
                "hard part, the result.")
        groups = {_proof_role_group(p, proofs_by_obj, work_entities)
                  for p in pids}
        if len(groups) > 1:
            raise GateFailure(
                f"{label}: a Selected Impact bullet mixes proofs from "
                f"different roles (line {lid!r}); keep each Selected Impact "
                "bullet inside one role so a background check can verify it.")
        line_groups[lid] = next(iter(groups))
        # Number-verbatim, like every bullet: a Selected Impact bullet never
        # states a fact its proofs do not hold.
        support: set[str] = set()
        for p in pids:
            support.update(numeric_tokens(proofs_by_obj[p].get("text", "").lower()))
        unsupported = sorted({t for t in numeric_tokens(line.get("text") or "")
                              if t not in support})
        if unsupported:
            raise GateFailure(
                f"{label}: Selected Impact line {lid!r} states a number its "
                f"proofs do not hold: {unsupported}; every number must come "
                "verbatim from a cited proof.")
    if len(set(line_groups.values())) < 2:
        raise GateFailure(
            f"{label}: Selected Impact pulls only from one role "
            f"({next(iter(set(line_groups.values())))!r}); at least two "
            "bullets must come from different employers or roles, or the "
            "section is just reordered Experience.")
    # No-verbatim-duplication vs Experience: production accepts the section
    # duplicating material; the kit does not. When a story appears in
    # Selected Impact, the matching Experience bullet must be shorter and
    # different: mechanism or detail, not the headline number.
    for line in si:
        lid = line.get("line_id")
        line_norm = _kb_norm(line.get("text") or "")
        line_set = set(line.get("proof_ids", []) or [])
        for exp in lines:
            if _kb_line_kind(exp) != "experience":
                continue
            exp_set = set(exp.get("proof_ids", []) or [])
            if not line_set & exp_set:
                continue
            exp_norm = _kb_norm(exp.get("text") or "")
            if line_norm == exp_norm or line_set == exp_set:
                raise GateFailure(
                    f"{label}: Selected Impact repeats an Experience bullet; "
                    "the Experience bullet must carry mechanism or detail, "
                    f"not the headline number (Selected Impact line {lid!r} "
                    f"vs Experience line {exp.get('line_id')!r}).")


def _story_facet_groups(proofs: list) -> dict[str, set[str]]:
    """Group proofs by story id: story id -> set of facet names present.

    Proofs carry tags like `story:S1` plus one facet tag each:
    `facet:context`, `facet:mechanism`, `facet:obstacle`, `facet:outcome`.
    """
    groups: dict[str, set[str]] = {}
    for proof in proofs:
        stories = [t.split(":", 1)[1] for t in proof.get("tags", []) or []
                   if isinstance(t, str) and t.startswith("story:") and ":" in t]
        facets = {t.split(":", 1)[1] for t in proof.get("tags", []) or []
                  if isinstance(t, str) and t.startswith("facet:")}
        for sid in stories:
            groups.setdefault(sid, set()).update(facets)
    return groups


def _complete_story_cards(proofs: list) -> int:
    """Count complete story cards: outcome + context + mechanism facets.

    A story with an outcome but no context or mechanism proof cannot build
    a full bullet; only complete cards count toward projected fill.
    """
    return sum(1 for facets in _story_facet_groups(proofs).values()
               if "outcome" in facets and "context" in facets
               and "mechanism" in facets)


def _warn_story_facets(proofs: list) -> None:
    """Soft warning when a story group is missing context or mechanism proof.

    A story with an outcome but no context or mechanism proof cannot build a
    full bullet; this warns (never fails) so extraction can fill the gap.
    """
    for sid, facets in sorted(_story_facet_groups(proofs).items()):
        if "outcome" in facets and ("context" not in facets
                                    or "mechanism" not in facets):
            print(f"kb: WARNING: story {sid} has an outcome but is missing "
                  "context/mechanism proof; drafting rules need all four "
                  "facets to build a full bullet", file=sys.stderr)


def _kb_line_kind(line: dict) -> str:
    """Classify a career-KB base line: prefer the schema's section field,
    fall back to the line_id convention role packets use."""
    section = line.get("section")
    if isinstance(section, str):
        if section == "bullet":
            return "experience"
        if section == "profile":
            return "profile"
        if section == "selected-impact":
            return "selected-impact"
        return "other"
    return _line_kind(line.get("line_id", ""))


def _readiness_problems(kb: dict, for_build: bool = False) -> list[str]:
    """Structural readiness problems: the hard gate. No volume thresholds
    here by design: a hard number plus "add 2-3 quantified achievements"
    prompts is a confabulation machine. Structural coverage only.

    With for_build=True (first baseline build), the three base_lines-derived
    checks are skipped: most-recent-role order, frozen contact lines, and the
    profile section are the build's own outputs and can never pass before the
    first build. Build mode checks proof coverage and duplicates only.
    """
    problems: list[str] = []
    proofs = kb.get("proofs", [])
    lines = kb.get("base_lines", [])
    entities = {e.get("entity_id"): e for e in kb.get("entities", [])}
    work = {eid: e for eid, e in entities.items()
            if e.get("type") in ("employer", "venture")}
    proofs_by_id = {p.get("proof_id"): p for p in proofs}
    proofs_by_entity: dict[str, list[str]] = {}
    for proof in proofs:
        for eid in proof.get("entity_ids", []) or []:
            proofs_by_entity.setdefault(eid, []).append(proof.get("proof_id"))
    for eid, ent in work.items():
        if not proofs_by_entity.get(eid):
            problems.append(
                f"role {ent.get('name', eid)!r} has no proof; add at least one "
                "evidence-backed fact for it")
    if not for_build:
        # Most recent role: the first work entity referenced by base_lines in
        # document order (the resume leads with it, so it must be covered).
        order: list[str] = []
        for line in lines:
            for pid in line.get("proof_ids", []) or []:
                proof = proofs_by_id.get(pid, {})
                for eid in proof.get("entity_ids", []) or []:
                    if eid in work and eid not in order:
                        order.append(eid)
        if work and not order:
            problems.append(
                "no base line cites a proof for any employer or venture; the "
                "resume would have no experience section")
        elif order and not proofs_by_entity.get(order[0]):
            problems.append(
                f"most recent role {entities[order[0]].get('name', order[0])!r} "
                "has no proof; the resume leads with this role")
        if not any(line.get("frozen") for line in lines):
            problems.append(
                "no frozen contact lines; mark the buyer's name, email, phone, and "
                "location lines frozen at intake so they can never be edited")
        if not any(_kb_line_kind(line) == "profile" for line in lines):
            problems.append("no profile section; the resume needs a profile summary")
    seen_text: dict[str, str] = {}
    for proof in proofs:
        norm = re.sub(r"\W+", "", str(proof.get("text", "")).lower())
        if not norm:
            continue
        if norm in seen_text:
            problems.append(
                f"duplicate proofs {seen_text[norm]!r} and "
                f"{proof.get('proof_id')!r} say the same thing; retire one")
        else:
            seen_text[norm] = proof.get("proof_id")
    return problems


def _entity_years(ent: dict) -> int:
    """Years spanned by a work entity's date range; 0 when unparseable.

    Reads start/end or dates fields and pulls the first and last four-digit
    years; an end of "present" resolves to the current year. When the range
    cannot be parsed, returns 0 and the caller falls back to the
    READY-2PAGE branch of the eligibility signal.
    """
    def year_of(value) -> int | None:
        if value is None:
            return None
        m = re.search(r"(19|20)\d{2}", str(value))
        return int(m.group(0)) if m else None

    start = year_of(ent.get("start"))
    end = year_of(ent.get("end"))
    if start is not None and end is None:
        dates = ent.get("dates")
        if isinstance(dates, str):
            years = [int(y) for y in re.findall(r"(?:19|20)\d{2}", dates)]
            if len(years) >= 2:
                end = years[-1]
            elif re.search(r"\bpresent\b", dates, re.I):
                end = datetime.date.today().year
    if start is None or end is None or end < start:
        return 0
    return end - start


# Base-line sections whose text renders onto the resume page. Raw
# interview "note" lines are extraction material, not page content.
_RENDERABLE_SECTIONS = {"bullet", "profile", "selected-impact", "scope",
                        "skills", "education"}


def _projected_chars(kb: dict, complete_cards: int) -> int:
    """Projected honestly-fillable characters, for the page-target call.

    Renderable base-line text, plus drafting expansion from complete story
    cards (cards draft fuller than their lines), plus fixed page furniture.
    Calibrated on the deep demo bank: 5,921 base-line chars + 8 cards ->
    6,727 rendered chars.
    """
    renderable = 0
    for line in kb.get("base_lines", []):
        kind = _kb_line_kind(line)
        if kind in ("experience", "profile", "selected-impact") \
                or line.get("section") in _RENDERABLE_SECTIONS:
            renderable += len(line.get("text") or "")
    return renderable + CARD_EXPANSION_CHARS * complete_cards + PAGE_OVERHEAD_CHARS


def _readiness_signals(kb: dict, families: list[dict]) -> dict:
    """Advisory signals: reported, never thresholded for blocking."""
    proofs = kb.get("proofs", [])
    lines = kb.get("base_lines", [])
    bullets = [l for l in lines if _kb_line_kind(l) == "experience"]
    numbered = [l for l in bullets if numeric_tokens(l.get("text") or "")]
    quoted = [p for p in proofs if p.get("quotes")]
    numbered_proofs = [p for p in proofs if numeric_tokens(p.get("text") or "")]
    numbered_quoted = [p for p in numbered_proofs if p.get("quotes")]
    entities = {e.get("entity_id"): e for e in kb.get("entities", [])}
    work = {eid: e for eid, e in entities.items()
            if e.get("type") in ("employer", "venture")}
    proofs_by_id = {p.get("proof_id"): p for p in proofs}
    bullets_by_role: dict[str, int] = {eid: 0 for eid in work}
    for line in bullets:
        roles: set[str] = set()
        for pid in line.get("proof_ids", []) or []:
            proof = proofs_by_id.get(pid, {})
            for eid in proof.get("entity_ids", []) or []:
                if eid in work:
                    roles.add(eid)
        for eid in roles:
            bullets_by_role[eid] += 1
    family_coverage = []
    for family in families:
        ftags = set(family.get("tags", []))
        hit = sum(1 for p in proofs if ftags & set(p.get("tags", [])))
        family_coverage.append({"family": family.get("name"), "proofs": hit,
                                "gap": hit == 0})
    n_proofs, n_lines = len(proofs), len(lines)
    # Expanded roles: roles with at least one bullet on the resume. Roles
    # compressed to the Earlier line carry no bullets and do not count
    # against the minimum: the recommender asks whether each expanded role
    # can carry its share of a page, not whether history is fully expanded.
    expanded = {e: c for e, c in bullets_by_role.items() if c > 0}
    min_bullets = min(expanded.values()) if expanded else 0
    # Page target by projected fill, not volume. Years of experience are
    # reported as an informational prior only (5+ years points at two
    # pages, under 5 at one); the bank's projected fill casts the final
    # vote. Two pages are recommended only when the last page projects to
    # at least 85% of capacity, so the recommender never produces the
    # wispy second page the 65% density floor would still pass.
    complete_cards = _complete_story_cards(proofs)
    projected = _projected_chars(kb, complete_cards)
    last_page_fill = projected - PAGE_CAPACITY_CHARS
    total_years = sum(_entity_years(e) for e in work.values())
    prior_two = total_years >= RECOMMEND_YEARS_PRIOR
    if last_page_fill >= RECOMMEND_FILL_TARGET * PAGE_CAPACITY_CHARS:
        target = "READY-2PAGE"
    elif projected >= RECOMMEND_FILL_TARGET * PAGE_CAPACITY_CHARS:
        target = "READY-1PAGE"
    else:
        target = "LIGHT"
    years_prior = "READY-2PAGE" if prior_two else "READY-1PAGE"
    # Selected Impact is conditional: the section earns its page space only
    # when the buyer has 7+ years across work entities, or the resume runs
    # two pages. Years come from parseable entity date ranges; unparseable
    # dates contribute 0 and the READY-2PAGE branch carries the signal.
    return {
        "page_target": target,
        "years_prior": years_prior,
        "projected_chars": projected,
        "projected_pages": round(projected / PAGE_CAPACITY_CHARS, 2),
        "projected_last_page_fill_pct": round(100 * last_page_fill / PAGE_CAPACITY_CHARS, 1),
        "complete_story_cards": complete_cards,
        "proofs": n_proofs,
        "base_lines": n_lines,
        "bullets": len(bullets),
        "numbered_bullets": len(numbered),
        "number_density_pct": round(100 * len(numbered) / len(bullets), 1) if bullets else 0.0,
        "proofs_with_quotes": len(quoted),
        "numbered_proofs": len(numbered_proofs),
        "numbered_proofs_with_quotes": len(numbered_quoted),
        "bullets_per_role": {entities[e].get("name", e): c
                             for e, c in bullets_by_role.items()},
        "family_coverage": family_coverage,
        "total_years": total_years,
        "selected_impact_eligible": total_years >= 7 or target == "READY-2PAGE",
    }


def cmd_kb_readiness(kb_path: str, families_path: str | None = None,
                     for_build: bool = False) -> int:
    """Structural readiness gate plus page-target recommender.

    Hard gate (exit 1): every employer/venture has >= 1 proof, the most
    recent role is covered, frozen contact lines exist, a profile section
    exists, no duplicate proofs. With for_build=True (first baseline build),
    the three base_lines-derived checks are skipped: they are the build's own
    outputs and can never pass before the first build. No volume thresholds:
    hard numbers plus "add 2-3 quantified achievements" prompts are a
    confabulation machine.

    Advisory signals (reported, never blocking): page target
    (READY-2PAGE / READY-1PAGE / LIGHT), chosen by projected fill: years of
    experience are reported as an informational prior only (5+ years points
    at two pages, under 5 at one), and the bank's projected fill casts the
    final vote — two pages only when the last page projects to >=85% of
    template capacity, whatever the years; number density, quote quality,
    skill-tag coverage against an optional families file
    ({"families": [{"name": ..., "tags": [...]}]}), and selected_impact_eligible
    (true when the buyer has 7+ years across work entities, or the page
    target is READY-2PAGE). LIGHT permits one-page tailoring; record the
    warning in the tailoring receipt.
    """
    kb = _load(kb_path)
    try:
        validate_kb(kb)
    except GateFailure as exc:
        raise GateFailure(f"readiness: career profile failed validation: {exc}")
    problems = _readiness_problems(kb, for_build=for_build)
    if problems:
        for problem in problems:
            print(f"readiness: {problem}", file=sys.stderr)
        blocked = "the baseline build" if for_build else "tailoring"
        raise GateFailure(
            f"readiness: STRUCTURAL FAIL ({len(problems)} problem(s)); "
            f"{blocked} is blocked until these are fixed")
    families: list[dict] = []
    if families_path:
        families_data = _load(families_path)
        families = families_data.get("families", [])
        if not isinstance(families, list):
            raise GateFailure("readiness: families file must hold a list")
    signals = _readiness_signals(kb, families)
    print(json.dumps({"readiness": "PASS", **signals}, indent=1))
    if signals["page_target"] == "LIGHT":
        print("readiness: LIGHT: thin profile; one-page tailoring is permitted, "
              "but record this warning in the tailoring receipt", file=sys.stderr)
    return 0


def cmd_cap_growth(role_path: str, edits_path: str) -> int:
    role = _load(role_path)
    with open(edits_path, encoding="utf-8") as fh:
        edits = json.load(fh)
    # Accept the full wording object too: the resume-tailor skill saves
    # {"headline": ..., "edits": [...]}, and passing that file directly
    # used to crash with "string indices must be integers".
    if isinstance(edits, dict):
        edits = edits.get("edits", [])
    print(json.dumps(cap_word_growth(role, edits), indent=1))
    return 0


def cmd_check_growth(role_path: str, edits_path: str) -> int:
    """Fail loudly when the two-sided word-growth cap is breached.

    cap-growth repairs (drops the fattest edits); check-growth is the gate.
    Run it after validate-wording; on failure, drop an edit and re-run.
    """
    role = _load(role_path)
    with open(edits_path, encoding="utf-8") as fh:
        edits = json.load(fh)
    if isinstance(edits, dict):
        edits = edits.get("edits", [])
    try:
        validate_growth(role, edits)
    except GateFailure as exc:
        print(f"GATE FAILURE: {exc}", file=sys.stderr)
        return 1
    print("growth: PASS")
    return 0


def _sha_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _artifact_hashes(html: str, pdf: str, bank: str, role: str,
                     wording: str) -> dict[str, str]:
    return {
        "html_sha256": _sha_file(html),
        "pdf_sha256": _sha_file(pdf),
        "bank_sha256": _sha_file(bank),
        "role_sha256": _sha_file(role),
        "wording_sha256": _sha_file(wording),
    }


def cmd_review_receipt(review_path: str, html: str, pdf: str, bank: str,
                       role: str, wording: str, out_path: str) -> int:
    """Write the review receipt binding the review to the exact artifacts.

    review JSON: {"reviewer": "main-agent", "verdict": "APPROVED"|"SEND_BACK",
                  "checks": {"jd_story_fit": true, ...}} (the ten canonical
    check names from REQUIRED_REVIEW_CHECKS).
    Ported from the production review binding: the review carries the
    sha256 of the package, HTML, PDF, bank, and posting. Any edit after
    review invalidates it; verify-review catches the drift. An APPROVED
    verdict is only written when every one of the ten checks is affirmed
    true; a review missing any check is rejected here, not bound.
    """
    review = _load(review_path)
    reviewer = review.get("reviewer", "")
    if not reviewer or not isinstance(reviewer, str):
        raise GateFailure("review-receipt: reviewer identity is required")
    verdict = review.get("verdict")
    if verdict not in ("APPROVED", "SEND_BACK"):
        raise GateFailure('review-receipt: verdict must be "APPROVED" or "SEND_BACK"')
    checks = review.get("checks", {})
    if not isinstance(checks, dict):
        raise GateFailure("review-receipt: checks must be an object")
    if verdict == "APPROVED":
        for check in REQUIRED_REVIEW_CHECKS:
            if checks.get(check) is not True:
                raise GateFailure(
                    "review-receipt: an APPROVED review must affirm all ten "
                    f"review checks true; missing or not true: {check}")
    receipt = {
        "schema_version": 1,
        "gate_version": SCHEMA_VERSION,
        "reviewer": reviewer,
        "verdict": verdict,
        "checks": checks,
        "artifacts": _artifact_hashes(html, pdf, bank, role, wording),
    }
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(receipt, fh, indent=2)
    print(f"review-receipt: wrote {out_path}")
    return 0


def cmd_verify_review(receipt_path: str, html: str, pdf: str, bank: str,
                      role: str, wording: str) -> int:
    """Re-check a review receipt against the current artifact bytes.

    Fails when any bound hash drifted (an edit happened after review) or,
    for an APPROVED verdict, when any required review check is missing or
    not affirmed true. A review is not valid unless this passes.
    """
    receipt = _load(receipt_path)
    expected = _artifact_hashes(html, pdf, bank, role, wording)
    problems = []
    artifacts = receipt.get("artifacts", {})
    for key, value in expected.items():
        if artifacts.get(key) != value:
            problems.append(f"review binding missing or stale: {key}")
    if receipt.get("verdict") == "APPROVED":
        checks = receipt.get("checks", {})
        for check in REQUIRED_REVIEW_CHECKS:
            if checks.get(check) is not True:
                problems.append(f"review check not affirmed: {check}")
    if problems:
        for problem in problems:
            print(f"verify-review: {problem}", file=sys.stderr)
        return 1
    print("verify-review: PASS (review is bound to the exact artifacts)")
    return 0


def cmd_tailoring_receipt(role_path: str, bank_path: str, wording_path: str,
                          receipt_path: str) -> int:
    """Verify the tailoring receipt, ported from verify_tailoring_receipt.

    The skill writes receipt JSON: {"gate_version": 1, "bank_sha256": "...",
    "items": [{"line_id": ..., "resume_line": ..., "jd_requirement_quote": ...,
    "tailoring_reason": ..., "career_evidence": [...]}, ...]}. The receipt is
    bound to the exact gate code (gate_version) and the exact bank bytes
    (bank_sha256) it was checked against, so any reviewer can reproduce the
    pass. For every changed claim the receipt must prove: the resume line
    matches the validated wording byte-exactly, the JD quote appears
    byte-exact in the posting (and in the bank term's quote when the bank
    carries one), the reason is specific (>=12 chars), and the cited
    evidence matches the claim's verified proof sources.
    """
    role, bank, wording = (_load(role_path), _load(bank_path),
                           _load(wording_path))
    receipt_data = _load(receipt_path)
    if not isinstance(receipt_data, dict):
        raise GateFailure(
            "tailoring-receipt: receipt must be an object holding gate_version, "
            "bank_sha256, and items")
    if receipt_data.get("gate_version") != SCHEMA_VERSION:
        raise GateFailure(
            "tailoring-receipt: receipt must record gate_version 1 (the "
            "bank_gate SCHEMA_VERSION), so any reviewer can reproduce this pass")
    if receipt_data.get("bank_sha256") != _sha_file(bank_path):
        raise GateFailure(
            "tailoring-receipt: bank_sha256 does not match bank.json; the "
            "receipt is bound to the exact bank bytes it was checked against")
    items = receipt_data.get("items")
    if not isinstance(items, list) or not items:
        raise GateFailure("tailoring-receipt: receipt must hold a non-empty list")
    posting = role.get("posting", "")
    if not posting:
        raise GateFailure("tailoring-receipt: role.json needs the posting text")
    try:
        clean, numeric_bad = validate_wording(role, bank, wording)
    except GateFailure as exc:
        raise GateFailure(f"tailoring-receipt: wording invalid: {exc}")
    if numeric_bad:
        raise GateFailure(
            "tailoring-receipt: repair numeric offenders before writing the receipt")
    claim_map = {e["line_id"]: e for e in clean}
    bank_terms = {t["requirement_id"]: t for t in bank.get("terms", [])}
    problems = []
    seen: set[str] = set()
    for index, item in enumerate(items, 1):
        if not isinstance(item, dict):
            problems.append(f"tailoring_receipt item {index} must be an object")
            continue
        line_id = item.get("line_id")
        if line_id not in claim_map:
            problems.append(
                f"tailoring_receipt item {index} is not a changed claim: {line_id}")
            continue
        if line_id in seen:
            problems.append(f"tailoring_receipt repeats line_id: {line_id}")
            continue
        seen.add(line_id)
        edit = claim_map[line_id]
        if item.get("resume_line") != edit.get("replacement"):
            problems.append(
                f"tailoring_receipt resume_line mismatch: {line_id}")
        jd_quote = item.get("jd_requirement_quote")
        if not isinstance(jd_quote, str) or jd_quote not in posting:
            problems.append(
                f"tailoring_receipt JD quote is not byte-exact in the posting: {line_id}")
        else:
            # When a claimed bank term carries a quote, the receipt's quote
            # must be byte-exact against it too, mirroring production.
            for rid in edit.get("requirement_ids", []):
                term_quote = bank_terms.get(rid, {}).get("quote")
                if isinstance(term_quote, str) and jd_quote != term_quote:
                    problems.append(
                        f"tailoring_receipt JD quote is not byte-exact in the "
                        f"bank term {rid}: {line_id}")
        reason = item.get("tailoring_reason")
        if not isinstance(reason, str) or len(reason.strip()) < 12:
            problems.append(
                f"tailoring_receipt needs a specific tailoring_reason: {line_id}")
        evidence = item.get("career_evidence")
        if evidence != edit.get("proof_ids") or not evidence:
            problems.append(
                f"tailoring_receipt career_evidence must match the verified "
                f"claim sources: {line_id}")
    missing = sorted(set(claim_map) - seen)
    if missing:
        problems.append(
            f"tailoring_receipt missing changed claims: {', '.join(missing)}")
    if problems:
        for problem in problems:
            print(f"tailoring-receipt: {problem}", file=sys.stderr)
        return 1
    print(f"tailoring-receipt: PASS ({len(items)} changed claims proven)")
    return 0


_KNOCKOUT_YEARS = re.compile(
    r"(\d{1,2})\s*\+?\s*(?:to\s*\d{1,2}\s*)?(?:or\s+more\s+)?year", re.I)
_KNOCKOUT_TOOLS = ("netsuite", "sap", "oracle", "hyperion", "anaplan",
                   "tableau", "power bi", "salesforce", "workday",
                   "python", "sql", "adaptive")
_KNOCKOUT_CREDENTIAL = re.compile(
    r"\b(cpa|cma|cfa|mba|ca\b|acca|cima|p\.?eng|pmp|cscp|cphr|"
    r"chartered\s+(?:accountant|financial\s+analyst))\b", re.I)
_KNOCKOUT_AUTH = re.compile(
    r"\b(work\s+authoriz\w+|legally\s+(?:authorized|entitled|eligible)|"
    r"eligible\s+to\s+work|work\s+permit|visa\s+sponsorship|"
    r"security\s+clearance)\b", re.I)
_KNOCKOUT_LOCATION = re.compile(
    r"\b(must\s+(?:be\s+(?:located|based)|reside|live)|relocat\w+|"
    r"\d\s*days?\s+(?:per\s+week\s+)?in\s+(?:the\s+)?office|"
    r"in[\s-]office\s+\d|onsite\s+\d)\b", re.I)
_KNOCKOUT_OPTIONAL = re.compile(
    r"\b(plus|asset|desirable|preferred|nice\s+to\s+have|"
    r"an\s+advantage|considered)\b", re.I)


def cmd_knockout(role_path: str, bank_path: str,
                 config_path: str | None = None) -> int:
    """Deterministic JD knockout gates, ported from resume-jd-match.

    Extracts knockout-shaped requirements from the posting and rules on
    each: "N+ years <tool>" against the bank's evidence text, credentials
    (CPA/CFA/...) against the evidence text, work authorization and
    location rules as read-this. Every verdict is a number comparison or
    a literal presence check, so the same bytes always produce the same
    list. Anything NOT MET fails the gate: mark the role do_not_pursue
    and do not tailor. Anything the rules cannot decide is "read-this"
    for the agent, never a quiet pass.
    """
    role, bank = _load(role_path), _load(bank_path)
    posting = role.get("posting", "")
    evidence_text = " ".join(
        e.get("text", "") for e in role.get("evidence", [])).lower()
    years_exp = bank.get("years_experience")
    if years_exp is None and config_path:
        years_exp = (_load(config_path).get("profile") or {}).get(
            "years_experience")
    gates = []
    seen: set[str] = set()
    for raw in re.split(r"(?<=[.;:!?])\s+|\n", posting):
        s = " ".join(raw.split())
        if not s or len(s) > 400 or s in seen:
            continue
        m = _KNOCKOUT_YEARS.search(s)
        if m:
            seen.add(s)
            n = int(m.group(1))
            tail = s[m.end():].lower()
            tool = next((t for t in _KNOCKOUT_TOOLS
                         if t in tail or t in s.lower()[:m.start()]), None)
            if tool:
                verdict = "met" if tool in evidence_text else "NOT MET"
                gates.append({"requirement": f"{n}+ years {tool}",
                              "verdict": verdict, "jd_sentence": s})
            else:
                if years_exp is None:
                    verdict = "read-this"
                else:
                    verdict = "met" if n <= years_exp else "NOT MET"
                gates.append({"requirement": f"{n}+ years experience",
                              "verdict": verdict, "jd_sentence": s})
            continue
        m = _KNOCKOUT_CREDENTIAL.search(s)
        if m:
            seen.add(s)
            cred = m.group(1).lower()
            optional = bool(_KNOCKOUT_OPTIONAL.search(s))
            verdict = ("met" if cred in evidence_text
                       else "optional, not held" if optional else "NOT MET")
            gates.append({"requirement": cred.upper(), "verdict": verdict,
                          "jd_sentence": s})
            continue
        if _KNOCKOUT_AUTH.search(s):
            seen.add(s)
            gates.append({"requirement": "work authorization",
                          "verdict": "read-this", "jd_sentence": s})
            continue
        if _KNOCKOUT_LOCATION.search(s):
            seen.add(s)
            gates.append({"requirement": "location or onsite",
                          "verdict": "read-this", "jd_sentence": s})
    print(json.dumps({"knockout_gates": gates}, indent=1))
    failed = [g for g in gates if g["verdict"] == "NOT MET"]
    if failed:
        print(f"knockout: FAIL ({len(failed)} hard requirement(s) not met; "
              "mark do_not_pursue, no tailoring)", file=sys.stderr)
        return 1
    print("knockout: PASS")
    return 0


def _seat_slug(employer: str, title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", f"{employer}-{title}".lower()).strip("-")


def cmd_seat_check(applications_dir: str, employer: str, title: str,
                   force: bool = False) -> int:
    """Duplicate-seat guard: refuse to build a second tailored package for
    a seat that already has one, mirroring the production protected
    duplicate check. A staged package (no submission receipt) is resumed,
    not rebuilt; a submitted one is only rebuilt deliberately with
    --force."""
    slug = _seat_slug(employer, title)
    path = os.path.join(applications_dir, slug)
    if not os.path.isdir(path):
        print(f"seat-check: PASS ({slug})")
        return 0
    if os.path.isfile(os.path.join(path, "receipt.json")) and not force:
        print(f"seat-check: FAIL: submitted package already exists at {path}; "
              "refusing a second package for the same seat "
              "(pass --force to rebuild deliberately)", file=sys.stderr)
        return 1
    if os.path.isfile(os.path.join(path, "receipt.json")):
        print(f"seat-check: PASS ({slug}; --force: deliberate rebuild)")
        return 0
    print(f"seat-check: PASS ({slug}; staged package exists, resume from it)")
    return 0


def _run(cmd: str, fn, *args):
    """Run a gate; on any failure print the plain-language explanation.

    The buyer is not technical: the mechanical message names the code, the
    plain line names what to do next.
    """
    try:
        rc = fn(*args)
    except GateFailure as exc:
        print(f"GATE FAILURE: {exc}", file=sys.stderr)
        rc = 1
    except (OSError, json.JSONDecodeError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if rc != 0:
        plain = _PLAIN.get(cmd)
        if plain:
            print(plain, file=sys.stderr)
    return rc


def _density_argv(*rest: str) -> int:
    if len(rest) == 3 and rest[1] == "--override":
        return cmd_check_density(rest[0], override=rest[2])
    if len(rest) == 1:
        return cmd_check_density(rest[0])
    raise GateFailure('check-density: usage: check-density resume.pdf [--override "reason"]')


def _seat_check_argv(*rest: str) -> int:
    if len(rest) == 4:
        return cmd_seat_check(rest[0], rest[1], rest[2], force=(rest[3] == "--force"))
    if len(rest) == 3:
        return cmd_seat_check(*rest)
    raise GateFailure("seat-check: usage: seat-check applications_dir employer title [--force]")


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__.strip().split("\n\n")[-1], file=sys.stderr)
        return 2
    cmd = argv[1]
    rest = argv[2:]
    if cmd == "validate-bank" and len(rest) == 2:
        return _run(cmd, cmd_validate_bank, *rest)
    if cmd == "validate-wording" and len(rest) == 3:
        return _run(cmd, cmd_validate_wording, *rest)
    if cmd == "cap-growth" and len(rest) == 2:
        return _run(cmd, cmd_cap_growth, *rest)
    if cmd == "validate-kb" and len(rest) in (1, 2):
        return _run(cmd, cmd_validate_kb, rest[0], rest[1] if len(rest) == 2 else None)
    if cmd == "check-banned" and len(rest) == 2:
        return _run(cmd, cmd_check_banned, *rest)
    if cmd == "check-banned-render" and len(rest) == 2:
        return _run(cmd, cmd_check_banned_render, *rest)
    if cmd == "check-growth" and len(rest) == 2:
        return _run(cmd, cmd_check_growth, *rest)
    if cmd == "review-receipt" and len(rest) == 7:
        return _run(cmd, cmd_review_receipt, *rest)
    if cmd == "verify-review" and len(rest) == 6:
        return _run(cmd, cmd_verify_review, *rest)
    if cmd == "tailoring-receipt" and len(rest) == 4:
        return _run(cmd, cmd_tailoring_receipt, *rest)
    if cmd == "knockout" and len(rest) in (2, 3):
        return _run(cmd, cmd_knockout, rest[0], rest[1],
                    rest[2] if len(rest) == 3 else None)
    if cmd == "seat-check" and len(rest) in (3, 4):
        return _run(cmd, _seat_check_argv, *rest)
    if cmd == "check-density":
        return _run(cmd, _density_argv, *rest)
    if cmd == "kb-readiness" and len(rest) in (1, 2, 3):
        for_build = "--for-build" in rest
        args = [r for r in rest if r != "--for-build"]
        return _run(cmd, cmd_kb_readiness, args[0],
                    args[1] if len(args) > 1 else None, for_build)
    print(f"unknown command: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
