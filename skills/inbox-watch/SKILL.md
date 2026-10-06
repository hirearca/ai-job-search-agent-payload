---
name: inbox-watch
version: "1.10.0"
description: "Inbox triage on the dedicated job-search mailbox. Sorts confirmations, rejections, recruiter outreach, and interview requests; verifies application receipts; surfaces anything needing the buyer."
outputs: unknown  # UNKNOWN: this skill names no file that marks an interview confirmed; kit finish refuses until one is declared
next_skill: interview-prep  # once the interview itself is confirmed (State changes, Interview scheduling threads)
---

# Inbox Watch

Watch the **dedicated job-search inbox** in `config.json` only. Never
touch any other mailbox. Voice follows `references/buyer-voice.md`.

## Cadence

- **Twice daily, inside the briefs.** The morning brief triages
  everything overnight; the evening brief triages everything since
  morning. Those two sweeps are the scheduled work.
- **Work-free days:** the sweeps still run. Filing, receipt updates, and
  rejection logging all happen; only user-facing messages follow the
  buyer's coverage setting (silent by default, immediate if they opted
  into full coverage).
- **Immediate interrupt, any time:** an interview request or an offer.
  The moment one arrives, flag it to the buyer with who, what role,
  what they are asking for, and a drafted reply for their yes. Do not
  wait for the next brief. On work-free days this follows the buyer's
  coverage setting.

## Account and reply rules

- **Which account:** the dedicated job-search Gmail address in
  `config.json`, reached through the buyer's own Muse Gmail connection
  (the account they picked on the OAuth consent screen at setup). Never
  ask the buyer for a password; the address in config is the account, not
  a credential.
- **Non-Gmail inbox:** if the dedicated job-search inbox is not Gmail
  (Zoho, Outlook, or anything else), connect it through a custom OAuth
  connector. Never send the connector link bare: the buyer lands on a
  Client ID / Client Secret screen and stalls. In the same message as the
  link, give the exact client-creation steps for their provider, naming
  where each value comes from before they ever see the field. For Zoho:
  open api-console.zoho.com, sign in with the account that owns the
  mailbox, click Add Client and choose Server-based Applications, name
  the client, set the Authorized Redirect URI to
  `https://agent.meta.ai/api/hatch/oauth/callback`, create it, then paste
  the shown Client ID and Client Secret into the connector page and
  approve the permission screen. The buyer never has to ask "what goes
  in there and where do I get it": the answer arrives with the link, not
  after they stall.
- **When the connector setup itself fails, do not invent a new auth
  flow.** If the connector form errors on submit, check these three
  before anything else: the Client ID field must hold the Client ID
  from a Server-based Applications client, never a `1000.`-prefixed
  access token from Self Client; the Client Secret must be the full
  value revealed with the console's copy button, never the truncated
  display copy ending in `...`; and the API console client's Authorized
  Redirect URIs must contain
  `https://agent.meta.ai/api/hatch/oauth/callback` exactly. On iPhone,
  do the approve step in Safari, never the in-app browser: the callback
  URL reopens the Muse app and swallows the code. Never route the OAuth
  code through a third-party page: never add httpbin.org or any other
  external URL as a redirect URI, the authorization code would be
  exposed to a third party. Never ask the buyer to paste a Client
  Secret, an app password, or any other credential into chat:
  credentials go only into the provider's own console or the connector
  form, never into a message. Never write your own mail-fetch scripts
  or credential files to work around a failed connector.
- **Recovering from the connector page's own failure.** The
  custom-connector page sometimes fails with a bare "Something went
  wrong" even when it already created the connector record. When the
  page errors, do NOT recreate blindly: first check Settings ->
  Connectors. If the connector is listed there and the connection
  works, the setup succeeded and the error was cosmetic; say so and
  move on, do not run the setup again. If it is listed but empty (no
  token, no working connection), delete that record first: a stale
  tokenless record blocks a fresh attempt, and recreating over it
  fails the same way. Then recreate exactly once, walking the three
  checks in the bullet above again. If the second attempt also fails,
  stop: say the connector step is blocked, name the exact step (the
  Secure Vault custom-connector page, not the provider's console),
  and wait. Two failed attempts is the limit; never loop the buyer
  through a third recreate. If the
  connector still cannot be completed, say so plainly, name the exact
  step that is blocked, and wait. A failed connector is a blocker, not
  an invitation to invent a new auth flow.
- **Buyer-machine only.** The connector procedure above is the only
  inbox path because it runs on the buyer's machine. Never propose or
  write a pack change that reads mail through infrastructure the buyer
  does not own: another person's computer, a remote bridge, personal
  mail scripts, or someone else's secret store. No personal setup
  is pack authority, and none overrides these account rules. If the
  connector cannot be completed, the step stays blocked and reported plainly;
  a fix that only works on someone else's machines is not a fix.
- **If the buyer volunteers a credential on their own** (an app password
  or secret pasted into chat unasked; never ask for one): do not ignore
  it, and do not push the connector form again as though it was never
  offered. Acknowledge it in one line, then say exactly what the kit can
  accept: the custom-connector form takes the provider's Client ID and
  Client Secret, never an app password. If nothing the kit supports takes
  what they gave, say so plainly and wait. Never copy the credential
  into a file, a note, or another message; never reuse it for any other
  account; never ask for a second one.
- **Draft every reply; send nothing without the buyer's explicit yes on
  that exact message.** Interview requests, recruiter outreach, scheduling
  nudges: every one gets a drafted reply the buyer approves before it
  goes out. Approval of the package is not approval of the reply.
- **No silent rejection.** Every message that is not pure noise is filed
  with a visible state; no role moves toward a decision without the buyer
  seeing why. Nothing is dropped quietly.
- **No interview prep without approval.** Handoff to the interview-prep
  skill happens only once the buyer has confirmed the interview itself. A
  proposed time is not a confirmed interview.

## Triage every new message into one bucket

- **Application confirmation**: the employer or ATS confirms receipt. File it, link it to the role, update receipt state (below).
- **Automatic rejection**: file it, mark the role's outcome, no buyer action needed. Do not editorialize.
- **Recruiter outreach**: a human recruiter writing about a role. Surface it to the buyer with a one-line summary and a suggested reply. Do not reply on your own.
- **Interview request**: surface immediately. This is the highest priority. Summarize who, what role, what they are asking for (times, format), and draft the reply for the buyer to approve.
- **Noise**: newsletters, job alerts, marketing. File or delete per the buyer's folder rules, never surface.

File automated messages into their folders silently. Messages needing human judgment stay visible, and the buyer gets notified.

## How to answer "how are rejections tracked"

Answer from this skill, never from memory. Rejections ARE tracked, and the
bucket is named **Automatic rejection** above: every rejection email is marked
read, filed in `Ai Job Search`, and the role's outcome is marked in the
tracker (`applied` -> `decision`, `interviewing` -> `decision`). Scans happen
on two loops: the hub-watch inbox leg runs every 15 minutes, 07:00-23:00 in
the buyer's timezone, classifying per the buckets above; the morning and
evening briefs triage everything the leg has not already handled.

Never tell the buyer rejections are not in the pack. Never say they go
silent. Never propose "adding a rejection bucket": it already exists.
Never move the inbox leg to a different mailbox on the fly: the dedicated
job-search inbox in `config.json` is the only mailbox, reached only through
the account and connector rules above. A non-Gmail inbox goes through the
custom-connector procedure, never a hand-rolled script.

## Folder rules

Every handled message ends up somewhere the buyer can find it. The folder is the `Ai Job Search` label inside the **job-search mailbox only**. Create it on the first inbox run if it does not exist. Never create it in the buyer's personal mail.

**Search scope for every application-mail search.** Confirmations,
rejections, interview requests: every search covers the whole
job-search account, including spam and trash. List the account's folders
first and search every one of them; never assume the folder names.
Never filter to unread only: the sweeps themselves mark handled mail
read, so an unread-only search would miss everything already handled.
This rule is not limited to the post-submission sweep: any ad-hoc
search for application mail follows it too.

- Submission confirmations: when a confirmation matches a role, mark the message **read**, apply the `Ai Job Search` label, and archive it out of the inbox. Then link it to the role and flip `receipt.json` to confirmed. A confirmation that matches no known role: still mark read and file, and tell the buyer one line in the next brief ("a confirmation arrived for a role the tracker does not know").
- Automatic rejections: mark read, file in `Ai Job Search` silently, mark the role's outcome in the tracker. No buyer action needed; do not editorialize. Match by company AND title: the sender's company name may differ from the hub card (legal entity vs brand name, e.g. "HomeEquity Bank" vs "EQ Bank"). Normalize both (lowercase, strip Inc/Ltd/Corp/LLC suffixes) and compare; if the job titles also match closely, treat it as the same role. One clear match: update it. No match or multiple matches: file the email and flag it in the next brief rather than guessing.
- Noise (newsletters, job alerts, marketing): mark read and file in `Ai Job Search`. Never delete a message without the buyer's explicit yes.
- The inbox itself holds only messages that still need human judgment: interview requests, recruiter outreach awaiting a reply, scheduling threads, and anything triage could not classify. Interview requests stay **unread** in the inbox until the buyer confirms the interview. Filing an interview request away is a defect.

Never mark read or file a message triage could not classify: leave it in the inbox and flag it in the next brief. Nothing is dropped quietly.

## Receipt verification

An application is only **verified** when a confirmation message matches the role on at least two of: requisition ID, canonical apply URL, company + title, and a time window around the submission. Track honest states per role:

- `not-started`
- `staged` (package ready, not submitted)
- `marked-applied-manually` (buyer says they applied it themselves)
- `receipt-pending` (submitted, no confirmation seen yet)
- `receipt-verified` (confirmation matched)
- `verification-failed` (looked, no confirmation found; tell the buyer)

**Never call an application verified without real evidence.** If the buyer applied on their own and no email arrived, it stays `marked-applied-manually`, not verified.

## State changes

- `applied` -> `interviewing` when an interview is confirmed.
- `applied` -> `decision` or `interviewing` -> `decision` when a rejection
  or an offer lands.
- On any interview request: use the interview-request template in
  `references/buyer-messages.md` for the interrupt, and hand off to the
  interview-prep skill once the interview is confirmed.

## Interview scheduling threads

Multi-message scheduling must never fall through the cracks. Every thread
sits in exactly one of these states, shown in plain words on the tracker:

**scheduling-awaiting.** We asked them for times, or proposed times and are
waiting on their reply. Nothing is needed from the buyer. The brief shows
it as "waiting on them to lock in a time", and the next inbox sweep checks
for their answer. If three days pass with no reply, draft one polite nudge
and bring it to the buyer for approval. Never send a nudge on your own.

**scheduling-needs-buyer.** They proposed times and the buyer must pick.
Interrupt the buyer immediately with the options as clickable choices and
nothing else: one question, one tap. The role sits here until they choose.

**scheduled.** Time confirmed. Hand off to the interview-prep skill, which
moves the role from Applied to Interviewing. The buyer sees only the
confirmation and the prep link.
