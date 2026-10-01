#!/usr/bin/env python3
"""Search and traverse the buyer's evidence bank (evidence-bank.json).

The mechanical layer under KB search: keyword search, tag and entity
filters, single-page reads, and link traversal. Relevance judgment stays
with the agent reading the results; this script only finds and follows.

Usage:
    python3 kb_search.py search <bank> <keyword...>
    python3 kb_search.py tag <bank> <tag>
    python3 kb_search.py entity <bank> <entity_id>
    python3 kb_search.py page <bank> <page_id>
    python3 kb_search.py traverse <bank> <proof_id|page_id|entity_id>

Output is JSON on stdout: {"ok": true, ...} or {"ok": false, "error": ...}.
Exit code is 0 on success, 1 on usage errors or unreadable bank.
"""

import json
import sys


def load_bank(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:
        fail(f"cannot read bank: {exc}")


def fail(msg):
    print(json.dumps({"ok": False, "error": msg}))
    sys.exit(1)


def ok(payload):
    print(json.dumps({"ok": True, **payload}, ensure_ascii=False))
    sys.exit(0)


def proof_by_id(bank, proof_id):
    for proof in bank.get("proofs", []):
        if proof.get("proof_id") == proof_id:
            return proof
    return None


def page_by_id(bank, page_id):
    for page in bank.get("wiki", []):
        if page.get("page_id") == page_id:
            return page
    return None


def entity_by_id(bank, entity_id):
    for entity in bank.get("entities", []):
        if entity.get("entity_id") == entity_id:
            return entity
    return None


def cmd_search(bank, words):
    needle = " ".join(words).lower()
    if not needle.strip():
        fail("search needs at least one keyword")
    hits = []
    for proof in bank.get("proofs", []):
        hay = " ".join([
            proof.get("text", ""),
            " ".join(proof.get("tags", [])),
            " ".join(proof.get("entity_ids", [])),
        ]).lower()
        if needle in hay:
            hits.append({"kind": "proof", "id": proof.get("proof_id"),
                         "text": proof.get("text", "")[:200]})
    for entity in bank.get("entities", []):
        hay = " ".join([entity.get("name", ""),
                        " ".join(entity.get("aliases", []))]).lower()
        if needle in hay:
            hits.append({"kind": "entity", "id": entity.get("entity_id"),
                         "text": entity.get("name", "")})
    for page in bank.get("wiki", []):
        hay = " ".join([page.get("title", ""), page.get("body", ""),
                        " ".join(page.get("tags", []))]).lower()
        if needle in hay:
            hits.append({"kind": "page", "id": page.get("page_id"),
                         "text": page.get("title", "")})
    ok({"results": hits, "count": len(hits)})


def cmd_tag(bank, args):
    if not args:
        fail("tag needs a tag name")
    tag = args[0].lower()
    hits = [{"kind": "proof", "id": p.get("proof_id"), "text": p.get("text", "")[:200]}
            for p in bank.get("proofs", [])
            if tag in [t.lower() for t in p.get("tags", [])]]
    ok({"results": hits, "count": len(hits)})


def cmd_entity(bank, args):
    if not args:
        fail("entity needs an entity_id")
    entity_id = args[0]
    if entity_by_id(bank, entity_id) is None:
        fail(f"unknown entity {entity_id!r}")
    hits = [{"kind": "proof", "id": p.get("proof_id"), "text": p.get("text", "")[:200]}
            for p in bank.get("proofs", [])
            if entity_id in p.get("entity_ids", [])]
    ok({"entity": entity_id, "results": hits, "count": len(hits)})


def cmd_page(bank, args):
    if not args:
        fail("page needs a page_id")
    page = page_by_id(bank, args[0])
    if page is None:
        fail(f"unknown page {args[0]!r}")
    ok({"page": page})


def cmd_traverse(bank, args):
    if not args:
        fail("traverse needs a proof_id, page_id, or entity_id")
    node_id = args[0]
    neighborhood = {"node": node_id}

    proof = proof_by_id(bank, node_id)
    if proof is not None:
        neighborhood["kind"] = "proof"
        neighborhood["proof"] = proof
        neighborhood["entities"] = [e for e in
                                    (entity_by_id(bank, eid)
                                     for eid in proof.get("entity_ids", []))
                                    if e is not None]
        neighborhood["cited_by_pages"] = [
            {"page_id": pg.get("page_id"), "title": pg.get("title")}
            for pg in bank.get("wiki", [])
            if node_id in pg.get("proof_ids", [])]
        neighborhood["cited_by_lines"] = [
            {"line_id": ln.get("line_id")}
            for ln in bank.get("base_lines", [])
            if node_id in ln.get("proof_ids", [])]
        ok({"neighborhood": neighborhood})

    page = page_by_id(bank, node_id)
    if page is not None:
        neighborhood["kind"] = "page"
        neighborhood["page"] = page
        neighborhood["proofs"] = [p for p in
                                  (proof_by_id(bank, pid)
                                   for pid in page.get("proof_ids", []))
                                  if p is not None]
        neighborhood["linked_pages"] = [
            {"page_id": pg.get("page_id"), "title": pg.get("title")}
            for pg in (page_by_id(bank, lid) for lid in page.get("links", []))
            if pg is not None]
        neighborhood["entities"] = [e for e in
                                    (entity_by_id(bank, eid)
                                     for eid in page.get("entity_ids", []))
                                    if e is not None]
        ok({"neighborhood": neighborhood})

    entity = entity_by_id(bank, node_id)
    if entity is not None:
        neighborhood["kind"] = "entity"
        neighborhood["entity"] = entity
        neighborhood["proofs"] = [
            {"proof_id": p.get("proof_id"), "text": p.get("text", "")[:200]}
            for p in bank.get("proofs", [])
            if node_id in p.get("entity_ids", [])]
        neighborhood["pages"] = [
            {"page_id": pg.get("page_id"), "title": pg.get("title")}
            for pg in bank.get("wiki", [])
            if node_id in pg.get("entity_ids", [])]
        ok({"neighborhood": neighborhood})

    fail(f"unknown id {node_id!r}")


COMMANDS = {
    "search": cmd_search,
    "tag": cmd_tag,
    "entity": cmd_entity,
    "page": cmd_page,
    "traverse": cmd_traverse,
}


def main(argv):
    if len(argv) < 3 or argv[1] not in COMMANDS:
        fail("usage: kb_search.py {search|tag|entity|page|traverse} <bank> [args...]")
    bank = load_bank(argv[2])
    cmd = COMMANDS[argv[1]]
    if argv[1] == "search":
        cmd(bank, argv[3:])
    else:
        cmd(bank, argv[3:])


if __name__ == "__main__":
    main(sys.argv)
