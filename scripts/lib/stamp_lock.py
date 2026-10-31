"""stamp_lock: one writer per scan stamp.

The stamp (``2026-10-18-topup104``) names every shared file a pass writes:
the sweep report, the backlog file, the capture index, the attempts journal
rows and the ledger rows stamped with it. The stamp was never a lock. On
2026-10-18 two writers ran the same stamp in parallel and the last writer
won every shared file; two genuine leads surfaced by the losing sweep were
overwritten out of the record and never persisted (topup104, Loop 5 brief).

This module makes the stamp a lock. A writer takes the stamp's lock before
it reads or writes anything shared and releases it when it exits. A second
writer on the same stamp is told, in plain words, who holds it and what to
do, and writes nothing.

Lock file:   <kit>/.kit/locks/stamp-<base stamp>.lock
             (.kit/ is the kit state dir that already holds the skill
             receipts; the data root is the same JOB_SEARCH_KIT the scripts
             write their sweeps and postings under)
Keyed on:    the base scan stamp. A trailing ``-backlog`` (or several) is a
             phase of the same scan, not a different scan, so
             ``--undecided --stamp X``, ``--stamp X``, ``--from-daily
             X-backlog`` and ``--from-daily X`` all contend for ``X``. One
             pass runs those steps one after another, so a solo writer never
             meets its own lock; two writers meet at whichever step overlaps.
Holder:      the writer's identity (script, pid, host, user, argv) and start
             time are written inside the lock file, so the blocked message
             can name the first writer.
Release:     unlink on clean exit, and on any exit the interpreter unwinds
             through (atexit). SIGKILL and power loss leave the file behind.
Stale:       a lock whose writer is no longer running on this host, or whose
             start is older than STALE_AFTER on a host this one cannot
             check, is reported as stale with the exact command to remove
             it. It is never removed automatically: a stolen lock is the
             race this module exists to stop.
Fallback:    when the lock cannot be taken at all (the lock directory cannot
             be created or written), the writer must not share the stamp
             blind. derive_fallback_stamp() gives it a stamp of its own and
             the caller says so in its report.

Nothing here reads the network or the buyer's data.
"""
import atexit
import getpass
import json
import os
import pathlib
import socket
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

LOCK_DIRNAME = os.path.join(".kit", "locks")
# Past this age, a lock from a host this process cannot check is called
# stale. The scheduled passes are three hours apart; a writer older than one
# interval that cannot be seen running is reported, never assumed alive.
STALE_AFTER = 3 * 3600
EXIT_BLOCKED = 3
_LOCAL_TZ = ZoneInfo("America/New_York")


class StampLocked(Exception):
    """Another writer holds the stamp. str(exc) is the buyer-readable message."""

    def __init__(self, message, holder, path, stale):
        super().__init__(message)
        self.holder = holder
        self.path = path
        self.stale = stale


def base_stamp(stamp):
    """The scan stamp under a phase suffix: X-backlog -> X, X-backlog-backlog -> X."""
    s = str(stamp or "").strip()
    while s.endswith("-backlog"):
        s = s[: -len("-backlog")]
    return s or str(stamp or "").strip()


def lock_path(root, stamp):
    return pathlib.Path(root) / LOCK_DIRNAME / f"stamp-{base_stamp(stamp)}.lock"


def _hostname():
    try:
        return socket.gethostname()
    except OSError:
        return "unknown-host"


def _local(ts):
    try:
        return datetime.fromtimestamp(float(ts), _LOCAL_TZ).strftime("%Y-%m-%d %H:%M %Z")
    except (TypeError, ValueError, OSError, OverflowError):
        return "unknown time"


def _age_text(seconds):
    seconds = max(0, int(seconds))
    if seconds < 90:
        return f"{seconds} s"
    if seconds < 5400:
        return f"{seconds // 60} min"
    return f"{seconds / 3600:.1f} h"


def _pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, TypeError, ValueError):
        return False
    except PermissionError:
        return True
    return True


def writer_identity(script, argv=None):
    """Who is about to take the lock, in the shape the lock file stores."""
    try:
        user = getpass.getuser()
    except Exception:
        user = "unknown-user"
    now = time.time()
    return {
        "script": script,
        "pid": os.getpid(),
        "host": _hostname(),
        "user": user,
        "argv": [str(x) for x in (argv if argv is not None else sys.argv)],
        "startedAt": int(now),
        "startedAtLocal": _local(now),
    }


def read_holder(path):
    """The lock file's contents, or None when it cannot be read as JSON."""
    try:
        data = json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def holder_status(holder, path):
    """('live' | 'stale', one-line reason) for an existing lock."""
    try:
        mtime = pathlib.Path(path).stat().st_mtime
    except OSError:
        mtime = time.time()
    if not holder:
        age = time.time() - mtime
        if age > STALE_AFTER:
            return "stale", f"the lock file is unreadable and {_age_text(age)} old"
        return "live", f"the lock file is unreadable and only {_age_text(age)} old"
    started = holder.get("startedAt") or mtime
    age = time.time() - float(started)
    pid, host = holder.get("pid"), holder.get("host")
    if host == _hostname() and pid is not None:
        if _pid_alive(pid):
            return "live", f"pid {pid} is still running on this host, for {_age_text(age)}"
        return "stale", f"pid {pid} is no longer running on this host"
    if age > STALE_AFTER:
        return "stale", (f"started {_age_text(age)} ago on {host or 'an unknown host'}, "
                         f"longer than the {STALE_AFTER // 3600} h window, and this host cannot see it")
    return "live", f"started {_age_text(age)} ago on {host or 'an unknown host'}, which this host cannot check"


def blocked_message(stamp, holder, path, status, reason):
    """What the second writer prints. Plain words first, details after."""
    base = base_stamp(stamp)
    h = holder or {}
    who = h.get("script") or "another kit script"
    where = f"pid {h.get('pid', '?')} on {h.get('host', '?')}"
    cmd = " ".join(h.get("argv") or []) or "(command not recorded)"
    lines = []
    if status == "stale":
        lines.append(f"BLOCKED: stamp {base} has a lock left behind by a run that is not finished cleanly.")
    else:
        lines.append(f"BLOCKED: stamp {base} is being written by another run right now.")
    lines.append(f"  writer:  {who} ({where}), started {h.get('startedAtLocal') or 'at an unknown time'}")
    lines.append(f"  status:  {reason}")
    lines.append(f"  command: {cmd}")
    lines.append(f"  lock:    {path}")
    lines.append("Nothing was written by this run, so there is nothing to clean up here.")
    if status == "stale":
        lines.append("A stale lock is never removed automatically. If you are sure that run is gone, remove it with:")
        lines.append(f"    rm '{path}'")
        lines.append("and run this command again.")
    else:
        lines.append("Wait for that run to finish, then run this command again, or run this pass under a "
                     f"different stamp (for example {base}-2). Never run two passes on one stamp.")
    return "\n".join(lines)


class StampLock:
    """Exclusive, per-stamp, released on exit. Use as a context manager or call release()."""

    def __init__(self, root, stamp, identity):
        self.root = pathlib.Path(root)
        self.stamp = base_stamp(stamp)
        self.path = lock_path(root, stamp)
        self.identity = dict(identity, stamp=self.stamp)
        self.held = False

    def acquire(self):
        """Take the lock or raise StampLocked. OSError means the mechanism itself failed."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o664)
        except FileExistsError:
            holder = read_holder(self.path)
            status, reason = holder_status(holder, self.path)
            raise StampLocked(blocked_message(self.stamp, holder, self.path, status, reason),
                              holder, self.path, status == "stale") from None
        with os.fdopen(fd, "w") as f:
            json.dump(self.identity, f, indent=1)
        self.held = True
        atexit.register(self.release)
        return self

    def release(self):
        """Remove the lock file if this process still holds it. Idempotent."""
        if not self.held:
            return
        self.held = False
        try:
            holder = read_holder(self.path)
            # Only our own file. A lock re-taken by someone else after a stale
            # removal must never be deleted from under them.
            if holder is None or (holder.get("pid") == os.getpid() and holder.get("host") == _hostname()):
                self.path.unlink()
        except FileNotFoundError:
            pass
        except OSError as e:
            print(f"stamp lock: could not remove {self.path}: {e}", file=sys.stderr)

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()
        return False


def acquire(root, stamp, script, argv=None):
    """Take the stamp's lock for this process. Raises StampLocked or OSError."""
    return StampLock(root, stamp, writer_identity(script, argv)).acquire()


def derive_fallback_stamp(stamp):
    """A stamp of this writer's own, for when the lock cannot be taken at all.

    Unique by construction (pid plus the second it was made), so it cannot
    name another writer's files, and it keeps the original stamp as its
    prefix so a reader can see which scan it belongs to. Phase suffixes are
    kept: X-backlog becomes X-w<pid>-<secs>-backlog.
    """
    s = str(stamp or "").strip()
    base = base_stamp(s)
    phase = s[len(base):] if s.startswith(base) else ""
    return f"{base}-w{os.getpid()}-{int(time.time())}{phase}"


def fallback_note(stamp, new_stamp, error):
    return (f"WARNING: the stamp lock for {base_stamp(stamp)} could not be taken "
            f"({type(error).__name__}: {error}). This run cannot tell whether another writer is on "
            f"that stamp, so it is not sharing it: this run writes under its own stamp {new_stamp}. "
            f"Use {new_stamp} for the rest of this pass.")


def guard(root, stamp, script, argv=None):
    """The one call the entry points make.

    Returns (lock_or_None, stamp_to_use, note_or_None):
      - lock taken: (lock, stamp, None)
      - lock held by another writer: raises StampLocked (caller prints str(exc)
        to stderr and exits EXIT_BLOCKED, having written nothing)
      - lock mechanism unavailable: (None, derived unique stamp, warning note)
    """
    try:
        return acquire(root, stamp, script, argv), stamp, None
    except StampLocked:
        raise
    except OSError as e:
        new_stamp = derive_fallback_stamp(stamp)
        return None, new_stamp, fallback_note(stamp, new_stamp, e)


if __name__ == "__main__":
    # `python3 stamp_lock.py status <kit-root> <stamp>`: who holds a stamp, if anyone.
    if len(sys.argv) == 4 and sys.argv[1] == "status":
        p = lock_path(sys.argv[2], sys.argv[3])
        if not p.exists():
            print(f"stamp {base_stamp(sys.argv[3])}: free")
            sys.exit(0)
        h = read_holder(p)
        st, why = holder_status(h, p)
        print(f"stamp {base_stamp(sys.argv[3])}: {st}; {why}\n  lock: {p}")
        sys.exit(0)
    print("usage: stamp_lock.py status <kit-root> <stamp>", file=sys.stderr)
    sys.exit(2)
