"""Tests for self-metrics: the computation in process, the hook and the runner as subprocesses."""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "lib"))
import lexicon  # noqa: E402
import self_metrics as m  # noqa: E402
import self_metrics_hook as hook_module  # noqa: E402

HOOK = os.path.join(HERE, "..", "self_metrics_hook.py")
RUNNER = os.path.join(HERE, "..", "self_metrics.py")
NOW = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)


def write_transcript(directory, name, pairs):
    """pairs: (timestamp, assistant_text, user_reply)"""
    with open(os.path.join(directory, name), "w", encoding="utf-8") as fh:
        for stamp, mine, his in pairs:
            fh.write(json.dumps({"type": "assistant", "timestamp": stamp,
                                 "message": {"role": "assistant", "content": [{"type": "text", "text": mine}]}}) + "\n")
            fh.write(json.dumps({"type": "user", "timestamp": stamp,
                                 "message": {"role": "user", "content": his}}) + "\n")


class Compute(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.lex = lexicon.load()

    def test_windows_gates_and_counts(self):
        write_transcript(self.tmp.name, "a.jsonl", [
            ("2026-11-28T10:00:00Z", "I recommend the second. Shall I?", "go"),        # current: counted ask
            ("2026-11-28T11:00:00Z", "CI is green. Merge it?", "yes"),                 # current: gate, not counted
            ("2026-11-29T10:00:00Z", "x" * 100, "I don't understand what this tiny PR is"),  # current: complaint
            ("2026-11-29T11:00:00Z", "All done. Nothing needed from you.", "ok"),      # current: not an ask
            ("2026-11-20T10:00:00Z", "Shall I?", "ok"),                                # previous: counted ask
            ("2026-11-01T10:00:00Z", "Shall I?", "ok"),                                # outside both windows
        ])
        result = m.compute(NOW, self.tmp.name, self.lex)
        self.assertEqual(result["current"], {"messages": 4, "asks_per_100": 25.0, "complaints_per_100": 25.0,
                                             "median_reply_chars": 33})
        self.assertEqual(result["previous"], {"messages": 1, "asks_per_100": 100.0, "complaints_per_100": 0.0,
                                              "median_reply_chars": 8})
        self.assertFalse(result["seen"])

    def test_gate_is_judged_on_the_last_paragraph_only(self):
        status_then_ask = "Waiting for CI, then merging.\n\nTwo options.\n\nI recommend the second. Shall I?"
        ask_then_status = "I recommend the second. Shall I?\n\nMeanwhile CI is running for the merge."
        self.assertTrue(m.is_ask(status_then_ask, "go", self.lex))
        self.assertFalse(m.is_ask(ask_then_status, "go", self.lex))
        self.assertFalse(m.is_ask("Shall I delete the old branches?", "go", self.lex))

    def test_gate_word_inside_another_word_is_not_a_gate(self):
        self.assertTrue(m.is_ask("Replace the dropdown with a select. Shall I?", "yes", self.lex))

    def test_only_a_bare_approval_counts(self):
        self.assertFalse(m.is_ask("Shall I?", "what about option B", self.lex))
        self.assertFalse(m.is_ask("Shall I?", "good idea, but not now", self.lex))
        self.assertTrue(m.is_ask("Shall I?", "OK", self.lex))

    def test_go_as_a_verb_is_not_an_approval(self):
        self.assertFalse(m.is_ask("Shall I?", "go back and redo it", self.lex))
        self.assertFalse(m.is_ask("Shall I?", "go to the second option", self.lex))

    def test_go_as_an_approval_with_or_without_more_words(self):
        for reply in ("go", "Go.", "go, and rename it", "go - and rename it", "go ahead", "go for it",
                      "ok, but also change X", "yes \u2014 plus rename Y"):
            self.assertTrue(m.is_ask("Shall I?", reply, self.lex), reply)

    def test_url_or_code_with_a_question_mark_is_not_a_question(self):
        self.assertFalse(m.is_ask("See https://example.com/a?b=1 for the details.", "ok", self.lex))
        self.assertFalse(m.is_ask("The regex is `^a?$` and it works.", "ok", self.lex))
        self.assertTrue(m.is_ask("See https://example.com/a?b=1\n\nShall I?", "ok", self.lex))

    def test_blank_line_inside_a_fence_does_not_make_the_fence_the_last_paragraph(self):
        self.assertFalse(m.is_ask("Done.\n```\nfoo\n\nwhat?\n```", "ok", self.lex))

    def test_gate_word_in_code_of_the_last_paragraph_is_a_gate(self):
        self.assertFalse(m.is_ask("Shall I run this?\n```\ngit merge feature\n```", "ok", self.lex))
        self.assertTrue(m.is_ask("Shall I run this?\n```\ngit status\n```", "ok", self.lex))

    def test_statement_is_not_an_ask(self):
        self.assertFalse(m.is_ask("Tests are green.", "ok", self.lex))
        self.assertFalse(m.is_ask("", "ok", self.lex))

    def test_ask_phrase_without_a_question_mark_counts(self):
        self.assertTrue(m.is_ask("Waiting for your decision on the naming.", "go", self.lex))

    def test_empty_window(self):
        result = m.compute(NOW, self.tmp.name, self.lex)
        self.assertEqual(result["current"], {"messages": 0, "asks_per_100": None, "complaints_per_100": None,
                                             "median_reply_chars": None})

    def test_custom_lexicon_changes_the_numbers(self):
        write_transcript(self.tmp.name, "a.jsonl", [("2026-11-28T10:00:00Z", "Shall I?", "affirmative")])
        self.assertEqual(m.compute(NOW, self.tmp.name, self.lex)["current"]["asks_per_100"], 0.0)
        path = os.path.join(self.tmp.name, "lex.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"approvals": ["affirmative"]}, fh)
        self.assertEqual(m.compute(NOW, self.tmp.name, lexicon.load(path))["current"]["asks_per_100"], 100.0)

    def test_queued_message_counts_as_a_user_message(self):
        with open(os.path.join(self.tmp.name, "q.jsonl"), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "assistant", "message": {"content": [
                {"type": "text", "text": "Shall I?"}]}}) + "\n")
            fh.write(json.dumps({"type": "attachment", "timestamp": "2026-11-28T10:00:00Z",
                                 "attachment": {"type": "queued_command", "prompt": "go"}}) + "\n")
        self.assertEqual(m.compute(NOW, self.tmp.name, self.lex)["current"]["asks_per_100"], 100.0)

    def test_old_files_are_not_read(self):
        write_transcript(self.tmp.name, "old.jsonl", [("2026-11-28T10:00:00Z", "Shall I?", "go")])
        old = NOW.timestamp() - 40 * 86400
        os.utime(os.path.join(self.tmp.name, "old.jsonl"), (old, old))
        self.assertEqual(m.compute(NOW, self.tmp.name, self.lex)["current"]["messages"], 0)


class Runner(unittest.TestCase):
    def test_writes_state_and_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_transcript(tmp, "a.jsonl", [("2026-11-28T10:00:00Z", "Shall I?", "go")])
            out = os.path.join(tmp, "state", "sm.json")
            env = {k: v for k, v in os.environ.items() if k != "AGENT_LEXICON"}
            proc = subprocess.run([sys.executable, RUNNER, tmp, "--now", "2026-12-01T00:00:00Z", "--out", out],
                                  capture_output=True, text=True, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            state = json.loads(Path(out).read_text())
            self.assertEqual(state["current"]["asks_per_100"], 100.0)
            self.assertFalse(state["seen"])
            history = Path(tmp, "state", "sm-history.jsonl").read_text().splitlines()
            self.assertEqual(len(history), 1)
            subprocess.run([sys.executable, RUNNER, tmp, "--out", out], capture_output=True, text=True, env=env)
            self.assertEqual(len(Path(tmp, "state", "sm-history.jsonl").read_text().splitlines()), 2)

    def run_now(self, tmp, now):
        out = os.path.join(tmp, "state.json")
        env = {k: v for k, v in os.environ.items() if k != "AGENT_LEXICON"}
        proc = subprocess.run([sys.executable, RUNNER, tmp, "--now", now, "--out", out], capture_output=True,
                              text=True, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_now_with_an_offset_is_converted_to_utc(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_transcript(tmp, "a.jsonl", [("2026-11-30T09:00:00Z", "Shall I?", "go"),
                                              ("2026-11-24T09:00:00Z", "Shall I?", "go")])
            offset = self.run_now(tmp, "2026-12-01T10:00:00+02:00")
            utc = self.run_now(tmp, "2026-12-01T08:00:00Z")
            self.assertEqual(offset["window_end"], "2026-12-01T08:00:00Z")
            self.assertEqual((offset["current"], offset["previous"]), (utc["current"], utc["previous"]))

    def test_naive_now_is_taken_as_utc(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.run_now(tmp, "2026-12-01T08:00:00")["window_end"], "2026-12-01T08:00:00Z")

    def test_directory_from_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_transcript(tmp, "a.jsonl", [("2026-11-28T10:00:00Z", "Shall I?", "go")])
            env = dict(os.environ, SELF_METRICS_PROJECTS=tmp)
            proc = subprocess.run([sys.executable, RUNNER, "--now", "2026-12-01T00:00:00Z",
                                   "--out", os.path.join(tmp, "o.json")], capture_output=True, text=True, env=env)
            self.assertEqual(json.loads(proc.stdout)["current"]["messages"], 1)

    def test_no_directory_is_a_usage_error(self):
        env = {k: v for k, v in os.environ.items() if k != "SELF_METRICS_PROJECTS"}
        proc = subprocess.run([sys.executable, RUNNER], capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 2)

    def test_default_state_follows_xdg_and_the_transcripts_directory(self):
        saved = {k: os.environ.pop(k, None) for k in ("SELF_METRICS_OUT", "XDG_STATE_HOME")}
        self.addCleanup(lambda: [os.environ.__setitem__(k, v) for k, v in saved.items() if v is not None])
        os.environ["XDG_STATE_HOME"] = "/xdg"
        self.assertEqual(m.default_state("/a/proj-one"), Path("/xdg/self-metrics/proj-one.json"))
        self.assertEqual(m.default_state("/a/proj-one/"), Path("/xdg/self-metrics/proj-one.json"))
        self.assertNotEqual(m.default_state("/a/proj-one"), m.default_state("/a/proj-two"))
        os.environ["SELF_METRICS_OUT"] = "/elsewhere/x.json"
        self.assertEqual(m.default_state("/a/proj-one"), Path("/elsewhere/x.json"))
        del os.environ["SELF_METRICS_OUT"], os.environ["XDG_STATE_HOME"]
        self.assertEqual(m.default_state("/a/proj-one"),
                         Path.home() / ".local" / "state" / "self-metrics" / "proj-one.json")

    def test_runner_without_out_writes_the_per_directory_state(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as xdg:
            proj = os.path.join(tmp, "proj-x")
            os.mkdir(proj)
            env = {k: v for k, v in os.environ.items() if k not in ("SELF_METRICS_OUT", "AGENT_LEXICON")}
            env["XDG_STATE_HOME"] = xdg
            subprocess.run([sys.executable, RUNNER, proj], capture_output=True, text=True, env=env, check=True)
            self.assertTrue(Path(xdg, "self-metrics", "proj-x.json").exists())
            self.assertTrue(Path(xdg, "self-metrics", "proj-x-history.jsonl").exists())

    def test_temp_files_are_unique_and_beside_the_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            seen = []
            original = Path.replace

            def spy(self, target):
                seen.append(self)
                return original(self, target)

            Path.replace = spy
            try:
                out = Path(tmp) / "s.json"
                m.write_result({"a": 1}, out)
                m.write_result({"a": 2}, out)
            finally:
                Path.replace = original
            self.assertEqual(len(seen), 2)
            self.assertNotEqual(seen[0], seen[1])
            self.assertTrue(all(p.parent == out.parent and p != out.with_suffix(".tmp") for p in seen))


class Hook(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "self-metrics.json"
        self.marker = Path(self.tmp.name) / "ran"
        fake = Path(self.tmp.name) / "fake.py"
        fake.write_text("import pathlib, sys\npathlib.Path({!r}).write_text(' '.join(sys.argv[1:]))\n".format(
            str(self.marker)), encoding="utf-8")
        self.env = {k: v for k, v in os.environ.items() if k != "SELF_METRICS_PROJECTS"}
        self.env.update(SELF_METRICS_OUT=str(self.state), SELF_METRICS_SCRIPT=str(fake),
                        SELF_METRICS_PYTHON=sys.executable)
        self.payload = {"transcript_path": os.path.join(self.tmp.name, "proj", "s.jsonl")}

    def run_hook(self, payload=None):
        return subprocess.run([sys.executable, HOOK], input=json.dumps(self.payload if payload is None else payload),
                              capture_output=True, text=True, env=self.env)

    def write_state(self, age_days, seen):
        run_at = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=age_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        current = {"messages": 10, "asks_per_100": 3.0, "complaints_per_100": 1.0, "median_reply_chars": 600}
        self.state.write_text(json.dumps({"run_at": run_at, "current": current,
                                          "previous": dict(current, asks_per_100=5.0), "seen": seen}))

    def wait_marker(self):
        for _ in range(50):
            if self.marker.exists():
                return True
            time.sleep(0.1)
        return False

    def lock_gone(self):
        for _ in range(50):
            if not self.state.with_suffix(".lock").exists():
                return True
            time.sleep(0.1)
        return False

    def test_no_state_spawns_silently_on_the_payload_directory(self):
        proc = self.run_hook()
        self.assertEqual(proc.stdout, "")
        self.assertTrue(self.wait_marker())
        self.assertEqual(self.marker.read_text(),
                         "{} --out {}".format(os.path.join(self.tmp.name, "proj"), self.state))
        self.assertTrue(self.lock_gone())

    def test_env_directory_wins_over_the_payload(self):
        self.env["SELF_METRICS_PROJECTS"] = "/some/dir"
        self.run_hook()
        self.assertTrue(self.wait_marker())
        self.assertTrue(self.marker.read_text().startswith("/some/dir "))

    def test_no_directory_means_no_spawn(self):
        self.assertEqual(self.run_hook({}).stdout, "")
        time.sleep(0.3)
        self.assertFalse(self.marker.exists())

    def test_unseen_injected_once_and_marked_seen(self):
        self.write_state(1, False)
        proc = self.run_hook()
        context = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("3.0 [5.0]", context)
        self.assertIn("user messages: 10 [10]", context)
        self.assertIn("if any of the first three got worse, tell the user in one line", context.lower())
        self.assertIn("otherwise do not mention it", context)
        self.assertTrue(json.loads(self.state.read_text())["seen"])
        self.assertEqual(self.run_hook().stdout, "")
        time.sleep(0.3)
        self.assertFalse(self.marker.exists())

    def test_stale_unseen_state_is_marked_seen_before_the_runner_starts(self):
        self.write_state(8, False)
        at_spawn = []
        fresh = {"run_at": "2099-01-01T00:00:00Z", "current": {"messages": 1}, "previous": {}, "seen": False}
        real_popen = hook_module.subprocess.Popen

        def fake_popen(*args, **kwargs):
            at_spawn.append(json.loads(self.state.read_text())["seen"])
            self.state.write_text(json.dumps(fresh))  # the runner finishing at once
            return real_popen([sys.executable, "-c", "pass"])

        hook_module.subprocess.Popen = fake_popen
        saved = (sys.stdin, sys.stdout, dict(os.environ))
        sys.stdin, sys.stdout = io.StringIO(json.dumps(self.payload)), io.StringIO()
        os.environ.update(self.env)
        try:
            hook_module.main()
        finally:
            hook_module.subprocess.Popen = real_popen
            sys.stdin, sys.stdout = saved[0], saved[1]
            os.environ.clear()
            os.environ.update(saved[2])
        self.assertEqual(at_spawn, [True])
        self.assertEqual(json.loads(self.state.read_text()), fresh)

    def test_missing_numbers_render_as_na(self):
        self.state.write_text(json.dumps({"run_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                          "current": {"messages": 0, "asks_per_100": None},
                                          "previous": {}, "seen": False}))
        context = json.loads(self.run_hook().stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("n/a [n/a]", context)

    def test_stale_spawns(self):
        self.write_state(8, True)
        self.assertEqual(self.run_hook().stdout, "")
        self.assertTrue(self.wait_marker())

    def test_fresh_and_seen_does_nothing(self):
        self.write_state(1, True)
        self.assertEqual(self.run_hook().stdout, "")
        time.sleep(0.3)
        self.assertFalse(self.marker.exists())

    def test_live_lock_blocks_a_second_runner(self):
        self.write_state(8, True)
        self.state.with_suffix(".lock").write_text("")
        self.assertEqual(self.run_hook().stdout, "")
        time.sleep(0.3)
        self.assertFalse(self.marker.exists())

    def test_stale_lock_is_replaced(self):
        self.write_state(8, True)
        lock = self.state.with_suffix(".lock")
        lock.write_text("")
        old = time.time() - 2 * 3600
        os.utime(lock, (old, old))
        self.run_hook()
        self.assertTrue(self.wait_marker())

    def test_unopenable_log_leaves_no_lock(self):
        state = Path(self.tmp.name) / "sm" / "self-metrics.json"
        state.parent.mkdir()
        state.with_suffix(".log").mkdir()  # opening a directory for append fails
        with self.assertRaises(OSError):
            hook_module.spawn(dt.datetime.now(dt.timezone.utc), state, self.tmp.name)
        self.assertFalse(state.with_suffix(".lock").exists())

    def test_failed_spawn_removes_the_lock(self):
        state = Path(self.tmp.name) / "self-metrics.json"

        def boom(*args, **kwargs):
            raise OSError("no fork")

        original = hook_module.subprocess.Popen
        hook_module.subprocess.Popen = boom
        try:
            with self.assertRaises(OSError):
                hook_module.spawn(dt.datetime.now(dt.timezone.utc), state, self.tmp.name)
        finally:
            hook_module.subprocess.Popen = original
        self.assertFalse(state.with_suffix(".lock").exists())

    def test_damaged_state_is_recomputed(self):
        self.state.write_text("{not json")
        self.assertEqual(self.run_hook().stdout, "")
        self.assertTrue(self.wait_marker())

    def test_garbage_stdin_fails_open(self):
        proc = subprocess.run([sys.executable, HOOK], input="garbage", capture_output=True, text=True, env=self.env)
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))


if __name__ == "__main__":
    unittest.main()
