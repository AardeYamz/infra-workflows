"""Runs branch-limit.yml's script against a stand-in `gh`."""
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).parent.parent / ".github/workflows/branch-limit.yml"
SCRIPT = textwrap.dedent(WORKFLOW.read_text().split("        run: |\n")[1])
GH = """#!/bin/bash
echo "$*" >> "$LOG"
case "$*" in
  *"/branches?"*) echo main; for i in $(seq 2 "$COUNT"); do echo "feature/$i"; done ;;
  *"/pulls?state=closed"*) printf '%s\\n' feature/2 feature/3 feature/2 main gone/branch ;;
  *"/comments --jq"*) echo "${SEEN:-}" ;;
esac
"""


class BranchLimit(unittest.TestCase):
    def run_script(self, count, **extra):
        with tempfile.TemporaryDirectory() as d:
            gh = Path(d, "gh")
            gh.write_text(GH)
            gh.chmod(0o755)
            log = Path(d, "log")
            log.touch()
            env = dict(os.environ, PATH=f"{d}:{os.environ['PATH']}", LOG=str(log), COUNT=str(count), PR_NUMBER="7",
                       DEFAULT_BRANCH="main", MAX="40", GITHUB_REPOSITORY="o/r", **extra)
            r = subprocess.run(["bash", "-e", "-c", SCRIPT], env=env, capture_output=True, text=True)
            return r.returncode, log.read_text()

    def test_at_limit_passes_quietly(self):
        code, log = self.run_script(40)
        self.assertEqual(code, 0)
        self.assertNotIn("-f body", log)

    def test_over_limit_fails_and_comments(self):
        code, log = self.run_script(43)
        self.assertEqual(code, 1)
        self.assertIn("**3 over** the limit of 40", log)
        self.assertIn("git push origin --delete feature/2 feature/3 ", log)
        self.assertNotIn("`main`", log)
        self.assertNotIn("gone/branch", log)
        self.assertNotIn("DELETE", log)

    def test_updates_existing_comment(self):
        code, log = self.run_script(41, SEEN="99")
        self.assertEqual(code, 1)
        self.assertIn("-X PATCH repos/o/r/issues/comments/99", log)

    def test_back_under_limit_updates_comment(self):
        code, log = self.run_script(39, SEEN="99")
        self.assertEqual(code, 0)
        self.assertIn("39 of 40 branches", log)


if __name__ == "__main__":
    unittest.main()
