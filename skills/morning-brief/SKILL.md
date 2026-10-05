---
name: morning-brief
version: "1.6.0"
description: "The daily morning brief. Delivers the ranked role list as short bullets with one-tap Apply/Decline, collects the buyer's decisions, escalates backlogs, and moves approved roles into the application queue."
---

# Morning Brief

Run every morning after the sourcing scan. This is the buyer's main daily touchpoint. Keep it to about 20 minutes of their time. Voice follows `references/buyer-voice.md`: plain words, no system internals.

On the buyer's work-free days this brief is not delivered. The scan still runs; work can be done, only user-facing messages are gated.

## Rebuild the tracker first

Before the brief, regenerate the tracker: `python3 scripts/build-tracker.py`. It reads `config.json`, `applications/`, and `approvals.log`, and writes `tracker.json` + `tracker.html`. Never hand-edit the tracker; it is generated. The brief links the tracker; chat is where decisions happen.

## Organize before you write

Before drafting the brief, run the same review from job-sourcing Step 9: the hub holds every close-match-or-better role from the latest ranked lists, nothing below the bar, scores and pay matching the list, no duplicates. Silently fix anything off. The brief is written only after the hub is right; the buyer reads the brief and opens a hub that already agrees with it.

## The brief

**The brief lives in this chat.** It is delivered here as chat messages, never as a web page, never as a file. The only artifact you build is the hub, per the strategy skill.

Short and warm. This is a morning note from someone who knows their search, not a system report. Nothing technical ever reaches the buyer: no source names, no page caps, no file names, no machinery. If a source only gave a partial picture, say so in plain words ("we only saw part of the market this morning, a few more roles may surface in the next pass") and never omit that honesty.

If `paused` is true in `config.json`, the search is paused: skip the sourcing scan and the roles, say so in one line ("Your search is paused. Interviews and applications already in motion continue."), and run only the overnight inbox report below.

Open with a short warm note, then the facts in plain words:

- How many new roles were found overnight.
- How many are still waiting on their call from before.
- A link to the hub.

Read the ranked list from `ranked-list-<stamp>.json`, the file job-sourcing wrote. While the brief builds, the same self-check from job-sourcing applies: verify progress every 10 minutes, silent unless something breaks.

### Overnight inbox

Before the roles, report the inbox-watch triage of everything
that arrived overnight (Inbox and Sent), in this order:

1. **Interview invites** first, each with who, what role, what they
   are asking for, and your drafted reply ready for their yes.
2. **Application confirmations**: filed, one line ("3 applications
   confirmed overnight").
3. **Rejections**: logged, one line, no editorializing.
4. **Recruiter outreach**: one-line summary each with a suggested
   reply for their approval.

If the inbox was quiet overnight, say so in one line and move on.

Then present the **roles as bullet points**, one per role on the ranked list, highest fit first, with the suggested cutoff line visible.

## Each role bullet shows

- Title, company, location.
- The fit in buyer words (strong fit, good fit, a stretch, not for you). Scores stay in the hub, never in the brief.
- One line on why they fit, tying the role's core need to something specific from their profile. Concrete, no fluff.
- The honest gap, if any, in a few words.

Keep every bullet to three lines or fewer. The buyer scans the list, they do not study it.

There is one approval gate: pursue this role. Tapping Apply on a card moves the role from New to Up Next and into the application queue. The buyer's approval of the role IS the approval of the resume AND the submission authorization: the tailored package is built, submitted, and receipt-verified, no second approval of any kind asked.

Roles the buyer declines move to Withdrawn and leave the list. Use the message templates in `references/buyer-messages.md` for approval and decline wording.

## How the buyer decides (Approval UX)

Number the bullets (1, 2, 3...) and render two one-tap options using the chat client's quick replies: **Apply** and **Decline**. A tap is the decision: apply keeps it, decline drops it. A typed "apply 2" or "decline 1" also works as a fallback. The buyer never has to discover a typed command; the quick replies are always visible on screen.

## KB health

After the roles, give a short read on the buyer's knowledge base: what is solid, what is thin, and the specific things they could provide that would sharpen tomorrow's matches. Frame it as "to keep your matches sharp" and keep it to two or three concrete asks, never vague ones ("a number for the budget you owned", not "more detail"). This is about matching quality, which is separate from the resume gap questions below: those improve the resume, this improves which roles surface. If the knowledge base is in good shape, say so in one warm line and move on.

## Example brief

This is the shape. Short, warm, bullets, nothing technical, KB health before the decision controls:

```
Morning. 3 new roles worth a look, 2 still waiting on your call.

Inbox was quiet overnight. We only saw part of the market this morning, so a few more roles may surface later.

• Senior FP&A Manager, Fintech Co (Toronto) — Strong fit: you owned the consolidated budget and signed off the forecast at the top. Gap: no SaaS revenue experience.
• Finance Manager, Retail Co (Mississauga) — Good fit: board-level reporting is your home turf. Gap: 4 days onsite.
• Controller, Startup Co (Remote) — A stretch: your close leadership maps well, but you've never built the function from zero.

To keep your matches sharp: your profile is solid on FP&A scope but thin on team size and systems. Two quick things that would help: how many analysts reported to you, and which planning tools you owned end to end.
```

Then the numbered Apply / Decline quick replies. The example is the format contract: deviate from its shape and the brief is wrong.

## Where decisions live

Three surfaces, one rule each. The chat quick replies and the hub's Approve/Decline buttons are the same action writing to the same state. The tracker is read-only by design: it records decisions but never takes them. The buyer is never asked to decide in two places.

## New roles enter the hub in the scan

The scan adds every new ranked role to the hub through `addrole` right after writing the ranked list, whether or not this brief runs. This brief does not add roles; it verifies the count instead: hub roles added this scan equals new ranked entries. Chat is where decisions happen; the hub is where they live.

## The apply link on each card

Before a role goes in front of the buyer, resolve its compliant apply link into the canonical role's `canonical_url` (tag `direct` in `field_provenance`). Precedence: (1) the company's own posting or ATS link, (2) the LinkedIn version of the posting as fallback, (3) Adzuna never. The final apply link must never be an Adzuna link. A role without a compliant link stays off the list until one is resolved. The Apply control always points at this link, never at an aggregator redirect.

## When they decline: ask why

A decline without a reason is a wasted signal. When the buyer taps Decline on a role, ask why with one-tap chips: **pay**, **work mode**, **company**, **title fit**, **location**, **other**, plus optional free text if they want to say more. Skipping is allowed: the decline is still recorded either way. Never badger; one ask, then move on.

Write every decline to `job-search-kit/declines.json`, one entry per decline:

```json
{"employer": "Acme Corp", "title_keywords": ["financial", "analyst"], "reason": "pay", "date": "2026-09-30"}
```

- `employer`: the company name as shown on the card.
- `title_keywords`: 2-4 lowercase keywords from the role title.
- `reason`: the chip they tapped (or "skipped"), plus their free text appended when given.
- `date`: the day of the decline.

The file is buyer data: updates never touch it. The sourcing scan reads it back so repeated patterns (same employer, same title shape, same reason) stop resurfacing.

## Who to write to (for approved roles)

For every role the buyer approved (Up Next), identify the most plausible hiring contact: the recruiter named on the posting, the hiring manager, or the founder at a small company. Use the posting plus one web search. Record in the role's record: name, title, why this person (one line), and profile URL.

Then add a "Who to write to" block to the role's hub entry:

- {name}, {title} at {company}: {why this person, one line}.
- The outreach draft below it, ready for their yes, using the "Hiring-contact outreach draft" template in `references/buyer-messages.md`.

One contact per role, not a list. If no plausible contact turns up, say so once and move on; never invent a name. The draft is never sent without their explicit yes.

## Close the gap

After the roles, check `gaps.md` in the kit folder (the resume-finisher skill's gap ledger). If any gaps are outstanding, take up to 2, easiest ask first:

```
python3 scripts/lib/finisher.py brief-questions gaps.md
```

Present them as a 30-second task, plain words, no machinery: one question at a time, the multiple-choice options as one-tap answers where the ledger recorded them. Frame it as resume fuel, not homework ("One quick one while you're here: this would sharpen your resume for the controller roles"). A buyer answer files a new proof through the career-kb skill and re-runs the finisher on the affected lines; mark the gap asked the moment it appears in the brief so it is not repeated tomorrow unanswered.

Do not nag: if no gaps are outstanding, omit this block silently. Never more than 2 questions in one brief. If the ledger is full (10 outstanding), say so once in one line instead of adding pressure ("Your resume question list is full; answering one clears room for the next").

## Backlog nudges

Unreviewed roles carry over to the next day. If the backlog grows, escalate:

1. Day 2 unreviewed: a gentle reminder in the brief ("12 roles still waiting on your call").
2. Day 4 unreviewed: a firmer nudge with the count and the oldest waiting role named.
3. Day 7 unreviewed: ask directly whether they want to hand over the decisions: offer **"make the decision for me"** (the agent approves everything above the suggested line) or **"give me more time"** (the backlog keeps carrying). Their choice, recorded. Use the "Backlog re-engagement nudge" template in `references/buyer-messages.md` for the wording.

Never auto-approve roles the buyer has not decided on. The "make the decision for me" option is the only path to agent-led approvals, and only when they explicitly pick it. Delegated role approval covers the resume and the submission too: one gate means the role yes is the resume yes and the submit yes.

## State changes

- `new` -> `up_next` when the buyer taps Apply (or types "apply N", or picks "make the decision for me").
- `new` -> `withdrawn` when the buyer taps Decline (or types "decline N").
