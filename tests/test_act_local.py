"""scripts/act/act_local.py: what it rewrites for act, and the copies it makes. A stand-in `act` records how it is called."""
import importlib.util
import os
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("act_local", REPO / "scripts" / "act" / "act_local.py")
act_local = importlib.util.module_from_spec(spec)
spec.loader.exec_module(act_local)


def git(cwd, *args):
    r = subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
                       capture_output=True, text=True, check=True)
    return r.stdout.strip()


def write(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(text.encode("utf-8"))


def make_repo(root, name, files):
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "remote", "add", "origin", f"https://github.com/{name}.git")
    write(root, files)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "x")
    return git(root, "rev-parse", "HEAD")


class RewriteTest(unittest.TestCase):
    def test_self_references(self):
        text = "      - uses: $/lint # note\n        uses: $/a/b\n    uses: \"$/.github/workflows/x.yml\"\n"
        self.assertEqual(act_local.rewrite(text, "o/r", "abc"),
                         "      - uses: o/r/lint@abc # note\n        uses: o/r/a/b@abc\n    uses: \"o/r/.github/workflows/x.yml@abc\"\n")

    def test_leaves_the_rest_alone(self):
        text = "# uses: $/lint\n      - uses: ./lint\n      - uses: a/b@v1\n        run: echo $/x\n"
        self.assertEqual(act_local.rewrite(text, "o/r", "abc"), text)

    def test_queue_goes_and_the_group_stays(self):
        text = "concurrency:\n  group: x\n  queue: max # wait\n  cancel-in-progress: false\n"
        self.assertEqual(act_local.rewrite(text, "o/r", "abc"), "concurrency:\n  group: x\n  cancel-in-progress: false\n")

    def test_npm_prefix_is_resolved(self):
        self.assertEqual(act_local.rewrite('npm ci --prefix "$GITHUB_ACTION_PATH"\n', "o/r", "abc"),
                         'npm ci --prefix "$(realpath "$GITHUB_ACTION_PATH")"\n')

    def test_no_syntax_act_rejects_is_left_in_this_repo(self):
        for p in act_local.yaml_files(REPO):
            text = act_local.rewrite(p.read_text(encoding="utf-8"), act_local.SHARED, "abc")
            for line in text.splitlines():
                if not line.lstrip().startswith("#"):
                    self.assertNotRegex(line, r"uses:\s*[\"']?\$/|^\s+queue:\s*max", str(p))


class PrepareTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.sha = make_repo(self.tmp / "shared", act_local.SHARED, {
            ".github/workflows/ci.yml": "jobs:\n  a:\n    steps:\n      - uses: $/lint\n  b:\n    uses: ./.github/workflows/b.yml\n", "lint/action.yml": "runs:\n  using: composite\n"})
        self.caller = f"jobs:\n  ci:\n    uses: {act_local.SHARED}/.github/workflows/ci.yml@{self.sha} # v1\n"
        make_repo(self.tmp / "main", "me/site", {".github/workflows/ci.yml": self.caller, "a.txt": "one\n", ".gitignore": "secret\n",
                                                 ".gitattributes": "* text=auto\n"})
        self.root = self.tmp / "tree"  # a worktree, whose .git is a file
        git(self.tmp / "main", "worktree", "add", "-q", "-b", "fix", str(self.root))
        patch = unittest.mock.patch.object(act_local, "SHARED_CLONE", self.tmp / "shared")
        patch.start()
        self.addCleanup(patch.stop)

    def prepare(self):
        out = self.tmp / "out"
        out.mkdir()
        return act_local.prepare(self.root, out)

    def test_worktree_becomes_a_clone_with_its_changes(self):
        write(self.root, {"a.txt": "two\r\n", "new/b.txt": "b\r\n", "secret": "s\n"})
        work, _, _ = self.prepare()
        self.assertTrue((work / ".git").is_dir())
        self.assertEqual(git(work, "branch", "--show-current"), "fix")
        self.assertEqual(git(work, "remote", "get-url", "origin"), "https://github.com/me/site.git")
        self.assertEqual((work / "a.txt").read_bytes(), b"two\n")
        self.assertEqual((work / "new/b.txt").read_bytes(), b"b\n")
        self.assertFalse((work / "secret").exists())  # ignored files stay behind
        self.assertEqual(git(self.root, "diff", "--cached", "--name-only"), "")  # nothing got staged in the real index

    def test_line_endings_are_lf(self):
        git(self.root, "config", "core.eol", "crlf")
        git(self.tmp / "shared", "config", "core.autocrlf", "true")
        work, _, local = self.prepare()
        self.assertNotIn(b"\r", (work / ".github/workflows/ci.yml").read_bytes())
        self.assertNotIn(b"\r", (Path(local[1].split("=", 1)[1]) / "lint/action.yml").read_bytes())

    def test_pinned_shared_workflows_are_exported_and_rewritten(self):
        _, _, local = self.prepare()
        name, folder = local[1].split("=", 1)
        self.assertEqual(name, f"{act_local.SHARED}@{self.sha}")
        text = (Path(folder) / ".github/workflows/ci.yml").read_text()
        self.assertIn(f"uses: {act_local.SHARED}/lint@{self.sha}\n", text)
        self.assertIn(f"uses: {act_local.SHARED}/.github/workflows/b.yml@{self.sha}\n", text)

    def test_only_the_copy_act_reads_is_rewritten(self):
        flow = "concurrency:\n  group: x\n  queue: max\njobs:\n  a:\n    uses: ./.github/workflows/b.yml\n"
        write(self.root, {".github/workflows/own.yml": flow})
        work, own, local = self.prepare()
        head = git(self.root, "rev-parse", "HEAD")
        self.assertEqual((work / ".github/workflows/own.yml").read_text(), flow)
        self.assertEqual((self.root / ".github/workflows/own.yml").read_text(), flow)
        text = (own / ".github/workflows/own.yml").read_text()
        self.assertNotIn("queue", text)
        self.assertIn(f"uses: me/site/.github/workflows/b.yml@{head}\n", text)
        self.assertEqual(local[0], f"me/site@{head}={own.as_posix()}")

    def run_main(self, *argv, env=None):
        real, calls = subprocess.run, []

        def run(cmd, **kw):
            if "build" in cmd:
                return subprocess.CompletedProcess(cmd, 0)
            if cmd[0] == "ACT":
                calls.append((cmd, kw))
                return subprocess.CompletedProcess(cmd, 3)
            if cmd[0] == "gh":
                return subprocess.CompletedProcess(cmd, 0, stdout="tok\n")
            return real(cmd, **kw)

        with unittest.mock.patch.object(act_local.shutil, "which", return_value="ACT"), \
                unittest.mock.patch.object(act_local.subprocess, "run", run), \
                unittest.mock.patch.object(act_local.Path, "cwd", return_value=self.root), \
                unittest.mock.patch.dict(os.environ, env or {}):
            os.environ.pop("GITHUB_TOKEN", None)
            self.assertEqual(act_local.main(list(argv)), 3)  # act's own exit code
        return calls[0]

    def test_arguments_go_to_act(self):
        cmd, kw = self.run_main("pull_request", "-j", "ci", "-W", ".github/workflows/ci.yml", "-n")
        self.assertEqual(cmd[:5], ["ACT", "pull_request", "-j", "ci", "-n"])
        self.assertEqual(Path(cmd[cmd.index("-W") + 1]).parts[-4:], ("own", ".github", "workflows", "ci.yml"))
        self.assertNotIn("GITHUB_TOKEN", cmd)
        self.assertNotIn("GITHUB_TOKEN", kw["env"])
        self.assertNotIn("-P", cmd)

    def test_token_only_when_asked_and_never_on_the_command_line(self):
        cmd, kw = self.run_main("--token", "push")
        self.assertIn("GITHUB_TOKEN", cmd)
        self.assertEqual(kw["env"]["GITHUB_TOKEN"], "tok")
        self.assertIn(f"ubuntu-26.04={act_local.IMAGE}", cmd)  # the image that has gh
        self.assertFalse([a for a in cmd if "tok" in a])


if __name__ == "__main__":
    unittest.main()
