"""Persistent, process-safe request pacing and quota reservations.

The journal records a reservation before a network call.  A malformed journal
is a hard stop so a damaged state file cannot silently turn into unbounded
traffic.
"""
from __future__ import annotations

import fcntl
import json
import os
import time
import math
from pathlib import Path


class BudgetStateError(RuntimeError):
    pass


# One rule for "the source said stop", shared by the sweep and the capture.
# A fixed 900 second cooldown taught the kit to re-offend: on 2026-10-16 the
# live run waited out the 900 seconds and the very next LinkedIn fetch drew a
# fresh 429, because LinkedIn's real window is longer than that. Consecutive
# 429 or 403 strikes inside a rolling 24 hours now double the cooldown, 900,
# 1800, 3600, up to six hours. A successful fetch clears the strikes, and so
# does a day without one. Retry-After still wins when it asks for longer.
# Only LinkedIn escalates; Adzuna keeps its fixed 900 seconds exactly as before.
COOLDOWN_SECONDS = 900.0
COOLDOWN_CAP_SECONDS = 21600.0
STRIKE_WINDOW_SECONDS = 86400.0
STRIKE_CODES = (429, 403)
ESCALATING_SOURCES = ("linkedin",)


def retry_after_seconds(error, clock=time.time):
    """Seconds the source asked for in Retry-After, or None when it did not."""
    retry = (getattr(error, "headers", None) or {}).get("Retry-After", "")
    if not retry:
        return None
    try:
        return float(retry)
    except ValueError:
        pass
    from email.utils import parsedate_to_datetime
    try:
        return parsedate_to_datetime(retry).timestamp() - float(clock())
    except (ValueError, TypeError, OverflowError):
        return None


def _default_state_path() -> Path:
    """Kit default: the journal lives inside job-search-kit/ (KIT_STATE_DIR env overrides)."""
    override = os.environ.get("KIT_STATE_DIR")
    if override:
        return Path(override) / "request-budget.json"
    return Path(__file__).resolve().parents[2] / "request-budget.json"


DEFAULT_STATE_PATH = _default_state_path()


class SourceRequestBudget:
    def __init__(self, path: Path | str = DEFAULT_STATE_PATH, *, clock=time.time, sleeper=time.sleep):
        self.path = Path(path)
        self.lock_path = self.path.with_name(self.path.name + ".lock")
        self.clock = clock
        self.sleeper = sleeper

    def _read(self):
        if not self.path.exists():
            return {"version": 1, "events": [], "cooldowns": {}, "strikes": {}}
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise BudgetStateError(f"malformed request budget state: {self.path}") from exc
        if not isinstance(value, dict) or value.get("version") != 1 or not isinstance(value.get("events"), list) or not isinstance(value.get("cooldowns"), dict):
            raise BudgetStateError(f"malformed request budget state: {self.path}")
        for event in value["events"]:
            if (not isinstance(event, dict) or type(event.get("at")) not in (int, float)
                    or not math.isfinite(float(event.get("at"))) or not isinstance(event.get("source"), str)):
                raise BudgetStateError(f"malformed request budget state: {self.path}")
        for cooldown in value["cooldowns"].values():
            if type(cooldown) not in (int, float) or not math.isfinite(float(cooldown)):
                raise BudgetStateError(f"malformed request budget state: {self.path}")
        # Journals written before 2026-10-16 have no strikes block. Missing is
        # fine and means no strikes; present but malformed is the same hard
        # stop as the rest of the file.
        strikes = value.setdefault("strikes", {})
        if not isinstance(strikes, dict):
            raise BudgetStateError(f"malformed request budget state: {self.path}")
        for strike in strikes.values():
            if (not isinstance(strike, dict) or type(strike.get("count")) is not int or strike["count"] < 1
                    or type(strike.get("at")) not in (int, float) or not math.isfinite(float(strike["at"]))):
                raise BudgetStateError(f"malformed request budget state: {self.path}")
        return value

    def _write(self, state):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(state, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, self.path)

    def reserve(self, source: str, *, min_interval: float = 0, limits: dict[int, int] | None = None,
                max_per_run: int | None = None, run_counts: dict[str, int] | None = None) -> None:
        """Wait for shared pacing, then reserve one request atomically.

        ``limits`` maps rolling seconds to maximum requests.  Failed requests
        remain events because reservation happens before the network call.
        """
        limits = limits or {}
        run_counts = run_counts if run_counts is not None else {}
        deadline = time.monotonic() + 60
        while True:
            if time.monotonic() > deadline:
                raise BudgetStateError(f"{source} pacing wait exhausted")
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            with self.lock_path.open("a+", encoding="utf-8") as lock:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
                state = self._read()
                now = float(self.clock())
                if not math.isfinite(now):
                    raise BudgetStateError("invalid clock")
                if state["cooldowns"].get(source, 0) > now:
                    raise BudgetStateError(f"{source} cooldown active")
                horizon = max([31 * 86400, *limits.keys()])
                events = [e for e in state["events"] if now - float(e["at"]) < horizon]
                if any(float(e["at"]) > now for e in events):
                    raise BudgetStateError("request journal is ahead of clock")
                state["events"] = events
                source_events = [e for e in events if e["source"] == source]
                if max_per_run is not None and run_counts.get(source, 0) >= max_per_run:
                    raise BudgetStateError(f"{source} per-run request cap exhausted")
                for window, cap in limits.items():
                    if sum(now - float(e["at"]) < window for e in source_events) >= cap:
                        raise BudgetStateError(f"{source} rolling {window}s quota exhausted")
                last = max((float(e["at"]) for e in source_events), default=None)
                wait = max(0.0, last + min_interval - now) if last is not None else 0.0
                if not wait:
                    state["events"].append({"source": source, "at": now})
                    self._write(state)
                    run_counts[source] = run_counts.get(source, 0) + 1
                    return
            self.sleeper(wait)

    def cooldown(self, source: str, seconds: float) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            state = self._read()
            state["cooldowns"][source] = max(float(state["cooldowns"].get(source, 0) or 0), float(self.clock()) + seconds)
            self._write(state)

    def throttle(self, source: str, error=None) -> float:
        """The source said stop: record the strike, write the cooldown, return its length.

        The sweep and the capture both call this instead of choosing a number
        themselves, so "how long does slow down last" has exactly one answer.
        A 429 or 403 from an escalating source counts as a strike; any other
        error, or none (the sweep's challenge page), gets the base cooldown and
        leaves the strike count alone. Retry-After wins when it is longer.
        """
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            state = self._read()
            now = float(self.clock())
            seconds = COOLDOWN_SECONDS
            if source in ESCALATING_SOURCES and getattr(error, "code", None) in STRIKE_CODES:
                prior = state["strikes"].get(source)
                count = 1
                if prior is not None and now - float(prior["at"]) < STRIKE_WINDOW_SECONDS:
                    count = prior["count"] + 1
                state["strikes"][source] = {"count": count, "at": now}
                seconds = min(COOLDOWN_SECONDS * 2 ** (count - 1), COOLDOWN_CAP_SECONDS)
            retry = retry_after_seconds(error, self.clock)
            if retry is not None:
                seconds = max(seconds, retry)
            state["cooldowns"][source] = max(float(state["cooldowns"].get(source, 0) or 0), now + seconds)
            self._write(state)
            return seconds

    def clear_strikes(self, source: str) -> None:
        """A request got through: the source is talking to us again, start the ladder over."""
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            state = self._read()
            if source not in state["strikes"]:
                return
            del state["strikes"][source]
            self._write(state)


# --- Kit addition: minimal CLI (not in production) ---
if __name__ == "__main__":
    import sys

    def _usage() -> int:
        print("usage: request_budget.py reserve <source> [--min-interval S] [--limit SEC=CAP ...] [--max-per-run N]",
              file=sys.stderr)
        print("       request_budget.py cooldown <source> <seconds>", file=sys.stderr)
        print("       request_budget.py status <source>", file=sys.stderr)
        return 2

    if len(sys.argv) < 3:
        sys.exit(_usage())
    cmd, source = sys.argv[1], sys.argv[2]
    budget = SourceRequestBudget()
    try:
        if cmd == "reserve":
            kwargs: dict = {}
            i = 3
            while i < len(sys.argv):
                arg = sys.argv[i]
                if arg == "--min-interval":
                    kwargs["min_interval"] = float(sys.argv[i + 1]); i += 2
                elif arg == "--limit":
                    sec, cap = sys.argv[i + 1].split("=")
                    kwargs.setdefault("limits", {})[int(sec)] = int(cap); i += 2
                elif arg == "--max-per-run":
                    kwargs["max_per_run"] = int(sys.argv[i + 1]); i += 2
                else:
                    sys.exit(_usage())
            budget.reserve(source, **kwargs)
            print(f"reserved: {source}")
        elif cmd == "cooldown":
            budget.cooldown(source, float(sys.argv[3]))
            print(f"cooldown set: {source}")
        elif cmd == "status":
            state = budget._read()
            now = budget.clock()
            recent = [e for e in state["events"] if e["source"] == source and now - e["at"] < 86400]
            strike = state["strikes"].get(source)
            live = strike is not None and now - strike["at"] < STRIKE_WINDOW_SECONDS
            print(json.dumps({"source": source, "last_24h": len(recent),
                              "cooldown_until": state["cooldowns"].get(source),
                              "strikes": strike["count"] if live else 0}, indent=1))
        else:
            sys.exit(_usage())
    except BudgetStateError as exc:
        print(f"BUDGET STOP: {exc}", file=sys.stderr)
        sys.exit(1)
