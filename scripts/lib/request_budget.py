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
            return {"version": 1, "events": [], "cooldowns": {}}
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
            print(json.dumps({"source": source, "last_24h": len(recent),
                              "cooldown_until": state["cooldowns"].get(source)}, indent=1))
        else:
            sys.exit(_usage())
    except BudgetStateError as exc:
        print(f"BUDGET STOP: {exc}", file=sys.stderr)
        sys.exit(1)
