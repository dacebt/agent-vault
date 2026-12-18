"""Exercise competing publishers and attribution through the installed commands."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


BIN = Path(__file__).resolve().parents[1] / "bin"


class ContinuityTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name).resolve() / "nested"
        self.project.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.project.parent, *args], text=True)

    def write(self, session, body, capture="manual"):
        info = dict(session=session, agent="claude-code", provider="fixture",
                    model="sample", capture=capture)
        return subprocess.run(
            [sys.executable, "-B", BIN / "write-continuity.py", "journal", self.project,
             "--origin", json.dumps(info), "--at", "2026-12-17 13:30"],
            input=body, capture_output=True, text=True, timeout=15, check=True,
        )

    def test_parallel_append_and_late_capture_keep_distinct_developments(self):
        with ThreadPoolExecutor(2) as workers:
            list(workers.map(self.write, ["abcdefgh-one", "abcdefgh-two"],
                             ["Rejected polling.", "Reviewed events."]))
        self.write("abcdefgh-one", "Rejected polling.", "session_end")
        self.write("abcdefgh-one", "Decision open.", "session_end")
        text = self.git("show", "HEAD:nested/journal/2026-12-17.md")
        for phrase in ["Rejected polling.", "Reviewed events.", "Decision open."]:
            self.assertEqual(text.count(phrase), 1)
        self.assertEqual(text.count("abcdefgh-one"), 2)
        self.assertEqual(text.count("abcdefgh-two"), 1)
        self.assertEqual(self.git("status", "--porcelain"), "")
        preview = subprocess.check_output(
            ["bash", BIN / "vault-index.sh", self.project, "--preamble"], text=True)
        self.assertIn("Decision open.", preview)
        self.assertIn("session_end", preview)
        self.assertNotIn("Rejected polling.", preview)

    def test_existing_manual_edits_are_not_committed_by_a_different_session(self):
        self.write("first", "First.")
        path = self.project / "journal/2026-12-17.md"
        path.write_text(path.read_text() + "Separate edit.\n")
        before = path.read_bytes()
        with self.assertRaises(subprocess.CalledProcessError):
            self.write("second", "Second.")
        self.assertEqual(before, path.read_bytes())
        self.assertNotIn("Separate edit.", self.git("show", "HEAD:nested/journal/2026-12-17.md"))

    def test_commit_failure_preserves_record_and_reports_pending(self):
        hooks = self.project.parent / ".git/hooks"
        hooks.mkdir(exist_ok=True)
        self.git("config", "core.hooksPath", str(hooks))
        refusal = hooks / "pre-commit"
        refusal.write_text("#!/bin/sh\nexit 1\n")
        refusal.chmod(0o755)
        with self.assertRaises(subprocess.CalledProcessError) as failure:
            self.write("session-1", "Evidence.")
        self.assertIn("commit-pending", failure.exception.stderr)
        self.assertIn("Evidence.", (self.project / "journal/2026-12-17.md").read_text())


if __name__ == "__main__":
    unittest.main()
