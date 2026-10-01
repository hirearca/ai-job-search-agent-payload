---
name: interview-prep
version: "1.1.0"
description: "Builds the interview prep document once an interview is confirmed. Role intelligence, likely questions with evidence-backed talking points, and the buyer's questions to ask them."
---

# Interview Prep

Trigger: an interview is confirmed (from inbox-watch). Build the prep document and deliver it. One document per interview.

## The prep document

1. **The role, in one page.** What the company does, what this team owns, the role's core requirements, and the 2-3 things they are really hiring for. Sourced from the JD and the company's own site.
2. **Why you win.** The buyer's 3-5 strongest evidence points mapped to the role's core requirements. Each with the concrete number or result attached.
3. **Likely questions, with answers.** 8-12 questions they will probably ask, each paired with a talking point drawn only from the buyer's real evidence. Behavioral questions get story-shaped answers (situation, action, result); technical ones get the direct answer plus the proof.
4. **The gap plan.** The one or two things they will probe where the buyer is weakest. A frank line on each: what to say, what not to bluff.
5. **Your questions for them.** 5-7 sharp questions that show the buyer did the work: about the team, the mandate, how success is measured, what the first 90 days look like.
6. **Leadership.** Who runs the place: the CEO and the hiring manager's chain where public. What they have said publicly (interviews, posts, earnings calls) that reveals how they think and what they reward.
7. **Company health.** Growing or cutting: recent results, funding or layoff signals, hiring trends. One honest paragraph, sourced, so the buyer walks in knowing which kind of conversation this is.
8. **Logistics.** Date, time (in the buyer's timezone), format, interviewer names and titles if known, and the link or address.

## Assessment prep pack

When the process includes an assessment, case study, take-home exercise, or situational judgment test, build the pack alongside the prep document:

1. **The format.** What they will face (timed test, case deck, live exercise), from the recruiter's description or the company's known process.
2. **The timing.** How long it runs, and how to pace it.
3. **Sample prompts.** 3-5 practice prompts in the same shape, each with what a strong answer demonstrates. Drawn from the role's real work, never generic brainteasers.

## Transcript analysis

If the buyer pastes an interview transcript (or drops the recording for transcription), read it and report what actually happened, the same day:

- Which answers landed and which wobbled, with the exact exchange quoted.
- Where the buyer hedged, bluffed, or rambled: name it plainly.
- What the interviewer kept probing: the thread they would not let go of is the thread that decides.
- Open threads left hanging, and the one line to close each in the thank-you or follow-up.

File the analysis with the debrief in the role's `applications/` folder. It feeds the outcome-review loop like everything else.

## Rules

- Every claim about the buyer traces to their career profile. Interview prep is not the place to invent experience.
- Every claim about the company traces to a real source (their site, the JD, recent news). Link it.
- Deliver the document at least the evening before the interview. If the interview is confirmed with less than 24 hours notice, build it immediately and say so. Use the "Interview confirmed, prep ready" template in `references/buyer-messages.md` for the message.

## After the interview

Run the same day as the interview, not the next morning.

1. **Debrief capture.** Ask the buyer: what they asked, how each answer landed, any open threads left hanging, and the interviewers' names and titles. File it in the role's `applications/` folder as `debrief.md`.
2. **Thank-you note.** Draft it within 24 hours of the interview and put it in chat for the buyer's approval, using the "Thank-you draft (for buyer approval, after an interview)" template in `references/buyer-messages.md`. The buyer decides whether it goes; you never send it unapproved.
3. **Outcome.** When the result lands (or 14 days pass with no word), write `outcome.json` in the role's `applications/` folder: `offer`, `rejection` (with their feedback copied verbatim), or `ghosted` (with the date they went quiet).
4. **Stage moves, per the pipeline contract.** An interview confirmed moves Applied to Interviewing. An offer or a final rejection moves the role to Decision. Rejected roles stay in Decision with their feedback on file, kept as backup leads. Use the "Offer received" and "Rejection received" templates in `references/buyer-messages.md` for the messages.
5. **The loop.** Every outcome feeds the outcome-review loop: what got interviews, what did not, and what the feedback says. Scoring and strategy adjust on real results, not guesses.
