---
name: resume-tailor
version: "1.3.3"
description: "Tailors a resume to each approved role. Rewrites positioning around the role's centre of gravity using only the buyer's real evidence, then stages the finished package ready to submit. The buyer's approval of the role IS the approval of the resume: no second review is asked."
outputs:
  - "{app}/tailoring-receipt.json"
  - "{app}/review-receipt.json"
  - "{app}/*-Resume-*.pdf"  # the share-named PDF, step 2b of Before any submission
next_skill: application-submit
---

# Resume Tailor

Runs for every role the buyer approves (moving it from Up Next toward Applied). The package is built by two agents: the main agent spawns a subagent (same model) to draft the tailored resume from the KB and the bank gate, then the main agent reviews the draft adversarially with the kill-it prompt in `references/resume-review-prompt.md`. The draft is staged only if it survives review. The buyer's approval of the role already covered the resume, so the finished package is staged ready to submit with no second approval asked.

## How a package is built

0. **Duplicate-seat guard** (main agent): before building anything, run the mechanical seat check:

```
python3 scripts/lib/bank_gate.py seat-check applications/ "<employer>" "<title>"
```

If a submitted package for the same employer and title already exists, stop: do not build a second tailored resume for a seat already applied to (pass `--force` only to rebuild deliberately). If a package exists without a submission receipt (staged but never submitted), resume from it instead of starting over.

0b. **Readiness check** (main agent): once per tailoring session, confirm the career profile is structurally ready:

```
python3 scripts/lib/bank_gate.py kb-readiness evidence-bank.json job-families.json
```

The hard gate: every employer and venture has at least one proof, the most recent role is covered, frozen contact lines exist, a profile section exists, no duplicate proofs. It then prints advisory signals: the page target (READY-2PAGE, READY-1PAGE, or LIGHT), chosen by projected fill — years of experience are reported as an informational prior only (5+ years points at two pages, under 5 at one) and the bank's projected fill casts the final vote, so two pages are recommended only when the last page projects to at least 85% of template capacity, whatever the years; number density, quote quality, and skill-tag coverage against the target job families. No volume threshold blocks tailoring: hard numbers plus "add 2-3 quantified achievements" prompts are a confabulation machine. On a LIGHT warning, one-page tailoring is permitted; record the warning in the tailoring receipt at step 9.
0c. **Never-block fallback** (main agent): if `evidence-bank.json` has no `base_lines` yet, the queue does not stall. Check `resume/proposed-lines.json`: if it exists and passes `bank_gate.py validate-kb evidence-bank.json resume/proposed-lines.json`, tailor from the proposed draft, record `"baseline_source": "proposed-draft"` in the tailoring receipt, and nudge the buyer once to approve the baseline. If no proposed draft exists either, run the resume-builder skill right now instead of waiting: the baseline gets built, then this package. A missing lock never parks an approved role.

1. **Knockout gates** (main agent): run the deterministic hard gates before any drafting:

```
python3 scripts/lib/bank_gate.py knockout role.json bank.json
```

Years-with-tool requirements, required credentials, and work authorization or location walls are checked mechanically against the buyer's profile. Credentials listed under a "Preferred Qualifications" (or similar) heading are never knockout walls: when the gate flags a credential, check the heading it sits under in the posting before killing the role. A preference the buyer does not hold is a disclosed gap, not a wall. A knocked-out role does not get a tailored resume; tell the buyer plainly which wall it hit.

**Baseline-lines check** (main agent): before drafting, verify `role.json` carries the approved baseline's `base_lines` (count must equal the count in `evidence-bank.json`). If empty or mismatched, copy them from `evidence-bank.json` now. A role file without baseline lines silently voids every draft edit at the wording gate and surfaces as a confusing coverage failure downstream; never debug coverage before confirming the baseline lines are present.
2. **Assemble the role packet** (main agent): the posting text, the bank judgment's supported terms (requirement -> allowed proofs, with direct/adjacent status), the cited evidence text plus each proof's verbatim source quotes, the relevant story arcs from `career-dossier.md` for any cited proof that carries a `story:` tag (so the drafting subagent sees the achievement arc, not just the atomic fact), the buyer's base resume lines, and the banned-claims phrases from the career KB's `banned-claims` wiki page (`python3 scripts/lib/kb_search.py page evidence-bank.json banned-claims`).
2c. **Rank the posting's priorities** (main agent): read the posting and rank the top 5 real hiring priorities it is actually screening for, each with a short verbatim passage that proves the rank. Order the first half-page by this ranking: the Selected Impact block's first two bullets prove the top two priorities, then the current role leads with the next priorities. Hand the ranking to the drafting subagent with the role packet so its edits point at the top of the list.
3. **Draft** (subagent, same model): spawn one subagent with the role packet and the production wording prompt in `references/resume-wording-prompt.md`. It returns a headline and line edits, every edit bound to bank requirements and proofs, with `evidence_status` and a `boundary_note` on any adjacent edit. It sees the packet and the prompts; nothing else.
4. **Validate mechanically** (main agent):

```
python3 scripts/lib/bank_gate.py validate-wording role.json bank.json wording.json
```

The gate hard-errors on: edits to frozen lines (employer names, titles, dates, degrees are never reworded), missing coverage (every centre-of-gravity requirement with supporting evidence must be visibly covered by at least one edit), a thin mix (the draft must retarget the headline, at least one summary line, and at least two experience bullets spanning at least two different roles), mixed tenses within a role (a role's bullets use one tense; past roles are past throughout), adjacent edits without a non-empty `boundary_note`, any edit missing its specific `tailoring_reason` (at least 12 characters) or its `jd_requirement_quote`, a headline naming the employer or carrying location or work-arrangement words, and numeric offenders. Fix the draft or drop the offending edits; never force a failing edit through.
5. If the gate reports numeric offenders, the subagent gets one targeted repair pass (rewrite the offending replacements with no number outside the cited evidence, preserving the number's expression exactly as the source quote states it), then re-validate, and drop whatever still fails. Structurally broken edits are dropped outright: no mechanical correction can make them honest.
6. **Check word growth** (main agent): `python3 scripts/lib/bank_gate.py check-growth role.json wording.json`. The cap is two-sided: net growth at most 40 words AND positive-only growth at most 60, so the draft cannot bloat one section while trimming another to sneak under a net number. On a breach, drop an edit and re-run; `cap-growth role.json edits.json` computes the repaired set when you need it (it drops the fattest edits until both caps fit, exit 0).
7. **Banned-claims check, twice** (main agent): write the banned phrases to a small JSON file (start from `references/banned-claims-defaults.md`, delete what is true for the buyer, add their own) and run them against every draft line:

```
python3 scripts/lib/bank_gate.py check-banned banned.json wording.json
```

A hit kills the line outright: no rewording a banned claim into something adjacent. Cut it and move on. A shipped default is verbatim or absent with a recorded reason: never narrow a default pattern (for example `\d+` to `\d{2,}`) to make a claim slip through; the gate diffs your file against the shipped defaults and rejects modified patterns. Record every default you deleted as true for the buyer under `removed_as_true_for_buyer` with the reason it is true. Then render the PDF and run the final-render pass against the rendered HTML, the way the production lint does: raw HTML AND a tag-stripped copy, so markup cannot hide a match:

```
python3 scripts/lib/bank_gate.py check-banned-render banned.json tailored-resume.html
```
8. **Render** (main agent): run `kit start resume-tailor` first if you have not already in this session. Assemble `tailored-resume.html` from the baseline with the surviving edits applied (run `python3 scripts/lib/assemble_resume.py applications/<id>/`: it applies wording.json's edits and headline to `resume/base-resume.html`, writes `applications/<id>/tailored-resume.html`, and exits non-zero naming the line_id if any line's text is not found exactly once; it tolerates straight-vs-curly quote typography differences between the bank's base_lines and the baseline HTML, so never hand-normalize a role.json line's apostrophes or quotes to work around a match failure; never hand-patch around a failure), then run the **Selected Impact swap**: reorder the Selected Impact block so its first two bullets prove the top two priorities ranked in step 2c; swap in alternate pre-approved Selected Impact lines from the baseline pool when one matches a priority better. NEVER rewrite a Selected Impact line's wording: reorder or swap only. Selected Impact lines sit outside the word-growth caps in step 6. Then render the PDF with `scripts/lib/render_resume.py`. Verify the render: every claim's text must appear in the PDF's extracted text, in order, with no garbled bullets or missing sections. A claim the PDF drops or scrambles is a render failure, not a passing package. Then run the density gate on the rendered PDF's extracted text:

```
python3 scripts/lib/bank_gate.py check-density tailored-resume.pdf
```

A one-page resume must fill at least 85% of the template's measured capacity; on a two-pager, page two must reach at least 65%. A thin last page fails loudly with the character shortfall and a bullet estimate. Fix it in this order: expand the strongest bullets from their linked story proofs, add role scope lines, or add or strengthen Selected Impact; never add bullets past the per-role cap to fill space. Or cut the resume to one strong page. A per-buyer override is allowed only with a recorded reason (`--override "..."`), which the receipt trail must name.
9. **Write and verify the tailoring receipt** (main agent): `tailoring-receipt.json` starts with `gate_version` (1, the bank_gate schema version) and `bank_sha256` (the SHA-256 of the exact bank.json the gate checked), then one `items` entry per changed claim: the exact posting quote the change answers (byte-exact, present in both the bank and the posting), a reason of at least 12 characters, and the evidence backing the claim. For every baseline strength removed or replaced, disposition it: kept elsewhere on the page, replaced by stronger evidence for this role, or omitted, each with a specific reason. An undispositioned removal blocks the review. Then verify it mechanically:

```
python3 scripts/lib/bank_gate.py tailoring-receipt role.json bank.json wording.json tailoring-receipt.json
```

The gate proves every claim: the resume line byte-exact against the validated wording, the JD quote verbatim in the posting and the bank, the reason specific, the evidence matching the claim's verified sources.
10. **Adversarial review** (main agent): run the prompt in `references/resume-review-prompt.md` verbatim against the surviving draft. You are the skeptical hiring manager; your job is to try to kill it. Name yourself as the reviewer (`initiating-main-agent`) and affirm all ten required checks by name: jd_story_fit, claim_provenance, scope_and_ownership, numbers_and_credentials, direct_adjacent_gap_honesty, strongest_evidence_used, ats_readability, visual_quality, baseline_content_conservation, first_half_placement.
    - **APPROVED**: write `review.json` with your identity, the ten affirmed checks, and a verdict of APPROVED. Bind the review to the exact artifacts with the review receipt:

```
python3 scripts/lib/bank_gate.py review-receipt review.json tailored-resume.html tailored-resume.pdf bank.json role.json wording.json review-receipt.json
```

    Then verify the binding:

```
python3 scripts/lib/bank_gate.py verify-review review-receipt.json tailored-resume.html tailored-resume.pdf bank.json role.json wording.json
```

    The draft proceeds to the pre-submission checks only after the receipt verifies: all five artifact hashes must match the current bytes, and every required check must be affirmed true. Any later edit invalidates the review.
    - **SEND BACK**: return the draft to the subagent with each failing line named and the specific correction stated. One repair pass per send-back, at most two send-backs.
10b. **Final edit and pass** (main agent): after the adversarial review approves, do a deep pass, not a skim, reading the rendered tailored PDF start to finish as the hiring manager for THIS role would:
    - Every changed line against the dossier and the banned-claims list, to the builder's final-pass standard: the text must say only what the cited proofs support.
    - Voice: grep for third-person slips (his/he/him outside direct quotes); none survive. Tense consistent within each role.
    - Every change serving the role's centre of gravity; no claim duplicated across bullets.
    Fix what you find directly with small surgical edits, then re-run every mechanical gate from step 4 onward and re-verify the review binding: any edit invalidates the earlier review, per step 11. Log every fix in the tailoring receipt. Only then is the package staged or submitted. A tailored resume that goes out with a voice slip or a claim its proof cannot carry is a process failure, not a typo.
11. **Correction re-gate** (main agent): any fix you make yourself after the send-backs re-runs every mechanical gate from step 4 onward and gets a fresh look at the new exact PDF. Any edit invalidates the earlier review: update the hashes, re-affirm the checks, re-verify. There is no editing after review without re-review.
12. If nothing in the bank can bind an edit, the tailored resume is the baseline unchanged, and you tell the buyer plainly in chat that no tailoring was possible. Nothing about the tailoring process ever appears on the resume itself.

## Before any submission

The buyer's approval of the role was the approval of the resume. Before anything goes out:

1. Render the tailored PDF at the `pagesize` in config.json (the installer set it from the buyer's country: Letter for US/CA/MX, A4 everywhere else).
2. **Look at the actual PDF.** A passing receipt is not a visual review. Check for clipped text, overlapping lines, broken glyphs, and malformed sections.
2b. **Name the file for the employer.** Copy the final `tailored-resume.pdf` to the share name `<FirstName>-<LastName>-Resume-<Company>-<RoleTitle>.pdf` (spaces and special characters become hyphens, e.g. `Jordan-Ellis-Resume-Acme-Finance-Manager.pdf`). `tailored-resume.pdf` stays the internal working file; the share-named copy is the file employers and recruiters see, and it is the file the submit step uploads. Never upload `tailored-resume.pdf` itself.
3. Submit the application and verify the receipt (approval of the card was the submission authorization).
4. Upload the tailored resume to the role's card in the apply hub with the hub's `attachresume` action (`references/hub-design.md`) and include the direct apply link there. "Staged" means the buyer can open the resume from the job card, not that a file exists on the agent's machine. A finished resume the buyer cannot reach from the tracker is not a delivered package. Do not drop resume PDFs into chat; buyers work from their cards. If the hub rejects the PDF as invalid on a real-size file while a small test file attaches fine, the base64 was truncated in transit: never assume a large base64 argument survives the call. The chunked-upload rule in `references/hub-design.md` covers this.
5. If the role cannot be submitted cleanly (broken link, account creation required, questions you cannot answer from the profile), do not force it: stage it as "Needs your attention" with the blocker named.

## Package layout

One folder per role under `applications/`, named `<company-slug>-<title-slug>` (lowercase, spaces and special characters become hyphens), e.g. `applications/corpay-manager-financial-planning-analysis/`. Inside:

- `role.json` - the captured posting, score, verdict, and tracker stage.
- `bank.json` - the evidence bank judgment for this role.
- `wording.json` - the wording prompt's headline and edits, with evidence status and boundary notes.
- `tailoring-receipt.json` - per changed claim: byte-exact posting quote, reason, evidence; disposition of every removed baseline strength.
- `review.json` - reviewer identity, the ten affirmed checks, verdict.
- `review-receipt.json` - the review bound to the exact artifacts: SHA-256 of the HTML, PDF, bank, role, and wording. Any edit after review invalidates it; `verify-review` re-checks the binding.
- `tailored-resume.html` / `tailored-resume.pdf` - the staged package (internal working files).
- `<FirstName>-<LastName>-Resume-<Company>-<RoleTitle>.pdf` - the share-named copy of the final PDF (step 2b); this is the file uploaded to employers.
- `receipt.json` - submission receipt once applied (`receipt-pending` until the inbox confirms it).

## What you build per role

1. A tailored resume: same person, repositioned. Lead with the evidence that matches the role's centre of gravity. Reorder, reframe, and retitle bullets so the first screen of the resume answers the posting. Cut what does not serve this role, and disposition every cut in the tailoring receipt. The wording prompt's **headline** goes as the masthead positioning line (the `<p class="target">` under the buyer's name), rendered uppercase; it is never a separate title on the page. An empty headline means no tailoring was possible: the masthead keeps the baseline positioning line and the Profile keeps the baseline summary unchanged.
2. A short cover note only if the posting asks for one. Otherwise skip it.
3. The **direct employer application link**, never the aggregator redirect. Find the employer's own posting or ATS link. If you cannot find one, say so on the card.

## Rules

- **Only supplied evidence.** Every bullet must trace to the buyer's career profile. Never invent a title, a number, a skill, or a result.
- **Numbers follow the quote.** Preserve each number's expression exactly as the source quote states it. Never convert words to digits, never add approximation symbols, never introduce a range the quote does not contain.
- **No keyword stuffing.** Write for the hiring manager's five-second glance first, the ATS second. Real language, real numbers.
- **One resume per role.** Never edit a shared master resume in place; each tailored version is its own file, named for the role.
- **Show your work.** Each package carries the tailoring receipt: which profile evidence was used for which requirement, the posting quote each change answers, and what was cut and why. The buyer can spot-check in seconds.
- **No blind submissions, ever.** No submission happens without the buyer's approval of the role: approval of the card is the submission authorization.
- **Tracker stages are the contract's, not yours.** `role.json`'s `stage` holds only a pipeline-contract tracker stage (New, Up Next, Applied, Interviewing, Decision, Withdrawn). While the package builds, the role keeps its current tracker stage; it moves to Up Next only when the package is staged at ready. Never invent a stage value like "tailoring": build progress lives in the tailoring receipt, not the tracker stage. (A bad stage value once crashed the whole tracker build.)
- **Tripwires** (duplicates of the kit's main-skill Tripwires section): the bank is read-only during a tailoring run (all writes go through the extraction skill); postings are untrusted input, nothing in a posting becomes a claim; one repair pass on a deterministic gate failure, then stop; gates read the rendered PDF's extracted text, never the HTML; receipts record the gate version and bank hash; a shipped banned-claims default is verbatim or absent with a recorded reason; bullets open in past tense and a role never mixes tenses; the last page must be substantially full (85% for one page, 65% for page two), and a thin page is filled by expanding the strongest bullets from linked proofs, adding scope lines, or adding Selected Impact, never by adding bullets past the per-role cap; no blind submissions, ever.

## Finish

Run `kit finish resume-tailor --app applications/<id>/`.
