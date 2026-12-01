#!/usr/bin/env python3
"""SessionStart hook for the weekly self-check (self_metrics.py).

- A fresh result nobody has seen yet: inject it once as one line of context, then mark it seen. The instruction is to
  tell the user only when a number got worse, so a normal week costs them nothing.
- No result, or the last run is 7+ days old: start self_metrics.py detached (it parses two weeks of transcripts, too
  slow for the hook's timeout) and say nothing; the next session picks the result up. One runner at a time: an
  O_CREAT|O_EXCL lock file, ignored once it is an hour old.
The transcripts directory is the one holding the payload's `transcript_path`. The state file is SELF_METRICS_OUT, else
${XDG_STATE_HOME:-~/.local/state}/self-metrics/<name of the transcripts directory>.json. SELF_METRICS_PYTHON and SELF_METRICS_SCRIPT replace
the interpreter and the script that are started.
Fail open: any error exits 0 without output.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import self_metrics  # noqa: E402

PERIOD = dt.timedelta(days=7)
STALE_LOCK = dt.timedelta(hours=1)


def parse(timestamp: str) -> dt.datetime:
    return dt.datetime.fromisoformat(timestamp.replace("Z", "+00:00"))


def fmt(current: dict, previous: dict, key: str) -> str:
    a, b = current.get(key), previous.get(key)
    return "{} [{}]".format("n/a" if a is None else a, "n/a" if b is None else b)


def render(state: dict) -> str:
    current, previous = state["current"], state["previous"]
    return ("Weekly self-check (last 7 days, the 7 before in brackets): my asks answered with a bare approval "
            "outside gates, per 100 user messages: {}; user complaints about noise or confusion, per 100: {}; my "
            "median message length in chars: {}; user messages: {}. If any of the first three got worse, tell the "
            "user in one line with the fix you propose; otherwise do not mention it.").format(
        fmt(current, previous, "asks_per_100"), fmt(current, previous, "complaints_per_100"),
        fmt(current, previous, "median_reply_chars"), fmt(current, previous, "messages"))


def spawn(now: dt.datetime, state_path: Path, directory: str) -> None:
    lock = state_path.with_suffix(".lock")
    runner = [os.environ.get("SELF_METRICS_PYTHON") or sys.executable,
              os.environ.get("SELF_METRICS_SCRIPT") or os.path.join(HERE, "self_metrics.py"),
              directory, "--out", str(state_path)]
    # The log opens before the lock exists: a failure here must not leave a lock that nothing will remove.
    with open(str(state_path.with_suffix(".log")), "a", encoding="utf-8") as log:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if now - dt.datetime.fromtimestamp(lock.stat().st_mtime, dt.timezone.utc) < STALE_LOCK:
                return
            lock.unlink()
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        try:
            # The shell removes the lock when the runner exits, however it exits.
            subprocess.Popen(["/bin/sh", "-c", 'trap \'rm -f "$LOCK"\' EXIT; "$@"', "sh"] + runner,
                             env=dict(os.environ, LOCK=str(lock)), stdout=log, stderr=log,
                             stdin=subprocess.DEVNULL, start_new_session=True)
        except BaseException:
            lock.unlink(missing_ok=True)
            raise


def main() -> int:
    try:
        try:
            payload = json.load(sys.stdin)
        except ValueError:
            payload = {}
        transcript_path = payload.get("transcript_path") if isinstance(payload, dict) else None
        directory = os.environ.get("SELF_METRICS_PROJECTS") or (
            os.path.dirname(transcript_path) if transcript_path else None)
        state_path = self_metrics.default_state(directory)
        now = dt.datetime.now(dt.timezone.utc)
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            parse(state["run_at"])
            state["current"], state["previous"]
        except (OSError, ValueError, KeyError, TypeError):
            state = None  # missing or damaged: recompute rather than stay silent forever
        text = None
        if state is not None and not state.get("seen"):
            # Marked seen before the runner starts: a runner that finishes at once must not be overwritten by this
            # older snapshot.
            text = render(state)
            state["seen"] = True
            self_metrics.write_json_atomic(state_path, state)
        if (state is None or now - parse(state["run_at"]) >= PERIOD) and directory:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            spawn(now, state_path, directory)
        if text is not None:
            json.dump({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}},
                      sys.stdout)
    except Exception:  # noqa: BLE001 - never block a session start
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
