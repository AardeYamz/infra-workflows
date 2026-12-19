"""Smoke tests for scripts/: Node syntax, relocate.mjs argument checks, and the worktrees.py, repos.py and projects.py command lines."""
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(REPO, "scripts", "git"))
sys.path.insert(0, os.path.join(REPO, "scripts", "github"))
sys.path.insert(0, os.path.join(REPO, "scripts"))


class SyntaxTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node not installed")
    def test_node_scripts_parse(self):
        files = glob.glob(os.path.join(REPO, "scripts", "**", "*.mjs"), recursive=True)
        self.assertTrue(files)
        for f in files:
            r = subprocess.run(["node", "--check", f], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f + "\n" + r.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node not installed")
    def test_relocate_needs_a_command_and_paths(self):
        script = os.path.join(REPO, "scripts", "github-desktop", "relocate.mjs")
        self.assertEqual(subprocess.run(["node", script], capture_output=True).returncode, 2)
        self.assertEqual(subprocess.run(["node", script, "claude-sessions"], capture_output=True).returncode, 2)

    @unittest.skipUnless(shutil.which("node"), "Node not installed")
    def test_relocate_checks_the_app_folder_before_closing_github_desktop(self):
        """With no app-* build to launch, --apply must fail with a message before it kills or backs up anything."""
        script = os.path.join(REPO, "scripts", "github-desktop", "relocate.mjs")
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "local", "GitHubDesktop", "app-1.0.0"))  # no GitHubDesktop.exe inside
            os.makedirs(os.path.join(tmp, "roaming"))
            env = dict(os.environ, LOCALAPPDATA=os.path.join(tmp, "local"), APPDATA=os.path.join(tmp, "roaming"), TEMP=tmp)
            r = subprocess.run(["node", script, "github-desktop", "--from", "C:\\a", "--to", "C:\\b", "--apply"],
                               capture_output=True, text=True, env=env)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("GitHub Desktop was left open", r.stderr)
            self.assertNotIn("backup:", r.stdout)


class BumpConsumersTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("perl") and shutil.which("bash"), "Perl or bash not installed")
    def test_pin_rewrite_moves_both_repo_names_to_the_new_one(self):
        """Runs the rewrite line of bump-consumers.yml on pins under the old and the new name: both end up on the new one."""
        with open(os.path.join(REPO, ".github", "workflows", "bump-consumers.yml"), encoding="utf-8") as f:
            (cmd,) = [line.strip() for line in f if line.strip().startswith("perl -pi -e")]
        old, new = "a" * 40, "b" * 40
        pin = "    uses: AardeYamz/{}/.github/workflows/ci.yml@{} # {}\n"
        other = pin.format("other-workflows", old, "v1.0.0") + "    uses: AardeYamz/workflows/.github/workflows/ci.yml@v1\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ci.yml")
            with open(path, "w", encoding="utf-8") as f:
                f.write(pin.format("workflows", old, "v1.0.0") + pin.format("infra-workflows", old, "v1.0.0") + other)
            env = dict(os.environ, SHA=new, TAG="v2.0.0")
            subprocess.run(["bash", "-c", 'files=("$1"); ' + cmd, "bash", path], env=env, check=True)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), pin.format("infra-workflows", new, "v2.0.0") * 2 + other)

    @unittest.skipUnless(shutil.which("perl") and shutil.which("bash"), "Perl or bash not installed")
    def test_d2_render_callers_skip_main(self):
        """Runs the one-off edit of bump-consumers.yml: a d2-render caller gets the line once, any other caller stays as it is."""
        with open(os.path.join(REPO, ".github", "workflows", "bump-consumers.yml"), encoding="utf-8") as f:
            (cmd,) = [line.strip() for line in f if line.strip().startswith("perl -0pi -e")]
        head = "on:\n  workflow_run:\n    workflows: [CI]\n    types: [requested]\n"
        tail = "\njobs:\n  x:\n    uses: AardeYamz/infra-workflows/.github/workflows/{}.yml@" + "a" * 40 + "\n"
        callers = {"d2-render.yml": head + tail.format("d2-render-broker"), "retry.yml": head + tail.format("retry-broker")}
        with tempfile.TemporaryDirectory() as tmp:
            paths = [os.path.join(tmp, name) for name in callers]
            for path, text in zip(paths, callers.values()):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
            for _ in range(2):  # the second run must change nothing
                subprocess.run(["bash", "-c", 'files=("$@"); ' + cmd, "bash", *paths], check=True)
            results = []
            for path in paths:
                with open(path, encoding="utf-8") as f:
                    results.append(f.read())
        d2, retry = results
        self.assertEqual(retry, callers["retry.yml"])
        self.assertTrue(d2.startswith(head + "    branches-ignore: [main] #"), d2)
        self.assertEqual(d2.count("branches-ignore"), 1)


class WorktreesCliTest(unittest.TestCase):
    def test_subcommands(self):
        import worktrees
        p = worktrees.build_parser()
        self.assertTrue(p.parse_args(["sync", "--apply"]).apply)
        a = p.parse_args(["prune", "--remote", "--no-fetch"])
        self.assertTrue(a.remote and a.no_fetch and not a.apply)
        with self.assertRaises(SystemExit):
            p.parse_args(["sync", "--remote"])  # --remote belongs to prune only
        with self.assertRaises(SystemExit):
            p.parse_args([])


    def test_repo_selection(self):
        from common import gitrepos
        self.assertIsNone(gitrepos.selection(None))
        self.assertIsNone(gitrepos.selection(["all"]))
        self.assertIsNone(gitrepos.selection([" "]))
        self.assertEqual(gitrepos.selection("trips"), {"trips"})
        self.assertEqual(gitrepos.selection(["trips,yl-theme", "workflows lam-yan-lik"]),
                         {"trips", "yl-theme", "workflows", "lam-yan-lik"})


class SkipReasonTest(unittest.TestCase):
    def test_ignored_files_keep_a_tree_only_when_asked(self):
        from common import gitrepos
        with tempfile.TemporaryDirectory() as d:
            def run(*a):
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=d, check=True, capture_output=True)
            run("init", "-q", "-b", "main")
            with open(os.path.join(d, ".gitignore"), "w") as f:
                f.write(".env\n")
            run("add", ".gitignore")
            run("commit", "-qm", "init")
            self.assertIsNone(gitrepos.skip_reason(d, ignored=True))
            with open(os.path.join(d, ".env"), "w") as f:
                f.write("SECRET=1\n")
            self.assertIsNone(gitrepos.skip_reason(d))  # sync may still merge into it
            self.assertIn(".env", gitrepos.skip_reason(d, ignored=True))  # prune must keep it


class GitEncodingTest(unittest.TestCase):
    def test_git_output_is_decoded_as_utf8_whatever_the_locale(self):
        from common import gitrepos
        msg = "caf\u00e9 \u2713 \u65e5\u672c"
        with tempfile.TemporaryDirectory() as d:
            for a in (["init", "-q", "-b", "main"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                                                      "--allow-empty", "-m", msg]):
                subprocess.run(["git", *a], cwd=d, check=True, capture_output=True)
            self.assertEqual(gitrepos.git(d, "log", "-1", "--format=%s")[1], msg)
            real = subprocess.run
            seen = {}

            def spy(*a, **kw):
                seen.update(kw)
                return real(*a, **kw)
            with unittest.mock.patch("subprocess.run", spy):
                gitrepos.git(d, "log", "-1")
        # the codec is pinned, so a cp1252 console cannot abort a run on non-ASCII output
        self.assertEqual((seen.get("encoding"), seen.get("errors")), ("utf-8", "replace"))


class ReposCliTest(unittest.TestCase):
    def test_subcommands(self):
        import repos
        p = repos.build_parser()
        a = p.parse_args(["builds", "--repo", "trips", "--repo", "yl-theme", "--workflow", "build.yml,ci.yml", "--prs"])
        self.assertEqual(a.repo, ["trips", "yl-theme"])
        self.assertEqual(repos.split_names(a.workflow), ["build.yml", "ci.yml"])
        self.assertTrue(a.prs and not a.apply)
        self.assertTrue(p.parse_args(["sync-prs", "--apply"]).apply)
        with self.assertRaises(SystemExit):
            p.parse_args(["sync-prs", "--prs"])  # --prs belongs to builds only
        a = p.parse_args(["open-prs", "--ready"])
        self.assertTrue(a.ready and not a.apply)
        with self.assertRaises(SystemExit):
            p.parse_args(["sync-prs", "--ready"])  # --ready belongs to open-prs only

    def test_archive_selection(self):
        import datetime
        import re
        import repos

        def repo(name, head, other=None, issues=0):
            commit = lambda date: {"committedDate": date}
            refs = [{"name": "main", "target": commit(head)}] if head else []
            if other:
                refs.append({"name": "side", "target": commit(other)})
            return {"name": name, "createdAt": "2019-01-01T00:00:00Z", "issues": {"totalCount": issues},
                    "pullRequests": {"totalCount": 0}, "refs": {"nodes": refs},
                    "defaultBranchRef": {"target": commit(head)} if head else None}

        old = "2019-10-04T06:04:02Z"
        have = [repo("326_Lab1", old, other="2026-05-01T00:00:00-05:00"), repo("empty", None),
                repo("live", "2026-01-01T00:00:00-05:00"), repo("busy", old, issues=2)]
        today = datetime.date(2026, 6, 1)
        plan = {n: (newer, why) for n, _, newer, why in
                repos.archive_plan(have, today, older_than=730, exclude=["EMPTY"])}
        self.assertEqual(sorted(plan), ["326_Lab1", "busy", "empty"])
        self.assertEqual(plan["326_Lab1"], (["side"], None))  # a newer side branch is reported, not a veto
        self.assertEqual(plan["empty"], ([], "excluded"))
        self.assertIn("open", plan["busy"][1])
        self.assertEqual([p[0] for p in repos.archive_plan(have, today, match=re.compile("^[23][0-9]{2}_"))],
                         ["326_Lab1"])
        self.assertIsNone(repos.archive_plan(have, today, only=["busy"], include_open=True)[0][3])

    def test_archive_needs_a_filter(self):
        import repos
        a = repos.build_parser().parse_args(["archive"])
        self.assertFalse(a.apply)
        with self.assertRaises(SystemExit):
            repos.cmd_archive(a)
        with self.assertRaises(SystemExit):
            repos.build_parser().parse_args(["archive", "--older-than", "0"])

    def test_triggers(self):
        import repos
        self.assertEqual(repos.triggers("on: push\n"), {"push"})
        self.assertEqual(repos.triggers("on: [push, 'pull_request']\n"), {"push", "pull_request"})
        block = ("name: CI\non:\n  push:\n    branches: [main]\n  # note\n  pull_request:\n  workflow_dispatch:\n"
                 "    inputs:\n      x:\n        type: string\njobs:\n  a:\n")
        self.assertEqual(repos.triggers(block), {"push", "pull_request", "workflow_dispatch"})
        self.assertEqual(repos.triggers('"on":\n  - push\n  - workflow_dispatch\n'), {"push", "workflow_dispatch"})
        self.assertEqual(repos.triggers("on: # zizmor: ignore[x]\n  workflow_run:\n    types: [completed]\n"),
                         {"workflow_run"})
        self.assertEqual(repos.triggers("jobs: {}\n"), set())
        self.assertEqual(repos.workflow_name("name: 'Build & deploy'\non: push\n", "b.yml"), "Build & deploy")
        self.assertEqual(repos.workflow_name("on: push\n", "b.yml"), "b.yml")


@unittest.skipUnless(shutil.which("git"), "git not installed")
class SyncPrTest(unittest.TestCase):
    """repos.sync_pr against a local bare origin: a clean merge, a CI-owned path, a conflict."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        origin, self.repo = os.path.join(self.tmp, "origin.git"), os.path.join(self.tmp, "repo")
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", origin)
        self.git(self.tmp, "clone", "-q", origin, self.repo)
        self.commit({"a.txt": "a", "ver.txt": "1"}, "base")
        self.git(self.repo, "push", "-q", "origin", "HEAD:main")
        self.git(self.repo, "checkout", "-q", "-b", "feat")
        self.commit({"b.txt": "b", "ver.txt": "feat"}, "feat")
        self.git(self.repo, "push", "-q", "origin", "feat")
        self.git(self.repo, "checkout", "-q", "main")
        self.commit({"a.txt": "a2", "ver.txt": "2"}, "main moves on")
        self.git(self.repo, "push", "-q", "origin", "main")
        self.git(self.repo, "fetch", "-q", "origin")

    def git(self, cwd, *args):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@t")
        r = subprocess.run(["git", "-C", cwd, "-c", "commit.gpgsign=false", *args],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def commit(self, files, msg):
        for name, text in files.items():
            with open(os.path.join(self.repo, name), "w") as f:
                f.write(text)
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-q", "-m", msg)

    def sync(self, ci_owned, apply):
        import repos
        os.environ.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        return repos.sync_pr(self.repo, "main", 1, "feat", ci_owned, apply)

    def test_ci_owned_paths_list_wins_over_the_repos_own_workflow(self):
        import repos
        os.makedirs(os.path.join(self.repo, ".github", "workflows"))
        self.commit({".github/workflows/sync-prs.yml": "      ci-owned-paths: src/v.txt dist   # note\n"}, "caller")
        self.git(self.repo, "push", "-q", "origin", "HEAD:main")
        self.assertEqual(repos.ci_owned_paths(self.repo, "main", "o/r", {}), ["src/v.txt", "dist"])
        path = os.path.join(self.repo, "list.json")
        with open(path, "w") as f:
            json.dump([{"repo": "r", "ci-owned-paths": ["20*/v.txt"]}, {"repo": "other"}], f)
        listed = repos.load_ci_owned(path)
        self.assertEqual(listed, {"r": ["20*/v.txt"]})
        self.assertEqual(repos.ci_owned_paths(self.repo, "main", "o/r", listed), ["20*/v.txt"])

    def test_conflict_comment_once_per_head(self):
        import repos
        calls, bodies = [], [""]

        def fake(*args):
            calls.append(args)
            return (0, bodies[0], "") if args[0] == "api" else (0, "", "")
        real, repos.gh = repos.gh, fake
        try:
            repos.comment_conflict("o/r", 1, "main", "abc")
            self.assertEqual([c[:2] for c in calls if c[0] == "pr"], [("pr", "comment")])
            bodies[0], calls[:] = "<!-- sync-prs:abc -->\nold", []
            repos.comment_conflict("o/r", 1, "main", "abc")
            self.assertEqual([c for c in calls if c[0] == "pr"], [])
            repos.comment_conflict("o/r", 1, "main", "def")  # the branch moved and still conflicts
            self.assertEqual(len([c for c in calls if c[0] == "pr"]), 1)
        finally:
            repos.gh = real

    def test_no_sync_label_skips_the_pr_in_sync_only(self):
        import repos
        pr = {"number": 1, "headRefName": "feat", "baseRefName": "main", "isCrossRepository": False,
              "author": {"login": "me"}, "labels": [{"name": "No-Sync"}]}
        real, repos.gh = repos.gh, lambda *a: (0, json.dumps([pr, dict(pr, number=2, labels=[])]), "")
        saved, repos.targets = repos.targets, lambda args: [(self.repo, "main", "o/r")]
        try:
            self.assertEqual([p[3] for p in repos.open_prs("o/r")], [None, None])  # builds still run on it
            self.assertEqual([p[3] for p in repos.open_prs("o/r", repos.NO_SYNC)], ["label no-sync", None])
            repos.gh = lambda *a: (0, json.dumps([pr]), "")
            before = self.git(self.repo, "ls-remote", "origin", "feat")
            self.assertEqual(repos.main(["sync-prs", "--github", self.repo, "--apply"]), 0)  # would conflict otherwise
            self.assertEqual(self.git(self.repo, "ls-remote", "origin", "feat"), before)
        finally:
            repos.gh, repos.targets = real, saved

    def test_conflicts_fail_the_run_only_without_comment(self):
        import repos
        saved = repos.targets, repos.open_prs, repos.comment_conflict
        said = []
        repos.targets = lambda args: [(self.repo, "main", "o/r")]
        repos.open_prs = lambda name, skip_label=None: [(1, "feat", "main", None)]
        repos.comment_conflict = lambda *a: said.append(a[:2])
        try:
            run = lambda *a: repos.main(["sync-prs", "--github", self.repo, *a])
            self.assertEqual((run("--apply"), said), (1, []))
            self.assertEqual((run("--comment"), said), (0, []))  # a dry run comments nothing
            self.assertEqual((run("--apply", "--comment"), said), (0, [("o/r", 1)]))
        finally:
            repos.targets, repos.open_prs, repos.comment_conflict = saved

    def test_conflict_is_left_alone(self):
        before = self.git(self.repo, "rev-parse", "origin/feat")
        self.assertEqual(self.sync([], True), "conflict")
        self.git(self.repo, "fetch", "-q", "origin")
        self.assertEqual(self.git(self.repo, "rev-parse", "origin/feat"), before)
        self.assertEqual(len(self.git(self.repo, "worktree", "list").splitlines()), 1)  # throwaway worktree removed

    def test_ci_owned_path_takes_main(self):
        self.assertEqual(self.sync(["ver.txt"], False), "updated")  # dry run: merges cleanly, pushes nothing
        self.assertEqual(self.sync(["ver.txt"], True), "updated")
        self.git(self.repo, "fetch", "-q", "origin")
        self.assertEqual(self.git(self.repo, "show", "origin/feat:ver.txt"), "2")
        self.assertEqual(self.git(self.repo, "show", "origin/feat:b.txt"), "b")
        self.assertEqual(self.sync(["ver.txt"], True), "current")

    def test_open_prs_candidates(self):
        import repos
        self.git(self.repo, "checkout", "-q", "-b", "done", "origin/main")
        self.git(self.repo, "push", "-q", "origin", "done")  # nothing main lacks
        self.git(self.repo, "checkout", "-q", "--orphan", "gh-pages")
        self.commit({"index.html": "x"}, "site")
        self.git(self.repo, "push", "-q", "origin", "gh-pages")
        self.git(self.repo, "checkout", "-q", "-b", "old", "origin/main")
        self.commit({"c.txt": "c"}, "old work")
        self.git(self.repo, "push", "-q", "origin", "old")
        self.git(self.repo, "fetch", "-q", "origin")
        found, with_pr = repos.branches_without_pr(self.repo, "main", {"old"})
        self.assertEqual(with_pr, 1)
        self.assertEqual(dict(found), {"done": "nothing on it that main lacks", "feat": None,
                                       "gh-pages": "deploy or Dependabot branch"})
        self.assertEqual(repos.pr_text(self.repo, "main", "feat")[0], "feat")  # lone commit: its subject

    def test_superseded_branch_is_empty(self):
        import repos
        self.git(self.repo, "checkout", "-q", "-b", "stale", "origin/main~1")
        self.commit({"a.txt": "a2"}, "same change as main")
        self.git(self.repo, "push", "-q", "origin", "stale")
        self.git(self.repo, "fetch", "-q", "origin")
        os.environ.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        self.assertEqual(repos.merge_default(self.repo, "main", "stale", ["ver.txt"], True, "stale",
                                             need_changes=True), "empty")


class ProjectsCliTest(unittest.TestCase):
    def test_archive_closed_is_a_dry_run_by_default(self):
        import projects
        p = projects.build_parser()
        self.assertFalse(p.parse_args(["archive-closed"]).apply)
        a = p.parse_args(["archive-closed", "--project", "2,5", "--owner", "x", "--apply"])
        self.assertTrue(a.apply and a.project == "2,5" and a.owner == "x")
        with self.assertRaises(SystemExit):
            p.parse_args([])


class MergeDefaultRaceTest(unittest.TestCase):
    def test_retries_once_when_the_branch_moves_during_the_push(self):
        import repos
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@x", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@x")

        def run(cwd, *a):
            subprocess.run(["git", *a], cwd=cwd, env=env, check=True, capture_output=True)

        def commit(cwd, name):
            open(os.path.join(cwd, name), "w").write(name)
            run(cwd, "add", name)
            run(cwd, "commit", "-qm", name)

        with tempfile.TemporaryDirectory() as d:
            remote, work, other = (os.path.join(d, n) for n in ("remote.git", "work", "other"))
            run(d, "init", "-q", "--bare", "-b", "main", remote)
            run(d, "clone", "-q", remote, work)
            commit(work, "a")
            run(work, "push", "-q", "origin", "HEAD:main")
            run(work, "checkout", "-q", "-b", "feat")
            commit(work, "f")
            run(work, "push", "-q", "origin", "feat")
            run(work, "checkout", "-q", "main")
            commit(work, "m")
            run(work, "push", "-q", "origin", "main")
            run(work, "fetch", "-q", "origin")
            run(d, "clone", "-q", "-b", "feat", remote, other)

            real, calls = repos.git, []
            saved = {k: os.environ.get(k) for k in env}
            os.environ.update(env)

            def racing(repo, *a):
                if a[:1] == ("push",) and not calls:
                    calls.append(1)
                    commit(other, "x")  # someone else pushes to the branch first
                    run(other, "push", "-q", "origin", "feat")
                return real(repo, *a)

            repos.git = racing
            try:
                self.assertEqual(repos.merge_default(work, "main", "feat", [], True, "t"), "updated")
            finally:
                repos.git = real
                for k, v in saved.items():
                    os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
            run(work, "fetch", "-q", "origin")
            names = subprocess.run(["git", "ls-tree", "--name-only", "origin/feat"], cwd=work, capture_output=True, text=True).stdout.split()
            self.assertEqual(sorted(names), ["a", "f", "m", "x"])

    def test_push_reason_skips_the_url_line(self):
        import repos
        err = "To https://x/y.git\n ! [rejected]        HEAD -> b (fetch first)\nerror: failed to push\n"
        self.assertIn("rejected", repos.push_reason(err))
