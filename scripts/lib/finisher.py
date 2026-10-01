#!/usr/bin/env python3
"""Mechanical core of the resume-finisher skill. Stdlib only.

The agent's judgment (prose, priority ranking, question wording) stays with
the agent; these commands make the mechanical parts checkable:

  sweep <bank.json> <resume.json>
      Unused proofs and incomplete story cards (story:<id> groups missing a
      context/mechanism/outcome facet).
  placement <jd.json> <resume.json>
      For each ranked JD priority, whether its strongest proof sits in
      Selected Impact or the top half of page one; names the buried ones.
  verify <bank.json> <resume.json> [--current-role NAME] [--answers answers.json]
      Every number traces to a cited proof (or a folded buyer answer); every
      cited proof resolves; no line copies a proof verbatim; per-role bullet
      caps hold (6 current, 3 earlier). Exit 0 pass, 1 fail.
  ledger-add <gaps.md> --affects TEXT --question TEXT --impact 1-5 [--choices "a|b|c"]
      Append a gap. Errors when 10 are already outstanding.
  ledger-answer <gaps.md> <gap-id> --proof-id E7
      Mark a gap answered and record the new proof id.
  brief-questions <gaps.md>
      Up to 2 outstanding gaps, easiest ask first, in brief-ready form.

resume.json: {"lines": [{"line_id", "section", "text", "proof_ids": [...], "role"}]}
  section is one of: selected_impact, profile, experience, skills, education.
jd.json: {"priorities": [{"rank": 1, "passage": "...", "proof_ids": ["E5", ...]}]}
  proof_ids strongest first.
"""
import json
import re
import sys
from pathlib import Path

NUMBER_RE = re.compile(r"\$?[\d,]+(?:\.\d+)?%?")
GAP_RE = re.compile(r"##\s+(G\d+)\s+\[(open|asked|answered|folded)\]\s+impact\s+(\d+)")
LEDGER_HEAD = "# Gap ledger"
MAX_OPEN_GAPS = 10


def load(path):
    return json.loads(Path(path).read_text())


def norm(s):
    return re.sub(r"\s+", " ", s).strip().lower()


def cmd_sweep(bank_p, resume_p):
    bank, resume = load(bank_p), load(resume_p)
    cited = {pid for line in resume["lines"] for pid in line.get("proof_ids", [])}
    unused = [p["proof_id"] for p in bank["proofs"] if p["proof_id"] not in cited]
    cards = {}
    for p in bank["proofs"]:
        story = next((t.split(":", 1)[1] for t in p.get("tags", [])
                      if t.startswith("story:")), None)
        facet = next((t.split(":", 1)[1] for t in p.get("tags", [])
                      if t.startswith("facet:")), None)
        if story:
            cards.setdefault(story, set()).add(facet)
    need = {"context", "mechanism", "outcome"}
    incomplete = [{"story": s, "have": sorted(f for f in fs if f),
                   "missing": sorted(need - fs)}
                  for s, fs in sorted(cards.items()) if not need <= fs]
    print(json.dumps({"unused_proofs": unused, "incomplete_cards": incomplete},
                     indent=2))


def top_half_positions(resume):
    si = [i for i, l in enumerate(resume["lines"])
          if l["section"] == "selected_impact"]
    exp = [i for i, l in enumerate(resume["lines"])
           if l["section"] == "experience"]
    return set(si) | set(exp[: (len(exp) + 1) // 2])


def cmd_placement(jd_p, resume_p):
    jd, resume = load(jd_p), load(resume_p)
    keep = top_half_positions(resume)
    line_by_proof = {}
    for i, line in enumerate(resume["lines"]):
        for pid in line.get("proof_ids", []):
            line_by_proof.setdefault(pid, (line["line_id"], i))
    buried = []
    for pr in sorted(jd["priorities"], key=lambda p: p["rank"]):
        if not pr.get("proof_ids"):
            continue
        pid = pr["proof_ids"][0]
        loc = line_by_proof.get(pid)
        if loc is None or loc[1] not in keep:
            buried.append({"priority_rank": pr["rank"], "passage": pr["passage"],
                           "proof_id": pid,
                           "line_id": loc[0] if loc else None,
                           "position": (loc[1] + 1) if loc else None})
    print(json.dumps({"buried": buried}, indent=2))


def cmd_verify(bank_p, resume_p, current_role=None, answers_p=None):
    bank, resume = load(bank_p), load(resume_p)
    proofs = {p["proof_id"]: p["text"] for p in bank["proofs"]}
    extra = {}
    if answers_p:
        for a in load(answers_p):
            extra[a["proof_id"]] = a["text"]
    errors = []
    per_role = {}
    for line in resume["lines"]:
        lid = line["line_id"]
        cited = [proofs[pid] for pid in line.get("proof_ids", [])
                 if pid in proofs]
        cited += [extra[pid] for pid in line.get("proof_ids", [])
                  if pid in extra]
        for pid in line.get("proof_ids", []):
            if pid not in proofs and pid not in extra:
                errors.append(f"{lid}: cites unknown proof {pid}")
        for t in cited:
            if norm(line["text"]) == norm(t):
                errors.append(f"{lid}: copies proof text verbatim")
        for m in NUMBER_RE.finditer(line["text"]):
            num = m.group(0)
            if not any(num in t for t in cited):
                errors.append(f"{lid}: number {num} traces to no cited proof")
        if line["section"] == "experience":
            role = line.get("role", "?")
            per_role[role] = per_role.get(role, 0) + 1
    for role, n in per_role.items():
        cap = 6 if role == current_role else 3
        if n > cap:
            errors.append(f"role {role}: {n} bullets exceeds cap {cap}")
    if errors:
        print("\n".join("FAIL: " + e for e in errors))
        return 1
    print("OK: every number traces to a cited proof; caps hold; no verbatim copies")
    return 0


def parse_ledger(path):
    gaps = []
    cur = None
    p = Path(path)
    if not p.exists():
        return gaps
    for raw in p.read_text().splitlines():
        line = raw.strip()
        m = GAP_RE.match(line)
        if m:
            cur = {"id": m.group(1), "status": m.group(2),
                   "impact": int(m.group(3)), "affects": "", "question": "",
                   "choices": "", "proof_id": ""}
            gaps.append(cur)
            continue
        if cur is not None:
            if line.startswith("affects:"):
                cur["affects"] = line[len("affects:"):].strip()
            elif line.startswith("question:"):
                cur["question"] = line[len("question:"):].strip()
            elif line.startswith("choices:"):
                cur["choices"] = line[len("choices:"):].strip()
            elif line.startswith("proof:"):
                cur["proof_id"] = line[len("proof:"):].strip()
    return gaps


def write_ledger(path, gaps):
    out = [LEDGER_HEAD, ""]
    for g in gaps:
        out.append(f"## {g['id']} [{g['status']}] impact {g['impact']}")
        out.append(f"affects: {g['affects']}")
        out.append(f"question: {g['question']}")
        if g["choices"]:
            out.append(f"choices: {g['choices']}")
        if g["proof_id"]:
            out.append(f"proof: {g['proof_id']}")
        out.append("")
    Path(path).write_text("\n".join(out))


def cmd_ledger_add(path, affects, question, impact, choices):
    gaps = parse_ledger(path)
    outstanding = [g for g in gaps if g["status"] in ("open", "asked")]
    if len(outstanding) >= MAX_OPEN_GAPS:
        print(f"FAIL: ledger already holds {MAX_OPEN_GAPS} outstanding gaps; "
              f"fold or retire one first", file=sys.stderr)
        return 1
    nxt = max([int(g["id"][1:]) for g in gaps] or [0]) + 1
    gaps.append({"id": f"G{nxt}", "status": "open", "impact": int(impact),
                 "affects": affects, "question": question,
                 "choices": choices or "", "proof_id": ""})
    write_ledger(path, gaps)
    print(f"OK: gap G{nxt} recorded as open")
    return 0


def cmd_ledger_answer(path, gap_id, proof_id):
    gaps = parse_ledger(path)
    for g in gaps:
        if g["id"] == gap_id:
            g["status"] = "answered"
            g["proof_id"] = proof_id
            write_ledger(path, gaps)
            print(f"OK: {gap_id} marked answered by {proof_id}")
            return 0
    print(f"FAIL: no gap {gap_id} in {path}", file=sys.stderr)
    return 1


def cmd_brief_questions(path):
    gaps = [g for g in parse_ledger(path) if g["status"] in ("open", "asked")]
    gaps.sort(key=lambda g: (0 if g["choices"] else 1, -g["impact"], g["id"]))
    for g in gaps[:2]:
        print(f"GAP {g['id']} [impact {g['impact']}] — 30 seconds, reply and move on:")
        print(f"Q: {g['question']}")
        if g["choices"]:
            for i, c in enumerate(g["choices"].split("|")):
                print(f"  {chr(65 + i)}) {c.strip()}")
        else:
            print("  (one line, or a quick voice note)")
        print()


def usage():
    print(__doc__.strip().split("\n\n")[0], file=sys.stderr)
    return 2


def main(argv):
    if len(argv) < 2:
        return usage()
    cmd, rest = argv[1], argv[2:]
    if cmd == "sweep" and len(rest) == 2:
        cmd_sweep(*rest)
        return 0
    if cmd == "placement" and len(rest) == 2:
        cmd_placement(*rest)
        return 0
    if cmd == "verify" and len(rest) >= 2:
        current_role, answers_p = None, None
        i = 2
        while i < len(rest):
            if rest[i] == "--current-role" and i + 1 < len(rest):
                current_role = rest[i + 1]
                i += 2
            elif rest[i] == "--answers" and i + 1 < len(rest):
                answers_p = rest[i + 1]
                i += 2
            else:
                return usage()
        return cmd_verify(rest[0], rest[1], current_role, answers_p)
    if cmd == "ledger-add" and len(rest) >= 1:
        affects = question = impact = choices = ""
        i = 1
        while i < len(rest):
            if rest[i] == "--affects" and i + 1 < len(rest):
                affects = rest[i + 1]
                i += 2
            elif rest[i] == "--question" and i + 1 < len(rest):
                question = rest[i + 1]
                i += 2
            elif rest[i] == "--impact" and i + 1 < len(rest):
                impact = rest[i + 1]
                i += 2
            elif rest[i] == "--choices" and i + 1 < len(rest):
                choices = rest[i + 1]
                i += 2
            else:
                return usage()
        if not (affects and question and impact):
            return usage()
        return cmd_ledger_add(rest[0], affects, question, impact, choices)
    if cmd == "ledger-answer" and len(rest) == 4 and rest[2] == "--proof-id":
        return cmd_ledger_answer(rest[0], rest[1], rest[3])
    if cmd == "brief-questions" and len(rest) == 1:
        cmd_brief_questions(rest[0])
        return 0
    return usage()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
