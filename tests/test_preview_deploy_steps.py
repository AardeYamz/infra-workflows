"""preview-deploy.yml: which build each open PR gets, and what happens when a preview comment cannot be posted."""
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest

from test_workflows import step

NEW, OLD, GONE = "a" * 40, "b" * 40, "c" * 40

# Answers `pr list`, the artifact listings (the newest page and the by-name lookups) and the comment calls.
FAKE_GH = r"""#!/usr/bin/env bash
echo "$*" >> "$RUNNER_TEMP/calls"
case "$*" in
  "pr list "*) printf '%s\n' "$FAKE_PRS" ;;
  "api repos/o/r/actions/artifacts?per_page=100 "*) printf '%s' "$FAKE_PAGE" ;;
  "api repos/o/r/actions/artifacts?name="*) name=${2#*name=}; name=${name%%&*}; name=${name#pr-}; grep " ${name%-*} ${name#*-} " <<< "$FAKE_NAMED" || true ;;
  "api repos/o/r/actions/workflows/"*) ;;
  "api repos/o/r/issues/2/comments"*) exit 1 ;;
  "api repos/o/r/issues/"*) ;;
  "pr comment "*) ;;
  *) echo "unexpected: gh $*" >&2; exit 99 ;;
esac
"""


def script(name):
    return textwrap.dedent(step("preview-deploy.yml", name).split("        run: |\n", 1)[1])


@unittest.skipUnless(shutil.which("bash"), "bash not installed")
class PreviewStepsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        with open(os.path.join(self.tmp, "gh"), "w", encoding="utf-8") as f:
            f.write(FAKE_GH)
        os.chmod(os.path.join(self.tmp, "gh"), 0o755)

    def run_step(self, name, **env):
        env = dict(os.environ, PATH=self.tmp + os.pathsep + os.environ["PATH"], RUNNER_TEMP=self.tmp, GH_REPO="o/r",
                   BUILD_WORKFLOW="build.yml", GITHUB_STEP_SUMMARY=os.path.join(self.tmp, "summary"), **env)
        return subprocess.run(["bash", "-eo", "pipefail", "-c", script(name)], env=env, capture_output=True, text=True)

    def read(self, name):
        with open(os.path.join(self.tmp, name), encoding="utf-8") as f:
            return f.read()

    def test_a_head_build_beats_an_earlier_one_and_one_lookup_is_made_per_pr(self):
        # PR 1 has a build for its head (found by name only) and an older one on the newest page; PR 3 only an older one.
        r = self.run_step("Pick a build for each open PR", FAKE_PRS=f"1 {NEW}\n3 {GONE}",
                          FAKE_PAGE=f"2026-01-02 1 {OLD} 11\n2026-01-01 3 {OLD} 33\n",
                          FAKE_NAMED=f"2026-01-03 1 {NEW} 12")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.read("staged.txt").splitlines(), [f"1 {NEW} 12", f"3 {OLD} 33"])
        calls = self.read("calls")
        self.assertEqual(calls.count("actions/artifacts"), 3)
        self.assertNotIn("--paginate repos/o/r/actions/artifacts", calls)

    def test_a_failed_comment_names_the_pr_and_the_others_are_still_posted(self):
        for name, text in (("live.txt", "1 abc\n2 def\n3 ghi\n"), ("skipped.txt", "")):
            with open(os.path.join(self.tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        r = self.run_step("Comment the preview links", URL="https://x/{n}", PROVIDER="")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Could not comment the preview link on: #2", self.read("summary"))
        self.assertIn("pr comment 3", self.read("calls"))

    def test_the_comment_says_deployed_except_on_pages(self):
        for name, text in (("live.txt", "1 abc\n"), ("skipped.txt", "")):
            with open(os.path.join(self.tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        for provider, says in (("cloudflare", "(deployed `abc`)"), ("pages", "(built `abc`, live in a few minutes)")):
            r = self.run_step("Comment the preview links", URL="https://x/{n}", PROVIDER=provider)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn(f"**Preview:** https://x/1 {says}", self.read("calls").splitlines()[-1])


if __name__ == "__main__":
    unittest.main()
