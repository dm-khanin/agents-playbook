#!/usr/bin/env python3
"""SessionStart hook: inject a digest of the newest session notes found across a workspace.

A session usually starts at the top of a folder that holds several repositories, so the "nearest" notes index would
only show cross-cutting notes. This reads the notes index of the root, of every directory one and two levels below
it, merges the entries by date and injects the newest ones, each with its repository and a root-relative path to the
note. Index lines only, never note bodies.

A directory opts in with `.agents/notes/INDEX.md` or `.claude/notes/INDEX.md` (both are read when both exist).
An index line looks like: `- YYYY-MM-DD [type] [slug](YYYY-MM-DD-slug.md) - one-line summary`.

Environment:
  NOTES_DIGEST_ROOT           root to scan; default: the `cwd` of the hook payload on stdin
  NOTES_DIGEST_MAX            entries to inject (default 15)
  NOTES_DIGEST_SUMMARY_CHARS  summary length limit (default 140)
  NOTES_DIGEST_LOG            optional file; one counts-only line is appended per run

Prints nothing when there is nothing to show. Always exits 0: a digest must never break session start.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys

DEFAULT_MAX = 15
DEFAULT_SUMMARY_CHARS = 140
ROOT_LABEL = "(root)"
NOTES_DIRS = (os.path.join(".agents", "notes"), os.path.join(".claude", "notes"))
# Agent worktrees are copies of a repository, so their notes would appear twice.
SKIP_DIRS = {".git", "node_modules", "worktrees"}
ENTRY_RE = re.compile(r"^- (\d{4}-\d{2}-\d{2}) \[([^\]]*)\] \[([^\]]*)\]\(([^)]+)\)\s*(?:[—-]+\s*)?(.*)$")
LEAD_IN = (
    "Recent session notes across this workspace (newest first, index lines only). Paths are relative to `{root}`. "
    "Open a note only when its topic matches the task."
)


def env_int(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


def child_dirs(path: str) -> list[str]:
    try:
        with os.scandir(path) as it:
            names = [e.name for e in it if e.name not in SKIP_DIRS and e.is_dir(follow_symlinks=False)]
    except OSError:
        return []
    return [os.path.join(path, name) for name in sorted(names)]


def repo_dirs(root: str) -> list[str]:
    found = [root]
    for first in child_dirs(root):
        found.append(first)
        found.extend(child_dirs(first))
    return found


def index_files(root: str) -> list[tuple[str, str]]:
    """(repo directory, index file) pairs, root first, then children in name order."""
    pairs = []
    for repo in repo_dirs(root):
        for notes in NOTES_DIRS:
            index = os.path.join(repo, notes, "INDEX.md")
            if os.path.isfile(index):
                pairs.append((repo, index))
    return pairs


def parse(root: str, repo: str, index: str) -> list[dict]:
    label = ROOT_LABEL if repo == root else os.path.relpath(repo, root).replace(os.sep, "/")
    entries = []
    with open(index, encoding="utf-8", errors="replace") as handle:
        lines = handle.read().splitlines()
    for line in lines:
        match = ENTRY_RE.match(line.strip())
        if not match:
            continue
        date, kind, _slug, target, summary = match.groups()
        note = os.path.normpath(os.path.join(os.path.dirname(index), target))
        if not os.path.isfile(note):
            continue
        entries.append({
            "date": date,
            "repo": label,
            "kind": kind,
            "path": os.path.relpath(note, root).replace(os.sep, "/"),
            "summary": summary.strip(),
        })
    return entries


def collect(root: str) -> tuple[list[dict], int]:
    entries: list[dict] = []
    indexes = index_files(root)
    for repo, index in indexes:
        try:
            entries.extend(parse(root, repo, index))
        except OSError:
            continue
    # Stable sort: entries of one day keep the order of their own index, which lists the newest first.
    entries.sort(key=lambda e: e["date"], reverse=True)
    return entries, len(indexes)


def shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def render(entries: list[dict], limit: int, root: str) -> str:
    if not entries:
        return ""
    # The scan root can differ from the session's cwd (NOTES_DIGEST_ROOT), so name it: the paths below hang off it.
    lines = [LEAD_IN.format(root=root)]
    for e in entries:
        lines.append(f"- {e['date']} {e['repo']} [{e['kind']}] `{e['path']}` — {shorten(e['summary'], limit)}")
    return "\n".join(lines)


def log(path: str, message: str) -> None:
    try:
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"{stamp} {message}\n")
    except OSError:
        pass


def read_payload() -> dict:
    try:
        payload = json.load(sys.stdin)
    except Exception:  # noqa: BLE001 - garbage input just means no payload
        return {}
    return payload if isinstance(payload, dict) else {}


def main() -> None:
    payload = read_payload()
    root = os.environ.get("NOTES_DIGEST_ROOT") or payload.get("cwd")
    if not isinstance(root, str) or not os.path.isdir(root):
        return
    root = os.path.abspath(root)
    entries, index_count = collect(root)
    top = entries[: env_int("NOTES_DIGEST_MAX", DEFAULT_MAX)]
    text = render(top, env_int("NOTES_DIGEST_SUMMARY_CHARS", DEFAULT_SUMMARY_CHARS), root)
    log_path = os.environ.get("NOTES_DIGEST_LOG")
    if log_path:
        log(log_path, f"source={payload.get('source', '?')} indexes={index_count} entries={len(entries)} "
                      f"injected={len(top)} chars={len(text)}")
    if text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - never break session start
        pass
    sys.exit(0)
