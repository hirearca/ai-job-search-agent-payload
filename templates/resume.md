# Resume Template

The document the resume-builder skill renders. One baseline resume, written toward the buyer's target titles. Plain, scannable, honest: built for the hiring manager's five-second glance first, the ATS second.

## Layout (top to bottom)

**Masthead** (tinted band, accent bottom border)
`<h1>` name (serif, uppercase, letterspaced). `<p class="target">` positioning line, uppercase (e.g. "Enterprise FP&A - Budgeting & Forecasting"): keyword-rich, no employer name, no location or work-mode words. `<p class="contact">` pipe-separated contact line (email and LinkedIn become clickable links). No photo, no "Resume" title, no objective statement.

Write the header as semantic HTML so the renderer can style it:
`<h1>` name, `<p class="target">` positioning line,
`<p class="contact">` pipe-separated contact line (email and LinkedIn become clickable links).
`<h2>` section labels are title case ("Profile", "Experience", "Systems & Skills", "Education & Credentials"): the renderer styles them, never uppercase them yourself.
`<h3>` is the employer name ("Name | Location - dates - N roles" splits off the meta, rendered small and uppercase at right).
`<p class="role">` is "Title | dates" (dates right-align; write "2024 to 2026", the renderer sets the dash style). `<p class="scope">` is an unbulleted scope line under a role or employer: one line of scale (business size, team, budget), rendered italic 9.5pt grey-dark. Use it when the bank holds a context proof for the role (e.g. "Effectively the finance function for Meridian, a roughly $200M recurring-revenue business. Directly managed two analysts."); skip it when there is nothing to say. It sets scale once so the bullets do not repeat small local numbers. `<p class="profile">` is a profile-summary line; consecutive profile lines render as one flowing paragraph, production style. `<p class="sk">` is "Label: content" (labeled skills row). `<p class="edu">` is the education line. `<p class="earlier">` is the earlier-career line. No `<style>` blocks: the renderer owns all styling.

**Profile** (one flowing paragraph)
Who this person is, aimed at the target titles: years, scale, scope, strongest proof-backed results. Every claim provable from the bank. No adjectives without evidence.

**Selected Impact** (between Profile and Experience, only when eligible)
The career's biggest proofs, cross-role, each a compressed story: scale, what was done, the hard part, the result. Placement: directly after Profile, before Experience, so the reader's first ten seconds land on the strongest proof. Rules summary: 3-5 bullets; each bullet combines 2-4 proofs and is at most 45 words; the block's proofs span at least two different employers or roles; no single bullet mixes proofs from different roles (each bullet stays inside one role so a background check can verify it); same frozen-line and number-verbatim rules as every bullet. A Selected Impact bullet never repeats an Experience bullet: when a story appears here, the matching Experience bullet is shorter and carries mechanism or detail, not the headline number. The first two bullets lead with proof of the posting's top-ranked priorities. Eligible only when the buyer has 7+ years of experience or the resume runs two pages (the kb-readiness `selected_impact_eligible` signal); on a one-page early-career resume the section wastes a quarter of the page on repeats.

**Experience** (reverse chronological, most recent first)
Each employer block:
- Line 1: **Employer** (canonical name, frozen) | Location - span dates - role count, e.g. "Meridian Logistics | Toronto - 2022 to 2026 - Two roles"
- Each role: *Formal title* (frozen, exactly as on record) | Start - End (frozen, month + year where known)
- Scope line (`<p class="scope">`, when the bank has a context proof): one unbulleted line of scale under the role or employer, e.g. "Effectively the finance function for Meridian, a roughly $200M recurring-revenue business. Directly managed two analysts."
- Bullets: up to 6 for the current (most recent) role, 1-3 for earlier roles, strongest first. One line each, strong verb first. Precision qualifiers (~, ranges, "about") are fine when the evidence supports them; never invent precision the source lacks.

**Earlier** (one line, when the bank has it): pre-career or short stints, e.g. "Earlier: Firm A, Title, dates - Firm B, Title, dates". Keeps the timeline complete without spending bullets.

**Independent Project / Venture** (when the bank has it): same employer-block treatment as Experience. A real operating venture belongs on the page, not hidden.

**Systems & Skills** (labeled rows)
Grouped rows: `Planning & Analysis: ...`, `Modeling: ...`, `Systems & Data: ...`. No bars, no percentages, no "proficient in", no years-per-skill.

**Education & Credentials** (bottom, compact)
One line per credential, or a single line joined with dots when short. Degrees, schools, years, credentials. Frozen.

## Bullet rules

1. **Prove it, don't claim it.** Every bullet contains something the reader can picture: a number, a named system or team, a concrete outcome. "Built the forecast model the sales team still uses to set quarterly targets" beats "strong analytical skills."
2. **Numbers are copied, never invented.** Verbatim from the cited proof, digits and words alike.
3. **Same role context, always.** A bullet describes what was done in that job at that seniority. Never smuggle a title into a bullet.
4. **Lens, don't lie.** Order and emphasis shift toward the target titles; facts never do. Demote, don't remove.

## Frozen vs fair game

- **Frozen** (copied verbatim, never reworded): employer names, formal titles, dates, degrees, school names. Background checks verify these.
- **Fair game**: bullets, summary, skills order and grouping, which experience leads. This is what per-role tailoring touches.

## Length

One page under ten years of experience, two pages maximum otherwise. If it runs long, cut the weakest-bound lines first, never the frozen ones.

## Render notes

The builder writes this template as semantic HTML only (`h1` name, `p class="target"` positioning line, `p class="contact"`, `h2` title-case section labels, `h3` employers with meta, `p class="role"`, `p class="scope"`, `p class="profile"`, `ul` bullets, `p class="sk"`, `p class="edu"`, `p class="earlier"`). Do not add `<style>` blocks or inline styles: the renderer owns all styling and ignores them, so every buyer's resume looks like the same product. Render with exactly one command: `python3 scripts/lib/render_resume.py resume/base-resume.html resume/base-resume.pdf`. The script uses built-in fonts only (Times/Helvetica stand in for the production serif/sans pair; a true en dash is outside their range, so dates render with a spaced hyphen), targets Letter or A4 from config, and verifies the PDF itself (valid file, 1-2 pages, text extracts). Styling: tinted masthead with accent border, serif name, uppercase positioning line, title-case serif section labels with hairline rules, employer timeline with accent dots, right-aligned dates, labeled skills rows. No columns, no graphics, no text boxes (they break ATS parsing). The PDF must text-select cleanly: if copy-paste from the PDF scrambles the order, the render is broken.
