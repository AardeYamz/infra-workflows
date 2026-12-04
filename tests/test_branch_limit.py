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
  *"git/ref/heads/"*) echo abc123 ;;
  "issue create"*) exit "${ISSUE_EXIT:-0}" ;;
esac
"""


class BranchLimit(unittest.TestCase):
    def run_script(self, count, branch, **extra):
        with tempfile.TemporaryDirectory() as d:
            gh = Path(d, "gh")
            gh.write_text(GH)
            gh.chmod(0o755)
            log = Path(d, "log")
            env = dict(os.environ, PATH=f"{d}:{os.environ['PATH']}", LOG=str(log), COUNT=str(count), BRANCH=branch,
                       DEFAULT_BRANCH="main", MAX="40", GITHUB_REPOSITORY="o/r", **extra)
            code = subprocess.run(["bash", "-e", "-c", SCRIPT], env=env, capture_output=True).returncode
            return code, log.read_text()

    def test_at_limit_keeps_branch(self):
        code, log = self.run_script(40, "feature/40")
        self.assertEqual(code, 0)
        self.assertNotIn("DELETE", log)

    def test_over_limit_reminds_then_deletes(self):
        code, log = self.run_script(41, "feature/41")
        self.assertEqual(code, 1)
        self.assertLess(log.index("issue create"), log.index("-X DELETE repos/o/r/git/refs/heads/feature/41"))

    def test_default_branch_is_never_deleted(self):
        self.assertNotIn("DELETE", self.run_script(41, "main")[1])

    def test_no_reminder_no_delete(self):
        code, log = self.run_script(41, "feature/41", ISSUE_EXIT="1")
        self.assertNotEqual(code, 0)
        self.assertNotIn("DELETE", log)


if __name__ == "__main__":
    unittest.main()
