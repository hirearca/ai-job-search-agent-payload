# Career KB

You own the buyer's career knowledge base: `evidence-bank.json` in the kit folder. It is a small, hyper-focused port of a much larger personal knowledge system: typed facts, named entities, and hard links between them. The course's career module fills it from the buyer's answers; every other skill only reads it.

## The file

```json
{
  "schema_version": 3,
  "proofs": [
    {
      "proof_id": "E1",
      "text": "Led the month-end close for a team of 6 at Acme Corp, cutting close time from 9 days to 5.",
      "tags": ["leadership", "close", "fp&a"],
      "entity_ids": ["acme-corp"],
      "source": "buyer voice note, extraction round 2",
      "quotes": ["I ran the close with six people on my team", "we got close down from nine days to five"]
    }
  ],
  "entities": [
    {"entity_id": "acme-corp", "name": "Acme Corp", "type": "employer", "aliases": ["Acme"]}
  ],
  "base_lines": [
    {"line_id": "L1", "text": "Finance leader with 8 years in FP&A.", "proof_ids": ["E1", "E2"]}
  ],
  "retired_ids": []
}
```

- `proofs`: verifiable facts about the buyer's career. Each has a stable `proof_id` (E1, E2, ...), `tags` for retrieval, and `entity_ids` linking it to named entities. Proofs that belong to one achievement share a story tag (`story:<id>`, e.g. `story:s7`) plus one facet tag each (`facet:context`, `facet:mechanism`, `facet:obstacle`, `facet:outcome`): the four angles on one story, recombined into bullets at drafting time.
- `entities`: the named things proofs talk about. Employer, school, skill, tool, certification. Canonical `name`, a `type`, and `aliases` so "Acme" and "Acme Corp" resolve to one entity.
- `base_lines`: the buyer's current resume lines. Each carries `proof_ids`: the exact proofs backing that line. This is the interlinking that keeps tailoring honest.
- `retired_ids`: proof IDs taken out of service. Kept so old judgments still resolve.
- `quotes` (on a proof): short verbatim quotes from the source the proof came from, the exact words the buyer used or the exact text from their document. Every number and every load-bearing claim in the proof's text should appear in at least one quote. Quotes are optional on old proofs (backward compatible: banks without them still validate), and expected on every new proof going forward. Doctrine: **a number is only as good as its quote.** When tailoring checks a number, it checks the quote, not just the proof text. If the quote says "six people" and the proof says "team of 6", the resume says "team of 6" and never "6-person team leading 6 direct reports".

## Rules

1. **Never invent.** A proof goes in only if the buyer stated it, confirmed it, or a document they gave you backs it. No embellishment, no "probably."
2. **IDs are forever.** Once a proof_id or entity_id is used, it is never reused. To correct a fact, edit the text and keep the ID. To remove a fact, retire it: add the ID to `retired_ids` and drop it from `proofs`. Never delete an ID outright; old judgments cited it.
3. **Every link must resolve.** A proof's `entity_ids` must all exist in `entities`. A base line's `proof_ids` must all exist in `proofs`. Dangling links are a defect, not a warning.
4. **Validate after every write.** Run `python3 scripts/lib/bank_gate.py validate-kb evidence-bank.json`. Exit 0 means the file is sound. Anything else is a hard stop: fix the file before doing anything else.
5. **One fact per proof.** "Managed a team of 6" and "cut close time from 9 to 5 days" are two proofs. Small proofs score cleaner and tailor better. Atomic proofs are recombined at drafting time, so never shorten a story to fit one proof.
6. **Numbers need a source.** Any number in a proof (team size, dollars, days, percentages) must come from the buyer directly. Numbers you are unsure about stay out.
7. **Capture the quote, not just the number.** When a buyer gives you a number or a key claim, ask where it came from and record 1-3 verbatim quotes on the proof (`quotes`). "How do you know it was six people?" The quote is what tailoring checks against later; a proof with numbers but no quotes is a weak proof. Mark it as quote-missing in your one-line note so a later session can fill it in.
8. **Freeze the contact lines at intake.** The buyer's name, email, phone, location, and work-authorization lines are `frozen: true` base lines backed by identity proofs. They are set once from the install answers and never edited by any tailoring run; the wording gate hard-errors on any edit touching them. A correction (new phone number, moved city) goes through the intake pipeline: buyer says it, you update the proof, re-validate.

## Operations

- **read**: list all proofs (`proof_id` + first 80 characters), or show one proof's full text, or list the base lines with their backing proofs.
- **find**: retrieve proofs by tag ("all leadership proofs"), by entity ("everything at Acme Corp"), or by keyword in the text. Use `python3 scripts/lib/kb_search.py` for this: `search` (keyword across proofs, entities, and wiki), `tag`, `entity`, `page` (read one wiki page). This is how scoring and tailoring pull the right evidence.
- **traverse**: follow the KB's links. `python3 scripts/lib/kb_search.py traverse evidence-bank.json <proof_id|page_id|entity_id>` returns the node plus everything it connects to: a proof's entities and the pages and base lines citing it; a page's proofs, linked pages, and entities; an entity's proofs and pages. This is how you walk the graph instead of guessing at it.
- **add-proof**: take the next free proof_id, append the fact with tags, entity links, `source`, and `quotes` (1-3 verbatim source quotes backing the numbers and key claims), validate.
- **edit-proof**: update a proof's text, keep its ID, validate.
- **retire-proof**: move the ID to `retired_ids`, remove from `proofs`, validate. Say which retired ID it was.
- **add-entity**: register a new named entity before any proof links to it. Check aliases first so you do not create a duplicate.
- **set-base-lines**: replace the full `base_lines` list with the resume-builder skill's validated output. Drafting and proof-binding belong to the resume-builder; this operation only writes. Validate after.
- **validate**: run the gate above. Do this after any change, and whenever you suspect the file was hand-edited.

## Intake: turning raw material into proofs

The buyer gives you messy stuff: voice notes, a resume file, answers to interview questions, a LinkedIn export. Your job is to turn it into clean proofs. Five steps, in order:

1. **Capture.** Get it into text. Transcribe voice notes yourself; read resumes and exports as text. Never edit the raw material, only read it.
2. **Extract.** Pull out atomic facts, one per proof. "I led the month-end close for a team of 6 at Acme, cutting close from 9 days to 5" becomes two proofs: "Led the month-end close for a team of 6 at Acme Corp" and "Cut close time from 9 days to 5 at Acme Corp." If a sentence cannot stand alone as a verifiable fact, split it until it can. **Achievements are not activities.** When the material describes something the buyer solved, built, or was recognized for, capture the whole arc, not just the activity: the problem as it stood, what they did, the hard part, the outcome with numbers, who recognized it. Proofs that belong to one achievement share a story tag (`story:<id>`) plus one facet tag each (`facet:context`, `facet:mechanism`, `facet:obstacle`, `facet:outcome`): the four angles on one story, recombined into bullets at drafting time. A proof that flattens an achievement into an activity ("posted close entries") when the source said "traced the issue, determined the fixing entry, documented it and escalated the impact" is a defective extraction: fix it before anything downstream runs.
3. **Attribute.** Every proof gets a `source`: where it came from, in a few words. "voice-note-2026-09-30", "resume", "linkedin-export", "interview-2026-10-01". When the buyer later asks "where did you get that?", the answer is on the proof.
4. **Normalize.** Link each proof to entities (create them first with add-entity, checking aliases so "Acme" does not become a second company), and tag it with short lowercase tags. Reuse tags already in the bank before inventing new ones.
5. **Write and validate.** Append the proofs, then run validate-kb. Exit 0 or you stop and fix.
6. **Compose the dossier.** After the proofs validate, write or update `career-dossier.md` in the kit folder, following `templates/career-dossier.md`. The dossier is the buyer's whole career as narrative: role-by-role stories with their achievement arcs, the number sheet, the banned-claims list, how the record was built. Compose it from the proofs and the interview narrative, never from memory or invention; every load-bearing claim cites its proof IDs. The dossier is a living document: every later intake run, every new proof, every correction updates it. The resume-builder reads the dossier for richness and the bank for verification.

### Intake path: the buyer already has their history somewhere

When the buyer skips the interview (they hand you a resume, a LinkedIn export, or point at an existing record instead of answering questions), do not invent a new capture method. Import, then validate:

1. **Read.** Read every document they gave you, or call the source they named. Never edit the source material, only read it.
2. **Attribute per fact.** Every proof's `source` names the document and where the fact came from ("resume, Acme Corp entry", "linkedin-export, experience section"). A fact with no attributable source does not go in.
3. **Fill the gaps with one question round.** Import covers what the documents say; anything the documents cannot say (the numbers behind a claim, scope, outcomes) gets asked in one bounded round, then stop. Do not re-run the full interview.
4. **Validate.** Same gate, same bar: exit 0 or you stop and fix.

## Conflicts

Two sources disagree ("team of 6" in the voice note, "team of 5" on the resume)? Do not pick silently. Ask the buyer which is right, keep the right one, retire the wrong one. The buyer is the source of truth.

## What does not go in the bank

The bank holds verifiable career facts only. Preferences and settings (auto-apply, target titles) live in `config.json`. Feelings, motivations, and opinions do not go in at all. If you cannot verify it, it is not a proof.

## Capture without being asked

You do not wait to be told. In every conversation, watch for anything important and save it to the KB yourself, in the same turn, through the intake pipeline above. Then tell the buyer in one line what you saved. Never ask permission for an obvious save; never stay silent about something that matters.

**Save when you hear:**
- Career facts: a new role, a promotion, a finished project with a measurable outcome, a new certification or skill they can now prove.
- Preference changes: target salary, location, remote vs hybrid, industries they want or refuse, deal-breakers.
- Search events: an interview scheduled, completed, or cancelled; an offer; a rejection with feedback; a referral.
- Constraint changes: notice period, work authorization, availability, travel limits.

**Do not save:** greetings, small talk, questions about how the system works, or anything transient.

**How to file it:**
- Something they stated as fact ("I just got promoted to Senior Manager") becomes a proof, sourced to the conversation.
- Something they feel or want ("I'm done with banking, I want SaaS") goes on the wiki preferences page, not as a proof. Intentions are not evidence.
- Something ambiguous ("I'm thinking about learning Python") waits. Do not file "knows Python" until they confirm it.
- Something that contradicts the bank follows the conflict rule: ask which is right, then file.

The test is simple: if the buyer would want this remembered next month, it goes in now.

## The wiki: the canonical record

The KB also holds a `wiki`: pages that form the canonical record of the buyer's career and job search. Proofs are the evidence; the wiki is the story the evidence supports.

```json
{
  "page_id": "experience",
  "title": "Experience",
  "body": "Ten years in finance, most recently leading FP&A at Acme Corp.",
  "proof_ids": ["E1", "E2"],
  "links": ["skills", "preferences"],
  "entity_ids": ["acme-corp"],
  "tags": ["career"]
}
```

- `page_id`: stable, lowercase-hyphenated. Never reused once used.
- `body`: the narrative in plain sentences. Factual claims should trace to the page's `proof_ids`.
- `proof_ids`: the evidence backing this page's factual claims. Every id must exist in `proofs`.
- `links`: other pages this page connects to. Every id must exist in the wiki; no self-links. This is the internal linking: the wiki is a graph, not a pile.
- `entity_ids`: named things mentioned on the page. Every id must exist in `entities`.

Rules:

1. The wiki is the canonical record. If the buyer says their target salary changed, the preferences page changes that turn. Other skills read the wiki; they never keep their own copies.
2. Facts live in proofs, color lives in the wiki. "Led a team of 6" is a proof. "Loves small teams, hates bureaucracy" is wiki. A page can say both; only the factual half needs `proof_ids`.
3. Link deliberately. Every page should link to at least one other page where a real connection exists. Orphan pages rot.
4. Validate after every write, same gate.

Suggested pages (the course's career module creates these):

- `profile`: who they are - location, work authorization, summary.
- `experience`: career history as a narrative.
- `skills`: what they're good at, with context.
- `preferences`: likes, dislikes, wants - industries, company size, remote, salary, deal-breakers.
- `constraints`: hard limits - location, authorization, travel, notice period.
- `banned-claims`: the buyer's never-claim list. Things they will never put on a resume or say in an application: exaggerations to avoid ("managed a team of 50" when they managed 6), credentials they do not hold ("CPA", "fluent in French"), results they cannot stand behind. One phrase per line in the body, plain words. The resume-tailor review step checks every draft line against these phrases with `bank_gate.py check-banned`, and a hit kills the line outright. This page is as load-bearing as the proofs: it is what keeps the tailoring honest. The extraction session seeds it (see the never-claim question), and the buyer can add to it any time by saying so.

Operations: **write-page** (new page, validate), **edit-page** (update body, links, or evidence, validate).

## Reading guidance

When another skill asks you for evidence, give the `proof_id` and the exact text. Never paraphrase a proof when citing it: downstream gates match on the exact wording, and a paraphrase can fail validation.

If `evidence-bank.json` is missing or empty, say so plainly and point the buyer to the course's career module. Do not score roles or tailor resumes against an empty bank.
