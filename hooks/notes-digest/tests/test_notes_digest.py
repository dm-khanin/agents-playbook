"""Tests for the notes digest, run as the SessionStart hook would run it."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "notes_digest.py"
LONG = "word " * 800  # 4000 characters


def add_notes(base: Path, rel: str, notes: list, layout: str = ".agents", create_files: bool = True) -> None:
    """notes: (date, slug, summary) in INDEX order, newest first like the save-notes skill writes it."""
    repo = base / rel if rel else base
    notes_dir = repo / layout / "notes"
    notes_dir.mkdir(parents=True, exist_ok=True)
    lines = ["# Session Notes", ""]
    for date, slug, summary in notes:
        lines.append(f"- {date} [feat] [{slug}]({date}-{slug}.md) — {summary}")
        if create_files:
            (notes_dir / f"{date}-{slug}.md").write_text("body", encoding="utf-8")
    (notes_dir / "INDEX.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


class NotesDigestTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve() / "workspace"
        self.root.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_hook(self, payload=None, raw=None, **env) -> subprocess.CompletedProcess:
        full_env = {"PATH": os.environ["PATH"], "HOME": str(self.root.parent)}
        full_env.update(env)
        stdin = raw if raw is not None else json.dumps(payload if payload is not None else {"cwd": str(self.root)})
        result = subprocess.run([sys.executable, str(SCRIPT)], input=stdin, capture_output=True, text=True,
                                env=full_env, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def digest(self, payload=None, **env) -> list:
        result = self.run_hook(payload, **env)
        if not result.stdout.strip():
            return []
        out = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "SessionStart")
        return out["additionalContext"].splitlines()

    def test_merges_repos_by_date_not_by_file_order(self) -> None:
        add_notes(self.root, "", [("2026-03-09", "root-note", "root")])
        add_notes(self.root, "acme-api", [("2026-03-12", "a-new", "A new"), ("2026-03-05", "a-old", "A old")])
        add_notes(self.root, "billing-worker", [("2026-03-11", "b-mid", "B mid"), ("2026-03-02", "b-old", "B old")])
        lines = self.digest()
        self.assertIn("Open a note only when its topic matches the task", lines[0])
        dates = [line.split()[1] for line in lines[1:]]
        self.assertEqual(dates, ["2026-03-12", "2026-03-11", "2026-03-09", "2026-03-05", "2026-03-02"])
        self.assertIn("acme-api", lines[1])
        self.assertIn("billing-worker", lines[2])
        self.assertIn("(root)", lines[3])

    def test_line_shows_repo_type_and_root_relative_path(self) -> None:
        add_notes(self.root, "services/billing-worker", [("2026-03-12", "retry", "Retry budget")])
        lines = self.digest()
        self.assertEqual(len(lines), 2)
        self.assertEqual(
            lines[1],
            "- 2026-03-12 services/billing-worker [feat] "
            "`services/billing-worker/.agents/notes/2026-03-12-retry.md` — Retry budget",
        )
        self.assertTrue((self.root / "services/billing-worker/.agents/notes/2026-03-12-retry.md").is_file())

    def test_same_day_keeps_each_index_order(self) -> None:
        add_notes(self.root, "acme-api", [("2026-03-12", "second", "s"), ("2026-03-12", "first", "f")])
        lines = self.digest()
        self.assertIn("-second.md", lines[1])
        self.assertIn("-first.md", lines[2])

    def test_reads_both_agents_and_claude_layouts(self) -> None:
        add_notes(self.root, "acme-api", [("2026-03-12", "agents-note", "x")], layout=".agents")
        add_notes(self.root, "billing-worker", [("2026-03-11", "claude-note", "y")], layout=".claude")
        add_notes(self.root, "both", [("2026-03-10", "dual-a", "z")], layout=".agents")
        add_notes(self.root, "both", [("2026-03-09", "dual-c", "w")], layout=".claude")
        text = "\n".join(self.digest())
        for slug in ("agents-note", "claude-note", "dual-a", "dual-c"):
            self.assertIn(slug, text)

    def test_long_summary_is_cut_and_path_is_kept(self) -> None:
        add_notes(self.root, "acme-api", [("2026-03-12", "long", LONG)])
        line = self.digest()[1]
        self.assertIn("`acme-api/.agents/notes/2026-03-12-long.md`", line)
        self.assertTrue(line.endswith("…"))
        self.assertLess(len(line), 300)

    def test_summary_limit_is_configurable(self) -> None:
        add_notes(self.root, "acme-api", [("2026-03-12", "n", "abcdefghijklmnopqrstuvwxyz")])
        line = self.digest(NOTES_DIGEST_SUMMARY_CHARS="10")[1]
        self.assertTrue(line.endswith("— abcdefghi…"), line)

    def test_summary_limit_of_one_is_only_the_ellipsis(self) -> None:
        add_notes(self.root, "acme-api", [("2026-03-12", "n", "abc")])
        line = self.digest(NOTES_DIGEST_SUMMARY_CHARS="1")[1]
        self.assertTrue(line.endswith("` — …"), line)

    def test_missing_note_file_is_skipped(self) -> None:
        add_notes(self.root, "acme-api", [("2026-03-12", "ghost", "no file")], create_files=False)
        add_notes(self.root, "billing-worker", [("2026-03-11", "real", "has file")])
        lines = self.digest()
        self.assertEqual(len(lines), 2)
        self.assertIn("real", lines[1])

    def test_cap_defaults_to_fifteen_and_is_configurable(self) -> None:
        notes = [(f"2026-03-{day:02d}", f"n{day}", "s") for day in range(28, 8, -1)]  # 20 entries
        add_notes(self.root, "acme-api", notes)
        lines = self.digest()
        self.assertEqual(len(lines) - 1, 15)
        self.assertIn("2026-03-28", lines[1])
        self.assertNotIn("2026-03-13", "\n".join(lines))
        self.assertEqual(len(self.digest(NOTES_DIGEST_MAX="3")) - 1, 3)

    def test_worktree_indexes_are_ignored(self) -> None:
        add_notes(self.root, "acme-api", [("2026-03-01", "real", "real")])
        add_notes(self.root, ".claude/worktrees/feature-x", [("2026-03-20", "dup-claude", "dup")])
        add_notes(self.root, "worktrees/feature-y", [("2026-03-21", "dup-plain", "dup")])
        add_notes(self.root, "node_modules/pkg", [("2026-03-22", "dup-modules", "dup")])
        add_notes(self.root, ".git/modules", [("2026-03-23", "dup-git", "dup")])
        text = "\n".join(self.digest())
        self.assertIn("real", text)
        self.assertNotIn("dup", text)

    def test_deeper_than_two_levels_is_not_scanned(self) -> None:
        add_notes(self.root, "a/b/c", [("2026-03-20", "too-deep", "x")])
        self.assertEqual(self.digest(), [])

    def test_root_from_env_wins_over_payload_cwd(self) -> None:
        other = self.root.parent / "other"
        other.mkdir()
        add_notes(other, "acme-api", [("2026-03-12", "from-env", "e")])
        add_notes(self.root, "acme-api", [("2026-03-11", "from-cwd", "c")])
        text = "\n".join(self.digest(NOTES_DIGEST_ROOT=str(other)))
        self.assertIn("from-env", text)
        self.assertNotIn("from-cwd", text)

    def test_lead_in_names_the_scan_root(self) -> None:
        other = self.root.parent / "other"
        other.mkdir()
        add_notes(other, "acme-api", [("2026-03-12", "n", "s")])
        lead = self.digest(NOTES_DIGEST_ROOT=str(other))[0]
        self.assertIn("relative to `{}`".format(os.path.abspath(str(other))), lead)

    def test_root_from_payload_cwd(self) -> None:
        add_notes(self.root, "acme-api", [("2026-03-11", "from-cwd", "c")])
        self.assertIn("from-cwd", "\n".join(self.digest({"cwd": str(self.root), "source": "compact"})))

    def test_no_entries_means_no_output(self) -> None:
        self.assertEqual(self.run_hook().stdout, "")
        add_notes(self.root, "acme-api", [])
        self.assertEqual(self.run_hook().stdout, "")

    def test_no_root_means_no_output(self) -> None:
        self.assertEqual(self.run_hook({"source": "startup"}).stdout, "")
        self.assertEqual(self.run_hook({"cwd": str(self.root / "missing")}).stdout, "")

    def test_fails_open_on_garbage_input(self) -> None:
        add_notes(self.root, "acme-api", [("2026-03-12", "n", "s")])
        for raw in ("not json", "", "[1, 2]", '{"cwd": 5}', "\xff\xfe"):
            result = self.run_hook(raw=raw)
            self.assertEqual(result.stdout, "", raw)
        # Garbage on stdin still works when the root comes from the environment.
        out = self.run_hook(raw="not json", NOTES_DIGEST_ROOT=str(self.root)).stdout
        self.assertIn("additionalContext", out)

    def test_invalid_numeric_env_falls_back_to_defaults(self) -> None:
        add_notes(self.root, "acme-api", [("2026-03-12", "n", "s")])
        lines = self.digest(NOTES_DIGEST_MAX="many", NOTES_DIGEST_SUMMARY_CHARS="-4")
        self.assertEqual(len(lines), 2)

    def test_log_is_opt_in_and_counts_only(self) -> None:
        add_notes(self.root, "acme-api", [("2026-03-12", "secret-topic", "private summary")])
        log = self.root.parent / "digest.log"
        self.digest()
        self.assertFalse(log.exists())
        self.digest({"cwd": str(self.root), "source": "resume"}, NOTES_DIGEST_LOG=str(log))
        content = log.read_text(encoding="utf-8")
        self.assertIn("source=resume indexes=1 entries=1 injected=1", content)
        self.assertNotIn("secret-topic", content)
        self.assertNotIn("private summary", content)


if __name__ == "__main__":
    unittest.main()
