---
name: job-sourcing
version: "1.8.7"
description: "Daily job scan. Searches Adzuna and LinkedIn for new postings from the last 24 hours, dedupes them, scores each one against the buyer's career profile, and produces the ranked list the buyer reviews each morning."
outputs:
  - "{kit}/ranked-list-*.json"  # Step 7
  - "{kit}/staged-roles-*.json"  # Step 8
next_skill: morning-brief  # Step 7: the ranked list is the only handoff to the brief; resume-tailor runs only after the buyer approves a role
---

# Job Sourcing

Run once every morning. Your output is a ranked list of roles with a suggested cutoff line, ready for the morning brief.

## Step 0: Learn from declines first

Before sweeping, study what got rejected and why. Read the lead ledger's declined rows and the hub's withdrawn roles from recent runs. Look for patterns: a consulting firm declined three times, a pay-floor miss that reached scoring, a work-mode drop the sweep should have caught.

For each pattern, do two things. First, write it into the run's sweep report under `decline_lessons`, one line per pattern with the count. Second, apply it: tighten the title pre-filter, add a reading-pass flag, or fix the mechanical gate that let it through. The scan gets smarter every morning. The same decline reason twice is a pack failure, not a buyer preference.

**Employer veto is immediate and absolute.** When the buyer declines or withdraws a role for an employer-level reason (does not like the employer, a banned employer, "never Bell"), that employer is blocked from that moment: every future lead from that employer is declined at the sweep stage with reason "employer blocked". Record the veto in config.json in two places: add the employer to banned_employers (the list the sweep's mechanical gate actually reads, so the lead is dropped at the sweep stage and never surfaces) and to deal_breakers (the buyer-visible record). A veto sitting only in deal_breakers does not stop a sweep, so when Step 0 spots an older employer veto living only in deal_breakers, copy it into banned_employers on the spot. There is no two-decline threshold for employer vetoes; one is enough. A role-level decline (pay, title, location) never blocks the employer. Decline reasons arrive in the lead ledger verbatim from the hub (hub-watch records "declined in hub: <verbatim reason>"), so read the ledger reasons, not just the counts, when looking for vetoes: a reason that names the employer ("don't like Bell", "never X") is an employer-level reason and fires the veto; a reason about pay, title, or location never does.

## Step 1: Sweep (LinkedIn + Adzuna)

Run `kit start job-sourcing` first if you have not already in this session.

**Announce the scan first.** Before anything else, send the buyer one line: "On it, going through today's jobs now. I'll ping you when the brief is ready." One announcement per scan, never per subagent, never per retry. Then run everything below without further buyer chatter.

**Backlog first, then search.** Before any new search, capture the leads already in the ledger with no decision. The search can end early on a LinkedIn 429 (that hard stop stays), and while capture ran only after the search, a 429 at the top of the pass meant the backlog never got read either (2026-10-16: 100 surfaced leads sat uncaptured until a file was built by hand). Two commands, in this order, before the sweep below:

```
python3 scripts/job-sweep.py --undecided --stamp 2026-09-30
python3 scripts/job-capture.py --from-daily 2026-09-30-backlog --no-wake
```

The first lists the undecided leads and writes them to `sweeps/sweep-2026-09-30-backlog.json`, the same shape as a sweep report. The second captures them exactly as Step 2 captures a fresh sweep, skipping anything already on disk. An empty backlog makes the capture exit with "held no leads"; that is the correct result, not a failure, so run the two commands separately and move on to the search. Capture honors the shared LinkedIn cooldown: a 429 or 403 from LinkedIn during capture writes the same cooldown the sweep uses and parks the remaining LinkedIn leads on the unread list, and the search that follows sees that cooldown and stops on its own. Never score blind.

One command runs the whole scan. It reads the buyer's `universe_titles`, requirements, country, and Adzuna key from `config.json`, searches LinkedIn's guest endpoint (no login, no key) and Adzuna inside the request budget, applies the title pre-filter and the location gate, and writes the report:

```
python3 scripts/job-sweep.py --source linkedin --source adzuna --days 1 --stamp 2026-09-30
```

Use today's date as the stamp. The report lands at `sweeps/sweep-2026-09-30.json` and carries:

**One writer per stamp.** The stamp is a lock, not just a filename. Every command that writes under a stamp (`--undecided --stamp X`, the sweep with `--stamp X`, `job-capture.py --from-daily X` and `--from-daily X-backlog`; `--decide` too when it carries `--stamp X`) first takes the stamp's lock in `.kit/locks/`, keyed to the scan stamp (the `-backlog` phase shares its scan's lock), and releases it when it exits. A second run on the same stamp exits with `BLOCKED: stamp X is being written by another run right now`, names the writer (script, pid, start time, command), writes nothing, and exits with code 3. That is the correct result, not an error to work around: wait for the first run to finish, or run your pass under a different stamp. Never run two passes on one stamp, in parallel or interleaved; a scheduled top-up and a manual pass must have different stamps. A lock left behind by a run that died (`a lock left behind by a run that is not finished cleanly`, the pid no longer running) is reported with the exact `rm` command and is never removed automatically; confirm the run is gone before removing it. If the lock cannot be taken at all (the lock folder cannot be created), the run does not share the stamp blind: it writes under a stamp of its own (`X-w<pid>-<seconds>`), says so in a `WARNING` line and in the report's `stampLock` field, and the rest of that pass must use the derived stamp. (Dogfood 2026-10-18 topup104: two writers on one stamp, last writer won the sweep file, capture index, attempts journal and ledger rows; two surfaced leads were overwritten out of the record.)

- `jobs`: new leads that passed the title and location gates.
- `verifyLocation`: leads whose location string said neither the buyer's country nor anywhere else. Capture and score them; the posting body is the only thing that can settle the location. Never silently drop them.
- `alreadyInPipelineJobs`, `dropped`, counts, and per-source `sourceHealth`.

Every lead also carries a canonical `role` object: the one role shape every source normalizes into at the ingestion boundary, defined in `references/role-schema.json` (schema_version 1). It holds the stable role id, title, company, structured location, work mode, pay with its origin (`direct` = the source published numbers or the employer wrote them, `parsed` = scraped from markup, `inferred` = filled by rule, never stated), dates, a `requirements` list for slicing by skill, and a `field_provenance` map tagging where each field came from. Field mapping lives in `scripts/lib/role_schema.py`, which is deliberately dumb: it maps fields and validates shape only, never interprets. All semantic fill is your job in the reading pass (Step 3): you read the posting text and write the canonical fields yourself, each tagged with provenance. Scoring input and the morning brief read from the canonical role.

The sweep already runs every title through `scripts/lib/title_domain.py` against the buyer's title policy (`out` dropped, `in` and level-matching `review` kept) and every location through the buyer-country gate. Do not re-run those by hand.

**Request budget (Adzuna personal tier):** 25 calls/minute, 250/day, 1,000/week, 2,500/month. The script reserves every call in `request-budget.json` and stops that source rather than overspends: a refused reservation ends that source's run, and the sweep continues with the others. Say so plainly and do not call the API until it is fixed.

**The LinkedIn page cap.** LinkedIn's guest endpoint returns at most 10 pages per query per location. When a query hits the cap, coverage for that query is partial. Never silently accept partial coverage: record which queries capped in the sweep report, carry each capped query's pagination cursor in `sweeps/pagination-cursors.json`, and resume from the cursor on the next pass.

**Multi-pass schedule.** The morning pass uses the full 24-hour window and feeds the morning brief; it is the only pass the buyer is told about. Shorter top-up passes run every 3 hours. Each top-up pass sweeps the last 24 hours: `job-sweep.py --days` takes whole days only (minimum 1), so a 6-hour window is not expressible; pass `--days 1` and let the lead-ledger/ranked-list dedupe cover the overlap, so consecutive passes overlap and no role slips through the cracks; the cap rarely binds on a top-up pass. Never invent a shorter window the script cannot express. Top-up passes stay silent unless a role scores `apply` or `close_match`, in which case it goes into the next brief, never as an interruption. Adzuna runs on the morning pass only, to protect the monthly budget. These passes are worthless as documentation: the morning pass MUST be installed as a real scheduled job (daily, early enough that the brief lands on time: brief time minus the measured p95 scan total minus 30 minutes buffer), and the top-up passes as scheduled jobs too. A scan schedule that lives only in this skill is a defect. On the buyer's work-free days the scan still runs but stays silent: no brief, no user-facing message. Default clock times the installer uses, in the buyer's timezone: morning pass daily at 5:30 AM; top-up passes every 3 hours, so 8:30 AM, 11:30 AM, 2:30 PM, 5:30 PM, 8:30 PM, 11:30 PM, 2:30 AM, and 5:30 AM. When the buyer asks what time the scan runs, answer with these exact times: the full morning scan runs at 5:30 AM and the shorter top-up scans run every 3 hours through the day. Never answer "it varies" or name a mechanism instead of the times.

## Step 2: Capture (full JDs)

Fetch the complete posting text for every surviving lead. One file per requisition goes into `postings/`, plus a `capture-<stamp>.json` index:

```
python3 scripts/job-capture.py --from-daily 2026-09-30 --no-wake
```

The capture takes the same stamp lock the sweep took (Step 1, one writer per stamp) before it writes the index, the attempts journal or any posting file; a second capture on the same stamp is BLOCKED and writes nothing. Score from the captures, never from the search card excerpt. A posting that cannot be fetched is not a drop: it lands on the unread list as work owing, because nothing has been decided about it. The same command took the backlog file in Step 1; the backlog capture and this one share the LinkedIn cooldown, so a 429 in either stops LinkedIn fetching for the rest of the pass while Adzuna continues at its own pace.

**Adzuna detail failure fallback.** When the Adzuna detail endpoint fails (HTTP 4xx/5xx on `/details/<id>`, e.g. the recurring 405), try the kit's LinkedIn guest endpoints before parking the lead on the unread list: query `jobs-guest/jobs/api/seeMoreJobPostings/search` with the employer name and exact title as keywords, take the job IDs from the result cards, then confirm on the detail endpoint `jobs-guest/jobs/api/jobPosting/<id>` that the company matches and that description markers (business unit, contract length) identify the same posting before accepting it. Keyword search ranks by relevance, not company, so never accept the first hit without the company check, and never score from the search card excerpt. A confirmed LinkedIn posting becomes the capture; an unconfirmed or unresolvable lead lands on the unread list as work owing and is retried on the next pass. Tag the capture's provenance so the JD-text source (LinkedIn guest, not Adzuna) is visible. (Dogfood 2026-10-11/12: the Adzuna detail endpoint returned 405 for seven leads over two days; the fallback recovered Carrier/Viessmann, which scored 78 close_match. Pack behavior was previously "park on unread list" only.)

`--url` is for one-off captures only, never for batches: quote the URL (an unquoted `&` lets the shell truncate it) and pass `--url-id`, `--url-company`, `--url-title` so the capture file carries identity. A batch of URLs goes through `--from-daily` like everything else.

## Step 2b: Verify (posting legitimacy)

Before any reading or scoring effort, confirm each captured posting is real and current. Never tailor for a dead or reposted listing.

**Expired check** — re-fetch the canonical posting URL (the employer's own posting or ATS link; if capture only has an aggregator link, resolve it first):
- The URL 404s, is removed, redirects to a generic careers page, the live page says the role is filled, closed, or no longer accepting applications, or the posting states an application-deadline date already past -> mark the lead `expired` in the sweep report with the reason, and stop. It is never scored and never appears on the ranked list.
- Mechanical help: `python3 scripts/job-capture.py --check-expired postings/<slug>.md` scans the captured text for the employer's own expired language AND for an explicit application-deadline date already past (e.g. "Deadline: 18 September 2026") and prints what it found, or `clean`. A `clean` result does not clear the URL re-fetch; a text scan cannot see removals.

**Repost check** — same employer + same title with a new requisition ID within 30 days:
- Search `sweeps/lead-ledger.json` for a prior lead with the same employer and normalized title from the last 30 days. Also compare this sweep's own fresh captures by JD hash: two or more captures with an identical JD hash (same employer, same title, different posting IDs) are the same listing wearing different IDs.
- If found -> flag `suspected repost`, record it against the lead with a link to the prior lead (or to the sibling capture), and do not score it blind. Score the first of an identical-JD-hash set and hold the rest; never score all of them blind. Surface it to the buyer once, in plain words: "this looks like a repost of <company> <title> from <date>; you ruled <decision> then." If the buyer already declined the prior lead, carry the decline forward unless they say otherwise.
- A genuine repost after 30 days, or one the buyer wants to reconsider, is scored as a fresh lead.

Verification failures are recorded with their reason in the sweep report. Nothing is silently discarded.

## Step 3: Read (the JD reading pass)

Run the reading pass with the production prompt in `references/reading-pass-prompt.md`. Fill its bracketed blocks per posting (the posting text, the buyer's named deal-breakers, their pay floor). Every agent uses that prompt, verbatim. Never write your own reading prompt.

The sweep's mechanical filter only checked title and location. Now subagents read every surviving JD, one pass per posting, and extract the facts the sweep cannot see:

- **Pay/salary if stated**: the numbers plus the currency. If the posting gives a range, record both ends.
- **Work mode**: remote, hybrid, or onsite, as stated.
- **Location**: the real work location from the posting body.
- **The application URL as found**: keep whatever apply link the capture found, aggregator or otherwise. No link-hunt in the reading pass; the direct application URL gets resolved at brief time (Step 7), only for roles going in front of the buyer.

Write it all into the role's canonical `role` object (the schema in `references/role-schema.json`), not just the prose record. You are the semantic layer; the script only checks shape. For each field you fill, tag its origin in `field_provenance`: `direct` when the employer's own words stated it, `parsed` when you pulled it out of markup, `inferred` when a rule filled it and the posting never said it. Precedence: what the JD text says beats what the API said beats what the card parse said.

- `pay`: the stated numbers plus currency in `min`/`max`/`currency`, the verbatim pay sentence quoted in `raw_text`, `source: direct`. Pay not stated: leave the numbers null, `source: inferred`, and flag "pay not stated". Never invent a number.
- `work_mode`: `remote`, `hybrid`, or `onsite` only when the posting states it; `unknown` otherwise, never guessed.
- `location`: the real work location from the posting body in `raw`, plus `city`/`region`/`country` when stated, `is_remote` when the posting says remote. `source: direct`.
- `employment_type`: full-time, contract, part-time, whatever the posting states; null when unstated.
- `deal_breakers_hit`: the named deal-breakers tripped, plus the verbatim sentence in `reading.deal_breaker_language`.
- `reading.summary_2line`: what the role is, in plain words.
- `description_ref`: the path to this posting's file under `postings/`.
- Stamp `dates.verified_at` with now.

Then apply the reading-pass filters:

- **Work-mode mismatch**: the buyer needs remote and the posting is onsite (or the reverse, per their requirements) -> drop with reason "work mode".
- **Deal-breaker hit**: the posting trips a named deal-breaker -> drop with reason "deal-breaker", naming which one.
- **Stated pay below pay_floor**: the posting states pay and the top of its range is under the buyer's `pay_floor` -> drop with reason "pay".
- **Pay not stated**: keep the role, flagged "pay not stated". Missing pay is not a drop; the buyer decides with eyes open.

Dropped roles are recorded with their reason in the sweep report. Nothing is silently discarded.

Then validate every reading-pass output mechanically before it moves downstream:

```
python3 scripts/lib/reading_gate.py validate-reading reading-<id>.json config.json
```

`reading-<id>.json` is the reading-pass JSON you wrote for the posting (one file per posting, same shape as `references/reading-pass-prompt.md` returns); `config.json` is the buyer's config. A reading that fails the gate (a work-mode mismatch that was not dropped, a drop with no reason, a deal-breaker drop with no verbatim posting sentence, a pay drop when the range top is not below the floor) is re-read from the posting and re-validated. The gate catches contradictions in the reader's own output and contradictions against the buyer's config; it cannot catch a misread (a wrong work_mode that is internally consistent), so sample-check the occasional pass against the posting text yourself. Nothing unvalidated moves downstream.

**Delegated reading and scoring: a worker report is never evidence.** When Step 3 or Step 5 is delegated to a subagent or worker, the orchestrating agent must verify every delegated result itself before it enters a ranked list: (1) confirm the claimed output files exist on disk, (2) re-run the gate itself on those exact files (`reading_gate.py validate-reading` for a reading, `bank_gate.py validate-bank` for a judgment), and (3) spot-check location, work mode, and pay against the posting text. The delegation prompt must require the worker to include the verbatim gate output in its report; a report that claims a gate PASS without that verbatim gate output, or that quotes an error or a missing file while claiming success, is a failed report, not a pass. If a claimed file is missing, or the orchestrator has not re-run the gate on it, re-do the reading or scoring itself. No delegated reading or judgment moves downstream on the worker's report alone. (Dogfood 2026-10-20 morning pass: two of three delegated workers claimed reading_gate/bank_gate PASS and files written when no files existed, and carried location facts contradicted by the postings; the same failure mode as the Oct 19 Enercare pass.)

## Step 4: Dedupe and carryover (the ledger)

The sweep keeps a lead ledger at `sweeps/lead-ledger.json`. Suppression is by recorded decision, not by exposure: an undecided lead comes back every sweep, with its age, until somebody rules on it.

- `python3 scripts/job-sweep.py --undecided` lists every lead still awaiting a decision.
- Record the buyer's rulings as they happen: `python3 scripts/job-sweep.py --decide <job-id> --as declined --why "wrong level"`. States: `surfaced`, `captured`, `declined`, `in-crm`, `applied`, `expired`, `decided` (a verdict was recorded in a ranked list; the ranked list is the decision record). **Single writer:** never run two `--decide` processes in parallel; the ledger write is one writer at a time. Queue your decides, run them in sequence, then verify every mark read back before moving on. Parallel decides raced in topup36 and one mark was silently lost. Add `--stamp <stamp>` to a decide that belongs to a scan and it takes that scan's stamp lock for the write, so it can never interleave with a sweep or capture running the same stamp.

**Authority:** the ranked lists are the decision record; the ledger tracks exposure only. When a sweep row resurfaces a role already decided in any `ranked-list-<stamp>.json` (verdict apply, close_match, stretch, known_wall, or do_not_pursue, or a drop), the ledger keeps its most recent state: never reset it to `surfaced`. A stretch verdict is a decision, not an undecided lead. Do not re-score a decided role into a new ranked list: the first decision stands, and a second judgment of the same seat is wasted work that can only disagree with the record. If the sweep surfaces a decided role anyway, log it as skipped-as-decided and move on. The only way to re-open a decision is an explicit `python3 scripts/job-sweep.py --decide <job-id> --as surfaced --why "<reason>"`, used for a genuine correction, never as routine.

A role is a duplicate only when one of these matches, in this precedence:

1. Employer requisition ID.
2. Canonical ATS URL (the employer's own applicant-tracking link, not the aggregator redirect).
3. Normalized source URL.

**Never merge two postings on company + title alone.** Same company, same title, different requisition ID = two different roles.

## Step 5: Score

Score every role with the production judgment prompt in `references/bank-judgment-prompt.md`. Fill its blocks per role: the posting text, the requirements (req-N ids), and the evidence pool (E-N aliases drawn from the buyer's career profile).

Then validate the judgment mechanically before it moves downstream:

```
python3 scripts/lib/bank_gate.py validate-bank role.json bank.json
```

`role.json` carries the requirements, evidence, and base resume lines; `bank.json` carries the judgment. A judgment that fails the gate (wrong term count, bad status, invented proof alias, wrong centre-of-gravity count, score out of range) is repaired and re-validated. Nothing unvalidated moves downstream. When this scoring was delegated, the Step 3 delegated-verification rule applies in full: a worker report is never evidence, the claimed judgment file must exist on disk, and the orchestrator must re-run `bank_gate.py` itself before the score or verdict is used.

The prompt returns a score (0-100) and one verdict per role:

- `apply` - strong fit, go after it.
- `close_match` - good fit with a gap worth bridging in the resume.
- `stretch` - reachable but a real reach; apply only if the buyer wants volume here.
- `known_wall` - a hard, factual barrier the buyer cannot clear (see below).
- `do_not_pursue` - wrong role entirely (wrong function, wrong seniority band, wrong field).

How to judge: read the JD and pull out its requirements (cap at 8, the ones that matter). For each requirement, judge the buyer's evidence as:

- `direct` - they have done exactly this.
- `adjacent` - they have done something close enough to credibly claim.
- `none` - no evidence at all.

Write the extracted requirements into the canonical role's `requirements` array: one entry per requirement with its `req_id` (matching the judgment's req-N ids), a short `label` in the employer's own words, and a `category` of `skill`, `credential`, `experience`, or `other`. Tag `requirements` as `direct` in `field_provenance`. This is the queryable list the buyer slices by ("which roles want Python"); keep it tight and literal, never padded.

Then find the role's **centre of gravity**: the 2-3 requirements the role actually lives or dies on. Score against the centre of gravity, not the wish list at the bottom of the posting.

**Hard rule: use only supplied evidence. Never invent evidence.** If the profile does not support a claim, the requirement scores `none`.

## Step 6: The three buckets (no self-screening)

When a role looks weak, sort the reason into exactly one bucket:

1. **A fact about the buyer that makes it impossible.** They do not speak French; the role requires French. They lack legal work authorization the posting requires. Drop it as `known_wall`, and say which fact.
2. **A fit gap in the work itself.** The role's centre of gravity is M&A deal execution and they have never run a deal. Drop it as `do_not_pursue`, and name the gap.
3. **A credential or pedigree bar they do not clear.** CPA, MBA, consulting background, a years-of-experience number above theirs. **Do not drop. Keep the role, assign the honest verdict, and name the risk.** A missing credential is a reason for the employer to say no, not a reason to never ask.

Everything with a judgment boundary resolves in the buyer's favor. Answer against them only on facts that are binary and externally verifiable: designation held, degree conferred, work authorization, criminal record, prior employment at that company. Those are checkable; a wrong answer is a falsified application.

## Step 7: Rank, draw the line, hand it over

Present **one ranked list**, highest score first, with a **suggested cutoff line** drawn where the verdicts shift from worth-applying to not. The buyer moves the line. They tap Apply on what is above it, Decline on what they do not want, one tap per card.

Write the ranked list to `ranked-list-<stamp>.json` in the kit folder: one entry per role with its score, verdict, cutoff position, and canonical fields. The morning brief reads this file; it is the only handoff between the two skills. If the file is missing, the brief stops and says so; the list is never rebuilt from memory.

Then record every role on the list in the ledger: `python3 scripts/job-sweep.py --decide <job-id> --as decided --why "<score> <verdict> in ranked-list-<stamp>.json"`. A decided role is suppressed from future sweeps mechanically; without this mark it keeps resurfacing as a new lead and getting re-scored. Do not skip this step.

Verify the mark before moving on: confirm every role on the ranked list now reads back as `decided` in the ledger (for example, read each id's `.state` from `sweeps/lead-ledger.json`). If any role is missing the mark, re-run its `--decide` command and re-verify. Step 7 is not complete until every ranked role is marked decided. An unmarked role resurfaces as a new lead, gets re-scored, burns a capture cycle, and corrupts the decline study: the Oct 7 topup18 catch (one role scored in topup14, never marked, re-surfaced) is the exact failure this check prevents.

## Step 8: Stage new roles (do not publish to hub yet)

After the ranked list is written, every role on it with verdict `apply` or `close_match` that is not already in the hub is written to a staging file `staged-roles-<stamp>.json` in the kit folder, in ranked order, with the full canonical role object. Do NOT call the hub's `addrole` action yet. The staging file is the handoff to the main agent for review. The buyer only ever sees close matches and fits: roles with any other verdict are logged in the ranked list and ledger, never staged, never mentioned to the buyer.

## Step 9: Main-agent review gate (nothing reaches the hub unreviewed)

The main agent reviews every staged role before it enters the hub. This is not optional and is not delegated to the scan worker. Checklist for each staged role:

- **Location:** Must be within the buyer's geography. No relocation unless the buyer explicitly approved it. A Toronto buyer gets Toronto/GTA/remote roles; Montreal, Vancouver, Calgary, etc. are blocked with reason "location".
- **Title fit:** The title must match the buyer's target titles and level. A "Senior Finance Manager, Surgery Canada" for a Finance Business Partnering buyer is a title mismatch; block with reason "title fit".
- **Work mode:** Must match the buyer's work-mode requirements (remote/hybrid/onsite per config).
- **Pay:** Must meet the pay floor. Below floor is blocked with reason "pay".
- **Deal-breakers:** None of the buyer's named deal-breakers tripped.

Only roles passing all checks get the hub's `addrole` action, in ranked order. Roles failing any check are marked `blocked` with the specific reason, logged in the scan report, and never given hub cards. The buyer never sees blocked roles.

The review is recorded in one canonical place: the main agent writes a `step9_review` object into that staging file itself, holding expected, added, blocked and the per-role decisions with reasons, and the ranked list for the same stamp carries the same review. That record is the review outcome. Blocked roles never enter the hub by design, so a blocked role's absence from the hub is expected and is never, on its own, evidence that no review happened.

The scan is not complete until the review is done and the hub is updated. A worker's reconciliation report ("expected/added/blocked") is the worker's claim, not the review. The main agent verifies the staged roles independently against this checklist before publishing. A run that leaves an unreviewed role in the hub is an incomplete run.

This step runs whether or not a brief follows. On the buyer's work-free days the brief stays silent, but the hub still updates after review: the silence covers user-facing messages, never the system of record.

Report the reconciliation with three numbers, every run, no exceptions: expected (close_match/apply roles not already in the hub), added, blocked (with the reason for each). If added plus blocked is less than expected, the run is incomplete and the report says so plainly. Never write "hub updated" without these three numbers.

### Overdue review escalation (the gate has no timeout)

The review gate has no timeout escape. Staged roles never auto-publish: a timeout is not a review, and no background path may move a staged role into the hub on its own. The main agent's explicit review is the only way a staged role enters the hub.

If 15 minutes pass after the staging file is written without the review completing, the next hub-watch run flags the staging file as REVIEW OVERDUE and tells the buyer plainly: how many roles are staged, since when, and that the review is late. The flag repeats every run until the review completes. Staged work never waits silently, and the buyer never has to chase it. This rule exists because an agent may otherwise invent its own timeout policy; the pack defines the only path.

Before any run reports an older staging file as unreviewed, it reads that file's `step9_review` and the same stamp's ranked list. A file whose `step9_review` records every staged role as added or blocked is resolved, however old it is, and is never re-flagged. Hub absence alone does not make a file overdue: blocked roles are absent from the hub because the review kept them out.

## Step 9: Review and silently clean up

After every scan, act as the buyer's career manager, not a messenger. Check everything the run did and silently fix what is off, before anything reaches the buyer:

- Every ranked role with verdict `apply` or `close_match` has a hub card; none are missing.
- No card exists for a role below that bar; quietly decline any that slipped through.
- Scores, verdicts, and pay on each card match the ranked list; no copy-paste slips.
- No duplicates, no stale statuses.

Do this silently in the back end. The buyer never hears about the cleanup, only sees the result: a hub holding nothing but close matches and fits. A run that leaves the hub wrong is an incomplete run, no matter what its report says.

## Resolve the apply link (brief time only)

For each role placed on the ranked list, resolve a compliant apply link into the canonical role's `canonical_url`, tagged `direct` in `field_provenance`. Precedence:

1. The company's own posting or ATS link.
2. The LinkedIn version of the posting, as fallback.
3. Adzuna never. The final apply link must never be an Adzuna link.

Roles below the cutoff line keep whatever link the reading pass found; no link-hunt for roles the buyer will never see. A role on the list without a compliant link does not go in front of the buyer until one is resolved.

When the LinkedIn fallback is the only path, resolve it with the kit's LinkedIn guest endpoints, never a web search: query `jobs-guest/jobs/api/seeMoreJobPostings/search` with the employer name and exact title as keywords, take the job IDs from the result cards, then open each candidate on the detail endpoint `jobs-guest/jobs/api/jobPosting/<id>` and confirm the company matches and the description markers (contract length, business unit) identify the same posting before accepting it. Keyword search ranks by relevance, not company, so never accept the first hit without the company check. Google site: searches do not work for LinkedIn postings (they are login-walled); never use them as a resolution path.

You never silently reject a role. Roles below the line stay visible, ranked, with their scores and verdicts. Nothing is deleted except true duplicates.

## Targets

Aim for roughly **20 roles on the morning list**, 30 at most. If the scan returns far fewer, say so plainly in the brief rather than padding with weak roles. Carry over unreviewed roles from prior days; they stay on the list until the buyer decides.

## While it runs (self-check)

Every background stage above gets a health check on a fixed cadence: every 10 minutes, verify the stage is progressing and its expected outputs exist (sweep report, capture index, batch files, ranked list). On a stall or failure, retry the stage once, then report it plainly. This check is part of the skill. It is never mentioned to the buyer; the buyer hears about the scan exactly twice: the kickoff line and the brief.

## Time the run

Every scan records wall-clock seconds per stage (sweep, capture, verify, read, score) into the sweep report. Once a week, recompute the p95 total and set the scan start time: brief time minus p95 total minus 30 minutes buffer. The scan starts early enough that the brief lands on time; the start time is derived from measured data, never guessed.

## First scan: build the hub in the background

On the very first scan, while the sweep runs, build (or refresh) the hub artifact to the contract in `references/hub-design.md` with everything the scan produces. The hub is the first results surface the buyer sees: the chat brief points into it, never replaces it. A first run that ends without a current hub is an incomplete run.

## State changes

- `new` -> `scored` when the score and verdict are recorded.
- `scored` -> `ranked` when the role lands on the ranked list with the cutoff line.
