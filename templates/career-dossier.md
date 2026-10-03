# Career Dossier Template

The document the career-kb skill composes during intake. The buyer's whole career as narrative, not just proofs: the stories behind the facts, the achievement arcs, the numbers in context, what must never be claimed. The resume-builder reads this dossier the way a human researcher would read a briefing file. The evidence bank stays the audit trail; the dossier is what makes the resume rich.

Write it as Markdown. Every factual claim in the dossier must trace to a proof in `evidence-bank.json`; note the proof IDs inline where a claim is load-bearing. Nothing in the dossier that isn't in the bank.

## Structure (top to bottom)

**0. HOW TO USE THIS FILE**
Two or three lines addressed to the AI reading it: what this document is, that every claim traces to a proof ID, that the banned-claims list is absolute.

**1. IDENTITY AND HARD CONSTRAINTS**
Name, location, work authorization, availability, hard constraints (notice period, travel limits, work modes). Contact details once verified at intake.

**2. EDUCATION AND CREDENTIALS**
Degrees, certifications, in-progress items. Frozen facts only.

**3. CAREER CHRONOLOGY AT A GLANCE**
One line per role: title, employer, dates. The spine everything hangs on.

**4. EMPLOYER CONTEXT (one subsection per major employer)**
What the company actually is: scale (revenue, headcount), business model, why it matters. A reader who has never heard of the employer should grasp the stage the buyer performed on. One paragraph each.

**5. ROLE-BY-ROLE DEEP DETAIL (one subsection per role, chronological)**
For each role: scope (team, budget, mandate), then the stories. Each story gets the achievement arc: the problem as it stood, what the buyer did, the hard part, the outcome with numbers, who recognized it. Where a story answers a classic interview question well, note why ("best answer to 'tell me about a conflict' — because..."). Where a number has a boundary (approximate, partial-year, team vs solo credit), state the boundary explicitly. Where an old resume claimed something untraceable, record it under a removed-claims note with the date removed and never reintroduce it.

**6. SIGNATURE PROJECTS (one subsection per project)**
The 3-6 biggest achievements, cross-role. Same arc as role stories, plus the buyer's own framing in their words where captured. These feed Selected Impact.

**7. OTHER HIGH-VALUE STORIES (mostly off-resume)**
Interview material that rarely belongs on a resume: failures and what they taught, influence-without-authority moments, decisions killed on analysis. Same arc, honest about what went wrong.

**8. VENTURE / SIDE WORK (if any)**
Own practice, advisory work, serious side projects. Same treatment as employers.

**9. SYSTEMS, TOOLS AND TECHNICAL DEPTH**
Tools and systems with the depth of use stated plainly (power user vs implemented vs evaluated). No padding: if the bank cannot prove the depth, the dossier does not claim it.

**10. THE COMPLETE NUMBER SHEET**
Every number in one place: revenue figures, team sizes, budgets, percentages, timelines. Each with its proof ID and any precision boundary (approximate, range, partial). This is the single place numbers get verified; the resume never invents precision the sheet lacks.

**11. THE BANNED CLAIMS LIST**
Claims that must never appear anywhere: untraceable figures, removed resume claims, anything the buyer flagged as off-limits. Absolute.

**12. POSITIONING, TARGET LANES AND COMPENSATION**
Target titles, positioning line, pay floor, deal-breakers. Mirrors config.json; the dossier holds the reasoning, config holds the values.

**13. HOW THIS RECORD WAS BUILT**
Log of the intake sessions: dates, what was covered, what remains open. New sessions append here. This is how a future agent knows what was asked and what wasn't.

## Rules

- **The dossier is written from the bank, not instead of it.** Compose it after extraction, from the proofs and the interview narrative. If a story cannot cite its proofs, it does not go in.
- **Achievement arcs, not activity lists.** Every story carries problem, action, hard part, outcome, recognition. A proof that only says what was done gets its outcome asked in the next session and the dossier updated.
- **Living document.** Every new proof, every new session, every correction updates the dossier. It is never finished; it is current.
- **Banned claims are absolute.** Nothing in the banned list appears anywhere else in the dossier, and the resume-builder treats the list as a hard block.
