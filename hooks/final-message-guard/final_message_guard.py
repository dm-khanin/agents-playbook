#!/usr/bin/env python3
"""Stop hook: the last message of a turn is often the only one the user reads, so it must carry what they need.

A turn is everything since the user's last message, tool calls and subagent wake-ups included, because that is
what the user scrolls past when they come back from a long run. Two checks; each blocks the stop once, and never
when the payload's `stop_hook_active` is true, so it cannot loop:
  buried    a question addressed to the user was asked in an earlier message of the turn and the final message
            neither asks a question nor carries an ask phrase
  self_ask  the final message recommends an option and, in that paragraph or after it, asks a short permission
            question with no gate topic in the same scope (merge, deploy, production, deletion, ...)
The word lists are data: see ../lib/lexicon.py and the AGENT_LEXICON variable.

Fail open: any error exits 0 without output. Set FINAL_MESSAGE_GUARD_LOG to a file path to log one line per run.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import lexicon  # noqa: E402
import transcript  # noqa: E402

LOG_ENV = "FINAL_MESSAGE_GUARD_LOG"
CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)
URL = re.compile(r"https?://\S+")
PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
# Markup that can follow a question mark: bold, italics, quotes (closing curly quotes and guillemets included), a
# closing bracket or quote block, a stray backtick.
TRAILING_WRAPPERS = " *_\"'\u201d\u2019\u00bb)>`"
# A sentence ends at . ! or ?, optionally followed by up to three wrapper characters, then whitespace; or at a newline.
_W = "[*_\"'\u201d\u2019\u00bb)>`]"
SENTENCE_END = re.compile(
    "(?:" + "|".join("(?<=[.!?]" + _W * n + ")" for n in range(4)) + r")\s+|\n")
MAX_PERMISSION_QUESTION = 60

REASON = {
    "buried": ("Earlier in this turn you asked the user: {}. They read only the final message. Rewrite the final "
               "message so it carries every open question (and every decision you took for them), or say it is "
               "resolved."),
    "self_ask": ("Your final message recommends an option and asks permission for it: {}. On a technical fork, "
                 "take your own recommendation and do it, then report in one line. Ask only when it needs "
                 "business, cost, product or people context, and then say which. If this is a gate (merge, e2e, "
                 "production write, outward send, deletion), keep the ask as it is and stop again."),
}


def questions(text: str, lex: lexicon.Lexicon, addressed: bool = True) -> list:
    """Sentences ending in "?" (code spans, fenced blocks and URLs removed) that hold a letter of the user's
    language; with addressed=True only those aimed at the user."""
    clean = URL.sub(" ", CODE.sub(" ", text))
    found = []
    for sentence in SENTENCE_END.split(clean):
        sentence = sentence.strip().rstrip(TRAILING_WRAPPERS).rstrip()
        if not sentence.endswith("?"):
            continue
        sentence = sentence.strip(" *-—:>\"'“”«»(")
        if len(sentence) >= 5 and lex.letters.search(sentence) and (not addressed or lex.addressed.search(sentence)):
            found.append(sentence)
    return found


def check(blocks: list, lex: lexicon.Lexicon | None = None) -> list:
    """`blocks`: the assistant text messages of the turn, in order. Returns a list of (kind, details)."""
    if not blocks:
        return []
    lex = lex or lexicon.load()
    final = blocks[-1]
    issues = []
    final_has_ask = (bool(questions(final, lex, addressed=False))
                     or bool(lex.ask_phrases.search(lex.no_ask.sub(" ", final))))
    earlier = [q for block in blocks[:-1] for q in questions(block, lex)]
    if earlier and not final_has_ask:
        issues.append(("buried", earlier[-3:]))
    paragraphs = [p for p in PARAGRAPH_BREAK.split(final) if p.strip()]
    recommending = [i for i, p in enumerate(paragraphs) if lex.recommend.search(p)]
    if recommending and recommending[-1] >= len(paragraphs) - 2:
        # The gate is judged on the recommendation's paragraph and what follows, never on the whole message: a
        # status line such as "waiting for CI, then merging" higher up must not hide a real self-ask.
        scope = "\n".join(paragraphs[recommending[-1]:])
        if not lex.gates.search(scope):
            asks = [q for q in questions(scope, lex, addressed=False)
                    if lex.permission.search(q) and len(q) <= MAX_PERMISSION_QUESTION]
            if asks:
                issues.append(("self_ask", asks[:2]))
    return issues


def log(message: str) -> None:
    path = os.environ.get(LOG_ENV)
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"{stamp} {message}\n")
    except OSError:
        pass


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        if payload.get("stop_hook_active"):
            return 0
        path = payload.get("transcript_path")
        if not path or not os.path.isfile(path):
            return 0
        issues = check(transcript.turn_blocks(transcript.load(path)))
        log(f"session={str(payload.get('session_id', '?'))[:8]} issues={[kind for kind, _ in issues]}")
        if issues:
            reason = " ".join(REASON[kind].format("; ".join(f"\"{d[:160]}\"" for d in details))
                              for kind, details in issues)
            json.dump({"decision": "block", "reason": reason}, sys.stdout)
    except Exception as exc:  # noqa: BLE001 - never trap the session
        log(f"error {exc!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
