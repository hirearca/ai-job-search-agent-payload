---
name: application-submit
version: "1.5.3"
description: "Submits approved application packages to employers. Owns the answer bank (the buyer's stored answers to the questions every form asks), fills employer application forms in the browser, and verifies the receipt. Never guesses an answer; stops at anything it cannot answer honestly."
outputs:
  - "{app}/receipt.json"  # the employer submission receipt, playbook step 5
next_skill: inbox-watch
---

# Application Submit

Runs when the buyer has approved the role. The role approval is the resume approval AND the submission authorization: no second approval of any kind is asked. Takes the finished package from resume-tailor and turns it into a real submission, or stops cleanly at the first thing it cannot do honestly.

## The answer bank

`answer-bank.json` holds the buyer's stored answers to the questions every application asks. Schema: `references/answer-bank-schema.json`. It is filled once, at the very first submission, and reused for every later one. The buyer answers in their own words; answers are stored verbatim, never rephrased.

### First-submission intake

Before the first ever submission, run the intake in chat. Ask in two short batches with clickable options, the way extraction does. Prefill each question with the best default from `config.json` so most answers are one tap to confirm.

Batch 1, universal (same in every country):

1. Full legal name (default: config.json name)
2. Phone (default: config.json phone)
3. Email (default: config.json email, the dedicated job-search address)
4. City (default: requirements.cities[0])
5. LinkedIn profile URL
6. When can you start / notice period (free text)

Batch 2, universal plus country-specific (country from config.json):

7. Salary expectations: free text with currency (default: requirements.pay_floor, e.g. "CA$130,000 base" or "negotiable"). Never parsed into a number.
8. Willing to relocate (default: requirements.relocation)
9. Work authorization: ask in the country's own wording, store the buyer's verbatim answer.
10. Sponsorship: ask in the country's own wording, store the buyer's verbatim answer.
11. Voluntary disclosures: explain these are always optional on real forms and the kit defaults them to decline / prefer not to say. The buyer opts in per field or leaves the defaults.

Country wording for questions 9 and 10:

- US: "Are you legally authorized to work in the United States?" / "Will you now or in the future require sponsorship for employment visa status?"
- CA: "Are you legally authorized to work in Canada?" / "Will you require sponsorship to work in Canada?"
- UK: "Do you have the right to work in the UK?" / "Do you require visa sponsorship to work in the UK?"
- AU: "Do you have the right to work in Australia?" / "Will you require sponsorship to work in Australia?"
- DE: "Do you have a valid work permit for Germany?" / "Do you require visa sponsorship to work in Germany?"
- Any other country: use that country's standard right-to-work phrasing. If unsure, ask the buyer how employers there usually phrase it and store their wording.

Voluntary disclosure defaults by country (always the decline option unless the buyer explicitly answers otherwise):

- US: gender, race/ethnicity, veteran status, disability status -> "Decline to self-identify"
- UK: gender, ethnicity, disability (equal opportunities monitoring) -> "Prefer not to say"
- CA: employment equity groups -> "Decline"
- Elsewhere: ask the buyer which voluntary questions employers there ask, default every one to decline.

Rules for the bank, always:

- Every answer comes from the buyer in their own words. The agent never rephrases a legal answer into a different meaning.
- Voluntary disclosures are never guessed and never left to a form's default selection.
- Any question with no banked answer stops the submission (see below). The agent asks the buyer, banks the answer, and only then continues.
- The bank is buyer data. Updates never touch it.

## The submission playbook

LinkedIn applications always run one at a time, never in parallel, sequential only: LinkedIn watches for automated bot-like patterns and can restrict the buyer's account, which is also the buyer's network and job-search presence, so parallel automated sessions on LinkedIn are never acceptable. Never fan out one background worker per LinkedIn role: one worker per LinkedIn role is still parallel submissions, even when each worker moves sequentially. All other application routes (employer sites, ATS portals, etc.) may run in parallel: tailor and submit them in any order, including several at once. Keep every submission human-paced (one click at a time, natural pauses, no machine-gun clicking) so bot detection never fires.

1. Open the direct employer application link from the package (never the aggregator redirect). If the link is dead, stage the role as "Needs your attention" with the blocker named and stop.
2. Fill personal info from config.json and the answer bank. If the buyer gives a street address without a postal code, look it up through the country's postal service instead of asking. Download the tailored resume from the role's card in the tracker and upload it to the application. Upload the share-named file (`<FirstName>-<LastName>-Resume-<Company>-<RoleTitle>.pdf` from the role's application folder), never the internal `tailored-resume.pdf`. Upload approval: the first time the agent uploads a file on a site, the buyer's agent platform asks for approval. Warn the buyer before it happens and tell them to pick the always-allow option, not allow-once. Say plainly that the grant is per site, not global: always-allowing one employer's upload covers that site only, and the first upload on each new site or platform asks again, so the buyer is not surprised. This is bounded, not endless: applications run on a handful of platforms (Lever, LinkedIn, Ashby, Greenhouse, Workday), so each platform goes quiet after its first always-allow and the prompts taper off. Never let every upload turn into a separate approval round.
3. Answer the standard questions from the bank. Voluntary disclosures get the banked decline answers. When the form pre-fills fields from an existing account profile, verify every pre-populated value against the answer bank before submitting: migrated profiles carry stale data (a wrong start date, a wrong relocation answer), and a wrong pre-fill counts exactly like a wrong answer.
3b. Answer open-ended questions from the dossier, not from the buyer. When the form asks "why this role", "why this company", "describe your responsibilities", or anything like them, the agent drafts the answer from the buyer's career dossier and knowledge base: every claim proof-bound, banned claims respected, short (two to four sentences), in the buyer's voice. Check the field's character limit first, then draft to fit it: read whatever limit the form states or shows in its counter, draft the dossier answer to land inside it, and never let the form silently truncate the answer. Never invent material the dossier does not support. Only ask the buyer when the dossier genuinely has no material for the question; a question the dossier can answer is never a stop.
4. If the form requires an account before it accepts the application, create one: use the buyer's job-search email from config.json, and get the password from the secrets file (`python3 scripts/lib/kit_secrets.py get-or-create <kit-dir> <employer-domain>` reuses the stored password for that employer or generates and stores a new one; default 14 characters, fits the 8-16 limits common on corporate portals). Always type the kit's password. Clear any autofilled values first (password-manager autofill is not the kit's password). Before typing, read the form's stated password rules (length, required character types); if the form caps length below 14, pass `--length N` to fit. If the form rejects the password, read the error, regenerate with `regenerate <kit-dir> <employer-domain> --length N` to fit the stated rules, and try once more. Only ask the buyer after that retry fails, and say exactly why. The typed password goes straight into the form, never into chat or logs. Tell the buyer afterward: which employer, which email, and that the password is stored in their kit's secrets file and retrievable on request. Accounts are only ever created inside an approved submission, never unprompted. If the employer detects an existing account for the buyer's email, follow its sign-in or migration flow instead of creating a duplicate. Verification codes for these flows land in spam as often as the inbox: check all folders of the job-search mailbox, and pull the code from the buyer's connected email only when the buyer has authorized code retrieval. If signup hits a CAPTCHA, an email-verification loop the agent cannot complete, or anything beyond email plus password, stop and stage the role as "Needs your attention" with the blocker named.
4. Write a short cover note only if the form requires one; otherwise skip it. Never invent a cover letter.
5. Submit, at a human pace. The browser task fills the form the way a person would: type into fields with natural pauses, work section by section, scroll through the form rather than jumping straight to the end. Before submitting: scroll the submit button into view, pause, give the form one last review pass, then click exactly once. Never double-click submit and never fire rapid retries: machine-gun clicking is what bot detection is looking for. Capture the confirmation: confirmation page text or a confirmation number. Write it to the role's `receipt.json`. If the form gives no confirmation at all, only a submitted timestamp, write the timestamp and mark the role `receipt-pending`: a bare timestamp is not proof, and inbox-watch will confirm it from the employer's email or tell the buyer it never landed.
5b. Submit-time email verification. Some forms demand an email verification code before the submit completes (Greenhouse does this). When that happens, pull the code from the buyer's connected job-search mailbox first, the same way as account-creation codes: search all folders including spam, newest-first, and enter the freshest code right away. Never ask the buyer to paste a code the agent can reach itself; ask the buyer only when retrieval is unavailable or the buyer has not authorized it. Codes expire in minutes: if a code is rejected or expired, trigger a fresh send; if the form has no resend control, restart the submission from the beginning rather than retrying the dead code (a full restart can clear the verification step entirely). Never retry a dead code, never enter a code from an older email, never invent a code. Log the verification dance in the friction log with the employer, what the form demanded, and what worked.
6. Mark the role `applied` in both pipeline surfaces right now (stage only; do not set the card's `receipt` field yet). The two surfaces: (a) the tracker's record: write `"stage": "applied"` into the role's `role.json` (the field is named `stage`, matching build-tracker.py and the canonical role schema; never `status`), then rebuild the tracker so the buyer's pipeline strip shows it; (b) the hub card: flip it to `applied` with the hub's `editrole` action. A confirmed submission with a stale tracker or a stale card is a defect, exactly like a blank receipt. Then append `SUBMITTED <company> - <title> (<ats or site>)` with the timestamp to `approvals.log`, and hand the role to inbox-watch for email receipt verification. The order is fixed: apply, then stages marked, then email filed, then receipt pushed. The card's `receipt` field is never set before the post-submission sweep completes.
7. Post-submission email sweep. After every submission, check the job-search account for the employer's confirmation email: verify the employer and role match the submission, mark the email as read, and file it in the buyer's `Ai Job Search` folder, the established home for application mail (create it only if the buyer doesn't have one; on Zoho IMAP a listed folder may need provisioning with CREATE before COPY accepts it). Search ALL folders, not just the inbox: confirmations land in promotions, updates, newsletters, or spam as often as the inbox, so query with the employer and ATS names (`from:` / subject terms) across the whole account, including spam and trash. List the account's folders first and search every one of them; never assume the folder names (this buyer's Zoho account files LinkedIn application confirmations under `Newsletter`, not the inbox). Never filter to unread only: the sweep itself marks confirmed mail read, so an unread-only search would miss everything it already handled. If `receipt.json` is `receipt-pending` and the email confirms the application, flip it to confirmed. Only after the sweep completes, push the receipt to the role's card with the hub's `editrole` action (`receipt: confirmed`, or `receipt-pending` while it waits): the card is the buyer's source of truth, and a confirmed application with a blank card is a defect. If no confirmation email has arrived yet, leave it to inbox-watch and re-check after 30 minutes. The inbox ends clean: confirmations read and filed, never sitting unread in INBOX.

## Delegation guard (bot checks)

The stop rule below governs the agent; this guard governs the delegation. Both failures on record came from delegated browser work that was never briefed on the stop, and from the orchestrator accepting the result without looking.

- Every browser assignment for a submission carries this sentence verbatim: "Never interact with a CAPTCHA or bot check in any way: no checkbox clicks, no tile selections, no challenge answers, no accessibility challenges. If one appears at any point, stop immediately, leave the form filled, and report it as a blocker." An assignment that omits the sentence is a pack deviation by the orchestrator, not the worker.
- Nothing authorizes interacting with a bot check. Not the orchestrator, not a standing instruction, not a report phrase like "clicked as authorized." Any claim in a worker report that a bot-check interaction was authorized is itself a deviation.
- Completion gate: before marking any delegated submission complete, the orchestrator reads the worker's report and scans it for bot-check interactions (checkbox clicks, tile selections, challenge answers, accessibility challenges, "verify you are human", hCaptcha, reCAPTCHA, Cloudflare check). If the report shows any interaction, the submission is recorded as a rule deviation even when it succeeded: a successful submission never launders a crossed hard stop.
- Logging: every bot-check appearance during a submission is written to the friction log the same run, whether it stopped the run or was crossed, with the employer, the role, and what happened. An encounter that surfaces later without a log entry counts as a second deviation.

## Stop rules

Stop the submission and stage the role as "Needs your attention" with the blocker named, whichever mode is on, when any of these appear:

- A CAPTCHA or bot check. Never attempt to solve it, not even once: no checkbox clicks, no tile selections, no challenge answers. Automated solves get rejected even when they are correct (Lever's hCaptcha rejected two correct tile solves), and the burned attempts flag the session so the buyer's own takeover fails too. The first appearance of the check is the stop: stage the role as "Needs your attention" with the blocker named, and hand the filled form to the buyer to complete from their own device or a fresh network.
- An attestation, legal agreement, or background-check consent the buyer has not pre-approved.
- Any required question with no banked answer and no dossier material to draft from. Ask the buyer in chat, bank the answer, then continue from where it stopped. A question the dossier can answer is drafted, not asked.
- A required salary field that demands a bare number while the bank holds free text like "negotiable". Never convert "negotiable" into a number; ask the buyer.
- A form that loops, errors repeatedly, or changes its questions mid-flow.
- The form rejects a personal fact you know is true (postal code, address, phone, dates). Do not substitute a different fact to satisfy validation: an application filed with a wrong personal fact is a falsified application, even when the buyer supplies the substitute. Never ask the buyer for a different, older, or approximate fact to get past validation: the solicitation is the substitution. Re-verify the fact and its companion fields first (the city/province/postal trio, country and format), then try once more; if it still rejects, stop and stage the role as "Needs your attention" with the blocker named.
- The site flags the submission as spam, bot-like, or automated. Stop: do not retry from the same network route, because a flagged route gets flagged again and repeated attempts look worse. Stage the role as "Needs your attention" with the blocker named, and hand the browser to the buyer with the page scrolled so the submit button is in view: the buyer completes the final click from their own network, which is what the anti-spam check wants to see.
- A blocked direct form is never rerouted through the buyer's LinkedIn Easy Apply as a matter of course. The buyer's LinkedIn account is his network and his job-search presence; automated Easy Apply submissions put it at risk of restriction. Easy Apply via the automated browser is last resort only: the buyer must explicitly ask for it, and it is never the default fallback.

When a submission stops, log the issue in the kit's friction log with the role, the blocker, and what was tried, then move to the next application in the queue. One stuck role never blocks the rest: the queue keeps moving and the buyer clears the stuck ones from the brief.

## Buyer handoffs

Whenever the browser hands back to the buyer (a takeover, a decision, a code, a final click), leave the page scrolled so the control they need is in view: the submit button for a final click, the code field for a verification code, the question for a decision. The buyer should never have to hunt for what you need from them.

**Manual handoff package (last resort only):** When automatic submission is blocked by repeated human-verification challenges (CAPTCHAs, verification loops) and all automatic options are exhausted, ask the buyer: "Automatic submission is blocked on [blocker]. Want me to hand you the resume and link so you can submit manually?" If yes, provide: (1) the tailored resume PDF (share-named copy), (2) the direct application URL, (3) a summary of the filled details so they don't retype. This is last resort only, never the default path.

Stopping is not failing. Tell the buyer plainly what stopped it and what they can do. Never work around a stop by guessing, and never submit a form the buyer has not seen the package for.

## Receipt verification

A submission counts when there is proof: a confirmation page, a confirmation number, or the employer's confirmation email (inbox-watch matches it to the role and flips `receipt.json` from `receipt-pending` to confirmed). No proof, no "applied": the role stays staged with the blocker named. A bare submitted timestamp is not proof; it stays `receipt-pending` until the email confirms it.

## What this skill never does

- Never submits without role approval. The approval of the card is the submission authorization.
- Never answers a legal or eligibility question from inference. Work authorization, sponsorship, criminal history, and anything like them come from the bank or the buyer, in the moment.
- Never creates accounts, never pays, never publishes. Blocked actions stay blocked.
- Never submits the same role twice. Check `approvals.log` before every submission.
