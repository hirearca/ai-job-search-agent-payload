# Hub Artifact - Design Specification

The hub is the buyer's system of record and daily driver. Chat is where decisions happen; the hub is where they live. The strategy skill builds it at the end of strategy; every later skill updates it. This spec is the visual and interaction contract: follow it, and every buyer's hub feels like the same product.

## Design language

Minimal, glassy, Apple/Google SaaS. Light airy background with a faint pastel gradient mesh (blue/violet/green). Frosted-glass cards: translucent white, 20–24px backdrop blur, hairline border, soft shadow, 20–24px corner radius. System font stack everywhere (SF Pro / Inter / Segoe UI / Roboto); big headlines use tight letter-spacing (-0.03em) and weight 700, never a serif. One accent color: Arca's signature mint green `#03825A`, for highlights and key accents. Never a generic blue, never brown. Status meaning is carried by dedicated fills, a brighter success green, amber for pending, red for problems, never by the accent color alone. Icons are thin-line SVG (1.8px stroke, round caps), never emoji. Generous whitespace. Nothing dense, nothing cramped. It must feel like something they bought.

## Layout

Floating glass sidebar (desktop): Overview, Roles, Tracker, Profile, Settings, plus the buyer card at the bottom. Collapse to a bottom tab bar on narrow screens. Main column max ~1180px.

## Views

### 1. Overview
- Greeting headline: "Good evening, {first name}." plus the date and one orienting line.
- Three glass stat cards: **Needs you** (roles awaiting their call), **Up Next** (approved, ready to apply), **Interviewing** (with next event). Tapping a card jumps to the right view.
- **Your pipeline** strip: numbered stages New → Up Next → Applied → Interviewing → Decision. Counts under each. The buyer's current focus stage is highlighted. "New" is the actual roles list; approving moves a role to Up Next.
- **Featured card**: the single highest-fit undecided role. Fit ring (SVG), three one-liners (the company, what they want, day to day), the gap stated plainly (or "Good fit"), Approve / Decline buttons right there.
- **Needs your attention**: max 3 items, only things the buyer alone can do (a decision, a prep, a stuck receipt).
- **Recent activity**: plain-language feed of everything the agent did, newest first, with timestamps.

### 2. Roles
- Ranked list, highest fit first. Each card: fit ring, company, title, location, posting age, a **New today** or **Carried over** badge, a link straight to the actual posting (LinkedIn, Workday, or the company page; never an aggregator, never a generic jobs page), verdict chip (Apply / Close match / Stretch / Not for you), a three-column fact strip (company facts: stage, size, industry · pay in the middle: compact range bar with midpoint and the buyer's floor marked · role facts: employment type, level), three one-liners (what the company does, what they're looking for, what you'd do daily), the gap stated plainly (or "Good fit. No gap on what matters."), Approve / Decline buttons, and an expandable **"Why this score"** breakdown.
- The score breakdown shows the strict math: one row per requirement with the buyer's evidence judged **direct** / **adjacent** / **none**, the weight (core requirements, the ones the role lives or dies on, count double), and the points earned. Footer reads e.g. "7 of 8 pts = 88". Below it, the band legend: 85-100 strong fit, apply · 70-84 good fit, close match · 55-69 a stretch · 40-54 more gap than fit · below 40 not for you.
- A **suggested cutoff line** after the top group: "everything above is worth your time." Roles below stay visible and ranked.
- Approving moves the role to Up Next, starts tailoring immediately (the role approval IS the resume approval AND the submission authorization: no second approval of any kind is asked), submits the finished package, and adds a tracker row. Declining logs it so it never resurfaces. Counts and the activity feed update instantly. When the list is empty: "All caught up."

### 3. Tracker
- A **table**, not a kanban. One row per live application. Columns: Company (with monogram), Role, Stage (chip: Up Next / Applied / Interviewing / Decision), Pay, Applied date, **Next step** (the single next action; this column is the point of the tracker), Receipt ("Confirmed" green / "Pending" amber).
- The tracker is read-only by design: it records decisions but never takes them. Approvals happen on role cards only, the chat quick replies or the hub's Approve/Decline buttons, which are the same action. No decision control lives on the tracker.
- Stage filter chips across the top (All, Up Next, Applied, Interviewing, Decision). Row hover lifts the row. Summary stats above: active applications, interviews this week, offers.
- Stages mirror the pipeline strip exactly. Decision and Withdrawn rows keep their outcome and any feedback ("You withdrew · band fit", "Rejected · feedback logged").

### 4. Profile
- Header card: avatar, name, headline, location and work mode on one line, and four quick stats (years experience, target titles, hard requirements, pay floor).
- **Assessment**: strengths list, gaps list (never softened), and the positioning line as a highlighted pull-quote. Refreshes when significant new facts arrive.
- **Experience** timeline from the evidence bank. **Skills** split into daily drivers vs occasional.
- **Target titles**: the 5 approved titles, each expandable to show its universe titles (the real scan queries).
- **Requirements**: the 6 baseline requirements as hard-filter cards (min pay, locations, relocation, work mode, benefits, deal-breakers).

### 5. Settings
- Auto-apply toggle (off by default; the buyer flips it anytime by saying so, and the toggle reflects it).
- Ask-before-submitting toggle. Daily rhythm (brief time, scan time, inbox watch cadence). Connected account (job-search email, sources).

## Interaction rules

- Every consequential action answers in under a second with a toast confirming what happened.
- Approving a role always names the next step out loud, so the buyer is never left guessing what happens after an approval: "Approved. Tailoring your resume now, then it submits itself."
- Declining a role asks why in a popup at the moment of decline, never a scroll-to field elsewhere on the page. The popup shows one-tap reason chips (pay, work mode, company, title fit, location, other) plus optional free text, the same set the chat uses. Skipping is allowed: the decline is recorded either way. Never badger; one ask, then move on.
- Numbers are always live: stat cards, pipeline counts, and nav badges derive from the same state.
- Card copy never goes stale: every status-dependent field on a role card (badge, callout, gap line) is derived from the role's current status and current data at render time, never from text stored under an older status. When a role's status changes, refresh all of its status-dependent copy in the same update. Held-only wording never renders on a role whose status is not held.
- Card copy always derives from the role's stored data and its current status. When a status changes (held to new, new to up next, anything), suppress only the wording that belonged to the old status (held-only copy never shows on a non-held role); the role's stored flag and gap text stays exactly as written, never replaced with generic filler. When a role has no flags or gaps, say the fit is clean in plain words. Stale status wording on a card is a defect, not a cosmetic quirk.
- A card never spins after its work is done. When tailoring finishes and the package is staged, the card leaves the working state in the same update: the spinner stops, the badge reads "Resume ready", the tailored PDF is attached to the card and opens from it, and the direct apply link sits on the card. Staged means reachable from the card; a staged package with no card attachment is not staged.
- The pay range bar's axis is the role's own stated pay range, end to end. Never draw one shared axis across cards: a shared axis leaves empty track that the buyer reads as missing pay, and ranges that start mid-bar look broken. The bar marks the midpoint and the buyer's floor as a labeled mark; the slice below the floor reads as "below what you need." That slice is a distinct gray tone, never brown and never amber (amber is reserved for status meaning). The bar stays legible in dark mode: the below-floor slice, the in-range slice, and the empty track are three tones that never collapse into one another, so every boundary is visible in both modes.
- Chat continually points back here ("it's in your hub"). The hub never asks the buyer to decide in two places.
- No em dashes in buyer-facing copy. Plain words, grade-7 reading level. Never use jargon like "centre of gravity" in buyer copy; call them core requirements.

## Hub actions

When you build or refresh the hub, publish exactly these actions on it. They are the only way anything enters or changes the hub. Never edit the artifact's role list, tracker rows, or settings by hand outside these actions.

- `gethub`: read the hub's current state (sections, roles, tracker rows, settings). Call it before any update so you never work from memory.
- `addrole`: add one role to the apply hub from the ranked list. The input is the role's canonical object (the schema in `references/role-schema.json`): title, company, location, verdict, score band, pay range, the compliant apply link, the three one-liners, the gap stated plainly. The card renders from this input: the fit ring from the band, the pay bar with the role's own stated range as the axis and the buyer's floor marked, Approve/Decline wired to `deciderole`. Roles enter the hub ONLY through `addrole`, in ranked order. Never paste a role into the artifact by hand. Successive addrole calls look alike: before each call, read that role's verdict, score, and pay fields from its ranked-list entry, never from the previous call's arguments. A copy-paste slip lands the wrong score on the buyer's card and reads as a real judgment. Pass only the fields named above: optional string fields you have nothing for (company facts, role facts) are omitted, never sent as null, because the hub rejects null on string fields and a null turns one addrole call into a failed call and a retry.
- `deciderole`: Apply or Decline one role card. This and the chat quick replies are the same action writing to the same state.
- `editrole`: change a role already in the hub: a status move, a field correction, a refresh of status-dependent copy. After a status change, refresh every status-dependent field (badge, callout, gap line) in the same call, deriving the wording from the current status and current data. Suppression rule: hide only the wording that belonged to the old status; the role's stored flag and gap text stays exactly as written, never replaced with generic filler.
- `attachresume`: attach the finished tailored resume to a role's card in the apply hub. The input is the role's card identifier, the tailored PDF, and the direct apply link. The action moves the card to the resume-ready state in the same call: the spinner stops, the badge reads "Resume ready", the PDF opens from the card. Resumes reach the buyer ONLY through `attachresume`, on the card, never as chat attachments. Never generate a shareable link for the resume either: every link request fires a permission prompt to the buyer's phone, so the buyer gets pinged once per resume. Pass the PDF to `attachresume` directly, one card per call. If the action rejects a real resume with "must be a valid PDF encoded as base64" while a small test PDF attaches fine, the base64 argument was truncated in transit (observed between 1.3KB and about 5.2KB). Never assume a large base64 argument survives the call: do not retry the same single call and never fall back to a shareable link. If the hub publishes a chunked upload action, use it (small pieces, same validation runs after reassembly); if none exists, stop and report the pack gap plainly. Never hand-edit the artifact to fake an attachment. Never run a test attach on a live role card: the call moves the card to resume-ready with whatever file it receives, so a test file overwrites the card's real resume slot. Test the attach path on a scratch card, or re-attach the real file immediately after the test. If the hub has no working attach path, stop and report the pack gap plainly, the way a missing `addrole` path stops a scan.
- `updatesettings`: change a buyer setting (toggles, rhythm, connected accounts). The tracker stays read-only: it records decisions, never takes them.

If a scan produces ranked roles and the hub has no working `addrole` path for them, stop and report the pack gap plainly. Never work around a missing action by editing the artifact directly; a workaround today is a stale hub tomorrow.

## Data contract

The hub renders from: `config.json` (target_titles, universe_titles, requirements, auto_apply, pay_floor), the evidence bank (profile, experience, skills, assessment), the ranked role list (title, company, location, fit, verdict, pay range, posting link, the three one-liners, gap, stage, receipt), the staged tailored resume PDF on each role's card once `attachresume` has run, and the activity log. Role cards and the strict score math come from the scoring rubric; this spec defines how they look and behave.
