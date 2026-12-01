#!/usr/bin/env python3
"""Turn Claude Code session transcripts into compact dialog files that a mining agent can read cheaply.

For every session (one JSONL file per session) with user messages in the last N days, write one text file. Each
user message becomes a block:

    [2026-01-05T10:00:00Z]
    ASSISTANT (len 2310): <the last ~1800 characters of the assistant text the user was answering>
    USER: <the message, cut at ~1500 characters>

Tool results, sidechains, meta entries, harness notifications and command echoes are not user messages; a message
typed while a turn was running is. All of that is decided by the shared parser, hooks/lib/transcript.py, which is
found through AGENT_HOOKS_LIB (default ~/.agents/hooks/lib) or, from a checkout, ../../../hooks/lib.

The files are then split into K groups of roughly equal size and listed in group1.txt .. groupK.txt, one path per
line, so that K agents can each mine one group.

Usage: extract_dialogs.py TRANSCRIPTS_DIR --out DIR [--days 60] [--groups 6] [--now ISO]
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from pathlib import Path

ASSISTANT_TAIL = 1800
USER_HEAD = 1500


def find_lib() -> Path:
    """The directory holding transcript.py. AGENT_HOOKS_LIB, when set, is the only candidate."""
    env = os.environ.get("AGENT_HOOKS_LIB")
    if env:
        candidates = [Path(env).expanduser()]
    else:
        candidates = [
            Path("~/.agents/hooks/lib").expanduser(),
            Path(__file__).resolve().parent.parent.parent.parent / "hooks" / "lib",
        ]
    for candidate in candidates:
        if (candidate / "transcript.py").is_file():
            return candidate
    tried = ", ".join(str(c) for c in candidates)
    raise SystemExit(
        f"extract_dialogs: transcript.py not found (tried: {tried}). Copy hooks/lib to ~/.agents/hooks/lib "
        "or point AGENT_HOOKS_LIB at it."
    )


def load_transcript_module():
    sys.path.insert(0, str(find_lib()))
    import transcript  # type: ignore

    return transcript


def parse_time(value: str):
    """An ISO timestamp as an aware datetime, or None when it is missing or unreadable."""
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)


def squash(text: str) -> str:
    return " ".join(text.split())


def format_block(timestamp: str, assistant: str, user: str) -> str:
    assistant = squash(assistant)
    user = squash(user)
    if len(assistant) > ASSISTANT_TAIL:
        shown = assistant[-ASSISTANT_TAIL:]
    else:
        shown = assistant
    if len(user) > USER_HEAD:
        user = user[:USER_HEAD] + " [cut]"
    return f"[{timestamp}]\nASSISTANT (len {len(assistant)}): {shown}\nUSER: {user}\n"


def session_blocks(transcript, path: Path, cutoff: dt.datetime, end: dt.datetime) -> list:
    blocks = []
    for timestamp, assistant, user in transcript.exchanges(transcript.load(str(path))):
        when = parse_time(timestamp)
        if when is None or not cutoff <= when < end:
            continue
        blocks.append(format_block(timestamp, assistant, user))
    return blocks


def split_groups(sizes: dict, count: int) -> list:
    """Greedy balance: biggest file first into the currently lightest group."""
    groups = [[] for _ in range(count)]
    loads = [0] * count
    for name, size in sorted(sizes.items(), key=lambda item: (-item[1], item[0])):
        index = loads.index(min(loads))
        groups[index].append(name)
        loads[index] += size
    return groups


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("transcripts", help="directory with one *.jsonl per session")
    parser.add_argument("--out", required=True, help="directory for the dialog files and group lists")
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--groups", type=int, default=6)
    parser.add_argument("--now", help="ISO time to count the window back from (default: now, UTC)")
    args = parser.parse_args(argv)
    if args.groups < 1 or args.days < 1:
        parser.error("--groups and --days must be at least 1")

    transcript = load_transcript_module()
    now = parse_time(args.now) if args.now else dt.datetime.now(dt.timezone.utc)
    if now is None:
        parser.error("--now is not an ISO timestamp")
    cutoff = now - dt.timedelta(days=args.days)

    source = Path(args.transcripts).expanduser()
    if not source.is_dir():
        raise SystemExit(f"extract_dialogs: not a directory: {source}")
    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)

    sizes = {}
    messages = 0
    for path in sorted(source.glob("*.jsonl")):
        blocks = session_blocks(transcript, path, cutoff, now)
        if not blocks:
            continue
        target = out / f"{path.stem}.txt"
        body = "\n".join(blocks)
        target.write_text(body, encoding="utf-8")
        sizes[str(target)] = len(body)
        messages += len(blocks)

    for number, members in enumerate(split_groups(sizes, args.groups), start=1):
        (out / f"group{number}.txt").write_text("".join(f"{m}\n" for m in sorted(members)), encoding="utf-8")

    print(f"{len(sizes)} sessions, {messages} user messages, {args.groups} groups -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
