#!/usr/bin/env python3
"""Canonical role schema: dumb mechanical parts only (schema_version 1).

Design rule: the script never interprets. It maps fields
(Adzuna salary_min -> pay.min) and validates SHAPE against
references/role-schema.json (required fields present, enums valid,
provenance labels valid). It fails loudly on shape violations and never
second-guesses content.

All semantic fill is the agent's job in the JD reading pass
(skills/job-sourcing/SKILL.md, Step 3): the reading subagent reads the
posting text and writes the canonical fields itself (work_mode, pay
interpretation, location resolution, requirements/skills list,
deal-breakers, canonical_url, verified_at), each tagged with provenance.
Precedence the agent enforces: JD text beats API beats card parse.

Provenance vocabulary:
  direct   - a structured source published it (Adzuna salary_min/max) or the
             employer wrote it (JD verbatim quote, agent-read).
  parsed   - scraped out of markup (card HTML, badge text).
  inferred - filled by rule, never stated. Unknown pay stays null with
             source inferred, never a drop.
"""

import json
import html
import pathlib
from datetime import datetime, timezone

_SCHEMA_PATH = pathlib.Path(__file__).resolve().parents[2] / "references" / "role-schema.json"

# Adzuna country code -> ISO currency. Pure lookup, no interpretation.
_ADZUNA_CURRENCY = {
    "ca": "CAD", "us": "USD", "uk": "GBP", "gb": "GBP", "au": "AUD",
    "ie": "EUR", "de": "EUR", "fr": "EUR", "nl": "EUR", "es": "EUR",
    "it": "EUR", "in": "INR", "sg": "SGD", "ae": "AED", "ch": "CHF",
    "br": "BRL", "mx": "MXN", "za": "ZAR", "nz": "NZD",
}

_PROVENANCE = ("direct", "parsed", "inferred")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _base_role(role_id, title, company, source_name, query, source_url,
               first_seen, fetched_at=None):
    """Skeleton every adapter fills in. requirements starts empty; the
    agent's scoring step writes it."""
    return {
        "schema_version": 1,
        "role_id": role_id,
        "req_id": None,
        "canonical_url": None,
        "source": {
            "name": source_name,
            "fetched_at": fetched_at or _now(),
            "query": query or "",
            "source_url": source_url or "",
        },
        "title": title,
        "company": company,
        "location": {"raw": "", "city": None, "region": None, "country": None,
                     "is_remote": False, "source": "inferred"},
        "work_mode": "unknown",
        "employment_type": None,
        "pay": {"min": None, "max": None, "currency": None,
                "source": "inferred", "raw_text": None},
        "dates": {"posted_date": None, "first_seen": first_seen,
                  "verified_at": None},
        "description_ref": None,
        "deal_breakers_hit": [],
        "reading": {"summary_2line": None, "deal_breaker_language": None},
        "requirements": [],
        "field_provenance": {},
    }


def _prov(role, field_path, origin):
    if origin not in _PROVENANCE:
        raise ValueError(f"bad provenance {origin!r} for {field_path}")
    role["field_provenance"][field_path] = origin


def _adzuna_pay_display(low, high, currency):
    """Deterministic formatting of the published numbers. Not a claim,
    just the display string the sweep already prints."""
    cur = f"{currency} " if currency else ""
    if isinstance(low, (int, float)) and isinstance(high, (int, float)):
        return f"{cur}{low:,.0f}\u2013{high:,.0f} (Adzuna indexed)"
    if isinstance(low, (int, float)):
        return f"{cur}{low:,.0f}+ (Adzuna indexed)"
    if isinstance(high, (int, float)):
        return f"Up to {cur}{high:,.0f} (Adzuna indexed)"
    return None


def normalize_adzuna(job, country_code="ca", query="",
                     first_seen=None, fetched_at=None):
    """Adzuna API result dict -> canonical role. Pure field mapping.

    salary_min/salary_max are published numbers, so pay is direct.
    Adzuna carries its own id, not the employer's requisition id, so
    req_id stays null. location.raw is verbatim what the API printed;
    any buyer-country normalization stays in the sweep's lead, not here.
    canonical_url stays null: the Adzuna redirect_url is discovery
    evidence only and must never pose as the apply link.
    """
    job = job or {}
    job_id = str(job.get("id") or "").strip()
    title = html.unescape(str(job.get("title") or "")).strip()
    company = html.unescape(str((job.get("company") or {}).get("display_name") or "")).strip()
    location_raw = html.unescape(str((job.get("location") or {}).get("display_name") or "")).strip()

    role = _base_role(
        role_id="adzuna-" + job_id,
        title=title, company=company,
        source_name="adzuna", query=query,
        source_url=str(job.get("redirect_url") or "").strip(),
        first_seen=first_seen or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        fetched_at=fetched_at,
    )
    _prov(role, "title", "direct")
    _prov(role, "company", "direct")
    _prov(role, "role_id", "direct")

    role["location"]["raw"] = location_raw
    _prov(role, "location.raw", "direct")
    _prov(role, "location", "inferred")

    low, high = job.get("salary_min"), job.get("salary_max")
    currency = _ADZUNA_CURRENCY.get(country_code, "") or None
    if isinstance(low, (int, float)) or isinstance(high, (int, float)):
        role["pay"] = {
            "min": float(low) if isinstance(low, (int, float)) else None,
            "max": float(high) if isinstance(high, (int, float)) else None,
            "currency": currency,
            "source": "direct",
            "raw_text": _adzuna_pay_display(low, high, currency),
        }
    _prov(role, "pay", "direct")

    posted = str(job.get("created") or "")[:10] or None
    role["dates"]["posted_date"] = posted
    if posted:
        _prov(role, "dates.posted_date", "direct")
    return role


def normalize_linkedin(lead, first_seen=None, fetched_at=None):
    """LinkedIn guest-endpoint lead dict -> canonical role. Pure field mapping.

    The guest cards carry no salary and no employer requisition id, so pay
    stays unknown (source inferred, never a drop) and req_id stays null.
    Title/company/location were regex-parsed out of card HTML, so their
    provenance is parsed. The card link is a LinkedIn URL, not the
    employer's ATS link, so canonical_url waits for the reading pass.
    """
    lead = lead or {}
    jid = str(lead.get("id") or "").replace("li-", "")
    role = _base_role(
        role_id="li-" + jid,
        title=str(lead.get("title") or "").strip(),
        company=str(lead.get("company") or "").strip(),
        source_name="linkedin", query=str(lead.get("query") or ""),
        source_url=str(lead.get("url") or "").strip(),
        first_seen=first_seen or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        fetched_at=fetched_at,
    )
    _prov(role, "title", "parsed")
    _prov(role, "company", "parsed")
    _prov(role, "role_id", "parsed")

    role["location"]["raw"] = str(lead.get("location") or "")
    _prov(role, "location.raw", "parsed")
    _prov(role, "location", "inferred")

    _prov(role, "pay", "inferred")

    posted = str(lead.get("posted") or "")[:10] or None
    role["dates"]["posted_date"] = posted
    if posted:
        _prov(role, "dates.posted_date", "parsed")
    return role


def validate_role(role):
    """Shape-only check against references/role-schema.json.

    Required fields present, schema_version const, enums valid
    (work_mode, pay.source, location.source, requirement categories),
    provenance labels valid, basic types sane. Returns a list of error
    strings; empty means valid. Never judges content: a weird-but-shaped
    role passes, a misshaped one fails loudly.
    """
    errors = []
    try:
        schema = json.loads(_SCHEMA_PATH.read_text())
    except Exception as exc:
        return [f"cannot read schema file: {exc}"]
    if not isinstance(role, dict):
        return ["role is not an object"]

    for field in schema.get("required", []):
        if field not in role:
            errors.append(f"missing required field: {field}")
    const = schema["properties"]["schema_version"].get("const")
    if role.get("schema_version") != const:
        errors.append(f"schema_version must be {const}")

    def enum_check(path, value, allowed):
        if value not in allowed:
            errors.append(f"{path}: {value!r} not in {sorted(allowed)}")

    props = schema["properties"]
    enum_check("work_mode", role.get("work_mode"),
               set(props["work_mode"]["enum"]))
    pay = role.get("pay") if isinstance(role.get("pay"), dict) else {}
    enum_check("pay.source", pay.get("source"),
               set(props["pay"]["properties"]["source"]["enum"]))
    for key in ("min", "max"):
        val = pay.get(key)
        if val is not None and not isinstance(val, (int, float)):
            errors.append(f"pay.{key}: {val!r} is not a number")
    for fp, origin in (role.get("field_provenance") or {}).items():
        if origin not in _PROVENANCE:
            errors.append(f"field_provenance[{fp}]: bad origin {origin!r}")
    loc = role.get("location") if isinstance(role.get("location"), dict) else {}
    enum_check("location.source", loc.get("source"),
               set(props["location"]["properties"]["source"]["enum"]))
    stage = role.get("stage")
    if stage is not None:
        enum_check("stage", stage, set(props["stage"]["enum"]))
    for field in ("title", "company", "role_id"):
        val = role.get(field)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"{field}: must be a non-empty string")

    reqs = role.get("requirements", [])
    if not isinstance(reqs, list):
        errors.append("requirements: must be an array")
    else:
        allowed_cat = set(props["requirements"]["items"]["properties"]["category"]["enum"])
        for i, rq in enumerate(reqs):
            if not isinstance(rq, dict):
                errors.append(f"requirements[{i}]: must be an object")
                continue
            for f in ("req_id", "label", "category"):
                if f not in rq:
                    errors.append(f"requirements[{i}]: missing {f}")
            if rq.get("category") not in allowed_cat:
                errors.append(f"requirements[{i}].category: {rq.get('category')!r} "
                              f"not in {sorted(allowed_cat)}")
            for f in ("req_id", "label"):
                if f in rq and (not isinstance(rq[f], str) or not rq[f].strip()):
                    errors.append(f"requirements[{i}].{f}: must be a non-empty string")
    return errors
