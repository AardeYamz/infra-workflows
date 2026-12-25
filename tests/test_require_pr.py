"""The `reviewed` step of ci.yml, run against a stub gh."""
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

CI = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "ci.yml"


def script():
    job = CI.read_text(encoding="utf-8").split("\n  reviewed:\n", 1)[1]
    block = job.split("        run: |\n", 1)[1]
    lines = []
    for line in block.split("\n"):
        if line and not line.startswith(" " * 10):
            break
        lines.append(line)
    return textwrap.dedent("\n".join(lines))


class RequirePr(unittest.TestCase):
    def run_with(self, merged, lag=0):
        with tempfile.TemporaryDirectory() as tmp:
            gh = Path(tmp) / "gh"
            # `compare` lists one commit; `commits/<sha>/pulls` says how many merged PRs it has
            # the first `lag` lookups find nothing, as just after a merge
            gh.write_text(f'#!/bin/sh\ncase "$*" in *compare*) echo abcdef1234; exit ;; esac\n'
                          f'echo >> "{Path(tmp).as_posix()}/calls"\n'
                          f'[ $(wc -l < "{Path(tmp).as_posix()}/calls") -gt {lag} ] && echo {merged} || echo 0\n')
            gh.chmod(0o755)
            sleep = Path(tmp) / "sleep"  # no real waiting
            sleep.write_text("#!/bin/sh\n")
            sleep.chmod(0o755)
            env = dict(os.environ, PATH=f"{tmp}{os.pathsep}{os.environ['PATH']}", GITHUB_REPOSITORY="o/r",
                       GITHUB_SHA="b", BEFORE="a", BRANCH="main")
            return subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script()], env=env, capture_output=True, text=True)

    def test_merged_pr_passes(self):
        self.assertEqual(self.run_with(1).returncode, 0)

    def test_late_link_to_the_pr_passes(self):
        self.assertEqual(self.run_with(1, lag=2).returncode, 0)

    def test_direct_push_fails(self):
        r = self.run_with(0)
        self.assertEqual(r.returncode, 1)
        self.assertIn("without a pull request: abcdef1", r.stdout)


if __name__ == "__main__":
    unittest.main()
