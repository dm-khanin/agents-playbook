# notes-digest

At session start, hands the agent a short digest of the newest session notes across a workspace, so a new session
knows what was done recently without reading every note. It stays silent when there are no notes and never delays
or breaks startup.

[`save-notes`](../../skills/save-notes/SKILL.md) and [`save-notes-on-push`](../save-notes-on-push/) write notes.
This hook closes the loop: it makes the next session read them.

Works with: Claude Code (a private version of this hook runs at every session start there; this public version is
its port, generalised and unit-tested). Other harnesses with a `SessionStart` command hook that accepts
`additionalContext` should work (format-compatible, untested).

## What it does

1. The root is `NOTES_DIGEST_ROOT` if set, otherwise the `cwd` in the hook's JSON payload.
2. It reads `.agents/notes/INDEX.md` and `.claude/notes/INDEX.md`, whichever exist, in the root, in every
   directory one level below it and in every directory two levels below it (`*/` and `*/*/`, which covers a folder
   of repositories and nested groups such as `services/*`). `.git`, `node_modules` and `worktrees` directories
   are skipped, because agent worktrees duplicate notes.
3. Index lines are merged and sorted by date, newest first. Within one day, each index keeps its own order. Lines
   whose note file does not exist are dropped.
4. The newest entries are injected, each with the date, the repository, the type, the note path relative to the
   root, and a shortened summary. Note bodies are never read.

It injects on every session source (startup, resume, compact, clear): after a compaction the digest is useful
again.

Example, for a root that holds two repositories:

```text
Recent session notes across this workspace (newest first, index lines only). Paths are relative to `/srv/work`. Open a note only when its topic matches the task.
- 2026-03-12 billing-worker [fix] `billing-worker/.agents/notes/2026-03-12-retry-budget.md` — Retries no longer re-send invoices that already have a receipt
- 2026-03-11 acme-api [feat] `acme-api/.agents/notes/2026-03-11-rate-limit-headers.md` — Rate-limit headers on every public route, with a per-key override
- 2026-03-11 acme-api [fix] `acme-api/.agents/notes/2026-03-11-pagination-off-by-one.md` — Last page of the orders list repeated its final row
- 2026-03-09 (root) [decision] `.agents/notes/2026-03-09-queue-choice.md` — Chose one shared queue for both services; revisit if volume doubles
```

## Install

Requires Python 3.9 or newer.

```sh
mkdir -p ~/.agents/hooks
cp -R hooks/notes-digest ~/.agents/hooks/
```

Merge [`hooks.json`](hooks.json) into the `hooks` key of `~/.claude/settings.json`. A repository takes part by
having a notes `INDEX.md`; see the `save-notes` skill for the layout.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `NOTES_DIGEST_ROOT` | the payload's `cwd` | Directory to scan |
| `NOTES_DIGEST_MAX` | `15` | Entries to inject |
| `NOTES_DIGEST_SUMMARY_CHARS` | `140` | Summary length limit, cut with an ellipsis |
| `NOTES_DIGEST_LOG` | unset | File to append one counts-only line per run (source, indexes, entries, injected, characters) |

## Test

```sh
python3 -m unittest discover -s hooks/notes-digest/tests -t hooks/notes-digest/tests
```
