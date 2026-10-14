#!/usr/bin/env python3
"""Build the buyer's tracker from canonical kit state. No separate source of truth.

Reads:  job-search-kit/config.json
        job-search-kit/applications/*/role.json   (buyer stage, score, salary, next step)
        job-search-kit/applications/*/receipt.json (receipt state, optional)
        job-search-kit/applications/*/outcome.json (outcome, optional)
        job-search-kit/approvals.log              (recent decisions)

Writes: job-search-kit/tracker.json  (machine state)
        job-search-kit/tracker.html  (the buyer-facing tracker)

Run every morning before the morning brief. The brief links the tracker;
chat is where decisions happen, the tracker is the record.
Buyer stages (references/pipeline-contract.json v2):
New, Up Next, Applied, Interviewing, Decision, Withdrawn.

Field-shape rule: role.json carries canonical objects in places
(references/role-schema.json: location is an object like
{"raw": ..., "city": ...}, never a plain string). Every field the tracker
renders goes through render_text(): dicts render as their raw field, and
nothing reaches html.escape as a non-string. Never assume a role.json
field is a plain string.
"""
import html
import json
import os
import pathlib
from datetime import date

KIT = pathlib.Path(os.environ.get("JOB_SEARCH_KIT",
                   pathlib.Path(__file__).resolve().parents[1])).resolve()
APPS = KIT / "applications"

STAGES = ["New", "Up Next", "Applied", "Interviewing", "Decision", "Withdrawn"]
# Contract keys (pipeline-contract.json) map to the same stages; the agent
# may write either the key or the display label. Anything unrecognized
# keeps its raw value and is flagged, never silently reset; flagged roles
# sort, count, and card as New so one bad value never kills the build.
STAGE_KEYS = {"new": "New", "up_next": "Up Next", "applied": "Applied",
              "interviewing": "Interviewing", "decision": "Decision",
              "withdrawn": "Withdrawn"}

BANDS = [(85, "strong fit"), (70, "good fit"), (55, "a stretch"),
         (40, "more gap than fit"), (0, "not for you")]


def band(score):
    try:
        s = float(score)
    except (TypeError, ValueError):
        return "not scored"
    for floor, name in BANDS:
        if s >= floor:
            return name
    return "not for you"


def load_json(p):
    try:
        return json.loads(pathlib.Path(p).read_text())
    except (OSError, ValueError):
        return {}


def render_text(value):
    """Coerce any role.json value to display text. Dicts render as their
    raw field (first non-empty string value as fallback, JSON as the last
    resort); None and missing values render as ""; anything else is
    stringified. html.escape only accepts strings, so every value rendered
    into tracker.html goes through here. Never pass a raw role.json value
    to html.escape."""
    if value is None:
        return ""
    if isinstance(value, dict):
        raw = value.get("raw")
        if isinstance(raw, str) and raw.strip():
            return raw
        for v in value.values():
            if isinstance(v, str) and v.strip():
                return v
        return json.dumps(value)
    if isinstance(value, str):
        return value
    return str(value)


def main():
    cfg = load_json(KIT / "config.json")
    buyer = render_text(cfg.get("name", "you"))
    roles = []
    if APPS.is_dir():
        for folder in sorted(APPS.iterdir()):
            if not folder.is_dir():
                continue
            role = load_json(folder / "role.json")
            if not role:
                continue
            stage = role.get("stage") or role.get("status") or "New"
            stage = STAGE_KEYS.get(str(stage).strip().lower(), stage)
            if stage not in STAGES:
                # Unrecognized stage (dogfood 2026-10-08: the agent wrote
                # "tailoring" and the sort below died with KeyError on the
                # flagged label). Never crash the whole build on one bad
                # value: the role keeps its raw value in a flagged display
                # label (never silently reset) but sorts, counts, and cards
                # as New, so the tracker still builds and the anomaly stays
                # visible to the agent and the buyer.
                base_stage = "New"
                stage = f"New (unrecognized stage: {role.get('stage')})"
            else:
                base_stage = stage
            receipt = load_json(folder / "receipt.json")
            outcome = load_json(folder / "outcome.json")
            roles.append({
                "folder": folder.name,
                "company": render_text(role.get("company", "?")),
                "title": render_text(role.get("title", "?")),
                "location": render_text(role.get("location", "")),
                "stage": stage,
                "base_stage": base_stage,
                "fit": band(role.get("score")),
                "salary": render_text(role.get("salary", "")),
                "next_step": render_text(role.get("next_step", "")),
                "apply_url": render_text(role.get("apply_url", "")),
                "receipt": render_text(receipt.get("state", "")),
                "outcome": render_text(outcome.get("result", "")),
                "updated": render_text(role.get("updated", "")),
            })
    order = {s: i for i, s in enumerate(STAGES)}
    roles.sort(key=lambda r: (order[r["base_stage"]], r["company"]))

    counts = {s: sum(1 for r in roles if r["base_stage"] == s) for s in STAGES}
    state = {"generated": date.today().isoformat(), "buyer": buyer,
             "counts": counts, "roles": roles}
    (KIT / "tracker.json").write_text(json.dumps(state, indent=1))

    esc = html.escape
    cards = []
    for s in STAGES:
        in_stage = [r for r in roles if r["base_stage"] == s]
        if not in_stage and s not in ("New", "Up Next"):
            continue
        cards.append(f"<h2>{esc(s)} ({len(in_stage)})</h2>")
        if not in_stage:
            cards.append("<p class='quiet'>Nothing here right now.</p>")
        for r in in_stage:
            line = (f"<div class='card'><b>{esc(r['title'])}</b> — "
                    f"{esc(r['company'])}"
                    + (f" · {esc(r['location'])}" if r["location"] else "")
                    + f"<br><span class='fit'>{esc(r['fit'])}</span>"
                    + (f" · {esc(r['salary'])}" if r["salary"] else "")
                    + (f"<br><span class='quiet'>Stage note: {esc(r['stage'])}</span>"
                       if r["stage"] != r["base_stage"] else ""))
            if r["receipt"]:
                line += f"<br>Receipt: {esc(r['receipt'])}"
            if r["outcome"]:
                line += f"<br>Outcome: {esc(r['outcome'])}"
            if r["next_step"]:
                line += f"<br>Next step: {esc(r['next_step'])}"
            if r["apply_url"]:
                line += (f"<br><a href='{esc(r['apply_url'])}'>"
                         f"Open application</a>")
            cards.append(line + "</div>")

    page = f"""<!doctype html><html><head><meta charset="utf-8">
<title>Job tracker — {esc(buyer)}</title>
<style>body{{font-family:sans-serif;max-width:640px;margin:2em auto;padding:0 1em}}
.card{{border:1px solid #ddd;border-radius:8px;padding:0.8em;margin:0.6em 0}}
.fit{{color:#2a7}} .quiet{{color:#888}}</style></head><body>
<h1>Job tracker</h1>
<p class="quiet">Updated {state['generated']} · counts: """ + \
        ", ".join(f"{s}: {counts[s]}" for s in STAGES if counts[s]) + \
        "</p>\n" + "\n".join(cards) + "</body></html>"
    (KIT / "tracker.html").write_text(page)
    print(f"tracker: {len(roles)} roles, " +
          ", ".join(f"{s} {counts[s]}" for s in STAGES if counts[s]))


if __name__ == "__main__":
    main()
