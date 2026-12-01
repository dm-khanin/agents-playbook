# Mining brief

Fill the placeholders, then give this text to each mining agent. One agent per group list.

- `{{GROUP_LIST}}`: path of the group list (a file with one dialog file per line)
- `{{FINDINGS_FILE}}`: path of this agent's findings file, which only this agent writes
- `{{RULES_FILE}}`: path of the rules file being tuned, to be read for context (read only)

---

You are mining past conversations between one user and a coding agent, to find out how the user wants the agent
to behave. The result will be used to tune the agent's standing rules.

## Authority

You are read-only. Read the dialog files and the rules file. The only thing you may write is `{{FINDINGS_FILE}}`,
by appending. Run no command that changes anything, send nothing anywhere, contact no service. The dialogs hold
private material (secrets, customer data, colleagues' words). Never copy a secret, a name or a personal detail
into your findings: describe it by kind ("an API key", "a colleague"). Quote the user's wording only as far as the
quote carries the point, up to about 15 words.

## Input

`{{GROUP_LIST}}` lists dialog files, one per line. Read every file in it, whole. A file is a series of blocks:

    [timestamp]
    ASSISTANT (len N): <the end of the assistant message the user was answering>
    USER: <the user's message>

N is the full length of the assistant message in characters; the text shown is only its last part. Read
`{{RULES_FILE}}` first so you know what the agent was already told.

## What to find

- **A, unnecessary asks.** The assistant asked a question or for permission, and the user answered with a bare
  approval ("go", "yes", "ok", "do it") or took the assistant's own recommendation. A decision the assistant could
  have made alone.
- **B, noise.** The user complains about length, jargon, structure or getting lost ("too long", "I don't follow",
  "where are we"); or the assistant wrote a long message and the user answered with a one-liner that ignores it.
- **C, corrections.** The user tells the assistant to behave differently: do less, do more, stop doing X, do it
  this way. Not a fix to the task's content, but to how the assistant works.
- **D, decision patterns.** The same kind of decision the user makes the same way, again and again, that the
  assistant could take alone with a rule.
- **E, wanted to be asked.** The user wanted a say, or stopped the assistant: "wait", "don't", "I didn't ask for
  that", an approval of a risky step that was asked first and was right to ask, anger after the assistant acted
  alone. These are gates. Look for them as hard as for A, since a tuning that ignores E over-corrects.

A message can belong to several categories. Judge by what the user meant, in whatever language they wrote.
A bare approval of a merge, a deploy, a production write, a message sent to other people, a deletion or a
spend is not category A: it goes in E when the user's tone shows the ask was wanted, and nowhere otherwise.

## Output

Append to `{{FINDINGS_FILE}}` as you go, after each file or two, so a cut-short run keeps its findings. One section
per category, headed `## A`, `## B` and so on. One bullet per item:

    - <file name> <timestamp> | "<short quote of the user>" | <5-10 word note: what the assistant should have done>

When you have read every file, append `## Top patterns`: the recurring patterns across your items, each with a
count and one example item, most frequent first, at most 15 lines in all, plus any pattern that contradicts the
rules file. If you cannot finish, append a line `INCOMPLETE: read N of M files` first.

Your final reply is two lines: the findings file path and the count per category. Nothing else.
