#!/usr/bin/env python3
"""PreToolUse(Bash) hook: keep issue-tracker ids out of commits, PR titles and comments.

Tracker integrations auto-link every id they see in a commit message, a pull-request title or a comment, move the
referenced issue to "in progress" (someone else's backlog item included) and fire again on every pull-request event.
The one place a link belongs is the pull-request description, for the issues that pull request closes. This guard
blocks ids in:
  - commit messages  (`git commit`, inline `-m` text, a heredoc, or `-F <file>`)
  - PR titles        (`gh pr create` / `gh pr edit` `--title`; the body stays allowed)
  - comments         (`gh pr comment`, `gh pr review`, `gh issue comment`, `gh api .../comments|replies`,
                      any `--body-file` / `-F` / `body=@file`, and the reply file of `pr-thread-close.sh`)
Branch names (`feat/ab-123-slug`) are allowed: a match right after `/` is ignored.

Patterns: Shortcut by default. TRACKER_ID_GUARD_CONFIG may point to a JSON file:
  {"shortcut": false,                    turn the Shortcut patterns off (default true)
   "jira_keys": ["PAY", "OPS"],          explicit project keys: PAY-123 and /browse/PAY-123
   "linear_keys": ["ENG"],               explicit team keys: ENG-123 and linear.app/<team>/issue/ENG-123
   "extra_patterns": ["TICKET#\\d+"]}    raw regular expressions
There is deliberately no generic `[A-Z]+-\\d+` default: UTF-8, SHA-256 and ISO-8601 would all match it.

Exit 2 and a stderr message block the call; anything unexpected exits 0 (fail open).
"""
import json
import os
import re
import shlex
import sys

SHORTCUT_PATTERNS = [
    r"(?i:(?<![/\w-])\[?sc-\d+\]?)",                  # sc-123 / [sc-123], not feat/sc-123-x
    r"(?i:(?<![/\w])\[ch\d+\])",                      # legacy [ch123]
    r"(?i:app\.shortcut\.com/[\w-]+/story/\d+)",      # story URL
]

# Each trigger opens a region that runs until the next trigger (or the end of the command).
TRIGGER_RE = re.compile(
    r"\bgit\s+(?:-[cC]\s+\S+\s+)*commit\b"
    r"|\bgh\s+pr\s+(?:create|edit)\b"
    r"|\bgh\s+(?:pr|issue)\s+comment\b"
    r"|\bgh\s+pr\s+review\b"
    r"|\bgh\s+api\b[^\n]*?(?:comments|replies)\b"
    r"|\bpr-thread-close\.sh\b"
)
TITLE_RE = re.compile(r"(?<![\w-])(?:--title|-t)(?:\s+|=)(\"(?:[^\"\\]|\\.)*\"|'[^']*'|\S+)")
FILE_RE = re.compile(r"(?:--body-file|--file|--input)(?:\s+|=)(\"[^\"]*\"|'[^']*'|\S+)"
                     r"|(?<![\w-])-F(?:\s+|=)?(\"[^\"]*\"|'[^']*'|\S+)"  # also attached: -Fmsg.md
                     r"|body=@(\S+)")
KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def _warn(message):
    sys.stderr.write("tracker-id-guard: {}\n".format(message))


def _key_patterns(keys, url_template):
    alternation = "|".join(re.escape(k) for k in keys)
    return [
        r"(?<![/\w-])\b(?:{})-\d+\b".format(alternation),   # PAY-123, not feat/PAY-123-x
        url_template.format(alternation),
    ]


def build_patterns(config):
    """Compile the id patterns for a config dict; an empty config means the Shortcut defaults."""
    sources = []
    if config.get("shortcut", True):
        sources += SHORTCUT_PATTERNS
    for field, url in (("jira_keys", r"/browse/(?:{})-\d+\b"),
                       ("linear_keys", r"linear\.app/[\w-]+/issue/(?:{})-\d+\b")):
        keys = [k for k in config.get(field, []) if isinstance(k, str) and KEY_RE.match(k)]
        if keys:
            sources += _key_patterns(keys, url)
    sources += [p for p in config.get("extra_patterns", []) if isinstance(p, str) and p]
    compiled = []
    for source in sources:
        try:
            compiled.append(re.compile(source))
        except re.error:
            _warn("ignoring an invalid pattern in the config: {}".format(source))
    return compiled


def load_config():
    path = os.environ.get("TRACKER_ID_GUARD_CONFIG")
    if not path:
        return {}
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as fh:
            config = json.load(fh)
        if not isinstance(config, dict):
            raise ValueError("not an object")
        return config
    except (OSError, ValueError) as exc:
        _warn("cannot use the config {} ({}); using the Shortcut defaults".format(path, exc))
        return {}


def _matches(patterns, text):
    return [m.group(0) for p in patterns for m in p.finditer(text)]


def _unquote(s):
    return s[1:-1] if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'" else s


def _read(path, cwd):
    path = os.path.expanduser(_unquote(path))
    if path in ("-", "") or "$" in path:
        return ""
    if not os.path.isabs(path):
        path = os.path.join(cwd, path)
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read(200_000)
    except OSError:
        return ""


def _thread_close_reply(region):
    try:
        args = shlex.split(region.splitlines()[0])
    except ValueError:
        return None
    for i, a in enumerate(args):
        if a.endswith("pr-thread-close.sh") and len(args) > i + 4:
            return args[i + 4]
    return None


def find_violations(command, cwd, patterns):
    """Return [(where, match)] for every forbidden id in the command's commit, comment and title text."""
    found = []
    starts = list(TRIGGER_RE.finditer(command))
    for n, m in enumerate(starts):
        end = starts[n + 1].start() if n + 1 < len(starts) else len(command)
        region = command[m.start():end]
        trigger = m.group(0)
        if re.match(r"gh\s+pr\s+(create|edit)", trigger):
            for t in TITLE_RE.finditer(region):
                found += [("PR title", x) for x in _matches(patterns, _unquote(t.group(1)))]
            continue
        where = "commit message" if "commit" in trigger and "comment" not in trigger else "PR comment"
        found += [(where, x) for x in _matches(patterns, region)]
        for f in FILE_RE.finditer(region):
            target = re.sub(r"^\w+=@", "", _unquote(f.group(1) or f.group(2) or f.group(3)))  # `-F body=@file` too
            found += [(where + " file", x) for x in _matches(patterns, _read(target, cwd))]
        if "pr-thread-close" in trigger:
            # Start at the executable's own token: a quoted path begins before the trigger match, and another call
            # earlier on the same line must not be tokenized in its place.
            token_start = max(command.rfind(c, 0, m.start()) for c in " \t\n;&|(") + 1
            reply = _thread_close_reply(command[token_start:end])
            if reply:
                found += [("PR reply file", x) for x in _matches(patterns, _read(reply, cwd))]
    return found


def main():
    try:
        data = json.load(sys.stdin)
        command = data.get("tool_input", {}).get("command", "")
        cwd = data.get("cwd") or os.getcwd()
        if not isinstance(command, str) or not command or not TRIGGER_RE.search(command):
            return 0
        hits = find_violations(command, cwd, build_patterns(load_config()))
    except Exception:
        return 0
    if not hits:
        return 0
    listed = ", ".join(sorted({"{} in {}".format(h, w) for w, h in hits}))
    sys.stderr.write(
        "Blocked by tracker-id-guard: {}.\n"
        "An issue is linked ONLY from the pull-request description, for the issues that pull request closes. "
        "Commit messages, PR titles and comments carry no issue id and no issue URL, not even the PR's own issue; "
        "describe a neighbouring issue by its title in plain words. Remove the id and retry.\n".format(listed)
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
