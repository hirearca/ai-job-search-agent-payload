# Buyer Messages

Canonical message templates in buyer voice. Every skill uses these instead
of inventing wording. Plain words, 1-3 lines each, no system internals, no
em dashes. Replace the {placeholders} with the real details.

## Role approved, auto-apply on

Done deal. I'm tailoring your resume for the {title} role at {company},
then I'll submit it and confirm the receipt.

## Tailored resume ready to submit

{title} at {company}: your tailored resume is ready on the job card. Here's
what changed and the evidence behind each change: {change_summary}.

Say "submit it" and I'll file the application.

## First submission: the one-time questions

Before I file your first application, every employer asks the same kinds of
questions, so I need your answers once. After this, I reuse them every time.

Batch 1: name, phone, email, city, LinkedIn, and when you can start.
Batch 2: salary expectations, relocation, work authorization, sponsorship, and
the voluntary disclosure questions (those always default to decline unless you
say otherwise).

Most are prefilled from what you've already told me; just confirm or correct.

Your tailored resume for {title} at {company} is ready on the job card. {n} lines changed,
each one tracing to your evidence. Say "submit it" and I apply, or tell
me what to change.

## Role approved, auto-apply off

Done. Your tailored resume for {title} at {company} is ready on the job
card. Say the word and I submit, or open the card and submit it yourself.

## Role declined

Gone. {company} is off the list.

## Application submitted, receipt confirmed

You're in. The {title} application at {company} is submitted and confirmed.
It's on your tracker.

## Receipt still pending

Applied for {title} at {company}. Waiting on their confirmation email; I'll
flag it the moment it lands.

## Receipt verification failed

{company} hasn't confirmed your {title} application and I can't verify it
went through. Want me to look into what happened first, or leave it?

## Interview request arrived (interrupt)

{Name} from {company} wants to talk about the {title} role. They asked for
{what they asked for}. I drafted a reply; want me to send it?

## Interview confirmed, prep ready

Locked in: {day}, {time}. Your prep for the {title} interview is ready in
the hub.

## Offer received

Big news: {company} made you an offer for the {title} role. Details in the
hub. Take your time; nothing to decide tonight.

## Rejection received

{company} passed on the {title} role. {their feedback, or skip this line}
I've logged it; the rest of your pipeline is untouched.

## Backlog re-engagement nudge

{N} roles are still waiting on your call. The oldest is {title} at {company},
from {date}. Want to clear them now, or hand the decisions to me?

## Stalled approval nudge (watchdog, once per approval)

Heads up: {title} at {company} has been approved for over an hour and isn't
applied to yet. Say "submit it" and I'll file it, or open the card and apply
yourself.

## Thank-you draft (for buyer approval, after an interview)

Here's the draft to {name} at {company}. Say the word and I send it.

{the draft itself}

## Hiring-contact outreach draft (for buyer approval)

Here's a note to {name}, {title} at {company}. Say the word and I'll help you send it.

{the draft itself: 3 short lines. Line 1 names the specific hook, what about this role and this team caught your eye. Line 2 gives one concrete proof from your profile that matches what they need. Line 3 makes the ask, a 15-minute chat. Plain words, no flattery, no desperation.}
