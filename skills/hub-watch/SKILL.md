---
name: hub-watch
version: "1.1.0"
description: "Watches the hub for buyer decisions between runs. Every 15 minutes it diffs hub role states against a watermark; approvals ping the agent so the tailor queue starts now, declines are ledgered silently, and approved-but-unapplied roles get one nudge after an hour."
---

# Hub Watch

The buyer decides in the hub (Approve/Decline), not in chat. Without this watch, a decision sits until the next brief run. This watch closes the gap: one recurring check, every 15 minutes, that pings the agent the moment a role's state moves.

## Cadence

- Every 15 minutes, 07:00-23:00 in the buyer's timezone, Monday-Saturday.
- Sundays: no runs at all. Overnight (23:00-07:00): no runs. The next active run diffs against the last watermark, so nothing is lost: weekend and night decisions get picked up, just never announced off-hours.
- The watch never submits anything and never changes a role's state. It only notices.

## Watermark

- `hub-watch-state.json` in the kit root: `{ "<role-id>": "<status>", ... }`.
- First run: write the watermark from current hub state and say nothing. Existing state is not news.
- Every run: read hub state via `gethub`, diff against the watermark, act on transitions, then write the new watermark.

## On a state change

- `new` -> `up_next` (buyer approved): ping the agent/chat immediately with the role title, company, score, and gap. This is the trigger for the tailor queue (resume-tailor skill): the approved role gets its tailored package now, not at the next brief.
- `new` -> `withdrawn` (buyer declined): record the decline in the lead ledger (`python3 scripts/job-sweep.py --decide <id> --as declined --why "declined in hub"`) so sweeps never resurface it. Silent: no chat message.
- Any other transition (holds, status moves): silent. Holds are the buyer's own parking lot.
- New role id in the hub: silent (addrole already announces it).
- A role id disappearing: ignore.

## Stalled approvals (the one-hour nudge)

Approving the role was approving the resume: no second review exists. So when an approved role sits with its resume ready but unapplied, the only thing missing is the submission decision, and the buyer may simply have forgotten. The watch nudges once.

- Eligible: status is `up_next`, `resumeReady` is true, `appliedDate` is null.
- State file `hub-nudge-state.json` in the kit root: `{ "<role-id>": {"approved_at": "<ISO8601>", "nudged": false} }`.
- First run a role is seen eligible: record `approved_at` as now, `nudged: false`. Say nothing. The clock starts when the role is both approved AND resume-ready, because before the resume is ready there is nothing to submit.
- Each later run: if `nudged` is false and more than 60 minutes have passed since `approved_at`, send the "Stalled approval nudge" message from `references/buyer-messages.md` with the role's real title and company. Set `nudged: true`.
- Never nudge twice for the same approval. If the role leaves `up_next` (applied, declined, held), delete its entry so a future re-approval starts a fresh clock.
- Quiet hours and Sundays apply: a role that crosses the hour overnight or on Sunday gets its nudge at the next active run, not off-hours.

## Second state source: the inbox

The inbox is a stream, not a state machine. The watchdog turns it into state with a high-water mark, and it implements the inbox-watch skill's "immediate interrupt" rule, which until now had no mechanism.

### Mailbox rule

- Watch the dedicated job-search mailbox ONLY: the address in `config.json` under `job_search_email`, matched against the linked Gmail accounts. Never any other mailbox.
- If `job_search_email` is not set in config.json, or no linked Gmail account matches it, skip the inbox leg silently. Do not fall back to another mailbox. Ever.

### Watermark

- `inbox-watch-state.json` in the kit root: `{ "last_seen_internal_date": <ms epoch>, "recent_ids": ["<gmail-id>", ...] }`.
- First run: record the newest message's internalDate and the latest ~20 IDs. Say nothing.

### Each run

1. List messages in the job-search mailbox only, newest first: `users messages list` with `q=newer_than:1d`, `maxResults=20`, on the matched `--account`.
2. For each message with internalDate newer than the watermark and an ID not in recent_ids, fetch subject/sender/snippet (`users messages get`, `format=metadata`) and classify per the inbox-watch triage buckets (read `skills/inbox-watch/SKILL.md`).
3. Interrupt tier ONLY, interview request or offer: ping immediately with who, what role, what they are asking for, and a drafted reply for the buyer's yes. When in doubt, stay silent; the briefs catch the rest.
4. Everything else: silent. The briefs do full triage on their own schedule. This watermark is the watchdog's private state; the briefs never read it.
5. Advance the watermark past everything observed (update last_seen_internal_date, keep the latest ~20 IDs).

### Silence rules

- Same quiet hours as the hub watch. An interview request at 2am pings at the 7am run. Sundays stay silent per the buyer's standing rule.

## Scope note

This watch covers hub role states and the job-search inbox. It does not watch new roles landing in the hub (the morning brief announces those), holds, or settings changes. Every ping must earn its place: the buyer needs to know or do something right now.
