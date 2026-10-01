#!/bin/bash
# test-resume-finisher.sh — self-test of the resume-finisher skill's mechanical core.
# Simulates the finisher loop with synthetic data: no network, no credentials.
# Run from the kit root:  bash scripts/test-resume-finisher.sh
# Exit 0 = the finisher's checks behave. Any failure prints what broke.
set -u
KIT="$(cd "$(dirname "$0")/.." && pwd)"
FIN="$KIT/scripts/lib/finisher.py"
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
pass=0; fail=0
ok()   { pass=$((pass+1)); echo "PASS: $1"; }
bad()  { fail=$((fail+1)); echo "FAIL: $1"; }

# Fixture: a tailored resume with three known gaps.
# (a) E5/L5 is the strongest proof for the top JD priority, buried at the bottom.
# (b) E6 is unused and beats weak line L4 ("Helped with vendor reporting...").
# (c) The agent knows the buyer presented to the board twice; it is not in the bank.
cat > "$T/bank.json" <<'EOF'
{"proofs": [
  {"proof_id": "E1", "text": "Built monthly close checklist used by a 6-person accounting team.", "tags": ["story:s1", "facet:mechanism"]},
  {"proof_id": "E2", "text": "Reduced reconciliation errors by 30% in one quarter.", "tags": ["story:s1", "facet:outcome"]},
  {"proof_id": "E3", "text": "Presented quarterly results to the CFO and finance leadership.", "tags": ["story:s2", "facet:mechanism"]},
  {"proof_id": "E4", "text": "Led the migration from spreadsheets to NetSuite for AP.", "tags": ["story:s3", "facet:mechanism"]},
  {"proof_id": "E5", "text": "Cut month-end close from 12 days to 4 days, saving $300K a year in overtime and audit fees.", "tags": ["story:s1", "facet:outcome"]},
  {"proof_id": "E6", "text": "Built a vendor scorecard tracking $8M in annual spend across 40 suppliers.", "tags": ["story:s4", "facet:outcome"]}
]}
EOF
cat > "$T/resume.json" <<'EOF'
{"lines": [
  {"line_id": "L1", "section": "selected_impact", "role": "Acme", "text": "Finance manager who presents to senior leadership.", "proof_ids": ["E3"]},
  {"line_id": "L2", "section": "experience", "role": "Acme", "text": "Ran the monthly close checklist for a 6-person accounting team.", "proof_ids": ["E1"]},
  {"line_id": "L3", "section": "experience", "role": "Acme", "text": "Cut reconciliation errors by 30% in a single quarter.", "proof_ids": ["E2"]},
  {"line_id": "L4", "section": "experience", "role": "Acme", "text": "Helped with vendor reporting and month-end tasks.", "proof_ids": []},
  {"line_id": "L5", "section": "experience", "role": "Acme", "text": "Took month-end close from 12 days down to 4.", "proof_ids": ["E5"]}
]}
EOF
cat > "$T/jd.json" <<'EOF'
{"priorities": [{"rank": 1, "passage": "Own our month-end close; we need it down from 10 days to 5.", "proof_ids": ["E5", "E1"]}]}
EOF

# 1. Sweep flags the unused proof and the incomplete story card.
SWEEP="$(python3 "$FIN" sweep "$T/bank.json" "$T/resume.json")"
echo "$SWEEP" | grep -q '"E6"' \
  && ok "sweep: unused proof E6 flagged" \
  || bad "sweep: E6 not flagged as unused"
echo "$SWEEP" | python3 -c "
import json,sys
d = json.load(sys.stdin)
s1 = [c for c in d['incomplete_cards'] if c['story'] == 's1'][0]
assert s1['missing'] == ['context'], s1
print('card ok')" >/dev/null 2>&1 \
  && ok "sweep: story s1 incomplete (missing context)" \
  || bad "sweep: s1 card status wrong"

# 2. Placement flags the buried strong proof for the top priority.
PLACE="$(python3 "$FIN" placement "$T/jd.json" "$T/resume.json")"
echo "$PLACE" | grep -q '"proof_id": "E5"' \
  && ok "placement: E5/L5 flagged as buried for priority 1" \
  || bad "placement: buried E5 not flagged"

# 3. The agent's edit: move L5 to the top of experience, fold E6 into L4.
cat > "$T/resume2.json" <<'EOF'
{"lines": [
  {"line_id": "L1", "section": "selected_impact", "role": "Acme", "text": "Finance manager who presents to senior leadership.", "proof_ids": ["E3"]},
  {"line_id": "L5", "section": "experience", "role": "Acme", "text": "Took month-end close from 12 days down to 4.", "proof_ids": ["E5"]},
  {"line_id": "L2", "section": "experience", "role": "Acme", "text": "Ran the monthly close checklist for a 6-person accounting team.", "proof_ids": ["E1"]},
  {"line_id": "L3", "section": "experience", "role": "Acme", "text": "Cut reconciliation errors by 30% in a single quarter.", "proof_ids": ["E2"]},
  {"line_id": "L4", "section": "experience", "role": "Acme", "text": "Ran a vendor scorecard covering $8M in annual spend across 40 suppliers.", "proof_ids": ["E6"]}
]}
EOF
python3 "$FIN" verify "$T/bank.json" "$T/resume2.json" --current-role Acme >/dev/null 2>&1 \
  && ok "verify: edited resume passes (numbers trace, caps hold)" \
  || bad "verify: edited resume should pass"
PLACE2="$(python3 "$FIN" placement "$T/jd.json" "$T/resume2.json")"
echo "$PLACE2" | grep -q '"buried": \[\]' \
  && ok "placement: nothing buried after the move" \
  || bad "placement: still reports buried after the move"

# 4. Invention check: a number with no proof behind it must fail.
cat > "$T/resume3.json" <<'EOF'
{"lines": [
  {"line_id": "L4", "section": "experience", "role": "Acme", "text": "Ran a vendor scorecard covering $8M in spend, saving $500K.", "proof_ids": ["E6"]}
]}
EOF
python3 "$FIN" verify "$T/bank.json" "$T/resume3.json" --current-role Acme >/dev/null 2>&1 \
  && bad "verify: invented \$500K was not caught" \
  || ok "verify: invented number fails loudly"

# 5. Person-context gap (c) goes to the ledger as a question, never the page.
python3 "$FIN" ledger-add "$T/gaps.md" \
  --affects "priority 1 (month-end close) — line L5" \
  --question "Did you present the close-time results to the board, or only to the CFO?" \
  --impact 5 --choices "Board twice|CFO only|Neither yet" >/dev/null 2>&1 \
  && ok "ledger: gap G1 recorded" \
  || bad "ledger: gap add failed"
grep -q "G1 \[open\]" "$T/gaps.md" \
  && ok "ledger: G1 open in gaps.md" \
  || bad "ledger: G1 missing from gaps.md"
grep -q "board" "$T/resume2.json" \
  && bad "ledger: board claim leaked onto the page" \
  || ok "ledger: unverified fact kept off the page"

# 6. Brief questions: at most 2, multiple-choice form.
python3 "$FIN" ledger-add "$T/gaps.md" \
  --affects "line L4 (vendor scorecard)" \
  --question "Is the \$8M scorecard still running today?" \
  --impact 3 --choices "Still running|Wound down|Not sure" >/dev/null 2>&1
BQ="$(python3 "$FIN" brief-questions "$T/gaps.md")"
[ "$(echo "$BQ" | grep -c '^GAP')" -eq 2 ] \
  && ok "brief: at most 2 questions emitted" \
  || bad "brief: wrong question count"
echo "$BQ" | grep -q "A)" \
  && ok "brief: questions in multiple-choice form" \
  || bad "brief: not multiple-choice"

# 7. Ledger cap: the 11th outstanding gap is refused.
i=3
while [ $i -le 10 ]; do
  python3 "$FIN" ledger-add "$T/gaps.md" --affects "x" --question "filler $i?" --impact 1 >/dev/null 2>&1
  i=$((i+1))
done
python3 "$FIN" ledger-add "$T/gaps.md" --affects "x" --question "one too many?" --impact 1 >/dev/null 2>&1 \
  && bad "ledger: 11th gap accepted past the cap" \
  || ok "ledger: cap at 10 enforced"

# 8. Answering a gap marks it answered with the new proof id.
python3 "$FIN" ledger-answer "$T/gaps.md" G1 --proof-id E7 >/dev/null 2>&1 \
  && grep -q "G1 \[answered\]" "$T/gaps.md" \
  && ok "ledger: G1 answered by E7" \
  || bad "ledger: answer not recorded"

echo "---"
echo "PASS: $pass  FAIL: $fail"
[ "$fail" -eq 0 ]
