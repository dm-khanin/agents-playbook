#!/usr/bin/env python3
"""Weekly self-check from real session transcripts: is the assistant asking less, confusing the user less, writing
shorter?

For each of the user's own messages (not tool results, notifications or hook text) together with the assistant text
it answered, over two windows (the last 7 days and the 7 before):
  asks        the user answered an assistant message with a bare approval ("go", "yes", "ok", ...) and that message
              was not about a gate (merge, deploy, production write, outward send, ...): an ask the assistant
              should not have made. The gate is judged on the message's last paragraph only, where the ask is, so a
              status line above it ("waiting for CI, then merging") does not hide a real self-ask. A phrase such as
              "nothing needed from you" is not an ask.
  complaints  "too long", "I'm lost", "where are we", ...: noise or unclear wording
  length      the median length of the assistant text the user was answering
Counts of asks and complaints are per 100 user messages. The result goes to a state JSON for the SessionStart hook
(self_metrics_hook.py) and is appended to a history JSONL beside it. The word lists are data: ../lib/lexicon.py.

Usage: self_metrics.py [TRANSCRIPTS_DIR] [--now ISO] [--out FILE]
TRANSCRIPTS_DIR (or SELF_METRICS_PROJECTS) holds the *.jsonl session files of one project. The state file is
--out, else SELF_METRICS_OUT, else ${XDG_STATE_HOME:-~/.local/state}/self-metrics/<name of the transcripts directory>.json,
so each project keeps its own numbers.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import re
import secrets
import statistics
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import lexicon  # noqa: E402
import transcript  # noqa: E402

WINDOW = dt.timedelta(days=7)
PARAGRAPH_BREAK = re.compile(r"\n\s*\n")


def default_state(directory: str | None) -> Path:
    """SELF_METRICS_OUT, else one file per transcripts directory, so one project's numbers never reach another."""
    env = os.environ.get("SELF_METRICS_OUT")
    if env:
        return Path(env)
    state_home = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    name = os.path.basename(os.path.normpath(directory)) if directory else ""
    return Path(state_home) / "self-metrics" / ((name or "default") + ".json")


def write_json_atomic(path: Path, data: dict) -> None:
    """Replace `path` atomically. The temp file name is unique per writer, so two writers never share one."""
    tmp = path.with_name("{}.{}.{}.tmp".format(path.name, os.getpid(), secrets.token_hex(4)))
    try:
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def is_ask(previous: str, reply: str, lex: lexicon.Lexicon) -> bool:
    """A bare approval answering an assistant ask that is not about a gate, judged on the last paragraph."""
    if not lex.approval.match(reply.strip()):
        return False
    # Code spans, fenced blocks and URLs hold "?" that is no question, so the ask is looked for in the last paragraph
    # of the prose. The gate is looked for in the last raw paragraph: a command in a fence is still what the ask is about.
    prose_paragraphs = [p for p in PARAGRAPH_BREAK.split(transcript.prose(previous)) if p.strip()]
    raw_paragraphs = [p for p in PARAGRAPH_BREAK.split(previous) if p.strip()]
    asked = prose_paragraphs[-1] if prose_paragraphs else ""
    gated = raw_paragraphs[-1] if raw_paragraphs else ""
    asking = "?" in asked or lex.ask_phrases.search(lex.no_ask.sub(" ", asked))
    return bool(asking) and not lex.gates.search(gated)


def summarise(messages: list, lex: lexicon.Lexicon) -> dict:
    count = len(messages)
    asks = sum(is_ask(previous, reply, lex) for _, previous, reply in messages)
    complaints = sum(bool(lex.complaints.search(reply)) for _, _, reply in messages)
    lengths = [len(previous) for _, previous, _ in messages if previous]
    return {"messages": count,
            "asks_per_100": round(100 * asks / count, 1) if count else None,
            "complaints_per_100": round(100 * complaints / count, 1) if count else None,
            "median_reply_chars": int(statistics.median(lengths)) if lengths else None}


def compute(now: dt.datetime, directory: str, lex: lexicon.Lexicon) -> dict:
    def iso(moment: dt.datetime) -> str:
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")

    current_start, previous_start = now - WINDOW, now - 2 * WINDOW
    # A file untouched since before the older window cannot hold a message inside either window.
    cutoff = (previous_start - dt.timedelta(days=1)).timestamp()
    paths = sorted(p for p in glob.glob(os.path.join(directory, "*.jsonl")) if os.path.getmtime(p) >= cutoff)
    current, previous = [], []
    for path in paths:
        for row in transcript.exchanges(transcript.load(path)):
            if iso(current_start) <= row[0] < iso(now):
                current.append(row)
            elif iso(previous_start) <= row[0] < iso(current_start):
                previous.append(row)
    return {"run_at": iso(dt.datetime.now(dt.timezone.utc)), "window_end": iso(now),
            "current": summarise(current, lex), "previous": summarise(previous, lex), "seen": False}


def write_result(result: dict, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(out, result)
    with out.with_name(out.stem + "-history.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(result) + "\n")


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Weekly self-check from session transcripts.")
    parser.add_argument("directory", nargs="?", default=os.environ.get("SELF_METRICS_PROJECTS"))
    parser.add_argument("--now", help="end of the current window, ISO 8601 (default: now)")
    parser.add_argument("--out", help="state file (default: SELF_METRICS_OUT or one file per directory in the XDG state directory)")
    args = parser.parse_args(argv)
    if not args.directory:
        parser.error("give the transcripts directory or set SELF_METRICS_PROJECTS")
    now = dt.datetime.now(dt.timezone.utc)
    if args.now:
        now = dt.datetime.fromisoformat(args.now.replace("Z", "+00:00"))
        now = now.replace(tzinfo=dt.timezone.utc) if now.tzinfo is None else now.astimezone(dt.timezone.utc)
    result = compute(now, os.path.expanduser(args.directory), lexicon.load())
    write_result(result, Path(args.out) if args.out else default_state(args.directory))
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
