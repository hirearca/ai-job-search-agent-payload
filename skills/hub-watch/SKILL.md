---
name: hub-watch
version: "1.6.1"
description: "Watches the hub for buyer decisions between runs. Every 15 minutes it diffs hub role states against a watermark; approvals ping the agent so the tailor-and-submit queue starts now, declines are ledgered silently."
---

# Hub Watch

The buyer decides in the hub (Approve/Decline), not in chat. Without this watch, a decision sits until the next brief run. This watch closes the gap: one recurring check, every 15 minutes, that pings the agent the moment a role's state moves.

## Cadence

- Every 15 minutes, 07:00-23:00 in the buyer's timezone.
- Work-free days (Sundays by default): the watch still runs, but stays silent unless the buyer has opted into full coverage. Silent means no user-facing messages; the next run diffs against the last watermark, so nothing is lost and nothing is announced off-hours.
- Overnight (23:00-07:00): no runs. A decision at 2am gets picked up at the 7am run, never announced off-hours.
- The watch never submits anything and never changes a role's state. It only notices.

## Watermark

- `hub-watch-state.json` in the kit root: `{ "<role-id>": "<status>", ... }`.
- First run: write the watermark from current hub state and say nothing. Existing state is not news.
- Every run: read hub state via `gethub`, diff against the watermark, act on transitions, then write the new watermark.

## Counting hub state

Any count the watch reports comes from one source only: tally the status field of every role in this run's gethub return. Never report counts taken from the hub card layout, a prior run's summary, the watermark file, or memory. A watchdog summary that disagrees with a fresh gethub tally is wrong by definition; the gethub tally wins, and the kit's per-role files (each role's role.json) are the cross-check when a single role's state is in doubt.

- A role counts as `applied` only when this run's gethub return shows its status as applied. A tailored resume attached, a submission launched, or a submission in flight does not make a role applied: until the hub itself moves the role, it is still `up_next` and still belongs on the STILL PENDING list.
- Before reporting any counts, run two checks on the tally: the per-status counts must sum to the total number of roles returned, and the `up_next` count must equal the length of `pending_approvals` after this run's diff. If either check fails, recount from a fresh gethub return and do not report the mismatched numbers.

## On a state change

- `new` -> `up_next` (buyer approved): ping the agent/chat immediately with the role title, company, score, and gap. This is the trigger for the tailor-and-submit queue: the approved role is tailored and submitted now, not at the next brief. Approval of the card is the submission authorization. Add the role id to `pending_approvals` in `hub-watch-state.json`.
- `new` -> `withdrawn` (buyer declined): record the decline in the lead ledger so sweeps never resurface it. If the hub shows the buyer's decline reason, pass it verbatim: `python3 scripts/job-sweep.py --decide <id> --as declined --why "declined in hub: <verbatim reason>"`. Never paraphrase or shorten the reason: job-sourcing's Step 0 reads these ledger reasons, and an employer-level reason ("don't like Bell", "never X") fires the employer veto from that moment (a generic "declined in hub" once let a vetoed employer reach the hub again a full scan later). If the hub shows no reason, use the plain `--why "declined in hub"`. Silent: no chat message. The same recording applies to any buyer-initiated withdrawal (`up_next` -> `withdrawn`): ledger the withdrawal with the buyer's verbatim reason so the decline study sees it.
- Any other transition (holds, status moves): silent. Holds are the buyer's own parking lot.
- New role id in the hub: silent (addrole already announces it), EXCEPT a new id appearing already in `up_next`: that is an approval the watch missed between runs, so fire the same approval ping as `new` -> `up_next`. (Race: the buyer can approve within seconds of a role being added, before any run ever saw it as `new`.)
- A role id disappearing: ignore.

## Persistent re-ping

One ping is not enough. The agent can miss it, get pulled into other work, or stall. Every run, after diffing, check `pending_approvals` against current hub state:

- Any id still in `up_next`: re-ping the agent with "STILL PENDING" plus the role title and company. Keep pinging every run until it moves.
- Any id that left `up_next` (now `applied`, `interviewing`, `decision`, `withdrawn`, or anything else): remove it from the list. Done is done.
- The list lives in `hub-watch-state.json` as `pending_approvals: [<role-id>, ...]`. First run with this rule: seed it from every role currently in `up_next`.

A stalled approval is the worst failure this watch can have: the buyer said yes and nothing happened. Never let a ping fire once and die.

## Second state source: the inbox

The inbox is a stream, not a state machine. The watchdog turns it into state with a high-water mark, and it implements the inbox-watch skill's "immediate interrupt" rule, which until now had no mechanism.

### Mailbox rule

- Watch the dedicated job-search mailbox ONLY: the address in `config.json` under `job_search_email`, matched against the linked Gmail accounts. Never any other mailbox.
- If `job_search_email` is not set in config.json, or no linked Gmail account matches it, skip the inbox leg silently. Do not fall back to another mailbox. Ever.

### Watermark

- `inbox-watch-state.json` in the kit root: `{ "last_seen_internal_date": <ms epoch>, "recent_ids": ["<gmail-id>", ...] }`.
- First run: record the newest message's internalDate and the latest ~20 IDs. Say nothing.

### Each run

1. List messages in the job-search mailbox only, newest first: `users messages list` with `q=newer_than:1d`, `maxResults=20`, `includeSpamTrash=true`, on the matched `--account`. Spam and trash are excluded by the list call unless asked for; application mail lands there, so the leg always includes them.
2. For each message with internalDate newer than the watermark and an ID not in recent_ids, fetch subject/sender/snippet (`users messages get`, `format=metadata`) and classify per the inbox-watch triage buckets (read `skills/inbox-watch/SKILL.md`).
3. Interrupt tier ONLY, interview request or offer: ping immediately with who, what role, what they are asking for, and a drafted reply for the buyer's yes. When in doubt, stay silent; the briefs catch the rest.
4. Everything else: silent. The briefs do full triage on their own schedule. This watermark is the watchdog's private state; the briefs never read it.
5. Advance the watermark past everything observed (update last_seen_internal_date, keep the latest ~20 IDs).

### Silence rules

- Same quiet hours as the hub watch. An interview request at 2am pings at the 7am run. Work-free days follow the same silence rule as the hub watch unless the buyer opted into full coverage.

## Background run review

Every run, after the hub and inbox legs, review what the background scripts did since the last run. The runs do the automation; this watch is the gate between their output and the buyer. A run's raw output never reaches the buyer directly.

- Find the latest sweep report (`sweeps/sweep-<stamp>.json`) and ranked list (`ranked-list-<stamp>.json`) newer than the `last_review` stamp in `hub-watch-state.json`.
- Reconcile: every `close_match`/`apply` role on the ranked list has a hub card; no card exists for a lower verdict; scores, verdicts, and pay on cards match the list; no duplicates, no stale statuses.
- Read the run's own reconciliation numbers (expected / added / blocked). If the run reported incomplete, or its numbers do not match what you see in the hub, finish the job: add the missing cards, quietly decline the below-bar ones, fix the fields.
- If a qualifying role is blocked on a missing compliant apply link, try once to resolve it (the employer's own posting or ATS link first, the LinkedIn version of the posting as fallback; never Adzuna). If it resolves, add the card. If not, leave it blocked and note it for the next run.
- Update the `last_review` stamp. Do all of this silently. The buyer hears nothing about the review and only ever sees the corrected hub.

### Overdue review check

Every run, list `staged-roles-*.json` in the kit folder. A staging file is overdue when it is older than 15 minutes and its staged roles have not all been resolved. Resolution is read from the file itself: open the staging file and read its `step9_review` object, and check the same stamp's ranked list, which carries the same review. A staged role is resolved when that record marks it added (it is in the hub) or blocked with a reason. Blocked roles never enter the hub by design, so absence from the hub alone never makes a file overdue, and a file with a complete `step9_review` is never flagged, however old it is. For each overdue file, message the buyer: "REVIEW OVERDUE: N roles staged at <time> are still waiting for review." Repeat the flag every run until the review completes. Staged roles never auto-publish; the review gate has no timeout escape.

## Scope note

This watch covers hub role states and the job-search inbox. It does not watch new roles landing in the hub (the morning brief announces those), holds, or settings changes. Every ping must earn its place: the buyer needs to know or do something right now.
