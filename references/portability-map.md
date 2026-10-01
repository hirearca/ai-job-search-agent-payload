# Portability Map

How the production career pipeline maps to this kit. The production system ran
on the builder's Mac; this kit runs in the buyer's Muse environment. Same
contracts, same gates, different transport.

## Shipped verbatim (pure logic, no secrets, no machine paths)

- `scripts/lib/bank_gate.py` - the evidence-bank and wording gates: schema,
  score range, verdict set, exact-once term coverage, proof binding, numeric
  fidelity, headline rules, 40-word growth cap. Ported from
  `build_controller.validate_bank`, `luna_port._edit_defects`,
  `luna_port._cap_word_growth`, `build_controller.assemble_package`.
- `scripts/lib/title_domain.py` - deterministic title pre-filter: in / out /
  review, plus the level check. Verbatim from production. The strategy skill
  writes the buyer's own title policy during setup; until then the filter is
  permissive (nothing excluded by domain, level check only), so a missing
  policy can never silently apply finance defaults to a non-finance buyer.
- `scripts/lib/request_budget.py` - persistent request pacing and quota journal:
  reserve-before-call, rolling windows, cooldowns, per-run caps. A malformed
  journal is a hard stop. From `source_request_budget.py`; only the default
  state path moved into the kit folder.
- `scripts/lib/dedupe.js`, `scripts/lib/request-pacer.js` - buyer-side helpers.
- `scripts/job-sweep.py` - the daily sweep itself: LinkedIn's unauthenticated
  guest job-search endpoint plus Adzuna, title pre-filter, buyer-country
  location gate, the lead ledger (suppression by recorded decision, not by
  exposure), and the dated sweep report. Ported from production `job-sweep.py`;
  only the environment bindings changed: kit paths, Adzuna key and search
  vocabulary from the buyer's `config.json`, personal bans and geography
  generalized to buyer config. The dormant adapters (boards, remotive,
  arbeitnow, jobbank, wwr, himalayas, jobicy) ship as-is and stay dormant.
- `scripts/job-capture.py` - full-JD capture for sweep survivors: one file per
  requisition, standing blocks, the deciding-sentences scan, the capture index.
  Ported from production `job-capture.py`; the Mac-only notifier wake is a
  no-op (the buyer's agent reads the index itself).

## Shipped as agent-following prompts (transport replaced)

Production called a local model over a Mac-only binary for exactly two
operations: `evidence_bank_judgment` and `resume_wording`. The prompts are
unchanged; the judge is now the buyer's agent:

- `references/bank-judgment-prompt.md` - fill the blocks, judge, then
  `bank_gate.py validate-bank`. A failed gate is repaired and re-validated.
- `references/resume-wording-prompt.md` - fill the blocks, write, then
  `bank_gate.py validate-wording`. One numeric repair pass, then drop failures.

## Adapted for the buyer contract

- `references/pipeline-contract.json` - the state machine. Production stopped
  at `ready` and treated `applied` as historical; the buyer kit extends the
  route to `applied` when `auto_apply` is on. External actions stay blocked
  except for buyer-approved roles, every one logged.

## Buyer-owned (never shipped)

- The evidence bank: 836 units of the builder's career proof. The buyer builds
  their own during setup and the career module. Same schema, their facts.
- Credentials, inbox address, target titles, machine paths. All live in the
  buyer's `config.json`, never in the kit.

## Excluded (Mac/shadow infrastructure, not buyer-relevant)

The SQLite control plane, the shadow MCP semantic surface, the retired
calibration route, the batch review/sign service, the Career CRM intake, and
the on-demand resume monolith. Their semantics survive where they matter:
explicit per-role approval and batch-or-nothing sign-off are distilled into
the morning-brief and resume-tailor skills; the tailoring core is fully
ported in `bank_gate.py` plus the wording prompt. The on-demand resume
monolith's drafting semantics are ported as `skills/resume-builder/SKILL.md`,
with the draft prompt in `references/resume-draft-prompt.md` and the document
structure in `templates/resume.md`; only its Mac-only transport stays home.
