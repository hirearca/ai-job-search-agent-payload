#!/usr/bin/env python3
"""Outcome feedback loop, v1. Reads every role's outcome.json and reports
what the market is actually saying, so scoring and strategy adjust on
evidence instead of hunches.

outcome.json contract (written by the interview-prep skill after close):
{"result": "offer"|"rejection"|"ghosted"|"withdrawn",
 "date": "YYYY-MM-DD",
 "stage_reached": "Applied|Interviewing|Decision",
 "feedback": "verbatim employer feedback, or empty"}

Run on the first morning brief of each month. The agent reads the summary
and proposes at most one adjustment (a title to drop, a requirement to
revisit, a gap to address); the buyer decides.

--weekly gives the Friday version: this week's numbers, patterns across the
last three weekly runs (read from stored run summaries, with an honest note
when there are fewer than three), and one recommended move.
"""
import argparse
import json
import os
import pathlib
from collections import Counter
from datetime import datetime, timezone

KIT = pathlib.Path(os.environ.get("JOB_SEARCH_KIT",
                   pathlib.Path(__file__).resolve().parents[1])).resolve()
APPS = KIT / "applications"
# Internal bookkeeping: one summary per review run, so the weekly review can
# show trends. Not buyer content; hidden file.
RUNS_FILE = KIT / ".review-runs.json"

STOP = {"the", "a", "an", "and", "or", "to", "of", "in", "for", "with",
        "we", "was", "were", "they", "you", "your", "our", "on", "as",
        "at", "is", "it", "this", "that", "be", "have", "has", "had"}


def _load_runs():
    try:
        data = json.loads(RUNS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _record_run(mode, results):
    runs = _load_runs()
    runs.append({"date": datetime.now(timezone.utc).date().isoformat(),
                 "mode": mode,
                 "total": sum(results.values()),
                 "results": dict(results)})
    try:
        RUNS_FILE.write_text(json.dumps(runs, indent=2), encoding="utf-8")
    except OSError:
        pass


def main(weekly=False):
    outcomes = []
    if APPS.is_dir():
        for folder in sorted(APPS.iterdir()):
            op = folder / "outcome.json"
            if not op.exists():
                continue
            try:
                o = json.loads(op.read_text())
            except ValueError:
                continue
            role = {}
            rp = folder / "role.json"
            if rp.exists():
                try:
                    role = json.loads(rp.read_text())
                except ValueError:
                    pass
            outcomes.append({"company": role.get("company", folder.name),
                             "title": role.get("title", ""),
                             "source": role.get("source", "unknown"),
                             **o})
    if not outcomes:
        print("outcome-review: no recorded outcomes yet. "
              "Outcomes are logged when a role closes.")
        return
    if weekly:
        _weekly(outcomes)
    else:
        _monthly(outcomes)


def _monthly(outcomes):
    results = Counter(o["result"] for o in outcomes)
    by_source = Counter(o["source"] for o in outcomes
                        if o["result"] in ("offer", "interview"))
    words = Counter()
    for o in outcomes:
        for w in (o.get("feedback") or "").lower().split():
            w = w.strip(".,;:!?()\"'")
            if len(w) > 3 and w not in STOP:
                words[w] += 1
    total = len(outcomes)
    offers = results.get("offer", 0)
    print(f"outcome-review: {total} closed roles")
    for r, n in results.most_common():
        print(f"  {r}: {n}")
    if offers:
        print(f"  offer rate: {offers}/{total}")
    if by_source:
        print("  interviews/offers by source: " +
              ", ".join(f"{s} {n}" for s, n in by_source.most_common(3)))
    themes = [w for w, _ in words.most_common(5)]
    if themes:
        print("  recurring feedback words: " + ", ".join(themes))
    print("suggestion: review the themes above with the buyer; propose at "
          "most one adjustment (drop a title, revisit a requirement, or "
          "address the cited gap).")
    _record_run("monthly", results)


def _recommend_move(week):
    if not week:
        return ("no closures this week; keep the sweep running and "
                "review again next week.")
    top, n = Counter(o["result"] for o in week).most_common(1)[0]
    if top == "rejection":
        return (f"{n} rejection(s) this week: review the cited reasons and "
                "propose at most one adjustment (drop a title, revisit a "
                "requirement, or address the cited gap).")
    if top == "ghosted":
        return (f"{n} role(s) ghosted this week: confirm the follow-up nudges "
                "went out, then keep volume up.")
    if top == "offer":
        return (f"{n} offer(s) this week: double down on the titles and "
                "sources that produced them.")
    return (f"{n} '{top}' this week: review with the buyer and propose at "
            "most one adjustment.")


def _weekly(outcomes):
    today = datetime.now(timezone.utc).date()
    week = []
    for o in outcomes:
        try:
            d = datetime.strptime(str(o.get("date") or ""), "%Y-%m-%d").date()
        except ValueError:
            continue
        if 0 <= (today - d).days <= 7:
            week.append(o)
    results = Counter(o["result"] for o in week)
    print(f"outcome-review (weekly): {len(week)} roles closed in the last 7 days")
    for r, n in results.most_common():
        print(f"  {r}: {n}")
    runs = [r for r in _load_runs() if r.get("mode") == "weekly"][-3:]
    if len(runs) < 3:
        print(f"  pattern history: only {len(runs)} prior weekly run(s) "
              "stored; trends need more weeks before they mean anything.")
    else:
        for r in runs:
            parts = ", ".join(f"{k} {v}" for k, v in r.get("results", {}).items())
            print(f"  {r['date']}: {parts}" if parts else f"  {r['date']}: no closures")
        totals = [r.get("total", 0) for r in runs]
        if totals[-1] > totals[0]:
            print("  trend: closures rising across the last three weekly runs.")
        elif totals[-1] < totals[0]:
            print("  trend: closures falling across the last three weekly runs.")
        else:
            print("  trend: closures flat across the last three weekly runs.")
    print("suggestion: " + _recommend_move(week))
    _record_run("weekly", results)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--weekly", action="store_true",
                    help="weekly version: last 7 days, patterns across the "
                         "last three weekly runs, one recommended move")
    args = ap.parse_args()
    main(weekly=args.weekly)
