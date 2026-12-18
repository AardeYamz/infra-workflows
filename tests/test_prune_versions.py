"""prune-versions' "Decide what goes" step (both variants): which version folders are dropped."""
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest

from test_workflows import step

WORKFLOWS = ("prune-versions.yml", "prune-versions-broker.yml")


@unittest.skipUnless(all(shutil.which(t) for t in ("bash", "jq", "git")), "bash, jq or git not installed")
class DecideWhatGoesTest(unittest.TestCase):
    def test_the_newest_folders_are_kept_and_the_rest_dropped(self):
        for workflow in WORKFLOWS:
            script = textwrap.dedent(step(workflow, "Decide what goes").split("        run: |\n", 1)[1])
            with self.subTest(workflow=workflow), tempfile.TemporaryDirectory() as tmp:
                for name in ("versions/v1", "versions/v2", "versions/v3", "versions/notes"):
                    os.makedirs(os.path.join(tmp, name))
                env = dict(os.environ, KEEP="2", DIR="versions", INDEX="", TAGS="false", PATTERN="^v[0-9]+$",
                           CONSUMERS="[]", OWNER="o", TOKEN="", GITHUB_OUTPUT=os.path.join(tmp, "out"),
                           GITHUB_STEP_SUMMARY=os.path.join(tmp, "summary"), RUNNER_TEMP=tmp)
                r = subprocess.run(["bash", "-c", script], cwd=tmp, env=env, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                with open(os.path.join(tmp, "drop.txt"), encoding="utf-8") as f:
                    self.assertEqual(f.read().split(), ["v1"])


if __name__ == "__main__":
    unittest.main()
