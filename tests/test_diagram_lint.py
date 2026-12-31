"""diagram-lint: the tool input picks the linter, and the mermaid-lint and d2-lint wrappers run the same script."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Stands in for each linter: prints which lint.mjs ran and where.
STUB = "console.log(`ran ${new URL(import.meta.url).pathname} in ${process.cwd()}`);\n"
NPM = '#!/bin/sh\necho "npm $*" >> "$NPM_LOG"\n'


def run_line(action):
    """The command of a composite action's `run:` step."""
    found = re.findall(r"^      run: (.+)$", (ROOT / action / "action.yml").read_text(), re.M)
    assert len(found) == 1, f"{action}: expected one run step, found {len(found)}"
    return found[0]


class DiagramLintTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # The action's repository as the runner downloads it, with the linters stubbed.
        self.repo = self.tmp / "actions"
        for name in ("diagram-lint", "mermaid-lint", "d2-lint"):
            shutil.copytree(ROOT / name, self.repo / name, ignore=shutil.ignore_patterns("node_modules", "test"))
        for name in ("mermaid-lint", "d2-lint"):
            (self.repo / name / "lint.mjs").write_text(STUB)
        self.workspace = self.tmp / "workspace"
        self.workspace.mkdir()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.bin / "npm").write_text(NPM)
        (self.bin / "npm").chmod(0o755)
        self.log = self.tmp / "npm.log"
        self.log.touch()

    def run_action(self, action, tool=None, deps=None):
        env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", NPM_LOG=str(self.log),
                   GITHUB_ACTION_PATH=str(self.repo / action), LINT_DEPS=str(deps or self.tmp / "no-deps"))
        if tool is not None:
            env["TOOL"] = tool
        return subprocess.run(["bash", "-e", "-c", run_line(action)], cwd=self.workspace, env=env,
                              capture_output=True, text=True)

    def assert_ran(self, result, linter):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"ran {self.repo / linter / 'lint.mjs'} in {self.workspace}", result.stdout)

    def test_the_tool_input_picks_the_linter(self):
        for tool in ("mermaid", "d2"):
            with self.subTest(tool=tool):
                self.assert_ran(self.run_action("diagram-lint", tool), f"{tool}-lint")
                self.assertIn(f"--prefix {self.repo / tool}-lint", self.log.read_text())

    def test_the_wrappers_run_their_own_linter(self):
        for tool in ("mermaid", "d2"):
            with self.subTest(tool=tool):
                self.assert_ran(self.run_action(f"{tool}-lint"), f"{tool}-lint")
                self.assertIn(f"--prefix {self.repo / tool}-lint", self.log.read_text())

    def test_any_other_tool_fails_before_installing(self):
        for tool in ("", "plantuml", "../mermaid", "mermaid "):
            with self.subTest(tool=tool):
                result = self.run_action("diagram-lint", tool)
                self.assertEqual(result.returncode, 1)
                self.assertIn("::error::The input tool must be mermaid or d2", result.stdout)
                self.assertEqual(self.log.read_text(), "")

    def test_uses_the_runner_images_dependencies_only_when_the_lockfile_matches(self):
        deps = self.tmp / "lint-deps"
        baked = deps / "d2-lint"
        (baked / "node_modules").mkdir(parents=True)
        for f in ("package.json", "package-lock.json"):
            shutil.copy(ROOT / "d2-lint" / f, baked / f)
        self.assert_ran(self.run_action("d2-lint", deps=deps), "d2-lint")
        self.assertEqual(os.readlink(self.repo / "d2-lint/node_modules"), str(baked / "node_modules"))
        self.assertEqual(self.log.read_text(), "")

        (self.repo / "d2-lint/node_modules").unlink()
        (baked / "package-lock.json").write_text("{}\n")
        self.assert_ran(self.run_action("d2-lint", deps=deps), "d2-lint")
        self.assertFalse((self.repo / "d2-lint/node_modules").exists())
        self.assertIn("npm ci --ignore-scripts", self.log.read_text())

    def test_the_wrappers_stay_thin(self):
        shared = (ROOT / "diagram-lint/action.yml").read_text()
        setup = re.search(r"uses: actions/setup-node@\S+", shared).group(0)
        for tool in ("mermaid", "d2"):
            with self.subTest(tool=tool):
                text = (ROOT / f"{tool}-lint/action.yml").read_text()
                self.assertNotIn("inputs:", text, "the wrappers keep their interface: no inputs")
                self.assertIn(setup, text, "same setup-node pin as diagram-lint")
                self.assertEqual(run_line(f"{tool}-lint"), f'bash "$GITHUB_ACTION_PATH/../diagram-lint/run.sh" {tool}')


if __name__ == "__main__":
    unittest.main()
