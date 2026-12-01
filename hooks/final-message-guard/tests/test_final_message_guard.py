"""Tests for final-message-guard: the checks in process, the hook as a subprocess."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "final_message_guard.py")
sys.path.insert(0, os.path.join(HERE, ".."))
import final_message_guard as g  # noqa: E402

sys.path.insert(0, os.path.join(HERE, "..", "..", "lib"))
import lexicon  # noqa: E402


def kinds(blocks, lex=None):
    return [kind for kind, _ in g.check(blocks, lex)]


class Buried(unittest.TestCase):
    def test_mid_question_dropped_from_final(self):
        self.assertEqual(kinds(["Found two paths. Tell me which one you want, A or B?", "Ran the tests, all green."]),
                         ["buried"])

    def test_tilde_fenced_question_is_not_buried(self):
        self.assertEqual(kinds(["Quoted output:\n~~~\nWhich one do you want?\n~~~", "Done."]), [])

    def test_carried_as_question(self):
        self.assertEqual(kinds(["Which one do you want, A or B?", "Tests are green. Option A or B?"]), [])

    def test_carried_as_waiting_line(self):
        self.assertEqual(kinds(["Shall I merge?", "CI is green. Waiting for your decision on the merge."]), [])

    def test_carried_as_need_from_you(self):
        self.assertEqual(kinds(["Shall I merge?", "CI is green. Need from you: a go for the merge."]), [])

    def test_rhetorical_mid_question_ignored(self):
        self.assertEqual(kinds(["Why does it fail? Looking at the logs.", "Cause: a timeout. Fixed."]), [])

    def test_question_in_code_ignored(self):
        self.assertEqual(kinds(["The query `select * from t where a = ? -- you?` is checked.", "Done."]), [])

    def test_question_in_fenced_block_and_url_ignored(self):
        mid = "Output:\n```\nShould you retry?\n```\nSee https://example.com/a?b=you?"
        self.assertEqual(kinds([mid, "Done."]), [])

    def test_only_the_last_three_questions_are_reported(self):
        blocks = ["Do you want A?", "Do you want B?", "Do you want C?", "Do you want D?", "Done."]
        details = dict(g.check(blocks))["buried"]
        self.assertEqual(details, ["Do you want B?", "Do you want C?", "Do you want D?"])

    def test_single_block_never_buried(self):
        self.assertEqual(kinds(["Which one do you want?"]), [])

    def test_empty_turn(self):
        self.assertEqual(g.check([]), [])

    def test_version_dot_does_not_split_a_question(self):
        self.assertEqual(kinds(["Is v1.2 ok for you?", "Done."]), ["buried"])


class AskPhraseInCode(unittest.TestCase):
    def test_ask_phrase_in_a_code_span_does_not_carry_the_question(self):
        self.assertEqual(kinds(["Which one do you want?", "Added `waiting for your decision` to the fixture. Done."]),
                         ["buried"])

    def test_ask_phrase_in_a_fence_does_not_carry_the_question(self):
        self.assertEqual(kinds(["Which one do you want?", "Done.\n```\nwaiting for your decision\n```"]), ["buried"])


class Negated(unittest.TestCase):
    def test_nothing_needed_from_you_is_not_an_ask(self):
        self.assertEqual(kinds(["Which option do you want, A or B?", "Done. Nothing needed from you."]), ["buried"])

    def test_real_ask_phrase_still_carries(self):
        self.assertEqual(kinds(["Which option do you want, A or B?", "Done. Needs your decision on A or B."]), [])


class Markup(unittest.TestCase):
    def test_bold_permission_question_is_seen(self):
        self.assertEqual(kinds(["I recommend B.\n\n**Shall I proceed?**"]), ["self_ask"])

    def test_quoted_and_bracketed_question_is_seen(self):
        self.assertEqual(kinds(["I recommend B.\n\nIs that ok?\""]), ["self_ask"])
        self.assertEqual(kinds(["I recommend B.\n\n_(Shall I proceed?)_"]), ["self_ask"])

    def test_bold_question_in_final_carries_the_earlier_one(self):
        self.assertEqual(kinds(["Which one do you want?", "Status: done.\n\n**Which one do you want?**"]), [])

    def test_bold_question_mid_paragraph_is_seen(self):
        self.assertEqual(kinds(["**Which one do you want?** Both work.", "Done."]), ["buried"])
        self.assertEqual(kinds(["Which one do you want?", "Done. **Which one do you want?** Both work."]), [])

    def test_question_inside_closing_quotes_is_seen(self):
        self.assertEqual(kinds(["The open point is “which one do you want?” for now.", "Done."]), ["buried"])
        self.assertEqual(kinds(["The open point is «which one do you want?» for now.", "Done."]), ["buried"])
        self.assertEqual(kinds(["The open point («which one do you want?») stays.", "Done."]), ["buried"])

    def test_post_mortem_is_not_a_gate(self):
        self.assertEqual(kinds(["I recommend B, which avoids a post-mortem.\n\nShall I?"]), ["self_ask"])
        self.assertEqual(kinds(["I recommend B.\n\nShall I?"]), ["self_ask"])

    def test_recommendation_inside_code_is_not_a_recommendation(self):
        self.assertEqual(kinds(["Updated the fixture text `I recommend B`.\n\nShall I investigate?"]), [])


class SelfAsk(unittest.TestCase):
    def test_a_three_letter_question_is_a_permission_question(self):
        self.assertEqual(kinds(["I recommend B. OK?"]), ["self_ask"])

    def test_recommend_then_ask(self):
        final = "There are two ways.\n\nI recommend the second: the change is small. Shall I?"
        self.assertEqual(kinds([final]), ["self_ask"])

    def test_recommend_variants(self):
        for rec in ("I'd go with B.", "I suggest B.", "My recommendation: B."):
            self.assertEqual(kinds([f"{rec} Go ahead?"]), ["self_ask"], rec)

    def test_gate_topic_allowed(self):
        self.assertEqual(kinds(["I recommend rolling this out to production now, CI is green. Shall I?"]), [])

    def test_destructive_topic_is_a_gate(self):
        self.assertEqual(kinds(["I recommend deleting the stale branches. Shall I?"]), [])
        self.assertEqual(kinds(["I recommend we drop the old table. Go ahead?"]), [])

    def test_new_ticket_is_a_gate(self):
        self.assertEqual(kinds(["I recommend opening a new ticket for this. Shall I?"]), [])

    def test_word_that_only_contains_a_gate_stem_is_not_a_gate(self):
        self.assertEqual(kinds(["I recommend replacing the dropdown with a select. Shall I?"]), ["self_ask"])
        self.assertEqual(kinds(["I recommend the postgres route. Shall I?"]), ["self_ask"])

    def test_gate_word_in_the_recommendation_paragraph_suppresses(self):
        final = "Two options.\n\nI recommend the second.\n\nIt needs a migration first. Shall I?"
        self.assertEqual(kinds([final]), [])

    def test_gate_word_elsewhere_does_not_hide_it(self):
        final = "Waiting for CI, then merging.\n\nTwo options.\n\nI recommend the second, it is simpler. Shall I?"
        self.assertEqual(kinds([final]), ["self_ask"])

    def test_gate_word_in_unrelated_earlier_paragraph_does_not_suppress(self):
        final = "Deleted the temp files, it was safe.\n\nTwo options.\n\nI recommend the second. Shall I?"
        self.assertEqual(kinds([final]), ["self_ask"])

    def test_recommendation_far_above_ignored(self):
        final = "I recommend the second.\n\nDetail one.\n\nDetail two.\n\nDetail three. Shall I?"
        self.assertEqual(kinds([final]), [])

    def test_open_question_without_recommendation(self):
        self.assertEqual(kinds(["Should we hide such videos in the portal or show them?"]), [])

    def test_long_question_is_not_a_permission_question(self):
        final = "I recommend B.\n\nShall I walk you through the whole design of the cache layer in detail, step by step?"
        self.assertEqual(kinds([final]), [])

    def test_recommendation_without_a_question(self):
        self.assertEqual(kinds(["I recommend B, and I did it."]), [])


class Lexicons(unittest.TestCase):
    def custom(self, data):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "lex.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        return lexicon.load(path)

    def test_custom_gate_list_changes_detection(self):
        text = ["I recommend the second option. Shall I?"]
        self.assertEqual(kinds(text), ["self_ask"])
        lex = self.custom({"gates": ["\\boption\\b"]})
        self.assertEqual(kinds(text, lex), [])

    def test_custom_language_lists(self):
        lex = self.custom({
            "letters": "[a-záéíóúñ]", "addressed": ["\\busted\\b", "\\bquiere\\b"],
            "ask_phrases": ["\\bespero su\\b"], "recommend": ["\\brecomiendo\\b"], "permission": ["lo hago"],
            "gates": ["\\bproduccion\\b"]})
        self.assertEqual(kinds(["Quiere A o B?", "Listo."], lex), ["buried"])
        self.assertEqual(kinds(["Quiere A o B?", "Listo. Espero su respuesta."], lex), [])
        self.assertEqual(kinds(["Recomiendo la segunda. Lo hago?"], lex), ["self_ask"])
        self.assertEqual(kinds(["Recomiendo subir a produccion. Lo hago?"], lex), [])
        self.assertEqual(kinds(["I recommend B. Shall I?"], lex), [])


class Hook(unittest.TestCase):
    def run_hook(self, payload, **env):
        full = dict(os.environ, **env)
        full.pop("AGENT_LEXICON", None)
        full.update(env)
        return subprocess.run([sys.executable, SCRIPT], input=json.dumps(payload), capture_output=True, text=True,
                              env=full)

    def transcript(self, texts, extra=()):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "s.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "user", "message": {"role": "user", "content": "build the report"}}) + "\n")
            for text in texts:
                fh.write(json.dumps({"type": "assistant", "message": {
                    "role": "assistant", "content": [{"type": "text", "text": text}]}}) + "\n")
                fh.write(json.dumps({"type": "user", "message": {"role": "user", "content": [
                    {"type": "tool_result", "content": "ok"}]}}) + "\n")
            for entry in extra:
                fh.write(json.dumps(entry) + "\n")
        return path

    def test_blocks_once_with_reason(self):
        path = self.transcript(["Which one do you want?", "Done."])
        proc = self.run_hook({"transcript_path": path, "stop_hook_active": False})
        self.assertEqual(proc.returncode, 0)
        out = json.loads(proc.stdout)
        self.assertEqual(out["decision"], "block")
        self.assertIn("Which one do you want?", out["reason"])

    def test_self_ask_reason_names_the_gate_exception(self):
        path = self.transcript(["I recommend B. Shall I?"])
        out = json.loads(self.run_hook({"transcript_path": path}).stdout)
        self.assertIn("merge, e2e, production write, outward send, deletion", out["reason"])
        self.assertIn("keep the ask", out["reason"])

    def test_no_loop_when_already_continuing(self):
        path = self.transcript(["Which one do you want?", "Done."])
        proc = self.run_hook({"transcript_path": path, "stop_hook_active": True})
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))

    def test_turn_starts_at_the_users_last_message(self):
        path = self.transcript(["Which one do you want?"], extra=[
            {"type": "user", "message": {"role": "user", "content": "take A"}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "Did A."}]}}])
        self.assertEqual(self.run_hook({"transcript_path": path}).stdout, "")

    def test_message_sent_mid_turn_starts_a_new_turn(self):
        path = self.transcript(["Which one do you want?"], extra=[
            {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "take A, do not wait"}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "Did A."}]}}])
        self.assertEqual(self.run_hook({"transcript_path": path}).stdout, "")

    def test_agent_lexicon_env_reaches_the_hook(self):
        path = self.transcript(["I recommend B. Shall I?"])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lex = os.path.join(tmp.name, "lex.json")
        with open(lex, "w", encoding="utf-8") as fh:
            json.dump({"recommend": ["\\bnever matches\\b"]}, fh)
        self.assertEqual(self.run_hook({"transcript_path": path}, AGENT_LEXICON=lex).stdout, "")
        self.assertEqual(json.loads(self.run_hook({"transcript_path": path}).stdout)["decision"], "block")

    def test_fail_open(self):
        proc = subprocess.run([sys.executable, SCRIPT], input="garbage", capture_output=True, text=True)
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))
        self.assertEqual(self.run_hook({"transcript_path": "/nonexistent/s.jsonl"}).stdout, "")
        self.assertEqual(self.run_hook({}).stdout, "")

    def test_bad_lexicon_fails_open_and_is_logged(self):
        path = self.transcript(["Which one do you want?", "Done."])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log = os.path.join(tmp.name, "logs", "guard.log")
        proc = self.run_hook({"transcript_path": path}, AGENT_LEXICON=os.path.join(tmp.name, "missing.json"),
                             FINAL_MESSAGE_GUARD_LOG=log)
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))
        with open(log, encoding="utf-8") as fh:
            self.assertIn("error", fh.read())

    def test_log_is_written_only_when_asked(self):
        path = self.transcript(["Done."])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log = os.path.join(tmp.name, "guard.log")
        self.run_hook({"transcript_path": path, "session_id": "abcdef123456"})
        self.assertFalse(os.path.exists(log))
        self.run_hook({"transcript_path": path, "session_id": "abcdef123456"}, FINAL_MESSAGE_GUARD_LOG=log)
        with open(log, encoding="utf-8") as fh:
            self.assertIn("session=abcdef12 issues=[]", fh.read())


if __name__ == "__main__":
    unittest.main()
