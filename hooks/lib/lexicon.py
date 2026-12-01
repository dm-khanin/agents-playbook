"""Word lists for hooks that read conversations, kept as data so the engine has no language of its own.

`lexicon.en.json` beside this file is the default. Set AGENT_LEXICON to the path of a JSON file to use another
language: keys it leaves out fall back to the English list, keys it adds that do not exist are an error (a typo
would otherwise silently disable a rule). Every value is a regular expression string, or a list of them, matched
case-insensitively; the engine ORs the lists together.

Keys:
  letters      one regex for a letter of the user's language; a question must contain one to count
  addressed    words that mark a question as aimed at the user ("you", "should I", "which one")
  ask_phrases  phrases that carry an ask in a closing message ("waiting for your", "your decision")
  no_ask       phrases that cancel an ask ("nothing needed from you")
  recommend    phrases that recommend an option ("I recommend", "I'd go with")
  permission   short permission questions; the engine wraps each as a question of at most a few words ending in "?"
  gates        topics where asking first is right (merge, deploy, production, delete, cost, ...)
  approvals    a bare approval at the start of a reply (the engine adds the word boundary)
  complaints   complaints about noise or confusion
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent / "lexicon.en.json"
ENV_VAR = "AGENT_LEXICON"
KEYS = ("letters", "addressed", "ask_phrases", "no_ask", "recommend", "permission", "gates", "approvals",
        "complaints")


def _alternatives(value) -> str:
    patterns = [value] if isinstance(value, str) else list(value)
    if not patterns or not all(isinstance(p, str) and p for p in patterns):
        raise ValueError("a lexicon entry must be a non-empty regex string or a list of them")
    return "|".join(f"(?:{p})" for p in patterns)


class Lexicon:
    """The compiled patterns. Attributes are `re.Pattern` objects, all case-insensitive."""

    def __init__(self, data: dict) -> None:
        flags = re.IGNORECASE
        self.letters = re.compile(_alternatives(data["letters"]), flags)
        self.addressed = re.compile(_alternatives(data["addressed"]), flags)
        self.ask_phrases = re.compile(_alternatives(data["ask_phrases"]), flags)
        self.no_ask = re.compile(_alternatives(data["no_ask"]), flags)
        self.recommend = re.compile(_alternatives(data["recommend"]), flags)
        self.gates = re.compile(_alternatives(data["gates"]), flags)
        self.complaints = re.compile(_alternatives(data["complaints"]), flags)
        self.approval = re.compile(r"^(?:" + _alternatives(data["approvals"]) + r")\b", flags)
        self.permission = re.compile(
            r"(?:^|[\s,;:\u2014-])(?:" + _alternatives(data["permission"]) + r")(?:\s+\S+){0,3}\s*\?$", flags)


def load(path: str | None = None) -> Lexicon:
    """The default English lexicon, or the one named by `path`, or by AGENT_LEXICON when `path` is None.

    Raises OSError or ValueError on an unreadable file, bad JSON, an unknown key or a pattern that does not compile."""
    with open(DEFAULT_PATH, encoding="utf-8") as handle:
        data = json.load(handle)
    custom = path if path is not None else os.environ.get(ENV_VAR)
    if custom:
        with open(os.path.expanduser(custom), encoding="utf-8") as handle:
            override = json.load(handle)
        if not isinstance(override, dict):
            raise ValueError("a lexicon file must hold a JSON object")
        unknown = sorted(set(override) - set(KEYS))
        if unknown:
            raise ValueError("unknown lexicon keys: " + ", ".join(unknown))
        data.update(override)
    missing = [key for key in KEYS if key not in data]
    if missing:
        raise ValueError("missing lexicon keys: " + ", ".join(missing))
    try:
        return Lexicon(data)
    except re.error as exc:
        raise ValueError(f"a lexicon pattern does not compile: {exc}") from exc
