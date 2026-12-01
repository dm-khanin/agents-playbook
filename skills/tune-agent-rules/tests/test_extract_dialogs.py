import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "extract_dialogs.py"
LIB = HERE.parents[2] / "hooks" / "lib"
NOW = "2026-03-01T12:00:00Z"


def user(ts, text, **extra):
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}, **extra}


def assistant(text, **extra):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
            **extra}


def write_session(directory, name, entries):
    path = Path(directory) / f"{name}.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return path


def run(transcripts, out, *args, env=None):
    full_env = dict(os.environ, AGENT_HOOKS_LIB=str(LIB))
    full_env.update(env or {})
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(transcripts), "--out", str(out), "--now", NOW, *args],
        capture_output=True, text=True, env=full_env)


class ExtractDialogsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / "src"
        self.out = Path(tmp.name) / "out"
        self.src.mkdir()

    def dialog(self, name):
        return (self.out / f"{name}.txt").read_text(encoding="utf-8")

    def test_block_format_and_pairing(self):
        write_session(self.src, "s1", [
            user("2026-02-27T10:00:00Z", "start please"),
            assistant("Shall I merge it?"),
            user("2026-02-27T10:01:00Z", "go"),
        ])
        result = run(self.src, self.out)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.dialog("s1")
        self.assertIn("[2026-02-27T10:01:00Z]\nASSISTANT (len 17): Shall I merge it?\nUSER: go\n", text)
        self.assertIn("[2026-02-27T10:00:00Z]\nASSISTANT (len 0): \nUSER: start please\n", text)

    def test_tool_results_and_sidechains_are_skipped(self):
        write_session(self.src, "s1", [
            user("2026-02-27T10:00:00Z", "real message"),
            assistant("calling a tool"),
            {"type": "user", "timestamp": "2026-02-27T10:00:30Z", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "TOOLOUTPUT"}]}},
            user("2026-02-27T10:00:40Z", "SIDECHAINTEXT", isSidechain=True),
            user("2026-02-27T10:00:45Z", "METATEXT", isMeta=True),
            user("2026-02-27T10:00:50Z", "<command-name>/clear</command-name>"),
        ])
        run(self.src, self.out)
        text = self.dialog("s1")
        self.assertIn("real message", text)
        for banned in ("TOOLOUTPUT", "SIDECHAINTEXT", "METATEXT", "command-name"):
            self.assertNotIn(banned, text)
        self.assertEqual(text.count("USER:"), 1)

    def test_queued_command_counts_as_user(self):
        write_session(self.src, "s1", [
            user("2026-02-27T10:00:00Z", "first"),
            assistant("working"),
            {"type": "attachment", "timestamp": "2026-02-27T10:02:00Z",
             "attachment": {"type": "queued_command", "prompt": "typed while running"}},
        ])
        run(self.src, self.out)
        self.assertIn("[2026-02-27T10:02:00Z]\nASSISTANT (len 7): working\nUSER: typed while running\n",
                      self.dialog("s1"))

    def test_assistant_tail_truncated_with_full_length_in_header(self):
        long_text = "HEAD" + "x" * 2996 + "TAIL"
        write_session(self.src, "s1", [assistant(long_text), user("2026-02-27T10:00:00Z", "ok")])
        run(self.src, self.out)
        text = self.dialog("s1")
        self.assertIn("ASSISTANT (len 3004): ", text)
        self.assertIn("TAIL\nUSER: ok", text)
        self.assertNotIn("HEAD", text)
        shown = text.split("ASSISTANT (len 3004): ")[1].split("\n")[0]
        self.assertEqual(len(shown), 1800)

    def test_user_text_cut(self):
        write_session(self.src, "s1", [user("2026-02-27T10:00:00Z", "S" + "y" * 2000 + "END")])
        run(self.src, self.out)
        line = self.dialog("s1").split("USER: ")[1].split("\n")[0]
        self.assertTrue(line.startswith("Sy"))
        self.assertNotIn("END", line)
        self.assertEqual(len(line), 1500 + len(" [cut]"))

    def test_day_window(self):
        write_session(self.src, "mixed", [
            user("2026-01-01T10:00:00Z", "OLDMESSAGE"),
            user("2026-02-27T10:00:00Z", "NEWMESSAGE"),
        ])
        write_session(self.src, "old", [user("2025-12-01T10:00:00Z", "ANCIENT")])
        result = run(self.src, self.out, "--days", "30")
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.dialog("mixed")
        self.assertIn("NEWMESSAGE", text)
        self.assertNotIn("OLDMESSAGE", text)
        self.assertFalse((self.out / "old.txt").exists())
        self.assertIn("1 sessions, 1 user messages", result.stdout)
        # the default window is 60 days: the January message is inside it
        run(self.src, self.out)
        self.assertIn("OLDMESSAGE", self.dialog("mixed"))
        self.assertFalse((self.out / "old.txt").exists())

    def test_messages_after_now_are_excluded(self):
        write_session(self.src, "future", [
            user("2026-02-27T10:00:00Z", "INWINDOW"),
            user("2026-03-02T10:00:00Z", "LATERMESSAGE"),
        ])
        result = run(self.src, self.out)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.dialog("future")
        self.assertIn("INWINDOW", text)
        self.assertNotIn("LATERMESSAGE", text)

    def test_groups_are_balanced_and_complete(self):
        sizes = [900, 800, 700, 100, 100, 100, 100, 100, 50, 50]
        for index, size in enumerate(sizes):
            write_session(self.src, f"s{index}", [user("2026-02-27T10:00:00Z", "z" * size)])
        result = run(self.src, self.out, "--groups", "3")
        self.assertEqual(result.returncode, 0, result.stderr)
        listed, loads = [], []
        for number in (1, 2, 3):
            members = (self.out / f"group{number}.txt").read_text(encoding="utf-8").split()
            listed += members
            loads.append(sum(os.path.getsize(m) for m in members))
        self.assertEqual(len(listed), 10)
        self.assertEqual(len(set(listed)), 10)
        self.assertLessEqual(max(loads) - min(loads), 300, loads)
        self.assertFalse((self.out / "group4.txt").exists())

    def test_missing_lib_is_a_clear_error(self):
        write_session(self.src, "s1", [user("2026-02-27T10:00:00Z", "hi")])
        missing = self.out.parent / "no-such-lib"
        result = run(self.src, self.out, env={"AGENT_HOOKS_LIB": str(missing)})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("transcript.py not found", result.stderr)
        self.assertIn(str(missing), result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_default_lib_candidates_are_tried_without_env(self):
        write_session(self.src, "s1", [user("2026-02-27T10:00:00Z", "hi")])
        env = dict(os.environ, HOME=str(self.out.parent))
        env.pop("AGENT_HOOKS_LIB", None)
        # run from a copy outside any checkout: neither ~/.agents nor ../../../hooks/lib exists
        lonely = self.out.parent / "a" / "b" / "c" / "scripts"
        lonely.mkdir(parents=True)
        copy = lonely / "extract_dialogs.py"
        copy.write_text(SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
        result = subprocess.run([sys.executable, str(copy), str(self.src), "--out", str(self.out), "--now", NOW],
                                capture_output=True, text=True, env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("transcript.py not found", result.stderr)
        # the checkout-relative fallback works from the real location
        real = subprocess.run([sys.executable, str(SCRIPT), str(self.src), "--out", str(self.out), "--now", NOW],
                              capture_output=True, text=True, env=env)
        self.assertEqual(real.returncode, 0, real.stderr)


if __name__ == "__main__":
    unittest.main()
