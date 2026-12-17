"""Runs version-bump/version.sh with each language adapter against throwaway git repos, with a stand-in `gh` for the PRs."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..").replace("\\", "/")
SCRIPT = ROOT + "/version-bump/version.sh"
DEPENDABOT = "dependabot[bot]"


class Cargo:
    adapter, manifest_file, lock_file = "cargo", "Cargo.toml", "Cargo.lock"

    def manifest(self, version, dependency="1"):
        return f'[package]\nname = "app"\nversion = "{version}"\n\n[dependencies]\nserde = "{dependency}"\n'

    def lock(self, version, dependency="1.0.0"):
        return (f'[[package]]\nname = "app"\nversion = "{version}"\n\n'
                f'[[package]]\nname = "serde"\nversion = "{dependency}"\n')

    def versions(self, manifest, lock):
        return [text.split('version = "')[1].split('"')[0] for text in (manifest, lock)]


class Python(Cargo):
    adapter, manifest_file, lock_file = "python", "pyproject.toml", "uv.lock"

    def manifest(self, version, dependency="1"):
        return f'[project]\nname = "My_App"\nversion = "{version}"\ndependencies = ["serde=={dependency}"]\n'

    def lock(self, version, dependency="1.0.0"):
        return super().lock(version, dependency).replace('"app"', '"my-app"')


class Npm:
    adapter, manifest_file, lock_file = "npm", "package.json", "package-lock.json"

    def manifest(self, version, dependency="1"):
        return json.dumps({"name": "app", "version": version, "dependencies": {"serde": dependency}}, indent=2) + "\n"

    def lock(self, version, dependency="1.0.0"):
        packages = {"": {"name": "app", "version": version}, "node_modules/serde": {"version": dependency}}
        return json.dumps({"name": "app", "version": version, "packages": packages}, indent=2) + "\n"

    def versions(self, manifest, lock):
        lock = json.loads(lock)
        self.assertEqual(lock["packages"]["node_modules/serde"]["version"], "1.0.0")
        self.assertRegex(manifest, re.compile('^  "name"', re.M))
        return [json.loads(manifest)["version"], lock["version"], lock["packages"][""]["version"]]


class VersionRule:
    def setUp(self):
        if not shutil.which("bash") or os.name == "nt":
            if os.environ.get("CI"):
                self.fail("CI must run these tests")
            self.skipTest("needs a POSIX shell")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.origin, self.work = os.path.join(self.tmp, "origin.git"), os.path.join(self.tmp, "work")
        self.env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                        GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
                        PATH=self.tmp + os.pathsep + os.environ["PATH"], MANIFEST=self.manifest_file, LOCK=self.lock_file,
                        ADAPTER=f"{ROOT}/version-bump-{self.adapter}/adapter.sh",
                        CODE_PATHS="^src/", BASE="main", GH_REPO="o/r", GH_TOKEN="x")
        self.git("init", "-q", "--bare", "-b", "main", self.origin, cwd=self.tmp)
        self.git("clone", "-q", self.origin, self.work, cwd=self.tmp)
        self.commit("start", {**self.files("0.12.0"), "src/main.rs": "a\n", "README.md": "r\n"})
        self.git("tag", "v0.12.0")
        self.git("push", "-q", "origin", "HEAD:main", "v0.12.0")

    def git(self, *args, cwd=None):
        r = subprocess.run(["git", *args], cwd=cwd or self.work, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def commit(self, message, files):
        for name, text in files.items():
            path = os.path.join(self.work, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        self.git("add", "-A")
        self.git("commit", "-qm", message)

    def branch(self, name, files):
        self.git("checkout", "-qB", name, "origin/main")
        self.commit(name, files)
        self.git("push", "-q", "origin", name)

    def land(self, files):
        """A commit on main, as a merged PR would leave it."""
        self.git("checkout", "-qB", "main", "origin/main")
        self.commit("landed", files)
        self.git("push", "-q", "origin", "main")

    def run_script(self, mode, **env):
        return subprocess.run(["bash", SCRIPT, mode], cwd=self.work, env=dict(self.env, **env),
                              capture_output=True, text=True, timeout=60)

    def bump(self, *prs):
        """prs: (branch, author)."""
        rows = "".join(f"{n}\t{b}\t{self.git('rev-parse', 'origin/' + b)}\t{a}\n" for n, (b, a) in enumerate(prs, 1))
        with open(os.path.join(self.tmp, "prs"), "w", encoding="utf-8", newline="\n") as f:
            f.write(rows)
        gh = os.path.join(self.tmp, "gh")
        with open(gh, "w", encoding="utf-8", newline="\n") as f:
            f.write(f'#!/usr/bin/env bash\ncat "{self.tmp}/prs"\n')
        os.chmod(gh, 0o755)
        self.git("checkout", "-qB", "main", "origin/main")
        r = self.run_script("bump")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.git("fetch", "-q", "origin")
        return r

    def files(self, version):
        return {self.manifest_file: self.manifest(version), self.lock_file: self.lock(version)}

    def version(self, rev):
        found = self.versions(*[self.git("show", f"{rev}:{f}") for f in (self.manifest_file, self.lock_file)])
        self.assertEqual(len(set(found)), 1, f"the manifest and lock disagree: {found}")
        return found[0]

    def check(self, branch, author="someone"):
        """On a merge commit of main and the branch, as a pull_request checkout is."""
        self.git("checkout", "-q", "--detach", "origin/main")
        self.git("merge", "-q", "--no-ff", "--no-edit", "origin/" + branch)
        return self.run_script("check", PR_AUTHOR=author).returncode

    def test_code_and_dependency_changes_need_a_bump(self):
        self.branch("code", {"src/main.rs": "b\n"})
        self.branch("dependency", {self.manifest_file: self.manifest("0.12.0", "2")})
        self.branch("locked", {self.lock_file: self.lock("0.12.0", "1.0.1")})
        self.branch("docs", {"README.md": "s\n"})
        self.branch("version-only", self.files("0.13.0"))
        self.branch("bumped", {"src/main.rs": "b\n", **self.files("0.13.0")})
        for name, result in (("code", 1), ("dependency", 1), ("locked", 1), ("docs", 0), ("version-only", 0), ("bumped", 0)):
            with self.subTest(name):
                self.assertEqual(self.check(name), result)
        self.assertEqual(self.check("docs", DEPENDABOT), 1)

    def test_bumps_code_and_dependabot_prs_only(self):
        self.branch("code", {"src/main.rs": "b\n"})
        self.branch("actions", {".github/workflows/a.yml": "x\n"})
        self.branch("docs", {"README.md": "s\n"})
        docs = self.git("rev-parse", "origin/docs")
        self.bump(("code", "someone"), ("actions", DEPENDABOT), ("docs", "someone"))
        self.assertEqual(self.version("origin/code"), "0.13.0")
        self.assertEqual(self.version("origin/actions"), "0.13.0")
        self.assertEqual(self.git("rev-parse", "origin/docs"), docs)
        self.assertIn("[dependabot skip]", self.git("log", "-1", "--format=%B", "origin/actions"))
        self.assertEqual(self.check("code"), 0)

    def test_a_second_run_changes_nothing(self):
        self.branch("code", {"src/main.rs": "b\n"})
        self.bump(("code", "someone"))
        head = self.git("rev-parse", "origin/code")
        self.bump(("code", "someone"))
        self.assertEqual(self.git("rev-parse", "origin/code"), head)

    def test_a_stale_pr_is_updated_and_takes_the_next_version(self):
        self.branch("code", {"src/main.rs": "b\n"})
        self.bump(("code", "someone"))
        self.land(self.files("0.14.0"))
        self.bump(("code", "someone"))
        self.assertEqual(self.version("origin/code"), "0.15.0")
        self.git("merge-base", "--is-ancestor", "origin/main", "origin/code")

    def test_a_dependabot_pr_with_the_version_main_took_gets_a_new_one(self):
        self.branch("actions", {".github/workflows/a.yml": "x\n"})
        self.bump(("actions", DEPENDABOT))
        self.land(self.files("0.13.0"))
        self.assertEqual(self.check("actions", DEPENDABOT), 1)
        self.bump(("actions", DEPENDABOT))
        self.assertEqual(self.version("origin/actions"), "0.14.0")

    def test_a_real_conflict_is_left_alone(self):
        self.branch("code", {"src/main.rs": "b\n"})
        self.land({"src/main.rs": "c\n"})
        head = self.git("rev-parse", "origin/code")
        r = self.bump(("code", "someone"))
        self.assertIn("conflicts", r.stdout)
        self.assertEqual(self.git("rev-parse", "origin/code"), head)

    def test_tags_each_commit_that_raised_the_version(self):
        self.land(self.files("0.13.0"))
        first = self.git("rev-parse", "HEAD")
        self.land({"README.md": "s\n"})
        self.land(self.files("0.14.0"))
        for _ in range(2):
            r = self.run_script("tag")
            self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("rev-parse", "v0.13.0^{}"), first)
        self.assertEqual(self.git("rev-parse", "v0.14.0^{}"), self.git("rev-parse", "HEAD"))
        self.assertIn("refs/tags/v0.14.0", self.git("ls-remote", "--tags", "origin"))

    def test_tags_a_raise_older_than_the_last_50_manifest_commits(self):
        self.land(self.files("0.13.0"))
        first = self.git("rev-parse", "HEAD")
        manifest = self.files("0.13.0")[self.manifest_file]
        for n in range(51):
            self.land({self.manifest_file: manifest + "\n" * (n + 1)})
        r = self.run_script("tag")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("rev-parse", "v0.13.0^{}"), first)

    def test_a_repo_without_a_lock_file(self):
        self.git("rm", "-q", self.lock_file)
        self.git("commit", "-qm", "no lock")
        self.git("push", "-q", "origin", "HEAD:main")
        self.branch("code", {"src/main.rs": "b\n"})
        self.bump(("code", "someone"))
        self.assertIn("0.13.0", self.git("show", "origin/code:" + self.manifest_file))
        self.assertEqual(self.check("code"), 0)


class CargoTest(Cargo, VersionRule, unittest.TestCase):
    pass


class NpmTest(Npm, VersionRule, unittest.TestCase):
    pass


class PythonTest(Python, VersionRule, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
