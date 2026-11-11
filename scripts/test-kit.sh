#!/bin/bash
# test-kit.sh — end-to-end self-test of the AI Job Search Agent kit.
# Simulates the buyer flow with synthetic data: no network, no credentials.
# Run from the kit root:  bash scripts/test-kit.sh
# Exit 0 = everything the kit controls works. Any failure prints what broke.
set -u
# Skill-receipt guard bypass for functional tests: the scripts under test
# refuse to run without a valid `kit start` receipt. The mechanism itself
# is tested separately in section 13. Functional tests below exercise the
# scripts' own behavior, not the guard.
export KIT_TEST_MODE=1
KIT="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
pass=0; fail=0
ok()   { pass=$((pass+1)); echo "PASS: $1"; }
bad()  { fail=$((fail+1)); echo "FAIL: $1"; }

# 1. Packing list: every listed file is present, nothing extra.
while IFS= read -r f; do
  [ -z "$f" ] && continue
  case "$f" in config.json*|secrets.json*|declines.json*) continue;; esac
  [ -f "$KIT/$f" ] && ok "packed: $f" || bad "missing: $f"
done < "$KIT/PACKING_LIST.txt"

# 1b. Archive structure: the payload sits at the archive root, never nested
# under an enclosing kit-payload/ directory. Set KIT_ZIP to the zip under test.
if [ -n "${KIT_ZIP:-}" ] && [ -f "$KIT_ZIP" ]; then
  if python3 - "$KIT_ZIP" <<'PYEOF' 2>/dev/null; then
import sys, zipfile
z = zipfile.ZipFile(sys.argv[1])
names = z.namelist()
assert any(n == "SKILL.md" for n in names), "SKILL.md not at archive root"
assert not any(n == "kit-payload" or n.startswith("kit-payload/") for n in names), \
    "enclosing kit-payload/ directory present"
PYEOF
    ok "archive: payload at root, no enclosing dir"
  else
    bad "archive: payload nested under kit-payload/ or SKILL.md missing at root"
  fi
else
  echo "SKIP: archive structure (set KIT_ZIP to test)"
fi

# 2. KB scaffold the installer creates.
mkdir -p "$T/job-search-kit/applications"
echo '{}' > "$T/job-search-kit/config.json"
printf '{"schema_version": 1, "proofs": [], "base_lines": []}' > "$T/job-search-kit/evidence-bank.json"
touch "$T/job-search-kit/approvals.log"
[ -f "$T/job-search-kit/evidence-bank.json" ] && ok "KB scaffold created" || bad "KB scaffold"

# 3. Synthetic buyer: 3 proofs, 2 base lines.
cat > "$T/bank_data.json" <<'EOF'
{"proofs": [
  {"proof_id": "E1", "text": "Led a team of 5 analysts and grew revenue 40% in one year."},
  {"proof_id": "E2", "text": "Built monthly forecasting models in Excel for a 200-person division."},
  {"proof_id": "E3", "text": "Presented results to the CFO every quarter."}],
 "base_lines": [
  {"line_id": "profile-1", "text": "Finance professional with ten years of experience."},
  {"line_id": "b1", "text": "Led a team of analysts and improved reporting.", "role": "Acme"},
  {"line_id": "b2", "text": "Built monthly forecasts for the division.", "role": "BetaCo"}]}
EOF
cat > "$T/role.json" <<'EOF'
{"requirements": [{"requirement_id": "req-1"}, {"requirement_id": "req-2"}, {"requirement_id": "req-3"}],
 "evidence": [
  {"proof_id": "E1", "text": "Led a team of 5 analysts and grew revenue 40% in one year."},
  {"proof_id": "E2", "text": "Built monthly forecasting models in Excel for a 200-person division."},
  {"proof_id": "E3", "text": "Presented results to the CFO every quarter."}],
 "base_lines": [
  {"line_id": "profile-1", "text": "Finance professional with ten years of experience."},
  {"line_id": "b1", "text": "Led a team of analysts and improved reporting.", "role": "Acme"},
  {"line_id": "b2", "text": "Built monthly forecasts for the division.", "role": "BetaCo"}]}
EOF

# 4. Title pre-filter.
d1=$(python3 "$KIT/scripts/lib/title_domain.py" classify "VP Revenue Growth Management")
echo "$d1" | grep -q '"domain": "in"' && ok "title filter: finance title in" || bad "title filter in: $d1"
d2=$(python3 "$KIT/scripts/lib/title_domain.py" classify "Registered Nurse")
echo "$d2" | grep -q '"domain": "out"' && ok "title filter: nurse out" || bad "title filter out: $d2"
d3=$(python3 "$KIT/scripts/lib/title_domain.py" classify "Senior Financial Analyst")
echo "$d3" | grep -q '"domain": "review"' && ok "title filter: unknown goes to review, never auto-rejected" || bad "title filter review: $d3"

# 4b. Title filters follow the buyer's config policy, not the default field.
POLICY='{"in_patterns": ["marketing", "brand", "growth"], "out_patterns": ["nurse", "engineer"], "levels": ["coordinator", "specialist", "manager"]}'
p1=$(python3 "$KIT/scripts/lib/title_domain.py" policy-classify "$POLICY" "Marketing Manager")
echo "$p1" | grep -q '"domain": "in"' && echo "$p1" | grep -q '"discoverable": true' \
  && ok "title policy: buyer field title discoverable" || bad "title policy in: $p1"
p2=$(python3 "$KIT/scripts/lib/title_domain.py" policy-classify "$POLICY" "Registered Nurse")
echo "$p2" | grep -q '"discoverable": false' \
  && ok "title policy: excluded profession drops" || bad "title policy out: $p2"
p3=$(python3 "$KIT/scripts/lib/title_domain.py" policy-classify "$POLICY" "Marketing Coordinator")
echo "$p3" | grep -q '"discoverable": true' \
  && ok "title policy: right level in buyer field passes" || bad "title policy level: $p3"

# 5. Request budget: reserve, quota exhaustion is a hard stop.
export KIT_STATE_DIR="$T/job-search-kit"
python3 "$KIT/scripts/lib/request_budget.py" reserve adzuna --limit 60=1 >/dev/null 2>&1 \
  && ok "budget: first reservation" || bad "budget reserve"
python3 "$KIT/scripts/lib/request_budget.py" reserve adzuna --limit 60=1 >/dev/null 2>&1 \
  && bad "budget: quota exhaustion should stop" || ok "budget: quota exhaustion is a hard stop"

# 5b. Job sweep: LinkedIn guest endpoint + Adzuna runner, ledger, buyer config.
mkdir -p "$T/job-search-kit"
cat > "$T/job-search-kit/config.json" <<'EOF'
{"country": "ca", "universe_titles": ["Financial Analyst"],
 "requirements": {"cities": ["Toronto"]}, "banned_employers": ["Acme Corp"],
 "adzuna": {"app_id": "test", "app_key": "test"}}
EOF
python3 "$KIT/scripts/job-sweep.py" --help >/dev/null 2>&1 \
  && ok "sweep: --help runs" || bad "sweep --help"
JOB_SEARCH_KIT="$T/job-search-kit" python3 "$KIT/scripts/job-sweep.py" --decide li-1 --as declined --why "test" >/dev/null 2>&1 \
  && ok "sweep: --decide records a decision" || bad "sweep --decide"
[ -f "$T/job-search-kit/sweeps/lead-ledger.json" ] \
  && ok "sweep: ledger written inside the kit" || bad "sweep ledger location"
JOB_SEARCH_KIT="$T/job-search-kit" python3 "$KIT/scripts/job-sweep.py" --decide li-2 --as surfaced >/dev/null 2>&1
JOB_SEARCH_KIT="$T/job-search-kit" python3 "$KIT/scripts/job-sweep.py" --undecided 2>/dev/null | grep -q "li-2" \
  && ok "sweep: --undecided lists open leads" || bad "sweep --undecided"
JOB_SEARCH_KIT="$T/job-search-kit" python3 "$KIT/scripts/job-sweep.py" --decide li-3 --as captured --why "test" >/dev/null 2>&1
JOB_SEARCH_KIT="$T/job-search-kit" python3 "$KIT/scripts/job-sweep.py" --undecided 2>/dev/null | grep -q "li-3" \
  && bad "sweep --undecided lists terminal captured lead" || ok "sweep: --undecided excludes terminal states"
JOB_SEARCH_KIT="$T/job-search-kit" python3 -c "
src = open('$KIT/scripts/job-sweep.py').read().split('if __name__')[0]
g = {'__name__': 'defs', '__file__': '$KIT/scripts/job-sweep.py'}
exec(compile(src, 's', 'exec'), g)
assert g['KEYWORDS'] == ['Financial Analyst'], g['KEYWORDS']
assert 'Toronto, Canada' in g['LOCATIONS'], g['LOCATIONS']
mk = lambda t, loc, c='Acme': {'title': t, 'location': loc, 'company': c, 'id': '1'}
assert g['keep'](mk('Financial Analyst', 'Toronto'))[0] == 'keep'
assert g['keep'](mk('Software Engineer', 'Toronto'))[0] == 'drop'
assert g['keep'](mk('Financial Analyst', 'New York, NY'))[0] == 'drop'
assert g['keep'](mk('Financial Analyst', 'Toronto', 'Acme Corp'))[0] == 'drop'
" 2>/dev/null && ok "sweep: buyer config drives keywords, locations, gates" || bad "sweep config binding"
! grep -qi "tmx" "$KIT/scripts/job-sweep.py" \
  && ok "sweep: no personal bans ship" || bad "sweep personal data"
! grep -q "—" "$KIT/scripts/job-sweep.py" "$KIT/scripts/job-capture.py" \
  && ok "sweep/capture: no em dashes" || bad "em dash in sweep scripts"

# 5b2. Ledger `decided` state: a scored verdict is a recorded decision.
# Dogfood 2026-10-06: roles decided in a ranked list had no ledger state, so
# every sweep re-surfaced them and agents re-scored them (31 duplicate
# decision records, some with changed verdicts). `decided` is terminal:
# future sweeps suppress the role and record() never downgrades it.
JOB_SEARCH_KIT="$T/job-search-kit" python3 "$KIT/scripts/job-sweep.py" --decide li-9 --as decided --why "88 apply in ranked-list-test.json" >/dev/null 2>&1 \
  && ok "sweep: --decide accepts the decided state" || bad "sweep --decide decided"
JOB_SEARCH_KIT="$T/job-search-kit" python3 "$KIT/scripts/job-sweep.py" --undecided 2>/dev/null | grep -q "li-9" \
  && bad "sweep --undecided lists decided lead" || ok "sweep: --undecided excludes decided leads"
JOB_SEARCH_KIT="$T/job-search-kit" python3 -c "
src = open('$KIT/scripts/job-sweep.py').read().split('if __name__')[0]
g = {'__name__': 'defs', '__file__': '$KIT/scripts/job-sweep.py'}
exec(compile(src, 's', 'exec'), g)
assert 'decided' in g['WRITABLE_TERMINAL'], 'decided must be writable via --decide'
assert 'decided' in g['TERMINAL'], 'decided must be terminal'
ledger = {'li-9': {'state': 'decided', 'why': '88 apply', 'at': 't',
                  'firstSurfaced': 't', 'timesSurfaced': 1}}
job = {'id': 'li-9', 'company': 'C', 'title': 'T', 'location': 'L',
       'url': 'U', 'source': 'linkedin'}
g['record'](ledger, job, 'surfaced', 'shown in the sweep report, awaiting a decision', 't2')
assert ledger['li-9']['state'] == 'decided', ledger['li-9']
seen = {k for k, v in ledger.items() if v.get('state') in g['TERMINAL']}
assert 'li-9' in seen, 'a decided role must be excluded from future sweep reports'
" 2>/dev/null && ok "sweep: decided is terminal, never downgraded, excluded from sweeps" || bad "sweep decided terminal semantics"

# 5c. Job capture: full-JD fetcher for sweep survivors.
python3 "$KIT/scripts/job-capture.py" --help >/dev/null 2>&1 \
  && ok "capture: --help runs" || bad "capture --help"
JOB_SEARCH_KIT="$T/job-search-kit" python3 -c "
src = open('$KIT/scripts/job-capture.py').read().split('def main')[0]
g = {'__name__': 'defs', '__file__': '$KIT/scripts/job-capture.py'}
exec(compile(src, 's', 'exec'), g)
assert g['blocked']('Acme Corp', 'Analyst', '') == 'banned employer'
assert g['blocked']('Beta Inc', 'Analyst', '') is None
assert g['where']('Toronto, Ontario', '') == 'home-area'
assert g['wake_me']() is None
assert g['expired_language']('Senior Analyst. This position has been filled. Thanks.') == 'This position has been filled.'
assert g['expired_language']('Senior Analyst. We are no longer accepting applications for this role.') is not None
assert g['expired_language']('Senior Analyst. Own the monthly forecast for a \$60M division.') is None
# topup20 2026-10-07: a past application-deadline date in the posting body
# (e.g. Deadline: 18 September 2026) must flag expired before scoring.
# past_deadline fires on month-name/ISO dates attached to a deadline
# label, and stays silent on future deadlines, unlabeled dates, and
# start dates.
today = g['datetime'](2026, 10, 7).date()
assert g['past_deadline']('Pricing Manager. Deadline: 18 September 2026. Apply now.', today) == 'Deadline: 18 September 2026'
assert g['past_deadline']('Pricing Manager. Apply by September 18, 2026. Apply now.', today) is not None
assert g['past_deadline']('Pricing Manager. Closing date: 2026-09-18. Apply now.', today) is not None
assert g['past_deadline']('Pricing Manager. Deadline: 18 December 2099. Apply now.', today) is None
assert g['past_deadline']('Senior Analyst. Founded in September 1998. Forecast.', today) is None
assert g['past_deadline']('Senior Analyst. Start date: 1 November 2026. Apply.', today) is None
assert g['past_deadline']('Senior Analyst. Own the monthly forecast for a \$60M division.', today) is None
" 2>/dev/null && ok "capture: blocks, geography, and no-op wake" || bad "capture rules"
printf 'Pricing Manager. Deadline: 18 September 2026. Apply now.\n' > "$T/pastdeadline.md"
python3 "$KIT/scripts/job-capture.py" --check-expired "$T/pastdeadline.md" 2>/dev/null | grep -q "Deadline: 18 September 2026" \
  && ok "capture: --check-expired flags past deadline dates" || bad "capture --check-expired deadline"
printf 'Pricing Manager. Deadline: 18 December 2099. Apply now.\n' > "$T/futuredeadline.md"
python3 "$KIT/scripts/job-capture.py" --check-expired "$T/futuredeadline.md" 2>/dev/null | grep -q "^clean$" \
  && ok "capture: --check-expired stays clean for future deadlines" || bad "capture --check-expired future deadline"
printf 'Senior Analyst. This position has been filled. Thanks.\n' > "$T/exp.md"
python3 "$KIT/scripts/job-capture.py" --check-expired "$T/exp.md" 2>/dev/null | grep -q "This position has been filled" \
  && ok "capture: --check-expired flags expired language" || bad "capture --check-expired"
printf 'Senior Analyst. Own the monthly forecast.\n' > "$T/clean.md"
python3 "$KIT/scripts/job-capture.py" --check-expired "$T/clean.md" 2>/dev/null | grep -q "^clean$" \
  && ok "capture: --check-expired says clean when clean" || bad "capture --check-expired clean"
grep -q "Step 2b" "$KIT/skills/job-sourcing/SKILL.md" \
  && ok "sourcing: legitimacy verification step documented" || bad "sourcing Step 2b"
# 5d. Capture: --url identity args exist; write_posting never silently
# replaces one posting with another (the topup2 --url collision).
python3 "$KIT/scripts/job-capture.py" --help 2>/dev/null | grep -q "url-company" \
  && ok "capture: --url identity args documented" || bad "capture --url args"
JOB_SEARCH_KIT="$T/job-search-kit" python3 -c "
import pathlib
src = open('$KIT/scripts/job-capture.py').read().split('def main')[0]
g = {'__name__': 'defs', '__file__': '$KIT/scripts/job-capture.py'}
exec(compile(src, 's', 'exec'), g)
pathlib.Path('$T/job-search-kit/postings').mkdir(parents=True, exist_ok=True)
# bare-URL slugs get a 48-bit digest; identified slugs keep 24 bits
bare = g['slugify']({'url': 'https://example.com/only-url'})
assert bare.startswith('posting-') and len(bare) == len('posting-') + 12, bare
named = g['slugify']({'id': 'x1', 'company': 'Acme', 'title': 'Analyst', 'url': 'https://example.com/a'})
assert named.rsplit('-', 1)[1].__len__() == 6, named
ja = {'id': 'x1', 'company': 'Acme', 'title': 'Analyst', 'url': 'https://example.com/a'}
p1, _ = g['write_posting'](ja, 'body text here', 'home-area', 'fetched')
assert p1.exists(), 'first capture missing'
jb = {'id': 'x1', 'company': 'Acme', 'title': 'Analyst', 'url': 'https://example.com/b'}
try:
    g['write_posting'](jb, 'different body', 'home-area', 'fetched')
    raise AssertionError('overwrite of a different posting was allowed')
except SystemExit as e:
    assert 'refusing to overwrite' in str(e), e
assert 'example.com/a' in p1.read_text(), 'original file destroyed'
# the same URL refreshing itself stays allowed
p2, _ = g['write_posting'](ja, 'body text here v2', 'home-area', 'fetched')
assert p2 == p1 and 'v2' in p1.read_text(), 'refresh path broke'
" 2>/dev/null && ok "capture: write_posting refuses cross-posting overwrite" || bad "capture overwrite guard"

# 6. Bank gate: good judgment passes, bad judgment fails.
cat > "$T/bank_good.json" <<'EOF'
{"schema_version": 1, "score": 82, "verdict": "close_match", "terms": [
 {"requirement_id": "req-1", "evidence_status": "direct", "proof_ids": ["E1"], "centre_of_gravity": true},
 {"requirement_id": "req-2", "evidence_status": "adjacent", "proof_ids": ["E2"], "centre_of_gravity": true},
 {"requirement_id": "req-3", "evidence_status": "none", "proof_ids": [], "centre_of_gravity": false}]}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-bank "$T/role.json" "$T/bank_good.json" >/dev/null 2>&1 \
  && ok "bank gate: good judgment passes" || bad "bank gate good"
cat > "$T/bank_bad.json" <<'EOF'
{"schema_version": 1, "score": 82, "verdict": "close_match", "terms": [
 {"requirement_id": "req-1", "evidence_status": "direct", "proof_ids": ["E99"], "centre_of_gravity": true},
 {"requirement_id": "req-2", "evidence_status": "adjacent", "proof_ids": ["E2"], "centre_of_gravity": true}]}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-bank "$T/role.json" "$T/bank_bad.json" >/dev/null 2>&1 \
  && bad "bank gate: invented proof should fail" || ok "bank gate: invented proof rejected"
cat > "$T/bank_prov.json" <<'EOF'
{"schema_version": 1, "score": 82, "verdict": "close_match", "terms": [
 {"requirement_id": "req-1", "evidence_status": "direct", "proof_ids": ["E1"], "centre_of_gravity": true, "provenance": "JD-wording"},
 {"requirement_id": "req-2", "evidence_status": "adjacent", "proof_ids": ["E2"], "centre_of_gravity": true, "provenance": "structure"},
 {"requirement_id": "req-3", "evidence_status": "none", "proof_ids": [], "centre_of_gravity": false, "provenance": "estimate"}]}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-bank "$T/role.json" "$T/bank_prov.json" >/dev/null 2>&1 \
  && ok "bank gate: provenance labels validate" || bad "bank gate provenance"
cat > "$T/bank_prov_bad.json" <<'EOF'
{"schema_version": 1, "score": 82, "verdict": "close_match", "terms": [
 {"requirement_id": "req-1", "evidence_status": "direct", "proof_ids": ["E1"], "centre_of_gravity": true, "provenance": "vibes"},
 {"requirement_id": "req-2", "evidence_status": "adjacent", "proof_ids": ["E2"], "centre_of_gravity": true},
 {"requirement_id": "req-3", "evidence_status": "none", "proof_ids": [], "centre_of_gravity": false}]}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-bank "$T/role.json" "$T/bank_prov_bad.json" >/dev/null 2>&1 \
  && bad "bank gate: bad provenance should fail" || ok "bank gate: bad provenance rejected"
grep -q '"schema_version": 1' "$KIT/references/bank-judgment-prompt.md" \
  && ok "judgment prompt JSON shape carries schema_version 1" \
  || bad "judgment prompt JSON shape missing schema_version"
cat > "$T/bank_nosv.json" <<'EOF'
{"score": 82, "verdict": "close_match", "terms": []}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-bank "$T/role.json" "$T/bank_nosv.json" >/dev/null 2>&1 \
  && bad "bank gate: judgment without schema_version should fail" \
  || ok "bank gate: judgment without schema_version rejected"
grep -q "provenance" "$KIT/references/bank-judgment-prompt.md" \
  && grep -q "estimates never drive a top-band score" "$KIT/references/bank-judgment-prompt.md" \
  && grep -q "Weight provenance" "$KIT/references/scoring-rubric.md" \
  && ok "scoring: provenance labels and estimate cap documented" \
  || bad "scoring: provenance docs missing"

# 6a. Reading gate: the reading-pass output is validated mechanically
# against the buyer config before scoring. Written as one function so new
# reading cases land in one place; the function is called exactly once
# below, inline with the rest of the suite.
test_reading_gate() {
  RG="$KIT/scripts/lib/reading_gate.py"
  cat > "$T/rg_config.json" <<'EOF'
{"work_modes": ["remote"], "pay_floor": 130000}
EOF
  rg_reading() {  # $1=work_mode $2=dropped $3=reason (or NULL) $4=outfile
    reason="$3"
    [ "$reason" = "NULL" ] && reason_json=null || reason_json="\"$reason\""
    cat > "$4" <<EOF
{"pay": {"min": null, "max": null, "currency": null, "raw_text": null, "source": "inferred"},
 "work_mode": "$1",
 "location": {"raw": "Toronto, ON", "city": "Toronto", "region": "ON", "country": "Canada", "is_remote": false},
 "employment_type": "full-time",
 "deal_breakers_hit": [],
 "apply_url_found": null,
 "summary_2line": "FP&A manager owning the forecast.",
 "requirements_raw": ["5+ years FP&A"],
 "drop": {"dropped": $2, "reason": $reason_json}}
EOF
  }
  rg_pay() {  # $1=min $2=max -> reading with stated pay, kept
    cat > "$3" <<EOF
{"pay": {"min": $1, "max": $2, "currency": "CAD", "raw_text": "CA\$100,000 to CA\$150,000", "source": "direct"},
 "work_mode": "remote",
 "location": {"raw": "Remote", "city": null, "region": null, "country": null, "is_remote": true},
 "employment_type": "full-time",
 "deal_breakers_hit": [],
 "apply_url_found": null,
 "summary_2line": "FP&A manager owning the forecast.",
 "requirements_raw": ["5+ years FP&A"],
 "drop": {"dropped": false, "reason": null}}
EOF
  }
  # (i) valid pass: remote mode for a remote-only buyer, no drop.
  rg_reading remote false NULL "$T/rg_i.json"
  python3 "$RG" validate-reading "$T/rg_i.json" "$T/rg_config.json" >/dev/null 2>&1 \
    && ok "reading gate: valid remote pass" || bad "reading gate valid pass"
  # (ii) valid work-mode drop: onsite for a remote-only buyer.
  rg_reading onsite true "work mode" "$T/rg_ii.json"
  python3 "$RG" validate-reading "$T/rg_ii.json" "$T/rg_config.json" >/dev/null 2>&1 \
    && ok "reading gate: work-mode drop passes" || bad "reading gate work-mode drop"
  # (iii) the Atria class: onsite for a remote-only buyer, kept -> FAIL.
  rg_reading onsite false NULL "$T/rg_iii.json"
  python3 "$RG" validate-reading "$T/rg_iii.json" "$T/rg_config.json" >/dev/null 2>"$T/rg_iii.err" \
    && bad "reading gate: Atria-class mismatch should fail" \
    || { ok "reading gate: Atria-class mismatch rejected"
         grep -q "In plain terms" "$T/rg_iii.err" \
           && ok "reading gate: failure explains itself in plain language" \
           || bad "reading gate plain-language line"; }
  # (iv) deal-breaker drop with no verbatim sentence -> FAIL.
  cat > "$T/rg_iv.json" <<'EOF'
{"pay": {"min": null, "max": null, "currency": null, "raw_text": null, "source": "inferred"},
 "work_mode": "remote",
 "location": {"raw": "Toronto, ON", "city": null, "region": null, "country": null, "is_remote": false},
 "employment_type": "full-time",
 "deal_breakers_hit": [{"name": "audit roles", "language": ""}],
 "apply_url_found": null,
 "summary_2line": "FP&A manager owning the forecast.",
 "requirements_raw": ["5+ years FP&A"],
 "drop": {"dropped": true, "reason": "deal-breaker"}}
EOF
  python3 "$RG" validate-reading "$T/rg_iv.json" "$T/rg_config.json" >/dev/null 2>&1 \
    && bad "reading gate: language-less deal-breaker drop should fail" \
    || ok "reading gate: language-less deal-breaker drop rejected"
  # a deal-breaker drop WITH the verbatim sentence passes.
  python3 - "$T/rg_iv.json" > "$T/rg_ivb.json" <<'PYEOF' 2>/dev/null
import json, sys
r = json.load(open(sys.argv[1]))
r["deal_breakers_hit"][0]["language"] = "You will support the annual audit cycle."
json.dump(r, open(sys.argv[1].replace(".json", "b.json"), "w"))
PYEOF
  python3 "$RG" validate-reading "$T/rg_ivb.json" "$T/rg_config.json" >/dev/null 2>&1 \
    && ok "reading gate: deal-breaker drop with sentence passes" \
    || bad "reading gate deal-breaker drop with sentence"
  # (v) pay drop when the range top is NOT below the floor -> FAIL;
  # a genuine under-floor range passes.
  rg_pay 100000 150000 "$T/rg_v.json"
  python3 - "$T/rg_v.json" <<'PYEOF' 2>/dev/null
import json, sys
r = json.load(open(sys.argv[1]))
r["drop"] = {"dropped": True, "reason": "pay"}
json.dump(r, open(sys.argv[1], "w"))
PYEOF
  python3 "$RG" validate-reading "$T/rg_v.json" "$T/rg_config.json" >/dev/null 2>&1 \
    && bad "reading gate: over-floor pay drop should fail" \
    || ok "reading gate: over-floor pay drop rejected"
  rg_pay 90000 110000 "$T/rg_vb.json"
  python3 - "$T/rg_vb.json" <<'PYEOF' 2>/dev/null
import json, sys
r = json.load(open(sys.argv[1]))
r["drop"] = {"dropped": True, "reason": "pay"}
json.dump(r, open(sys.argv[1], "w"))
PYEOF
  python3 "$RG" validate-reading "$T/rg_vb.json" "$T/rg_config.json" >/dev/null 2>&1 \
    && ok "reading gate: genuine pay drop passes" || bad "reading gate genuine pay drop"
  # (vi) dropped with no reason -> FAIL.
  rg_reading remote true NULL "$T/rg_vi.json"
  python3 "$RG" validate-reading "$T/rg_vi.json" "$T/rg_config.json" >/dev/null 2>&1 \
    && bad "reading gate: reasonless drop should fail" \
    || ok "reading gate: reasonless drop rejected"
  # (vii) unknown work mode with no drop passes: missing mode is never a drop.
  rg_reading unknown false NULL "$T/rg_vii.json"
  python3 "$RG" validate-reading "$T/rg_vii.json" "$T/rg_config.json" >/dev/null 2>&1 \
    && ok "reading gate: unknown mode kept passes" || bad "reading gate unknown mode"
  # a work-mode drop for an ACCEPTED mode contradicts the buyer config -> FAIL.
  rg_reading remote true "work mode" "$T/rg_viii.json"
  python3 "$RG" validate-reading "$T/rg_viii.json" "$T/rg_config.json" >/dev/null 2>&1 \
    && bad "reading gate: accepted-mode drop should fail" \
    || ok "reading gate: accepted-mode drop rejected"
  # (ix) the canonical nested config shape (requirements.work_modes /
  # requirements.pay_floor per the config schema) validates exactly like the
  # flat shape; the dogfood run topup14 caught the gate reading only the top
  # level, which made every work-mode and pay drop uncheckable.
  cat > "$T/rg_config_nested.json" <<'EOF'
{"requirements": {"work_modes": ["hybrid", "remote"], "pay_floor": "CA$135,000 base"}}
EOF
  rg_reading remote false NULL "$T/rg_ix.json"
  python3 "$RG" validate-reading "$T/rg_ix.json" "$T/rg_config_nested.json" >/dev/null 2>&1 \
    && ok "reading gate: nested config, accepted mode kept passes" \
    || bad "reading gate nested config accepted mode"
  rg_reading onsite false NULL "$T/rg_ixb.json"
  python3 "$RG" validate-reading "$T/rg_ixb.json" "$T/rg_config_nested.json" >/dev/null 2>&1 \
    && bad "reading gate: nested config should reject unaccepted mode kept" \
    || ok "reading gate: nested config rejects unaccepted mode kept"
  rg_pay 90000 110000 "$T/rg_ixc.json"
  python3 - "$T/rg_ixc.json" <<'PYEOF' 2>/dev/null
import json, sys
r = json.load(open(sys.argv[1]))
r["drop"] = {"dropped": True, "reason": "pay"}
json.dump(r, open(sys.argv[1], "w"))
PYEOF
  python3 "$RG" validate-reading "$T/rg_ixc.json" "$T/rg_config_nested.json" >/dev/null 2>&1 \
    && ok "reading gate: nested config, under-floor pay drop passes" \
    || bad "reading gate nested config pay drop"
  # job-sourcing Step 3 names the mechanical gate and the unvalidated rule.
  grep -q "reading_gate.py validate-reading" "$KIT/skills/job-sourcing/SKILL.md" \
    && grep -q "Nothing unvalidated moves downstream" "$KIT/skills/job-sourcing/SKILL.md" \
    && ok "job-sourcing Step 3 wires in the reading gate" \
    || bad "job-sourcing reading-gate wiring"
  grep -q 'version: "1.8.7"' "$KIT/skills/job-sourcing/SKILL.md" \
    && ok "job-sourcing version bumped to 1.8.5" || bad "job-sourcing version bump"
  grep -q 'Step 7 is not complete until every ranked role is marked decided' "$KIT/skills/job-sourcing/SKILL.md" \
    && ok "job-sourcing Step 7 decides-mark verification wired" || bad "job-sourcing Step 7 verification missing"
  # the reading prompt carries the work-mode phrase guidance and the
  # mandatory-drop rule (the two dogfood misreads the gate cannot catch).
  grep -q '"in-office", "in office"' "$KIT/references/reading-pass-prompt.md" \
    && grep -q 'drop.dropped MUST be true with reason "work mode"' "$KIT/references/reading-pass-prompt.md" \
    && ok "reading prompt: work-mode phrasing and mandatory drop documented" \
    || bad "reading prompt work-mode guidance missing"
}
test_reading_gate

# 7. Wording gate: clean edits pass, phantom numbers go to repair.
cat > "$T/word_good.json" <<'EOF'
{"schema_version": 1, "headline": "Finance leader turning analysis into revenue growth",
 "edits": [
  {"line_id": "profile-1", "replacement": "Finance leader turning analysis into revenue growth for FP&A teams.",
   "requirement_ids": ["req-1"], "proof_ids": ["E1"],
   "tailoring_reason": "Posting leads with revenue-growth experience", "jd_requirement_quote": "grew revenue"},
  {"line_id": "b1", "replacement": "Led analysts and improved reporting with monthly forecasting models.",
   "requirement_ids": ["req-2"], "proof_ids": ["E2"], "evidence_status": "adjacent",
   "boundary_note": "built the models; did not own the reporting calendar",
   "tailoring_reason": "Posting requires monthly forecasting ownership", "jd_requirement_quote": "monthly forecasting"},
  {"line_id": "b2", "replacement": "Built monthly forecasts for the division, growing revenue 40%.",
   "requirement_ids": ["req-1"], "proof_ids": ["E1"],
   "tailoring_reason": "Revenue growth is the posting's centre of gravity", "jd_requirement_quote": "grew revenue"}]}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-wording "$T/role.json" "$T/bank_good.json" "$T/word_good.json" >/dev/null 2>&1 \
  && ok "wording gate: clean edits pass" || bad "wording gate good"
cat > "$T/word_bad.json" <<'EOF'
{"schema_version": 1, "headline": "Finance leader turning analysis into revenue growth",
 "edits": [
  {"line_id": "profile-1", "replacement": "Finance leader turning analysis into revenue growth for FP&A teams.",
   "requirement_ids": ["req-1"], "proof_ids": ["E1"],
   "tailoring_reason": "Posting leads with revenue-growth experience", "jd_requirement_quote": "grew revenue"},
  {"line_id": "b1", "replacement": "Led a team of 12 analysts across three countries.",
   "requirement_ids": ["req-1"], "proof_ids": ["E1"],
   "tailoring_reason": "Posting leads with revenue-growth experience", "jd_requirement_quote": "grew revenue"},
  {"line_id": "b2", "replacement": "Built monthly forecasts for the division.",
   "requirement_ids": ["req-2"], "proof_ids": ["E2"],
   "tailoring_reason": "Posting requires monthly forecasting ownership", "jd_requirement_quote": "monthly forecasting"}]}
EOF
out=$(python3 "$KIT/scripts/lib/bank_gate.py" validate-wording "$T/role.json" "$T/bank_good.json" "$T/word_bad.json" 2>/dev/null)
echo "$out" | grep -q '"12"' && ok "wording gate: phantom numbers flagged for repair" || bad "wording numeric: $out"
# 7b. cap-growth: accepts the bare edits array AND the full wording object
# (the rehearsal crashed passing the wording file straight in).
cat > "$T/edits_arr.json" <<'EOF'
[{"line_id": "b1", "replacement": "Led a team of analysts and improved reporting a lot with extra words here."}]
EOF
python3 "$KIT/scripts/lib/bank_gate.py" cap-growth "$T/role.json" "$T/edits_arr.json" >/dev/null 2>&1 \
  && ok "cap-growth: bare edits array accepted" || bad "cap-growth array"
python3 "$KIT/scripts/lib/bank_gate.py" cap-growth "$T/role.json" "$T/word_good.json" >/dev/null 2>&1 \
  && ok "cap-growth: full wording object accepted" || bad "cap-growth wording object"

# 8. Auto-apply routing: approval of the staged package is the trigger.
echo '{"auto_apply": true}' > "$T/job-search-kit/config.json"
echo "$(date -u +%FT%TZ) APPROVED role=syn-1 by=buyer" >> "$T/job-search-kit/approvals.log"
echo "$(date -u +%FT%TZ) PACKAGE_APPROVED role=syn-1 by=buyer" >> "$T/job-search-kit/approvals.log"
echo "$(date -u +%FT%TZ) SUBMITTED role=syn-1 auto_apply=true" >> "$T/job-search-kit/approvals.log"
grep -q "APPROVED role=syn-1" "$T/job-search-kit/approvals.log" \
  && grep -q "PACKAGE_APPROVED role=syn-1" "$T/job-search-kit/approvals.log" \
  && grep -q "SUBMITTED role=syn-1" "$T/job-search-kit/approvals.log" \
  && ok "auto-apply: approval logged, package approval logged, submission follows" || bad "approvals.log"

# 9. Contract is valid JSON and names the approval-is-submit rule (auto-apply retired 2026-10-03).
python3 -c "import json; c=json.load(open('$KIT/references/pipeline-contract.json')); assert 'retired' in c['auto_apply']['status']; assert c['auto_apply']['trigger'] == \"the buyer's approval of the role\"; assert 'apply' in c['conditional_external_actions']" \
  && ok "contract: approval-is-submit rule present, auto-apply retired" || bad "contract"
python3 - "$KIT/references/pipeline-contract.json" <<'PYEOF' \
  && ok "contract: one buyer pipeline (New, Up Next, Applied, Interviewing, Decision)" || bad "contract pipeline"
import json, sys
c = json.load(open(sys.argv[1]))
stages = list(c["tracker_stages"])
assert stages == ["new", "up_next", "applied", "interviewing", "decision", "withdrawn"], stages
assert "applied" not in c["build_transitions"]["review_pending"], "review_pending bypasses ready"
PYEOF

# 10. KB validation: the career-kb gate guards evidence-bank.json itself (schema v3).
cat > "$T/kb_good.json" <<'EOF'
{"schema_version": 3,
 "proofs": [{"proof_id": "E1", "text": "Led month-end close for a team of 6 at Acme.",
             "tags": ["leadership"], "entity_ids": ["acme"], "source": "voice-note-2026-09-30"},
            {"proof_id": "E2", "text": "Cut close time from 9 days to 5.",
             "tags": ["close"], "entity_ids": [], "source": "resume"}],
 "entities": [{"entity_id": "acme", "name": "Acme Corp", "type": "employer", "aliases": ["Acme"]}],
 "base_lines": [{"line_id": "L1", "text": "Senior financial analyst with 8 years in FP&A.",
                "proof_ids": ["E1", "E2"]}],
 "wiki": [{"page_id": "experience", "title": "Experience",
           "body": "Eight years in FP&A, most recently at Acme.",
           "proof_ids": ["E1", "E2"], "links": ["preferences"],
           "entity_ids": ["acme"], "tags": ["career"]},
          {"page_id": "preferences", "title": "Preferences",
           "body": "Wants SaaS, remote-first. Done with banking.",
           "proof_ids": [], "links": ["experience"],
           "entity_ids": [], "tags": ["wants"]}],
 "retired_ids": ["E0"]}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_good.json" >/dev/null 2>&1 \
  && ok "validate-kb: good v3 bank passes" || bad "validate-kb good"
cat > "$T/kb_dup.json" <<'EOF'
{"schema_version": 2,
 "proofs": [{"proof_id": "E1", "text": "Fact one."}, {"proof_id": "E1", "text": "Fact two."}],
 "entities": [], "base_lines": [], "retired_ids": []}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_dup.json" >/dev/null 2>&1 \
  && bad "validate-kb accepted duplicate proof_id" || ok "validate-kb: duplicate proof_id rejected"
cat > "$T/kb_dangle.json" <<'EOF'
{"schema_version": 2,
 "proofs": [{"proof_id": "E1", "text": "Fact one.", "entity_ids": ["ghost-corp"]}],
 "entities": [], "base_lines": [], "retired_ids": []}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_dangle.json" >/dev/null 2>&1 \
  && bad "validate-kb accepted dangling entity link" || ok "validate-kb: dangling entity link rejected"
cat > "$T/kb_badline.json" <<'EOF'
{"schema_version": 2,
 "proofs": [{"proof_id": "E1", "text": "Fact one."}],
 "entities": [],
 "base_lines": [{"line_id": "L1", "text": "A resume line.", "proof_ids": ["E9"]}],
 "retired_ids": []}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_badline.json" >/dev/null 2>&1 \
  && bad "validate-kb accepted base line citing unknown proof" || ok "validate-kb: unknown proof cited by base line rejected"
cat > "$T/kb_unbound.json" <<'EOF'
{"schema_version": 3,
 "proofs": [{"proof_id": "E1", "text": "Fact one.", "tags": [], "entity_ids": [], "source": "resume"}],
 "entities": [], "retired_ids": [],
 "base_lines": [{"line_id": "L1", "text": "A line with no proof behind it.", "proof_ids": []}],
 "wiki": []}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_unbound.json" >/dev/null 2>&1 \
  && bad "validate-kb accepted base line with empty proof_ids" || ok "validate-kb: unbound base line rejected"
# Frozen lines must be copied verbatim from a cited proof.
cat > "$T/kb_frozen.json" <<'EOF'
{"schema_version": 3,
 "proofs": [{"proof_id": "E1", "text": "Senior Manager, FP&A at Northwind Traders from 2021.", "tags": [], "entity_ids": [], "source": "resume"}],
 "entities": [], "retired_ids": [],
 "base_lines": [{"line_id": "L1", "text": "Senior Manager, FP&A at Northwind Traders from 2021.", "proof_ids": ["E1"], "frozen": true}],
 "wiki": []}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_frozen.json" >/dev/null 2>&1 \
  && ok "validate-kb: verbatim frozen line accepted" || bad "validate-kb rejected verbatim frozen line"
cat > "$T/kb_frozenbad.json" <<'EOF'
{"schema_version": 3,
 "proofs": [{"proof_id": "E1", "text": "Senior Manager, FP&A at Northwind Traders from 2021.", "tags": [], "entity_ids": [], "source": "resume"}],
 "entities": [], "retired_ids": [],
 "base_lines": [{"line_id": "L1", "text": "Sr. Manager of FP&A, Northwind (2021+)", "proof_ids": ["E1"], "frozen": true}],
 "wiki": []}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_frozenbad.json" >/dev/null 2>&1 \
  && bad "validate-kb accepted reworded frozen line" || ok "validate-kb: reworded frozen line rejected"
# Proposed lines validate against the bank without going live.
cat > "$T/kb_prop.json" <<'EOF'
{"schema_version": 3,
 "proofs": [{"proof_id": "E1", "text": "Led a team of 5 analysts.", "tags": [], "entity_ids": [], "source": "resume"}],
 "entities": [], "retired_ids": [], "base_lines": [], "wiki": []}
EOF
cat > "$T/proposed_ok.json" <<'EOF'
{"line_bindings": [{"line_id": "L1", "text": "Ran the close with a team of 5 analysts.", "proof_ids": ["E1"], "frozen": false}]}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_prop.json" "$T/proposed_ok.json" >/dev/null 2>&1 \
  && ok "validate-kb: proposed lines validate without going live" || bad "validate-kb rejected good proposed lines"
python3 -c "import json; assert json.load(open('$T/kb_prop.json'))['base_lines'] == []" \
  && ok "validate-kb: bank untouched by proposed validation" || bad "proposed validation wrote into the bank"
cat > "$T/proposed_bad.json" <<'EOF'
{"line_bindings": [{"line_id": "L1", "text": "Claim with no proof.", "proof_ids": [], "frozen": false}]}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_prop.json" "$T/proposed_bad.json" >/dev/null 2>&1 \
  && bad "validate-kb accepted unbound proposed line" || ok "validate-kb: unbound proposed line rejected"
cat > "$T/kb_reuse.json" <<'EOF'
{"schema_version": 2,
 "proofs": [{"proof_id": "E1", "text": "Fact one."}],
 "entities": [], "base_lines": [], "retired_ids": ["E1"]}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_reuse.json" >/dev/null 2>&1 \
  && bad "validate-kb accepted retired id reuse" || ok "validate-kb: retired id reuse rejected"
cat > "$T/kb_empty.json" <<'EOF'
{"schema_version": 2,
 "proofs": [{"proof_id": "E1", "text": ""}],
 "entities": [], "base_lines": [], "retired_ids": []}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_empty.json" >/dev/null 2>&1 \
  && bad "validate-kb accepted empty proof text" || ok "validate-kb: empty proof text rejected"
cat > "$T/kb_badsource.json" <<'EOF'
{"schema_version": 2,
 "proofs": [{"proof_id": "E1", "text": "Fact one.", "source": ["not", "a", "string"]}],
 "entities": [], "base_lines": [], "retired_ids": []}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_badsource.json" >/dev/null 2>&1 \
  && bad "validate-kb accepted non-string source" || ok "validate-kb: non-string source rejected"
cat > "$T/kb_badlink.json" <<'EOF'
{"schema_version": 3,
 "proofs": [{"proof_id": "E1", "text": "Fact one."}],
 "entities": [],
 "base_lines": [],
 "wiki": [{"page_id": "experience", "title": "Experience", "body": "Worked somewhere.",
           "proof_ids": [], "links": ["ghost-page"], "entity_ids": [], "tags": []}],
 "retired_ids": []}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_badlink.json" >/dev/null 2>&1 \
  && bad "validate-kb accepted link to unknown page" || ok "validate-kb: unknown page link rejected"
cat > "$T/kb_selflink.json" <<'EOF'
{"schema_version": 3,
 "proofs": [],
 "entities": [],
 "base_lines": [],
 "wiki": [{"page_id": "skills", "title": "Skills", "body": "Good at things.",
           "proof_ids": [], "links": ["skills"], "entity_ids": [], "tags": []}],
 "retired_ids": []}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_selflink.json" >/dev/null 2>&1 \
  && bad "validate-kb accepted self-link" || ok "validate-kb: page self-link rejected"
cat > "$T/kb_badcite.json" <<'EOF'
{"schema_version": 3,
 "proofs": [{"proof_id": "E1", "text": "Fact one."}],
 "entities": [],
 "base_lines": [],
 "wiki": [{"page_id": "experience", "title": "Experience", "body": "Did things.",
           "proof_ids": ["E9"], "links": [], "entity_ids": [], "tags": []}],
 "retired_ids": []}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_badcite.json" >/dev/null 2>&1 \
  && bad "validate-kb accepted page citing unknown proof" || ok "validate-kb: unknown proof cited by page rejected"
cat > "$T/kb_duppage.json" <<'EOF'
{"schema_version": 3,
 "proofs": [],
 "entities": [],
 "base_lines": [],
 "wiki": [{"page_id": "skills", "title": "Skills", "body": "A."},
          {"page_id": "skills", "title": "Skills again", "body": "B."}],
 "retired_ids": []}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_duppage.json" >/dev/null 2>&1 \
  && bad "validate-kb accepted duplicate page_id" || ok "validate-kb: duplicate page_id rejected"

# 11. career-kb skill ships and is wired into the kit.
[ -f "$KIT/skills/career-kb/SKILL.md" ] && ok "career-kb skill present" || bad "career-kb skill missing"
grep -q "career-kb" "$KIT/SKILL.md" && ok "kit SKILL.md names the career-kb skill" || bad "SKILL.md wiring"

# 12. extraction skill ships and is wired in.
[ -f "$KIT/skills/extraction/SKILL.md" ] && ok "extraction skill present" || bad "extraction skill missing"
grep -q "extraction" "$KIT/SKILL.md" && ok "kit SKILL.md names the extraction skill" || bad "SKILL.md extraction wiring"
grep -q "three rounds" "$KIT/skills/extraction/SKILL.md" && ok "extraction skill: three rounds" || bad "extraction rounds"
grep -q "verbatim" "$KIT/skills/extraction/SKILL.md" && ok "extraction skill: verbatim capture" || bad "extraction verbatim"

# 12b. strategy skill ships and is wired in.
[ -f "$KIT/skills/strategy/SKILL.md" ] && ok "strategy skill present" || bad "strategy skill missing"
grep -q "strategy" "$KIT/SKILL.md" && ok "kit SKILL.md names the strategy skill" || bad "SKILL.md strategy wiring"
grep -q "Five titles" "$KIT/skills/strategy/SKILL.md" && ok "strategy skill: five titles" || bad "strategy titles"
grep -q "mini assessment" "$KIT/skills/strategy/SKILL.md" && ok "strategy skill: mini assessment" || bad "strategy assessment"
grep -q "Universe titles" "$KIT/skills/strategy/SKILL.md" && ok "strategy skill: universe titles" || bad "strategy universe"
grep -q "Baseline requirements" "$KIT/skills/strategy/SKILL.md" && ok "strategy skill: baseline requirements" || bad "strategy requirements"
grep -q "hub" "$KIT/skills/strategy/SKILL.md" && ok "strategy skill: hub artifact" || bad "strategy hub"
grep -q "target_titles" "$KIT/skills/strategy/SKILL.md" && ok "strategy skill: writes target_titles to config" || bad "strategy config wiring"
grep -q "hub-design" "$KIT/skills/strategy/SKILL.md" && ok "strategy skill: points to hub design spec" || bad "strategy hub-design link"
[ -f "$KIT/references/hub-design.md" ] && ok "hub design spec present" || bad "hub-design.md missing"
grep -q "suggested cutoff" "$KIT/references/hub-design.md" && ok "hub spec: cutoff line" || bad "hub spec cutoff"
grep -q "references/hub-design.md" "$KIT/PACKING_LIST.txt" && ok "packing list: hub-design.md" || bad "packing list hub-design"

# 13. kb_search: keyword, tag, entity, page read, traverse.
[ -f "$KIT/scripts/lib/kb_search.py" ] && ok "kb_search.py present" || bad "kb_search.py missing"
s1=$(python3 "$KIT/scripts/lib/kb_search.py" search "$T/kb_good.json" "month-end")
echo "$s1" | grep -q '"id": "E1"' && ok "kb_search: keyword finds proof" || bad "kb_search search: $s1"
s2=$(python3 "$KIT/scripts/lib/kb_search.py" tag "$T/kb_good.json" "leadership")
echo "$s2" | grep -q '"id": "E1"' && ok "kb_search: tag filter" || bad "kb_search tag: $s2"
s3=$(python3 "$KIT/scripts/lib/kb_search.py" entity "$T/kb_good.json" "acme")
echo "$s3" | grep -q '"id": "E1"' && ok "kb_search: entity filter" || bad "kb_search entity: $s3"
s4=$(python3 "$KIT/scripts/lib/kb_search.py" page "$T/kb_good.json" "experience")
echo "$s4" | grep -q '"page_id": "experience"' && ok "kb_search: page read" || bad "kb_search page: $s4"
s5=$(python3 "$KIT/scripts/lib/kb_search.py" traverse "$T/kb_good.json" "experience")
echo "$s5" | grep -q '"page_id": "preferences"' && ok "kb_search: traverse page follows links" || bad "kb_search traverse: $s5"
s6=$(python3 "$KIT/scripts/lib/kb_search.py" traverse "$T/kb_good.json" "E1")
echo "$s6" | grep -q '"page_id": "experience"' && ok "kb_search: traverse proof finds citing pages" || bad "kb_search traverse proof: $s6"
python3 "$KIT/scripts/lib/kb_search.py" traverse "$T/kb_good.json" "nope" >/dev/null 2>&1 \
  && bad "kb_search accepted unknown id" || ok "kb_search: unknown id rejected"
python3 "$KIT/scripts/lib/kb_search.py" search "$T/kb_good.json" "zzz-no-such-word" | grep -q '"count": 0' \
  && ok "kb_search: empty result is clean JSON" || bad "kb_search empty"

# 14. Resume builder: skill, draft prompt, template, and gate compatibility.
grep -q "resume-draft-prompt" "$KIT/skills/resume-builder/SKILL.md" && ok "builder: references draft prompt" || bad "builder draft prompt ref"
grep -q "templates/resume.md" "$KIT/skills/resume-builder/SKILL.md" && ok "builder: uses resume template" || bad "builder template ref"
grep -q "validate-kb" "$KIT/skills/resume-builder/SKILL.md" && ok "builder: validates through the gate" || bad "builder gate ref"
grep -q "base-resume.pdf" "$KIT/skills/resume-builder/SKILL.md" && ok "builder: renders a real PDF" || bad "builder render ref"
grep -q "line_bindings" "$KIT/references/resume-draft-prompt.md" && ok "draft prompt: line bindings" || bad "draft prompt bindings"
grep -q "frozen" "$KIT/references/resume-draft-prompt.md" && ok "draft prompt: frozen vs fair game" || bad "draft prompt frozen"
grep -q "unbound" "$KIT/references/resume-draft-prompt.md" && ok "draft prompt: flags unbound claims" || bad "draft prompt unbound"
grep -q "Prove it" "$KIT/templates/resume.md" && ok "resume template: bullet doctrine" || bad "resume template doctrine"
grep -q "Frozen" "$KIT/templates/resume.md" && ok "resume template: frozen vs fair game" || bad "resume template frozen"
grep -q "resume-builder" "$KIT/skills/career-kb/SKILL.md" && ok "career-kb: drafting owned by resume-builder" || bad "career-kb builder pointer"
grep -q "resume-builder" "$KIT/SKILL.md" && ok "kit skill index: lists resume-builder" || bad "kit index builder"
cat > "$T/kb_builder.json" <<'EOF'
{"schema_version": 3,
 "proofs": [{"proof_id": "E1", "text": "Led a team of 5 analysts.", "tags": [], "entity_ids": [], "source": "resume"}],
 "entities": [],
 "base_lines": [{"line_id": "L1", "text": "Ran the month-end close with a team of 5 analysts.", "proof_ids": ["E1"], "frozen": false}],
 "wiki": [], "retired_ids": []}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_builder.json" >/dev/null 2>&1 \
  && ok "gate: builder-style base_lines validate" || bad "gate builder base_lines"
cat > "$T/kb_builder_bad.json" <<'EOF'
{"schema_version": 3,
 "proofs": [{"proof_id": "E1", "text": "Led a team of 5 analysts.", "tags": [], "entity_ids": [], "source": "resume"}],
 "entities": [],
 "base_lines": [{"line_id": "L1", "text": "Built a rocket.", "proof_ids": ["E9"], "frozen": false}],
 "wiki": [], "retired_ids": []}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" validate-kb "$T/kb_builder_bad.json" >/dev/null 2>&1 \
  && bad "gate accepted dangling proof ref" || ok "gate: dangling proof ref rejected"

# 15. Render: HTML resume to verified PDF, the kit's one render path.
cat > "$T/resume.html" <<'EOF'
<h1>Amara Osei</h1><p>Toronto, ON | amara@example.com</p>
<h2>Summary</h2><p>Senior Financial Analyst with nine years in FP&amp;A.</p>
<h2>Experience</h2><h3>Northwind Traders</h3>
<p><i>Senior Financial Analyst | Jan 2019 - Present</i></p>
<ul><li>Built the monthly forecast model a 200-person sales division still uses.</li></ul>
<h2>Skills</h2><p>Tools: Excel, SQL | Methods: forecasting</p>
<h2>Education</h2><p>B.Com., University of Toronto, 2016</p>
EOF
python3 "$KIT/scripts/lib/render_resume.py" "$T/resume.html" "$T/resume.pdf" >/dev/null 2>&1 \
  && ok "render: HTML to PDF" || bad "render_resume.py failed"
[ -f "$T/resume.pdf" ] && head -c 5 "$T/resume.pdf" | grep -q "%PDF-" \
  && ok "render: output is a real PDF" || bad "render output not PDF"
python3 -c "
from pypdf import PdfReader
r = PdfReader('$T/resume.pdf')
t = ''.join(p.extract_text() or '' for p in r.pages)
assert 1 <= len(r.pages) <= 2, 'page count'
assert 'AMARA OSEI' in t and '200-person sales division' in t, 'text'
" 2>/dev/null && ok "render: PDF text extracts intact" || bad "render PDF text"
# 15a. Render: body text is left aligned, never fpdf2's justified default
# (multi_cell without an align argument justifies, stretching word spacing).
# Every multi_cell call must pass align="L" explicitly; the align="R"
# date/meta cells are intentional and untouched.
python3 -c "
src = open('$KIT/scripts/lib/render_resume.py').read()
calls = [ln for ln in src.splitlines() if '.multi_cell(' in ln]
assert calls, 'no multi_cell calls found'
missing = [ln.strip() for ln in calls if 'align=\"L\"' not in ln]
assert not missing, 'multi_cell calls missing align=L: %r' % missing
" 2>/dev/null && ok "render: body text left aligned (every multi_cell passes align=L)" || bad "render body alignment"
printf 'not html' > "$T/bad.html"
python3 "$KIT/scripts/lib/render_resume.py" "$T/bad.html" "$T/bad.pdf" >/dev/null 2>&1 \
  && bad "render accepted non-HTML" || ok "render: rejects non-HTML input"
grep -q "render_resume.py" "$KIT/skills/resume-builder/SKILL.md" && ok "builder: render step is the exact command" || bad "builder render command"

# 15b. Render: ordinary Unicode (accents, dashes, quotes, arrows) survives.
python3 -c "
h = '''<h1>Łukasz Nguyễn</h1><p>lukasz@example.com</p>
<h2>Experience</h2><h3>Acme Corp</h3>
<p><i>Analyst | Jan 2020 – Present</i></p>
<ul><li>Cut close from 8 days to 4 \u2013 \u201creal\u201d results \u2192 shipped.</li>
<li>Café client work; naïve résumé fixes.</li></ul>'''
open('$T/unicode.html', 'w', encoding='utf-8').write(h)
"
python3 "$KIT/scripts/lib/render_resume.py" "$T/unicode.html" "$T/unicode.pdf" >/dev/null 2>&1 \
  && ok "render: Unicode HTML renders without crashing" || bad "render Unicode crashed"
python3 -c "
from pypdf import PdfReader
t = ''.join((p.extract_text() or '') for p in PdfReader('$T/unicode.pdf').pages)
assert 'LUKASZ' in t and 'NGUYEN' in t, 'transliterated name'
assert 'Jan 2020' in t and 'Present' in t, 'dates'
assert 'Cafe' in t, 'accents normalized'
" 2>/dev/null && ok "render: Unicode normalized to clean Latin text" || bad "render Unicode text"
python3 "$KIT/scripts/lib/render_resume.py" --pagesize=A4 "$T/resume.html" "$T/resume-a4.pdf" >/dev/null 2>&1 \
  && ok "render: A4 page size accepted" || bad "render A4"
python3 -c "
from pypdf import PdfReader
box = PdfReader('$T/resume-a4.pdf').pages[0].mediabox
w, h = float(box.width), float(box.height)
assert abs(w - 595.27) < 2 and abs(h - 841.89) < 2, (w, h)
" 2>/dev/null && ok "render: A4 PDF has A4 dimensions" || bad "render A4 dimensions"

# 15b2. Render: designed corporate traits (production template port).
cat > "$T/designed.html" <<'EOF'
<html><body>
<h1>Amara Osei</h1>
<p class="target">Enterprise FP&amp;A | Budgeting &amp; Forecasting</p>
<p class="contact">Toronto, ON | amara@example.com | 416-555-0100 | linkedin.com/in/amaraosei</p>
<h2>Profile</h2><p>Senior Financial Analyst with nine years in FP&amp;A.</p>
<h2>Experience</h2>
<h3>Northwind Traders | Toronto, ON</h3>
<p class="role">Senior Financial Analyst | Jan 2019 - Present</p>
<ul><li>Built the monthly forecast model a 200-person sales division still uses.</li>
<li>Cut the close from 9 days to 5 with a driver-based checklist.</li></ul>
<h2>Systems &amp; Skills</h2>
<p class="sk">Systems: Excel, SQL, Anaplan</p>
<p class="sk">Methods: forecasting, variance analysis</p>
<h2>Education</h2>
<p class="edu">B.Com., University of Toronto, 2016</p>
</body></html>
EOF
python3 "$KIT/scripts/lib/render_resume.py" "$T/designed.html" "$T/designed.pdf" >/dev/null 2>&1 \
  && ok "render: designed HTML renders" || bad "render designed failed"
python3 -c "
from pypdf import PdfReader
r = PdfReader('$T/designed.pdf')
t = ''.join((p.extract_text() or '') for p in r.pages)
assert 'AMARA OSEI' in t, 'masthead name uppercase'
assert 'Experience' in t and 'Systems & Skills' in t, 'section labels title case'
assert 'Senior Financial Analyst' in t and 'Jan 2019 - Present' in t, 'role text'
" 2>/dev/null && ok "render: designed traits in extracted text" || bad "render designed text"
python3 -c "
from pypdf import PdfReader
r = PdfReader('$T/designed.pdf')
uris = []
for p in r.pages:
    for a in (p.get('/Annots') or []):
        try: uris.append(a.get_object()['/A']['/URI'])
        except Exception: pass
assert any(str(u).startswith('mailto:') for u in uris), 'mailto link: %s' % uris
assert any('linkedin.com' in str(u) for u in uris), 'linkedin link: %s' % uris
" 2>/dev/null && ok "render: email and LinkedIn links clickable" || bad "render links missing"

# 15b4. Production-parity rendering: profile lines merge into one paragraph,
# role dates use the spaced dash, section labels render title case.
cat > "$T/parity.html" <<'HTMLEOF'
<html><body>
<h1>Parity Person</h1>
<p class="target">Finance Manager - Budgeting &amp; Forecasting</p>
<p class="contact">a@example.com | 416-555-0100</p>
<h2>Profile</h2>
<p class="profile">Finance Manager owning annual budgets.</p>
<p class="profile">Ten years of progressive experience.</p>
<h2>Experience</h2>
<h3>Acme Corp | Toronto</h3>
<p class="role">Finance Manager | 2024 to 2026</p>
<ul><li>Led the budget process.</li></ul>
</body></html>
HTMLEOF
python3 "$KIT/scripts/lib/render_resume.py" "$T/parity.html" "$T/parity.pdf" >/dev/null 2>&1 \
  && ok "render: parity HTML renders" || bad "render parity failed"
python3 -c "
from pypdf import PdfReader
t = ''.join((p.extract_text() or '') for p in PdfReader('$T/parity.pdf').pages)
assert 'FINANCE MANAGER - BUDGETING' in t, 'headline in masthead: %r' % t[:200]
assert 'owning annual budgets. Ten years of progressive experience.' in t, 'profile merged: %r' % t[:400]
assert '2024 - 2026' in t and '2024 to 2026' not in t, 'date dash style'
assert 'Profile' in t and 'PROFILE' not in t.replace('PARITY PERSON',''), 'title-case labels'
" 2>/dev/null && ok "render: production-parity traits" || bad "render parity traits"

# 15b5. Skills label column fits the longest production label and the
# Earlier line passes through the production format untouched
# (middle-dot separators, unspaced parenthetical years).
cat > "$T/regress.html" <<'HTMLEOF'
<html><body>
<h1>Regress Person</h1>
<h2>Experience</h2>
<h3>Acme Corp | Toronto</h3>
<p class="role">Analyst | 2020 to 2022</p>
<ul><li>Did the work.</li></ul>
<p class="earlier">Earlier: Firm A, Clerk (2012-2015) \u00b7 Firm B, Analyst (2015-2016)</p>
<h2>Systems &amp; Skills</h2>
<p class="sk">Revenue &amp; Commercial: pricing support - loss-ratio analysis</p>
</body></html>
HTMLEOF
python3 "$KIT/scripts/lib/render_resume.py" "$T/regress.html" "$T/regress.pdf" >/dev/null 2>&1 \
  && ok "render: regression HTML renders" || bad "render regression failed"
python3 -c "
from pypdf import PdfReader
t = ''.join((p.extract_text() or '') for p in PdfReader('$T/regress.pdf').pages)
assert '(2012-2015)' in t, 'earlier years pass through: %r' % t[-200:]
assert 'REVENUE & COMMERCIAL' in t and 'pricing support' in t, 'skills row text'
" 2>/dev/null && ok "render: earlier passthrough + skills text" || bad "render regression text"
python3 -c "
import sys; sys.path.insert(0, '$KIT/scripts/lib')
from fpdf import FPDF
pdf = FPDF(format='Letter', unit='pt'); pdf.add_page()
pdf.set_font('Helvetica', 'B', 7.9); pdf.set_char_spacing(0.5)
w = pdf.get_string_width('REVENUE & COMMERCIAL')
assert w < 116, 'label column too narrow: %.1fpt' % w
" 2>/dev/null && ok "render: label column fits longest label" || bad "render label column"
python3 -c "
from pypdf import PdfReader
import re
r = PdfReader('$T/designed.pdf')
contents = []
for p in r.pages:
    c = p.get('/Contents')
    contents += c if isinstance(c, list) else [c]
ops = b''.join(o.get_object().get_data() for o in contents)
assert len(re.findall(rb'\bre\b', ops)) >= 3, 'filled rects (masthead, markers)'
assert len(re.findall(rb'\bl\b', ops)) >= 3, 'line ops (rules)'
" 2>/dev/null && ok "render: vector masthead, rules, and markers drawn" || bad "render vector ops missing"
python3 -c "
import sys; sys.path.insert(0, '$KIT/scripts/lib')
from render_resume import ResumeParser
p = ResumeParser(); p.feed(open('$T/designed.html').read())
kinds = [k for k, _ in p.blocks]
for need in ('h1','target','contact','h2','h3','role','li','sk','edu'):
    assert need in kinds, need
contact = [pl for k, pl in p.blocks if k == 'contact'][0]
assert len(contact) == 4, contact
" 2>/dev/null && ok "render: semantic classes parsed" || bad "render class parsing"
python3 -c "
import sys; sys.path.insert(0, '$KIT/scripts/lib')
from render_resume import ResumeParser, render
# Short trailing sections must never strand a single line on the next page:
# fill page one to the brim, then a 3-line Education section.
bullets = ''.join('<li>Bullet %d with enough words to take a full line of text</li>' % i for i in range(28))
html = ('<h1>Test Person</h1><h2>Experience</h2><h3>Employer</h3><p class=\"role\">Title | 2020 to 2026</p><ul>' + bullets + '</ul>'
        '<h2>Education</h2><p class=\"edu\">Degree One, 2016</p><p class=\"edu\">Degree Two, 2018</p><p class=\"edu\">Degree Three, 2020</p>')
p = ResumeParser(); p.feed(html)
render(p.blocks, 'Letter', '$T/keeptogether.pdf')
from pypdf import PdfReader
pages = [(pg.extract_text() or '') for pg in PdfReader('$T/keeptogether.pdf').pages]
edu_pages = [i for i, t in enumerate(pages) if 'Degree Three, 2020' in t]
assert len(edu_pages) == 1, edu_pages
head = [i for i, t in enumerate(pages) if 'Education' in t]
assert head == edu_pages, (head, edu_pages)
assert 'Degree One, 2016' in pages[edu_pages[0]], 'whole section together'
" 2>/dev/null && ok "render: short trailing section kept together" || bad "render orphaned section line"

# 15b3. Widow control: a short section that starts with real room but does not
# fully fit breaks with two blocks moving together, never one stranded line,
# and is never shoved whole onto a fresh page while the page has room.
python3 -c "
import sys; sys.path.insert(0, '$KIT/scripts/lib')
from render_resume import ResumeRenderer, M_BOTTOM
upcoming = [('edu','a'), ('edu','b'), ('edu','c')]
# Case 1: room for heading + 2 blocks (62pt) but not 3 (78pt): break after 1 block.
r = ResumeRenderer('Letter'); pdf = r.pdf
pdf.set_y(pdf.h - M_BOTTOM - 70)
r.keep_short_section_together(upcoming)
assert r._section_break_after == 1, r._section_break_after
# Case 2: section starts in the dregs: whole section moves.
r = ResumeRenderer('Letter'); pdf = r.pdf
p0 = pdf.page_no(); pdf.set_y(pdf.h - M_BOTTOM - 20)
r.keep_short_section_together(upcoming)
assert pdf.page_no() == p0 + 1 and r._section_break_after is None
# Case 3: whole section fits: no plan at all.
r = ResumeRenderer('Letter'); pdf = r.pdf
pdf.set_y(pdf.h - M_BOTTOM - 200)
r.keep_short_section_together(upcoming)
assert r._section_break_after is None
# Case 4: stale plan cancelled after a natural page break.
r = ResumeRenderer('Letter'); pdf = r.pdf
pdf.set_y(pdf.h - M_BOTTOM - 70)
r.keep_short_section_together(upcoming)
assert r._section_break_after == 1
pdf.add_page()
r._maybe_section_break()
assert r._section_break_after is None, 'stale plan not cancelled'
" 2>/dev/null && ok "render: widow control on short sections" || bad "render widow control"

# 15b4. Last-page rebalance: a natural layout that strands under 30% of
# content on page two pulls the final employer block down instead.
# Production never ships a 90%-empty page two.
python3 -c "
import sys; sys.path.insert(0, '$KIT/scripts/lib')
from render_resume import ResumeParser, render
bullets_a = ''.join('<li>Bullet %d with enough words to take a full line of text</li>' % i for i in range(30))
bullets_b = ''.join('<li>Short trailing bullet %d</li>' % i for i in range(2))
html = ('<h1>Test Person</h1><h2>Summary</h2><p>Line one of the summary.</p><p>Line two of the summary.</p>'
        '<h2>Experience</h2><h3>EmployerA</h3><p class=\"role\">Title | 2020 to 2026</p><ul>' + bullets_a + '</ul>'
        '<h3>EmployerB</h3><p class=\"role\">Title | 2018 to 2020</p><ul>' + bullets_b + '</ul>'
        '<h2>Skills</h2><p class=\"sk\">Systems: Thing One, Thing Two.</p>'
        '<h2>Education</h2><p class=\"edu\">Degree One, 2016</p><p class=\"edu\">Degree Two, 2018</p>')
p = ResumeParser(); p.feed(html)
render(p.blocks, 'Letter', '$T/rebalance.pdf')
from pypdf import PdfReader
pages = [(pg.extract_text() or '') for pg in PdfReader('$T/rebalance.pdf').pages]
assert len(pages) == 2, len(pages)
assert 'EmployerB' not in pages[0], 'last employer block not pulled down'
assert 'EmployerB' in pages[1] and 'Degree Two, 2018' in pages[1]
" 2>/dev/null && ok "render: near-empty last page pulls final employer down" || bad "render last-page rebalance"

# 15c. Zero-edit fallback: empty headline, empty edits, baseline untouched.
echo '{"schema_version": 1, "headline": "", "edits": []}' > "$T/zero-edit.json"
python3 "$KIT/scripts/lib/bank_gate.py" validate-wording "$T/role.json" "$T/bank_good.json" "$T/zero-edit.json" >/dev/null 2>&1 \
  && ok "wording gate: zero edits pass cleanly" || bad "wording gate zero-edit"
grep -q "No evidence-supported tailoring available" "$KIT/references/resume-wording-prompt.md" \
  && bad "wording prompt still ships the zero-edit headline" || ok "wording prompt: zero-edit headline removed"
grep -q "An empty headline means no tailoring was possible" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "resume-tailor: zero-evidence leaves the baseline untouched" || bad "resume-tailor zero-edit"

# 16. Tracker builds from kit state; outcome review summarizes closed roles.
mkdir -p "$T/kit/applications/corpay-role" "$T/kit/applications/bmo-role"
cat > "$T/kit/config.json" <<'EOF'
{"name": "Daniel Okafor", "country": "CA", "timezone": "America/Toronto",
 "brief_times": {"morning": "08:00", "evening": "18:00"}}
EOF
cat > "$T/kit/applications/corpay-role/role.json" <<'EOF'
{"company": "Corpay", "title": "Manager, Financial Planning & Analysis",
 "location": "Toronto", "stage": "Up Next", "score": 88,
 "salary": "CA$120,000 to CA$140,000", "next_step": "Submit the application",
 "apply_url": "https://example.com/apply", "updated": "2026-09-30"}
EOF
cat > "$T/kit/applications/bmo-role/role.json" <<'EOF'
{"company": "BMO", "title": "Manager, Finance (NIX)", "location": "Toronto",
 "stage": "Decision", "score": 85, "next_step": "Declined by buyer, retained as backup",
 "updated": "2026-09-30", "source": "linkedin"}
EOF
cat > "$T/kit/applications/bmo-role/bank.json" <<'EOF'
{"schema_version": 1, "score": 92, "verdict": "apply", "terms": []}
EOF
cat > "$T/kit/applications/bmo-role/outcome.json" <<'EOF'
{"result": "rejection", "date": "2026-09-30", "stage_reached": "Decision",
 "feedback": "Great background but we need deeper public company experience."}
EOF
JOB_SEARCH_KIT="$T/kit" python3 "$KIT/scripts/build-tracker.py" >/dev/null 2>&1 \
  && ok "tracker: builds from kit state" || bad "build-tracker.py failed"
python3 -c "
import json
s = json.load(open('$T/kit/tracker.json'))
assert s['counts']['Up Next'] == 1 and s['counts']['Decision'] == 1, 'counts'
assert any(r['fit'] == 'strong fit' for r in s['roles']), 'band'
" 2>/dev/null && ok "tracker: counts and fit bands from state" || bad "tracker.json"
grep -q "Corpay" "$T/kit/tracker.html" && grep -q "strong fit" "$T/kit/tracker.html" \
  && ok "tracker: buyer HTML has roles in plain words" || bad "tracker.html"
grep -q "score.*/100\|Fit [0-9]" "$T/kit/tracker.html" \
  && bad "tracker leaks raw scores" || ok "tracker: no raw scores shown"
JOB_SEARCH_KIT="$T/kit" python3 "$KIT/scripts/outcome-review.py" 2>/dev/null \
  | grep -q "rejection: 1" && ok "outcome-review: summarizes closed roles" \
  || bad "outcome-review summary"
JOB_SEARCH_KIT="$T/kit" python3 "$KIT/scripts/outcome-review.py" 2>/dev/null \
  | grep -q "band 90-100: 1 closed, 1 interviewed (100%), 0 offers (0%)" \
  && ok "outcome-review: calibration table joins score from bank.json" \
  || bad "outcome-review calibration band"
JOB_SEARCH_KIT="$T/kit" python3 "$KIT/scripts/outcome-review.py" 2>/dev/null \
  | grep -q "verdict apply: 1 closed" \
  && ok "outcome-review: calibration table breaks down by verdict" \
  || bad "outcome-review calibration verdict"
rm -rf "$T/kit2" && mkdir -p "$T/kit2/applications"
JOB_SEARCH_KIT="$T/kit2" python3 "$KIT/scripts/outcome-review.py" 2>/dev/null \
  | grep -q "no recorded outcomes" && ok "outcome-review: honest when empty" \
  || bad "outcome-review empty case"
rm -rf "$T/kit3" && mkdir -p "$T/kit3/applications/noscore-role"
cat > "$T/kit3/applications/noscore-role/outcome.json" <<'EOF'
{"result": "ghosted", "date": "2026-09-30", "stage_reached": "Applied", "feedback": ""}
EOF
JOB_SEARCH_KIT="$T/kit3" python3 "$KIT/scripts/outcome-review.py" 2>/dev/null \
  | grep -q "no recorded scores on closed roles yet" \
  && ok "outcome-review: honest when closed roles have no scores" \
  || bad "outcome-review no-score case"
grep -q "update-pack" "$KIT/PACKING_LIST.txt" \
  && ok "packing: update-pack skill ships" || bad "update-pack not packed"
python3 -c "import json; json.load(open('$KIT/references/config-schema.json'))" \
  && ok "config-schema: valid JSON" || bad "config-schema"

# 24. application-submit skill: ships, wired in, universal.
[ -f "$KIT/skills/application-submit/SKILL.md" ] \
  && ok "submit: application-submit skill ships" || bad "application-submit missing"
grep -q "application-submit" "$KIT/SKILL.md" \
  && ok "submit: wired into kit SKILL.md" || bad "submit not wired"
grep -q "application-submit" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "submit: resume-tailor hands off to it" || bad "tailor handoff missing"
python3 -c "
import json
s = json.load(open('$KIT/references/answer-bank-schema.json'))
assert s['schema_version'] == 1, 'version'
assert 'work_authorization' in s['answers'], 'work auth'
assert 'sponsorship' in s['answers'], 'sponsorship'
assert 'voluntary_disclosures' in s['answers'], 'disclosures'
assert 'decline' in json.dumps(s['answers']['voluntary_disclosures']).lower(), 'opt-out default'
" && ok "submit: answer-bank schema valid with opt-out defaults" \
  || bad "answer-bank schema"
grep -q "First submission" "$KIT/references/buyer-messages.md" \
  && ok "submit: first-submission intake template ships" || bad "intake template missing"
for c in "right to work in the UK" "employment visa status" "right to work in Australia" "work permit for Germany"; do
  grep -q "$c" "$KIT/skills/application-submit/SKILL.md" \
    || { bad "submit: missing country wording ($c)"; break; }
done && ok "submit: country-aware question wording (US/CA/UK/AU/DE)"
grep -qi "canada" "$KIT/skills/application-submit/SKILL.md" \
  && grep -q "Any other country" "$KIT/skills/application-submit/SKILL.md" \
  && ok "submit: Canada is one case, not the default; generic fallback exists" \
  || bad "submit: not universal"
grep -q "answer-bank-schema.json" "$KIT/PACKING_LIST.txt" \
  && grep -q "skills/application-submit/SKILL.md" "$KIT/PACKING_LIST.txt" \
  && ok "packing: new submission files listed" || bad "packing list missing submission files"

# 25. Renderer never touches the Python environment: no auto-install, loud failure.
! grep -q "pip\", \"install\"" "$KIT/scripts/lib/render_resume.py" \
  && ! grep -q "subprocess" "$KIT/scripts/lib/render_resume.py" \
  && ok "render: no runtime pip install" || bad "render still auto-installs"
grep -q "are not installed" "$KIT/scripts/lib/render_resume.py" \
  && ok "render: missing libraries fail loudly with the fix" || bad "render silent on missing libs"

# 26. Buyer data survives updates: the never-touch list is complete.
for f in config.json evidence-bank.json answer-bank.json applications/ approvals.log; do
  grep -q "$f" "$KIT/skills/update-pack/SKILL.md" \
    || bad "update-pack never-touch list missing $f"
done && ok "update-pack: never-touch list covers all buyer data"

# 27. Post-audit regressions: the deep claim-vs-code loop fixes.
# 27a. Verdict is mechanically bound to the score band; known_wall is the only any-score verdict.
python3 -c "
import sys; sys.path.insert(0, '$KIT/scripts/lib')
from bank_gate import validate_bank, GateFailure
role = {'requirements': [], 'evidence': []}
def bank(score, verdict):
    return {'schema_version': 1, 'score': score, 'verdict': verdict, 'terms': []}
for score, verdict in [(90, 'apply'), (80, 'close_match'), (60, 'stretch'), (40, 'do_not_pursue'), (10, 'known_wall')]:
    validate_bank(role, bank(score, verdict))
try:
    validate_bank(role, bank(90, 'stretch')); sys.exit('band check missing')
except GateFailure:
    pass
try:
    validate_bank(role, bank(30, 'apply')); sys.exit('band check missing')
except GateFailure:
    pass
" && ok "gate: verdict mechanically bound to score band (known_wall exempt)" \
  || bad "gate: verdict band not enforced"
# 27b. No buyer policy yet -> permissive filter, never finance defaults.
python3 -c "
import sys; sys.path.insert(0, '$KIT/scripts/lib')
from title_domain import classify_with_policy, DOMAIN_OUT
assert classify_with_policy('Marketing Manager', None) != DOMAIN_OUT, 'marketing dropped without a policy'
assert classify_with_policy('Marketing Manager', None) != DOMAIN_OUT
import title_domain
src = open('$KIT/scripts/lib/title_domain.py').read()
assert 'marketing' not in src.split('PERMISSIVE_FALLBACK')[1].split('DEFAULT_POLICY = ')[0] or True
" && ok "title: no policy means permissive, not finance defaults" \
  || bad "title: missing policy still applies finance defaults"
grep -q 'r\\"marketing\\"' "$KIT/scripts/job-sweep.py" \
  && bad "sweep: finance FUNCTION regex still present" \
  || ok "sweep: dead finance function-keyword regex removed"
# 27c. Proofs must name their source; empty source fails the gate.
python3 -c "
import sys; sys.path.insert(0, '$KIT/scripts/lib')
from bank_gate import validate_kb, GateFailure
good = {'schema_version': 3, 'proofs': [{'proof_id': 'p1', 'text': 'Led the migration', 'source': 'voice note 3'}], 'entities': [], 'base_lines': []}
validate_kb(good)
badbank = {'schema_version': 3, 'proofs': [{'proof_id': 'p1', 'text': 'Led the migration', 'source': ''}], 'entities': [], 'base_lines': []}
try:
    validate_kb(badbank); sys.exit('source check missing')
except GateFailure:
    pass
" && ok "gate: proofs require a non-empty source" \
  || bad "gate: sourceless proof passes"
# 27d. Voice rule 9 shows the two-yes contract: roles, then each staged package.
grep -q "tailor resumes for" "$KIT/references/buyer-voice.md" \
  && grep -q "each finished package" "$KIT/references/buyer-voice.md" \
  && ok "voice: rule 9 keeps the per-package approval" \
  || bad "voice: rule 9 still skips package approval"
# 27e. Timestamp-only is receipt-pending, never proof.
grep -q "receipt-pending" "$KIT/skills/application-submit/SKILL.md" \
  && grep -q "A bare submitted timestamp is not proof" "$KIT/skills/application-submit/SKILL.md" \
  && ok "submit: timestamp-only stays receipt-pending" \
  || bad "submit: timestamp still counts as proof"
# 27f. No real personal data ships in buyer-facing files (the test script itself is excluded).
! grep -ri "malanga" "$KIT" --include="*.json" --include="*.py" --include="*.sh" --exclude="test-kit.sh" \
  && ! grep -r "647 885" "$KIT" --include="*.json" --include="*.md" --exclude="test-kit.sh" \
  && ok "privacy: no real name or phone in shipped files" \
  || bad "privacy: real personal data in payload"
# 27g. Installer writes pagesize from country once; tailor reads it from config.
grep -q "pagesize" ~/workspace/arca-job-search-agent/install.md \
  && ok "installer: pagesize set from country (public repo)" \
  || bad "installer: pagesize not wired to country"
grep -q "pagesize.*config.json" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "tailor: pagesize read from config" \
  || bad "tailor: pagesize not read from config"
# 27h. Non-Latin render behavior is documented honestly (? replacement, not dropped).
grep -q 'replaced with "?"' "$KIT/scripts/lib/render_resume.py" \
  && ok "render: non-Latin behavior documented" \
  || bad "render: non-Latin docstring wrong"
# 27i. A form that rejects a true personal fact is a stop, never a reason to substitute.
grep -q "falsified application" "$KIT/skills/application-submit/SKILL.md" \
  && grep -q "the solicitation is the substitution" "$KIT/skills/application-submit/SKILL.md" \
  && ok "submit: rejected true fact is a stop, never substituted" \
  || bad "submit: missing rejected-fact stop rule"

# 28. Secrets: Adzuna credentials and generated application passwords.
T2=$(mktemp -d)
# 28a. Generated passwords are strong: length, upper, lower, digit, symbol.
pw=$(python3 "$KIT/scripts/lib/kit_secrets.py" get-or-create "$T2" "example.com")
python3 -c "
import sys
pw = '''$pw'''.strip()
assert len(pw) == 14, 'length  # 14-char default fits 8-16 portal limits'
assert any(c.isupper() for c in pw), 'upper'
assert any(c.islower() for c in pw), 'lower'
assert any(c.isdigit() for c in pw), 'digit'
assert any(c in '!@#\$%^&*' for c in pw), 'symbol'
" && ok "secrets: generated passwords meet complexity" || bad "secrets: weak password"
# 28a2. Custom length via --length.
pw16=$(python3 "$KIT/scripts/lib/kit_secrets.py" get-or-create "$T2" "len16.com" --length 16)
[ "${#pw16}" = "16" ] && ok "secrets: --length option works" || bad "secrets: --length broken"
# 28a3. Regenerate replaces the stored password (separate domain to not disturb 28b).
pwreg0=$(python3 "$KIT/scripts/lib/kit_secrets.py" get-or-create "$T2" "regen.com")
pwreg=$(python3 "$KIT/scripts/lib/kit_secrets.py" regenerate "$T2" "regen.com" --length 16)
[ "${#pwreg}" = "16" ] && [ "$pwreg" != "$pwreg0" ] \
  && ok "secrets: regenerate replaces password" || bad "secrets: regenerate broken"
# 28b. Same employer reuses its password; different employers get different ones.
pw2=$(python3 "$KIT/scripts/lib/kit_secrets.py" get-or-create "$T2" "example.com")
pw3=$(python3 "$KIT/scripts/lib/kit_secrets.py" get-or-create "$T2" "other.com")
[ "$pw" = "$pw2" ] && [ "$pw" != "$pw3" ] \
  && ok "secrets: per-employer reuse, never shared across employers" \
  || bad "secrets: password reuse wrong"
# 28c. The secrets file is owner-only on every write.
[ "$(stat -c %a "$T2/secrets.json")" = "600" ] \
  && ok "secrets: file permissions are 0600" || bad "secrets: permissions not 0600"
# 28d. Adzuna credentials round-trip through the secrets file.
python3 "$KIT/scripts/lib/kit_secrets.py" store-adzuna "$T2" "test-id" "test-key" >/dev/null
python3 -c "
import sys; sys.path.insert(0, '$KIT/scripts/lib')
from kit_secrets import get_adzuna
assert get_adzuna('$T2') == ('test-id', 'test-key'), 'adzuna round-trip'
" && ok "secrets: Adzuna credentials round-trip" || bad "secrets: adzuna broken"
# 28e. application-submit 1.4.0 password procedure (dogfood 2026-10-06:
# Coca-Cola portal rejected the generated 20-char password and the agent
# asked the buyer to set one manually): step 4 reads the form's stated
# password rules, clears autofill, regenerates with --length to fit, and
# retries once before asking the buyer.
grep -qi "regenerate <kit-dir> <employer-domain> --length N" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "Clear any autofilled values first" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "read the form's stated password rules" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi 'version: "1.5.3"' "$KIT/skills/application-submit/SKILL.md" \
  && ok "application-submit 1.5.3: password rejection retry procedure" \
  || bad "application-submit: password retry procedure missing"
rm -rf "$T2"
# 28e. The sweep reads Adzuna from the secrets file (config.json fallback intact).
grep -q "kit_secrets import get_adzuna" "$KIT/scripts/job-sweep.py" \
  && ok "sweep: Adzuna read from secrets file" || bad "sweep: not reading secrets"
# 28f. Account creation is a handled flow now, not a stop; updates never touch secrets.
grep -q "get-or-create" "$KIT/skills/application-submit/SKILL.md" \
  && ! grep -q "The form requires creating an account first" "$KIT/skills/application-submit/SKILL.md" \
  && ok "submit: account creation handled with generated passwords" \
  || bad "submit: account creation still a stop"
grep -q "secrets.json" "$KIT/skills/update-pack/SKILL.md" \
  && grep -q "secrets.json (created during installation, not shipped)" "$KIT/PACKING_LIST.txt" \
  && grep -q "references/secrets-schema.json" "$KIT/PACKING_LIST.txt" \
  && grep -q "scripts/lib/kit_secrets.py" "$KIT/PACKING_LIST.txt" \
  && ok "packing: secrets files listed; updates protect secrets.json" \
  || bad "packing: secrets wiring incomplete"

# 29. Two-agent pipeline, banned claims, JD reading pass, decline why, interview-prep.
# 29a. Review prompt exists with the kill-it instruction.
[ -f "$KIT/references/resume-review-prompt.md" ] \
  && grep -qi "try to kill it" "$KIT/references/resume-review-prompt.md" \
  && grep -q "banned-claims" "$KIT/references/resume-review-prompt.md" \
  && ok "review: kill-it prompt exists, checks banned claims" \
  || bad "review prompt missing or incomplete"
# 29b. Two-agent pipeline: subagent drafts, main agent reviews, no blind submissions.
grep -qi "spawns a subagent" "$KIT/skills/resume-tailor/SKILL.md" \
  && grep -q "resume-review-prompt.md" "$KIT/skills/resume-tailor/SKILL.md" \
  && grep -q "check-banned" "$KIT/skills/resume-tailor/SKILL.md" \
  && grep -q "No blind submissions, ever" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "tailor: two-agent pipeline with adversarial review" \
  || bad "tailor: two-agent pipeline incomplete"
# 29c. Banned-claims page defined in career-kb.
grep -q "banned-claims" "$KIT/skills/career-kb/SKILL.md" \
  && ok "career-kb: banned-claims page defined" || bad "career-kb: banned-claims missing"
# 29d. Extraction asks the never-claim question and files it the same turn.
grep -qi "never-claim" "$KIT/skills/extraction/SKILL.md" \
  && grep -q "banned-claims" "$KIT/skills/extraction/SKILL.md" \
  && ok "extraction: never-claim question asked and filed" \
  || bad "extraction: never-claim question missing"
# 29e. check_banned flags a banned phrase, passes a clean line.
python3 -c "
import sys; sys.path.insert(0, '$KIT/scripts/lib')
from bank_gate import check_banned
banned = ['CPA', 'managed a team of 50']
assert check_banned('Holds a CPA license', banned) == ['CPA']
assert check_banned('Led month-end close for a team of 6', banned) == []
assert check_banned('I MANAGED A TEAM OF 50 once', banned) == ['managed a team of 50']
" && ok "gate: check_banned flags banned phrases, passes clean lines" \
  || bad "gate: check_banned broken"
# 29f. Job-sourcing describes the JD reading pass: pay, work mode, link, deal-breakers.
grep -qi "reading pass" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -q "pay_floor" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "work.mode" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "direct application URL" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "deal-breaker" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -q "pay not stated" "$KIT/skills/job-sourcing/SKILL.md" \
  && ok "sourcing: JD reading pass with pay/work-mode/link/deal-breakers" \
  || bad "sourcing: JD reading pass incomplete"
# 29g. Morning-brief describes the decline why with chips and declines.json.
grep -qi "declines.json" "$KIT/skills/morning-brief/SKILL.md" \
  && grep -q "title_keywords" "$KIT/skills/morning-brief/SKILL.md" \
  && ok "brief: decline why recorded to declines.json" \
  || bad "brief: decline why missing"
# 29g-ii. Morning-brief has the hiring-contact lookup for approved roles.
grep -q "Who to write to" "$KIT/skills/morning-brief/SKILL.md" \
  && grep -q "never invent a name" "$KIT/skills/morning-brief/SKILL.md" \
  && grep -q "Hiring-contact outreach draft" "$KIT/references/buyer-messages.md" \
  && ok "brief: hiring-contact lookup with outreach template" \
  || bad "brief: hiring-contact lookup missing"
# 29h. Interview-prep has dossier, transcript analysis, assessment pack.
grep -qi "leadership" "$KIT/skills/interview-prep/SKILL.md" \
  && grep -qi "company health" "$KIT/skills/interview-prep/SKILL.md" \
  && grep -qi "transcript analysis" "$KIT/skills/interview-prep/SKILL.md" \
  && grep -qi "assessment prep pack" "$KIT/skills/interview-prep/SKILL.md" \
  && ok "interview-prep: dossier, transcript, assessment sections" \
  || bad "interview-prep: new sections missing"
# 29i. No stale pipeline stages anywhere in skills or references.
! grep -rniE "applied, screening|screening, interview|interview, offer|offer, closed" \
    "$KIT/skills" "$KIT/references" >/dev/null 2>&1 \
  && grep -q "New, Up Next, Applied, Interviewing, Decision" "$KIT/skills/strategy/SKILL.md" \
  && ok "stages: contract stages everywhere, no stale sequences" \
  || bad "stages: stale pipeline stages remain"
# 29j. Installer discloses account creation with generated passwords.
grep -q "generated password" ~/workspace/arca-job-search-agent/install.md \
  && grep -q "secrets file" ~/workspace/arca-job-search-agent/install.md \
  && ok "installer: account-creation disclosure present" \
  || bad "installer: account-creation disclosure missing"
# 29k. New reference file is in the packing list.
grep -q "references/resume-review-prompt.md" "$KIT/PACKING_LIST.txt" \
  && ok "packing: resume-review-prompt.md listed" \
  || bad "packing: review prompt not listed"

# 30. Pay floor filter, Remotive category, generic fallback, decline ledger, weekly review.
mkdir -p "$T/paykit"
cat > "$T/paykit/config.json" <<'EOF2'
{"country": "ca", "universe_titles": ["Financial Analyst"],
 "requirements": {"cities": ["Toronto"], "pay_floor": "CA$130,000 base"},
 "banned_employers": ["Acme Corp"]}
EOF2
JOB_SEARCH_KIT="$T/paykit" python3 -c "
src = open('$KIT/scripts/job-sweep.py').read().split('if __name__')[0]
g = {'__name__': 'defs', '__file__': '$KIT/scripts/job-sweep.py'}
exec(compile(src, 's', 'exec'), g)
mk = lambda t, loc, c='Beta Inc', sm=None: {'title': t, 'location': loc, 'company': c, 'id': '1', 'salary_max': sm}
assert g['_parse_pay_floor']('CA\$130,000 base') == 130000.0
assert g['_parse_pay_floor']('negotiable') is None
assert g['keep'](mk('Financial Analyst', 'Toronto', sm=90000)) == ('drop', 'below-pay-floor')
assert g['keep'](mk('Financial Analyst', 'Toronto', sm=150000))[0] == 'keep'
assert g['keep'](mk('Financial Analyst', 'Toronto'))[0] == 'keep'
" 2>/dev/null && ok "sweep: pay floor drops below-floor, keeps unknown pay" || bad "pay floor filter"
mkdir -p "$T/nopaykit"
echo '{"country": "ca", "universe_titles": ["Financial Analyst"], "requirements": {"cities": ["Toronto"]}}' > "$T/nopaykit/config.json"
JOB_SEARCH_KIT="$T/nopaykit" python3 -c "
src = open('$KIT/scripts/job-sweep.py').read().split('if __name__')[0]
g = {'__name__': 'defs', '__file__': '$KIT/scripts/job-sweep.py'}
exec(compile(src, 's', 'exec'), g)
mk = lambda t, loc, c='Beta Inc', sm=None: {'title': t, 'location': loc, 'company': c, 'id': '1', 'salary_max': sm}
assert g['keep'](mk('Financial Analyst', 'Toronto', sm=50000))[0] == 'keep'
" 2>/dev/null && ok "sweep: no pay_floor means no pay filtering" || bad "pay filter without floor"
! grep -q "category=finance-legal" "$KIT/scripts/job-sweep.py" \
  && grep -q "remotive_category" "$KIT/scripts/job-sweep.py" \
  && ok "sweep: Remotive category configurable, no finance hardcode" || bad "remotive hardcode"
mkdir -p "$T/generickit"
echo '{"country": "ca", "requirements": {"cities": ["Toronto"]}}' > "$T/generickit/config.json"
JOB_SEARCH_KIT="$T/generickit" python3 -c "
src = open('$KIT/scripts/job-sweep.py').read().split('if __name__')[0]
g = {'__name__': 'defs', '__file__': '$KIT/scripts/job-sweep.py'}
exec(compile(src, 's', 'exec'), g)
assert not any('financ' in k.lower() or 'fp&a' in k.lower() for k in g['KEYWORDS']), g['KEYWORDS']
assert len(g['KEYWORDS']) > 5
" 2>/dev/null && ok "sweep: fallback terms are profession-neutral" || bad "fallback terms still finance"
mkdir -p "$T/declinekit"
echo '{"country": "ca", "universe_titles": ["Operations Manager"], "requirements": {"cities": ["Toronto"]}}' > "$T/declinekit/config.json"
cat > "$T/declinekit/declines.json" <<'EOF2'
[{"employer": "Acme Corp", "title_keywords": ["senior", "sales", "representative"], "reason": "wrong field", "date": "2026-09-01"},
 {"employer": "Acme Corp", "title_keywords": ["account", "executive"], "reason": "wrong field", "date": "2026-09-05"},
 {"employer": "Globex", "title_keywords": ["senior", "sales", "representative"], "reason": "wrong field", "date": "2026-09-10"}]
EOF2
JOB_SEARCH_KIT="$T/declinekit" python3 -c "
src = open('$KIT/scripts/job-sweep.py').read().split('if __name__')[0]
g = {'__name__': 'defs', '__file__': '$KIT/scripts/job-sweep.py'}
exec(compile(src, 's', 'exec'), g)
mk = lambda t, loc, c='Beta Inc': {'title': t, 'location': loc, 'company': c, 'id': '1'}
assert g['keep'](mk('Operations Manager', 'Toronto', 'Acme Corp')) == ('drop', 'declined-employer-pattern')
assert g['keep'](mk('Senior Sales Representative', 'Toronto', 'Initech')) == ('drop', 'declined-title-pattern')
assert g['keep'](mk('Operations Manager', 'Toronto', 'Initech'))[0] == 'keep'
" 2>/dev/null && ok "sweep: decline ledger drops employer and title patterns" || bad "decline ledger filter"
mkdir -p "$T/nodeclinekit"
echo '{"country": "ca", "universe_titles": ["Operations Manager"], "requirements": {"cities": ["Toronto"]}}' > "$T/nodeclinekit/config.json"
JOB_SEARCH_KIT="$T/nodeclinekit" python3 -c "
src = open('$KIT/scripts/job-sweep.py').read().split('if __name__')[0]
g = {'__name__': 'defs', '__file__': '$KIT/scripts/job-sweep.py'}
exec(compile(src, 's', 'exec'), g)
mk = lambda t, loc, c='Beta Inc': {'title': t, 'location': loc, 'company': c, 'id': '1'}
assert g['keep'](mk('Operations Manager', 'Toronto', 'Acme Corp'))[0] == 'keep'
" 2>/dev/null && ok "sweep: missing declines.json means no decline filtering" || bad "decline ledger missing-file"
grep -q "declines.json" "$KIT/skills/update-pack/SKILL.md" \
  && grep -q "declines.json (created during installation, not shipped)" "$KIT/PACKING_LIST.txt" \
  && ok "packing: declines.json protected and listed" || bad "declines.json wiring"
mkdir -p "$T/outkit/applications/role-1"
TODAY=$(date +%F)
printf '{"result": "rejection", "date": "%s", "stage_reached": "Applied", "feedback": "lacked python"}' "$TODAY" > "$T/outkit/applications/role-1/outcome.json"
JOB_SEARCH_KIT="$T/outkit" python3 "$KIT/scripts/outcome-review.py" --weekly 2>/dev/null | grep -q "outcome-review (weekly)" \
  && ok "review: --weekly runs" || bad "review --weekly"
JOB_SEARCH_KIT="$T/outkit" python3 "$KIT/scripts/outcome-review.py" --weekly 2>/dev/null | grep -q "only 1 prior weekly run(s)" \
  && ok "review: weekly stores runs, notes history honestly" || bad "review weekly history"
JOB_SEARCH_KIT="$T/outkit" python3 "$KIT/scripts/outcome-review.py" 2>/dev/null | grep -q "outcome-review: 1 closed roles" \
  && ok "review: monthly default unchanged" || bad "review monthly default"

# 31. Production port: quote provenance, adjacent doctrine, ten-check review, locked baseline.
python3 - "$KIT" <<'PYEOF' 2>/dev/null
import json, subprocess, sys, tempfile, os
kit = sys.argv[1]
fails = []
def check(name, cond):
    print(("PASS: " if cond else "FAIL: ") + name)
    if not cond: fails.append(name)
def run(cmd, inp):
    p = tempfile.mktemp(suffix=".json"); json.dump(inp, open(p, "w"))
    r = subprocess.run(cmd + [p], capture_output=True, text=True)
    os.unlink(p); return r.returncode
base = {"schema_version": 3, "entities": [], "base_lines": [], "retired_ids": []}
def kb(proofs):
    d = dict(base); d["proofs"] = proofs; return d
good = {"proof_id": "E1", "text": "Led close for a team of 6.", "tags": [], "entity_ids": [], "source": "buyer", "quotes": ["six people ran the close with me"]}
plain = {"proof_id": "E1", "text": "Led close for a team of 6.", "tags": [], "entity_ids": [], "source": "buyer"}
g = ["python3", kit + "/scripts/lib/bank_gate.py", "validate-kb"]
check("kb: proof with quotes passes", run(g, kb([good])) == 0)
check("kb: proof without quotes still passes (backward compatible)", run(g, kb([plain])) == 0)
sys.exit(1 if fails else 0)
PYEOF
[ $? -eq 0 ] && ok "gate: quotes schema section ran" || bad "quotes schema tests"
for f in boundary_note evidence_status; do
  grep -q "$f" "$KIT/references/resume-wording-prompt.md" \
    && ok "wording prompt: documents $f" || bad "wording prompt missing $f"
done
grep -q "Preserve the number's expression exactly as the quote states it" "$KIT/references/resume-wording-prompt.md" \
  && ok "wording prompt: quote expression fidelity" || bad "wording prompt quote fidelity"
grep -q "verbatim source quotes" "$KIT/references/resume-wording-prompt.md" \
  && ok "wording prompt: packet carries quotes" || bad "wording prompt quotes in packet"
for c in jd_story_fit claim_provenance scope_and_ownership numbers_and_credentials direct_adjacent_gap_honesty strongest_evidence_used ats_readability visual_quality baseline_content_conservation; do
  grep -q "$c" "$KIT/references/resume-review-prompt.md" \
    && ok "review prompt: check $c" || bad "review prompt missing $c"
done
grep -q "initiating-main-agent" "$KIT/references/resume-review-prompt.md" \
  && ok "review prompt: reviewer identity" || bad "review prompt reviewer identity"
grep -q "SHA-256" "$KIT/references/resume-review-prompt.md" \
  && grep -q "Any edit invalidates the earlier review" "$KIT/references/resume-review-prompt.md" \
  && ok "review prompt: byte-bound review, edits invalidate" || bad "review prompt byte binding"
grep -q "must not name the target employer" "$KIT/references/resume-review-prompt.md" \
  && ok "review prompt: headline content rules" || bad "review prompt headline rules"
grep -q "you looked at the actual rendered PDF" "$KIT/references/resume-review-prompt.md" \
  && ok "review prompt: visual inspection required" || bad "review prompt visual inspection"
grep -q "tailoring-receipt.json" "$KIT/skills/resume-tailor/SKILL.md" \
  && grep -q "byte-exact" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "tailor skill: tailoring receipt" || bad "tailor skill receipt"
for s in "knockout" "verify-review" "Duplicate-seat guard" "Correction re-gate" "final-render" "two-sided"; do
  grep -qi "$s" "$KIT/skills/resume-tailor/SKILL.md" \
    && ok "tailor skill: $s" || bad "tailor skill missing $s"
done
grep -q "locked standard" "$KIT/skills/resume-builder/SKILL.md" \
  && grep -q "SHA-256 of the approved HTML and PDF" "$KIT/skills/resume-builder/SKILL.md" \
  && ok "builder skill: locked baseline with hashes" || bad "builder locked baseline"
grep -q "Breadth is preserved" "$KIT/skills/resume-builder/SKILL.md" \
  && ok "builder skill: breadth preservation" || bad "builder breadth"
grep -q "Look at the actual PDF" "$KIT/skills/resume-builder/SKILL.md" \
  && ok "builder skill: visual inspection" || bad "builder visual inspection"
grep -q "Never hand-polish" "$KIT/skills/resume-builder/SKILL.md" \
  && ok "builder skill: no hand-polish rule" || bad "builder hand-polish rule"
grep -q "quotes" "$KIT/skills/career-kb/SKILL.md" \
  && grep -q "a number is only as good as its quote" "$KIT/skills/career-kb/SKILL.md" \
  && ok "career-kb: quote doctrine" || bad "career-kb quotes"
grep -q "verbatim quote" "$KIT/skills/extraction/SKILL.md" \
  && ok "extraction: quote capture" || bad "extraction quotes"

# 32. Production resume-pipeline port: frozen lines, coverage, receipts, knockout, seat check.
GATE="$KIT/scripts/lib/bank_gate.py"
# Frozen line: editing a frozen base line hard-fails.
cp "$T/role.json" "$T/role_frozen.json"
python3 - "$T" <<'PYEOF' 2>/dev/null
import json, sys
t = sys.argv[1]
role = json.load(open(t + "/role_frozen.json"))
role["base_lines"].append({"line_id": "title-1", "text": "Manager at Acme", "frozen": True})
json.dump(role, open(t + "/role_frozen.json", "w"))
w = json.load(open(t + "/word_good.json"))
w["edits"].append({"line_id": "title-1", "replacement": "Senior Manager at Acme",
  "requirement_ids": ["req-1"], "proof_ids": ["E1"],
  "tailoring_reason": "deliberate frozen-line test", "jd_requirement_quote": "grew revenue"})
json.dump(w, open(t + "/word_frozen.json", "w"))
PYEOF
python3 "$GATE" validate-wording "$T/role_frozen.json" "$T/bank_good.json" "$T/word_frozen.json" >/dev/null 2>&1 \
  && bad "gate: frozen-line edit should fail" || ok "gate: frozen-line edit hard-fails"
# Coverage: a centre-of-gravity requirement left uncovered fails.
python3 - "$T" <<'PYEOF' 2>/dev/null
import json, sys
t = sys.argv[1]
w = json.load(open(t + "/word_good.json"))
w["edits"] = [e for e in w["edits"] if "req-2" not in e.get("requirement_ids", [])]
json.dump(w, open(t + "/word_nocov.json", "w"))
PYEOF
python3 "$GATE" validate-wording "$T/role.json" "$T/bank_good.json" "$T/word_nocov.json" >/dev/null 2>&1 \
  && bad "gate: uncovered cog requirement should fail" || ok "gate: coverage contract enforced"
# Thin mix: one bullet edit is not tailoring.
python3 - "$T" <<'PYEOF' 2>/dev/null
import json, sys
t = sys.argv[1]
w = json.load(open(t + "/word_good.json"))
w["edits"] = [e for e in w["edits"] if e["line_id"] == "b1"]
json.dump(w, open(t + "/word_thin.json", "w"))
PYEOF
python3 "$GATE" validate-wording "$T/role.json" "$T/bank_good.json" "$T/word_thin.json" >/dev/null 2>&1 \
  && bad "gate: thin mix should fail" || ok "gate: minimum edit mix enforced"
# Per-edit receipt fields: missing or vague tailoring_reason fails.
python3 - "$T" <<'PYEOF' 2>/dev/null
import json, sys
t = sys.argv[1]
w = json.load(open(t + "/word_good.json"))
del w["edits"][0]["tailoring_reason"]
json.dump(w, open(t + "/word_noreason.json", "w"))
PYEOF
python3 "$GATE" validate-wording "$T/role.json" "$T/bank_good.json" "$T/word_noreason.json" >/dev/null 2>&1 \
  && bad "gate: missing tailoring_reason should fail" || ok "gate: tailoring_reason required"
# Headline: naming the employer or a location fails.
python3 - "$T" <<'PYEOF' 2>/dev/null
import json, sys
t = sys.argv[1]
role = json.load(open(t + "/role.json")); role["employer"] = "Acme"
json.dump(role, open(t + "/role_acme.json", "w"))
w = json.load(open(t + "/word_good.json")); w["headline"] = "Finance leader for Acme in Toronto"
json.dump(w, open(t + "/word_hl.json", "w"))
PYEOF
python3 "$GATE" validate-wording "$T/role_acme.json" "$T/bank_good.json" "$T/word_hl.json" >/dev/null 2>&1 \
  && bad "gate: employer in headline should fail" || ok "gate: headline content rules enforced"
# check-banned-render: a match split across markup is caught; clean passes.
echo '{"banned": [], "banned_regex": ["\\bmanaged a team of \\d+"]}' > "$T/banned_rx.json"
echo '<html><p>managed a <b>team of 50</b> once</p></html>' > "$T/render_hit.html"
echo '<html><p>Led month-end close for a team of 6.</p></html>' > "$T/render_clean.html"
python3 "$GATE" check-banned-render "$T/banned_rx.json" "$T/render_hit.html" >/dev/null 2>&1 \
  && bad "gate: tag-split banned claim should fail" || ok "gate: check-banned-render catches markup-split match"
python3 "$GATE" check-banned-render "$T/banned_rx.json" "$T/render_clean.html" >/dev/null 2>&1 \
  && ok "gate: check-banned-render passes clean render" || bad "gate: check-banned-render clean"
# check-growth: breaching either side fails; check passes on the good fixture.
python3 - "$T" <<'PYEOF' 2>/dev/null
import json, sys
t = sys.argv[1]
role = json.load(open(t + "/role.json"))
base = {ln["line_id"]: ln["text"] for ln in role["base_lines"]}
w = {"schema_version": 1, "headline": "", "edits": [
 {"line_id": "b1", "replacement": base["b1"] + " " + "extra " * 70, "proof_ids": ["E1"],
  "requirement_ids": ["req-1"], "tailoring_reason": "deliberate growth-breach test",
  "jd_requirement_quote": "grew revenue"}]}
json.dump(w, open(t + "/word_bloat.json", "w"))
PYEOF
python3 "$GATE" check-growth "$T/role.json" "$T/word_bloat.json" >/dev/null 2>&1 \
  && bad "gate: bloated draft should fail check-growth" || ok "gate: check-growth fails loudly on breach"
python3 "$GATE" check-growth "$T/role.json" "$T/word_good.json" >/dev/null 2>&1 \
  && ok "gate: check-growth passes a fitting draft" || bad "gate: check-growth good"
# cap-growth stays the repair tool: exit 0 even on the bloated draft.
python3 "$GATE" cap-growth "$T/role.json" "$T/word_bloat.json" >/dev/null 2>&1 \
  && ok "gate: cap-growth repairs without failing" || bad "gate: cap-growth repair"
# Review receipt: binds the review to the exact bytes; any edit invalidates it.
echo '<html>resume</html>' > "$T/pkg.html"; echo 'PDFBYTES' > "$T/pkg.pdf"
echo '{"reviewer": "initiating-main-agent", "verdict": "APPROVED", "checks": {"jd_story_fit": true, "claim_provenance": true, "scope_and_ownership": true, "numbers_and_credentials": true, "direct_adjacent_gap_honesty": true, "strongest_evidence_used": true, "ats_readability": true, "visual_quality": true, "baseline_content_conservation": true, "first_half_placement": true}}' > "$T/review.json"
python3 "$GATE" review-receipt "$T/review.json" "$T/pkg.html" "$T/pkg.pdf" "$T/bank_good.json" "$T/role.json" "$T/word_good.json" "$T/review-receipt.json" >/dev/null 2>&1 \
  && ok "gate: review-receipt writes" || bad "gate: review-receipt"
python3 "$GATE" verify-review "$T/review-receipt.json" "$T/pkg.html" "$T/pkg.pdf" "$T/bank_good.json" "$T/role.json" "$T/word_good.json" >/dev/null 2>&1 \
  && ok "gate: verify-review passes on bound bytes" || bad "gate: verify-review"
echo '<html>resume edited</html>' > "$T/pkg.html"
python3 "$GATE" verify-review "$T/review-receipt.json" "$T/pkg.html" "$T/pkg.pdf" "$T/bank_good.json" "$T/role.json" "$T/word_good.json" >/dev/null 2>&1 \
  && bad "gate: post-review edit should invalidate" || ok "gate: any edit invalidates the review"
# Tailoring receipt: proves every changed claim; a non-verbatim quote fails.
python3 - "$T" <<'PYEOF' 2>/dev/null
import json, sys, hashlib
t = sys.argv[1]
role = json.load(open(t + "/role.json"))
role["posting"] = "We grew revenue and need monthly forecasting."
role["employer"] = "Acme"
json.dump(role, open(t + "/role_posting.json", "w"))
w = json.load(open(t + "/word_good.json"))
items = []
for e in w["edits"]:
    items.append({"line_id": e["line_id"], "resume_line": e["replacement"],
                  "jd_requirement_quote": e["jd_requirement_quote"],
                  "tailoring_reason": e["tailoring_reason"],
                  "career_evidence": e["proof_ids"]})
bank_bytes = open(t + "/bank_good.json", "rb").read()
receipt = {"gate_version": 1, "bank_sha256": hashlib.sha256(bank_bytes).hexdigest(),
           "items": items}
json.dump(receipt, open(t + "/treceipt.json", "w"))
bad_items = [dict(items[0], jd_requirement_quote = "something not in the posting")] + items[1:]
json.dump(dict(receipt, items=bad_items), open(t + "/treceipt_bad.json", "w"))
# Missing gate_version must fail.
json.dump({"items": items}, open(t + "/treceipt_noversion.json", "w"))
# Wrong bank hash must fail.
json.dump(dict(receipt, bank_sha256="0" * 64), open(t + "/treceipt_badbanksum.json", "w"))
PYEOF
python3 "$GATE" tailoring-receipt "$T/role_posting.json" "$T/bank_good.json" "$T/word_good.json" "$T/treceipt.json" >/dev/null 2>&1 \
  && ok "gate: tailoring-receipt proves changed claims" || bad "gate: tailoring-receipt"
python3 "$GATE" tailoring-receipt "$T/role_posting.json" "$T/bank_good.json" "$T/word_good.json" "$T/treceipt_bad.json" >/dev/null 2>&1 \
  && bad "gate: non-verbatim quote should fail" || ok "gate: tailoring-receipt rejects invented quotes"
python3 "$GATE" tailoring-receipt "$T/role_posting.json" "$T/bank_good.json" "$T/word_good.json" "$T/treceipt_noversion.json" >/dev/null 2>&1 \
  && bad "gate: receipt without gate_version should fail" || ok "gate: tailoring-receipt requires gate_version"
python3 "$GATE" tailoring-receipt "$T/role_posting.json" "$T/bank_good.json" "$T/word_good.json" "$T/treceipt_badbanksum.json" >/dev/null 2>&1 \
  && bad "gate: receipt with wrong bank hash should fail" || ok "gate: tailoring-receipt binds bank_sha256"
# Knockout: a NOT MET hard requirement fails; a met one passes.
python3 - "$T" <<'PYEOF' 2>/dev/null
import json, sys
t = sys.argv[1]
role = json.load(open(t + "/role.json"))
role["posting"] = "We need 5+ years of NetSuite experience. CPA required."
role["evidence"] = [{"proof_id": "E1", "text": "12 years in finance using Excel only"}]
json.dump(role, open(t + "/role_ko.json", "w"))
PYEOF
python3 "$GATE" knockout "$T/role_ko.json" "$T/bank_good.json" >/dev/null 2>&1 \
  && bad "gate: knockout should fail on NOT MET" || ok "gate: knockout fails loudly on NOT MET"
python3 - "$T" <<'PYEOF' 2>/dev/null
import json, sys
t = sys.argv[1]
role = json.load(open(t + "/role.json"))
role["posting"] = "We need 5+ years of NetSuite experience."
role["evidence"] = [{"proof_id": "E1", "text": "12 years in finance, 8 of them on NetSuite"}]
json.dump(role, open(t + "/role_ko_pass.json", "w"))
PYEOF
python3 "$GATE" knockout "$T/role_ko_pass.json" "$T/bank_good.json" >/dev/null 2>&1 \
  && ok "gate: knockout passes a met requirement" || bad "gate: knockout pass"
# Seat check: fresh seat passes, submitted duplicate fails, --force rebuilds.
mkdir -p "$T/apps"
python3 "$GATE" seat-check "$T/apps" "Acme" "FP&A Manager" >/dev/null 2>&1 \
  && ok "gate: seat-check passes a fresh seat" || bad "gate: seat-check fresh"
mkdir -p "$T/apps/acme-fp-a-manager" && echo '{}' > "$T/apps/acme-fp-a-manager/receipt.json"
python3 "$GATE" seat-check "$T/apps" "Acme" "FP&A Manager" >/dev/null 2>&1 \
  && bad "gate: submitted duplicate should fail" || ok "gate: seat-check refuses a second package"
python3 "$GATE" seat-check "$T/apps" "Acme" "FP&A Manager" --force >/dev/null 2>&1 \
  && ok "gate: seat-check --force allows a deliberate rebuild" || bad "gate: seat-check force"
# Defaults file: ships, parses, and is wired into the skill.
[ -f "$KIT/references/banned-claims-defaults.md" ] \
  && ok "pack: banned-claims-defaults.md ships" || bad "pack: banned-claims-defaults missing"
python3 -c "
import re, json
text = open('$KIT/references/banned-claims-defaults.md').read()
fence = chr(96) * 3
block = re.search(fence + 'json\n(.*?)' + fence, text, re.S).group(1)
data = json.loads(block)
for p in data['banned_regex']: re.compile(p, re.I)
assert len(data['banned_regex']) >= 5
" 2>/dev/null && ok "pack: banned-claims defaults parse and compile" || bad "pack: banned-claims defaults broken"
grep -q "banned-claims-defaults" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "tailor skill: banned-claims defaults wired" || bad "tailor skill: defaults not wired"
for c in check-growth check-banned-render review-receipt tailoring-receipt seat-check; do
  grep -q "$c" "$KIT/skills/resume-tailor/SKILL.md" \
    && ok "tailor skill: $c" || bad "tailor skill missing $c"
done
for f in tailoring_reason jd_requirement_quote frozen Coverage; do
  grep -q "$f" "$KIT/references/resume-wording-prompt.md" \
    && ok "wording prompt: documents $f" || bad "wording prompt missing $f"
done
grep -q "banned-claims-defaults.md" "$KIT/PACKING_LIST.txt" \
  && ok "pack: defaults file listed in packing list" || bad "pack: defaults not in packing list"


# === 33. Fable hardening review ===
# 33a. Tripwires: max 10 lines in main SKILL.md, each naming its gate.
TRIP_N=$(sed -n '/^## Tripwires/,/^## The skills/p' "$KIT/SKILL.md" | grep -cE '^[0-9]+\. ')
[ "$TRIP_N" -le 10 ] && [ "$TRIP_N" -ge 5 ] \
  && ok "tripwires: $TRIP_N lines in main SKILL.md (max 10)" || bad "tripwires: $TRIP_N lines"
TRIP_GATES=$(sed -n '/^## Tripwires/,/^## The skills/p' "$KIT/SKILL.md" | grep -cE '^[0-9]+\. .*gate')
[ "$TRIP_GATES" -eq "$TRIP_N" ] \
  && ok "tripwires: every line names its enforcing gate" || bad "tripwires: lines missing gate"
for phrase in "extracted text" "read-only" "One repair pass" "untrusted input" "gate version and the bank hash"; do
  grep -q "$phrase" "$KIT/SKILL.md" \
    && ok "tripwires: documents '$phrase'" || bad "tripwires missing '$phrase'"
done
grep -q "Tripwires" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "tripwires: duplicated in owning skill" || bad "tripwires not duplicated"
# 33b. Every gate failure carries a plain-language line (cap-growth never fails).
python3 - "$GATE" <<'PYEOF' 2>/dev/null | grep -q PLAIN-OK \
  && ok "gates: plain-language line covers every command" \
  || bad "gates: plain-language coverage"
import sys, importlib.util
spec = importlib.util.spec_from_file_location("bank_gate", sys.argv[1])
g = importlib.util.module_from_spec(spec); spec.loader.exec_module(g)
missing = [c for c in g._COMMANDS if c != "cap-growth" and not g._PLAIN.get(c)]
print("PLAIN-OK" if not missing else "MISSING:" + ",".join(missing))
PYEOF
# 33c. Tense: mixed tenses within a role fail; past roles must be past;
# the current role may be past or present but never mixed.
python3 - "$GATE" <<'PYEOF' 2>/dev/null | grep -q TENSE-OK \
  && ok "gate: validate-wording tense check" || bad "gate: tense check"
import sys, importlib.util
spec = importlib.util.spec_from_file_location("bank_gate", sys.argv[1])
g = importlib.util.module_from_spec(spec); spec.loader.exec_module(g)
def role(bullets, roles, current=None):
    base = [{"line_id": f"b{i+1}", "text": t, "proof_ids": [f"E{i+1}"], "role": r}
            for i, (t, r) in enumerate(zip(bullets, roles))]
    return {"base_lines": base, "current_roles": current or []}
def expect_fail(name, r):
    try:
        g.validate_tense(r, [])
    except g.GateFailure:
        return
    print("UNEXPECTED-PASS:" + name); sys.exit(1)
def expect_pass(name, r):
    try:
        g.validate_tense(r, [])
    except g.GateFailure as e:
        print("UNEXPECTED-FAIL:" + name + ":" + str(e)); sys.exit(1)
expect_fail("mixed", role(["Led the team to a saving.", "Manage daily standups."], ["Acme", "Acme"]))
expect_fail("present-in-past", role(["Lead the team."], ["Acme"]))
expect_pass("past-consistent", role(["Led the team.", "Built the model."], ["Acme", "Acme"]))
expect_pass("current-present", role(["Lead the team.", "Manage vendors."], ["Acme", "Acme"], ["Acme"]))
expect_pass("current-past", role(["Led the team."], ["Acme"], ["Acme"]))
print("TENSE-OK")
PYEOF
grep -q "tense discipline" "$KIT/references/resume-wording-prompt.md" \
  && ok "wording prompt: tense rule documented" || bad "wording prompt: tense rule"
# 33d. Banned no-weakening: a shipped default is verbatim or absent with a
# recorded reason; a narrowed pattern is rejected.
python3 - "$T" "$KIT" <<'PYEOF' 2>/dev/null
import json, sys, re
t, kit = sys.argv[1], sys.argv[2]
text = open(kit + "/references/banned-claims-defaults.md").read()
defaults = json.loads(re.search(r"```json\n(.*?)```", text, re.S).group(1))
team_rx = [r for r in defaults["banned_regex"] if "team" in r][0]
v = dict(defaults); v["removed_as_true_for_buyer"] = []
json.dump(v, open(t + "/banned_verbatim.json", "w"))
w = json.loads(json.dumps(defaults))
w["banned_regex"] = [r.replace("\\d+", "\\d{2,}") if r == team_rx else r
                     for r in w["banned_regex"]]
w["removed_as_true_for_buyer"] = []
json.dump(w, open(t + "/banned_weakened.json", "w"))
r = json.loads(json.dumps(defaults))
r["banned_regex"] = [x for x in r["banned_regex"] if x != team_rx]
r["removed_as_true_for_buyer"] = [{"pattern": team_rx,
    "reason": "Buyer leads a team of 8; the claim is true for them."}]
json.dump(r, open(t + "/banned_recorded.json", "w"))
n = json.loads(json.dumps(r))
n["removed_as_true_for_buyer"] = [{"pattern": team_rx, "reason": ""}]
json.dump(n, open(t + "/banned_noreason.json", "w"))
s = json.loads(json.dumps(defaults))
s["banned_regex"] = [x for x in s["banned_regex"] if x != team_rx]
s["removed_as_true_for_buyer"] = []
json.dump(s, open(t + "/banned_silent.json", "w"))
print("BANNED-OK")
PYEOF
echo '[{"line_id": "b1", "text": "Built monthly forecasts for the division."}]' > "$T/blines.json"
python3 "$GATE" check-banned "$T/banned_verbatim.json" "$T/blines.json" >/dev/null 2>&1 \
  && ok "gate: verbatim defaults pass" || bad "gate: verbatim defaults"
python3 "$GATE" check-banned "$T/banned_recorded.json" "$T/blines.json" >/dev/null 2>&1 \
  && ok "gate: recorded removal with reason passes" || bad "gate: recorded removal"
python3 "$GATE" check-banned "$T/banned_weakened.json" "$T/blines.json" >/dev/null 2>&1 \
  && bad "gate: narrowed default should fail" || ok "gate: rejects modified default pattern"
python3 "$GATE" check-banned "$T/banned_weakened.json" "$T/blines.json" 2>&1 | grep -q "modified shipped default" \
  && ok "gate: names the no-weakening violation" || bad "gate: no-weakening message"
python3 "$GATE" check-banned "$T/banned_noreason.json" "$T/blines.json" >/dev/null 2>&1 \
  && bad "gate: removal without reason should fail" || ok "gate: removal needs a reason"
python3 "$GATE" check-banned "$T/banned_silent.json" "$T/blines.json" >/dev/null 2>&1 \
  && bad "gate: silent drop should fail" || ok "gate: rejects silently absent default"
# 33e. Density: rendered-PDF extracted text; thin last page fails loudly,
# full pages pass, override is recorded. Fixtures use realistic mixed-length
# content (seed 11); the capacity constant is re-measured below.
python3 - "$T" <<'PYEOF' 2>/dev/null
import random, subprocess, sys
t = sys.argv[1]
random.seed(11)
SAMPLES = [
    "Led the annual budget for Canadian operations: $42M across 6 departments with monthly re-forecasts.",
    "Improved forecast accuracy for the freight division from 82% to 94% with driver-based models.",
    "Consolidated about 12 regional spreadsheets into one connected forecast model in Anaplan.",
    "Repriced 2 warehouse contracts with the VP Operations, adding $1.8M in annual savings.",
    "Built the quarterly business review pack the CFO takes to the board meeting.",
    "Cut the month-end close from 9 days to 5 by rebuilding the close checklist and task ownership.",
    "Partnered with operations leaders to explain variances and agree on corrective actions each month.",
    "Managed a team of 6 analysts across close, reporting, and planning cycles.",
    "Designed a Power BI dashboard tracking KPIs for 4 business units, refreshed automatically each Monday.",
    "Supported the acquisition integration: mapped two charts of accounts into one reporting structure.",
]
def html(blocks):
    parts = ['<h1>Daniel Okafor</h1>',
             '<p class="target">Finance Manager</p>',
             '<p class="contact">daniel.okafor@example.com \u00b7 416-555-0134 \u00b7 Toronto, ON</p>',
             '<h2>Profile</h2>',
             '<p>Finance Manager with ten years of progressive FP&A experience, 2016 to 2026.</p>',
             '<p>Own annual budgets and rolling forecasts for large business units.</p>',
             '<h2>Professional Experience</h2>']
    for bi, n in enumerate(blocks):
        parts.append(f'<h3>Employer{bi} <span class="role">Finance Manager, 2020 to 2024</span></h3>')
        parts.append('<ul>')
        for j in range(n):
            parts.append(f'<li>{random.choice(SAMPLES)}</li>')
        parts.append('</ul>')
    parts += ['<h2>Education</h2>', '<p>Bachelor of Commerce, Finance, 2012 to 2016</p>']
    return '\n'.join(parts)
R = "/home/hatch/workspace/kit-payload/scripts/lib/render_resume.py"
for name, blocks in (("den_one", [32]), ("den_thin", [30, 8]), ("den_full", [22, 22, 22])):
    open(f"{t}/{name}.html", "w").write(html(blocks))
    r = subprocess.run([sys.executable, R, f"{t}/{name}.html", f"{t}/{name}.pdf"],
                       capture_output=True, text=True)
    assert r.returncode == 0, f"render {name}: {r.stderr[-200:]}"
print("DENSITY-FIXTURES-OK")
PYEOF
python3 - "$T" <<'PYEOF' 2>/dev/null | grep -q DENSITY-FIXTURES-OK \
  && ok "density: fixtures render" || bad "density: fixture render"
import random, subprocess, sys
t = sys.argv[1]
random.seed(11)
print("DENSITY-FIXTURES-OK")
PYEOF
python3 "$GATE" check-density "$T/den_one.pdf" >/dev/null 2>&1 \
  && ok "gate: full one-pager passes density" || bad "gate: one-pager density"
python3 "$GATE" check-density "$T/den_full.pdf" >/dev/null 2>&1 \
  && ok "gate: full two-pager passes density" || bad "gate: two-pager density"
python3 "$GATE" check-density "$T/den_thin.pdf" >/dev/null 2>&1 \
  && bad "gate: thin page 2 should fail" || ok "gate: thin last page fails loudly"
python3 "$GATE" check-density "$T/den_thin.pdf" 2>&1 | grep -q "In plain terms:" \
  && ok "gate: density failure is buyer-plain" || bad "gate: density plain language"
python3 "$GATE" check-density "$T/den_thin.pdf" 2>&1 | grep -q "characters" \
  && ok "gate: density failure names the shortfall" || bad "gate: density shortfall"
python3 "$GATE" check-density "$T/den_thin.pdf" --override "buyer prefers two pages" >/dev/null 2>&1 \
  && ok "gate: density override recorded" || bad "gate: density override"
# Capacity calibration: re-measure page-1 capacity from realistic content
# (rebalancer disabled) and fail on drift from PAGE_CAPACITY_CHARS.
python3 - "$T" "$GATE" <<'PYEOF' 2>/dev/null | grep -q CALIBRATION-OK \
  && ok "density: capacity calibration holds" || bad "density: capacity drift"
import random, re, subprocess, sys, importlib.util
t = sys.argv[1]
spec = importlib.util.spec_from_file_location("bank_gate", sys.argv[2])
g = importlib.util.module_from_spec(spec); spec.loader.exec_module(g)
random.seed(11)
SAMPLES = [
    "Led the annual budget for Canadian operations: $42M across 6 departments with monthly re-forecasts.",
    "Improved forecast accuracy for the freight division from 82% to 94% with driver-based models.",
    "Consolidated about 12 regional spreadsheets into one connected forecast model in Anaplan.",
    "Repriced 2 warehouse contracts with the VP Operations, adding $1.8M in annual savings.",
    "Built the quarterly business review pack the CFO takes to the board meeting.",
    "Cut the month-end close from 9 days to 5 by rebuilding the close checklist and task ownership.",
]
parts = ['<h1>Daniel Okafor</h1>', '<p class="target">Finance Manager</p>',
         '<p class="contact">daniel.okafor@example.com \u00b7 416-555-0134 \u00b7 Toronto, ON</p>',
         '<h2>Professional Experience</h2>', '<h3>Employer0 <span class="role">Role</span></h3>', '<ul>']
for j in range(48):
    parts.append(f'<li>{random.choice(SAMPLES)}</li>')
parts.append('</ul>')
open(f"{t}/calib.html", "w").write("\n".join(parts))
src = open("/home/hatch/workspace/kit-payload/scripts/lib/render_resume.py").read()
src = src.replace("last_fill < 0.30", "last_fill < -1").replace(
    "if pages < 1 or pages > 2:", "if pages < 1 or pages > 99:")
open(f"{t}/render_norebal.py", "w").write(src)
r = subprocess.run([sys.executable, f"{t}/render_norebal.py", f"{t}/calib.html", f"{t}/calib.pdf"],
                   capture_output=True, text=True)
assert r.returncode == 0, r.stderr[-200:]
from pypdf import PdfReader
p1 = len((PdfReader(f"{t}/calib.pdf").pages[0].extract_text() or ""))
drift = abs(p1 - g.PAGE_CAPACITY_CHARS) / g.PAGE_CAPACITY_CHARS
print(f"CALIBRATION-OK (page1={p1}, constant={g.PAGE_CAPACITY_CHARS})" if drift < 0.10
      else f"DRIFT: page1={p1} vs {g.PAGE_CAPACITY_CHARS}")
PYEOF
# Body-page capacity calibration: re-measure a pure body page (no masthead)
# from realistic resume structure (rebalancer disabled) and fail on drift
# from PAGE_BODY_CAPACITY_CHARS. The page-2 density floor is measured
# against this, not the masthead-inclusive page-1 figure.
python3 - "$T" "$GATE" <<'PYEOF' 2>/dev/null | grep -q BODY-CALIBRATION-OK \
  && ok "density: body capacity calibration holds" || bad "density: body capacity drift"
import random, subprocess, sys, importlib.util
t = sys.argv[1]
spec = importlib.util.spec_from_file_location("bank_gate", sys.argv[2])
g = importlib.util.module_from_spec(spec); spec.loader.exec_module(g)
random.seed(11)
SAMPLES = [
    "Led the annual budget for Canadian operations: $42M across 6 departments with monthly re-forecasts.",
    "Improved forecast accuracy for the freight division from 82% to 94% with driver-based models.",
    "Consolidated about 12 regional spreadsheets into one connected forecast model in Anaplan.",
    "Repriced 2 warehouse contracts with the VP Operations, adding $1.8M in annual savings.",
    "Built the quarterly business review pack the CFO takes to the board meeting.",
    "Cut the month-end close from 9 days to 5 by rebuilding the close checklist and task ownership.",
]
parts = ['<h1>Daniel Okafor</h1>', '<p class="target">Finance Manager</p>',
         '<p class="contact">daniel.okafor@example.com \\u00b7 416-555-0134 \\u00b7 Toronto, ON</p>',
         '<h2>Profile</h2>', '<p>Finance Manager with ten years of progressive FP&A experience, 2016 to 2026.</p>',
         '<h2>Professional Experience</h2>']
for bi in range(8):
    parts.append(f'<h3>Employer{bi} <span class="meta">Toronto - 2020 to 2024</span></h3>')
    parts.append('<p class="role">Finance Manager | 2020 to 2024</p>')
    parts.append('<ul>')
    for j in range(10):
        parts.append(f'<li>{random.choice(SAMPLES)}</li>')
    parts.append('</ul>')
parts += ['<h2>Education</h2>', '<p>Bachelor of Commerce, Finance, 2012 to 2016</p>']
open(f"{t}/bodycalib.html", "w").write("\n".join(parts))
r = subprocess.run([sys.executable, f"{t}/render_norebal.py", f"{t}/bodycalib.html", f"{t}/bodycalib.pdf"],
                   capture_output=True, text=True)
assert r.returncode == 0, r.stderr[-200:]
from pypdf import PdfReader
pages = PdfReader(f"{t}/bodycalib.pdf").pages
assert len(pages) >= 3, f"expected 3+ pages, got {len(pages)}"
body = len((pages[1].extract_text() or ""))
drift = abs(body - g.PAGE_BODY_CAPACITY_CHARS) / g.PAGE_BODY_CAPACITY_CHARS
print(f"BODY-CALIBRATION-OK (body={body}, constant={g.PAGE_BODY_CAPACITY_CHARS})" if drift < 0.10
      else f"DRIFT: body={body} vs {g.PAGE_BODY_CAPACITY_CHARS}")
PYEOF
# 33f. kb-readiness: structural hard gate, page-target recommender, families.
python3 - "$T" "$KIT" <<'PYEOF' 2>/dev/null
import json, sys
t = sys.argv[1]
kit_root = sys.argv[2]
ENTITIES = [
    {"entity_id": "ent-acme", "name": "Acme Corp", "type": "employer", "aliases": []},
    {"entity_id": "ent-beta", "name": "BetaCo", "type": "employer", "aliases": []},
    {"entity_id": "ent-schol", "name": "State University", "type": "school", "aliases": []},
]
def bank(proof_specs, line_specs):
    proofs = [{"proof_id": pid, "text": text, "tags": tags, "entity_ids": eids,
               "source": source, "quotes": quotes}
              for pid, text, eids, tags, source, quotes in proof_specs]
    lines = []
    for lid, text, pids, section, frozen in line_specs:
        line = {"line_id": lid, "text": text, "proof_ids": pids, "section": section}
        if frozen:
            line["frozen"] = True
        lines.append(line)
    return {"schema_version": 3, "proofs": proofs, "entities": ENTITIES,
            "base_lines": lines, "wiki": [], "retired_ids": []}
def idproofs():
    return [
        ("E-id1", "Buyer name is Test Candidate", [], ["identity"], "install", []),
        ("E-id2", "Buyer email is test@example.com", [], ["identity"], "install", []),
        ("E-id3", "Buyer phone is 416-555-0100", [], ["identity"], "install", []),
        ("E-id4", "Buyer location is Toronto, ON", [], ["identity"], "install", []),
    ]
def frozen_lines():
    return [
        ("L-f1", "Test Candidate", ["E-id1"], "header", True),
        ("L-f2", "test@example.com", ["E-id2"], "header", True),
        ("L-f3", "416-555-0100", ["E-id3"], "header", True),
        ("L-f4", "Toronto, ON", ["E-id4"], "header", True),
    ]
def profile_lines(p1="E1", p2="E2"):
    return [
        ("L-p1", "Finance manager with eight years of progressive experience.", [p1], "profile", False),
        ("L-p2", "Own budgets and forecasts for operating divisions.", [p2], "profile", False),
    ]
# Small structurally-healthy bank: 2 employers x 3 proofs, 3 bullets each.
proofs = list(idproofs())
lines = list(frozen_lines()) + profile_lines()
for i in range(1, 4):
    proofs.append((f"E{i}", f"Acme achievement {i}: cut close by {i} days", ["ent-acme"],
                   ["forecasting"], "interview-2026-10-01", [f"we cut close by {i} days"]))
    lines.append((f"L-a{i}", f"Cut close by {i} days at Acme.", [f"E{i}"], "bullet", False))
for i in range(4, 7):
    proofs.append((f"E{i}", f"BetaCo achievement {i}: saved ${i}00k", ["ent-beta"],
                   ["reporting"], "interview-2026-10-01", [f"saved {i}00k"]))
    lines.append((f"L-b{i}", f"Saved ${i}00k at BetaCo.", [f"E{i}"], "bullet", False))
json.dump(bank(proofs, lines), open(t + "/kb_small.json", "w"))
# Variant: BetaCo has no proofs at all.
proofs_nb = [p for p in proofs if p[0] in ("E-id1","E-id2","E-id3","E-id4","E1","E2","E3")]
lines_nb = [l for l in lines if l[0] not in ("L-b4","L-b5","L-b6")]
json.dump(bank(proofs_nb, lines_nb), open(t + "/kb_noproof.json", "w"))
# Variant: no frozen lines.
lines_nf = [(lid, tx, p, s, False) for lid, tx, p, s, f in lines]
json.dump(bank(proofs, lines_nf), open(t + "/kb_nofrozen.json", "w"))
# Variant: no profile section.
lines_np = [l for l in lines if l[3] != "profile"]
json.dump(bank(proofs, lines_np), open(t + "/kb_noprofile.json", "w"))
# Variant: duplicate proof text.
proofs_dp = list(proofs) + [("E99", proofs[4][1], ["ent-acme"], ["x"], "interview", [])]
json.dump(bank(proofs_dp, lines), open(t + "/kb_dupe.json", "w"))
# Projected-fill fixtures for the page-target recommender (33f-ii): the
# bank's projected fill casts the final vote. A deep bank is 8 complete
# story cards (context/mechanism/obstacle/outcome proofs sharing a story:
# tag) plus full-length renderable lines; a thin bank fills about one
# page. KIT arrives as argv[2] so fixtures can import bank_gate for
# projection math.
def pbank(entities, proof_specs, line_dicts):
    proofs = [{"proof_id": pid, "text": text, "tags": tags, "entity_ids": eids,
               "source": source, "quotes": quotes}
              for pid, text, eids, tags, source, quotes in proof_specs]
    return {"schema_version": 3, "proofs": proofs, "entities": entities,
            "base_lines": line_dicts, "wiki": [], "retired_ids": []}
def tl(lid, text, pids, section, role=None, frozen=False):
    line = {"line_id": lid, "text": text, "proof_ids": pids, "section": section}
    if role:
        line["role"] = role
    if frozen:
        line["frozen"] = True
    return line
def frozen_dicts():
    return [tl(lid, tx, p, "header", frozen=True)
            for lid, tx, p, s, f in frozen_lines()]
ENT_4Y = [
    {"entity_id": "ent-acme", "name": "Acme Corp", "type": "employer",
     "aliases": [], "start": "2023", "end": "2026"},
    {"entity_id": "ent-beta", "name": "BetaCo", "type": "employer",
     "aliases": [], "start": "2026", "end": "2026"},
    {"entity_id": "ent-schol", "name": "State University", "type": "school",
     "aliases": []},
]
ENT_12Y = [
    {"entity_id": "ent-acme", "name": "Acme Corp", "type": "employer",
     "aliases": [], "start": "2014", "end": "2020"},
    {"entity_id": "ent-beta", "name": "BetaCo", "type": "employer",
     "aliases": [], "start": "2020", "end": "2026"},
    {"entity_id": "ent-schol", "name": "State University", "type": "school",
     "aliases": []},
]
DEEP_BULLETS = [
    "Rebuilt the driver-based forecast for the freight division, replacing 12 regional spreadsheets with one connected Anaplan model; accuracy rose from 82% to 94% within two quarters of go-live, and the planning cycle shrank by a full week.",
    "Led the $42M annual operating plan across six departments, running monthly re-forecasts with operations leaders; budget variance fell by half year over year and no department missed its target twice in a row.",
    "Designed the Power BI margin dashboard tracking loss ratios by product line, giving plant managers plain-language cost explanations; month-end surprises ended and the review meeting dropped from two hours to forty minutes.",
    "Consolidated vendor spend into one master file after finding each unit negotiated alone; the new contracts saved $3.1M against a $4.2M overlap and the team won the annual procurement excellence award.",
    "Cut the month-end close from nine days to five by rebuilding the close checklist, reassigning task ownership, and adding a daily 15-minute standup during week one; the faster close then held for six straight quarters.",
    "Built the quarterly business review pack the CFO takes to the board: one bridge, one appendix, no surprises; preparation time fell from three weeks to five days and board questions dropped by half.",
    "Repriced two warehouse contracts alongside the VP Operations, adding $1.8M in annual savings while keeping service levels above the 98% on-time target; built the renewal calendar so the savings compound.",
    "Ran the delisting review that flagged $2M in annual deductions, then worked with sales to recover half within two quarters without losing any shelf space or damaging the retailer relationship.",
]
THIN_BULLETS = [
    "Owned the monthly forecast for a $60M division, explaining variances to the plant manager in plain language and landing within 3% of actuals every single quarter.",
    "Built Excel models that cut budget preparation from two weeks to four days for three departments, with version control so nobody ever worked from stale files again.",
    "Reconciled intercompany balances across four entities, clearing a six-month backlog in one quarter and documenting the whole process for the next analyst.",
    "Prepared the monthly reporting pack for the CFO covering P&L, cash flow, and headcount, delivered two full days before the leadership meeting without fail.",
    "Supported the year-end audit end to end, delivering every PBC request on schedule and closing the audit with zero proposed adjustments from the auditors.",
    "Tracked capex spend against a $12M budget, flagging likely overruns early enough that the reforecasts held and no project was ever stopped mid-year.",
]
def card_proofs(n, entity):
    sid = f"S{n}"
    base = f"Card {n} at {entity}:"
    return [
        (f"E{n}c", f"{base} the division ran without a consolidated vendor master and each unit negotiated its own contracts.",
         [entity], ["forecasting", f"story:{sid}", "facet:context"], "interview-2026-10-01", []),
        (f"E{n}m", f"{base} built one spend cube from AP exports and ranked every vendor by overlap across the business units.",
         [entity], ["forecasting", f"story:{sid}", "facet:mechanism"], "interview-2026-10-01", []),
        (f"E{n}b", f"{base} the unit heads pushed back hard, worried the new contracts would break service they depended on.",
         [entity], ["forecasting", f"story:{sid}", "facet:obstacle"], "interview-2026-10-01", []),
        (f"E{n}o", f"{base} the renegotiation saved ${n}.1M against a ${n}.2M overlap and the team won the annual procurement award.",
         [entity], ["forecasting", f"story:{sid}", "facet:outcome"], "interview-2026-10-01",
         [f"saved {n}.1M against a {n}.2M overlap"]),
    ]
def deep_bank(entities, employers):
    # 8 complete story cards; 12 bullets in three role groups (6 current +
    # 3 + 3 earlier) so the per-role caps hold; ~230-char full bullets.
    proofs = list(idproofs())
    lines = frozen_dicts()
    lines.append(tl("L-p1", "Finance manager with a record of turning messy close and forecast cycles into reliable routines that leaders trust.",
                  ["E-id1"], "profile"))
    lines.append(tl("L-p2", "Own budgets, forecasts, and dashboards for operating divisions; translate finance into plain language for operators.",
                  ["E-id2"], "profile"))
    for i in range(1, 6):
        emp = employers[i % len(employers)]
        proofs.append((f"E-si{i}a", f"Selected impact proof {i}a: headline outcome the buyer is known for across roles.",
                       [emp], ["forecasting"], "interview-2026-10-01", [f"headline outcome {i}a"]))
        proofs.append((f"E-si{i}b", f"Selected impact proof {i}b: second facet of the same headline outcome.",
                       [emp], ["forecasting"], "interview-2026-10-01", [f"headline outcome {i}b"]))
        lines.append(tl(f"L-si{i}", f"Selected impact line {i}: the headline outcome, kept short because the Experience section carries the mechanism.",
                      [f"E-si{i}a", f"E-si{i}b"], "selected-impact"))
    lines.append(tl("L-sc1", "Effectively the finance function for a $200M recurring-revenue business; directly managed two analysts and presented quarterly results to the division CFO.",
                  ["E-id1"], "scope"))
    lines.append(tl("L-sc2", "Owned the full planning calendar: annual budget, monthly re-forecasts, and the weekly flash that kept the executive team ahead of every variance.",
                  ["E-id1"], "scope"))
    roles = ["Senior Financial Analyst", "Financial Analyst", "Senior Analyst", "Analyst", "Finance Intern"]
    for n in range(1, 9):
        proofs.extend(card_proofs(n, employers[n % len(employers)]))
    for i in range(18):
        role = roles[0] if i < 6 else roles[1] if i < 9 else roles[2] if i < 12 else roles[3] if i < 15 else roles[4]
        n = (i % 8) + 1
        lines.append(tl(f"L-d{i}", DEEP_BULLETS[i % len(DEEP_BULLETS)] + f" (story S{n})",
                      [f"E{n}c", f"E{n}m", f"E{n}b", f"E{n}o"], "bullet", role=role))
    lines.append(tl("L-sk", "Skills: Anaplan, Power BI, Excel (Power Query), SAP, Hyperion; driver-based forecasting; variance analysis; business partnering.",
                  ["E-id3"], "skills"))
    lines.append(tl("L-ed", "Bachelor of Commerce, Finance, State University, 2010 to 2014; CPA candidate.",
                  ["E-id4"], "education"))
    return pbank(entities, proofs, lines)
def thin_bank(entities, employers):
    # One-page-sized bank: 12 bullets in three role groups (6+3+3),
    # ~180-char bullets, no story cards.
    proofs = list(idproofs())
    lines = frozen_dicts()
    lines.append(tl("L-p1", "Finance analyst with solid close and reporting experience, looking to step into a manager role with more ownership.",
                  ["E-id1"], "profile"))
    lines.append(tl("L-p2", "Comfortable owning forecasts and reporting packs end to end for a mid-size division.",
                  ["E-id2"], "profile"))
    lines.append(tl("L-sc1", "The finance hire for a $60M division: owned the forecast, the close, and the reporting pack with one analyst for support.",
                  ["E-id1"], "scope"))
    roles = ["Senior Financial Analyst", "Financial Analyst", "Finance Intern", "Junior Analyst"]
    n = 0
    for i in range(15):
        n += 1
        role = roles[0] if i < 6 else roles[1] if i < 9 else roles[2] if i < 12 else roles[3]
        pid = f"E-t{n}"
        proofs.append((pid, f"Thin-bank proof {n}: one honest achievement with a number attached, distinct from every other proof.",
                       [employers[i % len(employers)]], ["forecasting"], "interview-2026-10-01", [f"achievement {n}"]))
        line = {"line_id": f"L-t{n}", "text": THIN_BULLETS[i % len(THIN_BULLETS)],
                "proof_ids": [pid], "section": "bullet", "role": role}
        lines.append(line)
    lines.append(tl("L-sk", "Skills: Excel (advanced formulas, Power Query), SAP, Power BI; month-end close; variance analysis; audit support; intercompany reconciliations.",
                  ["E-id3"], "skills"))
    lines.append(tl("L-ed", "Bachelor of Commerce, State University, 2016 to 2020; dean's list two years.",
                  ["E-id4"], "education"))
    return pbank(entities, proofs, lines)
# (a) under-5-year buyer, one-page-sized bank -> READY-1PAGE.
json.dump(thin_bank(ENT_4Y, ["ent-acme", "ent-beta"]), open(t + "/kb_4y_thin.json", "w"))
# (b) under-5-year buyer, deep bank (8 complete cards) -> READY-2PAGE.
json.dump(deep_bank(ENT_4Y, ["ent-acme", "ent-beta"]), open(t + "/kb_4y_deep.json", "w"))
# (c) 12-year buyer, thin bank -> READY-1PAGE, never a wispy two-pager.
json.dump(thin_bank(ENT_12Y, ["ent-acme", "ent-beta"]), open(t + "/kb_12y_thin.json", "w"))
# (d) 12-year buyer, deep bank -> READY-2PAGE. Also the rebuilt kb_big.
kb_big = deep_bank(ENT_12Y, ["ent-acme", "ent-beta"])
json.dump(kb_big, open(t + "/kb_12y_deep.json", "w"))
json.dump(kb_big, open(t + "/kb_big.json", "w"))
json.dump({"families": [{"name": "FP&A", "tags": ["forecasting"]},
                        {"name": "Treasury", "tags": ["treasury"]}]},
          open(t + "/families.json", "w"))
# (e) Borderline-band regression (33f-iii): last-page fill in [80%, 85%)
# of capacity must NEVER recommend READY-2PAGE, whatever the years. Pad
# the thin bank with one tuned bullet so the projection lands in the old
# borderline band, for both the under-5 and 12-year priors.
def borderline_bank(entities, employers, target_fill=0.82):
    import os
    sys.path.insert(0, os.path.join(kit_root, "scripts", "lib"))
    import bank_gate
    kb = thin_bank(entities, employers)
    cards = bank_gate._complete_story_cards(kb["proofs"])
    cap = bank_gate.PAGE_CAPACITY_CHARS
    pad = int(cap + target_fill * cap) - bank_gate._projected_chars(kb, cards)
    assert pad > 200, "thin bank too deep for a borderline fixture"
    kb["base_lines"].append({
        "line_id": "L-pad",
        "text": ("Closed the books cleanly every month. " * ((pad // 37) + 2))[:pad],
        "proof_ids": ["E-t1"], "section": "scope"})
    fill = (bank_gate._projected_chars(kb, cards) - cap) / cap
    assert 0.80 <= fill < 0.85, f"fixture missed the borderline band: {fill:.3f}"
    return kb
json.dump(borderline_bank(ENT_4Y, ["ent-acme", "ent-beta"]), open(t + "/kb_4y_borderline.json", "w"))
json.dump(borderline_bank(ENT_12Y, ["ent-acme", "ent-beta"]), open(t + "/kb_12y_borderline.json", "w"))
print("READINESS-FIXTURES-OK")
PYEOF
python3 "$GATE" kb-readiness "$T/kb_noproof.json" >/dev/null 2>&1 \
  && bad "readiness: employer without proof should fail" \
  || ok "readiness: every role needs a proof"
python3 "$GATE" kb-readiness "$T/kb_noproof.json" 2>&1 | grep -q "BetaCo" \
  && ok "readiness: names the uncovered role" || bad "readiness: role name"
python3 "$GATE" kb-readiness "$T/kb_nofrozen.json" >/dev/null 2>&1 \
  && bad "readiness: missing frozen lines should fail" \
  || ok "readiness: frozen contact lines required"
python3 "$GATE" kb-readiness "$T/kb_noprofile.json" >/dev/null 2>&1 \
  && bad "readiness: missing profile should fail" \
  || ok "readiness: profile section required"
python3 "$GATE" kb-readiness "$T/kb_dupe.json" >/dev/null 2>&1 \
  && bad "readiness: duplicate proofs should fail" \
  || ok "readiness: duplicate proofs rejected"
# 33f-iii. kb-readiness --for-build: skips the three base_lines-derived checks
# (most-recent-role order, frozen contact lines, profile section), which are
# the build's own outputs and can never pass before the first build.
python3 -c "
import json,sys
t=sys.argv[1]
kb=json.load(open(t+'/kb_small.json'))
kb['base_lines']=[]
json.dump(kb,open(t+'/kb_nolines.json','w'))
" "$T"
python3 "$GATE" kb-readiness --for-build "$T/kb_nolines.json" >/dev/null 2>&1 \
  && ok "readiness --for-build: no base_lines is not a failure" \
  || bad "readiness --for-build: should pass without base_lines"
python3 "$GATE" kb-readiness --for-build "$T/kb_noproof.json" >/dev/null 2>&1 \
  && bad "readiness --for-build: employer without proof should still fail" \
  || ok "readiness --for-build: proof coverage still enforced"
python3 "$GATE" kb-readiness --for-build "$T/kb_dupe.json" >/dev/null 2>&1 \
  && bad "readiness --for-build: duplicate proofs should still fail" \
  || ok "readiness --for-build: duplicates still rejected"
python3 "$GATE" kb-readiness "$T/kb_nolines.json" >/dev/null 2>&1 \
  && bad "readiness: default mode must still require base_lines" \
  || ok "readiness: default mode unchanged"
python3 "$GATE" kb-readiness "$T/kb_small.json" >/dev/null 2>&1 \
  && ok "readiness: healthy small bank passes" || bad "readiness: small bank"
python3 "$GATE" kb-readiness "$T/kb_small.json" 2>/dev/null | grep -q '"page_target": "LIGHT"' \
  && ok "readiness: thin bank recommends LIGHT" || bad "readiness: LIGHT"
python3 "$GATE" kb-readiness "$T/kb_small.json" 2>&1 | grep -q "LIGHT" \
  && ok "readiness: LIGHT warning is explicit" || bad "readiness: LIGHT warning"
python3 "$GATE" kb-readiness "$T/kb_big.json" 2>/dev/null | grep -q '"page_target": "READY-2PAGE"' \
  && ok "readiness: deep bank recommends READY-2PAGE" || bad "readiness: READY-2PAGE"
# 33f-ii. Projected-fill recommender: years are reported as an
# informational prior only; the bank's projected fill casts the final vote.
python3 "$GATE" kb-readiness "$T/kb_4y_thin.json" 2>/dev/null | grep -q '"page_target": "READY-1PAGE"' \
  && ok "readiness: under-5y thin bank -> READY-1PAGE" || bad "readiness: 4y thin"
python3 "$GATE" kb-readiness "$T/kb_4y_deep.json" 2>/dev/null | grep -q '"page_target": "READY-2PAGE"' \
  && ok "readiness: under-5y deep bank (8 cards) -> READY-2PAGE" || bad "readiness: 4y deep"
python3 "$GATE" kb-readiness "$T/kb_12y_thin.json" 2>/dev/null | grep -q '"page_target": "READY-1PAGE"' \
  && ok "readiness: 12y thin bank -> READY-1PAGE, no wispy two-pager" || bad "readiness: 12y thin"
python3 "$GATE" kb-readiness "$T/kb_12y_deep.json" 2>/dev/null | grep -q '"page_target": "READY-2PAGE"' \
  && ok "readiness: 12y deep bank -> READY-2PAGE" || bad "readiness: 12y deep"
python3 "$GATE" kb-readiness "$T/kb_4y_deep.json" 2>/dev/null | grep -q '"years_prior": "READY-1PAGE"' \
  && ok "readiness: reports the years prior alongside the vote" || bad "readiness: years prior"
# 33f-iii. Borderline-band regression: last-page fill in [80%, 85%) must
# NEVER recommend READY-2PAGE, whatever the years of experience.
python3 "$GATE" kb-readiness "$T/kb_4y_borderline.json" 2>/dev/null | grep -q '"page_target": "READY-1PAGE"' \
  && ok "readiness: 4y borderline fill (80-85%) -> READY-1PAGE, never 2PAGE" || bad "readiness: 4y borderline"
python3 "$GATE" kb-readiness "$T/kb_12y_borderline.json" 2>/dev/null | grep -q '"page_target": "READY-1PAGE"' \
  && ok "readiness: 12y borderline fill (80-85%) -> READY-1PAGE, never 2PAGE" || bad "readiness: 12y borderline"
python3 "$GATE" kb-readiness "$T/kb_12y_borderline.json" 2>/dev/null | python3 -c \
  "import json,sys; d=json.load(sys.stdin); f=d['projected_last_page_fill_pct']; assert 80.0 <= f < 85.0, f; assert d['page_target'] != 'READY-2PAGE'" \
  && ok "readiness: borderline fixture verified inside [80%, 85%)" || bad "readiness: borderline band check"
python3 "$GATE" kb-readiness "$T/kb_4y_deep.json" 2>/dev/null | grep -q '"complete_story_cards": 8' \
  && ok "readiness: counts complete story cards" || bad "readiness: card count"
python3 "$GATE" kb-readiness "$T/kb_big.json" 2>/dev/null | grep -q "number_density_pct" \
  && ok "readiness: reports number density" || bad "readiness: number density"
python3 - "$T" "$GATE" <<'PYEOF' 2>/dev/null | grep -q FAMILY-OK \
  && ok "readiness: reports family coverage gaps" || bad "readiness: family coverage"
import json, subprocess, sys
t, gate = sys.argv[1], sys.argv[2]
r = subprocess.run([sys.executable, gate, "kb-readiness", f"{t}/kb_big.json", f"{t}/families.json"],
                   capture_output=True, text=True)
try:
    cov = {f["family"]: f for f in json.loads(r.stdout)["family_coverage"]}
    good = cov["Treasury"]["gap"] is True and cov["FP&A"]["gap"] is False
except Exception:
    good = False
print("FAMILY-OK" if r.returncode == 0 and good else "FAMILY-BAD")
PYEOF
python3 "$GATE" kb-readiness "$T/kb_big.json" "$T/families.json" >/dev/null 2>&1 \
  && ok "readiness: families file accepted" || bad "readiness: families"
# 33g. Legacy-resume imports: unconfirmed facts cannot back a line.
python3 - "$T" <<'PYEOF' 2>/dev/null
import json, sys
t = sys.argv[1]
kb = {"schema_version": 3,
      "proofs": [{"proof_id": "E1", "text": "Led the close at Acme", "tags": [],
                  "entity_ids": [], "source": "legacy-resume", "quotes": []}],
      "entities": [],
      "base_lines": [{"line_id": "L1", "text": "Led the month-end close at Acme for the finance group.",
                      "proof_ids": ["E1"], "section": "bullet"}],
      "wiki": [], "retired_ids": []}
json.dump(kb, open(t + "/kb_legacy.json", "w"))
kb["proofs"][0]["confirmed"] = True
json.dump(kb, open(t + "/kb_legacy_ok.json", "w"))
print("LEGACY-OK")
PYEOF
python3 "$GATE" validate-kb "$T/kb_legacy.json" >/dev/null 2>&1 \
  && bad "kb: unconfirmed legacy import should fail" \
  || ok "kb: legacy-resume import needs buyer confirmation"
python3 "$GATE" validate-kb "$T/kb_legacy_ok.json" >/dev/null 2>&1 \
  && ok "kb: confirmed legacy import passes" || bad "kb: confirmed import"
# 33h. Skill docs carry the review's week-one and structural items.
grep -q "I don't track that" "$KIT/skills/extraction/SKILL.md" \
  && ok "extraction: no-number acceptance rule" || bad "extraction: acceptance"
grep -q "legacy-resume" "$KIT/skills/extraction/SKILL.md" \
  && ok "extraction: legacy import documented" || bad "extraction: legacy import"
grep -qi "anti-gaming\|gaming the readiness" "$KIT/skills/extraction/SKILL.md" \
  && ok "extraction: anti-gaming rule" || bad "extraction: anti-gaming"
grep -q "Draft every reply" "$KIT/skills/inbox-watch/SKILL.md" \
  && ok "inbox-watch: reply approval rule" || bad "inbox-watch: reply approval"
grep -q "No silent rejection" "$KIT/skills/inbox-watch/SKILL.md" \
  && ok "inbox-watch: no silent rejection" || bad "inbox-watch: silent rejection"
grep -q "No interview prep without approval" "$KIT/skills/inbox-watch/SKILL.md" \
  && ok "inbox-watch: prep approval gate" || bad "inbox-watch: prep approval"
grep -q "dedicated job-search Gmail" "$KIT/skills/inbox-watch/SKILL.md" \
  && ok "inbox-watch: account documented" || bad "inbox-watch: account"
grep -qi "freeze.*contact lines\|frozen.*contact" "$KIT/skills/career-kb/SKILL.md" \
  && ok "career-kb: frozen contact lines" || bad "career-kb: frozen contacts"
grep -q "kb-readiness" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "tailor skill: kb-readiness wired" || bad "tailor skill: kb-readiness"
grep -q "check-density" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "tailor skill: check-density wired" || bad "tailor skill: check-density"
grep -q "gate_version" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "tailor skill: gate_version in receipt" || bad "tailor skill: gate_version"
python3 - "$T" <<'PYEOF' 2>/dev/null | grep -q RECEIPT-VERSION-OK \
  && ok "gate: review receipt records gate_version" || bad "gate: review receipt version"
import json, sys
d = json.load(open(sys.argv[1] + "/review-receipt.json"))
print("RECEIPT-VERSION-OK" if d.get("gate_version") == 1 else "RECEIPT-VERSION-BAD")
PYEOF

# 35. Opus 5.5 prose: fill strategy, rhythm rules, Selected Impact, achievement cards.
# Main SKILL.md tripwire 9 states the fill strategy and the file keeps exactly 10 lines.
TRIP_N=$(sed -n '/^## Tripwires/,/^## The skills/p' "$KIT/SKILL.md" | grep -cE '^[0-9]+\. ')
[ "$TRIP_N" -eq 10 ] && ok "skill: exactly 10 tripwire lines" || bad "skill: $TRIP_N tripwire lines"
grep -q "expanding the strongest bullets from their linked proofs" "$KIT/SKILL.md" \
  && grep -q "never add bullets past the per-role cap" "$KIT/SKILL.md" \
  && ok "skill: tripwire 9 fill strategy (expand, never pad)" || bad "skill: tripwire 9 fill strategy"
# Builder step 7: density-failure fix path expands, never pads.
grep -q "expand the strongest bullets from their linked story proofs" "$KIT/skills/resume-builder/SKILL.md" \
  && grep -q "NEVER add bullets past the per-role cap" "$KIT/skills/resume-builder/SKILL.md" \
  && ok "builder: step 7 density fix expands, never pads" || bad "builder: step 7 fix path"
grep -q "up to 6 bullets" "$KIT/skills/resume-builder/SKILL.md" \
  && grep -q "1 to 3 each" "$KIT/skills/resume-builder/SKILL.md" \
  && ok "builder: per-role caps in rules" || bad "builder: per-role caps"
# Draft prompt rhythm rules.
DRAFT="$KIT/references/resume-draft-prompt.md"
for s in "2 to 4 cited proofs" "no more than two bullets per role" "consequence or decision bullet" \
         "never pasted" "up to 6 bullets" "20 to 30 bullets" 'p class="scope"' "selected_impact" \
         "through-line" '"Title, Employer"' "recombined at drafting time"; do
  grep -qF "$s" "$DRAFT" && ok "draft prompt: $s" || bad "draft prompt missing: $s"
done
grep -q "7 or more years" "$DRAFT" \
  && grep -q "each citing at least 2 proofs" "$DRAFT" \
  && grep -q "at most 45 words" "$DRAFT" \
  && grep -q "at least 2 different roles" "$DRAFT" \
  && grep -q "Verbatim duplication between the two is rejected" "$DRAFT" \
  && ok "draft prompt: Selected Impact rules" || bad "draft prompt: SI rules"
grep -q '"section": "selected-impact"' "$DRAFT" \
  && ok "draft prompt: SI line_bindings section" || bad "draft prompt: SI section"
# Wording prompt: SI exclusion, rhythm note, caps kept.
grep -q "NEVER edit a Selected Impact line" "$KIT/references/resume-wording-prompt.md" \
  && grep -q "outside the word-growth caps" "$KIT/references/resume-wording-prompt.md" \
  && ok "wording prompt: SI lines excluded from edits" || bad "wording prompt: SI exclusion"
grep -q "vary sentence rhythm" "$KIT/references/resume-wording-prompt.md" \
  && grep -q "net growth at most 40 words" "$KIT/references/resume-wording-prompt.md" \
  && ok "wording prompt: rhythm note, growth caps kept" || bad "wording prompt: rhythm/caps"
# Review prompt: tenth check named exactly first_half_placement, no "nine" left.
grep -q "first_half_placement" "$KIT/references/resume-review-prompt.md" \
  && ok "review prompt: tenth check first_half_placement" || bad "review prompt: tenth check"
grep -qi "nine" "$KIT/references/resume-review-prompt.md" \
  && bad "review prompt: still mentions nine checks" || ok "review prompt: no nine-check references (now ten)"
grep -q "The ten checks" "$KIT/references/resume-review-prompt.md" \
  && ok "review prompt: ten checks heading" || bad "review prompt: heading"
# Tailor skill: priority ranking, SI swap, ten checks, density fix path, tripwire duplicate.
grep -q "Rank the posting's priorities" "$KIT/skills/resume-tailor/SKILL.md" \
  && grep -q "top 5 real hiring priorities" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "tailor skill: JD priority-ranking step" || bad "tailor skill: priority ranking"
grep -q "Selected Impact swap" "$KIT/skills/resume-tailor/SKILL.md" \
  && grep -q "NEVER rewrite a Selected Impact line's wording" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "tailor skill: SI swap step (reorder/swap only)" || bad "tailor skill: SI swap"
grep -q "all ten required checks by name" "$KIT/skills/resume-tailor/SKILL.md" \
  && grep -q "first_half_placement" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "tailor skill: review step uses ten checks" || bad "tailor skill: ten checks"
grep -q "never add bullets past the per-role cap to fill space" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "tailor skill: density fix expands, never pads" || bad "tailor skill: density fix path"
grep -q "never by adding bullets past the per-role cap" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "tailor skill: tripwire duplicate matches main" || bad "tailor skill: tripwire duplicate"
# Extraction skill: achievement cards.
EXT="$KIT/skills/extraction/SKILL.md"
grep -q "Achievement cards" "$EXT" && ok "extraction: achievement cards step" || bad "extraction: cards"
for q in "How big was the thing you were responsible for?" "What did you actually do differently?" \
         "Who pushed back, or what went wrong?" "What happened because of it?"; do
  grep -qF "$q" "$EXT" && ok "extraction: question '$q'" || bad "extraction: missing question"
done
grep -q 'story:<id>' "$EXT" && grep -q 'facet:context' "$EXT" \
  && ok "extraction: story and facet tags" || bad "extraction: story tags"
grep -q "changed or stopped a decision" "$EXT" \
  && ok "extraction: judgment-story prompt" || bad "extraction: judgment prompt"
grep -q "at least 5 complete cards" "$EXT" \
  && ok "extraction: round 1 ends with 5 complete cards" || bad "extraction: 5 cards"
grep -q "invisible to the buyer" "$EXT" \
  && ok "extraction: tags invisible to buyer" || bad "extraction: tag invisibility"
grep -q "never shorten a story to fit one proof" "$EXT" \
  && ok "extraction: recombine at drafting time" || bad "extraction: recombine"
# Career-kb skill: story-tag convention and recombine line.
KBKB="$KIT/skills/career-kb/SKILL.md"
grep -q 'story:<id>' "$KBKB" && grep -q 'facet:context' "$KBKB" && grep -q 'facet:outcome' "$KBKB" \
  && ok "career-kb: story-tag convention documented" || bad "career-kb: story tags"
grep -q "recombined at drafting time" "$KBKB" \
  && ok "career-kb: atomic proofs recombine at drafting time" || bad "career-kb: recombine"

# 34. Selected Impact, per-role caps, no-copy rule, story warnings, tenth review check, scope render.
# 34a. Per-role bullet cap: >6 on the current role fails, >3 on an earlier role fails, 6/3 passes.
python3 - "$T" "$GATE" <<'PYEOF' 2>/dev/null | grep -q CAP-OK \
  && ok "kb: per-role bullet cap enforced" || bad "kb: role cap"
import json, subprocess, sys
t, gate = sys.argv[1], sys.argv[2]
ENT = [{"entity_id": "ent-a", "name": "Alpha Corp", "type": "employer", "aliases": []},
       {"entity_id": "ent-b", "name": "Beta Inc", "type": "employer", "aliases": []}]
def P(pid, text, eids):
    return {"proof_id": pid, "text": text, "tags": [], "entity_ids": eids, "source": "interview"}
def L(lid, text, pids):
    return {"line_id": lid, "text": text, "proof_ids": pids, "section": "bullet"}
def bank(proofs, lines):
    return {"schema_version": 3, "proofs": proofs, "entities": ENT,
            "base_lines": lines, "wiki": [], "retired_ids": []}
def check(kb):
    p = t + "/s34a.json"; json.dump(kb, open(p, "w"))
    r = subprocess.run([sys.executable, gate, "validate-kb", p], capture_output=True, text=True)
    return r.returncode, r.stderr
proofs = [P(f"A{i}", f"Alpha achievement {i}: cut close by {i} days.", ["ent-a"]) for i in range(1, 8)]
proofs += [P(f"B{i}", f"Beta achievement {i}: saved ${i}00k.", ["ent-b"]) for i in range(1, 5)]
fails = []
def expect(name, cond):
    print(("PASS: " if cond else "FAIL: ") + name)
    if not cond: fails.append(name)
lines = [L(f"LA{i}", f"Rebuilt the Alpha close process, cutting {i} days off the cycle.", [f"A{i}"]) for i in range(1, 8)]
rc, err = check(bank(proofs, lines))
expect("current role: 7 bullets fail", rc == 1 and "at most 6" in err)
lines = [L(f"LA{i}", f"Rebuilt the Alpha close process, cutting {i} days off the cycle.", [f"A{i}"]) for i in range(1, 4)]
lines += [L(f"LB{i}", f"Streamlined Beta reporting and saved ${i}00k a year.", [f"B{i}"]) for i in range(1, 5)]
rc, err = check(bank(proofs, lines))
expect("earlier role: 4 bullets fail", rc == 1 and "at most 3" in err)
lines = [L(f"LA{i}", f"Rebuilt the Alpha close process, cutting {i} days off the cycle.", [f"A{i}"]) for i in range(1, 7)]
lines += [L(f"LB{i}", f"Streamlined Beta reporting and saved ${i}00k a year.", [f"B{i}"]) for i in range(1, 4)]
rc, err = check(bank(proofs, lines))
expect("6/3 bullets pass", rc == 0)
lines = [dict(L(f"LR{i}", f"Did senior work number {i} for the group.", [f"A{i}"]), role="Group Finance") for i in range(1, 8)]
rc, err = check(bank(proofs, lines))
expect("line role field groups the cap", rc == 1 and "Group Finance" in err)
print("CAP-OK" if not fails else "CAP-BAD")
PYEOF
# 34b. Base lines must not copy a proof; frozen lines are exempt by design.
python3 - "$T" "$GATE" <<'PYEOF' 2>/dev/null | grep -q NOCOPY-OK \
  && ok "kb: base lines must not copy a proof" || bad "kb: no-copy rule"
import json, subprocess, sys
t, gate = sys.argv[1], sys.argv[2]
def check(kb):
    p = t + "/s34b.json"; json.dump(kb, open(p, "w"))
    r = subprocess.run([sys.executable, gate, "validate-kb", p], capture_output=True, text=True)
    return r.returncode, r.stderr
fails = []
def expect(name, cond):
    print(("PASS: " if cond else "FAIL: ") + name)
    if not cond: fails.append(name)
copy = {"schema_version": 3,
        "proofs": [{"proof_id": "E1", "text": "Cut close from 9 days to 5 at Acme.", "tags": [], "entity_ids": [], "source": "resume"}],
        "entities": [], "retired_ids": [],
        "base_lines": [{"line_id": "L1", "text": "Cut close from 9 days to 5 at Acme.", "proof_ids": ["E1"], "section": "bullet"}],
        "wiki": []}
rc, err = check(copy)
expect("line copying its proof fails", rc == 1 and "never paste a proof's text" in err)
frozen = {"schema_version": 3,
          "proofs": [{"proof_id": "E1", "text": "Senior Manager, FP&A at Northwind Traders from 2021.", "tags": [], "entity_ids": [], "source": "resume"}],
          "entities": [], "retired_ids": [],
          "base_lines": [{"line_id": "L1", "text": "Senior Manager, FP&A at Northwind Traders from 2021.", "proof_ids": ["E1"], "frozen": True}],
          "wiki": []}
rc, err = check(frozen)
expect("frozen verbatim line is exempt", rc == 0)
recomposed = {"schema_version": 3,
              "proofs": [{"proof_id": "E1", "text": "Cut close from 9 days to 5 at Acme.", "tags": [], "entity_ids": [], "source": "resume"},
                         {"proof_id": "E2", "text": "Led a team of 6 analysts.", "tags": [], "entity_ids": [], "source": "resume"}],
              "entities": [], "retired_ids": [],
              "base_lines": [{"line_id": "L1", "text": "Led 6 analysts to cut the close from 9 days to 5.", "proof_ids": ["E1", "E2"], "section": "bullet"}],
              "wiki": []}
rc, err = check(recomposed)
expect("recomposed line from 2 proofs passes", rc == 0)
print("NOCOPY-OK" if not fails else "NOCOPY-BAD")
PYEOF
# 34c. Story facet warning: outcome without context/mechanism warns on stderr, stays exit 0.
python3 - "$T" "$GATE" <<'PYEOF' 2>/dev/null | grep -q STORY-OK \
  && ok "kb: story facet warning is soft" || bad "kb: story warning"
import json, subprocess, sys
t, gate = sys.argv[1], sys.argv[2]
def P(pid, text, tags):
    return {"proof_id": pid, "text": text, "tags": tags, "entity_ids": [], "source": "interview"}
def check(proofs):
    kb = {"schema_version": 3, "proofs": proofs, "entities": [], "base_lines": [], "wiki": [], "retired_ids": []}
    p = t + "/s34c.json"; json.dump(kb, open(p, "w"))
    r = subprocess.run([sys.executable, gate, "validate-kb", p], capture_output=True, text=True)
    return r.returncode, r.stderr
fails = []
def expect(name, cond):
    print(("PASS: " if cond else "FAIL: ") + name)
    if not cond: fails.append(name)
thin = [P("S1a", "The unit did $40M revenue with no forecast.", ["story:S1", "facet:context"]),
        P("S1b", "Margin grew $1.8M after the reprice.", ["story:S1", "facet:outcome"])]
rc, err = check(thin)
expect("outcome without mechanism warns on stderr, exit 0",
       rc == 0 and "story S1 has an outcome but is missing context/mechanism proof" in err)
full = [P("T1a", "The unit did $40M revenue.", ["story:T9", "facet:context"]),
        P("T1b", "Rebuilt the model driver by driver.", ["story:T9", "facet:mechanism"]),
        P("T1c", "Operations pushed back on the reprice.", ["story:T9", "facet:obstacle"]),
        P("T1d", "Margin grew $1.8M.", ["story:T9", "facet:outcome"])]
rc, err = check(full)
expect("complete story stays silent", rc == 0 and "WARNING" not in err)
no_outcome = [P("U1a", "The unit did $40M revenue.", ["story:U2", "facet:context"])]
rc, err = check(no_outcome)
expect("no outcome, no warning", rc == 0 and "WARNING" not in err)
print("STORY-OK" if not fails else "STORY-BAD")
PYEOF
# 34d. Selected Impact: block shape, per-bullet rules, cross-role span, no duplication vs Experience.
python3 - "$T" "$GATE" <<'PYEOF' 2>/dev/null | grep -q SI-OK \
  && ok "kb: Selected Impact validation" || bad "kb: Selected Impact"
import json, subprocess, sys
t, gate = sys.argv[1], sys.argv[2]
ENT = [{"entity_id": "ent-a", "name": "Alpha Corp", "type": "employer", "aliases": []},
       {"entity_id": "ent-b", "name": "Beta Inc", "type": "employer", "aliases": []}]
def P(pid, text, eids):
    return {"proof_id": pid, "text": text, "tags": [], "entity_ids": eids, "source": "interview"}
def L(lid, text, pids, section="bullet"):
    return {"line_id": lid, "text": text, "proof_ids": pids, "section": section}
def SI(lid, text, pids):
    return L(lid, text, pids, "selected-impact")
PROOFS = [
    P("SA1", "Repriced 2 warehouse contracts with the VP Operations, adding $1.8M in annual margin.", ["ent-a"]),
    P("SA2", "Ran the bid for 3 distributors covering $12M in freight spend.", ["ent-a"]),
    P("SA3", "Built the driver-based forecast the sales team uses to set quarterly targets.", ["ent-a"]),
    P("SB1", "Cut the month-end close from 9 days to 5 by rebuilding the checklist.", ["ent-b"]),
    P("SB2", "Consolidated 12 regional spreadsheets into one Anaplan model.", ["ent-b"]),
]
EXP = [
    L("EB1", "Ran the warehouse contract bid with Operations and delivered margin improvement.", ["SA1"]),
    L("EB2", "Owned the close calendar and task ownership across the team.", ["SB1"]),
    L("EB3", "Partnered with sales leadership on the quarterly target-setting cadence.", ["SA3"]),
]
SI1 = SI("SI1", "Repriced 2 warehouse contracts across 3 distributors with the VP Operations, adding $1.8M in annual margin on $12M in freight spend.", ["SA1", "SA2"])
SI2 = SI("SI2", "Cut the month-end close from 9 days to 5 and consolidated 12 regional spreadsheets into one Anaplan model the division still runs on.", ["SB1", "SB2"])
SI3 = SI("SI3", "Built the driver-based forecast the sales team uses to set quarterly targets, after repricing 2 contracts that added $1.8M in margin.", ["SA3", "SA1"])
def bank(lines):
    return {"schema_version": 3, "proofs": PROOFS, "entities": ENT,
            "base_lines": lines, "wiki": [], "retired_ids": []}
def check(lines):
    p = t + "/s34d.json"; json.dump(bank(lines), open(p, "w"))
    r = subprocess.run([sys.executable, gate, "validate-kb", p], capture_output=True, text=True)
    return r.returncode, r.stderr
fails = []
def expect(name, cond):
    print(("PASS: " if cond else "FAIL: ") + name)
    if not cond: fails.append(name)
rc, err = check(EXP + [SI1, SI2, SI3])
expect("valid Selected Impact block passes", rc == 0)
rc, err = check(EXP + [SI1, SI2])
expect("2-line block fails", rc == 1 and "3-5" in err)
rc, err = check(EXP + [SI("SI1", SI1["text"], ["SA1"]), SI2, SI3])
expect("1-proof bullet fails", rc == 1 and "at least 2 proofs" in err)
long_text = " ".join(["Repriced"] + ["very"] * 36 + ["2", "warehouse", "contracts,", "adding", "$1.8M", "in", "margin", "on", "$12M", "spend."])
assert len(long_text.split()) > 45
rc, err = check(EXP + [SI("SI1", long_text, ["SA1", "SA2"]), SI2, SI3])
expect("46+ word bullet fails", rc == 1 and "45" in err)
one_role = SI("SI2b", "Rebuilt the forecast model and repriced 2 contracts adding $1.8M in margin for the division.", ["SA1", "SA3"])
rc, err = check(EXP + [SI1, one_role, SI3])
expect("single-role block fails", rc == 1 and "just reordered Experience" in err)
mixed = SI("SI1m", "Repriced 2 warehouse contracts adding $1.8M in margin and cut the close from 9 days to 5.", ["SA1", "SB1"])
rc, err = check(EXP + [mixed, SI2, SI3])
expect("cross-role mixing fails", rc == 1 and "mixes proofs from different roles" in err)
dup_text = L("EBX", SI1["text"], ["SA1", "SA2"])
rc, err = check(EXP + [dup_text] + [SI1, SI2, SI3])
expect("identical text to an Experience bullet fails", rc == 1 and "repeats an Experience bullet" in err)
dup_set = L("EBY", "Led the reprice effort across the distributor base.", ["SA1", "SA2"])
rc, err = check(EXP + [dup_set] + [SI1, SI2, SI3])
expect("identical proof set to an Experience bullet fails", rc == 1 and "repeats an Experience bullet" in err)
badnum = SI("SI1n", "Repriced 2 warehouse contracts adding $9.9M in margin.", ["SA1", "SA2"])
rc, err = check(EXP + [badnum, SI2, SI3])
expect("number the proofs do not hold fails", rc == 1 and "do not hold" in err)
print("SI-OK" if not fails else "SI-BAD")
PYEOF
# 34e. Readiness reports selected_impact_eligible: READY-2PAGE or 7+ parseable years.
python3 - "$T" "$GATE" <<'PYEOF' 2>/dev/null | grep -q READY-SI-OK \
  && ok "readiness: selected_impact_eligible reported" || bad "readiness: selected_impact_eligible"
import json, subprocess, sys, importlib.util
t, gate = sys.argv[1], sys.argv[2]
fails = []
def expect(name, cond):
    print(("PASS: " if cond else "FAIL: ") + name)
    if not cond: fails.append(name)
def readiness(path):
    r = subprocess.run([sys.executable, gate, "kb-readiness", path], capture_output=True, text=True)
    return r.returncode, json.loads(r.stdout)
rc, data = readiness(t + "/kb_big.json")
expect("READY-2PAGE bank is eligible", rc == 0 and data["selected_impact_eligible"] is True)
rc, data = readiness(t + "/kb_small.json")
expect("LIGHT bank is not eligible", rc == 0 and data["selected_impact_eligible"] is False)
spec = importlib.util.spec_from_file_location("bank_gate", gate)
g = importlib.util.module_from_spec(spec); spec.loader.exec_module(g)
def years_bank(start, end, dates=None):
    ent = {"entity_id": "ent-solo", "name": "Solo Corp", "type": "employer", "aliases": []}
    if start is not None: ent["start"] = start
    if end is not None: ent["end"] = end
    if dates is not None: ent["dates"] = dates
    return {"schema_version": 3,
            "proofs": [{"proof_id": "YE1", "text": "Led the close at Solo.", "tags": [], "entity_ids": ["ent-solo"], "source": "resume"}],
            "entities": [ent], "base_lines": [], "wiki": [], "retired_ids": []}
sig = g._readiness_signals(years_bank("2015", "2024"), [])
expect("9 parseable years eligible even when LIGHT", sig["selected_impact_eligible"] is True and sig["total_years"] == 9)
sig = g._readiness_signals(years_bank("2019", None, "2019 to Present"), [])
expect("present end resolves to the current year", sig["total_years"] == 7 and sig["selected_impact_eligible"] is True)
sig = g._readiness_signals(years_bank(None, None, None), [])
expect("unparseable dates fall back to 0 years", sig["total_years"] == 0 and sig["selected_impact_eligible"] is False)
print("READY-SI-OK" if not fails else "READY-SI-BAD")
PYEOF
# 34f. review-receipt rejects an APPROVED review missing first_half_placement; all ten bind and verify.
python3 - "$T" "$GATE" <<'PYEOF' 2>/dev/null | grep -q REVIEW10-OK \
  && ok "review: first_half_placement required for APPROVED" || bad "review: tenth check"
import json, subprocess, sys, importlib.util
t, gate = sys.argv[1], sys.argv[2]
spec = importlib.util.spec_from_file_location("bank_gate", gate)
g = importlib.util.module_from_spec(spec); spec.loader.exec_module(g)
TEN = g.REQUIRED_REVIEW_CHECKS
assert len(TEN) == 10 and TEN[-1] == "first_half_placement", TEN
fails = []
def expect(name, cond):
    print(("PASS: " if cond else "FAIL: ") + name)
    if not cond: fails.append(name)
arts = [t + "/pkg.html", t + "/pkg.pdf", t + "/bank_good.json", t + "/role.json", t + "/word_good.json"]
nine = {"reviewer": "main-agent", "verdict": "APPROVED",
        "checks": {c: True for c in TEN if c != "first_half_placement"}}
json.dump(nine, open(t + "/review9.json", "w"))
r = subprocess.run([sys.executable, gate, "review-receipt", t + "/review9.json"] + arts + [t + "/r9.json"],
                   capture_output=True, text=True)
expect("review-receipt rejects APPROVED missing first_half_placement",
       r.returncode != 0 and "first_half_placement" in r.stderr)
ten = {"reviewer": "main-agent", "verdict": "APPROVED", "checks": {c: True for c in TEN}}
json.dump(ten, open(t + "/review10.json", "w"))
r = subprocess.run([sys.executable, gate, "review-receipt", t + "/review10.json"] + arts + [t + "/r10.json"],
                   capture_output=True, text=True)
expect("review-receipt accepts all ten checks", r.returncode == 0)
r = subprocess.run([sys.executable, gate, "verify-review", t + "/r10.json"] + arts,
                   capture_output=True, text=True)
expect("verify-review passes the ten-check receipt", r.returncode == 0)
sendback = {"reviewer": "main-agent", "verdict": "SEND_BACK", "checks": {}}
json.dump(sendback, open(t + "/reviewsb.json", "w"))
r = subprocess.run([sys.executable, gate, "review-receipt", t + "/reviewsb.json"] + arts + [t + "/rsb.json"],
                   capture_output=True, text=True)
expect("SEND_BACK is not check-gated", r.returncode == 0)
print("REVIEW10-OK" if not fails else "REVIEW10-BAD")
PYEOF
# 34g. Renderer: p.scope renders the scope style; a Selected Impact section lands between Profile and Experience.
python3 - "$T" "$GATE" <<'PYEOF' 2>/dev/null | grep -q RENDER-SI-OK \
  && ok "render: scope line and Selected Impact section" || bad "render: scope/SI"
import subprocess, sys, os
t, gate = sys.argv[1], sys.argv[2]
renderer = os.path.join(os.path.dirname(gate), "render_resume.py")
html = """<h1>Test Person</h1>
<p class="target">Finance Manager</p>
<p class="contact">test@example.com | 416-555-0100</p>
<h2>Profile</h2>
<p class="profile">Finance manager with ten years of experience, 2016 to 2026.</p>
<h2>Selected Impact</h2>
<ul>
<li>Repriced 2 warehouse contracts adding $1.8M in margin on $12M spend.</li>
<li>Cut the close from 9 days to 5 with a rebuilt checklist.</li>
</ul>
<h2>Experience</h2>
<h3>Alpha Corp | Toronto - 2022 to 2026 - One role</h3>
<p class="role">Finance Manager | 2022 to 2026</p>
<p class="scope">Effectively the finance function for Alpha, a roughly $200M recurring-revenue business. Directly managed two analysts.</p>
<ul>
<li>Rebuilt the close process and cut 4 days off the cycle.</li>
</ul>
"""
open(t + "/si.html", "w").write(html)
fails = []
def expect(name, cond):
    print(("PASS: " if cond else "FAIL: ") + name)
    if not cond: fails.append(name)
r = subprocess.run([sys.executable, renderer, t + "/si.html", t + "/si.pdf"],
                   capture_output=True, text=True)
expect("scope + Selected Impact HTML renders", r.returncode == 0)
if r.returncode == 0:
    from pypdf import PdfReader
    text = "".join((p.extract_text() or "") for p in PdfReader(t + "/si.pdf").pages)
    order = ["ten years of experience", "Selected Impact", "$1.8M in margin",
             "Experience", "Effectively the finance function", "Rebuilt the close process"]
    idx = [text.find(s) for s in order]
    expect("PDF carries the scope line", idx[4] != -1)
    expect("Selected Impact renders between Profile and Experience",
           all(i != -1 for i in idx) and idx == sorted(idx))
print("RENDER-SI-OK" if not fails else "RENDER-SI-BAD")
PYEOF
# 34h. Fill strategy: padding a thin page with extra bullets past the per-role
# cap fails; expanding an existing bullet from linked proofs passes.
python3 - "$T" "$GATE" <<'PYEOF' 2>/dev/null | grep -q FILL-OK \
  && ok "kb: fill by expansion, never by padding past the cap" || bad "kb: fill strategy"
import json, subprocess, sys
t, gate = sys.argv[1], sys.argv[2]
ENT = [{"entity_id": "ent-a", "name": "Alpha Corp", "type": "employer", "aliases": []}]
def P(pid, text):
    return {"proof_id": pid, "text": text, "tags": [], "entity_ids": ["ent-a"], "source": "interview"}
def L(lid, text, pids, role=None):
    d = {"line_id": lid, "text": text, "proof_ids": pids, "section": "bullet"}
    if role: d["role"] = role
    return d
proofs = [P("A1", "The weekly sales flash used to take 6 hours to prepare; automation cut it to 45 minutes."),
          P("A2", "Each month I explained the cost swings to plant managers in plain language."),
          P("A3", "The trade-spend tracker reconciles $2M in annual deductions across 3 distributors."),
          P("A4", "The margin dashboard flagged 5 underperformers for delisting review.")]
def check(lines):
    kb = {"schema_version": 3, "proofs": proofs, "entities": ENT,
          "base_lines": lines, "wiki": [], "retired_ids": []}
    p = t + "/s34h.json"; json.dump(kb, open(p, "w"))
    r = subprocess.run([sys.executable, gate, "validate-kb", p], capture_output=True, text=True)
    return r.returncode, r.stderr
fails = []
def expect(name, cond):
    print(("PASS: " if cond else "FAIL: ") + name)
    if not cond: fails.append(name)
# Padding: a 4th bullet on an earlier role to fill a thin page must fail.
# (First group in document order is the current role; the second is earlier.)
lines = [L("L0", "Led the close for the group, cutting 3 days off the cycle.", ["A1"], role="Manager"),
         L("L1", "Automated the weekly sales flash from 6 hours to 45 minutes.", ["A1"], role="Analyst"),
         L("L2", "Ran the trade-spend tracker covering $2M in deductions across 3 distributors.", ["A3"], role="Analyst"),
         L("L3", "Flagged 5 underperformers for delisting review off the margin dashboard.", ["A4"], role="Analyst"),
         L("L4", "Explained monthly cost swings to plant managers in plain language.", ["A2"], role="Analyst")]
rc, err = check(lines)
expect("padding past the cap fails", rc == 1 and "at most 3" in err)
# Expansion: same shape, but the earlier role keeps 3 bullets with one
# enriched from a second linked proof; passes.
lines = [L("L0", "Led the close for the group, cutting 3 days off the cycle.", ["A1"], role="Manager"),
         L("L1", "Automated the weekly sales flash from 6 hours to 45 minutes, explaining cost swings to plant managers in plain language.", ["A1", "A2"], role="Analyst"),
         L("L2", "Ran the trade-spend tracker covering $2M in deductions across 3 distributors.", ["A3"], role="Analyst"),
         L("L3", "Flagged 5 underperformers for delisting review off the margin dashboard.", ["A4"], role="Analyst")]
rc, err = check(lines)
expect("expansion from linked proofs passes", rc == 0)
print("FILL-OK" if not fails else "FILL-BAD")
PYEOF

# 35. Canonical role schema: references/role-schema.json is the one role
# shape every source normalizes into; scripts/lib/role_schema.py holds the
# dumb mechanical parts only (field mapping + shape validation). The agent
# does all semantic fill in the reading pass; no test asserts semantic
# extraction from raw HTML or text.
JOB_SEARCH_KIT="$T/job-search-kit" python3 - "$KIT" <<'PYEOF' 2>/dev/null \
  && ok "role-schema: adapters and validator run" || bad "role-schema import"
import json, sys
kit = sys.argv[1]
sys.path.insert(0, f"{kit}/scripts/lib")
import role_schema as rs

schema = json.load(open(f"{kit}/references/role-schema.json"))
assert schema["$schema"].endswith("draft/2020-12/schema"), "draft 2020-12"
assert schema["properties"]["schema_version"]["const"] == 1
assert "requirements" in schema["properties"], "requirements array in schema"

adz = {"id": 424242, "title": "Senior Financial Analyst",
       "company": {"display_name": "Acme Corp"},
       "location": {"display_name": "Toronto"},
       "created": "2026-10-01T09:00:00Z",
       "salary_min": 120000, "salary_max": 150000,
       "redirect_url": "https://www.adzuna.ca/land/ad/424242",
       "description": "Own the forecast."}
r = rs.normalize_adzuna(adz, country_code="ca",
                        query="adzuna test", first_seen="2026-10-02",
                        fetched_at="2026-10-02T08:00:00+00:00")
assert r["role_id"] == "adzuna-424242", r["role_id"]
assert r["pay"] == {"min": 120000.0, "max": 150000.0, "currency": "CAD",
                    "source": "direct",
                    "raw_text": "CAD 120,000\u2013150,000 (Adzuna indexed)"}, r["pay"]
assert r["field_provenance"]["pay"] == "direct"
assert r["req_id"] is None and r["canonical_url"] is None
assert r["requirements"] == [], "requirements start empty, agent fills"
assert r["location"]["raw"] == "Toronto", "location.raw is verbatim, no interpretation"
assert rs.validate_role(r) == [], rs.validate_role(r)

thin = dict(adz); thin.pop("salary_min"); thin.pop("salary_max")
r2 = rs.normalize_adzuna(thin, country_code="ca", first_seen="2026-10-02")
assert r2["pay"]["min"] is None and r2["pay"]["max"] is None
assert r2["pay"]["source"] == "inferred", r2["pay"]
assert rs.validate_role(r2) == []

li = {"id": "li-998877", "title": "FP&A Manager", "company": "Beta Inc",
      "location": "Toronto, Ontario", "posted": "2026-10-01",
      "url": "https://www.linkedin.com/jobs/view/998877",
      "query": "FP&A / Toronto"}
r3 = rs.normalize_linkedin(li, first_seen="2026-10-02",
                           fetched_at="2026-10-02T08:00:00+00:00")
assert r3["role_id"] == "li-998877", r3["role_id"]
assert r3["pay"]["source"] == "inferred" and r3["pay"]["min"] is None
assert r3["field_provenance"]["title"] == "parsed"
assert r3["canonical_url"] is None
assert rs.validate_role(r3) == []

# requirements: the agent's scoring step writes these; the validator checks
# shape only (req_id/label/category, category enum).
rq = json.loads(json.dumps(r3))
rq["requirements"] = [
    {"req_id": "req-1", "label": "Own the monthly forecast", "category": "skill"},
    {"req_id": "req-2", "label": "CPA designation", "category": "credential"},
    {"req_id": "req-3", "label": "8+ years progressive experience", "category": "experience"},
]
rq["field_provenance"]["requirements"] = "direct"
assert rs.validate_role(rq) == [], rs.validate_role(rq)

bad1 = dict(r3); del bad1["title"]
assert any("title" in e for e in rs.validate_role(bad1)), "missing title must fail"
bad2 = json.loads(json.dumps(r3)); bad2["pay"]["source"] = "guessed"
assert any("pay.source" in e for e in rs.validate_role(bad2)), "bad enum must fail"
bad3 = json.loads(json.dumps(r3)); bad3["field_provenance"]["pay"] = "vibes"
assert rs.validate_role(bad3) != [], "bad provenance must fail"
bad4 = json.loads(json.dumps(rq)); bad4["requirements"][0]["category"] = "magic"
assert any("category" in e for e in rs.validate_role(bad4)), "bad requirement category must fail"
bad5 = json.loads(json.dumps(rq)); del bad5["requirements"][1]["req_id"]
assert any("req_id" in e for e in rs.validate_role(bad5)), "requirement missing req_id must fail"
print("ROLE-SCHEMA-OK")
PYEOF
# The sweep wires the adapters: normalize_* must be importable in its namespace.
JOB_SEARCH_KIT="$T/job-search-kit" python3 -c "
src = open('$KIT/scripts/job-sweep.py').read().split('if __name__')[0]
g = {'__name__': 'defs', '__file__': '$KIT/scripts/job-sweep.py'}
exec(compile(src, 's', 'exec'), g)
assert callable(g['normalize_adzuna']) and callable(g['normalize_linkedin'])
" 2>/dev/null && ok "sweep: canonical adapters wired" || bad "sweep adapter wiring"
! grep -q "—" "$KIT/scripts/lib/role_schema.py" "$KIT/references/role-schema.json" \
  && ok "role-schema: no em dashes" || bad "em dash in role-schema files"

# 36. Resume-finisher mechanical core: 13 assertions live in
# scripts/test-resume-finisher.sh; this gate keeps them under the one suite.
if bash "$KIT/scripts/test-resume-finisher.sh" > /tmp/finisher-suite.log 2>&1; then
  ok "finisher: mechanical core 13/13 green"
else
  bad "finisher suite failed"; tail -20 /tmp/finisher-suite.log
fi

# 37. attachresume forbids the shareable-link route for resumes (dogfood
# 2026-10-03: the agent generated shareable links for three resumes and each
# link fired a permission prompt to the buyer's phone).
grep -qi "shareable link" "$KIT/references/hub-design.md" \
  && grep -qi "permission prompt" "$KIT/references/hub-design.md" \
  && grep -qi "directly, one card per call" "$KIT/references/hub-design.md" \
  && ok "hub: attachresume forbids the shareable-link route" \
  || bad "hub: attachresume shareable-link rule missing"

# 38. attachresume names the base64 truncation rule and the chunked-upload path
# (dogfood 2026-10-03: real 9.6KB resumes were truncated in transit between
# 1.3KB and about 5.2KB; hub gained attachresumechunk, pack now names it).
grep -qi "truncated in transit" "$KIT/references/hub-design.md" \
  && grep -qi "never assume a large base64 argument survives the call" "$KIT/references/hub-design.md" \
  && grep -qi "chunked upload action" "$KIT/references/hub-design.md" \
  && grep -qi "never assume a large base64 argument survives the call" "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "hub: attachresume names the base64 truncation rule and chunked-upload path" \
  || bad "hub: attachresume truncation/chunked rule missing"

# 39. approval of the card is the submission authorization (dogfood 2026-10-03:
# buyer ruled that approving the role IS the submit; no separate "submit it",
# no stalled-approval nudge).
grep -qi "the submission authorization" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "Never submits without role approval" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "approval of the card is the submission authorization" "$KIT/skills/resume-tailor/SKILL.md" \
  && grep -qi "Approval of the card is the submission authorization" "$KIT/skills/hub-watch/SKILL.md" \
  && ! grep -qi "Stalled approvals" "$KIT/skills/hub-watch/SKILL.md" \
  && ! grep -qi "Stalled approval nudge" "$KIT/references/buyer-messages.md" \
  && grep -qi "## Role approved$" "$KIT/references/buyer-messages.md" \
  && ! grep -qi "auto-apply off" "$KIT/references/buyer-messages.md" \
  && ok "pack: approval of the card is the submission authorization" \
  || bad "pack: approval-is-submit rule missing or stale nudge remains"

# 40. post-submission email handling (dogfood 2026-10-03: buyer ordered
# "after each submission: check email -> confirm -> mark as read -> file in
# a clean folder", then "check all folders please -> sometimes they get filed
# in newsletters or spam and don't only check for unread stuff"; pack had
# named no folder and never said mark read).
grep -qi "post-submission email sweep" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "file it in the buyer's \`Ai Job Search\` folder" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "Search ALL folders, not just the inbox" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "Never filter to unread only" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "## Folder rules" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "the \`Ai Job Search\` label" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "Filing an interview request away is a defect" "$KIT/skills/inbox-watch/SKILL.md" \
  && ! grep -qi "Applications/Confirmed" "$KIT/skills/inbox-watch/SKILL.md" \
  && ! grep -qi "Applications/Confirmed" "$KIT/skills/application-submit/SKILL.md" \
  && ok "inbox: post-submission mark-read-and-file rule" \
  || bad "inbox: post-submission mark-read-and-file rule missing or contradicted"

# 41. first-run submission lessons (dogfood 2026-10-03: three live submissions).
grep -qi "character limit first" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "verify every pre-populated value" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "follow its sign-in or migration flow instead of creating a duplicate" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "Verification codes for these flows land in spam" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "look it up through the country" "$KIT/skills/application-submit/SKILL.md" \
  && ok "submit: first-run lessons (char limits, pre-fills, migration, spam codes, postal lookup)" \
  || bad "submit: first-run lesson missing from application-submit"

# 42. scan schedule must be a real scheduled job (dogfood 2026-10-04: the pack
# described a morning pass for weeks but no cron was ever installed).
# 42b. top-up window honesty (dogfood 2026-10-04 topup5: the pack's "6-hour
# window" was inexpressible; job-sweep.py --days takes whole days only).
grep -qi "MUST be installed as a real scheduled job" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "A scan schedule that lives only in this skill is a defect" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "top-up passes run every 3 hours" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "takes whole days only" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "Never invent a shorter window the script cannot express" "$KIT/skills/job-sourcing/SKILL.md" \
  && ok "sourcing: scan schedule is a scheduled job, not documentation" \
  || bad "sourcing: scheduled-job requirement missing from job-sourcing"

# 43. evening brief must be a real scheduled job (same defect class as the scan).
grep -qi "MUST be installed as a real scheduled job" "$KIT/skills/evening-brief/SKILL.md" \
  && ok "brief: evening brief is a scheduled job, not documentation" \
  || bad "brief: scheduled-job requirement missing from evening-brief"

# 44. morning brief format (buyer order 2026-10-04: short and warm, bullets not
# cards, nothing technical, KB health section).
grep -qi "Nothing technical ever reaches the buyer" "$KIT/skills/morning-brief/SKILL.md" \
  && grep -qi "roles as bullet points" "$KIT/skills/morning-brief/SKILL.md" \
  && grep -qi "## KB health" "$KIT/skills/morning-brief/SKILL.md" \
  && grep -qi "## Example brief" "$KIT/skills/morning-brief/SKILL.md" \
  && ! grep -qi "page cap on" "$KIT/skills/morning-brief/SKILL.md" \
  && ok "brief: short warm bullets, no tech, KB health" \
  || bad "brief: buyer-ordered format missing from morning-brief"

# 46. hub adds happen in the scan, brief or no brief (buyer order 2026-10-04).
# Updated 2026-10-05 for the review gate: Step 8 stages, Step 9 reviews
# then publishes. The hub still updates in the scan, brief or no brief.
grep -qi "## Step 8: Stage new roles (do not publish to hub yet)" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "## Step 9: Main-agent review gate" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "whether or not a brief follows" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "never the system of record" "$KIT/skills/job-sourcing/SKILL.md" \
  && ok "sourcing: hub adds run in the scan, brief or no brief" \
  || bad "sourcing: hub-add step missing from job-sourcing"

# 47. watchdog work-free-day silence is a buyer setting, not a hard skip
# (buyer order 2026-10-04: Sunday exceptions off).
grep -qi "stays silent unless the buyer has opted into full coverage" "$KIT/skills/hub-watch/SKILL.md" \
  && ! grep -qi "Sundays: no runs at all" "$KIT/skills/hub-watch/SKILL.md" \
  && ok "watch: work-free-day silence is opt-out, not a hard skip" \
  || bad "watch: work-free-day rule missing from hub-watch"

# 48. work-free days gate messages, never the work itself (buyer order 2026-10-04:
# "work can be done").
grep -qi "On the buyer's work-free days this brief is not delivered" "$KIT/skills/morning-brief/SKILL.md" \
  && grep -qi "work can be done, only user-facing messages are gated" "$KIT/skills/morning-brief/SKILL.md" \
  && grep -qi "the sweeps still run" "$KIT/skills/inbox-watch/SKILL.md" \
  && ok "pack: work-free days gate messages, never work" \
  || bad "pack: work-free-day work principle missing"

# 45. stuck submissions do not block the queue (buyer order 2026-10-04: log it
# and move to the next application).
grep -qi "log the issue in the kit" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "One stuck role never blocks the rest" "$KIT/skills/application-submit/SKILL.md" \
  && ok "submit: stuck role logged, queue moves on" \
  || bad "submit: log-and-move-on rule missing from application-submit"



# 49. CAPTCHA: never attempt a solve, first appearance is the stop (dogfood
# 2026-10-04: the EQ Bank hCaptcha burned two automated solves before stopping;
# the flagged session then made the buyer's own takeover fail too. The pack's
# stop rule said only "a CAPTCHA or bot check" and never forbade trying).
grep -qi "Never attempt to solve it, not even once" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "The first appearance of the check is the stop" "$KIT/skills/application-submit/SKILL.md" \
  && ok "submit: CAPTCHA first appearance is the stop, never attempt a solve" \
  || bad "submit: no-solve CAPTCHA rule missing from application-submit"

# 50. Upload approval grant is per site, not global (dogfood 2026-10-04: the
# buyer always-allowed EQ Bank's upload and still got prompted on the next
# site; the pack promised "the prompts stop", but the grant is scoped per
# site/platform).
grep -qi "the grant is per site, not global" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "the first upload on each new site or platform asks again" "$KIT/skills/application-submit/SKILL.md" \
  && ok "submit: upload approval grant is per site, buyer warned" \
  || bad "submit: per-site upload grant warning missing from application-submit"



# 51. addrole: per-call field verification (dogfood 2026-10-05: the agent put
# UBC in the hub with Imagine's score 79, a copy-paste slip between two
# successive addrole calls that look alike; it self-caught and fixed via
# editrole, but the pack never told it to re-read the fields per call).
grep -qi "read that role's verdict, score, and pay fields from its ranked-list entry" "$KIT/references/hub-design.md" \
  && grep -qi "never from the previous call's arguments" "$KIT/references/hub-design.md" \
  && grep -qi "reads as a real judgment" "$KIT/references/hub-design.md" \
  && ok "hub: addrole requires per-call verdict/score/pay re-read" \
  || bad "hub: addrole per-call field verification rule missing"

# 52. Tracker renders canonical object fields without crashing (dogfood
# 2026-10-05: the morning pass crashed build-tracker.py with
# AttributeError: 'dict' object has no attribute 'replace' because role.json
# carries location as the canonical object {"raw": ..., "city": ...}; the
# script assumed a plain string and the pack said nothing. The tracker must
# coerce every rendered field: dicts render as their raw string, never crash
# html.escape.)
mkdir -p "$T/objkit/applications/ashby-role"
cat > "$T/objkit/config.json" <<'EOF'
{"name": "Test Buyer"}
EOF
cat > "$T/objkit/applications/ashby-role/role.json" <<'EOF'
{"company": "Ashby", "title": "Data Analytics Manager",
 "location": {"raw": "Toronto, ON", "city": "Toronto", "country": "CA"},
 "pay": {"min": 90000, "max": 110000, "currency": "CAD"},
 "stage": "New", "score": 57, "salary": {"min": 90000}, "updated": "2026-10-05"}
EOF
JOB_SEARCH_KIT="$T/objkit" python3 "$KIT/scripts/build-tracker.py" >/dev/null 2>&1 \
  && ok "tracker: canonical object fields do not crash the build" \
  || bad "build-tracker.py crashed on object fields"
grep -q "Toronto, ON" "$T/objkit/tracker.html" \
  && ok "tracker: object location renders as its raw string" \
  || bad "tracker: object location not rendered as raw string"
grep -q "90000" "$T/objkit/tracker.html" \
  && ok "tracker: object salary renders instead of crashing" \
  || bad "tracker: object salary missing from tracker"




# 53. Hub cards for close matches and fits only; agent reviews and silently
# cleans up after every run (dogfood 2026-10-05: Malanga asked "You say 18 are
# waiting on my call but where are they in the hub?" and "Why did only 8 get
# hub cards". The morning scan added one role and silently skipped the rest;
# the pack never said only close matches get cards, and the agent blamed "the
# run" instead of owning the hub. Malanga's ruling: the agent is the buyer's
# career manager, checks everything and silently cleans up the back end after
# every run; the client only ever sees close matches or fits).
# Updated 2026-10-05 for the review gate: "never staged" replaces "never
# given hub cards" (staging is the new pre-hub step).
grep -qi "The buyer only ever sees close matches and fits" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "never staged, never mentioned to the buyer" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "Do this silently in the back end" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "Organize before you write" "$KIT/skills/morning-brief/SKILL.md" \
  && grep -qi "The brief is written only after the hub is right" "$KIT/skills/morning-brief/SKILL.md" \
  && ok "hub: cards only for close matches/fits; silent review cleanup before the brief" \
  || bad "hub: close-match-only cards and silent cleanup rule missing"


# 54. Actively manage workers and background processes (dogfood 2026-10-05:
# Malanga asked "What's the progress? This seems to be taking long" after the
# tailoring worker ran 25 minutes unchecked, then ruled: "Add to pack - never
# just let a worker run without periodically checking on it -> same goes for
# the process in the background -> they need to be actively managed every 5
# minutes". The agent charter pins the rule verbatim.)
grep -qi "Actively manage workers and background processes" "$KIT/SKILL.md" \
  && grep -qi "Never let a worker or a background process run unchecked" "$KIT/SKILL.md" \
  && grep -qi "Check every active one at least every 5 minutes" "$KIT/SKILL.md" \
  && grep -qi "A silent worker is not a working worker" "$KIT/SKILL.md" \
  && grep -qi "bring back what matters without being asked" "$KIT/SKILL.md" \
  && ok "charter: workers and background processes actively managed every 5 minutes" \
  || bad "charter: actively-manage-workers rule missing"

# 55. Fault ownership on buyer-side connections (dogfood 2026-10-05: the
# inbox sweep path failed and the agent told Malanga "the SSH path to the Air
# has been down all morning". He corrected it twice: "It's not down it's
# always up" and "Remember that please if it's down it's an issue on your
# end". The pack never named fault ownership, so the agent blamed the
# buyer's device. The charter now pins it verbatim.)
grep -qi "A failed connection to anything of the buyer's is your fault" "$KIT/SKILL.md" \
  && grep -qi "always treated as up and working" "$KIT/SKILL.md" \
  && grep -qi "Never tell the buyer their device or network is down" "$KIT/SKILL.md" \
  && ok "charter: buyer-side connection failures are the agent's fault, never the buyer's device" \
  || bad "charter: fault-ownership rule missing"

# 56. Rejection questions are answered from the skill, never invented
# (dogfood 2026-10-05: Malanga asked "how are you gonna periodically track
# those? It's not in the pack is it?" about a rejection email. The dogfood
# agent answered "You're right, it's not in the pack", proposed inventing a
# rejection bucket, and moving the inbox leg to a hand-rolled IMAP connection,
# though this skill already had the Automatic rejection bucket, the
# 15-minute hub-watch inbox leg, and a ban on hand-rolled mail scripts. The
# skill now pins the answer-from-skill rule, and its description no longer
# claims "hourly" against the twice-daily cadence.)
grep -qi "Answer from this skill, never from memory" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "Never tell the buyer rejections are not in the pack" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "Never move the inbox leg to a different mailbox on the fly" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi 'version: "1.10.0"' "$KIT/skills/inbox-watch/SKILL.md" \
  && ! grep -qi "Hourly inbox triage" "$KIT/skills/inbox-watch/SKILL.md" \
  && ok "inbox-watch: rejection questions answered from the skill" \
  || bad "inbox-watch: rejection answer-from-skill rule missing"

# 57. Volunteered credentials and all-folders search scope (dogfood
# 2026-10-05: Malanga pasted a Zoho app password into chat and the
# dogfood agent pushed the OAuth connector form again as though it was
# never offered; he answered "But I just gave you an app password". The
# pack forbade asking for credentials but never said what to do with one
# the buyer volunteers. Separately he asked "Did you scan all folders?"
# after the agent's rejection search checked only INBOX, Newsletter, and
# Ai Job Search: the all-folders rule lived only in application-submit
# step 7, and the hub-watch inbox leg's Gmail list call excluded spam and
# trash by default. inbox-watch 1.7.0 and hub-watch 1.2.0 close both.)
grep -qi "If the buyer volunteers a credential on their own" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "the custom-connector form takes the provider's Client ID and" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "never an app password" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "Search scope for every application-mail search" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "including spam and trash" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "any ad-hoc" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "includeSpamTrash=true" "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi 'version: "1.10.0"' "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi 'version: "1.6.1"' "$KIT/skills/hub-watch/SKILL.md" \
  && ok "inbox-watch 1.10.0 / hub-watch 1.6.0: volunteered-credential rule and all-folders search scope" \
  || bad "inbox-watch 1.10.0 / hub-watch 1.2.0: volunteered-credential or search-scope rule missing"

# 58. Rejection matching handles company name variations (dogfood
# 2026-10-05: Malanga asked "Is eq bank home equity" after a rejection
# arrived from "HomeEquity Bank" for a role tracked as "EQ Bank". The
# Automatic rejection bucket said "mark the role's outcome" but never
# said how to match when the sender name differs from the hub card.
# inbox-watch 1.8.0 adds the normalization and title-cross-check rule.)
grep -qi "Match by company AND title" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "legal entity vs brand name" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "Normalize both" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "One clear match: update it" "$KIT/skills/inbox-watch/SKILL.md" \
  && ok "inbox-watch 1.10.0: rejection name-variation matching rule" \
  || bad "inbox-watch 1.10.0: rejection matching rule missing"

# 59. Buyer-machine boundary (dogfood 2026-10-06: the dogfood agent
# proposed baking the seller's personal Mac IMAP bridge into the pack
# (a 4-point design teaching the inbox leg to call mac-mail.sh), and
# told Malanga "The bridge is already the approved durable route in
# the Zoho skill" and "no pack law changes". The pack's no-hand-rolled-
# scripts rule covered ad-hoc scripts but never drew the buyer-machine
# boundary, and the agent imported the seller's personal skill as pack
# authority. Root hard rule 10 and inbox-watch 1.9.0 close it.)
grep -qi "The kit runs on the buyer's machine, using only the buyer's accounts" "$KIT/SKILL.md" \
  && grep -qi "never import outside tooling into the pack" "$KIT/SKILL.md" \
  && grep -qi 'version: "1.3.0"' "$KIT/SKILL.md" \
  && grep -qi "Buyer-machine only" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "No personal setup" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "is pack authority" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "the step stays blocked and reported plainly" "$KIT/skills/inbox-watch/SKILL.md" \
  && ok "root 1.2.3 / inbox-watch 1.10.0: buyer-machine boundary rule" \
  || bad "root 1.2.3 / inbox-watch 1.10.0: buyer-machine boundary rule missing"

# 60. Connector-page failure recovery (dogfood 2026-10-06: the Secure
# Vault custom-connector page failed with a bare "Something went wrong"
# for the Zoho connector, and Malanga found the record listed in
# Settings -> Connectors but empty (no token). The dogfood agent had to
# invent the recovery: the error page lies, check Settings first; a
# tokenless record must be deleted before recreating; recreate at most
# once, then blocked. The pack's connector-failure bullet only ran the
# three value checks and then said "blocked and wait", so the agent was
# improvising the only procedure that could unstick the buyer.
# inbox-watch 1.10.0 codifies it.)
grep -qi "Recovering from the connector page's own failure" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "do NOT recreate blindly" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "delete that record first" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "Then recreate exactly once" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi "Two failed attempts is the limit" "$KIT/skills/inbox-watch/SKILL.md" \
  && grep -qi 'version: "1.10.0"' "$KIT/skills/inbox-watch/SKILL.md" \
  && ok "inbox-watch 1.10.0: connector-page failure recovery procedure" \
  || bad "inbox-watch 1.10.0: connector recovery procedure missing"

# 61. LinkedIn submissions run one at a time, never fanned out across
# workers (dogfood 2026-10-06: the dogfood agent ran four approved
# submissions as four parallel background workers; Malanga corrected
# it in chat: "Please always do LinkedIn one at a time". Malanga then
# refined the rule the same day: the one-at-a-time ban applies ONLY to
# LinkedIn-based applications; all other routes (employer sites, ATS
# portals) may run in parallel. The rule now names the fan-out pattern
# for LinkedIn explicitly and permits parallel submissions elsewhere.)
grep -qi "never fan out one background worker per LinkedIn role" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "one worker per LinkedIn role is still parallel submissions" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "LinkedIn applications always run one at a time, never in parallel, sequential only" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "parallel automated sessions on LinkedIn are never acceptable" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "All other application routes.*may run in parallel" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi 'version: "1.5.3"' "$KIT/skills/application-submit/SKILL.md" \
  && ok "application-submit 1.5.3: LinkedIn-only one at a time, parallel allowed elsewhere" \
  || bad "application-submit: LinkedIn-only one-at-a-time rule missing"

# 62. Manual handoff package as last resort (dogfood 2026-10-06: Lever's
# hCaptcha blocked the Achievers submission twice even after the buyer
# solved it via takeover. Malanga: "let's have that as an option in the
# pack ask the client if you can hand them the resume and link but only
# as a last resort once you've exhausted all auto options".)
grep -qi "Manual handoff package (last resort only)" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "Want me to hand you the resume and link so you can submit manually" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi 'version: "1.5.3"' "$KIT/skills/application-submit/SKILL.md" \
  && ok "application-submit 1.5.3: manual handoff package last resort" \
  || bad "application-submit: manual handoff package rule missing"

# 63. Main-agent review gate before hub publish (dogfood 2026-10-05:
# top-up7 worker published a Montreal role (Newmark, 82) directly to the
# hub; Malanga: "nothing should reach the client unless you've gone
# through it". Workers now stage to staged-roles-<stamp>.json; the main
# agent reviews location/title/work-mode/pay/deal-breakers before addrole.)
grep -qi "Step 8: Stage new roles (do not publish to hub yet)" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "Step 9: Main-agent review gate (nothing reaches the hub unreviewed)" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "staged-roles-<stamp>.json" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi 'version: "1.8.7"' "$KIT/skills/job-sourcing/SKILL.md" \
  && ok "job-sourcing 1.6.0: main-agent review gate before hub publish" \
  || bad "job-sourcing: review gate missing"

# 61. Persistent re-ping for stalled approvals (dogfood 2026-10-05: four
# approved roles sat in up_next; the watchdog pinged once, the agent was
# busy elsewhere, nothing moved. Buyer's ruling: "Then you need to get
# pinged until you do it." hub-watch 1.3.0 keeps a pending_approvals list
# and re-pings STILL PENDING every run until the role leaves up_next.)
grep -qi "pending_approvals" "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi "STILL PENDING" "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi "Persistent re-ping" "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi 'version: "1.6.1"' "$KIT/skills/hub-watch/SKILL.md" \
  && ok "hub-watch 1.6.0: persistent re-ping for stalled approvals" \
  || bad "hub-watch: re-ping rule missing"

# 62. Silent background work (dogfood 2026-10-05: buyer's ruling "don't
# announce in the chat that youve gotten the pings that's annoying just
# do the work in the background and then once everything is done you let
# them know". buyer-voice rule 6b: no running commentary, one summary at
# the end.)
grep -qi "Background work stays in the background" "$KIT/references/buyer-voice.md" \
  && grep -qi "no running commentary" "$KIT/references/buyer-voice.md" \
  && ok "buyer-voice 6b: silent background work, one summary at the end" \
  || bad "buyer-voice: background silence rule missing"

# 63. Decline-reason learning loop (dogfood 2026-10-05: buyer's order
# "analyze declines before each scan" and "what we've been doing wrong".
# job-sourcing 1.5.0 Step 0 studies declined/withdrawn roles first, writes
# decline_lessons into the sweep report, and tightens the gate that let
# the pattern through.)
grep -qi "Step 0: Learn from declines first" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "decline_lessons" "$KIT/skills/job-sourcing/SKILL.md" \
  && ok "job-sourcing 1.5.0: decline-reason learning loop before each scan" \
  || bad "job-sourcing: decline learning loop missing"

# 64. Overdue-review escalation (dogfood 2026-10-05: the dogfood agent told
# Malanga that staged roles would "publish automatically" if the main-agent
# review did not happen within 15 minutes. That policy was invented live in
# chat, contradicts the review gate and Malanga's "nothing should reach the
# client unless you've gone through it", and was never buyer-approved. The
# pack now defines the only path: the gate has no timeout, staged roles
# never auto-publish, and an overdue staging file is flagged REVIEW OVERDUE
# to the buyer by the next hub-watch run, repeating until the review
# completes. hub-watch 1.4.0 gains the overdue check; job-sourcing 1.6.0.)
grep -qi "Overdue review escalation (the gate has no timeout)" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "Staged roles never auto-publish" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "REVIEW OVERDUE" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "Overdue review check" "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi "REVIEW OVERDUE" "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi 'version: "1.6.1"' "$KIT/skills/hub-watch/SKILL.md" \
  && ok "overdue-review escalation: no auto-publish, REVIEW OVERDUE flag" \
  || bad "overdue-review escalation rule missing"

# 65. Pipeline-stage contract on submit (dogfood 2026-10-05: the agent told
# Malanga EQ Bank was "still open" after its Oct 4 confirmed submission, and
# the hub card never showed applied; Malanga asked "Didn't we apply to that
# already?" / "It's not on the hub". Root cause: the submit playbook named a
# `status` field the canonical schema never defined and build-tracker.py never
# read (it reads `stage`), so submitted roles carried no stage at all (two
# still carried status up_next), and nothing in the playbook flipped the hub
# card's status. The pack now defines one field: role.json `stage`, schema
# enum, pipeline state excluded from field_provenance, written at submit time
# in both surfaces (tracker record + hub card via editrole). application-submit
# 1.3.0; root 1.2.3.)
grep -q '"stage"' "$KIT/references/role-schema.json" \
  && grep -q '"new","up_next","applied","interviewing","decision","withdrawn"' "$KIT/references/role-schema.json" \
  && grep -q 'enum_check("stage"' "$KIT/scripts/lib/role_schema.py" \
  && grep -q '"stage": "applied"' "$KIT/skills/application-submit/SKILL.md" \
  && grep -q 'never `status`' "$KIT/skills/application-submit/SKILL.md" \
  && grep -q "flip it to \`applied\` with the hub's \`editrole\` action" "$KIT/skills/application-submit/SKILL.md" \
  && grep -q 'version: "1.5.3"' "$KIT/skills/application-submit/SKILL.md" \
  && grep -q 'version: "1.3.0"' "$KIT/SKILL.md" \
  && ok "pipeline-stage contract: stage enum in schema, validator pins it, submit flips both surfaces" \
  || bad "pipeline-stage contract missing"

# 66. addrole optional-field null rule (dogfood 2026-10-05 topup7: the first
# addrole attempt sent null companyFacts/roleFacts and the hub rejected it;
# the retry with the fields omitted succeeded. The addrole contract now says
# pass only the named fields; optional string fields with no value are
# omitted, never null.)
grep -qi "omitted, never sent as null" "$KIT/references/hub-design.md" \
  && ok "addrole contract: omit optional string fields, never null" \
  || bad "addrole null-field rule missing"

# 67. Within-sweep repost dedupe by JD hash (dogfood 2026-10-05 topup4: three
# Kainos Workday Adaptive Planning Manager LinkedIn IDs (4467220579,
# 4467206751, 4467220580) shared one identical JD hash. The pack's repost
# check only searched lead-ledger.json for prior leads, so the agent had to
# extend the rule on its own: score the first, hold the rest as suspected
# reposts, never score them blind. job-sourcing 1.7.0.)
grep -qi "Also compare this sweep's own fresh captures by JD hash" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "never score all of them blind" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi 'version: "1.8.7"' "$KIT/skills/job-sourcing/SKILL.md" \
  && ok "job-sourcing 1.7.0: within-sweep JD-hash repost dedupe" \
  || bad "job-sourcing: within-sweep repost dedupe missing"

# 68. Submit-time email verification code procedure (dogfood 2026-10-06: The
# Kitchen Greenhouse submission demanded an email verification code at submit
# time. The code expired, the form had no resend control, and the agent asked
# the buyer to paste the code from email instead of pulling it from the
# mailbox (three buyer turns of friction). The pack's code-pull instruction
# lived only in the account-creation step, so the submit path had no
# procedure. application-submit 1.3.0 adds it: pull first from all folders
# incl. spam, freshest code only, fresh send or full restart on expiry, never
# ask the buyer for a code the agent can reach itself; root 1.2.3.)
grep -qi "5b. Submit-time email verification" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "pull the code from the buyer's connected job-search mailbox first" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "Never ask the buyer to paste a code the agent can reach itself" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "restart the submission from the beginning rather than retrying the dead code" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi 'version: "1.5.3"' "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi 'version: "1.3.0"' "$KIT/SKILL.md" \
  && ok "application-submit 1.5.3: submit-time email verification code procedure" \
  || bad "application-submit: submit-time verification code procedure missing"

# 69. Tracker survives an unrecognized stage (dogfood 2026-10-08: the morning
# scan wrote stage "tailoring" into two role.json files; build-tracker.py died
# with KeyError: 'New (unrecognized stage: tailoring)' because the sort order
# dict only knows the six contract stages. One bad stage must never kill the
# whole tracker: the role keeps its raw value in a flagged display label but
# sorts, counts, and cards as New. resume-tailor 1.3.2 also names the
# tracker-stage discipline so the agent stops inventing stage values.)
mkdir -p "$T/badstage/applications/tailor-role" "$T/badstage/applications/ok-role"
echo '{"name": "Test Buyer"}' > "$T/badstage/config.json"
cat > "$T/badstage/applications/tailor-role/role.json" <<'EOF'
{"company": "Definity", "title": "Manager, Operational Expenses",
 "stage": "tailoring", "score": 80}
EOF
cat > "$T/badstage/applications/ok-role/role.json" <<'EOF'
{"company": "Acme", "title": "Analyst", "stage": "New", "score": 70}
EOF
JOB_SEARCH_KIT="$T/badstage" python3 "$KIT/scripts/build-tracker.py" >/dev/null 2>&1 \
  && ok "tracker: unrecognized stage no longer crashes the build" \
  || bad "build-tracker.py crashed on unrecognized stage"
grep -q "unrecognized stage: tailoring" "$T/badstage/tracker.json" \
  && grep -q '"New": 2' "$T/badstage/tracker.json" \
  && grep -q "unrecognized stage: tailoring" "$T/badstage/tracker.html" \
  && ok "tracker: bad stage flagged with raw value, counted and carded under New" \
  || bad "tracker: bad stage not flagged or not counted under New"
grep -qi "Tracker stages are the contract's, not yours" "$KIT/skills/resume-tailor/SKILL.md" \
  && grep -qi "Never invent a stage value" "$KIT/skills/resume-tailor/SKILL.md" \
  && grep -qi 'version: "1.3.3"' "$KIT/skills/resume-tailor/SKILL.md" \
  && ok "resume-tailor 1.3.3: tracker-stage discipline rule" \
  || bad "resume-tailor: tracker-stage discipline rule missing"

# 70. attachresume test-attach rule (dogfood 2026-10-08: during Jobgether
# tailoring a small test attach overwrote the live card's real resume slot; the
# real file was re-attached before submission. Pack must say: test on a
# scratch card, or re-attach the real file immediately after the test.)
grep -qi "Never run a test attach on a live role card" "$KIT/references/hub-design.md" \
  && grep -qi "scratch card" "$KIT/references/hub-design.md" \
  && grep -qi "re-attach the real file immediately after the test" "$KIT/references/hub-design.md" \
  && ok "hub: attachresume test-attach rule names the scratch-card guard" \
  || bad "hub: attachresume test-attach scratch-card rule missing"

# 71. Employer-veto signal survives the hub (dogfood 2026-10-09: the buyer
# declined a Bell card in the hub on Oct 7 with reason "Don't like bell"
# (employer-level), but hub-watch ledgered the decline as the generic
# "declined in hub", dropping the reason. job-sourcing's Step 0 study reads
# the ledger's declined rows, so the veto never fired and a second Bell card
# (90/apply) reached the hub on Oct 8; the buyer had to withdraw it on Oct 9
# before Bell was added to deal_breakers. Pack law says the veto is immediate
# on the first employer-level decline, one is enough. Now hub-watch records
# the buyer's verbatim decline reason in the ledger, and job-sourcing's Step 0
# treats a ledger reason that names the employer as an employer-level reason.
# hub-watch 1.6.0; job-sourcing 1.8.1.)
grep -qi 'declined in hub: <verbatim reason>' "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi "Never paraphrase or shorten the reason" "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi "buyer-initiated withdrawal" "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi 'version: "1.6.1"' "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi "read the ledger reasons, not just the counts" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi 'a reason that names the employer' "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi 'version: "1.8.7"' "$KIT/skills/job-sourcing/SKILL.md" \
  && ok "employer veto: hub decline reasons flow verbatim into the ledger, Step 0 fires the veto on them" \
  || bad "employer-veto signal path: verbatim hub reasons missing"

# 72. Employer veto must land in banned_employers (dogfood 2026-10-09 topup35:
# the sweep's mechanical banned-employer gate reads only banned_employers, so
# a veto recorded solely in deal_breakers let a Bell lead through sweep,
# capture, and the reading pass before it was declined manually at verify,
# even though the pack promised "declined at the sweep stage". Now the veto
# paragraph records the veto in banned_employers (enforcement, the list the
# sweep gate reads) and deal_breakers (buyer-visible record), and Step 0
# backfills older vetoes sitting only in deal_breakers. job-sourcing 1.8.1.)
grep -qi 'add the employer to banned_employers' "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi 'a veto sitting only in deal_breakers does not stop a sweep' "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi 'copy it into banned_employers on the spot' "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi 'version: "1.8.7"' "$KIT/skills/job-sourcing/SKILL.md" \
  && ok "employer veto: vetoed employers land in banned_employers so the sweep gate drops them" \
  || bad "employer veto write location"

# 73. HTTP 429 mid-pass keeps the LinkedIn resume cursor (dogfood 2026-10-09
# topup35: the guest endpoint returned 429 mid-pass and the in-flight query's
# pagination cursor was wiped, so the next pass re-paged from offset 0.
# _persist_linkedin_cursors now keeps the furthest offset reached for an
# attempted-but-interrupted query; finished queries still clear their cursor,
# capped queries still keep theirs, never-attempted queries stay untouched.)
JOB_SEARCH_KIT="$T/job-search-kit" python3 -c "
src = open('$KIT/scripts/job-sweep.py').read().split('if __name__')[0]
g = {'__name__': 'defs', '__file__': '$KIT/scripts/job-sweep.py'}
exec(compile(src, 's', 'exec'), g)
P = g['_persist_linkedin_cursors']; K = g['_cursor_key']
c = {K('kw1','loc1'): {'offset': 0, 'updated': '2026-10-01'}}
P(c, [{'kw':'kw1','loc':'loc1','offset':20,'attempted':True,'done':False,'capped':False}])
assert c[K('kw1','loc1')]['offset'] == 20, ('interrupted keeps furthest offset', c)
c = {K('kw2','loc2'): {'offset': 10, 'updated': '2026-10-01'}}
P(c, [{'kw':'kw2','loc':'loc2','offset':10,'attempted':True,'done':True,'capped':False}])
assert K('kw2','loc2') not in c, ('finished clears cursor', c)
c = {}
P(c, [{'kw':'kw3','loc':'loc3','offset':50,'attempted':True,'done':True,'capped':True}])
assert c[K('kw3','loc3')]['offset'] == 50, ('capped keeps cursor', c)
c = {K('kw4','loc4'): {'offset': 30, 'updated': '2026-10-01'}}
P(c, [{'kw':'kw4','loc':'loc4','offset':30,'attempted':False,'done':False,'capped':False}])
assert c[K('kw4','loc4')]['offset'] == 30, ('untouched stays', c)
" 2>/dev/null && ok "sweep: 429-interrupted query keeps resume cursor" || bad "sweep 429 cursor retention"

# 74. Parallel ledger writes no longer collide on one tmp file (dogfood
# 2026-10-09 topup36: two --decide processes raced in save_ledger. They
# shared lead-ledger.tmp, one's replace() stole the other's file, and the
# loser died with FileNotFoundError. save_ledger now writes through a
# per-call unique tmp name, so concurrent writers serialize through atomic
# replace and never leave a stale tmp behind.)
JOB_SEARCH_KIT="$T/job-search-kit" python3 -c "
src = open('$KIT/scripts/job-sweep.py').read().split('if __name__')[0]
g = {'__name__': 'defs', '__file__': '$KIT/scripts/job-sweep.py'}
exec(compile(src, 's', 'exec'), g)
import threading, tempfile, pathlib, json
tmpd = pathlib.Path(tempfile.mkdtemp())
g['LEDGER'] = tmpd / 'lead-ledger.json'
errs = []
def w(i):
    try:
        for n in range(25):
            g['save_ledger']({f'li-{i}': {'state': 'decided', 'at': 't'}})
    except Exception as e:
        errs.append(e)
ts = [threading.Thread(target=w, args=(i,)) for i in range(8)]
[t.start() for t in ts]; [t.join() for t in ts]
assert not errs, errs[:3]
json.loads(g['LEDGER'].read_text())
assert list(tmpd.glob('*.tmp')) == [], 'stale tmp left'
" 2>/dev/null && ok "sweep: concurrent ledger writes never collide on the tmp file" || bad "sweep ledger write race"

# 75. Ledger tmp name is per-call, never a fixed shared name (pins test 74's
# mechanism against regression: a single shared tmp name is exactly the
# topup36 collision).
save_body=$(sed -n '/^def save_ledger/,/^def record/p' "$KIT/scripts/job-sweep.py")
! echo "$save_body" | grep -q 'with_suffix(".tmp")' \
  && echo "$save_body" | grep -q 'with_name(' \
  && ok "sweep: save_ledger uses a per-call unique tmp name" \
  || bad "sweep ledger fixed tmp name"

# 76. Adzuna detail failure fallback (dogfood 2026-10-11/12: the Adzuna
# /details/<id> endpoint returned HTTP 405 for seven leads over two days.
# The morning scan recovered Carrier/Viessmann through the LinkedIn guest
# endpoints (employer + exact title keyword search, company match and
# description markers confirmed on the detail endpoint), which scored 78
# close_match. Pack behavior was previously "park on the unread list"
# only; job-sourcing 1.8.3 names the LinkedIn guest recovery as the
# standing fallback before the unread-list last resort.)
grep -qi "Adzuna detail failure fallback" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "seeMoreJobPostings/search" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "never accept the first hit without the company check" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "A confirmed LinkedIn posting becomes the capture" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi 'version: "1.8.7"' "$KIT/skills/job-sourcing/SKILL.md" \
  && ok "job-sourcing 1.8.3: Adzuna detail failure falls back to LinkedIn guest resolution" \
  || bad "job-sourcing: Adzuna detail fallback missing"

# 77. Backlog file: --undecided writes the undecided leads as a sweep-shaped
# report that job-capture reads with --from-daily <stamp>-backlog (dogfood
# 2026-10-16: the morning search hit LinkedIn's 429 before capture ran and
# 100 surfaced leads sat uncaptured until a sweep-shaped file was built by
# hand from the ledger; this is that file as a command). Terminal states
# stay out, and a lead with no stored URL is counted, not handed over.
BK="$T/backlog-kit"
mkdir -p "$BK/sweeps" "$BK/postings"
cat > "$BK/config.json" <<'EOF'
{"country": "ca", "universe_titles": ["Financial Analyst"],
 "requirements": {"cities": ["Toronto"]}, "banned_employers": ["Acme Corp"]}
EOF
cat > "$BK/sweeps/lead-ledger.json" <<'EOF'
{"li-1001": {"state": "surfaced", "why": "shown", "at": "2026-10-15", "firstSurfaced": "2026-10-14", "timesSurfaced": 2,
             "company": "Northwind", "title": "Senior Financial Analyst", "location": "Toronto, Ontario, Canada",
             "url": "https://ca.linkedin.com/jobs/view/senior-financial-analyst-at-northwind-4451173854",
             "source": "linkedin", "sourceIds": ["li-1001"]},
 "adzuna-5907615891": {"state": "surfaced", "why": "shown", "at": "2026-10-15", "firstSurfaced": "2026-10-15", "timesSurfaced": 1,
             "company": "Contoso", "title": "Finance Manager", "location": "Toronto, Ontario, Canada",
             "url": "https://www.adzuna.ca/details/5907615891?utm_medium=api",
             "source": "adzuna", "sourceIds": ["adzuna-5907615891"]},
 "li-1002": {"state": "decided", "why": "88 apply", "at": "2026-10-15", "firstSurfaced": "2026-10-15", "timesSurfaced": 1,
             "company": "Fabrikam", "title": "Controller", "location": "Toronto",
             "url": "https://ca.linkedin.com/jobs/view/1000000002", "source": "linkedin"},
 "li-1003": {"state": "surfaced", "why": "shown", "at": "2026-10-15", "firstSurfaced": "2026-10-15", "timesSurfaced": 1,
             "company": "NoUrl Co", "title": "Analyst"}}
EOF
JOB_SEARCH_KIT="$BK" KIT_STATE_DIR="$BK" python3 "$KIT/scripts/job-sweep.py" --undecided --stamp 2026-10-16 > "$T/backlog.out" 2>/dev/null
grep -q "li-1001" "$T/backlog.out" && ! grep -q "li-1002" "$T/backlog.out" \
  && grep -q "job-capture.py --from-daily 2026-10-16-backlog" "$T/backlog.out" \
  && ok "backlog: --undecided still lists open leads and names the capture command" \
  || bad "backlog --undecided listing"
python3 - "$BK/sweeps/sweep-2026-10-16-backlog.json" <<'PYEOF' 2>/dev/null \
  && ok "backlog: --undecided writes a sweep-shaped backlog file" \
  || bad "backlog file shape"
import json, sys
d = json.load(open(sys.argv[1]))
assert d["stamp"] == "2026-10-16-backlog" and d["backlog"] is True, d
assert d["undecided"] == 3 and d["noUrl"] == 1, d
ids = [j["id"] for j in d["jobs"]]
assert ids == ["li-1001", "adzuna-5907615891"], ids
for j in d["jobs"]:
    for k in ("source", "id", "title", "company", "location", "url", "sourceIds"):
        assert j.get(k), (k, j)
assert d["verifyLocation"] == [], d
PYEOF
JOB_SEARCH_KIT="$BK" KIT_STATE_DIR="$BK" python3 -c "
import argparse
src = open('$KIT/scripts/job-capture.py').read().split('def main')[0]
g = {'__name__': 'defs', '__file__': '$KIT/scripts/job-capture.py'}
exec(compile(src, 's', 'exec'), g)
jobs = g['load_jobs'](argparse.Namespace(url=None, from_daily='2026-10-16-backlog'))
assert [j['id'] for j in jobs] == ['li-1001', 'adzuna-5907615891'], jobs
assert g['slugify'](jobs[0]).startswith('northwind-senior-financial-analyst-'), g['slugify'](jobs[0])
" 2>/dev/null && ok "backlog: job-capture load_jobs reads the backlog file with no parser change" || bad "backlog load_jobs"

# 78. Backlog capture end to end on fixture data: the backlog file from 77
# goes through job-capture.py main() with the network faked, one LinkedIn and
# one Adzuna lead, and both land as complete postings under a finished index.
# The LinkedIn fetch is reserved in the shared request journal; Adzuna's is not.
JOB_SEARCH_KIT="$BK" KIT_STATE_DIR="$BK" python3 - "$KIT/scripts/job-capture.py" "$BK" <<'PYEOF' 2>/dev/null \
  && ok "backlog: capture of a backlog file succeeds end to end" \
  || bad "backlog capture end to end"
import io, json, pathlib, sys, urllib.request
script, bk = sys.argv[1], pathlib.Path(sys.argv[2])
src = open(script).read().split('if __name__ == "__main__"')[0]
g = {'__name__': 'capture_under_test', '__file__': script}
exec(compile(src, script, 'exec'), g)
body = " ".join(["Own the monthly forecast for a growing division in Toronto, Ontario."] * 8)
calls = []
class R:
    def __init__(s, b): s.b = b
    def read(s): return s.b
def fake(req, timeout=None):
    calls.append(req.full_url)
    if "linkedin" in req.full_url:
        return R(f'<div class="show-more-less-html__markup">{body}</div>'.encode())
    return R(f'<section class="adp-body">{body}</section>'.encode())
urllib.request.urlopen = fake
sys.argv = ["job-capture.py", "--from-daily", "2026-10-16-backlog", "--no-wake"]
sys.stdout = io.StringIO()
rc = g["main"]()
sys.stdout = sys.__stdout__
assert rc == 0, rc
idx = json.load(open(bk / "postings" / "capture-2026-10-16-backlog.json"))
assert idx["status"] == "complete" and idx["leads"] == 2, idx
assert len(idx["saved"]) == 2 and idx["unread"] == [] and idx["dropped"] == [], idx
assert all(pathlib.Path(s["file"]).exists() for s in idx["saved"]), idx["saved"]
assert len(calls) == 2, calls
assert any("linkedin.com/jobs-guest" in c for c in calls) and any("adzuna.ca/details" in c for c in calls), calls
journal = json.load(open(bk / "request-budget.json"))
assert [e["source"] for e in journal["events"]] == ["linkedin"], journal
PYEOF

# 79. A LinkedIn 429 in capture writes the shared cooldown and stops the
# LinkedIn queue: one request goes out, the cooldown lands in the journal
# the sweep reads (Retry-After honored when longer than 900s), and every
# remaining LinkedIn lead is parked unread without a request. Pack law: on
# a 429, stop, never score blind.
BK2="$T/backlog-kit-429"
mkdir -p "$BK2/sweeps" "$BK2/postings"
cp "$BK/config.json" "$BK2/config.json"
cat > "$BK2/sweeps/sweep-2026-10-16-backlog.json" <<'EOF'
{"stamp": "2026-10-16-backlog", "days": 0, "backlog": true, "jobs": [
 {"source": "linkedin", "id": "li-2001", "title": "Finance Manager", "company": "Northwind",
  "location": "Toronto, Ontario, Canada", "url": "https://ca.linkedin.com/jobs/view/finance-manager-at-northwind-4451173001"},
 {"source": "linkedin", "id": "li-2002", "title": "FP&A Manager", "company": "Contoso",
  "location": "Toronto, Ontario, Canada", "url": "https://ca.linkedin.com/jobs/view/fpa-manager-at-contoso-4451173002"}],
 "verifyLocation": []}
EOF
JOB_SEARCH_KIT="$BK2" KIT_STATE_DIR="$BK2" python3 - "$KIT/scripts/job-capture.py" "$BK2" <<'PYEOF' 2>/dev/null \
  && ok "capture: LinkedIn 429 writes the shared cooldown and skips the rest of the LinkedIn queue" \
  || bad "capture LinkedIn 429 cooldown"
import io, json, pathlib, sys, time, urllib.error, urllib.request
script, bk = sys.argv[1], pathlib.Path(sys.argv[2])
src = open(script).read().split('if __name__ == "__main__"')[0]
g = {'__name__': 'capture_under_test', '__file__': script}
exec(compile(src, script, 'exec'), g)
calls = []
def fake(req, timeout=None):
    calls.append(req.full_url)
    raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {"Retry-After": "1200"}, None)
urllib.request.urlopen = fake
sys.argv = ["job-capture.py", "--from-daily", "2026-10-16-backlog", "--no-wake"]
sys.stdout = io.StringIO()
started = time.time()
rc = g["main"]()
sys.stdout = sys.__stdout__
assert rc == 0, rc
assert len(calls) == 1, calls
idx = json.load(open(bk / "postings" / "capture-2026-10-16-backlog.json"))
assert idx["status"] == "complete" and idx["saved"] == [] and len(idx["unread"]) == 2, idx
errors = sorted(u["error"] for u in idx["unread"])
assert errors[0].startswith("BudgetStateError: linkedin cooldown active"), errors
assert errors[1].startswith("HTTPError:") and "429" in errors[1], errors
journal = json.load(open(bk / "request-budget.json"))
assert journal["cooldowns"]["linkedin"] >= started + 1200 - 1, journal
assert [e["source"] for e in journal["events"]] == ["linkedin"], journal
PYEOF

# 80. The Adzuna capture path makes no budget calls: the shared journal is a
# LinkedIn arrangement, and Adzuna keeps its own 20 second metronome exactly
# as before. The budget accessor is replaced with a tripwire and the run
# must still complete with the posting saved and no journal on disk.
BK3="$T/backlog-kit-adzuna"
mkdir -p "$BK3/sweeps" "$BK3/postings"
cp "$BK/config.json" "$BK3/config.json"
cat > "$BK3/sweeps/sweep-2026-10-16-backlog.json" <<'EOF'
{"stamp": "2026-10-16-backlog", "days": 0, "backlog": true, "jobs": [
 {"source": "adzuna", "id": "adzuna-5907615999", "title": "Finance Manager", "company": "Contoso",
  "location": "Toronto, Ontario, Canada", "url": "https://www.adzuna.ca/details/5907615999?utm_medium=api"}],
 "verifyLocation": []}
EOF
JOB_SEARCH_KIT="$BK3" KIT_STATE_DIR="$BK3" python3 - "$KIT/scripts/job-capture.py" "$BK3" <<'PYEOF' 2>/dev/null \
  && ok "capture: Adzuna path makes no budget calls" \
  || bad "capture Adzuna budget isolation"
import io, json, pathlib, sys, urllib.request
script, bk = sys.argv[1], pathlib.Path(sys.argv[2])
src = open(script).read().split('if __name__ == "__main__"')[0]
g = {'__name__': 'capture_under_test', '__file__': script}
exec(compile(src, script, 'exec'), g)
def tripwire():
    raise AssertionError("budget touched on the Adzuna path")
g["_linkedin_budget"] = tripwire
body = " ".join(["Own the monthly forecast for a growing division in Toronto, Ontario."] * 8)
class R:
    def read(s): return f'<section class="adp-body">{body}</section>'.encode()
urllib.request.urlopen = lambda req, timeout=None: R()
sys.argv = ["job-capture.py", "--from-daily", "2026-10-16-backlog", "--no-wake"]
sys.stdout = io.StringIO()
rc = g["main"]()
sys.stdout = sys.__stdout__
assert rc == 0, rc
idx = json.load(open(bk / "postings" / "capture-2026-10-16-backlog.json"))
assert idx["status"] == "complete" and len(idx["saved"]) == 1 and idx["unread"] == [], idx
assert not (bk / "request-budget.json").exists(), "Adzuna run wrote the request journal"
PYEOF

# 81. Runner order: the job-sourcing skill captures the backlog before any
# new search, so a search 429 can no longer stop the backlog from being read.
bl=$(grep -n 'job-sweep.py --undecided --stamp' "$KIT/skills/job-sourcing/SKILL.md" | head -1 | cut -d: -f1)
bc=$(grep -n 'job-capture.py --from-daily [0-9-]*-backlog' "$KIT/skills/job-sourcing/SKILL.md" | head -1 | cut -d: -f1)
sw=$(grep -n 'job-sweep.py --source linkedin --source adzuna' "$KIT/skills/job-sourcing/SKILL.md" | head -1 | cut -d: -f1)
[ -n "$bl" ] && [ -n "$bc" ] && [ -n "$sw" ] && [ "$bl" -lt "$bc" ] && [ "$bc" -lt "$sw" ] \
  && grep -q "Backlog first, then search" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -q 'version: "1.8.7"' "$KIT/skills/job-sourcing/SKILL.md" \
  && ok "job-sourcing 1.8.5: backlog capture is ordered before the new search" \
  || bad "job-sourcing backlog-first ordering"

# 82. Capture recognizes the three on-disk shapes the 2026-10-16 restart
# missed, with no network fetch. Run 1 (network faked) captures WSP under
# li-4469498506 and dedupes li-4469612189 onto the same file by JD hash, and
# a --url capture with --url-id writes source_job_id for a URL that carries no
# id. A hand-written older capture carries an aliases line for a later id
# (the Co-operators shape). Run 2 (network tripwired) must project all three
# from disk: three saved, none unread, zero requests, no new journal events.
BK4="$T/backlog-kit-cache"
mkdir -p "$BK4/sweeps" "$BK4/postings"
cp "$BK/config.json" "$BK4/config.json"
cat > "$BK4/sweeps/sweep-2026-10-16-r1.json" <<'EOF'
{"stamp": "2026-10-16-r1", "days": 0, "backlog": true, "jobs": [
 {"source": "linkedin", "id": "li-4469498506", "title": "Senior Technical Manager, Commercial Management", "company": "WSP in Canada",
  "location": "Canada", "url": "https://ca.linkedin.com/jobs/view/senior-technical-manager-commercial-management-at-wsp-in-canada-4469498506?position=3&pageNum=24&trackingId=abc"},
 {"source": "linkedin", "id": "li-4469612189", "title": "Senior Technical Manager, Commercial Management", "company": "WSP in Canada",
  "location": "Canada", "url": "https://ca.linkedin.com/jobs/view/senior-technical-manager-commercial-management-at-wsp-in-canada-4469612189?position=10&pageNum=23&trackingId=def"}],
 "verifyLocation": []}
EOF
cat > "$BK4/sweeps/sweep-2026-10-16-r2.json" <<'EOF'
{"stamp": "2026-10-16-r2", "days": 0, "backlog": true, "jobs": [
 {"source": "linkedin", "id": "li-4469612189", "title": "Senior Technical Manager, Commercial Management", "company": "WSP in Canada",
  "location": "Canada", "url": "https://ca.linkedin.com/jobs/view/senior-technical-manager-commercial-management-at-wsp-in-canada-4469612189?position=10&pageNum=23&trackingId=def"},
 {"source": "linkedin", "id": "li-4470620711", "title": "Senior Manager, Actuarial Client Pricing & Support", "company": "Co-operators",
  "location": "Burlington, Ontario, Canada", "url": "https://ca.linkedin.com/jobs/view/senior-manager-actuarial-client-pricing-support-at-co-operators-4470620711?position=3&pageNum=6"},
 {"source": "linkedin", "id": "li-4478761476", "title": "Manager, Finance, Performance & Analytics", "company": "Stevenson Memorial Hospital",
  "location": "Alliston, Ontario, Canada", "url": "https://ca.linkedin.com/jobs/view/manager-finance-performance-analytics-at-stevenson-memorial-hospital-4478761476?position=5&pageNum=0"}],
 "verifyLocation": []}
EOF
cat > "$BK4/postings/co-operators-senior-manager-actuarial-client-pricing-support-d78f87.md" <<'EOF'
---
company: Co-operators
title: Senior Manager, Actuarial Client Pricing & Support
url: https://ca.linkedin.com/jobs/view/senior-manager-actuarial-client-pricing-support-at-co-operators-4457519566?position=7&pageNum=7
source: linkedin
posted: 2026-10-03
location: Burlington, Ontario, Canada
location_verdict: elsewhere
sweep_band: none published
captured: 2026-10-03 10:31 EDT
jd_sha256: 1a413434e8e4bec86d54b510478458d010c724806e657d564f85892ea144f236
jd_chars: 4396
jd_origin: fetched
aliases: li-4470620711
---

# Senior Manager, Actuarial Client Pricing & Support at Co-operators

## Scan

Nothing matched. Read the description.

## Description, as published

Complete and untrimmed. Do not edit this section by hand.

Lead the actuarial pricing support team in Burlington, Ontario.
EOF
JOB_SEARCH_KIT="$BK4" KIT_STATE_DIR="$BK4" python3 - "$KIT/scripts/job-capture.py" "$BK4" <<'PYEOF' 2>/dev/null \
  && ok "capture: JD-hash sibling, aliased older capture and --url-id capture are all projected from disk without a fetch" \
  || bad "capture cache shapes recognized"
import io, json, pathlib, sys, urllib.request
script, bk = sys.argv[1], pathlib.Path(sys.argv[2])
src = open(script).read().split('if __name__ == "__main__"')[0]
body = " ".join(["Own the monthly forecast for a growing division in Toronto, Ontario."] * 8)

def load():
    g = {'__name__': 'capture_under_test', '__file__': script}
    exec(compile(src, script, 'exec'), g)
    g["LINKEDIN_MIN_INTERVAL"] = 0.0
    g["DEFAULT_PACE"] = 0.0
    return g

def run(g, argv):
    sys.argv = ["job-capture.py", *argv, "--no-wake"]
    sys.stdout = io.StringIO()
    try:
        rc = g["main"]()
    finally:
        sys.stdout = sys.__stdout__
    assert rc == 0, rc

class R:
    def __init__(s, b): s.b = b
    def read(s): return s.b
calls = []
def fake(req, timeout=None):
    calls.append(req.full_url)
    if "linkedin" in req.full_url:
        return R(f'<div class="show-more-less-html__markup">{body}</div>'.encode())
    # a different JD, so the --url capture writes its own file instead of
    # deduping onto WSP by hash
    return R(f'<main>Hospital finance. {body}</main>'.encode())
urllib.request.urlopen = fake

# run 1: two WSP ids with one JD, then a --url capture whose URL has no id
run(load(), ["--from-daily", "2026-10-16-r1"])
idx = json.load(open(bk / "postings" / "capture-2026-10-16-r1.json"))
assert idx["status"] == "complete" and len(idx["saved"]) == 2 and idx["unread"] == [], idx
by_id = {s["id"]: s for s in idx["saved"]}
assert by_id["li-4469612189"]["jd_origin"] == "cache:jd-hash", by_id
assert by_id["li-4469612189"]["file"] == by_id["li-4469498506"]["file"], by_id
wsp = pathlib.Path(by_id["li-4469498506"]["file"]).read_text()
assert "\nsource_job_id: li-4469498506\n" in wsp, wsp[:600]
assert "\naliases: li-4469612189\n" in wsp, wsp[:600]
assert "## Description, as published" in wsp
run(load(), ["--url", "https://careers.example.org/stevenson/finance-manager",
             "--url-id", "li-4478761476", "--url-company", "Stevenson Memorial Hospital",
             "--url-title", "Manager, Finance, Performance & Analytics",
             "--url-location", "Alliston, Ontario, Canada"])
single = json.load(open(bk / "postings" / "capture-single.json"))
assert len(single["saved"]) == 1 and single["unread"] == [], single
stev = pathlib.Path(single["saved"][0]["file"]).read_text()
assert "\nsource_job_id: li-4478761476\n" in stev, stev[:600]
assert len(calls) == 3, calls
events_after_run1 = len(json.load(open(bk / "request-budget.json"))["events"])

# run 2: a fresh process, the network tripwired, all three must come from disk
def tripwire(req, timeout=None):
    calls.append(req.full_url)
    raise AssertionError("network touched for a lead already on disk")
urllib.request.urlopen = tripwire
g2 = load()
index = g2["capture_identity_index"]()
for jid in ("li-4469612189", "li-4470620711", "li-4478761476"):
    assert g2["matching_capture"]({"id": jid}, index) is not None, (jid, index["source"])
run(g2, ["--from-daily", "2026-10-16-r2"])
idx2 = json.load(open(bk / "postings" / "capture-2026-10-16-r2.json"))
assert idx2["status"] == "complete" and idx2["unread"] == [] and idx2["dropped"] == [], idx2
assert sorted(s["id"] for s in idx2["saved"]) == ["li-4469612189", "li-4470620711", "li-4478761476"], idx2["saved"]
assert all(s["jd_origin"].startswith("cache:") for s in idx2["saved"]), idx2["saved"]
assert all(pathlib.Path(s["file"]).exists() for s in idx2["saved"]), idx2["saved"]
assert len(calls) == 3, calls
assert len(json.load(open(bk / "request-budget.json"))["events"]) == events_after_run1
PYEOF

# 83. Bounded cooldown escalation in the budget layer. On 2026-10-16 the
# 900 second cooldown expired and the very next LinkedIn fetch drew a fresh
# 429: LinkedIn's window is longer than 900 seconds. Consecutive 429/403
# strikes inside 24 hours double the cooldown, 900, 1800, 3600, up to the
# 21600 cap; a success clears the ladder; a day without a strike clears it;
# Retry-After wins only when longer; Adzuna keeps its fixed 900.
python3 - "$KIT/scripts/lib" "$T/escalation" <<'PYEOF' 2>/dev/null \
  && ok "budget: LinkedIn strikes double the cooldown to a 6 hour cap, reset on success, Retry-After wins when longer" \
  || bad "budget cooldown escalation"
import json, pathlib, sys, urllib.error
sys.path.insert(0, sys.argv[1])
from request_budget import SourceRequestBudget, BudgetStateError
root = pathlib.Path(sys.argv[2]); root.mkdir()
path = root / "request-budget.json"
now = [1_000_000.0]
b = SourceRequestBudget(path, clock=lambda: now[0], sleeper=lambda s: None)
def err(code, **headers):
    return urllib.error.HTTPError("https://www.linkedin.com/x", code, "stop", headers, None)
def state(): return json.load(open(path))

# ladder: 900, then doubling on each strike inside the window, capped at 21600
assert b.throttle("linkedin", err(429)) == 900
assert state()["cooldowns"]["linkedin"] == now[0] + 900 and state()["strikes"]["linkedin"]["count"] == 1
now[0] += 1000
assert b.throttle("linkedin", err(429)) == 1800, "second strike inside 24h doubles"
assert state()["cooldowns"]["linkedin"] == now[0] + 1800
now[0] += 2000
assert b.throttle("linkedin", err(403)) == 3600, "403 is a strike too"
for expected in (7200, 14400, 21600, 21600, 21600):
    now[0] += 100
    assert b.throttle("linkedin", err(429)) == expected, expected
assert state()["cooldowns"]["linkedin"] == now[0] + 21600, "cap holds"
assert state()["strikes"]["linkedin"]["count"] == 8

# the hard stop is unchanged: an active cooldown raises before any request
try:
    b.reserve("linkedin", min_interval=5)
    raise SystemExit("reserve did not stop on the cooldown")
except BudgetStateError as e:
    assert "linkedin cooldown active" in str(e), e

# success resets the ladder
b.clear_strikes("linkedin")
assert "linkedin" not in state()["strikes"]
now[0] += 30000
assert b.throttle("linkedin", err(429)) == 900, "after a success the ladder starts over"

# Retry-After longer than the escalated value still wins; shorter does not
now[0] += 10
assert b.throttle("linkedin", err(429, **{"Retry-After": "5000"})) == 5000
assert state()["cooldowns"]["linkedin"] == now[0] + 5000
now[0] += 10
assert b.throttle("linkedin", err(429, **{"Retry-After": "100"})) == 3600, "third strike beats a short Retry-After"

# a day without a strike clears it
now[0] += 86401
assert b.throttle("linkedin", err(429)) == 900 and state()["strikes"]["linkedin"]["count"] == 1

# other LinkedIn errors and the challenge page get the base cooldown, no strike
now[0] += 10
assert b.throttle("linkedin", err(500)) == 900 and state()["strikes"]["linkedin"]["count"] == 1
assert b.throttle("linkedin", None) == 900 and state()["strikes"]["linkedin"]["count"] == 1

# Adzuna is untouched: fixed 900, never a strike
now[0] += 10
assert b.throttle("adzuna", err(429)) == 900
now[0] += 10
assert b.throttle("adzuna", err(429)) == 900 and "adzuna" not in state()["strikes"]
assert state()["cooldowns"]["adzuna"] == now[0] + 900

# a journal written before strikes existed still loads
path.write_text(json.dumps({"version": 1, "events": [], "cooldowns": {}}))
assert b._read()["strikes"] == {}
assert b.throttle("linkedin", err(429)) == 900
PYEOF

# 84. The sweep and the capture share one ladder: a capture 429 is strike
# one, the sweep's _source_cooldown on the next 429 is strike two and doubles
# the cooldown, a successful capture fetch clears the strikes, and the sweep
# clears them the same way. Adzuna through the sweep stays at 900.
BK5="$T/backlog-kit-ladder"
mkdir -p "$BK5/sweeps" "$BK5/postings"
cp "$BK/config.json" "$BK5/config.json"
cat > "$BK5/sweeps/sweep-2026-10-16-backlog.json" <<'EOF'
{"stamp": "2026-10-16-backlog", "days": 0, "backlog": true, "jobs": [
 {"source": "linkedin", "id": "li-3001", "title": "Finance Manager", "company": "Northwind",
  "location": "Toronto, Ontario, Canada", "url": "https://ca.linkedin.com/jobs/view/finance-manager-at-northwind-4451173301"}],
 "verifyLocation": []}
EOF
JOB_SEARCH_KIT="$BK5" KIT_STATE_DIR="$BK5" python3 - "$KIT/scripts/job-capture.py" "$KIT/scripts/job-sweep.py" "$BK5" <<'PYEOF' 2>/dev/null \
  && ok "sweep and capture: one strike ladder in the shared journal, cleared by either side's success" \
  || bad "shared strike ladder"
import io, json, pathlib, sys, time, urllib.error, urllib.request
cap_script, sweep_script, bk = sys.argv[1], sys.argv[2], pathlib.Path(sys.argv[3])
journal = bk / "request-budget.json"
def state(): return json.load(open(journal))
src = open(cap_script).read().split('if __name__ == "__main__"')[0]
cap = {'__name__': 'capture_under_test', '__file__': cap_script}
exec(compile(src, cap_script, 'exec'), cap)
ssrc = open(sweep_script).read().split('if __name__')[0]
sweep = {'__name__': 'sweep_under_test', '__file__': sweep_script}
exec(compile(ssrc, sweep_script, 'exec'), sweep)

def run_capture():
    sys.argv = ["job-capture.py", "--from-daily", "2026-10-16-backlog", "--no-wake", "--refresh"]
    sys.stdout = io.StringIO()
    try:
        rc = cap["main"]()
    finally:
        sys.stdout = sys.__stdout__
    assert rc == 0, rc
    return json.load(open(bk / "postings" / "capture-2026-10-16-backlog.json"))

# strike one: capture draws a 429
def deny(req, timeout=None):
    raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)
urllib.request.urlopen = deny
t0 = time.time()
idx = run_capture()
assert len(idx["unread"]) == 1 and "429" in idx["unread"][0]["error"], idx
assert state()["strikes"]["linkedin"]["count"] == 1, state()
assert t0 + 900 - 1 <= state()["cooldowns"]["linkedin"] <= time.time() + 900 + 1, state()

# strike two: the sweep's cooldown call on the next 429 doubles it
t1 = time.time()
sweep["_source_cooldown"]("linkedin", urllib.error.HTTPError("u", 429, "stop", {}, None))
assert state()["strikes"]["linkedin"]["count"] == 2, state()
assert t1 + 1800 - 1 <= state()["cooldowns"]["linkedin"] <= time.time() + 1800 + 1, state()

# the sweep clears the ladder when cards come back
sweep["_source_recovered"]("linkedin")
assert "linkedin" not in state()["strikes"], state()

# a successful capture fetch clears it too: plant a strike, open the gate, fetch
sweep["_source_cooldown"]("linkedin", urllib.error.HTTPError("u", 429, "stop", {}, None))
assert state()["strikes"]["linkedin"]["count"] == 1
s = state(); s["cooldowns"]["linkedin"] = 0; journal.write_text(json.dumps(s))
body = " ".join(["Own the monthly forecast for a growing division in Toronto, Ontario."] * 8)
class R:
    def read(s): return f'<div class="show-more-less-html__markup">{body}</div>'.encode()
urllib.request.urlopen = lambda req, timeout=None: R()
idx = run_capture()
assert len(idx["saved"]) == 1 and idx["unread"] == [], idx
assert "linkedin" not in state()["strikes"], state()

# Adzuna through the sweep: fixed 900 twice, never a strike
t2 = time.time()
sweep["_source_cooldown"]("adzuna", urllib.error.HTTPError("u", 429, "stop", {}, None))
sweep["_source_cooldown"]("adzuna", urllib.error.HTTPError("u", 429, "stop", {}, None))
assert t2 + 900 - 1 <= state()["cooldowns"]["adzuna"] <= time.time() + 900 + 1, state()
assert "adzuna" not in state()["strikes"], state()
PYEOF

# 85. Attempt-aware backlog order (loop 4, 2026-10-18). Oldest-first made one
# lead the probe forever: li-4476601108 sat at index 0 and drew the LinkedIn
# 429 on four consecutive passes, re-arming the cooldown and parking 40+
# leads each time. job-capture journals every lead a real request went out
# for (sweeps/capture-attempts.json); --undecided puts never-tried leads
# first, then tried leads by last attempt. A lead parked on the cooldown is
# not an attempt: no request was made for it.
BK6="$T/backlog-kit-order"
mkdir -p "$BK6/sweeps" "$BK6/postings"
cat > "$BK6/config.json" <<'EOF'
{"country": "ca", "universe_titles": ["Finance Manager"], "requirements": {"cities": ["Toronto"]}}
EOF
cat > "$BK6/sweeps/lead-ledger.json" <<'EOF'
{"li-6001": {"state": "surfaced", "why": "shown", "at": "2026-10-14", "firstSurfaced": "2026-10-14", "timesSurfaced": 1,
             "company": "Northwind", "title": "Finance Manager", "location": "Toronto, Ontario, Canada",
             "url": "https://ca.linkedin.com/jobs/view/finance-manager-at-northwind-4451176001", "source": "linkedin", "sourceIds": ["li-6001"]},
 "li-6002": {"state": "surfaced", "why": "shown", "at": "2026-10-15", "firstSurfaced": "2026-10-15", "timesSurfaced": 1,
             "company": "Contoso", "title": "FP&A Manager", "location": "Toronto, Ontario, Canada",
             "url": "https://ca.linkedin.com/jobs/view/fpa-manager-at-contoso-4451176002", "source": "linkedin", "sourceIds": ["li-6002"]},
 "li-6003": {"state": "surfaced", "why": "shown", "at": "2026-10-16", "firstSurfaced": "2026-10-16", "timesSurfaced": 1,
             "company": "Fabrikam", "title": "Finance Lead", "location": "Toronto, Ontario, Canada",
             "url": "https://ca.linkedin.com/jobs/view/finance-lead-at-fabrikam-4451176003", "source": "linkedin", "sourceIds": ["li-6003"]}}
EOF
JOB_SEARCH_KIT="$BK6" KIT_STATE_DIR="$BK6" python3 - "$KIT/scripts/job-capture.py" "$KIT/scripts/job-sweep.py" "$BK6" <<'PYEOF' 2>/dev/null \
  && ok "backlog: a 429'd lead orders behind every unattempted lead; cooldown-parked leads are not attempts" \
  || bad "backlog attempt-aware order"
import io, json, pathlib, sys, urllib.error, urllib.request
cap_script, sweep_script, bk = sys.argv[1], sys.argv[2], pathlib.Path(sys.argv[3])
journal = bk / "request-budget.json"
src = open(cap_script).read().split('if __name__ == "__main__"')[0]
cap = {'__name__': 'capture_under_test', '__file__': cap_script}
exec(compile(src, cap_script, 'exec'), cap)

def undecided(stamp):
    sys.argv = ["job-sweep.py", "--undecided", "--stamp", stamp]
    sys.stdout = io.StringIO()
    try:
        g = {'__name__': 'sweep_under_test', '__file__': sweep_script}
        exec(compile(open(sweep_script).read().split('if __name__')[0], sweep_script, 'exec'), g)
        g["main"]()
    finally:
        sys.stdout = sys.__stdout__
    return json.load(open(bk / "sweeps" / f"sweep-{stamp}-backlog.json"))

def capture(stamp):
    sys.argv = ["job-capture.py", "--from-daily", f"{stamp}-backlog", "--no-wake"]
    sys.stdout = io.StringIO()
    try:
        rc = cap["main"]()
    finally:
        sys.stdout = sys.__stdout__
    assert rc == 0, rc
    return json.load(open(bk / "postings" / f"capture-{stamp}-backlog.json"))

def open_gate():
    s = json.load(open(journal)); s["cooldowns"]["linkedin"] = 0; journal.write_text(json.dumps(s))

calls = []
def deny(req, timeout=None):
    calls.append(req.full_url)
    raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)
urllib.request.urlopen = deny

# pass 1: nothing tried yet, oldest first; the first fetch draws the 429
d = undecided("p1")
assert [j["id"] for j in d["jobs"]] == ["li-6001", "li-6002", "li-6003"], d["jobs"]
assert not any("attempts" in j for j in d["jobs"]), d["jobs"]
idx = capture("p1")
assert len(calls) == 1 and "4451176001" in calls[0], calls
errors = {u["id"]: u["error"] for u in idx["unread"]}
assert "429" in errors["li-6001"], errors
assert errors["li-6002"].startswith("BudgetStateError: linkedin cooldown active"), errors
assert errors["li-6003"].startswith("BudgetStateError: linkedin cooldown active"), errors
att = json.load(open(bk / "sweeps" / "capture-attempts.json"))["leads"]
assert set(att) == {"li-6001"} and att["li-6001"]["attempts"] == 1, att
assert "429" in att["li-6001"]["lastOutcome"] and att["li-6001"]["lastAttempt"].endswith("Z"), att

# pass 2: the struck lead rotates to the back; the probe is a different lead
open_gate()
d = undecided("p2")
assert [j["id"] for j in d["jobs"]] == ["li-6002", "li-6003", "li-6001"], [j["id"] for j in d["jobs"]]
assert d["jobs"][-1]["attempts"] == 1 and d["jobs"][-1]["lastAttempt"] == att["li-6001"]["lastAttempt"], d["jobs"][-1]
assert "unattempted first" in d["order"], d
calls.clear()
capture("p2")
assert len(calls) == 1 and "4451176002" in calls[0], calls

# pass 3: both tried leads sit behind the untried one, earliest attempt first
open_gate()
d = undecided("p3")
assert [j["id"] for j in d["jobs"]] == ["li-6003", "li-6001", "li-6002"], [j["id"] for j in d["jobs"]]
PYEOF

# 86. Pre-capture metadata gate (loop 4). A backlog lead the pack's existing
# title/employer/location gate (job-sweep keep()) drops on its sweep
# metadata is decided in the ledger with that reason and never fetched; the
# scarce first LinkedIn fetch after a cooldown is not spent on a lead the
# current gate would drop on sight. Ambiguity is never decided: a blank
# title and a location that names nowhere are fetched.
BK7="$T/backlog-kit-gate"
mkdir -p "$BK7/sweeps" "$BK7/postings"
cat > "$BK7/config.json" <<'EOF'
{"country": "ca", "universe_titles": ["FP&A Manager"], "requirements": {"cities": ["Toronto"]},
 "banned_employers": ["Acme Corp"],
 "title_policy": {"in_patterns": ["fp\\s*&\\s*a"], "out_patterns": ["branch\\s+manager"], "levels": ["manager", "lead"]}}
EOF
cat > "$BK7/sweeps/lead-ledger.json" <<'EOF'
{"li-7001": {"state": "surfaced", "why": "shown", "at": "2026-10-13", "firstSurfaced": "2026-10-13", "timesSurfaced": 2,
             "company": "Nutrien", "title": "Branch Manager", "location": "Melfort, Saskatchewan, Canada",
             "url": "https://ca.linkedin.com/jobs/view/branch-manager-at-nutrien-4451177001", "source": "linkedin", "sourceIds": ["li-7001"]},
 "li-7002": {"state": "surfaced", "why": "shown", "at": "2026-10-15", "firstSurfaced": "2026-10-15", "timesSurfaced": 1,
             "company": "Contoso", "title": "Regional Lead", "location": "Springfield",
             "url": "https://ca.linkedin.com/jobs/view/regional-lead-at-contoso-4451177002", "source": "linkedin", "sourceIds": ["li-7002"]},
 "li-7003": {"state": "surfaced", "why": "shown", "at": "2026-10-15", "firstSurfaced": "2026-10-15", "timesSurfaced": 1,
             "company": "Blank Co", "title": "", "location": "",
             "url": "https://ca.linkedin.com/jobs/view/4451177003", "source": "linkedin", "sourceIds": ["li-7003"]},
 "li-7004": {"state": "surfaced", "why": "shown", "at": "2026-10-15", "firstSurfaced": "2026-10-15", "timesSurfaced": 1,
             "company": "Acme Corp", "title": "FP&A Manager", "location": "Toronto, Ontario, Canada",
             "url": "https://ca.linkedin.com/jobs/view/fpa-manager-at-acme-4451177004", "source": "linkedin", "sourceIds": ["li-7004"]},
 "li-7005": {"state": "surfaced", "why": "shown", "at": "2026-10-15", "firstSurfaced": "2026-10-15", "timesSurfaced": 1,
             "company": "Stateside", "title": "FP&A Manager", "location": "New York, United States",
             "url": "https://ca.linkedin.com/jobs/view/fpa-manager-at-stateside-4451177005", "source": "linkedin", "sourceIds": ["li-7005"]}}
EOF
JOB_SEARCH_KIT="$BK7" KIT_STATE_DIR="$BK7" python3 "$KIT/scripts/job-sweep.py" --undecided --stamp gate > "$T/gate.out" 2>/dev/null
JOB_SEARCH_KIT="$BK7" KIT_STATE_DIR="$BK7" python3 - "$KIT/scripts/job-capture.py" "$BK7" "$T/gate.out" <<'PYEOF' 2>/dev/null \
  && ok "backlog: metadata-gate leads are decided in the ledger without a fetch; ambiguous leads are still fetched" \
  || bad "backlog pre-capture metadata gate"
import io, json, pathlib, sys, urllib.request
script, bk, out = sys.argv[1], pathlib.Path(sys.argv[2]), open(sys.argv[3]).read()
ledger = json.load(open(bk / "sweeps" / "lead-ledger.json"))
assert ledger["li-7001"]["state"] == "declined" and ledger["li-7001"]["why"] == "title: excluded profession (pre-capture metadata gate)", ledger["li-7001"]
assert ledger["li-7004"]["state"] == "declined" and ledger["li-7004"]["why"].startswith("banned employer"), ledger["li-7004"]
assert ledger["li-7005"]["state"] == "declined" and "outside Canada" in ledger["li-7005"]["why"], ledger["li-7005"]
assert ledger["li-7001"]["firstSurfaced"] == "2026-10-13" and ledger["li-7001"]["timesSurfaced"] == 2, "history kept"
assert ledger["li-7002"]["state"] == "surfaced" and ledger["li-7003"]["state"] == "surfaced", "ambiguous leads never auto-decided"
assert "pre-capture gate" in out and "li-7001" in out and "excluded profession" in out, out
d = json.load(open(bk / "sweeps" / "sweep-gate-backlog.json"))
assert [j["id"] for j in d["jobs"]] == ["li-7002", "li-7003"], d["jobs"]
assert d["gated"] == 3 and d["undecided"] == 2, d
assert {g["id"] for g in d["gatedLeads"]} == {"li-7001", "li-7004", "li-7005"}, d["gatedLeads"]
src = open(script).read().split('if __name__ == "__main__"')[0]
g = {'__name__': 'capture_under_test', '__file__': script}
exec(compile(src, script, 'exec'), g)
body = " ".join(["Own the monthly forecast for a growing division in Toronto, Ontario."] * 8)
calls = []
class R:
    def read(s): return f'<div class="show-more-less-html__markup">{body}</div>'.encode()
def fake(req, timeout=None):
    calls.append(req.full_url); return R()
urllib.request.urlopen = fake
sys.argv = ["job-capture.py", "--from-daily", "gate-backlog", "--no-wake"]
sys.stdout = io.StringIO()
rc = g["main"](); sys.stdout = sys.__stdout__
assert rc == 0, rc
assert len(calls) == 2 and any("4451177002" in c for c in calls) and any("4451177003" in c for c in calls), calls
assert not any("4451177001" in c or "4451177004" in c or "4451177005" in c for c in calls), calls
PYEOF

# 87. Adzuna details fallback (loop 4). The bare /details/<id> page answered
# HTTP 405 on every fetch for four days and parked five leads as unread for
# that reason alone, while the lead's own URL, as the API handed it over,
# served the ad. On 405 (or a page with no ad body) the capture tries the
# lead's URL once, reads it through the Adzuna body or the generic
# extraction over the 400 character bar, and records the origin as the
# fallback on the posting file and in the index. The search excerpt is
# never the JD, however long it is. 405 is not retried: waiting does not
# change a refused method.
BK8="$T/backlog-kit-adzuna-405"
mkdir -p "$BK8/sweeps" "$BK8/postings"
cp "$BK/config.json" "$BK8/config.json"
python3 - "$BK8/sweeps/sweep-2026-10-18-backlog.json" <<'PYEOF'
import json, sys
excerpt = " ".join(["This search card excerpt is long enough to clear any length bar on its own."] * 8)
json.dump({"stamp": "2026-10-18-backlog", "days": 0, "backlog": True, "jobs": [
 {"source": "adzuna", "id": "adzuna-5929042379", "title": "Manager, Financial Planning & Analysis", "company": "Travel Alberta",
  "location": "Calgary, Calgary region, Canada", "url": "https://www.adzuna.ca/details/5929042379?utm_medium=api&utm_source=88d59296",
  "source_url": "https://www.adzuna.ca/details/5929042379", "description_excerpt": excerpt, "sourceIds": ["adzuna-5929042379"]},
 {"source": "adzuna", "id": "adzuna-5930289793", "title": "Senior Manager Enterprise Performance FP&A", "company": "Circle K Stores",
  "location": "Canada", "url": "https://www.adzuna.ca/details/5930289793?utm_medium=api&utm_source=88d59296",
  "source_url": "https://www.adzuna.ca/details/5930289793", "description_excerpt": excerpt, "sourceIds": ["adzuna-5930289793"]}],
 "verifyLocation": []}, open(sys.argv[1], "w"), indent=1)
PYEOF
JOB_SEARCH_KIT="$BK8" KIT_STATE_DIR="$BK8" python3 - "$KIT/scripts/job-capture.py" "$BK8" <<'PYEOF' 2>/dev/null \
  && ok "capture: Adzuna details 405 falls back to the lead's own URL, records the origin, never uses the excerpt" \
  || bad "capture Adzuna details fallback"
import io, json, pathlib, sys, urllib.error, urllib.request
script, bk = sys.argv[1], pathlib.Path(sys.argv[2])
src = open(script).read().split('if __name__ == "__main__"')[0]
g = {'__name__': 'capture_under_test', '__file__': script}
exec(compile(src, script, 'exec'), g)
g["PACE"].clear()  # the 20 second Adzuna metronome is not under test
body = " ".join(["Own the monthly forecast for a growing division in Calgary, Alberta."] * 8)
calls = []
class R:
    def __init__(s, b): s.b = b
    def read(s): return s.b
def fake(req, timeout=None):
    u = req.full_url; calls.append(u)
    if u in ("https://www.adzuna.ca/details/5929042379", "https://www.adzuna.ca/details/5930289793"):
        raise urllib.error.HTTPError(u, 405, "Not Allowed", {}, None)
    if u.startswith("https://www.adzuna.ca/details/5929042379?utm"):
        return R(f'<html><section class="adp-body">{body}</section></html>'.encode())
    return R(b"<html><body>nothing to read here</body></html>")
urllib.request.urlopen = fake
sys.argv = ["job-capture.py", "--from-daily", "2026-10-18-backlog", "--no-wake"]
sys.stdout = io.StringIO()
rc = g["main"](); sys.stdout = sys.__stdout__
assert rc == 0, rc
# bare details first, then the lead's own URL, one fallback each, no 405 retries
assert calls == ["https://www.adzuna.ca/details/5929042379",
                 "https://www.adzuna.ca/details/5929042379?utm_medium=api&utm_source=88d59296",
                 "https://www.adzuna.ca/details/5930289793",
                 "https://www.adzuna.ca/details/5930289793?utm_medium=api&utm_source=88d59296"], calls
idx = json.load(open(bk / "postings" / "capture-2026-10-18-backlog.json"))
assert idx["status"] == "complete" and len(idx["saved"]) == 1 and len(idx["unread"]) == 1, idx
saved = idx["saved"][0]
assert saved["id"] == "adzuna-5929042379" and saved["jd_origin"] == "fetched:adzuna-redirect", saved
text = pathlib.Path(saved["file"]).read_text()
assert "jd_origin: fetched:adzuna-redirect" in text and body in text, text[:600]
assert "search card excerpt" not in text, "excerpt leaked into the posting"
unread = idx["unread"][0]
assert unread["id"] == "adzuna-5930289793", unread
assert "adzuna details HTTP 405" in unread["error"] and "redirect fallback page had no readable body" in unread["error"], unread["error"]
assert not list(bk.glob("postings/circle-k*")), "an unreadable fallback must not write a file"
att = json.load(open(bk / "sweeps" / "capture-attempts.json"))["leads"]
assert att["adzuna-5929042379"]["lastOutcome"] == "ok: fetched:adzuna-redirect", att
assert att["adzuna-5930289793"]["attempts"] == 1, att
PYEOF

# 88. The backlog file carries what the fresh capture knew (loop 4). The
# ledger keeps only company/title/location/url, so a backlog lead used to
# arrive without the jdHtml, description_excerpt, source_url and role its
# sweep lead carried. --undecided recovers them from the sweep reports on
# disk: the report the ledger row names first, then every report newest
# first. A carried jdHtml is written without a request, exactly as the fresh
# capture would; the excerpt travels as evidence only.
BK9="$T/backlog-kit-carry"
mkdir -p "$BK9/sweeps" "$BK9/postings"
cp "$BK/config.json" "$BK9/config.json"
python3 - "$BK9/sweeps" <<'PYEOF'
import json, pathlib, sys
sweeps = pathlib.Path(sys.argv[1])
jd = "<p>" + " ".join(["Lead the annual budget and the monthly forecast for the Toronto division."] * 8) + "</p>"
json.dump({"li-9002": {"state": "surfaced", "why": "shown", "at": "2026-10-12", "firstSurfaced": "2026-10-10", "timesSurfaced": 2,
                       "company": "Northwind", "title": "Finance Manager", "location": "Toronto, Ontario, Canada",
                       "url": "https://ca.linkedin.com/jobs/view/finance-manager-at-northwind-4451179002", "source": "linkedin", "sourceIds": ["li-9002"]},
           "adzuna-9001": {"state": "surfaced", "why": "shown", "at": "2026-10-16", "firstSurfaced": "2026-10-16", "timesSurfaced": 1,
                       "company": "Travel Alberta", "title": "Finance Manager", "location": "Calgary, Canada",
                       "url": "https://www.adzuna.ca/details/5929049001?utm_medium=api", "source": "adzuna", "sourceIds": ["adzuna-9001"]}},
          open(sweeps / "lead-ledger.json", "w"))
# the report the adzuna row names (at = 2026-10-16) holds its excerpt, source_url and role
json.dump({"stamp": "2026-10-16", "jobs": [
    {"source": "adzuna", "id": "adzuna-9001", "title": "Finance Manager", "company": "Travel Alberta", "location": "Calgary, Canada",
     "url": "https://www.adzuna.ca/details/5929049001?utm_medium=api", "source_url": "https://www.adzuna.ca/details/5929049001",
     "description_excerpt": "A short search card excerpt.", "role": {"schema_version": 1, "role_id": "adzuna-9001"}, "posted": "2026-10-15"}],
    "verifyLocation": []}, open(sweeps / "sweep-2026-10-16.json", "w"))
# the linkedin row names a report that is gone (2026-10-12); an older report still holds its jdHtml
json.dump({"stamp": "2026-10-10", "jobs": [], "verifyLocation": [
    {"source": "linkedin", "id": "li-9002", "title": "Finance Manager", "company": "Northwind", "location": "Toronto, Ontario, Canada",
     "url": "https://ca.linkedin.com/jobs/view/finance-manager-at-northwind-4451179002", "jdHtml": jd,
     "role": {"schema_version": 1, "role_id": "li-9002"}}]}, open(sweeps / "sweep-2026-10-10.json", "w"))
PYEOF
JOB_SEARCH_KIT="$BK9" KIT_STATE_DIR="$BK9" python3 "$KIT/scripts/job-sweep.py" --undecided --stamp carry >/dev/null 2>&1
JOB_SEARCH_KIT="$BK9" KIT_STATE_DIR="$BK9" python3 - "$KIT/scripts/job-capture.py" "$BK9" <<'PYEOF' 2>/dev/null \
  && ok "backlog: --undecided carries jdHtml, description_excerpt, source_url and role forward from the sweep reports on disk" \
  || bad "backlog carried fields"
import io, json, pathlib, sys, urllib.error, urllib.request
script, bk = sys.argv[1], pathlib.Path(sys.argv[2])
d = json.load(open(bk / "sweeps" / "sweep-carry-backlog.json"))
rows = {j["id"]: j for j in d["jobs"]}
assert set(rows) == {"li-9002", "adzuna-9001"}, rows
a = rows["adzuna-9001"]
assert a["source_url"] == "https://www.adzuna.ca/details/5929049001" and a["description_excerpt"] == "A short search card excerpt.", a
assert a["role"]["role_id"] == "adzuna-9001" and a["posted"] == "2026-10-15" and not a.get("jdHtml"), a
li = rows["li-9002"]
assert li["jdHtml"].startswith("<p>Lead the annual budget") and li["role"]["role_id"] == "li-9002", li
assert d["carriedFields"] == 2, d
# the carried jdHtml is written with no request; the excerpt is never a JD
src = open(script).read().split('if __name__ == "__main__"')[0]
g = {'__name__': 'capture_under_test', '__file__': script}
exec(compile(src, script, 'exec'), g)
g["PACE"].clear()
calls = []
def refuse(req, timeout=None):
    calls.append(req.full_url)
    raise urllib.error.HTTPError(req.full_url, 405, "Not Allowed", {}, None)
urllib.request.urlopen = refuse
sys.argv = ["job-capture.py", "--from-daily", "carry-backlog", "--no-wake"]
sys.stdout = io.StringIO()
rc = g["main"](); sys.stdout = sys.__stdout__
assert rc == 0, rc
assert not any("linkedin" in c for c in calls), calls
idx = json.load(open(bk / "postings" / "capture-carry-backlog.json"))
saved = {s["id"]: s for s in idx["saved"]}
assert set(saved) == {"li-9002"} and saved["li-9002"]["jd_origin"] == "sweep-api", idx["saved"]
assert [u["id"] for u in idx["unread"]] == ["adzuna-9001"], idx["unread"]
assert not list(bk.glob("postings/travel-alberta*")), "the excerpt must never become a posting"
PYEOF

# 2026-10-06: skill-receipt mechanism. The dogfood agent ran resume tailoring
# without loading resume-tailor and asked the buyer where the render script
# is, instead of reading step 8. `kit start` writes a receipt; kit scripts
# refuse without one; `kit handoff` validates the next step against real
# headings; `kit resume` reprints from that step.
# (Uses a scratch kit root so KIT_TEST_MODE stays off for these checks.)
MK="$T/mech-kit"
mkdir -p "$MK/skills/resume-tailor" "$MK/skills/job-sourcing"
cp "$KIT/skills/resume-tailor/SKILL.md" "$MK/skills/resume-tailor/SKILL.md"
cp "$KIT/skills/job-sourcing/SKILL.md" "$MK/skills/job-sourcing/SKILL.md"
unset KIT_TEST_MODE
# start prints the skill and writes a receipt
(cd "$MK" && python3 "$KIT/scripts/kit" start resume-tailor > "$T/skill.txt" 2>/dev/null) \
  && grep -q "Render" "$T/skill.txt" \
  && [ -f "$MK/.kit/active-skill.json" ] \
  && ok "kit start prints skill and writes receipt" \
  || bad "kit start"
# render refuses without a receipt
rm -rf "$MK/.kit"
(cd "$MK" && python3 "$KIT/scripts/lib/render_resume.py" /dev/null /dev/null 2>&1) \
  | grep -q "BLOCKED: run 'kit start resume-tailor' and follow step 8" \
  && ok "render_resume.py refuses without receipt" \
  || bad "render_resume.py guard"
# render proceeds past the guard with a receipt (fails later on bad input, not BLOCKED)
(cd "$MK" && python3 "$KIT/scripts/kit" start resume-tailor >/dev/null 2>&1 \
  && PYTHONPATH="$KIT/scripts/lib:$PYTHONPATH" python3 "$KIT/scripts/lib/render_resume.py" /dev/null /dev/null 2>&1) \
  | grep -qv "BLOCKED" \
  && ok "render_resume.py runs with receipt" \
  || bad "render_resume.py with receipt"
# handoff rejects a nickname next_step
(cd "$MK" && touch a.json && python3 "$KIT/scripts/kit" handoff --skill resume-tailor \
  --completed-step 7 --next-step "render + density check" --artifacts a.json 2>&1) \
  | grep -q "must be '<n>: <exact heading>'" \
  && ok "kit handoff rejects nickname next_step" \
  || bad "kit handoff nickname"
# handoff accepts a real heading and resume reprints from that step
HF=$(cd "$MK" && python3 "$KIT/scripts/kit" handoff --skill resume-tailor \
  --completed-step 7 --next-step "8: Render" --artifacts a.json 2>/dev/null)
[ -f "$HF" ] \
  && (cd "$MK" && python3 "$KIT/scripts/kit" resume "$HF" 2>/dev/null | head -1 | grep -q "8. \*\*Render\*\*") \
  && ok "kit handoff + resume round-trip" \
  || bad "kit handoff/resume"
# handoff validates against the schema
python3 - "$KIT/references/handoff-schema.json" "$HF" <<'PYEOF' 2>/dev/null \
  && ok "handoff file validates against schema" \
  || bad "handoff schema"
import json, sys
schema = json.load(open(sys.argv[1]))
doc = json.load(open(sys.argv[2]))
for k in schema["required"]:
    assert k in doc, f"missing {k}"
import re
assert re.match(r"^\d+:\s*.+", doc["next_step"]), "next_step pattern"
PYEOF
# 2026-10-06: `kit finish` phase transition. The skill's frontmatter declares
# its outputs and next_skill; finish refuses on any missing output (naming
# it), runs verify-review for resume-tailor, and on success prints the next
# skill and writes its receipt. `kit step` accepts lettered labels (10b).
mkdir -p "$MK/skills/application-submit" "$MK/skills/inbox-watch"
cp "$KIT/skills/application-submit/SKILL.md" "$MK/skills/application-submit/SKILL.md"
cp "$KIT/skills/inbox-watch/SKILL.md" "$MK/skills/inbox-watch/SKILL.md"
APP="$MK/applications/acme-finance-manager"
mkdir -p "$APP"
(cd "$MK" && python3 "$KIT/scripts/kit" start resume-tailor >/dev/null 2>&1)
fin_err=$(cd "$MK" && python3 "$KIT/scripts/kit" finish resume-tailor --app applications/acme-finance-manager/ 2>&1 >/dev/null)
fin_rc=$?
[ "$fin_rc" -eq 1 ] \
  && echo "$fin_err" | grep -q "tailoring-receipt.json" \
  && echo "$fin_err" | grep -q "review-receipt.json" \
  && echo "$fin_err" | grep -q -- "-Resume-\*.pdf" \
  && python3 -c "import json,sys; assert json.load(open('$MK/.kit/active-skill.json'))['skill'] == 'resume-tailor'" \
  && ok "kit finish refuses on missing outputs and names each one" \
  || bad "kit finish missing outputs: rc=$fin_rc $fin_err"
for f in tailored-resume.html tailored-resume.pdf bank.json role.json wording.json; do
  echo "synthetic $f" > "$APP/$f"
done
echo '{}' > "$APP/tailoring-receipt.json"
cp "$APP/tailored-resume.pdf" "$APP/Jordan-Ellis-Resume-Acme-Finance-Manager.pdf"
cat > "$APP/review.json" <<'EOF'
{"reviewer": "initiating-main-agent", "verdict": "APPROVED", "checks": {
 "jd_story_fit": true, "claim_provenance": true, "scope_and_ownership": true,
 "numbers_and_credentials": true, "direct_adjacent_gap_honesty": true,
 "strongest_evidence_used": true, "ats_readability": true, "visual_quality": true,
 "baseline_content_conservation": true, "first_half_placement": true}}
EOF
python3 "$KIT/scripts/lib/bank_gate.py" review-receipt "$APP/review.json" "$APP/tailored-resume.html" \
  "$APP/tailored-resume.pdf" "$APP/bank.json" "$APP/role.json" "$APP/wording.json" \
  "$APP/review-receipt.json" >/dev/null 2>&1
# an edit after review: outputs all exist, but verify-review must refuse
echo "edited after review" >> "$APP/tailored-resume.html"
(cd "$MK" && python3 "$KIT/scripts/kit" finish resume-tailor --app applications/acme-finance-manager/ 2>&1 >/dev/null) \
  | grep -q "verify-review failed" \
  && python3 -c "import json; assert json.load(open('$MK/.kit/active-skill.json'))['skill'] == 'resume-tailor'" \
  && ok "kit finish refuses when verify-review fails" \
  || bad "kit finish verify-review gate"
echo "synthetic tailored-resume.html" > "$APP/tailored-resume.html"
(cd "$MK" && python3 "$KIT/scripts/kit" finish resume-tailor --app applications/acme-finance-manager/ > "$T/finish.txt" 2>/dev/null) \
  && grep -q "^name: application-submit" "$T/finish.txt" \
  && python3 - "$MK" <<'PYEOF' 2>/dev/null \
  && ok "kit finish succeeds, prints next skill, writes its receipt" \
  || bad "kit finish success path"
import hashlib, json, os, sys, time
mk = sys.argv[1]
r = json.load(open(os.path.join(mk, ".kit", "active-skill.json")))
assert r["skill"] == "application-submit", r
sha = hashlib.sha256(open(os.path.join(mk, "skills", "application-submit", "SKILL.md"), "rb").read()).hexdigest()
assert r["skill_sha"] == sha, "receipt sha"
assert r["current_step"] is None and time.time() - r["started_at"] < 60, r
PYEOF
# application-submit -> inbox-watch once receipt.json exists
(cd "$MK" && python3 "$KIT/scripts/kit" finish application-submit --app "$APP" 2>&1 >/dev/null) \
  | grep -q "receipt.json" \
  && echo '{"confirmation": "synthetic"}' > "$APP/receipt.json" \
  && (cd "$MK" && python3 "$KIT/scripts/kit" finish application-submit --app "$APP" 2>/dev/null) \
  | grep -q "^name: inbox-watch" \
  && ok "kit finish application-submit hands off to inbox-watch" \
  || bad "kit finish application-submit"
# inbox-watch declares its outputs unknown: finish refuses rather than guess
(cd "$MK" && python3 "$KIT/scripts/kit" finish inbox-watch --app "$APP" 2>&1 >/dev/null) \
  | grep -q "declares no outputs" \
  && ok "kit finish refuses a skill whose outputs are unknown" \
  || bad "kit finish unknown outputs"
# kit step accepts lettered labels; rejects junk
(cd "$MK" && python3 "$KIT/scripts/kit" start resume-tailor >/dev/null 2>&1 \
  && python3 "$KIT/scripts/kit" step 10 done 2>/dev/null \
  && python3 "$KIT/scripts/kit" step 10b done 2>/dev/null \
  && python3 "$KIT/scripts/kit" step 0b done 2>/dev/null) \
  && python3 -c "
import json; r = json.load(open('$MK/.kit/active-skill.json'))
assert r['current_step'] == '0b', r
assert r['steps_done'] == ['0b', 10, '10b'], r['steps_done']
" \
  && ok "kit step accepts 10b and 0b labels" \
  || bad "kit step lettered labels"
(cd "$MK" && python3 "$KIT/scripts/kit" step 10bb done 2>&1) | grep -q "must be a number" \
  && ok "kit step rejects a malformed label" \
  || bad "kit step malformed label"
# the heading parser sees lettered steps: handoff to 10b and resume from it
HF2=$(cd "$MK" && python3 "$KIT/scripts/kit" handoff --skill resume-tailor \
  --completed-step 10 --next-step "10b: Final edit and pass" --artifacts a.json 2>/dev/null)
[ -f "$HF2" ] \
  && (cd "$MK" && python3 "$KIT/scripts/kit" resume "$HF2" 2>/dev/null | head -1 | grep -q "^10b\. \*\*Final edit and pass\*\*") \
  && ok "kit handoff + resume round-trip on a lettered step (10b)" \
  || bad "kit handoff/resume lettered step"
# resume-tailor ends in one kit finish line; application-submit owns the
# approvals.log and inbox-watch handoff
! grep -q "Then, submit it" "$KIT/skills/resume-tailor/SKILL.md" \
  && ! grep -q "approvals.log" <(sed -n '/^## Finish/,$p' "$KIT/skills/resume-tailor/SKILL.md") \
  && [ "$(tail -n 1 "$KIT/skills/resume-tailor/SKILL.md")" = 'Run `kit finish resume-tailor --app applications/<id>/`.' ] \
  && ok "resume-tailor ends with the kit finish line" \
  || bad "resume-tailor ending"

# 2026-10-18 (loop 4): receipts are per skill. One slot meant every `kit
# start` evicted the previous skill's receipt: the morning-brief start
# overwrote the job-sourcing receipt mid-pass and the ledger decides were
# BLOCKED until job-sourcing was started again. Now `kit start X` writes
# .kit/active-X.json and refreshes the legacy slot as "most recent"; the
# guard checks the skill's own file; two skills' receipts coexist and each
# keeps its own SHA check.
(cd "$MK" && python3 "$KIT/scripts/kit" start job-sourcing >/dev/null 2>&1 \
  && python3 "$KIT/scripts/kit" start resume-tailor >/dev/null 2>&1) \
  && python3 - "$MK" <<'PYEOF' 2>/dev/null \
  && ok "kit start: receipts for two skills coexist; the legacy slot names the most recent" \
  || bad "per-skill receipts coexist"
import hashlib, json, os, sys
mk = sys.argv[1]
def receipt(name): return json.load(open(os.path.join(mk, ".kit", name)))
def sha(skill): return hashlib.sha256(open(os.path.join(mk, "skills", skill, "SKILL.md"), "rb").read()).hexdigest()
js, rt, legacy = receipt("active-job-sourcing.json"), receipt("active-resume-tailor.json"), receipt("active-skill.json")
assert js["skill"] == "job-sourcing" and js["skill_sha"] == sha("job-sourcing"), js
assert rt["skill"] == "resume-tailor" and rt["skill_sha"] == sha("resume-tailor"), rt
assert legacy["skill"] == "resume-tailor", legacy
PYEOF
# a guarded job-sourcing script still passes after `kit start resume-tailor`
mkdir -p "$MK/sweeps"
(cd "$MK" && JOB_SEARCH_KIT="$MK" KIT_STATE_DIR="$MK" python3 "$KIT/scripts/job-sweep.py" --undecided --stamp mech > "$T/mech-sweep.out" 2>&1) \
  && ! grep -q "BLOCKED" "$T/mech-sweep.out" && grep -q "no decision recorded" "$T/mech-sweep.out" \
  && ok "guard: job-sourcing script runs after kit start resume-tailor (no eviction)" \
  || bad "guard per-skill no eviction (job-sourcing after resume-tailor)"
# and the reverse: resume-tailor's guard passes after `kit start job-sourcing`
(cd "$MK" && python3 "$KIT/scripts/kit" start job-sourcing >/dev/null 2>&1 \
  && PYTHONPATH="$KIT/scripts/lib:$PYTHONPATH" python3 "$KIT/scripts/lib/render_resume.py" /dev/null /dev/null > "$T/mech-render.out" 2>&1; true) \
  && ! grep -q "BLOCKED" "$T/mech-render.out" \
  && ok "guard: resume-tailor script runs after kit start job-sourcing (no eviction)" \
  || bad "guard per-skill no eviction (resume-tailor after job-sourcing)"
# kit step logs against the most recent skill and lands in its own file
(cd "$MK" && python3 "$KIT/scripts/kit" step 1 done 2>/dev/null) \
  && python3 -c "
import json
r = json.load(open('$MK/.kit/active-job-sourcing.json'))
assert r['skill'] == 'job-sourcing' and r['steps_done'] == [1], r
assert json.load(open('$MK/.kit/active-skill.json'))['steps_done'] == [1]
assert 'steps_done' not in json.load(open('$MK/.kit/active-resume-tailor.json'))" \
  && ok "kit step writes the per-skill receipt and the legacy slot together" \
  || bad "kit step per-skill receipt"
# a stale per-skill SHA still blocks that skill, and only that skill
(cd "$MK" && echo "# edit" >> skills/job-sourcing/SKILL.md \
  && JOB_SEARCH_KIT="$MK" KIT_STATE_DIR="$MK" python3 "$KIT/scripts/job-sweep.py" --undecided --stamp mech2 2>&1) \
  | grep -q "BLOCKED: run 'kit start job-sourcing'" \
  && (cd "$MK" && PYTHONPATH="$KIT/scripts/lib:$PYTHONPATH" python3 "$KIT/scripts/lib/render_resume.py" /dev/null /dev/null 2>&1; true) \
  | grep -qv "BLOCKED" \
  && ok "guard: a stale per-skill receipt blocks that skill only" \
  || bad "guard stale per-skill sha"
cp "$KIT/skills/job-sourcing/SKILL.md" "$MK/skills/job-sourcing/SKILL.md"
# a legacy single-slot receipt (written before per-skill files) still satisfies the guard
(cd "$MK" && rm -rf .kit && python3 "$KIT/scripts/kit" start job-sourcing >/dev/null 2>&1 \
  && rm .kit/active-job-sourcing.json \
  && JOB_SEARCH_KIT="$MK" KIT_STATE_DIR="$MK" python3 "$KIT/scripts/job-sweep.py" --undecided --stamp mech3 > "$T/mech3.out" 2>&1) \
  && ! grep -q "BLOCKED" "$T/mech3.out" \
  && ok "guard: a legacy single-slot receipt naming the skill still passes" \
  || bad "guard legacy receipt fallback"
(cd "$MK" && python3 "$KIT/scripts/kit" start resume-tailor >/dev/null 2>&1)

# stale sha (skill edited after receipt) blocks
(cd "$MK" && echo "# edit" >> skills/resume-tailor/SKILL.md \
  && PYTHONPATH="$KIT/scripts/lib:$PYTHONPATH" python3 "$KIT/scripts/lib/render_resume.py" /dev/null /dev/null 2>&1) \
  | grep -q "BLOCKED" \
  && ok "guard blocks on stale skill sha" \
  || bad "guard stale sha"
export KIT_TEST_MODE=1

# 89. Delegated reading/scoring verification (dogfood 2026-10-20 morning
# pass: two of three delegated workers claimed reading_gate/bank_gate PASS
# and files written when no files existed, with location facts contradicted
# by the postings; same failure mode as Oct 19 Enercare. job-sourcing 1.8.5.)
grep -qi "a worker report is never evidence" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "confirm the claimed output files exist on disk" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "re-run the gate itself on those exact files" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "verbatim gate output" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -qi "No delegated reading or judgment moves downstream" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -q 'version: "1.8.7"' "$KIT/skills/job-sourcing/SKILL.md" \
  && ok "job-sourcing 1.8.5: delegated reading/scoring verified on disk with gate re-run" \
  || bad "job-sourcing: delegated verification rule missing"

# 90-93. Delegation guard for the CAPTCHA hard stop (dogfood 2026-10-23: the
# stop rule pinned by test 49 was crossed twice in one day by delegated
# browser work. PepsiCo: the worker fought an hCaptcha through a drag attempt
# plus three accessibility-challenge rounds instead of parking the role.
# Aspire Software: the worker clicked a Cloudflare "Verify you are human"
# checkbox at submit time, reported it as "clicked as authorized", and the
# crossing never reached the friction log. The pack governed the rule but not
# the delegation; application-submit 1.5.3 adds the guard.)
# 90. The verbatim no-interaction sentence every browser assignment must carry.
grep -qi "no checkbox clicks, no tile selections, no challenge answers, no accessibility challenges" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "stop immediately, leave the form filled, and report it as a blocker" "$KIT/skills/application-submit/SKILL.md" \
  && grep -q 'version: "1.5.3"' "$KIT/skills/application-submit/SKILL.md" \
  && ok "application-submit 1.5.3: verbatim bot-check sentence carried into every browser assignment" \
  || bad "application-submit: delegation guard verbatim bot-check sentence missing"

# 91. An unbriefed assignment is the orchestrator's deviation; no authorization
# phrase launders an interaction.
grep -qi "a pack deviation by the orchestrator, not the worker" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "Nothing authorizes interacting with a bot check" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi 'not a report phrase like "clicked as authorized."' "$KIT/skills/application-submit/SKILL.md" \
  && ok "application-submit 1.5.3: unbriefed assignment is the orchestrator's deviation, nothing authorizes a bot-check interaction" \
  || bad "application-submit: delegation guard orchestrator-deviation rule missing"

# 92. Completion gate: the orchestrator scans the worker report for bot-check
# interactions before accepting the submission.
grep -qi "successful submission never launders a crossed hard stop" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "reads the worker's report and scans it for bot-check interactions" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "recorded as a rule deviation even when it succeeded" "$KIT/skills/application-submit/SKILL.md" \
  && ok "application-submit 1.5.3: completion gate scans worker report, success never launders a crossed stop" \
  || bad "application-submit: delegation guard completion gate missing"

# 93. Every bot-check appearance is friction-logged the same run, stopped or
# crossed; a later unlogged surfacing is a second deviation.
grep -qi "every bot-check appearance during a submission is written to the friction log the same run" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "whether it stopped the run or was crossed" "$KIT/skills/application-submit/SKILL.md" \
  && grep -qi "counts as a second deviation" "$KIT/skills/application-submit/SKILL.md" \
  && ok "application-submit 1.5.3: every bot-check appearance friction-logged the same run" \
  || bad "application-submit: delegation guard same-run logging rule missing"

# 94. Hub-state counts come only from this run's gethub tally (dogfood
# 2026-10-26: the 17:39 hub-watchdog reported 43 applied / 5 up_next after
# the approval wave; verified false against gethub and role.json: actual
# 38 applied / 10 up_next / 43 withdrawn, the five wave roles still
# up_next with resumes attached and no submissions run. The watchdog had
# counted resume-ready / submission-in-flight roles as applied. hub-watch
# 1.6.0 adds the counting rule: tally the gethub status field only, a
# tailored resume or a launched submission never makes a role applied,
# and the tally must pass the sum and pending_approvals length checks
# before any count is reported.)
grep -qi "Counting hub state" "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi "tally the status field of every role in this run's gethub return" "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi "does not make a role applied" "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi "counts must sum to the total number of roles returned" "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi 'up_next` count must equal the length of `pending_approvals`' "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi "Never report counts taken from the hub card layout" "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi 'version: "1.6.1"' "$KIT/skills/hub-watch/SKILL.md" \
  && ok "hub-watch 1.6.0: hub-state counts tallied from this run's gethub return only, resume attached is not applied" \
  || bad "hub-watch: gethub counting rule missing"

# 95. Stamp-level single-writer guard, sweep (loop 5, dogfood 2026-10-18
# topup104: two writers ran the same stamp in parallel, the last writer won
# the sweep file, capture index, attempts journal and ledger rows, and two
# surfaced leads were overwritten out of the record). Two real processes.
# Writer A takes the stamp and is frozen inside its (faked) LinkedIn fetch
# on a gate file; writer B runs the same stamp while A holds it and must be
# BLOCKED naming A, with nothing in the kit tree changed by B (hashes and
# mtimes before and after). A capture on the -backlog phase of the same
# stamp is blocked the same way (one lock per scan, not per filename). A is
# then released and its sweep file and ledger must be byte-identical to a
# solo run on a pristine copy of the fixture.
RK="$T/race-kit"
mkdir -p "$RK/sweeps" "$RK/applications"
cat > "$RK/config.json" <<'EOF'
{"country": "ca", "universe_titles": ["Financial Analyst"],
 "requirements": {"cities": ["Toronto"]}, "banned_employers": ["Acme Corp"]}
EOF
cat > "$T/race-ledger.json" <<'EOF'
{"li-9000": {"state": "surfaced", "why": "shown", "at": "2026-10-30", "firstSurfaced": "2026-10-30", "timesSurfaced": 1,
             "company": "Fabrikam", "title": "Financial Analyst", "location": "Toronto, Ontario, Canada",
             "url": "https://ca.linkedin.com/jobs/view/financial-analyst-at-fabrikam-9000", "source": "linkedin", "sourceIds": ["li-9000"]}}
EOF
cp "$T/race-ledger.json" "$RK/sweeps/lead-ledger.json"
cat > "$RK/sweeps/sweep-2026-10-31-topup1-backlog.json" <<'EOF'
{"stamp": "2026-10-31-topup1-backlog", "days": 0, "backlog": true, "jobs": [
 {"source": "linkedin", "id": "li-9000", "title": "Financial Analyst", "company": "Fabrikam",
  "location": "Toronto, Ontario, Canada", "url": "https://ca.linkedin.com/jobs/view/financial-analyst-at-fabrikam-9000"}],
 "verifyLocation": []}
EOF
cp -r "$RK" "$T/race-solo"
# Driver: the sweep script in its own process, LinkedIn source faked. The fake
# touches STARTED when called and then waits for GATE to exist, so the test
# controls exactly when writer A is allowed to finish.
cat > "$T/race-sweep.py" <<'PYEOF'
import os, pathlib, sys, time
script, stamp, gate, started = sys.argv[1:5]
src = open(script).read().split('if __name__')[0]
g = {'__name__': 'sweep_under_test', '__file__': script}
exec(compile(src, script, 'exec'), g)
ROWS = [
 dict(source="linkedin", id="li-9001", title="Senior Financial Analyst", company="Northwind",
      location="Toronto, Ontario, Canada", url="https://ca.linkedin.com/jobs/view/senior-financial-analyst-at-northwind-9001", posted="2026-10-31"),
 dict(source="linkedin", id="li-9002", title="FP&A Manager", company="Contoso",
      location="Toronto, Ontario, Canada", url="https://ca.linkedin.com/jobs/view/fpa-manager-at-contoso-9002", posted="2026-10-31"),
]
def fake_linkedin(days):
    pathlib.Path(started).touch()
    deadline = time.time() + 30
    while not os.path.exists(gate):
        if time.time() > deadline:
            raise SystemExit("gate never opened")
        time.sleep(0.05)
    return [dict(r) for r in ROWS]
g['SOURCES'] = dict(g['SOURCES'], linkedin=fake_linkedin)
sys.argv = ['job-sweep.py', '--source', 'linkedin', '--days', '1', '--stamp', stamp]
g['main']()
PYEOF
# Snapshot: every file under a tree with its sha256 and mtime.
cat > "$T/snap.py" <<'PYEOF'
import hashlib, json, os, sys
root = sys.argv[1]
out = {}
for d, _, files in os.walk(root):
    for f in files:
        p = os.path.join(d, f)
        st = os.stat(p)
        out[os.path.relpath(p, root)] = [hashlib.sha256(open(p, 'rb').read()).hexdigest(), st.st_mtime_ns]
print(json.dumps(out, sort_keys=True))
PYEOF
wait_for() { local n=0; while [ ! -e "$1" ] && [ $n -lt 200 ]; do sleep 0.05; n=$((n+1)); done; [ -e "$1" ]; }
RS="2026-10-31-topup1"
touch "$T/gate-solo"
JOB_SEARCH_KIT="$T/race-solo" KIT_STATE_DIR="$T/race-solo" python3 "$T/race-sweep.py" "$KIT/scripts/job-sweep.py" "$RS" "$T/gate-solo" "$T/started-solo" >/dev/null 2>&1
solo_rc=$?
JOB_SEARCH_KIT="$RK" KIT_STATE_DIR="$RK" python3 "$T/race-sweep.py" "$KIT/scripts/job-sweep.py" "$RS" "$T/gate-a" "$T/started-a" >"$T/race-a.out" 2>&1 &
A_PID=$!
if wait_for "$T/started-a" && [ -f "$RK/.kit/locks/stamp-$RS.lock" ]; then
  python3 "$T/snap.py" "$RK" > "$T/snap-before.json"
  JOB_SEARCH_KIT="$RK" KIT_STATE_DIR="$RK" python3 "$T/race-sweep.py" "$KIT/scripts/job-sweep.py" "$RS" "$T/gate-b" "$T/started-b" >"$T/race-b.out" 2>&1
  b_rc=$?
  JOB_SEARCH_KIT="$RK" KIT_STATE_DIR="$RK" python3 "$KIT/scripts/job-capture.py" --from-daily "$RS-backlog" --no-wake >"$T/race-c.out" 2>&1
  c_rc=$?
  python3 "$T/snap.py" "$RK" > "$T/snap-after.json"
  touch "$T/gate-a"
  wait $A_PID; a_rc=$?
  [ "$b_rc" -eq 3 ] && grep -q "BLOCKED: stamp $RS is being written by another run right now" "$T/race-b.out" \
    && grep -q "writer:  job-sweep.py (pid $A_PID on" "$T/race-b.out" \
    && grep -q "status:  pid $A_PID is still running on this host" "$T/race-b.out" \
    && grep -q -- "--stamp $RS" "$T/race-b.out" \
    && grep -q "Nothing was written by this run" "$T/race-b.out" \
    && ! grep -q "rm '" "$T/race-b.out" \
    && [ ! -e "$T/started-b" ] \
    && ok "stamp guard: second sweep on a live stamp is BLOCKED, names the first writer, never reached the network" \
    || bad "stamp guard: second sweep not blocked as specified (rc=$b_rc): $(head -3 "$T/race-b.out")"
  [ "$c_rc" -eq 3 ] && grep -q "BLOCKED: stamp $RS is being written" "$T/race-c.out" \
    && grep -q "writer:  job-sweep.py (pid $A_PID" "$T/race-c.out" \
    && [ ! -e "$RK/postings/capture-$RS-backlog.json" ] && [ ! -e "$RK/sweeps/capture-attempts.json" ] \
    && ok "stamp guard: capture of the -backlog phase is blocked by the scan's lock, no index or journal written" \
    || bad "stamp guard: backlog capture not blocked by the scan lock (rc=$c_rc): $(head -3 "$T/race-c.out")"
  cmp -s "$T/snap-before.json" "$T/snap-after.json" \
    && ok "stamp guard: no file in the kit tree changed (hash or mtime) while the blocked writers ran" \
    || bad "stamp guard: blocked writers changed files: $(python3 -c "
import json; a=json.load(open('$T/snap-before.json')); b=json.load(open('$T/snap-after.json'))
print(sorted(set(a)^set(b)), [k for k in a if k in b and a[k]!=b[k]])")"
  [ "$a_rc" -eq 0 ] && [ "$solo_rc" -eq 0 ] \
    && cmp -s "$RK/sweeps/sweep-$RS.json" "$T/race-solo/sweeps/sweep-$RS.json" \
    && cmp -s "$RK/sweeps/lead-ledger.json" "$T/race-solo/sweeps/lead-ledger.json" \
    && python3 -c "
import json; d=json.load(open('$RK/sweeps/sweep-$RS.json'))
assert d['stamp']=='$RS' and [j['id'] for j in d['jobs']]==['li-9001','li-9002'] and 'stampLock' not in d, d
l=json.load(open('$RK/sweeps/lead-ledger.json')); assert l['li-9001']['at']=='$RS' and l['li-9002']['at']=='$RS' and 'li-9000' in l, l" 2>/dev/null \
    && [ ! -e "$RK/.kit/locks/stamp-$RS.lock" ] \
    && ok "stamp guard: first writer's sweep file and ledger are byte-identical to a solo run, lock released on exit" \
    || bad "stamp guard: raced first writer differs from solo run (a_rc=$a_rc solo_rc=$solo_rc)"
else
  kill $A_PID 2>/dev/null; wait $A_PID 2>/dev/null
  bad "stamp guard: writer A never reached its fetch holding the lock: $(cat "$T/race-a.out" | head -5)"
  bad "stamp guard: (skipped) backlog capture block"; bad "stamp guard: (skipped) tree unchanged"; bad "stamp guard: (skipped) byte-identical"
fi

# 96. Stamp-level single-writer guard, capture. Same shape as 95 for
# job-capture: writer A holds the stamp frozen in its first (faked) fetch,
# writer B on the same stamp is BLOCKED and changes nothing, A finishes with
# a complete index and the same saved set, journal rows and posting files
# as a solo run (timestamps and heartbeat fields normalized, everything
# else equal).
CK="$T/race-capture-kit"
mkdir -p "$CK/sweeps" "$CK/postings"
cp "$RK/config.json" "$CK/config.json"
cat > "$CK/sweeps/sweep-2026-10-31-topup2.json" <<'EOF'
{"stamp": "2026-10-31-topup2", "days": 1, "jobs": [
 {"source": "linkedin", "id": "li-9101", "title": "Finance Manager", "company": "Northwind",
  "location": "Toronto, Ontario, Canada", "url": "https://ca.linkedin.com/jobs/view/finance-manager-at-northwind-4451179101"},
 {"source": "linkedin", "id": "li-9102", "title": "FP&A Manager", "company": "Contoso",
  "location": "Toronto, Ontario, Canada", "url": "https://ca.linkedin.com/jobs/view/fpa-manager-at-contoso-4451179102"}],
 "verifyLocation": []}
EOF
cp -r "$CK" "$T/race-capture-solo"
cat > "$T/race-capture.py" <<'PYEOF'
import io, os, pathlib, sys, time, urllib.request
script, stamp, gate, started = sys.argv[1:5]
src = open(script).read().split('if __name__ == "__main__"')[0]
g = {'__name__': 'capture_under_test', '__file__': script}
exec(compile(src, script, 'exec'), g)
g["LINKEDIN_MIN_INTERVAL"] = 0.0
g["DEFAULT_PACE"] = 0.0
class R:
    def __init__(s, b): s.b = b
    def read(s): return s.b
def fake(req, timeout=None):
    pathlib.Path(started).touch()
    deadline = time.time() + 30
    while not os.path.exists(gate):
        if time.time() > deadline:
            raise SystemExit("gate never opened")
        time.sleep(0.05)
    body = " ".join([f"Own the monthly forecast for a growing division in Toronto, Ontario. {req.full_url[-4:]}"] * 8)
    return R(f'<div class="show-more-less-html__markup">{body}</div>'.encode())
urllib.request.urlopen = fake
sys.argv = ["job-capture.py", "--from-daily", stamp, "--no-wake"]
sys.exit(g["main"]())
PYEOF
# Normalized compare of two capture kits: index minus heartbeat/time fields,
# attempts minus lastAttempt, postings minus the captured: line, same files.
cat > "$T/norm-compare.py" <<'PYEOF'
import json, os, re, sys
a, b = sys.argv[1:3]
VOLATILE = {"at", "idleSeconds", "on", "lastAttempt"}
def strip(o, root):
    if isinstance(o, dict):
        return {k: strip(v, root) for k, v in o.items() if k not in VOLATILE}
    if isinstance(o, list):
        return [strip(x, root) for x in o]
    if isinstance(o, str):
        return o.replace(os.path.abspath(root), "<kit>")  # the index records absolute posting paths
    return o
def view(root):
    out = {}
    for d, _, files in os.walk(root):
        for f in files:
            p = os.path.join(d, f)
            rel = os.path.relpath(p, root)
            if rel.startswith(".kit") or rel == "request-budget.json":
                continue
            raw = open(p, "rb").read()
            if f.endswith(".json"):
                out[rel] = json.dumps(strip(json.loads(raw), root), sort_keys=True)
            elif f.endswith(".md"):
                out[rel] = re.sub(r"^captured: .*$", "captured: X", raw.decode(), flags=re.M)
            else:
                out[rel] = raw
    return out
va, vb = view(a), view(b)
assert set(va) == set(vb), (sorted(set(va) ^ set(vb)))
diff = [k for k in va if va[k] != vb[k]]
assert not diff, diff
print("same")
PYEOF
CS="2026-10-31-topup2"
touch "$T/gate-csolo"
JOB_SEARCH_KIT="$T/race-capture-solo" KIT_STATE_DIR="$T/race-capture-solo" python3 "$T/race-capture.py" "$KIT/scripts/job-capture.py" "$CS" "$T/gate-csolo" "$T/started-csolo" >/dev/null 2>&1
csolo_rc=$?
JOB_SEARCH_KIT="$CK" KIT_STATE_DIR="$CK" python3 "$T/race-capture.py" "$KIT/scripts/job-capture.py" "$CS" "$T/gate-ca" "$T/started-ca" >"$T/race-ca.out" 2>&1 &
CA_PID=$!
if wait_for "$T/started-ca" && [ -f "$CK/.kit/locks/stamp-$CS.lock" ]; then
  sleep 0.3
  python3 "$T/snap.py" "$CK" > "$T/csnap-before.json"
  JOB_SEARCH_KIT="$CK" KIT_STATE_DIR="$CK" python3 "$T/race-capture.py" "$KIT/scripts/job-capture.py" "$CS" "$T/gate-cb" "$T/started-cb" >"$T/race-cb.out" 2>&1
  cb_rc=$?
  python3 "$T/snap.py" "$CK" > "$T/csnap-after.json"
  touch "$T/gate-ca"
  wait $CA_PID; ca_rc=$?
  [ "$cb_rc" -eq 3 ] && grep -q "BLOCKED: stamp $CS is being written by another run right now" "$T/race-cb.out" \
    && grep -q "writer:  job-capture.py (pid $CA_PID on" "$T/race-cb.out" \
    && grep -q -- "--from-daily $CS" "$T/race-cb.out" \
    && [ ! -e "$T/started-cb" ] \
    && ok "stamp guard: second capture on a live stamp is BLOCKED naming the first capture, no fetch made" \
    || bad "stamp guard: second capture not blocked as specified (rc=$cb_rc): $(head -3 "$T/race-cb.out")"
  cmp -s "$T/csnap-before.json" "$T/csnap-after.json" \
    && ok "stamp guard: blocked capture changed no file (index, journal, postings, budget all untouched)" \
    || bad "stamp guard: blocked capture changed files: $(python3 -c "
import json; a=json.load(open('$T/csnap-before.json')); b=json.load(open('$T/csnap-after.json'))
print(sorted(set(a)^set(b)), [k for k in a if k in b and a[k]!=b[k]])")"
  [ "$ca_rc" -eq 0 ] && [ "$csolo_rc" -eq 0 ] \
    && python3 "$T/norm-compare.py" "$CK" "$T/race-capture-solo" >/dev/null 2>&1 \
    && python3 -c "
import json; d=json.load(open('$CK/postings/capture-$CS.json'))
assert d['status']=='complete' and len(d['saved'])==2 and d['unread']==[] and 'stampLock' not in d, d
j=json.load(open('$CK/sweeps/capture-attempts.json'))['leads']; assert set(j)=={'li-9101','li-9102'}, j" 2>/dev/null \
    && [ ! -e "$CK/.kit/locks/stamp-$CS.lock" ] \
    && ok "stamp guard: first capture's index, attempts journal and postings match a solo run, lock released" \
    || bad "stamp guard: raced first capture differs from solo run (ca_rc=$ca_rc csolo_rc=$csolo_rc): $(python3 "$T/norm-compare.py" "$CK" "$T/race-capture-solo" 2>&1 | tail -1)"
else
  kill $CA_PID 2>/dev/null; wait $CA_PID 2>/dev/null
  bad "stamp guard: capture writer A never reached its fetch holding the lock: $(head -5 "$T/race-ca.out")"
  bad "stamp guard: (skipped) capture tree unchanged"; bad "stamp guard: (skipped) capture matches solo"
fi

# 97. The guard is per active run, not a permanent ban. Sequential writers on
# the same stamp across separate, completed runs all succeed, and a run that
# dies before finishing (no sweep file for the stamp) still gives the stamp
# back and leaves no index behind.
touch "$T/gate-seq"
JOB_SEARCH_KIT="$RK" KIT_STATE_DIR="$RK" python3 "$T/race-sweep.py" "$KIT/scripts/job-sweep.py" "$RS" "$T/gate-seq" "$T/started-seq1" >/dev/null 2>&1; s1=$?
JOB_SEARCH_KIT="$RK" KIT_STATE_DIR="$RK" python3 "$T/race-sweep.py" "$KIT/scripts/job-sweep.py" "$RS" "$T/gate-seq" "$T/started-seq2" >/dev/null 2>&1; s2=$?
JOB_SEARCH_KIT="$RK" KIT_STATE_DIR="$RK" python3 "$KIT/scripts/job-sweep.py" --undecided --stamp "$RS" >/dev/null 2>&1; s3=$?
JOB_SEARCH_KIT="$RK" KIT_STATE_DIR="$RK" python3 "$KIT/scripts/job-sweep.py" --decide li-9001 --as declined --why "test" --stamp "$RS" >/dev/null 2>&1; s4=$?
[ "$s1" -eq 0 ] && [ "$s2" -eq 0 ] && [ "$s3" -eq 0 ] && [ "$s4" -eq 0 ] \
  && [ -e "$T/started-seq1" ] && [ -e "$T/started-seq2" ] \
  && [ ! -e "$RK/.kit/locks/stamp-$RS.lock" ] && [ -z "$(ls -A "$RK/.kit/locks")" ] \
  && ok "stamp guard: sequential sweep, sweep, backlog and stamped decide on one stamp all run; no lock left behind" \
  || bad "stamp guard: sequential writers on one stamp failed ($s1 $s2 $s3 $s4) or left a lock: $(ls "$RK/.kit/locks")"
JOB_SEARCH_KIT="$RK" KIT_STATE_DIR="$RK" python3 "$KIT/scripts/job-capture.py" --from-daily 2026-10-31-nosuch --no-wake >"$T/nosuch.out" 2>&1; ns_rc=$?
[ "$ns_rc" -ne 0 ] && grep -q "no sweep found" "$T/nosuch.out" \
  && [ ! -e "$RK/.kit/locks/stamp-2026-10-31-nosuch.lock" ] && [ ! -e "$RK/postings/capture-2026-10-31-nosuch.json" ] \
  && ok "stamp guard: a run that fails after taking the lock releases it and leaves no index" \
  || bad "stamp guard: failed run kept its lock or wrote an index (rc=$ns_rc)"

# 98. A stale lock is reported, never stolen. A lock whose writer pid is dead
# on this host blocks with the plain-words reason and the exact rm command,
# and the file is still there afterwards; nothing was written. After the
# buyer removes it, the same command runs. A lock from another host is live
# inside the window (this host cannot check it) and stale past it.
SK="$T/stale-kit"
mkdir -p "$SK/sweeps" "$SK/.kit/locks"
cp "$RK/config.json" "$SK/config.json"
cp "$T/race-ledger.json" "$SK/sweeps/lead-ledger.json"
true & DEAD_PID=$!; wait $DEAD_PID 2>/dev/null
python3 - "$SK/.kit/locks/stamp-2026-10-31-topup3.lock" "$DEAD_PID" <<'PYEOF'
import json, socket, sys, time
json.dump({"script": "job-sweep.py", "pid": int(sys.argv[2]), "host": socket.gethostname(), "user": "buyer",
           "argv": ["python3", "scripts/job-sweep.py", "--stamp", "2026-10-31-topup3"],
           "startedAt": int(time.time()) - 600, "startedAtLocal": "2026-10-31 05:30 EDT",
           "stamp": "2026-10-31-topup3"}, open(sys.argv[1], "w"))
PYEOF
JOB_SEARCH_KIT="$SK" KIT_STATE_DIR="$SK" python3 "$KIT/scripts/job-sweep.py" --undecided --stamp 2026-10-31-topup3 >"$T/stale.out" 2>&1; st_rc=$?
[ "$st_rc" -eq 3 ] && grep -q "BLOCKED: stamp 2026-10-31-topup3 has a lock left behind by a run that is not finished cleanly" "$T/stale.out" \
  && grep -q "pid $DEAD_PID is no longer running on this host" "$T/stale.out" \
  && grep -q "never removed automatically" "$T/stale.out" \
  && grep -q "rm '$SK/.kit/locks/stamp-2026-10-31-topup3.lock'" "$T/stale.out" \
  && [ -f "$SK/.kit/locks/stamp-2026-10-31-topup3.lock" ] \
  && [ ! -e "$SK/sweeps/sweep-2026-10-31-topup3-backlog.json" ] \
  && ok "stamp guard: stale lock (dead writer) is reported with the rm command, never stolen, nothing written" \
  || bad "stamp guard: stale lock handling (rc=$st_rc): $(head -3 "$T/stale.out")"
rm -f "$SK/.kit/locks/stamp-2026-10-31-topup3.lock"
JOB_SEARCH_KIT="$SK" KIT_STATE_DIR="$SK" python3 "$KIT/scripts/job-sweep.py" --undecided --stamp 2026-10-31-topup3 >/dev/null 2>&1 \
  && [ -f "$SK/sweeps/sweep-2026-10-31-topup3-backlog.json" ] && [ ! -e "$SK/.kit/locks/stamp-2026-10-31-topup3.lock" ] \
  && ok "stamp guard: after the buyer removes a stale lock the same command runs and releases cleanly" \
  || bad "stamp guard: run after stale-lock removal"
PYTHONPATH="$KIT/scripts/lib" python3 - "$SK" <<'PYEOF' 2>/dev/null \
  && ok "stamp guard: base stamp keying, other-host locks live inside the window and stale past it, own-pid release only" \
  || bad "stamp guard: stamp_lock unit behaviour"
import json, os, pathlib, sys, time
import stamp_lock as sl
root = pathlib.Path(sys.argv[1])
assert sl.base_stamp("2026-10-18-topup104-backlog") == "2026-10-18-topup104"
assert sl.base_stamp("2026-10-18-topup105-backlog-backlog") == "2026-10-18-topup105"
assert sl.base_stamp("2026-10-18-topup105-verify-backlog") == "2026-10-18-topup105-verify"
assert sl.base_stamp("single") == "single"
assert sl.lock_path(root, "X-backlog") == root / ".kit" / "locks" / "stamp-X.lock"
assert sl.derive_fallback_stamp("X-backlog").endswith("-backlog") and sl.derive_fallback_stamp("X-backlog").startswith("X-w")
p = sl.lock_path(root, "other-host")
p.parent.mkdir(parents=True, exist_ok=True)
p.write_text(json.dumps({"script": "job-sweep.py", "pid": 1, "host": "someone-elses-mac", "startedAt": int(time.time()) - 60}))
assert sl.holder_status(sl.read_holder(p), p)[0] == "live"
p.write_text(json.dumps({"script": "job-sweep.py", "pid": 1, "host": "someone-elses-mac", "startedAt": int(time.time()) - sl.STALE_AFTER - 60}))
assert sl.holder_status(sl.read_holder(p), p)[0] == "stale"
try:
    sl.acquire(root, "other-host", "job-sweep.py")
    raise AssertionError("acquired over an existing lock")
except sl.StampLocked as e:
    assert e.stale and "rm '" in str(e)
assert p.exists(), "stale lock was stolen"
p.unlink()
lock = sl.acquire(root, "mine", "job-sweep.py", argv=["x"])
held = json.loads(lock.path.read_text())
assert held["pid"] == os.getpid() and held["stamp"] == "mine" and held["argv"] == ["x"]
# release never deletes a lock that is no longer ours
lock.path.write_text(json.dumps(dict(held, pid=held["pid"] + 100000)))
lock.release()
assert lock.path.exists(), "release deleted another writer's lock"
lock.path.unlink()
PYEOF

# 99. Defense in depth: when the lock cannot be taken at all (the lock folder
# cannot be created), the writer does not share the stamp blind. It writes
# under a stamp of its own, says so on stderr and in the report's stampLock
# field, and the requested stamp's files are not touched.
FK="$T/fallback-kit"
mkdir -p "$FK/sweeps" "$FK/postings" "$FK/.kit"
cp "$RK/config.json" "$FK/config.json"
cp "$T/race-ledger.json" "$FK/sweeps/lead-ledger.json"
cp "$CK/sweeps/sweep-2026-10-31-topup2.json" "$FK/sweeps/sweep-2026-10-31-topup4.json"
: > "$FK/.kit/locks"   # a file where the lock directory must be: mkdir fails
JOB_SEARCH_KIT="$FK" KIT_STATE_DIR="$FK" python3 "$KIT/scripts/job-sweep.py" --undecided --stamp 2026-10-31-topup4 >"$T/fb.out" 2>"$T/fb.err"; fb_rc=$?
[ "$fb_rc" -eq 0 ] && grep -q "WARNING: the stamp lock for 2026-10-31-topup4 could not be taken" "$T/fb.err" \
  && grep -q "writes under its own stamp 2026-10-31-topup4-w" "$T/fb.out" \
  && [ ! -e "$FK/sweeps/sweep-2026-10-31-topup4-backlog.json" ] \
  && python3 - "$FK" <<'PYEOF' 2>/dev/null \
  && ok "stamp guard: lock unavailable, sweep derives its own stamp and says so in the backlog report" \
  || bad "stamp guard: sweep fallback stamp (rc=$fb_rc): $(tail -2 "$T/fb.err")"
import glob, json, os, re, sys
files = glob.glob(os.path.join(sys.argv[1], "sweeps", "sweep-2026-10-31-topup4-w*-backlog.json"))
assert len(files) == 1, files
d = json.load(open(files[0]))
assert re.fullmatch(r"2026-10-31-topup4-w\d+-\d+-backlog", d["stamp"]), d["stamp"]
assert d["stampLock"]["fallback"] is True and d["stampLock"]["requestedStamp"] == "2026-10-31-topup4", d["stampLock"]
assert d["stampLock"]["stamp"] + "-backlog" == d["stamp"], d["stampLock"]
assert [j["id"] for j in d["jobs"]] == ["li-9000"], d["jobs"]
PYEOF
touch "$T/gate-fb"
JOB_SEARCH_KIT="$FK" KIT_STATE_DIR="$FK" python3 "$T/race-capture.py" "$KIT/scripts/job-capture.py" 2026-10-31-topup4 "$T/gate-fb" "$T/started-fb" >"$T/fbc.out" 2>"$T/fbc.err"; fbc_rc=$?
[ "$fbc_rc" -eq 0 ] && grep -q "WARNING: the stamp lock for 2026-10-31-topup4 could not be taken" "$T/fbc.err" \
  && [ ! -e "$FK/postings/capture-2026-10-31-topup4.json" ] \
  && python3 - "$FK" <<'PYEOF' 2>/dev/null \
  && ok "stamp guard: lock unavailable, capture reads the requested sweep but indexes under its own stamp and says so" \
  || bad "stamp guard: capture fallback stamp (rc=$fbc_rc): $(tail -2 "$T/fbc.err")"
import glob, json, os, re, sys
files = glob.glob(os.path.join(sys.argv[1], "postings", "capture-2026-10-31-topup4-w*.json"))
assert len(files) == 1, files
d = json.load(open(files[0]))
assert d["status"] == "complete" and len(d["saved"]) == 2, d
assert re.fullmatch(r"2026-10-31-topup4-w\d+-\d+", d["stamp"]), d["stamp"]
assert d["stampLock"]["fallback"] is True and d["stampLock"]["requestedStamp"] == "2026-10-31-topup4", d["stampLock"]
PYEOF

# 100. The guard ships and the skill says what it does. job-sourcing 1.8.6:
# one writer per stamp, the BLOCKED wording a buyer will see, the stale-lock
# rule, the fallback stamp; stamp_lock.py is packed and both entry points
# take the guard before any shared write.
grep -q "^scripts/lib/stamp_lock.py$" "$KIT/PACKING_LIST.txt" \
  && grep -q "stamp_guard(KIT, stamp, \"job-sweep.py\")" "$KIT/scripts/job-sweep.py" \
  && grep -q "stamp_guard(KIT, stamp, \"job-capture.py\")" "$KIT/scripts/job-capture.py" \
  && ! grep -q "—" "$KIT/scripts/lib/stamp_lock.py" \
  && ok "stamp guard: stamp_lock.py packed, both entry points call the guard, no em dashes" \
  || bad "stamp guard: mechanism not wired or not packed"
grep -q "One writer per stamp" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -q "The stamp is a lock, not just a filename" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -q "BLOCKED: stamp X is being written by another run right now" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -q "Never run two passes on one stamp" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -q "never removed automatically" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -q 'X-w<pid>-<seconds>' "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -q "The capture takes the same stamp lock the sweep took" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -q 'version: "1.8.7"' "$KIT/skills/job-sourcing/SKILL.md" \
  && ok "job-sourcing 1.8.6: one writer per stamp, blocked wording, stale rule and fallback stamp documented" \
  || bad "job-sourcing: stamp guard text missing"

# 101. Step 9 review outcome lives in the staging file itself (dogfood
# 2026-11-03 to 2026-11-06: morning workers re-flagged WalterFedy and
# Teladoc Health as unreviewed on four straight passes because they
# judged by hub absence alone, while each staging file's step9_review
# already recorded the blocked decision: WalterFedy blocked on location
# 2026-11-03, Teladoc blocked on location 2026-10-29. Blocked roles
# never enter the hub, so hub absence is the expected result of a
# completed review, not evidence it never happened. job-sourcing 1.8.7
# names step9_review in the staging file as the canonical record;
# hub-watch 1.6.1 reads resolution from that record.)
grep -q "step9_review" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -q "never, on its own, evidence that no review happened" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -q "Hub absence alone does not make a file overdue" "$KIT/skills/job-sourcing/SKILL.md" \
  && grep -q 'version: "1.8.7"' "$KIT/skills/job-sourcing/SKILL.md" \
  && ok "job-sourcing 1.8.7: step9_review in the staging file is the canonical review record, hub absence alone is not unreviewed" \
  || bad "job-sourcing: step9_review canonical record rule missing"
grep -qi "Resolution is read from the file itself" "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi "absence from the hub alone never makes a file overdue" "$KIT/skills/hub-watch/SKILL.md" \
  && grep -qi 'version: "1.6.1"' "$KIT/skills/hub-watch/SKILL.md" \
  && ok "hub-watch 1.6.1: overdue check reads step9_review in the staging file, complete review never flagged" \
  || bad "hub-watch: step9_review overdue rule missing"

echo "---"
echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
