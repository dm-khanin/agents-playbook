# hooks/lib

Code shared by the hooks. Copy this directory to `~/.agents/hooks/lib/`, next to the hooks, as the hooks that
react to `git push` already need.

| File | Used by | What it is |
|---|---|---|
| `git-push.cjs` | `copilot-on-push`, `save-notes-on-push` | finds a `git push` and its repository in a shell line |
| `transcript.py` | `final-message-guard`, `self-metrics` | reads a Claude Code session transcript: the user's own messages, the assistant's text, the current turn |
| `lexicon.py`, `lexicon.en.json` | `final-message-guard`, `self-metrics` | the word lists the two hooks match against, as data |

## transcript.py

A transcript is a JSONL file, one JSON object per line.

- `load(path)` returns the objects and skips lines that are not valid JSON.
- `real_user_text(entry)` returns what the user typed, or `None` for tool results, `isMeta` and `isSidechain`
  entries, and text the harness or a hook injected (system reminders, command output, task notifications, a
  continued-session summary). A message typed while a turn is still running is stored as an `attachment` entry
  whose `attachment.type` is `queued_command`, with the text in `attachment.prompt`; it counts as the user's
  message.
- `turn_blocks(entries)` returns the assistant text messages since the user's last message.
- `exchanges(entries)` yields `(timestamp, assistant_text, user_text)`: each user message with the assistant text
  it was answering.

## Word lists

The engine in the hooks has no language of its own. `lexicon.en.json` is the default. To use another language,
copy it, translate the entries, and point `AGENT_LEXICON` at the copy. A file may hold only some keys; the rest
stay English, which suits words that stay English in your sessions (`merge`, `deploy`). An unknown key is an
error, so a typo cannot silently turn a rule off. Every value is a regular expression, or a list of them, matched
case-insensitively.

| Key | Holds |
|---|---|
| `letters` | one regex for a letter of your language: a question must contain one to count (`[a-z]` by default) |
| `addressed` | words that mark a question as aimed at you: "you", "should I", "which one", "go ahead" |
| `ask_phrases` | phrases that carry an ask in a closing message: "waiting for your", "your decision" |
| `no_ask` | phrases that cancel an ask: "nothing needed from you" |
| `recommend` | phrases that recommend an option: "I recommend", "I'd go with" |
| `permission` | short permission questions: "shall I", "go ahead", "ok", "proceed"; each is matched as at most three more words and a `?` at the end of a sentence |
| `gates` | topics where asking first is right: merge, deploy, production, send, delete, cost, credentials, new tickets |
| `approvals` | a bare approval at the start of a reply: "yes", "go", "ok", "ship it"; the engine adds the word boundary |
| `complaints` | complaints about noise or confusion: "too long", "i'm lost", "where are we" |

Write word patterns with `\b` on both sides so that a gate word inside a longer word, such as `drop` in
`dropdown`, does not match. Both hooks are tested against the English list only.
