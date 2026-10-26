#!/bin/bash
# test-assemble-resume.sh - self-test of scripts/lib/assemble_resume.py.
# Part 1 runs on synthetic fixtures (any machine). Part 2 is a regression
# check against a known-good run (the Proof application, li-4475013973):
# it copies the fixtures into a temp dir, so the real application dir is
# only ever read. Part 2 is skipped when the fixtures are absent.
# Run from the kit root:  bash scripts/test-assemble-resume.sh
# Override the regression fixtures:  PROOF_APP=/path/to/applications/li-4475013973
# Exit 0 = assembly behaves. Any failure prints what broke.
set -u
KIT="$(cd "$(dirname "$0")/.." && pwd)"
ASM="$KIT/scripts/lib/assemble_resume.py"
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
pass=0; fail=0
ok()   { pass=$((pass+1)); echo "PASS: $1"; }
bad()  { fail=$((fail+1)); echo "FAIL: $1"; }

# ---- Part 1: synthetic fixtures -------------------------------------------
# Kit layout: $T/kit/resume/base-resume.html, $T/kit/applications/a1/
mkdir -p "$T/kit/resume" "$T/kit/applications/a1"
A="$T/kit/applications/a1"
cat > "$T/kit/resume/base-resume.html" <<'EOF'
<h1>Pat Doe</h1>
<p class="target">Finance &amp; Planning</p>
<p class="profile">Led FP&amp;A for a <b>$1B</b> unit.</p>
<ul>
<li>Built the model.</li>
<li>Built the model. Then scaled it.</li>
<li>Same line twice.</li>
<li>Same line twice.</li>
<li>Untouched line.</li>
<li>Owned the company’s reporting controls.</li>
<li>Reviewed the vendor's contracts.</li>
</ul>
<p class="role">Analyst | 2020 to 2022</p>
EOF
cat > "$A/role.json" <<'EOF'
{"base_lines": [
 {"line_id": "L1", "frozen": false, "text": "Built the model."},
 {"line_id": "L2", "frozen": false, "text": "Built the model. Then scaled it."},
 {"line_id": "L3", "frozen": false, "text": "Same line twice."},
 {"line_id": "L4", "frozen": false, "text": "Not in the HTML."},
 {"line_id": "L5", "frozen": true,  "text": "Analyst"},
 {"line_id": "L6", "frozen": false, "text": "Untouched line."},
 {"line_id": "L7", "frozen": false, "text": "Owned the company's reporting controls."},
 {"line_id": "L8", "frozen": false, "text": "Reviewed the vendor’s contracts."}
]}
EOF
word() { printf '%s' "$1" > "$A/wording.json"; }
run()  { python3 "$ASM" "$A" "$@" > "$T/stdout" 2> "$T/stderr"; }

# 1. Happy path: prefix-safe match, & escaped like the baseline, headline set.
word '{"headline": "Planning & Analytics Lead", "edits": [
 {"line_id": "L1", "replacement": "Built the P&L model."},
 {"line_id": "L2", "replacement": "Scaled the model to 3 units."}]}'
if run --out "$T/o1.html"; then
  grep -qx '<li>Built the P&amp;L model.</li>' "$T/o1.html" \
   && grep -qx '<li>Scaled the model to 3 units.</li>' "$T/o1.html" \
   && grep -qx '<p class="target">Planning &amp; Analytics Lead</p>' "$T/o1.html" \
   && grep -qx '<li>Untouched line.</li>' "$T/o1.html" \
    && ok "happy path: edits and headline applied, & escaped as &amp;" \
    || bad "happy path: output content wrong"
else bad "happy path: exited non-zero: $(cat "$T/stderr")"; fi

# 2. Default output path is <app-dir>/tailored-resume.html; baseline found by convention.
run && [ -f "$A/tailored-resume.html" ] && cmp -s "$A/tailored-resume.html" "$T/o1.html" \
  && ok "defaults: baseline by convention, output in app dir" \
  || bad "defaults: convention paths not used"

# 3. Zero matches fails loudly and names the line.
word '{"headline": "", "edits": [{"line_id": "L4", "replacement": "x y z"}]}'
run --out "$T/o3.html"; rc=$?
[ $rc -eq 1 ] && grep -q 'L4' "$T/stderr" && grep -q 'found 0 times' "$T/stderr" && [ ! -f "$T/o3.html" ] \
  && ok "zero matches: exit 1 naming L4, nothing written" \
  || bad "zero matches: rc=$rc stderr=$(cat "$T/stderr")"

# 4. Two matches fails loudly and names the line.
word '{"headline": "", "edits": [{"line_id": "L3", "replacement": "x y z"}]}'
run --out "$T/o4.html"; rc=$?
[ $rc -eq 1 ] && grep -q 'L3' "$T/stderr" && grep -q 'found 2 times' "$T/stderr" \
  && ok "duplicate matches: exit 1 naming L3" \
  || bad "duplicate matches: rc=$rc stderr=$(cat "$T/stderr")"

# 5. Frozen and unknown lines are refused.
word '{"headline": "", "edits": [{"line_id": "L5", "replacement": "Senior Analyst"}]}'
run --out "$T/o5.html"; rc=$?
[ $rc -eq 1 ] && grep -q 'L5.*frozen' "$T/stderr" && ok "frozen line refused" || bad "frozen line not refused (rc=$rc)"
word '{"headline": "", "edits": [{"line_id": "L99", "replacement": "x"}]}'
run --out "$T/o5b.html"; rc=$?
[ $rc -eq 1 ] && grep -q 'L99' "$T/stderr" && ok "unknown line_id refused" || bad "unknown line_id not refused (rc=$rc)"

# 6. Empty headline keeps the baseline masthead line.
word '{"headline": "", "edits": [{"line_id": "L6", "replacement": "Touched line."}]}'
run --out "$T/o6.html" && grep -qx '<p class="target">Finance &amp; Planning</p>' "$T/o6.html" \
  && ok "empty headline: baseline masthead kept" \
  || bad "empty headline: masthead changed or run failed"

# 7. An em dash is kept as written but warned about.
word '{"headline": "Planning \u2014 Analytics", "edits": []}'
run --out "$T/o7.html" && grep -q 'em dash' "$T/stderr" \
  && ok "em dash: warned on stderr" \
  || bad "em dash: no warning"

# 8. Quote typography: bank straight vs baseline curly, and the reverse,
#    must both assemble (dogfood 2026-10-26: bank L25 "company's" straight
#    vs baseline curly failed assembly and forced a hand fix per role).
word '{"headline": "", "edits": [
 {"line_id": "L7", "replacement": "Owned the reporting controls."},
 {"line_id": "L8", "replacement": "Reviewed the vendor contracts."}]}'
if run --out "$T/o8.html"; then
  grep -qx '<li>Owned the reporting controls.</li>' "$T/o8.html" \
   && grep -qx '<li>Reviewed the vendor contracts.</li>' "$T/o8.html" \
    && ok "quote variants: straight/curly apostrophe mismatch still assembles" \
    || bad "quote variants: output content wrong"
else bad "quote variants: exited non-zero: $(cat "$T/stderr")"; fi

# ---- Part 2: regression against the Proof known-good run -------------------
# The known-good tailored-resume.html also carries the agent's manual
# Selected Impact reorder, which this script deliberately does not do. So
# a raw byte compare is the wrong check. Instead: (a) the Selected Impact
# block holds the same lines (as a multiset) in both, then (b) with the
# known-good's Selected Impact block spliced into our output, the whole
# file must match the known-good byte for byte.
PROOF_APP="${PROOF_APP:-$KIT/applications/li-4475013973}"
PROOF_BASE="$(dirname "$(dirname "$PROOF_APP")")/resume/base-resume.html"
if [ -f "$PROOF_APP/tailored-resume.html" ] && [ -f "$PROOF_APP/wording.json" ] \
   && [ -f "$PROOF_APP/role.json" ] && [ -f "$PROOF_BASE" ]; then
  P="$T/proof/applications/li-4475013973"
  mkdir -p "$P" "$T/proof/resume"
  cp "$PROOF_APP/role.json" "$PROOF_APP/wording.json" "$P/"
  cp "$PROOF_APP/tailored-resume.html" "$T/known-good.html"
  cp "$PROOF_BASE" "$T/proof/resume/base-resume.html"
  if python3 "$ASM" "$P" > "$T/stdout" 2> "$T/stderr"; then
    python3 - "$P/tailored-resume.html" "$T/known-good.html" <<'PY'
import sys
ours, good = (open(p, encoding="utf-8").read() for p in sys.argv[1:3])
def si_block(doc):
    start = doc.index("<h2>Selected Impact</h2>")
    end = doc.index("</ul>", start) + len("</ul>")
    return start, end
os_, oe = si_block(ours); gs, ge = si_block(good)
o_lines = sorted(ours[os_:oe].splitlines()); g_lines = sorted(good[gs:ge].splitlines())
if o_lines != g_lines:
    sys.exit("Selected Impact lines differ (not just reordered)")
if ours[:os_] + good[gs:ge] + ours[oe:] != good:
    sys.exit("output differs from known-good outside the Selected Impact order")
PY
    [ $? -eq 0 ] && ok "proof regression: byte-identical to known-good (Selected Impact order aside)" \
                 || bad "proof regression: mismatch (see message above)"
  else bad "proof regression: script failed: $(cat "$T/stderr")"; fi
else
  echo "SKIP: proof regression (no fixtures at $PROOF_APP)"
fi

echo "assemble-resume tests: $pass passed, $fail failed"
[ $fail -eq 0 ]
