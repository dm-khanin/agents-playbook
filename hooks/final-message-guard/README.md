# final-message-guard

A Stop hook that makes the last message of a turn carry what the user needs. During long work the user steps
away, and the last message is often the only one they read. Two habits waste their time, and the hook catches
both:

- **Buried question.** The agent asked something in the middle of a long run, kept working, and closed with a
  status report that never mentions it. The question is lost.
- **Self-ask.** The agent recommends an option and then asks permission for its own recommendation ("I recommend
  B. Shall I?"). On a technical fork the user wants the agent to take its recommendation and report.

Works with: Claude Code. A private version with a non-English word list runs live; the English word list ships
untested on live conversations.

## How it decides

A turn is everything since the user's last message, tool calls and subagent wake-ups included. A message the
user typed while the turn was running starts a new turn. The hook blocks the stop with
`{"decision": "block", "reason": ...}` when either holds, and never when the payload's `stop_hook_active` is
true, so it cannot loop: the agent gets one chance to rewrite its closing message.

1. **Buried.** An earlier assistant message of the turn asked a question addressed to the user, and the final
   message neither asks a question nor carries an ask phrase ("waiting for your decision", "need from you").
2. **Self-ask.** The final message recommends an option, in one of its last two paragraphs, and in that
   paragraph or after it asks a short permission question ("Shall I?", "Go ahead?") with no gate topic in that
   same scope. The gate check looks only at the recommendation's paragraph and what follows, never at the whole
   message, because a status line such as "waiting for CI, then merging" must not hide a real self-ask.
   Gate topics are the ones where asking is right: merge, deploy, release, production, publish, send, post,
   e2e, migration, delete, drop, truncate, purge, force-push, rollback, cost, budget, price, customers,
   credentials, opening tickets. The reason for a self-ask tells the agent that if this is a gate, it should
   keep the ask and stop again.

Code spans, fenced blocks and URLs are removed before looking for questions, so a `?` in a query or a link is
not a question. Words are matched on word boundaries: `dropdown` is not `drop`, `postgres` is not `post`.

Any error (bad JSON, a missing transcript, an unreadable word list) means exit 0 with no output: the hook never
traps a session.

## Known limits

A question quoted inside a statement, such as UI text "Do you want to retry?" followed by more of the sentence,
can still count as a question. The cost is one extra stop, and the agent can end its turn again.

## Word lists

The code has no language of its own. The English lists are in [`../lib/lexicon.en.json`](../lib/lexicon.en.json).
To use another language, copy that file, translate it and set `AGENT_LEXICON` to its path; the keys are
described in [`../lib/README.md`](../lib/README.md). The tests cover the English list and a made-up list.

## Configuration

| Variable | Meaning | Default |
|---|---|---|
| `AGENT_LEXICON` | Path of a JSON file with the word lists | the English file beside the library |
| `FINAL_MESSAGE_GUARD_LOG` | File to append one line per run to (session, findings, errors) | no log |

## Install

Requires Python 3.9 or newer.

```sh
mkdir -p ~/.agents/hooks
cp -R hooks/lib hooks/final-message-guard ~/.agents/hooks/
```

Merge [`hooks.json`](hooks.json) into the `hooks` key of `~/.claude/settings.json`. To set a variable, put it in
front of the command, for example `AGENT_LEXICON=$HOME/.agents/lexicon.xx.json python3 ...`.

## Test

```sh
python3 -m unittest discover -s hooks/final-message-guard/tests -t hooks/final-message-guard/tests
```
