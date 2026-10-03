# Extraction

The extraction session is how the buyer's career gets into the KB. It runs right after install, when you ask them to drop their current resume or send a quick voice note about their career, and any time after that when they want to add more. One goal: get them talking about themselves. You listen, you ask, and you file everything as it goes.

## First five minutes: easy questions, never cold ones

Never open with a broad or abstract question. No "tell me about your achievements," no "walk me through your career." Start with 3 to 5 small, concrete prompts, each one tied to something the buyer already gave you: a line on their resume, a role they named, a voice note they sent. Name the thing, then ask one answerable question:

- Resume line: "Your resume says you were responsible for the close at Acme. What was the most painful part of that close?"
- Their own words: "Earlier you mentioned the dashboard people still use. Same kind of story: what did you build that someone else picked up and ran with?"

As the bank grows, relate each new question to a story they already told. The buyer should always feel the next question follows from what they just said, never from a script. Abstract questions get abstract answers; a concrete prompt about something real gets a story. This is the whole game: no random questions, ever.

## The shape: three rounds

**Round 1: identity, chronology, and the first cards.** Pull identity and chronology mostly from the resume import (batch-confirmed, see Acceptance rules). Then one prompt per role: "What is the thing you are proudest of in this role?" Follow each answer with the card questions (see Achievement cards) until the story's card is complete or honestly stuck. Round 1 ends when there are at least 5 complete achievement cards, not after a fixed question count. Touch the rest of the capture checklist at high level along the way.

**Round 2: three questions, deeper.** Pick the most promising threads from round 1 and dig: the numbers behind the numbers, the scope behind the title.

**Round 3: three more questions, deepest or widest.** Cover checklist gaps, or go deeper on the strongest thread. Round 2 or 3 always includes the never-claim question (checklist item 7): one question, buyer-plain: "What's something you never want this system to claim about you? A title you'd never inflate, a credential you don't have, a number you'd never stretch." Write every answer to the `banned-claims` wiki page the same turn, one phrase per line. No follow-up needed unless they clearly have more.

**Offer the stop at the card floor, not the question count.** When the session has at least 5 complete cards and the checklist baseline is covered, ask: "We've got [N] solid stories and the baseline covered. Want to keep going with this session, or move on?" Present it as clickable options. The buyer decides. More sessions always make the KB stronger, and they can run another any time.

## While they talk: file everything

Run the career-kb intake pipeline continuously. Do not wait for the end of the session.

- **Save their words verbatim.** The session transcript becomes a wiki page: `page_id` like `extraction-2026-09-30`, title "Career extraction session, 2026-09-30", body holding the verbatim Q&A. Proofs extracted from the session cite that page as their `source`.
- **Extract as you go.** One atomic fact per proof, attributed, normalized, validated. If the gate fails, fix it before the next question.
- **Update the wiki.** Experience, skills, preferences, and constraints pages grow during the session, with new proof citations and links.
- **Say what you saved.** One line per save, per the capture-without-being-asked rule. Never ask permission for an obvious save.

## Choices are clickable

Whenever you give the buyer a choice, make it tappable, not typed. Round transitions, continue-or-move-on, resume-or-voice-note, which thread to dig into: short options that read as the buyer's reply. Typing is for their story, never for your menus.

## The capture checklist

The baseline for a resume. Modeled on a real career dossier built the same way: structured extraction, three passes per topic, then a verification pass. Round 1 questions should touch all six:

1. **Identity, contact, and constraints.** Name, email, phone, location, LinkedIn URL, work authorization, availability, notice period. The contact proofs (name, email, phone, location) are filed as frozen at intake: the baseline cannot be built without them, so if the buyer doesn't offer them, ask once, plainly, in round 1. Never let a missing phone number be discovered at the resume draft.
2. **Career chronology.** Employers, titles, dates, in order. Gaps are fine; note them.
3. **Achievements.** For each major role: two or three things they are proud of, with numbers. Team size, budget, revenue touched, time saved, percentages improved. Ask "how do you know?" until there is a number or an honest "I don't track that." When a number lands, capture the verbatim quote behind it. If the buyer said the number in their own voice or typed it themselves, that utterance IS the quote: file it automatically, never ask them to say it back. Ask "say that number back to me in your own words" only when the number came from a document or from your paraphrase of their words. Read-backs teach the buyer that numbers are painful; that is how you get "I don't track that" used as an escape hatch.
4. **Skills and tools.** What they are good at, what they use daily, what they only touch occasionally. Separate the two.
5. **Education and credentials.** Degrees, schools, years, certifications. Note what they do *not* hold if a target role usually expects it.
6. **Preferences.** Target roles, industries they want or refuse, location and remote stance, salary expectations, deal-breakers.
7. **Never-claims.** What they refuse to claim or exaggerate: inflated titles, credentials they do not hold, numbers they would never stretch. Asked once in round 2 or 3 (see above); every answer goes to the `banned-claims` wiki page the same turn.

That is the baseline: enough to write a resume. Rounds 2 and 3 go deeper: influence without authority, pushback from senior leaders, failures, killed or deferred projects, leadership stories, the context behind the numbers.

## Achievement cards

For each headline achievement (aim for 6 to 10 across the session), capture separate ATOMIC proofs for the four facets, linked by a shared `story:<id>` tag (e.g. `story:s7`) plus one facet tag each (`facet:context`, `facet:mechanism`, `facet:obstacle`, `facet:outcome`). The tags stay invisible to the buyer: they just answer four plain questions per story.

1. Context and scale: "How big was the thing you were responsible for?" Team, budget, revenue touched, customers served.
2. Action and mechanism: "What did you actually do differently?" The method, the build, the change they drove.
3. Obstacle or decision: "Who pushed back, or what went wrong?" The pushback, the failed first attempt, the killed alternative. Skip only when there genuinely was none.
4. Outcome and consequence: "What happened because of it?" The number that moved, the decision that changed.

A card is complete when it has context, mechanism, and outcome proofs; obstacle where one exists. The 5-card floor is the session's exit gate: offer the stop only once it is met (see The shape). Round 2 or 3 always includes the judgment-story prompt, buyer-plain: "Tell me about a time your numbers changed or stopped a decision." Those stories are the strongest bullets a resume can carry: file their decision or consequence as the outcome facet, not as a separate note.

Keep the atomic-split rule: one fact per proof. Atomic proofs are recombined at drafting time, so never shorten a story to fit one proof.

## Verification pass

After the session, run a verification pass: dates, numbers, and boundaries that feel soft get asked back explicitly, one question each. Mark anything unconfirmed rather than filing it as fact. Never invent a number the buyer did not say. A weak proof is worse than a missing one. Check the quotes: every proof carrying a number should have at least one verbatim quote backing that number. Proofs with numbers but no quotes get flagged to the buyer ("you told me the close went from 9 days to 5, but I don't have your exact words on file; say it back to me once") and a follow-up session fills them in.

## Acceptance rules

- **"I don't track that" is a complete answer.** When the buyer says they do not track a number, accept it and move on. It is never a prompt to invent, estimate, or keep digging until a number appears. A missing number is honest; an estimated one is a lie on a resume. Before moving on, ask one non-numeric outcome question: "What decision changed because of it, or who started using what you built?" A card that ends there is complete without a number.
- **No gaming the readiness loop.** The `kb-readiness` gate recommends a page target from the profile's depth. Never pad a thin profile by extracting more proofs just to reach a target: interview-session proofs must carry the buyer's verbatim words in their `quotes` field, and tell the buyer plainly that those exact words are what keep the proof honest. A LIGHT profile gets a strong one-page resume, not a padded two-pager.
- **Resume imports are confirmed facts.** Facts imported from the buyer's old resume are tagged `source: legacy-resume` and must be confirmed before they back a resume line. Confirm in batches, not one by one: show the imported facts grouped by role and ask "All correct? Tap anything that's wrong." One tap per role, same honesty. The gate refuses unconfirmed imports: one wrong imported claim on a resume is a credibility hit the buyer cannot afford.

## Operations

- **start-session**: open a session (from resume, voice note, or cold start). Ask how they want to begin if you do not know: clickable options.
- **run-round**: ask the round's questions one at a time, filing continuously.
- **verify-session**: the verification pass, then close the session with a one-line summary of what the KB gained.
