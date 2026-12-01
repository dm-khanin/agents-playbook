# self-metrics

A weekly self-check of an agent from the user's own sessions. When you change the rules an agent follows, how do
you know it behaves differently? This hook measures it, from your real conversations, before and after: the last
7 days against the 7 before.

For each of your messages together with the assistant text it answered, it computes:

| Number | Meaning |
|---|---|
| asks per 100 messages | you answered an assistant message with a bare approval ("go", "yes", "ok", "ship it") and that message was not about a gate (merge, deploy, production write, outward send, ...): a question the agent should have settled itself. The gate is judged on the last paragraph only, where the ask is, so a status line above it does not hide a real ask. "Nothing needed from you" is not an ask |
| complaints per 100 messages | "too long", "I'm lost", "where are we", "what do you need from me": noise or unclear writing |
| median length | the median length in characters of the assistant text you were answering |
| messages | how many of your messages were counted |

Tool results, hook and harness text, subagent notifications and sidechains are not your messages. A message you
typed while a turn was running is.

At session start the hook injects one line of context with the numbers and the previous week in brackets, and
asks the agent to tell you in one line, with a proposed fix, if one of the first three got worse. Otherwise it
says nothing, so a normal week costs you nothing. Each result is injected once.

Works with: Claude Code. A private version with a non-English word list runs live; the English word list ships
untested on live conversations.

## How it runs

- [`self_metrics.py`](self_metrics.py) reads the `*.jsonl` session files of a directory, computes both windows,
  writes a state JSON and appends the run to a history JSONL beside it. Run it by hand:
  `python3 ~/.agents/hooks/self-metrics/self_metrics.py ~/.claude/projects/<project-directory>`. A history file
  of weekly rows is what you compare across a rule change.
- [`self_metrics_hook.py`](self_metrics_hook.py) is the SessionStart hook. If there is no result, or the last run
  is 7 or more days old, it starts `self_metrics.py` detached (parsing two weeks of transcripts is too slow for a
  hook) and says nothing; the next session picks the result up. One runner at a time, enforced by a lock file
  created with `O_CREAT|O_EXCL` and ignored after an hour. It takes the transcripts directory from the payload's
  `transcript_path`, so each project is measured where its sessions live.

## Configuration

| Variable | Meaning | Default |
|---|---|---|
| `SELF_METRICS_PROJECTS` | Transcripts directory | the directory of the payload's `transcript_path` (the hook), the first argument (the script) |
| `SELF_METRICS_OUT` | State file; the history is `<name>-history.jsonl` beside it | `${XDG_STATE_HOME:-~/.local/state}/self-metrics/<name of the transcripts directory>.json`, one file per project |
| `SELF_METRICS_PYTHON`, `SELF_METRICS_SCRIPT` | Interpreter and script the hook starts | the running Python, `self_metrics.py` beside the hook |
| `AGENT_LEXICON` | Path of a JSON file with the word lists, see [`../lib/README.md`](../lib/README.md) | the English file beside the library |

## Install

Requires Python 3.9 or newer.

```sh
mkdir -p ~/.agents/hooks
cp -R hooks/lib hooks/self-metrics ~/.agents/hooks/
```

Merge [`hooks.json`](hooks.json) into the `hooks` key of `~/.claude/settings.json`. It runs on `startup` only.

## Reading the numbers

Counts are small: a week with 20 messages moves 5 points on one message. Look at the history over several weeks
before trusting a change, and treat a window with few messages as noise.

## Test

```sh
python3 -m unittest discover -s hooks/self-metrics/tests -t hooks/self-metrics/tests
```
