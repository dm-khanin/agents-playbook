"""Tests for tracker-id-guard, run as the PreToolUse hook would run it: a JSON payload on stdin, an exit code out."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tracker_id_guard.py"


def run(command, cwd="/tmp", config=None):
    """Run the hook once. `config` is a dict written to a temp file and pointed at by the env var."""
    env = {"PATH": os.environ["PATH"]}
    with tempfile.TemporaryDirectory() as d:
        if config is not None:
            path = Path(d) / "config.json"
            path.write_text(config if isinstance(config, str) else json.dumps(config), encoding="utf-8")
            env["TRACKER_ID_GUARD_CONFIG"] = str(path)
        payload = json.dumps({"tool_input": {"command": command}, "cwd": cwd})
        p = subprocess.run([sys.executable, str(SCRIPT)], input=payload, capture_output=True, text=True, env=env,
                           timeout=30)
    return p.returncode, p.stderr


class Base(unittest.TestCase):
    def assertBlocked(self, cmd, cwd="/tmp", config=None, mentions=None):
        code, err = run(cmd, cwd, config)
        self.assertEqual(code, 2, (cmd, err))
        self.assertIn("tracker-id-guard", err)
        if mentions:
            self.assertIn(mentions, err)
        return err

    def assertAllowed(self, cmd, cwd="/tmp", config=None):
        code, err = run(cmd, cwd, config)
        self.assertEqual(code, 0, (cmd, err))

    def write_file(self, directory, name, text):
        path = os.path.join(directory, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path


class ShortcutBlocks(Base):
    def test_commit_inline(self):
        self.assertBlocked('git commit -m "fix: thing [sc-321]"')

    def test_commit_bare_id(self):
        self.assertBlocked("git commit -m 'chore: follow-up to sc-611'")

    def test_commit_heredoc(self):
        self.assertBlocked("git commit -m \"$(cat <<'EOF'\nfeat: x\n\nRefs sc-1\nEOF\n)\"")

    def test_commit_with_c_flag(self):
        self.assertBlocked('git -c core.hooksPath=/dev/null commit -m "x sc-9"')

    def test_commit_story_url(self):
        self.assertBlocked('git commit -m "see https://app.shortcut.com/acme/story/611/foo"')

    def test_commit_legacy_ch(self):
        self.assertBlocked('git commit -m "x [ch1234]"')

    def test_uppercase_id(self):
        self.assertBlocked('git commit -m "x SC-77"')

    def test_pr_comment(self):
        self.assertBlocked('gh pr comment 12 --body "covered by sc-612"')

    def test_issue_comment(self):
        self.assertBlocked('gh issue comment 12 --body "covered by sc-612"')

    def test_review(self):
        self.assertBlocked('gh pr review 3 --comment -b "sc-5"')

    def test_api_reply(self):
        self.assertBlocked("gh api repos/o/r/pulls/1/comments/2/replies -f body='sc-3'")

    def test_pr_title(self):
        self.assertBlocked('gh pr create --title "feat: x [sc-1]" --body "[sc-1]"')

    def test_pr_title_equals_form(self):
        self.assertBlocked('gh pr create --title="feat: x sc-1" --body "ok"')

    def test_pr_edit_title(self):
        self.assertBlocked("gh pr edit 5 -t 'sc-1 thing'")

    def test_commit_then_push_branch_still_scans_message(self):
        self.assertBlocked('git commit -m "x sc-1" && git push origin feat/sc-1-x')

    def test_message_names_the_hit_the_place_and_the_rule(self):
        err = self.assertBlocked('git commit -m "x sc-123"')
        self.assertIn("sc-123 in commit message", err)
        self.assertIn("pull-request description", err)
        self.assertIn("by its title", err)


class FileBlocks(Base):
    def test_commit_message_file_relative_to_cwd(self):
        with tempfile.TemporaryDirectory() as d:
            self.write_file(d, "msg.txt", "fix: y\n\n[sc-777]\n")
            err = self.assertBlocked("git commit -F msg.txt", cwd=d)
            self.assertIn("commit message file", err)

    def test_commit_message_file_absolute(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.write_file(d, "msg.txt", "fix: y\n\nRefs sc-778\n")
            self.assertBlocked("git commit -F " + path)

    def test_clean_commit_message_file_allowed(self):
        with tempfile.TemporaryDirectory() as d:
            self.write_file(d, "msg.txt", "fix: guard against an empty payload\n")
            self.assertAllowed("git commit -F msg.txt", cwd=d)

    def test_missing_message_file_allowed(self):
        self.assertAllowed("git commit -F /nonexistent/msg.txt")

    def test_pr_comment_body_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.write_file(d, "b.md", "tracked in sc-1")
            self.assertBlocked("gh pr comment 12 --body-file " + path)

    def test_api_body_from_file(self):
        with tempfile.TemporaryDirectory() as d:
            self.write_file(d, "b.md", "tracked in sc-1")
            self.assertBlocked("gh api repos/o/r/issues/1/comments -F body=@b.md", cwd=d)

    def test_thread_close_reply_file(self):
        with tempfile.TemporaryDirectory() as d:
            self.write_file(d, "r.md", "Done, see sc-42")
            err = self.assertBlocked("~/.agents/tools/copilot-review/pr-thread-close.sh acme/widgets 34 999 r.md",
                                     cwd=d)
            self.assertIn("PR reply file", err)

    def test_thread_close_with_a_quoted_executable_path(self):
        with tempfile.TemporaryDirectory() as d:
            self.write_file(d, "r.md", "Done, see sc-42")
            self.assertBlocked('"$HOME/.agents/tools/copilot-review/pr-thread-close.sh" acme/widgets 34 999 r.md',
                               cwd=d)

    def test_api_input_payload_file(self):
        with tempfile.TemporaryDirectory() as d:
            self.write_file(d, "payload.json", '{"body": "See sc-42"}')
            self.assertBlocked("gh api --method POST repos/o/r/issues/1/comments --input payload.json", cwd=d)
            self.assertBlocked("gh api repos/o/r/pulls/1/comments/2/replies --input=payload.json", cwd=d)

    def test_two_thread_close_calls_on_one_line_check_their_own_files(self):
        with tempfile.TemporaryDirectory() as d:
            self.write_file(d, "clean.md", "Fixed.")
            self.write_file(d, "reply.md", "Done, see sc-42")
            self.assertBlocked("pr-thread-close.sh acme/widgets 34 998 clean.md && "
                               "pr-thread-close.sh acme/widgets 34 999 reply.md", cwd=d)

    def test_commit_with_git_dir_option(self):
        self.assertBlocked('git -C . commit -m "fix: sc-42"')
        self.assertBlocked('git -C sub -c user.name=x commit -m "fix: sc-42"')

    def test_commit_message_file_attached_to_the_flag(self):
        with tempfile.TemporaryDirectory() as d:
            self.write_file(d, "msg.md", "fix: thing\n\nsc-42\n")
            self.assertBlocked("git commit -Fmsg.md", cwd=d)

    def test_thread_close_clean_reply_file_allowed(self):
        with tempfile.TemporaryDirectory() as d:
            self.write_file(d, "r.md", "Fixed in the next commit.")
            self.assertAllowed("pr-thread-close.sh acme/widgets 34 999 r.md", cwd=d)

    def test_thread_close_only_checks_its_reply_argument(self):
        with tempfile.TemporaryDirectory() as d:
            self.write_file(d, "other.md", "Done, see sc-42")
            self.write_file(d, "r.md", "Fixed.")
            self.assertAllowed("pr-thread-close.sh acme/widgets 34 999 r.md", cwd=d)


class Allows(Base):
    def test_clean_commit(self):
        self.assertAllowed('git commit -m "fix: guard against empty payload"')

    def test_branch_name_in_chain(self):
        self.assertAllowed(
            'git checkout -b feat/sc-611-x && git commit -m "feat: x" && git push -u origin feat/sc-611-x')

    def test_branch_name_in_chained_push(self):
        self.assertAllowed('git push origin feat/sc-123-slug && git push --tags')

    def test_pr_body_keeps_link(self):
        self.assertAllowed('gh pr create --title "feat: matcher" --body "[sc-611]" --assignee someone')

    def test_pr_body_after_commit(self):
        self.assertAllowed('git commit -m "feat: y" && gh pr create -t "feat: y" -b "[sc-1]"')

    def test_pr_edit_body_only(self):
        self.assertAllowed('gh pr edit 5 --body "Closes [sc-1]"')

    def test_non_trigger_mentions(self):
        self.assertAllowed("git log --all --grep=sc-611")
        self.assertAllowed("echo sc-1")

    def test_word_containing_sc(self):
        self.assertAllowed('git commit -m "refactor: misc-12 cleanup, desc-3"')

    def test_no_trigger_exits_immediately(self):
        self.assertAllowed("ls -la")


class GenericIdsAreNotTrackerIds(Base):
    """A generic [A-Z]+-digits default would block these, so none ships."""

    def test_default_config(self):
        for text in ("UTF-8", "SHA-256", "ISO-8601"):
            with self.subTest(text=text):
                self.assertAllowed('git commit -m "fix: decode %s input"' % text)

    def test_with_jira_keys_configured(self):
        for text in ("UTF-8", "SHA-256", "ISO-8601"):
            with self.subTest(text=text):
                self.assertAllowed('git commit -m "fix: decode %s input"' % text, config={"jira_keys": ["PAY"]})

    def test_key_must_be_whole_word(self):
        self.assertAllowed('git commit -m "x XPAY-12 PAYX-12"', config={"jira_keys": ["PAY"]})

    def test_shortcut_disabled_and_no_keys_checks_nothing(self):
        self.assertAllowed('git commit -m "x sc-1 UTF-8"', config={"shortcut": False})


class JiraConfig(Base):
    CONFIG = {"jira_keys": ["PAY", "OPS"]}

    def test_commit_blocked(self):
        self.assertBlocked('git commit -m "fix: refund rounding PAY-123"', config=self.CONFIG, mentions="PAY-123")

    def test_second_key_blocked(self):
        self.assertBlocked('git commit -m "fix: OPS-9 retry"', config=self.CONFIG, mentions="OPS-9")

    def test_unlisted_key_allowed(self):
        self.assertAllowed('git commit -m "fix: ABC-123 retry"', config=self.CONFIG)

    def test_browse_url_blocked(self):
        self.assertBlocked('git commit -m "see https://acme.example.net/browse/PAY-5"', config=self.CONFIG)

    def test_comment_blocked(self):
        self.assertBlocked('gh pr comment 3 --body "relates to PAY-7"', config=self.CONFIG)

    def test_title_blocked(self):
        self.assertBlocked('gh pr create --title "PAY-1 refunds" --body "x"', config=self.CONFIG)

    def test_pr_body_allowed(self):
        self.assertAllowed('gh pr create --title "feat: refunds" --body "Closes PAY-123"', config=self.CONFIG)

    def test_branch_name_allowed(self):
        self.assertAllowed('git commit -m "feat: x" && git push origin feat/PAY-123-refunds', config=self.CONFIG)

    def test_shortcut_still_on_alongside_jira(self):
        self.assertBlocked('git commit -m "x sc-1"', config=self.CONFIG)

    def test_commit_file_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            self.write_file(d, "m.txt", "fix: x\n\nPAY-44\n")
            self.assertBlocked("git commit -F m.txt", cwd=d, config=self.CONFIG)

    def test_key_with_regex_characters_is_escaped(self):
        self.assertAllowed('git commit -m "x ABC-1"', config={"jira_keys": ["A.C"]})


class LinearConfig(Base):
    CONFIG = {"linear_keys": ["ENG"]}

    def test_issue_url_blocked(self):
        self.assertBlocked('git commit -m "see https://linear.app/acme/issue/ENG-45/fix-it"', config=self.CONFIG)

    def test_identifier_blocked(self):
        self.assertBlocked('gh pr comment 3 --body "ENG-45 again"', config=self.CONFIG)

    def test_url_for_unlisted_key_allowed(self):
        self.assertAllowed('git commit -m "see https://linear.app/acme/issue/WEB-45/fix-it"', config=self.CONFIG)

    def test_pr_body_allowed(self):
        self.assertAllowed('gh pr create --title "feat: x" --body "https://linear.app/acme/issue/ENG-45"',
                           config=self.CONFIG)


class ShortcutOffAndExtras(Base):
    def test_shortcut_disabled(self):
        self.assertAllowed('git commit -m "x [sc-321] [ch99]"', config={"shortcut": False})

    def test_shortcut_disabled_but_jira_active(self):
        cfg = {"shortcut": False, "jira_keys": ["PAY"]}
        self.assertAllowed('git commit -m "x sc-1"', config=cfg)
        self.assertBlocked('git commit -m "x PAY-1"', config=cfg)

    def test_extra_pattern(self):
        cfg = {"shortcut": False, "extra_patterns": [r"TICKET#\d+"]}
        self.assertBlocked('git commit -m "x TICKET#42"', config=cfg, mentions="TICKET#42")
        self.assertAllowed('git commit -m "x TICKET 42"', config=cfg)


class FailsOpen(Base):
    def test_bad_json(self):
        p = subprocess.run([sys.executable, str(SCRIPT)], input="not json", capture_output=True, text=True)
        self.assertEqual(p.returncode, 0)

    def test_empty_stdin(self):
        p = subprocess.run([sys.executable, str(SCRIPT)], input="", capture_output=True, text=True)
        self.assertEqual(p.returncode, 0)

    def test_payload_of_wrong_shape(self):
        for payload in ('[]', '{"tool_input": 5}', '{"tool_input": {"command": 7}}', 'null'):
            with self.subTest(payload=payload):
                p = subprocess.run([sys.executable, str(SCRIPT)], input=payload, capture_output=True, text=True)
                self.assertEqual(p.returncode, 0, p.stderr)

    def test_garbage_config_falls_back_to_shortcut_defaults(self):
        code, err = run('git commit -m "x sc-1"', config="{not json")
        self.assertEqual(code, 2, err)
        self.assertIn("cannot use the config", err)

    def test_config_that_is_not_an_object(self):
        code, _ = run('git commit -m "x sc-1"', config="[1, 2]")
        self.assertEqual(code, 2)

    def test_missing_config_file(self):
        env = {"PATH": os.environ["PATH"], "TRACKER_ID_GUARD_CONFIG": "/nonexistent/config.json"}
        payload = json.dumps({"tool_input": {"command": 'git commit -m "x sc-1"'}, "cwd": "/tmp"})
        p = subprocess.run([sys.executable, str(SCRIPT)], input=payload, capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 2, p.stderr)

    def test_invalid_regex_is_skipped_not_fatal(self):
        cfg = {"shortcut": False, "extra_patterns": ["(unclosed", r"OK#\d+"]}
        code, err = run('git commit -m "x OK#1"', config=cfg)
        self.assertEqual(code, 2, err)
        self.assertIn("ignoring an invalid pattern", err)

    def test_bad_keys_are_ignored(self):
        self.assertAllowed('git commit -m "x PAY-1"', config={"jira_keys": [5, "", "a b", None]})

    def test_unbalanced_quote_in_thread_close(self):
        self.assertAllowed("pr-thread-close.sh a/b 1 2 'unclosed")


class ShippedCommand(unittest.TestCase):
    """The command in hooks.json, run as the harness runs it: through a shell, with the payload on stdin."""

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", self.home], check=False))
        hook = json.loads((SCRIPT.parent / "hooks.json").read_text(encoding="utf-8"))
        self.command = hook["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        commit = 'git commit -m "fix: thing sc-123"'
        self.payload = json.dumps({"tool_input": {"command": commit}, "cwd": self.home})

    def run_shipped(self):
        env = {"PATH": os.environ["PATH"], "HOME": self.home}
        return subprocess.run(["sh", "-c", self.command], input=self.payload, capture_output=True, text=True,
                              env=env, timeout=30)

    def test_missing_script_never_blocks(self):
        self.assertEqual(self.run_shipped().returncode, 0)

    def test_installed_script_blocks(self):
        target = Path(self.home) / ".agents" / "hooks" / "tracker-id-guard"
        target.mkdir(parents=True)
        (target / "tracker_id_guard.py").write_bytes(SCRIPT.read_bytes())
        self.assertEqual(self.run_shipped().returncode, 2)


if __name__ == "__main__":
    unittest.main()
