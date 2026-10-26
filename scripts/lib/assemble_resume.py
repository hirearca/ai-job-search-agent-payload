#!/usr/bin/env python3
"""assemble_resume.py: resume-tailor step 8 HTML assembly.

Usage:
    python3 scripts/lib/assemble_resume.py <application-dir> [--baseline PATH] [--out PATH]

Applies the approved edits in <application-dir>/wording.json to the
locked baseline HTML and writes tailored-resume.html. It does the
mechanical part only:

  1. For each edit, look up the line's original text in role.json
     (base_lines, by line_id).
  2. Find that text in the baseline HTML as a whole element body
     (">text</"), trying the raw form, the HTML-escaped forms
     (&amp; &lt; &gt; &quot; &#x27; &#39;), and typographic quote
     variants (straight ' and " against curly U+2018/U+2019 and
     U+201C/U+201D, and back). The evidence bank and the baseline HTML
     are produced by different passes and legitimately differ in quote
     typography (e.g. bank "company's" vs baseline "company's" with a
     curly apostrophe); that difference alone must never fail assembly.
     The exactly-one-hit rule still applies across all forms combined.
  3. Replace it with the edit's replacement, escaped the way the
     baseline escapes text.
  4. Put the wording headline in the masthead positioning line
     (<p class="target">). The headline is stored as written; the
     renderer uppercases p.target at PDF time (render_resume.py), which
     is how the "rendered uppercase" rule in SKILL.md is met. An empty
     headline keeps the baseline positioning line (SKILL.md rule).

Fails loudly (exit 1, names the line_id) when a line's text is found
zero times or more than once, when an edit targets an unknown or frozen
line, or when the masthead line is missing or duplicated. Never guesses.

It does NOT do the Selected Impact reorder/swap: that stays a judgment
call for the agent, after this script runs.

Defaults by convention:
    --baseline  <kit-root>/resume/base-resume.html, where kit-root is two
                levels above the application dir (applications/<id>/)
    --out       <application-dir>/tailored-resume.html

Exit 0 = written and self-checked. Exit 1 = assembly refused. Exit 2 = bad
arguments or unreadable input.
"""
import argparse
import html
import json
import os
import sys
import tempfile

EM_DASH = "\u2014"


def die(msg, code=1):
    print(f"assemble_resume: FAIL: {msg}", file=sys.stderr)
    sys.exit(code)


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        die(f"cannot read {path}: {e}", 2)


CURLY_TO_STRAIGHT = {
    "\u2018": "'", "\u2019": "'", "\u02bc": "'",
    "\u201c": '"', "\u201d": '"',
}
STRAIGHT_TO_CURLY_APOS = {"'": "\u2019"}


def _swap(text, table):
    return "".join(table.get(ch, ch) for ch in text)


def punctuation_variants(text):
    """Quote-typography variants of a line's text.

    The bank (extraction output) and the baseline HTML (resume-builder
    output) are written by different passes and may store the same line
    with straight or curly quotes/apostrophes. All variants are tried;
    the caller still requires exactly one hit across every form.
    """
    variants = [
        text,
        _swap(text, CURLY_TO_STRAIGHT),
        _swap(text, STRAIGHT_TO_CURLY_APOS),
        _swap(_swap(text, CURLY_TO_STRAIGHT), STRAIGHT_TO_CURLY_APOS),
    ]
    return list(dict.fromkeys(variants))


def text_forms(text):
    """Every form the baseline might store a line's text in: each
    punctuation variant, raw and in each HTML-escaped form."""
    forms = []
    for variant in punctuation_variants(text):
        forms += [
            variant,
            html.escape(variant, quote=False),
            html.escape(variant, quote=True),
            html.escape(variant, quote=True).replace("&#x27;", "&#39;"),
        ]
    return list(dict.fromkeys(forms))


def baseline_escaper(baseline):
    """Escape new text the same way the baseline escapes its text."""
    def esc(text):
        out = html.escape(text, quote=False)
        if "&quot;" in baseline:
            out = out.replace('"', "&quot;")
        if "&#x27;" in baseline:
            out = out.replace("'", "&#x27;")
        elif "&#39;" in baseline:
            out = out.replace("'", "&#39;")
        return out
    return esc


def find_element_body(doc, text, label):
    """Return (start, end) of the one element body equal to text.

    Matches ">body</" so a line's text cannot hit a prefix of a longer
    line. Zero hits or more than one hit, across all forms, is fatal.
    """
    hits = []
    for form in text_forms(text):
        needle = ">" + form + "</"
        i = doc.find(needle)
        while i != -1:
            hits.append((i + 1, i + 1 + len(form)))
            i = doc.find(needle, i + 1)
    hits = sorted(set(hits))
    if len(hits) != 1:
        loose = sum(doc.count(f) for f in text_forms(text))
        extra = f" ({loose} loose substring hit(s))" if loose and not hits else ""
        die(f"{label}: original text found {len(hits)} times as a whole "
            f"element in the baseline, need exactly 1{extra}: {text[:80]!r}")
    return hits[0]


def find_target_line(doc):
    open_tag = '<p class="target">'
    n = doc.count(open_tag)
    if n != 1:
        die(f'headline: found {n} <p class="target"> masthead lines in the '
            f"baseline, need exactly 1")
    start = doc.index(open_tag) + len(open_tag)
    end = doc.find("</p>", start)
    if end == -1:
        die('headline: <p class="target"> is not closed in the baseline')
    return start, end


def main():
    ap = argparse.ArgumentParser(description="Assemble tailored-resume.html "
                                 "from the baseline and wording.json edits.")
    ap.add_argument("app_dir", help="application dir holding role.json and wording.json")
    ap.add_argument("--baseline", help="baseline HTML (default: <kit-root>/resume/base-resume.html)")
    ap.add_argument("--out", help="output path (default: <app-dir>/tailored-resume.html)")
    args = ap.parse_args()

    app_dir = os.path.abspath(args.app_dir)
    baseline_path = args.baseline or os.path.join(
        os.path.dirname(os.path.dirname(app_dir)), "resume", "base-resume.html")
    out_path = args.out or os.path.join(app_dir, "tailored-resume.html")

    role = load_json(os.path.join(app_dir, "role.json"))
    wording = load_json(os.path.join(app_dir, "wording.json"))
    try:
        with open(baseline_path, encoding="utf-8") as f:
            baseline = f.read()
    except OSError as e:
        die(f"cannot read baseline {baseline_path}: {e}", 2)

    lines = {b["line_id"]: b for b in role.get("base_lines", [])}
    if not lines:
        die("role.json has no base_lines")
    edits = wording.get("edits")
    if not isinstance(edits, list):
        die("wording.json has no edits list")

    esc = baseline_escaper(baseline)
    spans = []  # (start, end, new_body, label)
    seen = set()
    for edit in edits:
        lid = edit.get("line_id")
        new = edit.get("replacement")
        if lid in seen:
            die(f"{lid}: edited more than once in wording.json")
        seen.add(lid)
        if lid not in lines:
            die(f"{lid}: not a line_id in role.json base_lines")
        if lines[lid].get("frozen"):
            die(f"{lid}: is frozen and may not be edited")
        if not isinstance(new, str) or not new.strip():
            die(f"{lid}: empty replacement")
        start, end = find_element_body(baseline, lines[lid]["text"], lid)
        spans.append((start, end, esc(new), lid))

    headline = (wording.get("headline") or "").strip()
    if headline:
        start, end = find_target_line(baseline)
        spans.append((start, end, esc(headline), "headline"))

    # Every lookup ran against the untouched baseline; now refuse overlaps
    # and splice back to front so earlier offsets stay valid.
    spans.sort()
    for a, b in zip(spans, spans[1:]):
        if b[0] < a[1]:
            die(f"{a[3]} and {b[3]} resolve to overlapping text in the baseline")
    doc = baseline
    for start, end, body, _ in reversed(spans):
        doc = doc[:start] + body + doc[end:]

    # SELECTED IMPACT REORDER/SWAP GOES HERE, BUT NOT IN THIS SCRIPT.
    # Step 8's Selected Impact swap (first two bullets prove the top two
    # step-2c priorities; swap in pre-approved pool lines) is a judgment
    # call the agent makes by hand on the written file, after this runs.
    # The block is left exactly in baseline order.

    # Self-check: every new body landed exactly once.
    for _, _, body, label in spans:
        if doc.count(">" + body + "</") != 1:
            die(f"{label}: replacement does not appear exactly once in the output")

    out_dir = os.path.dirname(os.path.abspath(out_path))
    fd, tmp = tempfile.mkstemp(dir=out_dir, prefix=".tailored-", suffix=".html")
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
        f.write(doc)
    os.replace(tmp, out_path)

    for label, text in [("headline", headline)] + [(e["line_id"], e["replacement"]) for e in edits]:
        if EM_DASH in text:
            print(f"assemble_resume: WARN: {label} contains an em dash; the PDF "
                  f"renders it as '-'. Kit style is no em dashes: fix the wording, "
                  f"not this file.", file=sys.stderr)
    applied = [s[3] for s in spans if s[3] != "headline"]
    print(f"assemble_resume: OK: {len(applied)} edit(s) applied "
          f"({', '.join(sorted(applied, key=lambda x: int(x[1:]) if x[1:].isdigit() else 0))})"
          f"{', headline set' if headline else ', baseline headline kept'} -> {out_path}")
    print("assemble_resume: NEXT: do the Selected Impact swap by hand (step 8), "
          "then render the PDF.", file=sys.stderr)


if __name__ == "__main__":
    main()
