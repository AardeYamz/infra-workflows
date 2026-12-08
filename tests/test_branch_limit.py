"""Runs the branch-limit action's script against a stand-in `gh`."""
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ACTION = Path(__file__).parent.parent / "branch-limit/action.yml"
SCRIPT = textwrap.dedent(ACTION.read_text().split("      run: |\n")[1])
GH = """#!/bin/bash
echo "$*" >> "$LOG"
case "$*" in
  *"/branches?"*) echo main; for i in $(seq 2 "$COUNT"); do echo "feature/$i"; done ;;
  *"/pulls/7 --jq"*) echo "${HEAD:-}" ;;
  *"/pulls?state=closed"*) printf '%s\\n' feature/2 feature/3 feature/2 main gone/branch ;;
  *"/comments --jq"*) echo "${SEEN:-}" ;;
  "api -X PATCH"*) exit "${PATCH_EXIT:-0}" ;;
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
                       DEFAULT_BRANCH="main", MAX="40", COMMENT="true", FAIL="true", GITHUB_REPOSITORY="o/r")
            env.update(extra)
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

    def test_comment_off_still_fails(self):
        code, log = self.run_script(43, COMMENT="false")
        self.assertEqual(code, 1)
        self.assertNotIn("-f body", log)

    def test_fail_off_comments_and_passes(self):
        code, log = self.run_script(43, FAIL="false")
        self.assertEqual(code, 0)
        self.assertIn("**3 over**", log)

    def test_patch_refused_posts_new(self):
        code, log = self.run_script(41, SEEN="99", PATCH_EXIT="1")
        self.assertIn("issues/7/comments -f body", log)

    def test_own_branch_not_counted(self):
        code, log = self.run_script(41, HEAD="feature/5")
        self.assertEqual(code, 0)
        code, log = self.run_script(42, HEAD="feature/5")
        self.assertEqual(code, 1)
        self.assertIn("41 branches, not counting this PR's branch, **1 over**", log)
        self.assertNotIn("feature/5", log.split("-f body")[-1])

    def test_fork_or_default_head_still_counted(self):
        for head in ("", "main"):
            code, log = self.run_script(41, HEAD=head)
            self.assertEqual(code, 1, head)
            self.assertNotIn("not counting", log)


if __name__ == "__main__":
    unittest.main()
