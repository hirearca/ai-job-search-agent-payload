"""reading_gate.py -- mechanical gates for the JD reading-pass output.

The scoring judgment has a mechanical validator (bank_gate.py validate-bank);
the reading pass that feeds it had none. Two reading-pass runs violated the
prompt's work-mode hard rules (a reader missed "in-office 5d/wk"; a reader set
work_mode=onsite but dropped=false, contradicting the prompt's hard rule that
a work-mode mismatch drops). Mechanism over prose: this script validates the
reading-pass JSON against the buyer's config before anything moves downstream.
Nothing unvalidated moves downstream.

What this gate CAN catch: internal contradictions in the reader's own output
(dropped=true with no reason, reason "work mode" with work_mode=onsite for a
remote-only buyer but dropped=false, a deal-breaker drop with no verbatim
sentence, a pay drop when the top of the range is not below the floor), and
contradictions against the buyer's config (work_mode not in the buyer's
accepted work_modes while dropped=false).

What this gate CANNOT catch: a reader semantic error. If the reader misreads
the posting and records work_mode=remote for an in-office role (the Metrolinx
class), no mechanical check can see it: the output is internally consistent,
so the gate passes. Catching misreads is a sampling/re-read job, not a gate
job. The prompt (references/reading-pass-prompt.md) remains the primary
defense against misreads; this gate is the backstop for contradictions.

JSON shapes:
  reading.json: {"pay": {"min": <number|null>, "max": <number|null>,
                         "currency": <string|null>,
                         "raw_text": <string|null>,
                         "source": "direct"|"inferred"},
                 "work_mode": "remote"|"hybrid"|"onsite"|"unknown",
                 "location": {...},
                 "employment_type": <string|null>,
                 "deal_breakers_hit": [{"name": <named deal-breaker>,
                                        "language": <verbatim sentence>}],
                 "apply_url_found": <string|null>,
                 "summary_2line": <string>,
                 "requirements_raw": [...],
                 "drop": {"dropped": <bool>, "reason": "work mode"|"deal-breaker"|"pay"|null}}
  config.json:  the buyer config; the gate reads "work_modes" (array, a subset
                of remote/hybrid/onsite) and "pay_floor" (a number, or a string
                holding one, e.g. "CA$130,000 base"). Per the canonical config
                schema these live under "requirements" (requirements.work_modes
                / requirements.pay_floor); the gate reads the nested keys first
                and falls back to the top level for older flat configs.

Usage:
  python3 reading_gate.py validate-reading reading.json config.json
      exit 0 = pass. exit 1 = gate failure (reason on stderr).
      Every gate failure prints a one-sentence plain-language explanation
      after the mechanical message, because the buyer is not technical.

Stdlib only.
"""

from __future__ import annotations

import json
import re
import sys

WORK_MODES = {"remote", "hybrid", "onsite", "unknown"}
DROP_REASONS = {"work mode", "deal-breaker", "pay"}

# Plain-language explanation for every gate failure. The buyer is not
# technical: alongside any mechanical message, a failure also states in one
# sentence what went wrong and what to do next.
_PLAIN = {
    "validate-reading": "In plain terms: the reading of this job posting contradicts itself or your requirements, so it cannot be trusted to score. Have the agent re-read the posting and re-run.",
}


class GateFailure(Exception):
    """A mechanical gate rejected the reading-pass output."""


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise GateFailure("top-level JSON must be an object")
    return data


def _buyer(config: dict, key: str):
    """Read a buyer requirement from the canonical config schema.

    The schema nests requirements under "requirements" (requirements.work_modes
    / requirements.pay_floor); older flat configs carried them at the top
    level. The nested key wins when present, the top level is the fallback.
    """
    req = config.get("requirements")
    if isinstance(req, dict) and req.get(key) is not None:
        return req.get(key)
    return config.get(key)


def _pay_floor(config: dict) -> float | None:
    """The buyer's pay floor as a plain number, or None when unstated.

    The config schema carries pay_floor as a string like "CA$130,000 base";
    a bare number is also accepted. No currency conversion is attempted:
    the gate compares stated numbers only, and a currency mismatch is for
    the reader to settle, not the gate.
    """
    raw = _buyer(config, "pay_floor")
    if raw is None:
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    if isinstance(raw, str):
        digits = re.sub(r"[^\d.]", "", raw)
        if digits:
            try:
                return float(digits)
            except ValueError:
                return None
    return None


def validate_reading(reading: dict, config: dict) -> None:
    """Mechanically validate one reading-pass output against the buyer config.

    Raises GateFailure on any internal contradiction or any contradiction
    with the buyer's work_modes / pay_floor. A semantically wrong but
    internally consistent read passes; see the module docstring.
    """
    work_mode = reading.get("work_mode")
    if work_mode not in WORK_MODES:
        raise GateFailure(
            f"reading: work_mode must be one of remote/hybrid/onsite/unknown, "
            f"got {work_mode!r}")
    drop = reading.get("drop")
    if not isinstance(drop, dict):
        raise GateFailure("reading: drop must be an object with dropped and reason")
    dropped = drop.get("dropped")
    if not isinstance(dropped, bool):
        raise GateFailure("reading: drop.dropped must be true or false")
    reason = drop.get("reason")
    if reason is not None and reason not in DROP_REASONS:
        raise GateFailure(
            f"reading: drop.reason must be one of work mode/deal-breaker/pay, "
            f"got {reason!r}")
    if dropped and reason is None:
        raise GateFailure(
            "reading: the role is marked dropped but no reason is recorded; "
            "a drop always names one of work mode, deal-breaker, or pay")
    if not dropped and reason is not None:
        raise GateFailure(
            f"reading: the role is kept but carries a drop reason {reason!r}; "
            "a kept role carries no reason")

    # The buyer's accepted work modes. Absent or empty means nothing is
    # excludable: without stated modes there is no mismatch to check, so
    # work-mode drops fail and non-drops pass.
    buyer_modes = set(_buyer(config, "work_modes") or [])
    mode_known = work_mode != "unknown"
    mode_accepted = (not buyer_modes) or work_mode in buyer_modes

    if reason == "work mode":
        if not mode_known:
            raise GateFailure(
                "reading: dropped for 'work mode' but work_mode is unknown; "
                "a work-mode drop requires the posting to state a work mode")
        if mode_accepted:
            raise GateFailure(
                f"reading: dropped for 'work mode' but work_mode "
                f"{work_mode!r} is one of the buyer's accepted modes; "
                "this drop contradicts the buyer's own requirements")
    if reason == "deal-breaker":
        hits = reading.get("deal_breakers_hit")
        if not isinstance(hits, list) or not hits:
            raise GateFailure(
                "reading: dropped for 'deal-breaker' but deal_breakers_hit "
                "is empty; a deal-breaker drop names the tripped deal-breaker "
                "and the posting's verbatim sentence")
        for hit in hits:
            if not isinstance(hit, dict):
                raise GateFailure(
                    "reading: every deal_breakers_hit entry must be an object")
            language = hit.get("language")
            if not isinstance(language, str) or not language.strip():
                raise GateFailure(
                    f"reading: deal-breaker {hit.get('name')!r} has no "
                    "verbatim posting sentence; the drop needs the exact "
                    "words that tripped it")
    if reason == "pay":
        pay = reading.get("pay") or {}
        if not isinstance(pay, dict):
            raise GateFailure("reading: pay must be an object")
        low, high = pay.get("min"), pay.get("max")
        if not isinstance(low, (int, float)) or not isinstance(high, (int, float)):
            raise GateFailure(
                "reading: dropped for 'pay' but the pay range is not stated "
                "as numbers; only a stated range below the floor drops a role")
        floor = _pay_floor(config)
        if floor is None:
            raise GateFailure(
                "reading: dropped for 'pay' but the buyer's pay_floor is "
                "unstated; a pay drop needs a floor to drop under")
        if high >= floor:
            raise GateFailure(
                f"reading: dropped for 'pay' but the range top ({high}) is "
                f"not below the buyer's floor ({floor}); the top of the "
                "range must be under the floor to drop")

    # The Atria class: the reader recorded a work-mode mismatch and kept
    # the role anyway. A known work mode the buyer does not accept always
    # drops; keeping it is a gate failure.
    if not dropped and mode_known and not mode_accepted:
        raise GateFailure(
            f"reading: work_mode is {work_mode!r} but the buyer accepts only "
            f"{sorted(buyer_modes)}; a mismatch drops the role with reason "
            "'work mode'. Keeping it contradicts the reading-pass hard rules")
    # Missing work mode is never a drop: the prompt's hard rule says
    # work_mode is "unknown" unless the posting states it, never guessed,
    # and an unstated mode keeps the role for the buyer to weigh.


def cmd_validate_reading(reading_path: str, config_path: str) -> int:
    try:
        validate_reading(_load(reading_path), _load(config_path))
    except GateFailure as exc:
        print(f"GATE FAILURE: {exc}", file=sys.stderr)
        return 1
    print("reading: PASS")
    return 0


def _run(cmd: str, fn, *args):
    """Run a gate; on any failure print the plain-language explanation.

    The buyer is not technical: the mechanical message names the defect, the
    plain line names what to do next. Mirrors bank_gate.py.
    """
    try:
        rc = fn(*args)
    except GateFailure as exc:
        print(f"GATE FAILURE: {exc}", file=sys.stderr)
        rc = 1
    except (OSError, json.JSONDecodeError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if rc != 0:
        plain = _PLAIN.get(cmd)
        if plain:
            print(plain, file=sys.stderr)
    return rc


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__.strip().split("\n\n")[-1], file=sys.stderr)
        return 2
    cmd = argv[1]
    rest = argv[2:]
    if cmd == "validate-reading" and len(rest) == 2:
        return _run(cmd, cmd_validate_reading, *rest)
    print(f"unknown command: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
