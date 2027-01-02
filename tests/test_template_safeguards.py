"""The safeguards of the templates that push, tag, delete or re-run, run against real git repos and a stand-in `gh`.

selftest.yml cannot call sync-prs, terraform-tag, prune-versions-broker, bump-repos-broker or retry-failed: they would push to
PR branches, tag a release, delete versions, open PRs elsewhere or re-run jobs. As in test_workflows.py, each test takes a
step's `run:` or an `if:` from the workflow file itself, so an edit there is what gets tested. What each test guards is the
check that stops a wrong push, tag, delete or re-run.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest

from test_workflows import WORKFLOWS, step, workflow_jobs

TOOLS = ("bash", "jq", "git")

# Logs each call as one line of JSON. Applies --jq to the FAKE_* answer, as gh does.
FAKE_GH = r"""#!/usr/bin/env bash
jq -cn '$ARGS.positional' --args -- "$@" >> "$FAKE_LOG"
args=("$@"); q=""
for ((i = 0; i < ${#args[@]}; i++)); do [ "${args[$i]}" != --jq ] || q="${args[$((i + 1))]}"; done
answer() { if [ -n "$q" ]; then jq -r "$q" <<< "$1"; else printf '%s\n' "$1"; fi; }
case "$1 $2" in
  "pr list") answer "$FAKE_PRS" ;;
  "pr view") answer "${FAKE_PR_VIEW:-"{\"comments\": []}"}" ;;
  "pr comment") exit "${FAKE_COMMENT_EXIT:-0}" ;;
  "workflow run") exit "${FAKE_DISPATCH_EXIT:-0}" ;;
  "run rerun") ;;
  "api repos/"*"/commits/"*) answer "$FAKE_COMMIT" ;;
  "api repos/"*"/git/refs") exit "${FAKE_REF_EXIT:-0}" ;;
  "api --paginate") answer "${FAKE_PAGE:-[]}" ;;
  "api -X") ;;
  *) echo "unexpected: gh $*" >&2; exit 99 ;;
esac
"""


def evaluate(expr, context):
    """Evaluates an `if:` built from ==, !=, <, !, && and || and format(), with the given context values."""
    expr = re.sub(r"^\$\{\{(.*)\}\}$", r"\1", expr.strip())
    expr = re.sub(r"\b(?:github|inputs|steps|needs)\.[\w.-]+", lambda v: f"context[{v.group()!r}]", expr)
    expr = re.sub(r"format\('([^']*)', ", r"'\1'.format(", expr)
    expr = re.sub(r"!(?!=)", " not ", expr)
    return eval(expr.replace("&&", " and ").replace("||", " or "), {"__builtins__": {}}, {"context": context})


def if_expr(text, indent):
    """The `if:` of a job (indent 4) or a step (indent 8), folded to one line, without a trailing comment."""
    pad = " " * indent
    m = re.search(rf"^{pad}if: (?:>-\n((?:{pad}  .*\n)+)|(.*)\n)", text, re.M)
    assert m, f"no if: at indent {indent}"
    return re.sub(r"\s+#.*$", "", " ".join((m.group(1) or m.group(2)).split()))


def job_condition(workflow, job, context):
    return evaluate(if_expr(workflow_jobs(workflow)[job], 4), context)


def script(workflow, name):
    return textwrap.dedent(step(workflow, name).split("        run: |\n", 1)[1])


class GitStepTest(unittest.TestCase):
    """Base class: runs a step's script in a folder, with `gh` and `sleep` replaced and git kept off the user's config."""

    @classmethod
    def setUpClass(cls):
        missing = [t for t in TOOLS if not shutil.which(t)]
        if missing and os.environ.get("CI"):
            raise AssertionError(f"CI must run these tests, but {missing} is not installed")
        if missing:
            raise unittest.SkipTest(f"not installed: {missing}")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.bin = os.path.join(self.tmp, "bin")
        os.mkdir(self.bin)
        for tool, body in (("gh", FAKE_GH), ("sleep", "#!/usr/bin/env bash\n")):
            with open(os.path.join(self.bin, tool), "w", encoding="utf-8") as f:
                f.write(body)
            os.chmod(os.path.join(self.bin, tool), 0o755)
        gitconfig = os.path.join(self.tmp, "gitconfig")
        with open(gitconfig, "w", encoding="utf-8") as f:
            f.write("[user]\n\tname = t\n\temail = t@example.com\n[init]\n\tdefaultBranch = main\n"
                    "[commit]\n\tgpgsign = false\n[tag]\n\tgpgsign = false\n[protocol \"file\"]\n\tallow = always\n")
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=gitconfig, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        for k in ("GIT_CONFIG_COUNT", "GIT_DIR", "GIT_WORK_TREE"):
            self.env.pop(k, None)

    def git(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, repo, files, message="change"):
        for path, content in files.items():
            full = os.path.join(repo, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(content)
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "-m", message)
        return self.git(repo, "rev-parse", "HEAD")

    def run_script(self, text, cwd, **env):
        files = {n: os.path.join(self.tmp, n) for n in ("FAKE_LOG", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY")}
        for path in files.values():
            open(path, "w").close()
        full = dict(self.env, RUNNER_TEMP=self.tmp, PATH=self.bin + os.pathsep + os.environ["PATH"], **files, **env)
        r = subprocess.run(["bash", "-e", "-c", text], cwd=cwd, env=full, capture_output=True, text=True, timeout=60)
        with open(files["FAKE_LOG"], encoding="utf-8") as f:
            r.calls = [json.loads(line) for line in f]
        with open(files["GITHUB_OUTPUT"], encoding="utf-8") as f:
            r.outputs = dict(line.split("=", 1) for line in f.read().splitlines() if "=" in line)
        self.assertNotIn("unexpected: gh", r.stderr)
        return r

    @staticmethod
    def made(result, *command):
        return [c for c in result.calls if c[:len(command)] == list(command)]


class SyncPrsTest(GitStepTest):
    """sync-prs.yml pushes a merge of the base branch only where it is clean, the PR's own and GITHUB_TOKEN may push it."""

    workflow = "sync-prs.yml"
    name = "Merge the base branch into each open PR"

    def setUp(self):
        super().setUp()
        self.origin = os.path.join(self.tmp, "origin.git")
        work = os.path.join(self.tmp, "work")
        self.git(self.tmp, "init", "-q", "--bare", self.origin)
        self.git(self.tmp, "clone", "-q", self.origin, work)
        c1 = self.commit(work, {"a.txt": "one\n", "version.txt": "1\n"})
        self.branch(work, "old", c1, {"b.txt": "old\n"})  # from before the workflow change
        c2 = self.commit(work, {".github/workflows/x.yml": "on: push\n"})
        for name, files in (("clean", {"c.txt": "c\n"}), ("conflict", {"a.txt": "theirs\n"}),
                            ("stamp", {"version.txt": "pr\n", "d.txt": "d\n"}), ("forked", {"f.txt": "f\n"}),
                            ("dependabot/x", {"g.txt": "g\n"})):
            self.branch(work, name, c2, files)
        self.commit(work, {"a.txt": "two\n", "version.txt": "2\n"})
        self.branch(work, "current", "main", {"e.txt": "e\n"})
        self.git(work, "push", "-q", "origin", "--all")
        self.checkout = os.path.join(self.tmp, "checkout")
        self.git(self.tmp, "clone", "-q", self.origin, self.checkout)
        self.before = self.tips()
        prs = [(1, "clean"), (2, "conflict"), (3, "stamp"), (4, "old"), (5, "current"), (6, "forked"), (7, "dependabot/x")]
        self.prs = json.dumps([{"number": n, "headRefName": b, "isCrossRepository": b == "forked",
                                "author": {"login": "app/dependabot" if b.startswith("dependabot/") else "someone"}}
                               for n, b in prs])

    def branch(self, work, name, start, files):
        self.git(work, "checkout", "-q", "-b", name, start)
        self.commit(work, files)
        self.git(work, "checkout", "-q", "main")

    def tips(self):
        out = self.git(self.origin, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads")
        return dict(line.split() for line in out.splitlines())

    def sync(self, **env):
        base = {"BASE": "main", "CI_OWNED": "", "DISPATCH": "ci.yml", "DISPATCH_ON_BASE": "deploy.yml", "GH_TOKEN": "tok",
                "FAKE_PRS": self.prs}
        r = self.run_script(script(self.workflow, self.name), self.checkout, **{**base, **env})
        r.moved = sorted(b for b, sha in self.tips().items() if sha != self.before[b])
        r.dispatched = [(c[2], c[4]) for c in self.made(r, "workflow", "run")]
        return r

    def test_pushes_only_a_clean_merge_of_a_behind_pr_of_its_own(self):
        r = self.sync()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.moved, ["clean"])
        self.assertEqual(r.outputs["updated"], "1")
        self.git(self.origin, "merge-base", "--is-ancestor", self.before["main"], "clean")
        self.assertIn("Merge conflict::PR #2", r.stdout)
        self.assertIn("conflicts with main", r.stdout)  # stamp, without ci-owned-paths
        self.assertIn("Workflow change::PR #4", r.stdout)
        self.assertIn("#5 (current) is already up to date", r.stdout)
        self.assertEqual(r.dispatched, [("ci.yml", "clean"), ("deploy.yml", "main")])

    def test_forks_and_dependabot_are_never_fetched(self):
        r = self.sync()
        for n in ("6", "7"):
            self.assertNotIn(f"#{n} ", r.stdout)
            self.assertEqual([c for c in self.made(r, "pr") if n in c[2:3]], [])

    def test_ci_owned_paths_take_the_base_copy(self):
        r = self.sync(CI_OWNED="version.txt")
        self.assertEqual(r.moved, ["clean", "stamp"])
        self.assertEqual(self.git(self.origin, "show", "stamp:version.txt"), "2")
        self.assertEqual(self.git(self.origin, "show", "stamp:d.txt"), "d")

    def test_a_conflict_is_commented_once_per_base_commit(self):
        marker = f"<!-- sync-prs:{self.git(self.checkout, 'rev-parse', '--short', 'origin/main')} -->"
        first = self.sync()
        comments = self.made(first, "pr", "comment")
        self.assertEqual([c[2] for c in comments], ["2", "3"])
        self.assertTrue(all(c[4].startswith(marker + "\n") for c in comments))
        again = self.sync(FAKE_PR_VIEW=json.dumps({"comments": [{"body": f"{marker}\nCould not merge"}]}))
        self.assertEqual(self.made(again, "pr", "comment"), [])

    def test_a_rejected_push_updates_nothing_and_dispatches_nothing(self):
        hook = os.path.join(self.origin, "hooks", "pre-receive")
        with open(hook, "w", encoding="utf-8") as f:
            f.write("#!/usr/bin/env bash\nexit 1\n")
        os.chmod(hook, 0o755)
        r = self.sync()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((r.moved, r.outputs["updated"], r.dispatched), ([], "0", []))
        self.assertIn("Push rejected::PR #1", r.stdout)

    def test_the_broker_variant_runs_only_on_a_push_to_the_default_branch(self):
        for event, ref, runs in (("push", "refs/heads/main", True), ("push", "refs/heads/feature", False),
                                 ("pull_request", "refs/heads/main", False), ("workflow_dispatch", "refs/heads/main", False)):
            with self.subTest(event=event, ref=ref):
                context = {"github.event_name": event, "github.ref": ref, "github.event.repository.default_branch": "main"}
                self.assertEqual(job_condition("sync-prs-broker.yml", "sync", context), runs)


class TerraformTagTest(GitStepTest):
    """terraform-tag.yml tags (and so releases) only the branch's current head, and only when Terraform's inputs changed."""

    workflow = "terraform-tag.yml"

    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.tmp, "repo")
        os.mkdir(self.repo)
        self.git(self.repo, "init", "-q")
        self.c1 = self.commit(self.repo, {"terraform/main.tf": "a\n", "README.md": "x\n"})
        self.c2 = self.commit(self.repo, {"README.md": "y\n"})
        self.c3 = self.commit(self.repo, {"terraform/main.tf": "b\n"})

    def tag(self, sha, head=None, watch="terraform"):
        r = self.run_script(script(self.workflow, "Tag the commit if Terraform's inputs changed"), self.repo, GH_REPO="o/r",
                            BRANCH="main", SHA=sha, WATCH=watch, FAKE_COMMIT=json.dumps({"sha": head or sha}))
        self.assertEqual(r.returncode, 0, r.stderr)
        r.tagged = [c for c in self.made(r, "api", "repos/o/r/git/refs")]
        return r

    def test_a_change_to_the_watched_paths_tags_that_commit(self):
        self.git(self.repo, "tag", "tf-20260101-000000", self.c1)
        r = self.tag(self.c3)
        self.assertEqual(len(r.tagged), 1)
        call = r.tagged[0]
        self.assertRegex(call[call.index("-f") + 1], r"^ref=refs/tags/tf-\d{8}-\d{6}$")
        self.assertEqual(call[call.index("-f", call.index("-f") + 1) + 1], f"sha={self.c3}")
        self.assertRegex(r.outputs.get("tag", ""), r"^tf-")

    def test_no_change_since_the_last_tag_tags_nothing(self):
        self.git(self.repo, "tag", "tf-20260101-000000", self.c1)
        r = self.tag(self.c2)
        self.assertEqual((r.tagged, r.outputs), ([], {}))
        self.assertEqual(len(self.tag(self.c3, watch="modules README.md").tagged), 1, "any watched path counts")

    def test_the_newest_tag_is_the_one_compared(self):
        self.git(self.repo, "tag", "tf-20260101-000000", self.c1)
        self.git(self.repo, "tag", "tf-20260102-000000", self.c3)
        self.assertEqual(self.tag(self.c3).tagged, [])

    def test_the_first_run_tags(self):
        self.assertEqual(len(self.tag(self.c2).tagged), 1)

    def test_a_branch_that_moved_on_is_left_to_its_own_run(self):
        r = self.tag(self.c2, head=self.c3)
        self.assertEqual((r.tagged, r.outputs), ([], {}))
        self.assertIn("has moved", r.stdout)

    def test_only_the_default_branch_is_tagged(self):
        for event, ref, runs in (("push", "refs/heads/main", True), ("workflow_dispatch", "refs/heads/main", True),
                                 ("push", "refs/heads/feature", False), ("pull_request", "refs/pull/1/merge", False),
                                 ("workflow_dispatch", "refs/heads/feature", False)):
            with self.subTest(event=event, ref=ref):
                context = {"github.event_name": event, "github.ref": ref, "github.event.repository.default_branch": "main"}
                self.assertEqual(job_condition(self.workflow, "terraform", context), runs)


class RetryFailedTest(GitStepTest):
    """retry-failed.yml re-runs only a failed run of this repo with attempts left, and only when the check says so."""

    workflow = "retry-failed.yml"

    def test_which_runs_are_considered(self):
        base = {"github.event_name": "workflow_run", "github.event.workflow_run.conclusion": "failure",
                "github.event.workflow_run.run_attempt": 1, "inputs.max-attempts": 3,
                "github.event.workflow_run.head_repository.full_name": "o/r", "github.repository": "o/r"}
        self.assertTrue(job_condition(self.workflow, "retry", base))
        for key, value in (("github.event_name", "push"), ("github.event.workflow_run.conclusion", "cancelled"),
                           ("github.event.workflow_run.conclusion", "timed_out"),
                           ("github.event.workflow_run.conclusion", "success"),
                           ("github.event.workflow_run.run_attempt", 3), ("github.event.workflow_run.run_attempt", 4),
                           ("github.event.workflow_run.head_repository.full_name", "fork/r")):
            with self.subTest(**{key.rsplit(".", 1)[-1]: value}):
                self.assertFalse(job_condition(self.workflow, "retry", {**base, key: value}))

    def test_reruns_only_when_asked_and_the_check_agrees(self):
        text = step(self.workflow, "Re-run the failed jobs")
        for rerun, verdict in ((True, "true"), (True, "false"), (False, "true"), (True, "")):
            with self.subTest(rerun=rerun, verdict=verdict):
                context = {"inputs.rerun": rerun, "steps.check.outputs.rerun": verdict}
                self.assertEqual(evaluate(if_expr(text, 8), context), rerun and verdict == "true")

    def test_reruns_only_the_failed_jobs_of_that_run(self):
        command = re.search(r"^        run: (.+)$", step(self.workflow, "Re-run the failed jobs"), re.M).group(1)
        r = self.run_script(command, self.tmp, RUN_ID="42")
        self.assertEqual((r.returncode, r.calls), (0, [["run", "rerun", "42", "--failed"]]), r.stderr)


class PruneVersionsTest(GitStepTest):
    """prune-versions-broker.yml keeps what a consumer still uses, changes nothing on a dry run, and drops a tag only once
    its folder is gone from the default branch."""

    workflow = "prune-versions-broker.yml"

    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.tmp, "repo")
        os.mkdir(self.repo)
        self.git(self.repo, "init", "-q")
        self.index = {f"v{i}": {"n": i} for i in range(1, 5)}
        files = {f"versions/v{i}/index.html": f"{i}\n" for i in range(1, 5)}
        files["versions.json"] = json.dumps(self.index)
        self.commit(self.repo, files)

    def consumer(self, name, main_text, prs=None):
        """A bare repo at what https://github.com/o/<name>.git points to, with refs/pull/<n>/head for each PR."""
        bare = os.path.join(self.tmp, "gh", "o", f"{name}.git")
        work = os.path.join(self.tmp, f"{name}-work")
        self.git(self.tmp, "init", "-q", "--bare", bare)
        os.mkdir(work)
        self.git(work, "init", "-q")
        self.commit(work, {"pin.txt": main_text})
        self.git(work, "push", "-q", bare, "HEAD:refs/heads/main")
        for n, text in (prs or {}).items():
            self.commit(work, {"pin.txt": text})
            self.git(work, "push", "-q", bare, f"HEAD:refs/pull/{n}/head")

    def plan(self, keep="1", consumers="[]", index="", page="[]", **env):
        redirect = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"url.file://{self.tmp}/gh/.insteadOf",
                    "GIT_CONFIG_VALUE_0": "https://github.com/"}
        r = self.run_script(script(self.workflow, "Decide what goes"), self.repo, KEEP=keep, DIR="versions", INDEX=index,
                            TAGS="false", PATTERN="^v[0-9]", CONSUMERS=consumers, OWNER="o", TOKEN="", GH_TOKEN="own",
                            FAKE_PAGE=page, **{**redirect, **env})
        r.drop = r.outputs.get("drop", "").split()
        return r

    def test_a_version_a_consumer_still_mentions_is_kept(self):
        self.consumer("site", "uses v1\n", prs={5: "tries v2\n"})
        r = self.plan(consumers='["site"]', page=json.dumps([{"number": 5}]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.drop, ["v3"])

    def test_a_consumer_that_cannot_be_read_stops_the_prune(self):
        r = self.plan(consumers='["missing"]')
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.drop, [])

    def test_keeps_at_least_one(self):
        r = self.plan(keep="0")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("keep must be at least 1", r.stdout)
        self.assertEqual(r.drop, [])

    def test_a_name_that_reaches_outside_the_folder_is_never_dropped(self):
        with open(os.path.join(self.repo, "versions.json"), "w", encoding="utf-8") as f:
            json.dump({**self.index, "v0/../../outside": {}, "v0/..": {}}, f)
        r = self.plan(index="versions.json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.drop, ["v1", "v2", "v3"])

    def remove(self, dry, drop="v1 v2 v9"):
        r = self.run_script(script(self.workflow, "Remove old folders"), self.repo, DIR="versions", INDEX="versions.json",
                            DROP=drop, DRY=dry)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.repo, "versions.json"), encoding="utf-8") as f:
            r.index = sorted(json.load(f))
        r.folders = sorted(os.listdir(os.path.join(self.repo, "versions")))
        return r

    def test_a_dry_run_reports_the_folders_and_removes_none(self):
        r = self.remove("true")
        self.assertEqual(r.outputs["gone"], "v1 v2")
        self.assertEqual((r.folders, r.index), (["v1", "v2", "v3", "v4"], ["v1", "v2", "v3", "v4"]))

    def test_removes_the_dropped_folders_and_their_index_entries(self):
        r = self.remove("false")
        self.assertEqual(r.outputs["gone"], "v1 v2")
        self.assertEqual((r.folders, r.index), (["v3", "v4"], ["v3", "v4"]))

    def test_the_pr_opens_only_after_a_real_removal(self):
        gated = [e for e in re.findall(r"^ +(?:- )?if: (.*)$", workflow_jobs(self.workflow)["prune"], re.M)
                 if "steps.folders.outputs.gone" in e]
        self.assertEqual(len(gated), 3, "the broker token, its check and the PR")
        for dry, gone, opens in ((True, "v1", False), (False, "", False), (False, "v1", True)):
            with self.subTest(dry=dry, gone=gone):
                context = {"inputs.dir": "versions", "steps.folders.outputs.gone": gone, "inputs.dry-run": dry}
                for expr in gated:
                    self.assertEqual(evaluate(re.sub(r"\s+#.*$", "", expr), context), opens)

    def delete_tags(self, dry, dir_="versions"):
        for v in ("v1", "v2", "v3"):
            self.git(self.repo, "tag", v)
        self.git(self.repo, "rm", "-q", "-r", "versions/v1", "versions/v3")
        self.git(self.repo, "commit", "-q", "-m", "retire v1 v3")  # the removal PR merged for v1 and v3, not v2
        r = self.run_script(script(self.workflow, "Delete old tags"), self.repo, DIR=dir_, DROP="v1 v2 v3 v8", DRY=dry,
                            GH_TOKEN="own", GITHUB_REPOSITORY="o/r")
        self.assertEqual(r.returncode, 0, r.stderr)
        r.deleted = [c[3].rsplit("/", 1)[-1] for c in self.made(r, "api", "-X", "DELETE")]
        return r

    def test_a_tag_goes_only_once_its_folder_is_gone_from_the_default_branch(self):
        self.assertEqual(self.delete_tags("false").deleted, ["v1", "v3"])

    def test_without_folders_every_dropped_tag_goes(self):
        self.assertEqual(self.delete_tags("false", dir_="").deleted, ["v1", "v2", "v3"])

    def test_a_dry_run_deletes_no_tag(self):
        r = self.delete_tags("true")
        self.assertEqual(r.deleted, [])
        self.assertIn("tags to delete: v1 v3", r.stdout)


class BumpReposTest(GitStepTest):
    """bump-repos-broker.yml runs a listed repo's command only where there is no token, and passes on only the listed paths."""

    workflow = "bump-repos-broker.yml"

    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.tmp, "repo")
        os.mkdir(self.repo)
        self.git(self.repo, "init", "-q")
        self.commit(self.repo, {"theme.json": "{}\n", "other.txt": "o\n"})

    def bump(self, cmd, paths, extra="{}"):
        r = self.run_script(script(self.workflow, "Run the bump"), self.repo, CMD=cmd, PATHS=paths, EXTRA_ENV=extra)
        patch = os.path.join(self.tmp, "bump.patch")
        r.patch = None
        if os.path.exists(patch):
            with open(patch, encoding="utf-8") as f:
                r.patch = f.read()
        return r

    def test_the_patch_holds_only_the_listed_paths(self):
        r = self.bump('echo "$V" > theme.json; echo stray > other.txt; echo n > new.txt', "theme.json new.txt", '{"V": "v2"}')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(re.findall(r"^diff --git a/(\S+)", r.patch, re.M)), ["new.txt", "theme.json"])
        self.assertIn("+v2", r.patch)

    def test_no_paths_runs_nothing(self):
        r = self.bump("touch ran", "")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "ran")))
        self.assertIsNone(r.patch)

    def test_the_command_runs_in_a_job_with_no_permissions_or_token(self):
        jobs = workflow_jobs(self.workflow)
        runs = [name for name, block in jobs.items() if 'eval "$CMD"' in block]
        self.assertEqual(runs, ["run"])
        self.assertRegex(jobs["run"], r"(?m)^    permissions: \{\}$")
        self.assertNotRegex(jobs["run"], r"secrets\.|github\.token|outputs\.token|broker-token")

    def test_nothing_is_merged(self):
        with open(os.path.join(WORKFLOWS, self.workflow), encoding="utf-8") as f:
            code = "\n".join(line for line in f if not line.lstrip().startswith("#"))
        self.assertNotRegex(code, r"gh pr merge|auto-?merge|pulls/[^ ]*/merge")


if __name__ == "__main__":
    unittest.main()
