---
name: evening-brief
version: "1.1.0"
description: "The end-of-day brief. Reports what was submitted today with receipt states, surfaces what needs the buyer tonight, previews tomorrow, and closes the loop until morning."
---

# Evening Brief

Run every evening (~6pm buyer time, `brief_times.evening` in config.json).
This brief MUST be installed as a real scheduled job: an evening brief that lives only in this skill is a defect, same as the scan schedule. On the buyer's work-free days it stays silent and does not run.
This is the close of the working day: short, warm, complete. A 3-minute read.
Voice follows `references/buyer-voice.md`: plain words, no system internals.

## Step 1: Sweep the day's inbox first

Run the inbox-watch triage over everything since the morning brief
(Inbox and Sent). File confirmations, log rejections, flag recruiter
outreach and interview requests. Update receipt states before you write
a word of the brief: the brief reports verified states, never guesses.

## Step 2: Gather the day's facts

- Applications submitted today, each with its receipt state
  (confirmed / waiting on confirmation / needs attention).
- Approvals the buyer gave that are still being worked (tailoring in
  progress, staged but not submitted).
- Interviews scheduled, completed, or awaiting confirmation.
- Recruiter messages needing a reply, with your drafted reply attached
  for their yes.
- Roles still unreviewed, with the count and the oldest one named.

## Step 3: Write the brief

Four sections, in this order, each one short:

1. **Today.** What went out and where it stands. One line per
   application: company, role, receipt state in plain words
   ("confirmed", "waiting to hear back"). Wins first.
2. **Needs you tonight.** Only things the buyer alone can do:
   a reply to approve, an interview time to pick, roles still
   unreviewed. Each with its options right there. If nothing needs
   them, say so: "Nothing needs you tonight."
3. **Interviews.** Any scheduled or pending, with the next step and
   its time. If one is tomorrow, point at the prep: "Your prep for
   tomorrow's 10am is ready in the hub."
4. **Tomorrow.** One line: when the morning brief lands and what it
   will carry. Always end here: "Your morning brief lands at 8."

## Rules

- The brief is the report, not the work. All triage, filing, and
  receipt verification happen before the first line is written.
- Never re-ask a decision the buyer already made today. If they
  approved 4 roles this morning, the brief says what happened to
  those 4, not "have you decided?"
- An interview request that arrived during the day was already
  flagged the moment it arrived (highest-priority interrupt). The
  brief confirms its state, it does not break the news.
- Keep it to what changed today. The hub holds the full picture;
  the brief links to it once.
- Use the message templates in `references/buyer-messages.md` for
  submission, receipt, and interview-update wording. Do not invent
  new phrasing.

## State changes

- `applied` -> `interviewing` when an interview is confirmed.
- `applied` -> `decision` or `interviewing` -> `decision` when an offer
  or final rejection lands.
- Roles the buyer approves tonight move from New to Up Next and enter
  the application queue (tailored and submitted when auto-apply is on,
  staged at ready when it is off).
