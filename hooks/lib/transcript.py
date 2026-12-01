"""Shared parsing of Claude Code session transcripts (JSONL), for hooks that judge a conversation.

A transcript line is one JSON object. The parts that matter here:
  - `type: "user"` with `message.content` a string or a list of blocks: the user's text, or a tool result;
  - `type: "assistant"` with `message.content` a list of blocks, the text ones carry what the user reads;
  - `type: "attachment"` with `attachment.type == "queued_command"` and the text in `attachment.prompt`: a message
    the user typed while a turn was still running. It is the user's message and starts a new turn.
Everything else (system lines, metadata, sidechains of subagents) is ignored.
"""
from __future__ import annotations

import json
import re
from typing import Iterator, Optional

# Prefixes of text the harness stores as a "user" message but the user never typed. Tags are matched by name at the
# very start only: a pasted XML snippet or a sentence that mentions a tag is the user's own text.
_INJECTED_PREFIXES = ("<task-notification", "<system-reminder", "<command-name", "<command-message",
                      "<local-command", "<agent-message", "<bash-input", "<bash-stdout", "<user-memory-input",
                      "Caveat:", "[Subagent", "This session is being continued", "[Request interrupted by user")


_CODE = re.compile(r"```.*?```|~~~.*?~~~|`[^`\n]*`", re.S)
_URL = re.compile(r"https?://\S+")


def prose(text: str) -> str:
    """The text with fenced blocks, code spans and URLs blanked out: a question mark there is not a question."""
    return _URL.sub(" ", _CODE.sub(" ", text))


def load(path: str) -> list:
    """Every JSON object of the file, in order. Bad lines and non-object lines are skipped."""
    entries = []
    with open(path, encoding="utf-8", errors="replace") as handle:
        for raw in handle:
            try:
                entry = json.loads(raw)
            except ValueError:
                continue
            if isinstance(entry, dict):
                entries.append(entry)
    return entries


def _text_of(content) -> str:
    if isinstance(content, list):
        return "".join(block.get("text", "") for block in content
                       if isinstance(block, dict) and block.get("type") == "text"
                       and isinstance(block.get("text"), str))
    return content if isinstance(content, str) else ""


def real_user_text(entry: dict) -> Optional[str]:
    """The user's own message text, or None.

    None for tool results, `isMeta` and `isSidechain` entries, and text injected by the harness or a hook
    (system reminders, command output, task and agent notifications, a continued-session summary)."""
    if entry.get("isMeta") or entry.get("isSidechain"):
        return None
    attachment = entry.get("attachment")
    if entry.get("type") == "attachment":
        if not (isinstance(attachment, dict) and attachment.get("type") == "queued_command"):
            return None
        content = attachment.get("prompt")
    elif entry.get("type") == "user":
        message = entry.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list) and any(
                isinstance(block, dict) and block.get("type") == "tool_result" for block in content):
            return None
    else:
        return None
    if isinstance(content, list):
        content = _text_of(content)
    if not isinstance(content, str):
        return None
    text = content.strip()
    if not text or text.startswith(_INJECTED_PREFIXES):
        return None
    return text


def assistant_text(entry: dict) -> str:
    """The text of one assistant entry (its text blocks joined), or "" for tool calls, thinking and sidechains."""
    if entry.get("type") != "assistant" or entry.get("isSidechain"):
        return ""
    message = entry.get("message")
    return _text_of(message.get("content") if isinstance(message, dict) else None).strip()


def turn_blocks(entries: list) -> list:
    """The assistant text messages since the user's last message, in order."""
    blocks: list = []
    for entry in entries:
        if real_user_text(entry) is not None:
            blocks = []
            continue
        text = assistant_text(entry)
        if text:
            blocks.append(text)
    return blocks


def exchanges(entries: list) -> Iterator[tuple]:
    """Yield (timestamp, assistant_text, user_text) for each user message.

    `assistant_text` is the last assistant text message before it, the one the user was answering, or "" when the
    user speaks first or twice in a row. `timestamp` is the user entry's own, "" when it has none."""
    last = ""
    for entry in entries:
        if entry.get("isSidechain"):
            continue
        user = real_user_text(entry)
        if user is not None:
            timestamp = entry.get("timestamp")
            yield (timestamp if isinstance(timestamp, str) else "", last, user)
            last = ""
            continue
        text = assistant_text(entry)
        if text:
            last = text
