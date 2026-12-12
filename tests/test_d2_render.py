"""Runs d2-render/render.sh against throwaway git repos, with a stand-in `gh` for the PR list. Needs d2 on PATH (CI installs it)."""
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..").replace("\\", "/")
SCRIPT = ROOT + "/d2-render/render.sh"


@unittest.skipUnless(shutil.which("d2") and shutil.which("bash") and os.name != "nt", "needs d2 and bash")
class RenderTest(unittest.TestCase):
    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.work, check=True, capture_output=True, text=True).stdout.strip()

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.origin, self.work, self.bin = (os.path.join(self.tmp, n) for n in ("origin.git", "work", "bin"))
        self.git("init", "-q", "--bare", "-b", "main", self.origin, cwd=self.tmp)
        self.git("clone", "-q", self.origin, self.work, cwd=self.tmp)
        self.git("config", "user.email", "a@b")
        self.git("config", "user.name", "a")
        self.write("x.d2", "a -> b\n")
        self.write("_inc.d2", "c: 1\n")
        subprocess.run(["d2", "x.d2", "x.svg"], cwd=self.work, check=True, capture_output=True)
        self.git("add", ".")
        self.git("commit", "-qm", "init")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-qb", "feat")

    def write(self, name, text):
        with open(os.path.join(self.work, name), "w") as f:
            f.write(text)

    def render(self):
        sha = self.git("rev-parse", "HEAD")
        self.git("push", "-q", "origin", "feat")
        self.git("checkout", "-q", "main")
        os.makedirs(self.bin, exist_ok=True)
        gh = os.path.join(self.bin, "gh")
        with open(gh, "w") as f:
            f.write(f"#!/bin/sh\nprintf '42\\tfeat\\t{sha}\\n'\n")
        os.chmod(gh, 0o755)
        env = {**os.environ, "PATH": self.bin + os.pathsep + os.environ["PATH"], "GH_REPO": "o/r", "BASE": "main"}
        out = subprocess.run(["bash", SCRIPT], cwd=self.work, env=env, check=True, capture_output=True, text=True).stdout
        self.git("fetch", "-q", "origin")
        return out

    def test_changed_diagram_is_rendered_and_pushed(self):
        self.write("x.d2", "a -> b -> c\n")
        self.write("_inc.d2", "c: 2\n")
        self.git("commit", "-qam", "change")
        self.assertIn("re-rendered", self.render())
        self.assertEqual(self.git("log", "-1", "--format=%s", "origin/feat"), "docs: re-render diagrams")
        self.assertEqual(self.git("diff", "--name-only", "origin/feat~1", "origin/feat").split(), ["x.svg"])

    def test_layout_and_pad_override(self):
        self.write("x.d2", "a -> b -> c\n")
        self.git("commit", "-qam", "change")
        os.environ["D2_PAD"] = "7"
        self.addCleanup(os.environ.pop, "D2_PAD", None)
        self.render()
        self.git("checkout", "-q", "origin/feat")
        svg = open(os.path.join(self.work, "x.svg")).read()
        self.assertIn('viewBox="-8 -8', svg)

    def test_current_picture_is_left_alone(self):
        self.write("x.d2", "a -> b\n")
        self.git("commit", "-qam", "same", "--allow-empty")
        self.assertIn("current", self.render())
        self.assertEqual(self.git("log", "-1", "--format=%s", "origin/feat"), "same")


if __name__ == "__main__":
    unittest.main()
