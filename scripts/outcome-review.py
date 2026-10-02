#!/usr/bin/env python3
"""Outcome feedback loop, v1. Reads every role's outcome.json and reports
what the market is actually saying, so scoring and strategy adjust on
evidence instead of hunches.

outcome.json contract (written by the interview-prep skill after close):
{"result": "offer"|"rejection"|"ghosted"|"withdrawn",
 "date": "YYYY-MM-DD",
 "stage_reached": "Applied|Interviewing|Decision",
 "feedback": "verbatim employer feedback, or empty"}

Score calibration: for each closed role the review also reads the score and
verdict recorded at scoring time (bank.json's judgment; falls back to
role.json's "score" field) and reports interview and offer rates by score
band (90-100, 80-89, 70-79, below 70) and by verdict
(apply/close_match/stretch). That table answers "do the scores predict
interviews?" on evidence instead of hunches.

Run on the first morning brief of each month. The agent reads the summary
and proposes at most one adjustment (a title to drop, a requirement to
revisit, a gap to address, or a scoring tweak the calibration table
justifies); the buyer decides.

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
            # Score join: the score and verdict recorded at scoring time
            # live in bank.json (the validated judgment); role.json's
            # "score" field is the fallback for roles scored before that
            # file existed.
            score, verdict = None, ""
            bp = folder / "bank.json"
            if bp.exists():
                try:
                    bank = json.loads(bp.read_text())
                    score, verdict = bank.get("score"), bank.get("verdict", "")
                except ValueError:
                    pass
            if score is None:
                score = role.get("score")
            outcomes.append({"company": role.get("company", folder.name),
                             "title": role.get("title", ""),
                             "source": role.get("source", "unknown"),
                             "score": score,
                             "verdict": verdict or role.get("verdict", ""),
                             **o})
    if not outcomes:
        print("outcome-review: no recorded outcomes yet. "
              "Outcomes are logged when a role closes.")
        return
    if weekly:
        _weekly(outcomes)
    else:
        _monthly(outcomes)


def _score_band(score):
    if not isinstance(score, (int, float)) or isinstance(score, bool):
        return None
    if score >= 90:
        return "90-100"
    if score >= 80:
        return "80-89"
    if score >= 70:
        return "70-79"
    return "below 70"


def _interviewed(o):
    return (o.get("stage_reached") in ("Interviewing", "Decision")
            or o.get("result") == "offer")


def _calibration_line(label, rows):
    n = len(rows)
    if not n:
        return f"  {label}: no closed roles"
    iv = sum(1 for o in rows if _interviewed(o))
    offers = sum(1 for o in rows if o.get("result") == "offer")
    return (f"  {label}: {n} closed, {iv} interviewed "
            f"({100 * iv // n}%), {offers} offers ({100 * offers // n}%)")


def _calibration_table(outcomes):
    scored = [o for o in outcomes if _score_band(o.get("score")) is not None]
    if not scored:
        return ["  score calibration: no recorded scores on closed roles yet; "
                "the table appears once scored roles close."]
    lines = ["  score calibration: do the scores predict interviews?"]
    for band in ("90-100", "80-89", "70-79", "below 70"):
        lines.append(_calibration_line(
            f"band {band}", [o for o in scored
                             if _score_band(o["score"]) == band]))
    for v in ("apply", "close_match", "stretch"):
        lines.append(_calibration_line(
            f"verdict {v}", [o for o in scored if o.get("verdict") == v]))
    return lines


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
    for line in _calibration_table(outcomes):
        print(line)
    themes = [w for w, _ in words.most_common(5)]
    if themes:
        print("  recurring feedback words: " + ", ".join(themes))
    print("suggestion: review the themes above with the buyer; propose at "
          "most one adjustment (drop a title, revisit a requirement, address "
          "the cited gap, or a scoring tweak the calibration table "
          "justifies).")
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
