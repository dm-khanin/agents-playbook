---
name: tune-agent-rules
description: Tune an agent's standing instructions (a global rules file such as CLAUDE.md or AGENTS.md) from the user's own past sessions, then enforce and measure the result. Use when an agent asks too many questions, writes too long or noisy replies, repeats corrected behaviour, or when the rules file has grown and may contradict itself.
---

# Tune an agent's rules from its own sessions

Works with: Claude Code (the transcript format and the two hooks it builds on are Claude Code's); OpenCode,
Gemini CLI, DeepSeek Harness (the method is harness-neutral, but the extraction script reads Claude Code
transcripts, so format-compatible harnesses are untested).

Rules written from memory describe the user you remember. Sessions show the user you have: the questions they
answered with a bare "go", the replies they complained about, the times they stopped the agent. This skill mines
those, turns them into a short list of rule changes, installs a guard that enforces the main one, and measures
whether behaviour moved.

The method was used on about two months of real sessions in private. This public version is its write-up plus the
extraction script; the mining itself is done by agents you brief, on your machine.

## What the mining looks for

- **Unnecessary asks.** Permission questions the user answered with a bare approval, or by taking the agent's own
  recommendation. Each one is a decision the agent should have made alone.
- **Noise.** Over-long or jargon-heavy replies, complaints about length or getting lost, a long reply answered by
  a one-liner that ignores it.
- **Corrections.** Times the user told the agent to behave differently.
- **Gates.** A smaller set of cases where the user wanted to be asked or stopped the agent. These stay gates.
  Tuning that only removes asks over-corrects, and the first merge or deploy the agent does unasked ends the trust.

## Privacy first

Transcripts hold secrets, customer data and colleagues' words. Extracted dialogs and findings files stay on your
machine, outside any repository, and never go into a shared doc, a ticket or a pull request. Mining agents are
read-only and their brief says so. Rules you publish carry the rule and its reason, never the incident.

## 1. Extract

```sh
python3 scripts/extract_dialogs.py ~/.claude/projects/<encoded-cwd> --out ~/tune-work/dialogs --days 60 --groups 6
```

It writes one text file per session that has messages in the window, and `group1.txt` to `groupK.txt`, each a list
of dialog files of roughly equal size. A block per user message:

```
[2026-01-05T10:00:00Z]
ASSISTANT (len 2310): <last ~1800 characters of the assistant text the user was answering>
USER: <the message, cut at ~1500 characters>
```

Tool results, sidechains, meta entries, harness notifications and command echoes are skipped; a message typed
while a turn was running counts as the user's. The parsing is the shared `hooks/lib/transcript.py`, found through
`AGENT_HOOKS_LIB` (default `~/.agents/hooks/lib`) or, from a checkout, `../../../hooks/lib` relative to the script.
It fails with a clear message if neither exists. Check the printed counts against what you expect: zero sessions
usually means the wrong directory.

A project directory holds one project. For a global rules file, run it for each project you work in and mine them
together.

## 2. Mine in parallel

Start K fresh agents, one per group, in one message, each with the brief in
[`references/mining-brief.md`](references/mining-brief.md) filled in (group list, findings file). Fresh agents, not
forks: they must not share your view of what the rules say. Each appends findings to its own file as it goes, so a
cut-short run still leaves something. Keep a group small enough for one agent to read whole; if it cannot, raise K.

## 3. Synthesise

1. Read only each findings file's "Top patterns" and section E. The item lists are evidence you open on demand,
   not reading.
2. Map every pattern to a concrete rule change: a new rule, a sharpened one, or a deletion.
3. Read the rules file for contradictions, because agents obey the worst of them:
   - a mandatory reply template versus "be brief";
   - "always propose improvements" versus "say an improvement once";
   - "ask before any code change" versus "act on your recommendation";
   - an output style or banner that forces extra blocks into every reply.
4. Keep every gate that section E supports, and say so in the diff.
5. Write each change as one line: the directive and the reason. No incident stories.
6. Show the user the diff by point, with the evidence count behind each, before applying. The user's own words in
   section E decide any disagreement.

A pattern seen once is an anecdote. Prefer changes with many instances across several sessions and weeks.

## 4. Enforce

Rules the agent reads are advisory; the main habit (asking permission for its own recommendation, burying a
question under a status report) is better caught mechanically. Install
[`final-message-guard`](../../hooks/final-message-guard/README.md), a Stop hook, with `hooks/lib` next to it:

```sh
mkdir -p ~/.agents/hooks
cp -R hooks/lib hooks/final-message-guard ~/.agents/hooks/
```

Merge its `hooks.json` into `~/.claude/settings.json`. For a non-English user, copy `lexicon.en.json`, translate
it, and set `AGENT_LEXICON`. The gates list there should match the gates you kept in step 3.

## 5. Measure

Install [`self-metrics`](../../hooks/self-metrics/README.md) (SessionStart hook, `hooks/lib` next to it). It
reports asks per 100 messages, complaints per 100 messages and median reply length, the last 7 days against the 7
before. Then:

1. **Before and after on the same classifier.** If the rules changed on date C, run `self_metrics.py DIR --now C`:
   it reports the week before C, with the week before that in brackets. Run `self_metrics.py DIR --now C+7d` (a
   week after C) once that week is over: it reports the first week after C against the week before C. Use the same
   lexicon both times, and pass `--out` so the second run does not overwrite the state file the hook reads. A
   different classifier on each side measures the classifier.
2. **Positive control.** Take cases the mining agents labelled (a bare approval to a non-gate question, a "too
   long" complaint) and check that the classifier counts them. If it misses labelled cases, its before and after
   numbers are both too low, and the comparison means little.
3. **State n per period.** Messages counted before and after, next to every rate.
4. **State the confounds.** Several rule changes landed the same day, so no one of them gets the credit. The task
   mix differs between periods: a week of deploys has more real gates than a week of refactoring. Users also type
   less once they trust the agent, which moves every per-message rate.
5. **A thin sample gets no percentage.** A window with a few dozen messages moves several points on one message.
   Write "too early to tell" and look again after more weeks.

## 6. Keep it going

Re-mine after a month or two. Gates the agent crossed, or new corrections, are the signal that a rule drifted.
Fold what you learn into the rules file, not into a pile of notes.
