---
name: update-pack
version: "1.0.0"
description: "Updates the kit's own files from a new release pack. Manual run; the daily scheduled task uses this same flow."
---

# Update Pack

Updates the kit to a new release. Buyer data is never touched.

## The contract

1. Check the version endpoint: `GET https://hirearca.co/api/kit/version`
   returns `{"version": "1.2.0", "zip_url": "<per-version secret URL>", "sha256": "<hex digest of the zip>", "changelog": "one line"}`.
   The ZIP URL is unique per release and rotated every release; a leaked
   URL dies with its version. The sha256 lets the kit prove the download
   is exactly what the release published, byte for byte.
2. Compare with the installed version (top of `SKILL.md`). If the buyer
   is current, say so and stop.
3. Download the ZIP to a temp file. Compute its SHA-256 and compare with
   the `sha256` from the endpoint. If they differ, delete the download,
   tell the buyer in plain words, and stop. Never install an unverified pack.
4. Back up the current kit-owned files
   to `.kit-backup/<old-version>/` (one prior version kept, older ones
   removed).
5. Replace **only** kit-owned files: `SKILL.md`, `skills/`, `scripts/`,
   `templates/`, `references/`, `assets/`. Never touch buyer data:
   `config.json`, `secrets.json`, `evidence-bank.json`, `answer-bank.json`,
   `declines.json`, `applications/`, `approvals.log`, inbox data, or the
   tracker outputs.
6. Verify the new pack the same way the installer does: the packing
   list, the gate smoke test on the buyer's bank, and one KB search.
   If anything fails, restore the backup, tell the buyer in plain
   words, and stop.
7. Announce the one-line changelog in chat.

## Rules

- The hub, the tracker stages, skill names, brief format, and core
  commands stay stable across updates. If a release ever renames one,
  the changelog says so first and the agent migrates the buyer's data.
- Never run an update from a URL the buyer pasted from anywhere except
  the version endpoint. No side-loaded packs.
- Rollback is one command: restore `.kit-backup/<version>/` over the
  kit-owned files and re-verify.
- Every update consumes the buyer's friction log: read
  `friction-log.md` in the kit folder and offer its unresolved items as
  candidate pack fixes at update time, plain words, one question at a
  time.

## Server dependency

The version endpoint on hirearca.co is a launch-build item. Until it
responds, this skill reports "updates are not live yet" and stops.
The contract above is final; only the endpoint is pending.
