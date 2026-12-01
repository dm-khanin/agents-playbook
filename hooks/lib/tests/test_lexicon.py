"""Tests for hooks/lib/lexicon.py."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import lexicon  # noqa: E402


class Default(unittest.TestCase):
    def setUp(self):
        saved = os.environ.pop(lexicon.ENV_VAR, None)
        if saved is not None:
            self.addCleanup(os.environ.__setitem__, lexicon.ENV_VAR, saved)
        self.lex = lexicon.load()

    def test_default_file_has_every_key(self):
        with open(lexicon.DEFAULT_PATH, encoding="utf-8") as fh:
            self.assertEqual(sorted(json.load(fh)), sorted(lexicon.KEYS))

    def test_default_file_is_ascii(self):
        with open(lexicon.DEFAULT_PATH, "rb") as fh:
            fh.read().decode("ascii")

    def test_gate_words_need_word_boundaries(self):
        self.assertTrue(self.lex.gates.search("drop the table"))
        self.assertTrue(self.lex.gates.search("then DROP it"))
        self.assertFalse(self.lex.gates.search("replace the dropdown"))
        self.assertFalse(self.lex.gates.search("a postgres query"))
        self.assertFalse(self.lex.gates.search("an unproductive day"))
        self.assertTrue(self.lex.gates.search("merging now"))
        self.assertTrue(self.lex.gates.search("push to production"))

    def test_creation_of_a_ticket_is_a_gate_but_fixing_an_issue_is_not(self):
        self.assertTrue(self.lex.gates.search("open a new ticket for it"))
        self.assertTrue(self.lex.gates.search("create the story"))
        self.assertFalse(self.lex.gates.search("fix the issue in the parser"))

    def test_force_push_spellings(self):
        for text in ("force-push", "force push", "forcepush"):
            self.assertTrue(self.lex.gates.search(text), text)

    def test_approval_is_anchored_with_a_boundary(self):
        for text in ("yes", "Go", "ok, do it", "OK", "ship it", "lgtm", "sounds good", "go ahead"):
            self.assertTrue(self.lex.approval.match(text), text)
        for text in ("good idea", "goal reached", "okapi", "so yes"):
            self.assertIsNone(self.lex.approval.match(text), text)

    def test_permission_questions(self):
        for text in ("Shall I?", "Should I go with B?", "Go ahead?", "Is that ok?", "Proceed?", "Do it?"):
            self.assertTrue(self.lex.permission.search(text), text)
        self.assertIsNone(self.lex.permission.search("Why does it fail?"))
        self.assertIsNone(self.lex.permission.search("Shall I explain the whole design of the cache in detail?"))

    def test_complaints(self):
        for text in ("too long", "tl;dr please", "TLDR", "wall of text", "I'm lost", "lost track", "I don't understand",
                     "this is confusing", "what do you need from me", "where are we", "make it shorter"):
            self.assertTrue(self.lex.complaints.search(text), text)
        self.assertIsNone(self.lex.complaints.search("looks good, thanks"))


class Custom(unittest.TestCase):
    def write(self, tmp, data):
        path = os.path.join(tmp, "lex.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        return path

    def test_env_var_overrides_listed_keys_and_keeps_the_rest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, {"gates": ["\\bfrobnicate\\b"], "letters": "[a-zé]"})
            old = os.environ.get(lexicon.ENV_VAR)
            os.environ[lexicon.ENV_VAR] = path
            try:
                lex = lexicon.load()
            finally:
                if old is None:
                    del os.environ[lexicon.ENV_VAR]
                else:
                    os.environ[lexicon.ENV_VAR] = old
        self.assertTrue(lex.gates.search("frobnicate the widget"))
        self.assertFalse(lex.gates.search("deploy it"))
        self.assertTrue(lex.letters.search("é"))
        self.assertTrue(lex.complaints.search("too long"))

    def test_explicit_path_wins_over_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, {"approvals": ["affirmative"]})
            lex = lexicon.load(path)
        self.assertTrue(lex.approval.match("affirmative"))
        self.assertIsNone(lex.approval.match("yes"))

    def test_unknown_key_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "unknown lexicon keys: gate"):
                lexicon.load(self.write(tmp, {"gate": ["x"]}))

    def test_bad_pattern_and_bad_shapes_are_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "does not compile"):
                lexicon.load(self.write(tmp, {"gates": ["("]}))
            with self.assertRaises(ValueError):
                lexicon.load(self.write(tmp, {"gates": []}))
            with self.assertRaises(ValueError):
                lexicon.load(self.write(tmp, ["not", "an", "object"]))

    def test_missing_file_is_an_error(self):
        with self.assertRaises(OSError):
            lexicon.load("/nonexistent/lexicon.json")


if __name__ == "__main__":
    unittest.main()
