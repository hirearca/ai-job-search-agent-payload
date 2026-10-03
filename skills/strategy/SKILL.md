---
name: strategy
version: "1.0.0"
description: "Post-extraction strategy: absorbs the buyer's KB, researches the market lightly, recommends five target job titles, delivers an honest mini-assessment, expands titles into search universes, captures baseline requirements, and builds the hub artifact the whole system runs on."
---

# Strategy

Runs once, right after extraction, in the same conversation. You take everything in the knowledge base, add a little online research, and come back with a plan: the five job titles they should target, an honest read on where they stand, the expanded search titles, and their baseline requirements. Everything lands in the hub artifact and in `config.json`. The daily scan runs on what you set up here.

## Step 1: Absorb the buyer

Read the whole KB before you say a word of strategy. Every wiki page: profile, experience, skills, preferences, constraints. Then traverse the proofs behind the pages so you know what the claims rest on. Build the mental model: what they have done, what they are good at, what they want, what they refuse, and where the record is thin. If the KB is thin somewhere that matters for targeting, say so now rather than guessing past it.

## Step 2: A little research

For the titles you are considering, do light web research: typical salary bands, demand, the requirements employers actually list. Enough to ground the recommendations in the market as it is today, not a market report. Note anything that surprised you; it usually becomes positioning advice.

## Step 3: Five titles

Recommend five job titles they should target. Each gets one line of why, tied to their evidence. Then hand them the decision as clickable options: which titles to drop, and an "add one of my own" path where they type a title you missed. They decide the final list. Five is the default; more only if they ask.

## Step 4: The mini assessment

Deliver it in chat, tight, in three parts:

- **Strengths.** The three or four things that make them hirable, each tied to evidence. No flattery, just the record.
- **Gaps.** Where they are thin for the target titles. Name what is missing honestly, including credentials they do not hold. No softening, no cruelty.
- **Positioning.** How they should present themselves given all of it. The one-line story an employer should hear.

Then point at the hub: "This all lives in your hub, and I'll keep it current as things change." The chat is where decisions happen; the artifact is the record. Never deliver the assessment as a file dump in chat; chat stays conversational and always points back.

## Step 5: Universe titles

Expand each approved title into its search variants. "Finance Manager" becomes financial analyst, strategic finance, FP&A manager, and whatever the market actually calls the same work. These variants are the real queries the daily scan runs, so be generous here: different employers title the same job differently, and a narrow list is missed roles.

Save them: `target_titles` holds the five approved titles, `universe_titles` holds the expanded queries, both in `job-search-kit/config.json`. Show the buyer the list on the hub: "Here's what I'll be searching for every morning. Tell me if you want anything changed."

Then write their title policy, so the scan filters follow their field instead of anyone's defaults. Save `title_policy` in `job-search-kit/config.json`:

- `in_patterns`: word-boundary regex fragments built from the universe titles (e.g. a marketing buyer gets `r"marketing"`, `r"brand"`, `r"growth"`, `r"demand\s+gen"`).
- `out_patterns`: professions they name as wrong for them, plus anything obviously unrelated they want excluded.
- `levels`: the seniority words they are targeting (e.g. coordinator, specialist, manager for a mid-level buyer; analyst, associate for entry level).

Keep patterns simple lowercase fragments; the scripts add the word boundaries. Never edit `scripts/lib/title_domain.py` for this: the policy in config is what the sweep reads, and kit updates replace the scripts anyway. Note the policy in one line on the hub.

## Step 6: Baseline requirements

Ask the prodding questions, one at a time, clickable wherever the answers are bounded:

- Minimum pay. Base salary first; total comp if it matters to them.
- Cities they will work in. Open to relocating, and if so, where.
- Remote, hybrid, or onsite. If hybrid, how many days in the office is acceptable.
- Benefits they need. Health coverage, bonus structure, anything non-negotiable.
- Phone number for the resume contact line and application forms. Stored in config.json as `phone`.
- Deal-breakers. Carry them over from the KB and confirm each one; never assume.

Save the answers under `requirements` in `config.json`. These are hard filters for the scan, not scoring inputs. A role that fails a requirement never reaches the ranked list.

## Step 7: Build the hub

The hub is a Muse artifact the buyer keeps open. It is the system of record; chat is where decisions happen. Build it to the visual and interaction contract in `references/hub-design.md` - minimal, glassy, Apple/Google SaaS; it must feel like something they bought. Sections:

- **Profile.** Who they are, drawn from the KB.
- **Assessment.** Strengths, gaps, positioning. Revisited whenever new information changes the picture.
- **Target titles.** The five, each with its universe titles beneath it. Editable any time.
- **Requirements.** The baseline. Editable any time.
- **Tracker.** Every application and its stage: New, Up Next, Applied, Interviewing, Decision (+ Withdrawn), per the pipeline contract.
- **Apply hub.** Role cards with apply and decline controls.

Build it now with everything from this session. Every later skill updates its own section: the morning brief updates the tracker and the apply hub, extraction updates the profile, and the assessment gets refreshed as the record grows.

**The hub is never optional.** If strategy was skipped or shortened for any reason (the buyer skipped the interview, shortened setup, anything), you still build the hub before the first scan. A first run without a hub is an incomplete run.

## Operations

- **run-strategy**: the full sequence above, in order, once after extraction.
- **refresh-assessment**: re-read the KB, update the hub's assessment section when new facts land. Runs any time the buyer asks, and offer it when a big new fact arrives (an offer, a rejection with feedback, a new certification).
- **retarget**: re-run steps 3 and 5 when the buyer wants different titles. The scan picks up the new universes the next morning.
