"""release.yml's "Pick the next version" step: it decides every consumer's version (patch, minor, major or no release).

The step's script is taken from the workflow file and run in a throwaway git repository with a stand-in `gh`.
"""
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest

from test_workflows import step

SCRIPT = textwrap.dedent(step("release.yml", "Pick the next version").split("        run: |\n", 1)[1])

# Answers the merged PR's labels, as the --jq filter would.
FAKE_GH = '#!/usr/bin/env bash\ncase "$*" in "api repos/o/r/commits/"*"/pulls "*) echo "$FAKE_LABELS" ;; *) exit 99 ;; esac\n'


@unittest.skipUnless(shutil.which("git") and shutil.which("bash"), "git or bash not installed")
class PickTheNextVersionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(tmp.name, "repo")
        self.bin = os.path.join(tmp.name, "bin")
        os.makedirs(self.repo)
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "gh"), "w", encoding="utf-8") as f:
            f.write(FAKE_GH)
        os.chmod(os.path.join(self.bin, "gh"), 0o755)
        self.env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
                        GIT_COMMITTER_EMAIL="t@example.com", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.git("init", "-q", "-b", "main")
        self.commit("first.txt")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, path):
        full = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "a", encoding="utf-8") as f:
            f.write("x\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", path)

    def pick(self, bump="", labels=""):
        out, summary = (os.path.join(self.bin, n) for n in ("output", "summary"))
        for p in (out, summary):
            open(p, "w").close()
        env = dict(self.env, PATH=self.bin + os.pathsep + os.environ["PATH"], INPUT_BUMP=bump, FAKE_LABELS=labels,
                   GH_REPO="o/r", SHA=self.git("rev-parse", "HEAD"), GITHUB_OUTPUT=out, GITHUB_STEP_SUMMARY=summary)
        r = subprocess.run(["bash", "-e", "-c", SCRIPT], cwd=self.repo, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(out, encoding="utf-8") as f:
            return dict(line.split("=", 1) for line in f.read().split())

    def released(self, tag):
        """Tags the current commit and adds one more, the one being released."""
        self.git("tag", tag)
        self.commit("next.txt")

    def test_a_plain_merge_is_a_patch(self):
        self.released("v1.2.3")
        self.assertEqual(self.pick(), {"tag": "v1.2.4", "major": "v1"})

    def test_the_highest_version_wins_not_the_latest_string(self):
        self.git("tag", "v1.9.9")
        self.released("v1.10.0")
        self.assertEqual(self.pick()["tag"], "v1.10.1")

    def test_no_tags_starts_at_v0_0_1(self):
        self.commit("next.txt")
        self.assertEqual(self.pick(), {"tag": "v0.0.1", "major": "v0"})

    def test_labels_pick_minor_major_or_nothing(self):
        self.released("v1.2.3")
        self.assertEqual(self.pick(labels="bug,release:minor")["tag"], "v1.3.0")
        self.assertEqual(self.pick(labels="release:major"), {"tag": "v2.0.0", "major": "v2"})
        self.assertEqual(self.pick(labels="release:skip,release:major"), {})

    def test_the_dispatch_input_beats_the_labels(self):
        self.released("v1.2.3")
        self.assertEqual(self.pick(bump="major", labels="release:skip")["tag"], "v2.0.0")

    def test_adding_a_workflow_file_is_a_minor(self):
        self.git("tag", "v1.2.3")
        self.commit(".github/workflows/new.yml")
        self.assertEqual(self.pick()["tag"], "v1.3.0")

    def test_changing_a_workflow_file_is_a_patch(self):
        self.commit(".github/workflows/old.yml")
        self.released("v1.2.3")
        self.commit(".github/workflows/old.yml")
        self.assertEqual(self.pick()["tag"], "v1.2.4")

    def test_an_already_released_commit_is_left_alone(self):
        self.git("tag", "v1.2.3")
        self.assertEqual(self.pick(labels="release:major"), {})


if __name__ == "__main__":
    unittest.main()
