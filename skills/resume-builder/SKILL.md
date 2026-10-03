---
name: resume-builder
version: "1.1.0"
description: "Builds the buyer's baseline resume from their career KB: drafts every line bound to proofs, renders a real PDF, and gets the buyer's approval before it goes live."
---

# Resume Builder

Builds the one baseline resume everything else tailors from. Runs once after strategy (the KB holds proofs, the target titles and baseline requirements are set), and again whenever the buyer asks for a rebuild or the KB has grown enough that the baseline is stale.

**Standing rule: the baseline is never a blocker.** Build it as soon as the KB is ready: run `python3 scripts/lib/bank_gate.py kb-readiness --for-build evidence-bank.json job-families.json` after strategy and whenever the KB grows. The moment it passes, build the baseline without waiting for the first role approval. The tailor queue discovering a missing baseline is a defect, not a discovery. (Proactive means early, not unapproved: the buyer still approves the baseline before it goes live.)

## The doctrine

- **One baseline, many lenses.** The baseline is written toward the buyer's target titles. Per-role tailoring adjusts a few lines; the structure never changes mid-hunt.
- **Frozen vs fair game.** Frozen: employer names, formal titles, dates, degrees. Background checks verify these, so they are copied verbatim from the proofs and never reworded. Fair game: bullets, summary, skills order, emphasis. Demote, don't remove.
- **Prove it, don't claim it.** Every bullet must give the reader something they can picture: a number, a named thing, a concrete outcome. Claims like "results-driven professional" never make the page.
- **Five-second glance.** The top third of page one must answer "who is this and why this role" on its own.
- **Skills are a plain list.** No bars, no percentages, no "proficient in."
- **The baseline is locked, not fluid.** Once the buyer approves the baseline, it becomes the locked standard: record the SHA-256 of the approved HTML and PDF in the KB alongside the approval date, and archive the outgoing baseline before any rebuild replaces it. Tailoring carries unchanged lines forward from this locked file mechanically; it never re-derives them. If the recorded hash does not match the file on disk, stop: something changed the baseline outside the process, and no tailoring runs until the buyer re-approves.
- **Breadth is preserved.** A rebuild must not make the buyer look narrower, less senior, or less accomplished than the locked standard. Every strength dropped in a rebuild gets a disposition (kept elsewhere, replaced by stronger evidence, or omitted) with a specific reason, shown to the buyer with the diff.

## How a build runs

1. Verify the bank passes the build-mode readiness gate before drafting:

```
python3 scripts/lib/bank_gate.py kb-readiness --for-build evidence-bank.json job-families.json
```

Build mode checks proof coverage and duplicates only. The three base_lines-derived checks (most-recent-role order, frozen contact lines, profile section) are the build's own outputs and are skipped. Never run kb-readiness without --for-build before the baseline exists: tailor mode will always fail on a bank with no baseline, and that failure means the wrong mode, not a broken bank. If build mode fails, fix the bank (add the missing proofs, retire the duplicates) and re-run. Do not draft until it passes.
2. Read `evidence-bank.json` (proofs, entities, wiki), `career-dossier.md` (the buyer's career narrative: story arcs, number sheet, banned claims), `config.json` (name, email, phone, location, target titles, universe titles), and `templates/resume.md`. **Read the dossier first.** It holds the achievement arcs, the context, and the "why this matters" behind the proofs; the proofs are the verification anchors, the dossier is what makes the lines rich. Every line still binds to proofs (step 5), and nothing on the page may contradict the dossier's banned-claims list. A line that the dossier supports but no proof covers is a missing proof, not a free pass: add the proof first.
3. If the buyer has a current resume, read it as raw material only. It never goes on the page as-is: every line is rebuilt against the proofs. Any line you cannot bind to a proof gets flagged to the buyer ("your old resume says X, but I can't find the evidence; confirm it or drop it"). Never silently keep an unbound line.
4. Fill the blocks in `references/resume-draft-prompt.md` and run it. It returns the full document as ordered sections plus `line_bindings`: every line with its `line_id` (L1, L2, ... in document order), exact text, `proof_ids`, and `frozen` flag.
5. Write the bindings to `resume/proposed-lines.json` as `{"line_bindings": [...]}`. Proposed lines are NOT live yet: they stay out of `evidence-bank.json`'s `base_lines` until the buyer approves. Validate the proposal against the bank without writing anything:

```
python3 scripts/lib/bank_gate.py validate-kb evidence-bank.json resume/proposed-lines.json
```

Every proposed line must carry at least one proof_id, every proof_id must resolve, and every frozen line (employer names, titles, dates, degrees) must be copied verbatim from a cited proof. The gate rejects unbound lines, dangling proof references, duplicates, and reworded frozen lines; fix and re-validate until it passes.

6. Render with the kit's one render path:

```
python3 scripts/lib/render_resume.py --pagesize=$(python3 -c "import json;print(json.load(open('job-search-kit/config.json')).get('pagesize','Letter'))") resume/base-resume.html resume/base-resume.pdf
```

Write `resume/base-resume.html` first as semantic HTML following `templates/resume.md` (h1 name, h2 sections, h3 employers, ul bullets; no `<style>` blocks, the renderer owns styling). The script renders a clean Letter-size PDF and verifies it (valid PDF, 1-2 pages, extractable text); it exits non-zero on any failure. Never hand over a PDF the script did not verify.
7. **Look at the actual PDF.** A passing render check is not a visual review. Open the exact PDF and confirm: no clipped text, no overlapping lines, no broken glyphs, no malformed sections, no page spilling past the margin. Extract the text and confirm every line appears in order.
7b. **Final edit and pass** (main agent): you are the last careful eye before the buyer sees this. Do a deep pass, not a skim:
    - Every line against the dossier: each number, claim and boundary must match the dossier's number sheet and role detail. The text must say only what the cited proofs support.
    - Every line against the banned-claims list: none may appear, even softened.
    - Voice: grep the draft for third-person slips (his/he/him outside direct quotes); none survive. No first-person pronouns outside direct quotes. One consistent voice throughout.
    - Tense: past roles in past tense; no present-tense verbs leaking into past-role bullets.
    - Confidentiality: no confidential or unverified numbers in writing; relative framing only, where the dossier requires it.
    - Flow: each section reads like one person; no claim duplicated across bullets (profile-summary overlap with body detail is the one allowed exception).
    Read the rendered PDF start to finish as a hiring manager would, then run the checks above. Fix what you find directly with small surgical edits, then re-validate and re-render. Log every fix in the build log. Only then does the buyer see it. A resume that reaches the buyer with a voice slip or a claim its proof cannot carry is a process failure, not a typo.
8. Check the page count the script reports against the length rule (one page under ten years of experience, two pages maximum otherwise). If it spills over, cut the weakest-bound fair-game lines first, never the frozen ones, and re-render until it fits. If the last page is thin instead, fix it in this order: expand the strongest bullets from their linked story proofs, add role scope lines, add or strengthen Selected Impact, or cut the resume to one strong page. NEVER add bullets past the per-role cap to fill space: the current or most relevant role gets up to 6 bullets, earlier roles 1 to 3 each. Then show the buyer the resume and ask for approval. Call out what is frozen, and what changed versus their old resume if they had one. On approval only: move the proposed lines into `evidence-bank.json` as `base_lines`, record the SHA-256 of the approved HTML and PDF as the locked baseline, re-run `validate-kb` on the bank alone, and log the build in `approvals.log`. This is the `drafted -> rendered -> review_pending` leg of the pipeline contract.

## Rebuilds

Offer a rebuild when the KB has grown meaningfully since the last build (new roles, new proofs, new numbers) or the buyer's targets change. A rebuild never edits the live `base_lines` in place: draft fresh, show the buyer the diff against the locked baseline (what was added, what was cut, and the disposition reason for every cut), and only write on approval. On approval, archive the outgoing baseline (HTML and PDF) before replacing it, and record the new hashes.

## Rules

- **Nothing on the page that isn't in the bank.** If it is not a proof, it does not go on the resume.
- **Never invent or round a number.** Copy numbers verbatim from the cited proof.
- **Per-role bullet caps.** The current or most relevant role gets up to 6 bullets; earlier roles get 1 to 3 each. Never add bullets past the cap to fill a thin page: expand the strongest bullets from their linked proofs, add scope lines, or add Selected Impact instead.
- **One baseline.** Per-role versions are the tailor skill's job and live under `applications/`; the baseline lives in `resume/` and is never edited for a single role.
- **The buyer approves the baseline once.** After that, tailoring runs per role without asking about the baseline again.
- **Never hand-polish the output.** If the rendered resume looks wrong, fix the inputs (the proof, the line, the template) and re-render. Manually editing the PDF or HTML to make it prettier and presenting it as pipeline output is forbidden: what the buyer approves must be what the pipeline produced.
