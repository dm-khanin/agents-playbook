# tracker-id-guard

A `PreToolUse` hook on Bash that keeps issue-tracker ids out of commit messages, pull-request titles and comments.

Works with: Claude Code. A Shortcut-only version of this guard runs live there; this version adds Jira and Linear
options, and those options are tested only by the suite, never used against a real tracker.

## Why

Issue-tracker integrations (Shortcut, Jira, Linear) auto-link every id they see in a commit message, a pull-request
title or a comment. Each link moves the referenced issue to "in progress", including someone else's backlog item,
and the link fires again on every pull-request event: a push, a body edit, even a bot review. The one place a link
belongs is the pull-request description, for the issues that pull request closes. The guard blocks ids everywhere
else and tells the agent to describe a neighbouring issue by its title.

## What is checked

The command is split into regions, one per trigger; a region runs until the next trigger.

| Trigger | Scanned |
|---|---|
| `git commit` (also `git -c k=v commit`) | the whole region: inline `-m`, a heredoc, and the file given with `-F`, read relative to the payload `cwd` |
| `gh pr create`, `gh pr edit` | the `--title` / `-t` value only; the body is allowed |
| `gh pr comment`, `gh pr review`, `gh issue comment`, `gh api .../comments` or `.../replies` | the whole region, plus any `--body-file`, `--input`, `-F` or `body=@file` |
| `pr-thread-close.sh` | the reply file, its 4th argument (see [`copilot-review`](../../tools/copilot-review/)) |

A branch name is never a hit: a match right after `/` is ignored, so `git push origin feat/sc-123-slug` passes. A
command with no trigger exits 0 at once. On a hit the hook exits 2 with a short stderr message: what was found,
where, the rule, and "describe a neighbouring issue by its title". Any internal error exits 0 (fail open), and a file
that cannot be read is skipped.

## Known limits

The guard matches patterns in the command text; it is a seatbelt, not a shell parser. It does not follow:

- a trigger quoted inside another argument, such as a commit message that mentions `gh pr create` or a pull-request
  body that contains `--title`: an id can slip through, or a clean command can be blocked;
- `cd dir && git commit -F file` or `git -C dir commit -F file`: a relative file is read from the hook's working
  directory, not from `dir`;
- a short title flag with its value attached (`-tTitle`); use `-t Title` or `--title`;
- a body file whose path mixes quoting styles (`body=@"a b.md"`), a quoted `pr-thread-close.sh` path that contains
  a space, or a `pr-thread-close.sh` call continued over several lines with backslashes.

A wrong block is visible and fixed by rephrasing the command.

## Configuration

With no configuration the guard checks Shortcut ids: `sc-<digits>`, `[sc-<digits>]`, the legacy `[ch<digits>]` and
Shortcut story URLs. Set `TRACKER_ID_GUARD_CONFIG` to a JSON file to change that:

| Key | Effect |
|---|---|
| `shortcut` | `false` turns the Shortcut patterns off (default `true`) |
| `jira_keys` | explicit project keys; `PAY-123` and `/browse/PAY-123` URLs are blocked |
| `linear_keys` | explicit team keys; `ENG-123` and `linear.app/<team>/issue/ENG-123` URLs are blocked |
| `extra_patterns` | raw regular expressions |

There is deliberately no generic `[A-Z]+-<digits>` default: it would block `UTF-8`, `SHA-256` and `ISO-8601`.
Keys are matched case-sensitively as whole words. An unreadable config or an invalid pattern is reported on stderr and
skipped, never fatal.

```json
{ "shortcut": false, "jira_keys": ["PAY", "OPS"] }
```

```json
{ "shortcut": false, "linear_keys": ["ENG"] }
```

```json
{ "jira_keys": ["PAY"], "extra_patterns": ["TICKET#\\d+"] }
```

The first is a Jira-only setup, the second Linear-only, the third keeps Shortcut and adds one Jira key and one raw
pattern. An empty file or an unset variable means the Shortcut default.

## Install

Requires Python 3.9 or newer.

```sh
mkdir -p ~/.agents/hooks
cp -R hooks/tracker-id-guard ~/.agents/hooks/
```

Merge [`hooks.json`](hooks.json) into the `hooks` key of `~/.claude/settings.json`. Its command exits 0 when the
script is missing: this hook blocks with exit 2, and `python3 missing.py` also exits 2, so a moved script would
otherwise block every shell call (see [`write-reliable-hooks`](../../skills/write-reliable-hooks/SKILL.md)). To use a non-default setup, add
`TRACKER_ID_GUARD_CONFIG` to the `env` key of the same file.

## Test

```sh
python3 -m unittest discover -s hooks/tracker-id-guard/tests -t hooks/tracker-id-guard/tests
```
